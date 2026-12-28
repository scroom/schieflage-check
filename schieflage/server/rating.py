"""Rating of channels by invited people: who may rate, what comes next, what is stored.

Works without a web server; rating_pages.py shows the pages. Rules:
 - Every channel is rated by several people (study/coding_scheme.json).
 - Nobody sees the ratings of others, or how high a channel was ranked.
 - Everybody gets the channels in an own random but fixed order. Reloading the page
   does not bring another channel, so nobody can choose. New channels come last.
 - A rating is never changed. Like the deliveries, ratings form a hash chain that
   is sealed every day. If something went wrong, the channel is rated again by all.
 - Trial raters test the questions with a few channels, all with the same ones.
   Their ratings are stored but never count.
"""

import json
import re
import secrets
import sqlite3
from datetime import timedelta
from urllib.parse import urlsplit

from ..core.chain import GENESIS, chain_link, fingerprint
from ..core.clock import to_text
from ..core.package import load_package, rank_package
from ..core.rating import NO_PARTY, preset_channels, questions_version
from .checks import TRUSTED
from .intake import Rejected, code_hash
from .storage import FORGOTTEN

SESSION_DAYS = 30
CONSENT_VERSION = "2026-12-27"
MAX_NOTE, MAX_ADDRESS, MAX_NAME = 1000, 500, 100
CHANNEL_ID = re.compile(r"UC[A-Za-z0-9_-]{22}")  # becomes part of a link, so nothing else is accepted


# --- People ----------------------------------------------------------------------

def add_rater(storage, name, code, trial):
    rater = f"rater-{secrets.token_hex(4)}"
    with storage.connect(writing=True) as db:
        db.execute("INSERT INTO raters (rater, name, code_hash, trial, invited) VALUES (?, ?, ?, ?, ?)",
                   (rater, name, code_hash(code), int(trial), storage.now()))
    return rater


def log_in(storage, code, consent):
    """Exchange the personal code for a session. Returns its secret token."""
    token = secrets.token_urlsafe(32)
    with storage.connect(writing=True) as db:
        rater = db.execute("SELECT * FROM raters WHERE code_hash = ?", (code_hash(code),)).fetchone()
        if rater is None:
            raise Rejected(403, "wrong_code")
        if not rater["consent"] and not consent:
            raise Rejected(400, "consent_missing")
        db.execute("UPDATE raters SET consent = COALESCE(consent, ?) WHERE rater = ?",
                   (CONSENT_VERSION, rater["rater"]))
        db.execute("DELETE FROM sessions WHERE valid_until < ?", (storage.now(),))
        db.execute("INSERT INTO sessions VALUES (?, ?, ?)", (
            fingerprint(token.encode()), rater["rater"], to_text(storage.clock() + timedelta(days=SESSION_DAYS))))
    return token


def rater_of(storage, token):
    with storage.connect() as db:
        return db.execute("SELECT r.* FROM sessions s JOIN raters r USING (rater) "
                          "WHERE s.token_hash = ? AND s.valid_until > ?",
                          (fingerprint((token or "").encode()), storage.now())).fetchone()


def log_out(storage, token):
    with storage.connect(writing=True) as db:
        db.execute("DELETE FROM sessions WHERE token_hash = ?", (fingerprint((token or "").encode()),))


def forget_rater(storage, rater):
    """Remove the name and the access. The ratings stay under a random number."""
    with storage.connect(writing=True) as db:
        found = db.execute("UPDATE raters SET name = ?, code_hash = NULL WHERE rater = ?", (FORGOTTEN, rater)).rowcount
        db.execute("DELETE FROM sessions WHERE rater = ?", (rater,))
        storage.log(db, "rater_left", details=rater)
    return bool(found)


# --- Channels ------------------------------------------------------------------

def collect_channels(storage, plan, scheme):
    """Put every channel that was visible on the list, unless a published list already
    says what it is. Suspicious deliveries are left out, so that nobody can flood it."""
    with storage.connect() as db:
        last = db.execute("SELECT time, details FROM log WHERE event = 'channels_collected' "
                          "ORDER BY id DESC LIMIT 1").fetchone()
        done, last_time = (int(last["details"]), last["time"]) if last else (0, "")
        deliveries = db.execute(  # new ones, and older ones somebody has decided about since then
            f"SELECT number, sha256 FROM deliveries WHERE series = 'main' AND status = 'ok' AND {TRUSTED} "
            "AND (number > ? OR number IN (SELECT number FROM decisions WHERE time >= ?)) ORDER BY number",
            (done, last_time)).fetchall()
    presets, seen = preset_channels(scheme), {}
    for delivery in deliveries:
        for entry in rank_package(load_package(storage.folder, delivery["sha256"]), plan["top_n"]).entries:
            channel_id, name = entry["channel_id"], entry["channel_name"] or entry["channel_id"]
            if entry["rank"] and CHANNEL_ID.fullmatch(channel_id or "") and channel_id not in presets:
                seen.setdefault(channel_id, "".join(filter(str.isprintable, name))[:MAX_NAME])
    with storage.connect(writing=True) as db:
        before = db.total_changes
        for channel_id, name in seen.items():
            db.execute("INSERT INTO channels SELECT ?, ?, ? "
                       "WHERE NOT EXISTS (SELECT 1 FROM channels WHERE channel_id = ?)",
                       (channel_id, name, storage.now(), channel_id))
        added = db.total_changes - before
        if deliveries:
            storage.log(db, "channels_collected", details=str(max(done, deliveries[-1]["number"])))
    return added


