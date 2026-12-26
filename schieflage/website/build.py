"""Builds the public website from the templates and the archive of the server.

    schieflage website          (runs by itself every hour)

The result are plain files, so the web server needs no program of its own and
visitors load nothing from elsewhere. Name and address of the person responsible
come from /etc/schieflage/contact.json and are never part of the project's code.

Only days are shown, no times: with few stations, times would show when somebody
is at home.
"""

import json
import os
import shutil
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from ..core.clock import parse_time, to_text
from ..core.package import load_package, rank_package

HERE = Path(__file__).parent
PAGES = ("index.html", "methode.html", "datenschutz.html", "impressum.html")
CONTACT_FIELDS = ("name", "street", "city", "email", "hosting")
MONTHS = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
          "September", "Oktober", "November", "Dezember")


def contact_file():
    return Path(os.environ.get("SCHIEFLAGE_CONTACT", "/etc/schieflage/contact.json"))


def output_folder():
    return Path(os.environ.get("SCHIEFLAGE_WEBSITE", "/var/www/schieflage-check"))


def read_contact(path):
    """Raises ValueError if something is missing: without an imprint, no website."""
    if not Path(path).exists():
        raise ValueError(f"{path} is missing")
    contact = json.loads(Path(path).read_text(encoding="utf-8"))
    missing = [field for field in CONTACT_FIELDS if not str(contact.get(field) or "").strip()]
    if missing:
        raise ValueError(f"{path}: please fill in {', '.join(missing)}")
    return {"source_url": "", **contact}


# --- What the archive says --------------------------------------------------

def archive_state(storage, plan):
    zone = plan["market"]["timezone"]
    day_ago = to_text(storage.clock() - timedelta(days=1))
    with storage.connect() as db:
        measured = [row[0] for row in db.execute("SELECT measured FROM deliveries WHERE series = 'main'")]
        stations = db.execute("SELECT COUNT(DISTINCT station) FROM deliveries WHERE received > ?",
                              (day_ago,)).fetchone()[0]
        seal = db.execute("SELECT day, link FROM seals ORDER BY day DESC LIMIT 1").fetchone()
        terms = dict.fromkeys(term for terms in plan["terms"].values() for term in terms)
        rows = [term_state(storage, db, plan, term) for term in terms]
    moments = [moment for moment in map(parse_time, measured) if moment]
    return {
        "searches": len(measured),
        "days": len({moment.astimezone(ZoneInfo(zone)).date() for moment in moments}),
        "stations_active": stations,
        "terms": rows,
        "seal": {"day": day_text(seal["day"]), "link": seal["link"]} if seal else None,
        "updated": day_text(storage.clock().astimezone(ZoneInfo(zone)).date()),
    }


def term_state(storage, db, plan, term):
    """Latest search for a term, compared with the one before by the same station."""
    state = {"term": term, "day": None, "visible": None, "same": None, "videos": None}
    latest = db.execute("SELECT * FROM deliveries WHERE term = ? AND series = 'main' AND status = 'ok' "
                        "ORDER BY number DESC LIMIT 1", (term,)).fetchone()
    if latest is None:
        return state
    before = db.execute("SELECT * FROM deliveries WHERE term = ? AND series = 'main' AND status = 'ok' "
                        "AND station = ? AND number < ? ORDER BY number DESC LIMIT 1",
                        (term, latest["station"], latest["number"])).fetchone()
    visible, videos = visible_videos(storage, plan, latest)
    moment = parse_time(latest["measured"]) or parse_time(latest["received"])
    state.update(day=f'{moment.astimezone(ZoneInfo(plan["market"]["timezone"])):%d.%m.%Y}',
                 visible=visible, videos=len(videos))
    if before is not None:
        state["same"] = len(videos & visible_videos(storage, plan, before)[1])
    return state


def visible_videos(storage, plan, delivery):
    """(number of visible results, IDs of the videos among them)"""
    ranking = rank_package(load_package(storage.folder, delivery["sha256"]), plan["top_n"])
    return ranking.visible, {entry["video_id"] for entry in ranking.entries if entry["rank"] and entry["video_id"]}


def day_text(day):
    """2026-12-26 becomes "26. Dezember 2026"."""
    year, month, number = str(day).split("-")
    return f"{int(number)}. {MONTHS[int(month) - 1]} {year}"


# --- Writing the pages --------------------------------------------------------

def build(storage, plan, contact_path=None, target=None):
    contact, target = read_contact(contact_path or contact_file()), Path(target or output_folder())
    templates = Environment(loader=FileSystemLoader(HERE / "templates"), undefined=StrictUndefined,
                            autoescape=select_autoescape(), trim_blocks=True, lstrip_blocks=True)
    content = {"contact": contact, "plan": plan, "state": archive_state(storage, plan)}
    # Render everything first: if one page fails, the old website stays complete
    pages = {name: templates.get_template(name).render(page=name, **content) for name in PAGES}
    target.mkdir(parents=True, exist_ok=True)
    shutil.copytree(HERE / "static", target / "static", dirs_exist_ok=True)
    for name, html in pages.items():
        draft = target / f".{name}.new"
        draft.write_text(html, encoding="utf-8")
        draft.replace(target / name)
    return target
