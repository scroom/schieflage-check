"""Take over the stations' measurements from the server into the analysis database.

    rsync -a root@SERVER:/var/lib/schieflage/{backup.sqlite,packages} data/server/
    python -m schieflage.analysis.import_server
    python -m schieflage.analysis.import_server --dry-run     # only show

Can run as often as you like. Fixed rules decide what is taken over, so that
nobody can pick results:
 1. Only planned runs: announced in advance and the first measurement of the
    station in its six-hour window.
 2. Only complete runs: something arrived for every term of the assignment, even
    if it is an error message.
 3. Only deliveries already covered by a daily seal, that is from the next day on.
 4. Not late, and measured with an app version the study plan allows.
 5. Deliveries with suspicious content wait until a person has decided (on the
    server: "schieflage open" and "schieflage decide").
What is left out is listed with its number and reason.

Before that, the hash chain, the seals and the fingerprint of every package are
recalculated. If anything does not match, nothing is taken over.
"""

import argparse
import sqlite3
from collections import Counter, defaultdict
from zoneinfo import ZoneInfo

from ..core.chain import check_chain
from ..core.clock import parse_time, to_text, utc_now
from ..core.package import load_package, rank_package
from ..core.ranking import core_version, status_for
from ..server.checks import FORMAL
from .database import add_common_options, insert, insert_results, open_database, read_json


def open_archive(folder):
    path = folder / "backup.sqlite"
    if not path.exists():
        raise SystemExit(f"{path} is missing. Copy the server's archive first, see --help.")
    archive = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)
    archive.row_factory = sqlite3.Row
    return archive


def verified_until(archive):
    """Number of the last sealed delivery, after recalculating chain and seals."""
    problems, last_sealed = check_chain(archive.execute("SELECT * FROM deliveries ORDER BY number"),
                                        archive.execute("SELECT * FROM seals"))
    if problems:
        raise SystemExit("STOPPED, nothing was taken over:\n" + "\n".join(problems[:5]))
    return last_sealed


def reason_against(findings, decision):
    """Why a delivery of a planned, complete run is left out; None = it counts."""
    if "late" in findings:
        return "late"
    if "unknown_version" in findings:
        return "app version not allowed"
    if decision is False:
        return "excluded after review"
    if findings - FORMAL and decision is None:
        return "suspicious, decision missing"
    return None


def select_deliveries(archive, now):
    """Apply the rules. Returns ([(assignment, accepted deliveries)], numbers that
    must not be used, Counter of reasons)."""
    last_sealed, reasons, refused, accepted = verified_until(archive), Counter(), set(), []
    findings = defaultdict(set)
    for row in archive.execute("SELECT number, finding FROM findings"):
        findings[row["number"]].add(row["finding"])
    decisions = {row["number"]: bool(row["use"])  # the last decision counts
                 for row in archive.execute("SELECT number, use FROM decisions ORDER BY id")}
    reasons["not planned or not announced"] = archive.execute(
        "SELECT COUNT(*) FROM deliveries d LEFT JOIN assignments a USING (assignment) "
        "WHERE COALESCE(a.planned, 0) = 0").fetchone()[0]

    for assignment in archive.execute("SELECT * FROM assignments WHERE planned = 1 ORDER BY issued"):
        deliveries = archive.execute("SELECT * FROM deliveries WHERE assignment = ? ORDER BY number",
                                     (assignment["assignment"],)).fetchall()
        if assignment["valid_until"] > to_text(now) or any(row["number"] > last_sealed for row in deliveries):
            reasons["not sealed yet, follows tomorrow"] += len(deliveries)
            continue
        if len(deliveries) < assignment["expected"]:
            reasons["run incomplete"] += len(deliveries)
            continue
        good = []
        for row in deliveries:
            reason = reason_against(findings[row["number"]], decisions.get(row["number"]))
            if reason:
                reasons[reason] += 1
                refused.add(row["number"])
            else:
                good.append(row)
        accepted.append((assignment, good))
    return accepted, refused, reasons


def store_search(connection, plan, assignment, region, delivery, package):
    started = parse_time(assignment["issued"]).astimezone(ZoneInfo(plan["market"]["timezone"]))
    run_id = f"{started:%Y-%m-%dT%H:%M:%S}_{assignment['station']}"
    if not connection.execute("SELECT 1 FROM runs WHERE run_id = ?", (run_id,)).fetchone():
        insert(connection, "runs", {
            "run_id": run_id, "started_at": started.isoformat(timespec="seconds"),
            "station": assignment["station"], "region": region, "browser": package.get("browser"),
            "user_agent": package.get("user_agent"),
            "note": f"App {package.get('app_version')}, {package.get('system')}",
            "measurement_version": package.get("measurement_version"), "plan": assignment["plan"]})

    search, ranking = package["search"], None
    if package["page"]:
        ranking = rank_package(package, plan["top_n"])
    search_id = insert(connection, "searches", {
        "run_id": run_id, "term": delivery["term"], "term_set": delivery["term_set"],
        "searched_at": delivery["measured"],
        "status": status_for(search.get("consent"), ranking.visible, plan["min_results"]) if ranking
        else search["status"],
        "consent": search.get("consent"), "url": search.get("url"),
        "visible": ranking.visible if ranking else 0, "hidden": ranking.hidden if ranking else 0,
        "error": (ranking and ranking.note) or search.get("error"), "attempts": search.get("attempts"),
        "sha256": delivery["sha256"], "server_number": delivery["number"], "core_version": core_version()})
    insert_results(connection, search_id, ranking.entries if ranking else [])


def remove_refused(connection, refused):
    """Remove searches that have become suspicious or were excluded since the last import."""
    removed = 0
    for search_id, number in connection.execute("SELECT search_id, server_number FROM searches").fetchall():
        if number in refused:
            connection.execute("DELETE FROM results WHERE search_id = ?", (search_id,))
            connection.execute("DELETE FROM searches WHERE search_id = ?", (search_id,))
            removed += 1
    return removed


def import_all(connection, folder, plan, now):
    """Returns (added, removed, Counter of reasons). The caller commits."""
    archive = open_archive(folder)
    accepted, refused, reasons = select_deliveries(archive, now)
    regions = {row["station"]: row["region"] for row in archive.execute("SELECT station, region FROM stations")}
    known = {row[0] for row in connection.execute("SELECT server_number FROM searches")}
    added = 0
    for assignment, deliveries in accepted:
        for delivery in deliveries:
            if delivery["number"] in known:
                continue
            try:
                package = load_package(folder, delivery["sha256"])
            except (OSError, ValueError) as error:
                raise SystemExit(f"STOPPED, nothing was taken over: {error}")
            store_search(connection, plan, assignment, regions[delivery["station"]], delivery, package)
            added += 1
    for station, region in regions.items():  # when someone has left, their region disappears here as well
        connection.execute("UPDATE runs SET region = ? WHERE station = ?", (region, station))
    archive.close()
    return added, remove_refused(connection, refused), reasons


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_options(parser)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    folder, plan, now = args.data / "server", read_json(args.plan), utc_now()

    if args.dry_run:
        accepted, _, reasons = select_deliveries(open_archive(folder), now)
        print(f"{sum(len(good) for _, good in accepted)} searches fulfil the rules (dry run, nothing stored)")
    else:
        connection = open_database(args.data)
        added, removed, reasons = import_all(connection, folder, plan, now)
        connection.commit()
        print(f"{added} searches added, {removed} removed again")
    for reason, count in reasons.most_common():
        if count:
            print(f"  left out: {count:6}  {reason}")


if __name__ == "__main__":
    main()