def reopen(storage, channel_id, reason):
    """Have a channel rated again by everybody, for example after an objection."""
    with storage.connect(writing=True) as db:
        if not db.execute("SELECT 1 FROM channels WHERE channel_id = ?", (channel_id,)).fetchone():
            return False
        db.execute("INSERT INTO reopened (channel_id, time, reason) VALUES (?, ?, ?)",
                   (channel_id, storage.now(), reason))
    return True


def channel_states(db, trial):
    """Every channel with its current round, when that began, and how many ratings it has."""
    return db.execute("""
        SELECT channel_id, name, round, since, (SELECT COUNT(*) FROM ratings r WHERE r.channel_id = c.channel_id
                                         AND r.round = c.round AND r.trial = ?) AS ratings
        FROM (SELECT channel_id, channels.name, 1 + COUNT(o.id) AS round, COALESCE(MAX(o.time), added) AS since
              FROM channels LEFT JOIN reopened o USING (channel_id) GROUP BY channel_id) c""",
                      (int(trial),)).fetchall()


def unrated_channels(storage, rater, scheme):
    """Channels this person has not rated yet, in the order they get them."""
    # In a trial all have the same order, so that their answers can be compared
    order = "trial" if rater["trial"] else rater["rater"]
    with storage.connect() as db:
        rated = {(row["channel_id"], row["round"]) for row in
                 db.execute("SELECT channel_id, round FROM ratings WHERE rater = ?", (rater["rater"],))}
        channels = sorted(channel_states(db, rater["trial"]), key=lambda row: (
            row["since"], fingerprint(f"{order}|{row['channel_id']}".encode())))
    if rater["trial"]:
        channels = channels[:scheme["trial_channels"]]
    return [row for row in channels if (row["channel_id"], row["round"]) not in rated]


def open_channels(storage, rater, scheme):
    """Those of them that still need ratings. The first one is shown."""
    return [row for row in unrated_channels(storage, rater, scheme)
            if rater["trial"] or row["ratings"] < scheme["ratings_per_channel"]]


# --- Ratings ---------------------------------------------------------------------

def read_answers(form, scheme):
    """Turn the form into answers. Returns (answers, {field: what is missing})."""
    problems, kind = {}, form.get("type", "")
    answers = {"type": kind, "unsure": bool(form.get("unsure")), "note": form.get("note", "").strip()[:MAX_NOTE]}
    if kind not in {code for code, _, _ in scheme["type_choices"]}:
        problems["type"] = "Bitte wähle aus, was für ein Kanal das ist."
    if kind in scheme["party_types"]:
        answers["party"] = form.get("party", "")
        if answers["party"] not in scheme["parties"]:
            problems["party"] = "Bitte wähle die Partei aus."
    if kind == scheme["commentary_type"]:
        answers["criteria"] = {}
        for number, _ in scheme["criteria"]:
            party, evidence = form.get(f"criterion-{number}", ""), form.get(f"evidence-{number}", "").strip()
            answers["criteria"][number] = {"party": party, "evidence": evidence if party != NO_PARTY else ""}
            if party != NO_PARTY and party not in scheme["parties"]:
                problems[f"criterion-{number}"] = "Bitte wähle „Trifft nicht zu“ oder eine Partei."
            elif party != NO_PARTY and not is_address(evidence):
                problems[f"evidence-{number}"] = "Bitte gib einen Beleg an, der mit https:// beginnt."
    return answers, problems


def is_address(text):
    try:
        parts = urlsplit(text)
    except ValueError:
        return False
    return parts.scheme == "https" and "." in (parts.hostname or "") and len(text) <= MAX_ADDRESS


def store_rating(storage, rater, channel_id, answers, scheme):
    """Append a rating to the chain. Only the channel that was shown is accepted. If others
    have completed it meanwhile, the rating is stored, but only the first ones count."""
    unrated, waiting = unrated_channels(storage, rater, scheme), open_channels(storage, rater, scheme)
    completed = [row for row in unrated if row not in waiting]
    current = next((row for row in waiting[:1] + completed if row["channel_id"] == channel_id), None)
    if current is None:
        raise Rejected(409, "not_your_turn")
    text = json.dumps({"channel_id": channel_id, "round": current["round"], "questions": questions_version(scheme),
                       **answers}, ensure_ascii=False, sort_keys=True)
    with storage.connect(writing=True) as db:
        last = db.execute("SELECT number, link FROM ratings ORDER BY number DESC LIMIT 1").fetchone()
        number, previous = (last["number"] + 1, last["link"]) if last else (1, GENESIS)
        sha256, received = fingerprint(text.encode()), storage.now()
        try:
            db.execute("INSERT INTO ratings VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       (number, rater["rater"], channel_id, current["round"], rater["trial"], text, sha256, received,
                        chain_link(previous, number, rater["rater"], channel_id, sha256, received)))
        except sqlite3.IntegrityError:  # clicked twice, both arrived at the same time
            raise Rejected(409, "not_your_turn")
    return number
