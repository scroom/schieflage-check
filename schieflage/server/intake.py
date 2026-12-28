"""What happens to requests of the stations: join, assignment, delivery, screenshot, leave.

Works without a web server, so it can be read and tested on its own. api.py
translates between HTTP and these functions.
"""

import hashlib
import json
import re
import secrets
import zlib
from datetime import timedelta

from ..core.chain import GENESIS, chain_link, fingerprint
from ..core.clock import parse_time, to_text, window_of
from .checks import check_package

PACKAGE_FORMAT = 2
MAX_UNPACKED_BYTES = 15 * 1024 * 1024  # the largest real package had 2.5 MB
UNPLANNED_DELIVERIES_PER_DAY = 400
SERIES = {"measurement": {"main"}, "comparison": {"hidden", "visible1", "visible2"}}
ALL_SERIES = set().union(*SERIES.values())
STATUSES = {"ok", "few_results", "captcha", "error", "consent_failed", "consent_reappeared"}


class Rejected(Exception):
    """The request is refused; the reason goes back to the app as a code word."""

    def __init__(self, http_status, reason, **details):
        super().__init__(reason)
        self.http_status, self.answer = http_status, {"error": reason, **details}


def code_hash(invitation_code):
    letters = re.sub(r"[^A-Z2-7]", "", invitation_code.upper())
    return hashlib.sha256(letters.encode()).hexdigest()


# --- Joining and leaving ------------------------------------------------------

def join(storage, plan, public_key, invitation_code, region, consent, system):
    """Turn an invitation code into a station. Returns the station number.

    A code has 80 random bits, so guessing is hopeless. Wrong codes are neither counted
    nor stored: anybody could use that to fill the database or to lock others out."""
    if region and region not in plan["market"]["regions"]:
        raise Rejected(400, "unknown_region")
    if not consent:
        raise Rejected(400, "consent_missing")
    with storage.connect(writing=True) as db:
        known = db.execute("SELECT station FROM stations WHERE public_key = ?", (public_key,)).fetchone()
        if known:  # our first answer got lost on the way
            return known["station"]
        invitation = db.execute(
            "SELECT * FROM invitations WHERE code_hash = ? AND station IS NULL AND valid_until > ?",
            (code_hash(invitation_code), storage.now())).fetchone()
        if invitation is None:
            raise Rejected(403, "wrong_code")
        station = f"station-{secrets.token_hex(4)}"
        db.execute("INSERT INTO stations (station, name, public_key, region, system, consent, registered) "
                   "VALUES (?, ?, ?, ?, ?, ?, ?)",
                   (station, invitation["name"], public_key, region or None, system[:60], consent[:20],
                    storage.now()))
        db.execute("UPDATE invitations SET station = ? WHERE code_hash = ?", (station, invitation["code_hash"]))
        storage.log(db, "joined", station)
    return station


def leave(storage, station):
    with storage.connect(writing=True) as db:
        storage.forget_station(db, station)


# --- Assignments --------------------------------------------------------------

def issue_assignment(storage, plan, station, kind):
    """Announce a run before it starts. Only the first one per window counts, so
    nobody can measure several times and hand in the result they like best."""
    if kind not in SERIES:
        raise Rejected(400, "unknown_kind")
    now = storage.clock()
    searches = [{"term_set": name, "term": term} for name, terms in plan["terms"].items() for term in terms]
    searches = list({search["term"]: search for search in searches}.values())  # a term counts once
    secrets.SystemRandom().shuffle(searches)
    number, window = secrets.token_hex(16), window_of(now, plan["market"]["timezone"])
    deadline = to_text(now + timedelta(minutes=plan["assignment_minutes"]))
    with storage.connect(writing=True) as db:
        today = db.execute("SELECT COUNT(*) FROM assignments WHERE station = ? AND issued > ?",
                           (station, to_text(now - timedelta(days=1)))).fetchone()[0]
        if today >= plan["assignments_per_day"]:
            raise Rejected(429, "too_many_assignments")
        already = db.execute("SELECT 1 FROM assignments WHERE station = ? AND window = ? AND planned = 1",
                             (station, window)).fetchone()
        planned = kind == "measurement" and not already
        db.execute("INSERT INTO assignments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   (number, station, kind, to_text(now), deadline, window, int(planned), plan["version"],
                    json.dumps([search["term"] for search in searches], ensure_ascii=False),
                    len(searches) * len(SERIES[kind])))
    return {"assignment": number, "valid_until": deadline, "planned": planned, "searches": searches,
            "plan": plan["version"], "market": plan["market"], "latest_app": plan["latest_app"],
            "limits": {key: plan[key] for key in ("top_n", "min_results", "pause_seconds", "retry_pause_seconds")}}


# --- Deliveries ---------------------------------------------------------------

def unpack(content):
    unpacker = zlib.decompressobj(31)
    unpacked = unpacker.decompress(content, MAX_UNPACKED_BYTES)
    if unpacker.unconsumed_tail or not unpacker.eof or unpacker.unused_data:
        raise ValueError("too large or incomplete")
    return unpacked


def require(condition, what):
    if not condition:
        raise ValueError(what)


