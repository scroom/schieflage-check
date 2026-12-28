"""Looks for contradictions in a package. They are noted, never a reason to delete.

No single sign proves a forgery, and whoever rebuilds the app can imitate each of
them. Together they make it laborious, and comparing stations (comparison.py)
shows whether a result is out of line.
"""

import base64
import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, unquote, urlparse

from ..core.chain import fingerprint
from ..core.clock import parse_time
from ..core.page_parser import parse_page
from ..core.package import rank_package

VIDEO_ID = re.compile(r"^[\w-]{11}$")
CLOCK_TOLERANCE = timedelta(minutes=5)
FOREIGN_TILES_ALLOWED = 2  # real pages show one or two tiles that are missing in the JSON

# Findings about form only. They decide by rule whether a search counts and say
# nothing against the honesty of a station.
FORMAL = {"not_planned", "no_assignment", "late", "unknown_version"}
NOT_FORMAL = "finding NOT IN ({})".format(", ".join(f"'{name}'" for name in sorted(FORMAL)))

# SQL condition for deliveries that nothing speaks against. If a person has decided,
# the last decision counts. Everything that opens packages must use it, so that a
# manipulated station cannot stop the nightly work or appear on the website.
TRUSTED = f"""COALESCE(
    (SELECT use FROM decisions WHERE decisions.number = deliveries.number ORDER BY id DESC LIMIT 1),
    number NOT IN (SELECT number FROM findings WHERE {NOT_FORMAL})) = 1"""


def _protobuf_fields(data):
    """(field number, value) on the top level; enough for YouTube's session ID."""
    position = 0

    def varint():
        nonlocal position
        value = shift = 0
        while True:
            byte = data[position]
            position += 1
            value |= (byte & 127) << shift
            shift += 7
            if byte < 128:
                return value

    while position < len(data):
        key = varint()
        field, wire_type = key >> 3, key & 7
        if wire_type == 0:
            yield field, varint()
        elif wire_type == 2:
            length = varint()
            yield field, data[position:position + length]
            position += length
        elif wire_type in (1, 5):
            position += 8 if wire_type == 1 else 4
        else:
            return


def read_session(page):
    """YouTube gives every browser session an ID with a time stamp (field 5).

    Returns (fingerprint of the ID, time). The app uses a throwaway session for
    each search, so the same ID twice means the same page twice."""
    context = page.get("responseContext") or {}
    config = (context.get("webResponseContextExtensionData") or {}).get("ytConfigData") or {}
    session_id = config.get("visitorData") or context.get("visitorData")
    if not isinstance(session_id, str):
        return None, None
    try:
        fields = _protobuf_fields(base64.urlsafe_b64decode(unquote(session_id) + "=="))
        seconds = next(value for field, value in fields if field == 5 and isinstance(value, int))
        started = datetime.fromtimestamp(seconds, timezone.utc)
    except (ValueError, IndexError, StopIteration, OverflowError, OSError):
        started = None
    return fingerprint(session_id.encode()), started


def search_words(node):
    """Search words YouTube built the page for (they are part of its filter links)."""
    if isinstance(node, dict):
        endpoint = node.get("searchEndpoint")
        if isinstance(endpoint, dict) and isinstance(endpoint.get("query"), str):
            yield endpoint["query"].casefold().strip()
        node = list(node.values())
    if isinstance(node, list):
        for child in node:
            yield from search_words(child)


def check_form(package, assignment, received, allowed_versions):
    measured = parse_time(package["search"].get("time"))
    if assignment is None:
        yield "no_assignment", "not announced in advance"
    else:
        issued, deadline = parse_time(assignment["issued"]), parse_time(assignment["valid_until"])
        if received > deadline:
            yield "late", f"{(received - deadline).total_seconds() / 60:.0f} minutes after the deadline"
        if measured and not issued - CLOCK_TOLERANCE <= measured <= deadline:
            yield "wrong_time", "measured outside the assignment"
        if not assignment["planned"]:
            yield "not_planned", "not the first measurement in its window"
    if measured is None:
        yield "no_time", ""
    elif measured > received + CLOCK_TOLERANCE:
        yield "wrong_time", "measured in the future"
    version = str(package.get("measurement_version"))[:40]
    if version not in allowed_versions:
        yield "unknown_version", version


def check_content(package, page, plan):
    search = package["search"]
    term = search["term"].casefold().strip()
    measured = parse_time(search.get("time"))

    _, started = read_session(page)
    if started is None:
        yield "no_session", ""
    elif measured and not timedelta(minutes=-1) <= measured - started <= CLOCK_TOLERANCE:
        yield "wrong_session", f"session began {(measured - started).total_seconds():.0f} s before the measurement"

    if term not in search_words(page):
        yield "wrong_term", "the page belongs to another search"
    address = urlparse(search.get("url") or "")
    asked = parse_qs(address.query).get("search_query", [""])[0].casefold().strip()
    if address.hostname != "www.youtube.com" or asked != term:
        yield "wrong_address", str(address.hostname)[:60]

    known = {entry["video_id"] for entry in parse_page(page)}
    shown = [tile[0] for tile in package["visibility"]["tiles"] if tile[1] and VIDEO_ID.match(tile[0])]
    foreign = [video_id for video_id in shown[:plan["top_n"]] if video_id not in known]
    if len(foreign) > FOREIGN_TILES_ALLOWED:
        yield "foreign_tiles", f"{len(foreign)} tiles are not part of the page"
    visible = rank_package(package, plan["top_n"]).visible
    if search["status"] == "ok" and visible < plan["min_results"]:
        yield "too_few_results", ""


def check_package(package, assignment, plan, received):
    """Returns ([(finding, details)], fingerprint of the session or None)."""
    findings, session = list(check_form(package, assignment, received, plan["measurement_versions"])), None
    if package.get("page"):
        try:
            page = json.loads(package["page"])
            session, _ = read_session(page)
            findings += check_content(package, page, plan)
        except (ValueError, KeyError, TypeError, AttributeError, IndexError,
                OverflowError, RecursionError) as error:
            findings.append(("unreadable", type(error).__name__))
    return findings, session