def read_package(content):
    """Only the form is required here; checks.py judges the content."""
    try:
        package = json.loads(unpack(content))
        search, assignment = package["search"], package["assignment"]
        require(package["format"] == PACKAGE_FORMAT, "format")
        require(isinstance(search["term"], str) and len(search["term"]) <= 200
                and search["term"].isprintable(), "term")
        require(search["status"] in STATUSES and package["series"] in ALL_SERIES, "status or series")
        require(assignment is None or re.fullmatch(r"[0-9a-f]{32}", assignment), "assignment")
        require(package["screenshot_sha256"] is None
                or re.fullmatch(r"[0-9a-f]{64}", package["screenshot_sha256"]), "screenshot")
        if package["page"] is None:
            require(search["status"] != "ok", "page missing")
        else:
            require(isinstance(package["page"], str), "page")
            for video_id, _, _ in package["visibility"]["tiles"]:
                require(isinstance(video_id, str), "tiles")
        return package
    except (ValueError, KeyError, TypeError, zlib.error, RecursionError):
        raise Rejected(400, "unreadable_package")


def find_assignment(db, package, station):
    """The assignment a package belongs to, or None if it was measured without one."""
    if package["assignment"] is None:
        return None
    assignment = db.execute("SELECT * FROM assignments WHERE assignment = ? AND station = ?",
                            (package["assignment"], station)).fetchone()
    if assignment is None:
        raise Rejected(400, "unknown_assignment")
    if (package["search"]["term"] not in json.loads(assignment["terms"])
            or package["series"] not in SERIES[assignment["kind"]]):
        raise Rejected(400, "not_part_of_assignment")
    return assignment


def refuse_surplus(storage, db, package, station):
    """One version per search, and a limit for searches without an assignment."""
    if package["assignment"] is None:
        day_ago = to_text(storage.clock() - timedelta(days=1))
        count = db.execute("SELECT COUNT(*) FROM deliveries WHERE station = ? AND assignment IS NULL "
                           "AND received > ?", (station, day_ago)).fetchone()[0]
        if count >= UNPLANNED_DELIVERIES_PER_DAY:
            raise Rejected(429, "too_many_deliveries")
        return
    earlier = db.execute("SELECT number FROM deliveries WHERE assignment = ? AND term = ? AND series = ?",
                         (package["assignment"], package["search"]["term"], package["series"])).fetchone()
    if earlier:
        raise Rejected(409, "already_delivered")


def append_delivery(db, station, package, sha256, signature, signed_at, received, session, sample):
    """Add the delivery as the next link of the chain. Returns its number."""
    last = db.execute("SELECT number, link FROM deliveries ORDER BY number DESC LIMIT 1").fetchone()
    number, previous = (last["number"] + 1, last["link"]) if last else (1, GENESIS)
    search, screenshot = package["search"], package["screenshot_sha256"]
    # Asked for only after its fingerprint has been handed in, so it cannot be swapped
    screenshot_wanted = screenshot is not None and secrets.randbelow(1000) < sample * 1000
    record = {
        "number": number, "station": station, "assignment": package["assignment"],
        "term_set": str(package.get("term_set") or "")[:20], "term": search["term"], "series": package["series"],
        "measured": str(search.get("time") or "")[:40], "received": received, "status": search["status"],
        "sha256": sha256, "signature": signature, "signed_at": signed_at, "session": session,
        "screenshot_sha256": screenshot, "screenshot_wanted": int(screenshot_wanted),
        "link": chain_link(previous, number, station, package["assignment"], sha256, received),
    }
    columns, places = ", ".join(record), ", ".join(f":{name}" for name in record)
    db.execute(f"INSERT INTO deliveries ({columns}) VALUES ({places})", record)
    return number


def accept_delivery(storage, plan, station, content, signature, signed_at):
    """Store one search. Delivering the same package twice returns the same record."""
    sha256, received = fingerprint(content), storage.now()
    with storage.connect() as db:
        known = db.execute("SELECT * FROM deliveries WHERE sha256 = ?", (sha256,)).fetchone()
        if known and known["station"] != station:
            raise Rejected(409, "belongs_to_another_station")
        if known:
            return known
        package = read_package(content)
        assignment = find_assignment(db, package, station)
        refuse_surplus(storage, db, package, station)  # before anything is written to the disk
    if not storage.has_space():
        raise Rejected(503, "no_space")  # the app keeps the package and tries again later
    findings, session = check_package(package, assignment, plan, parse_time(received))

    storage.store_file("packages", sha256, content)
    with storage.connect(writing=True) as db:
        refuse_surplus(storage, db, package, station)  # again: two requests may arrive together
        if session:
            earlier = db.execute("SELECT number FROM deliveries WHERE session = ?", (session,)).fetchone()
            if earlier:
                findings.append(("session_reused", f"already in delivery {earlier['number']}"))
        number = append_delivery(db, station, package, sha256, signature, signed_at, received, session,
                                 plan["screenshot_sample"])
        for finding, details in findings:
            storage.add_finding(db, number, finding, details)
        return db.execute("SELECT * FROM deliveries WHERE number = ?", (number,)).fetchone()


def accept_screenshot(storage, station, number, content):
    with storage.connect() as db:
        delivery = db.execute("SELECT * FROM deliveries WHERE number = ? AND station = ? AND screenshot_wanted = 1",
                              (number, station)).fetchone()
    if delivery is None:
        raise Rejected(404, "not_wanted")
    sha256 = fingerprint(content)
    if sha256 != delivery["screenshot_sha256"]:
        with storage.connect(writing=True) as db:
            if not db.execute("SELECT 1 FROM findings WHERE number = ? AND finding = 'different_screenshot'",
                              (number,)).fetchone():
                storage.add_finding(db, number, "different_screenshot", sha256)
        raise Rejected(400, "different_screenshot")
    if not storage.has_space():
        raise Rejected(503, "no_space")
    storage.store_file("screenshots", sha256, content)
    with storage.connect(writing=True) as db:
        db.execute("INSERT OR IGNORE INTO screenshots VALUES (?, ?)", (number, storage.now()))
