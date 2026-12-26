"""Recalculate all ranks from the stored packages, for example after the parser was improved.

    python -m schieflage.analysis.reprocess --dry-run    # only show what would change
    python -m schieflage.analysis.reprocess
"""

import argparse

from ..core.package import load_package, rank_package
from ..core.ranking import core_version, status_for
from .database import add_common_options, insert_results, open_database, read_json


def stored_ranks(connection, search_id):
    return connection.execute("SELECT position, rank, item_type, video_id FROM results WHERE search_id = ? "
                              "ORDER BY position", (search_id,)).fetchall()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_options(parser)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    plan, connection = read_json(args.plan), open_database(args.data)

    changed = total = 0
    for search_id, run_id, term, consent, sha256 in connection.execute(
            "SELECT search_id, run_id, term, consent, sha256 FROM searches").fetchall():
        package = load_package(args.data / "server", sha256)
        if not package["page"]:
            continue
        total += 1
        ranking = rank_package(package, plan["top_n"])
        new_ranks = [(e["position"], e["rank"], e["item_type"], e["video_id"]) for e in ranking.entries]
        if new_ranks != stored_ranks(connection, search_id):
            changed += 1
            print(f"{run_id}  {term}: ranks change")
        connection.execute("DELETE FROM results WHERE search_id = ?", (search_id,))
        insert_results(connection, search_id, ranking.entries)
        connection.execute(
            "UPDATE searches SET visible = ?, hidden = ?, status = ?, error = ?, core_version = ? WHERE search_id = ?",
            (ranking.visible, ranking.hidden, status_for(consent, ranking.visible, plan["min_results"]),
             ranking.note, core_version(), search_id))
    if args.dry_run:
        connection.rollback()
    else:
        connection.commit()
    print(f"{total} searches recalculated, {changed} with different ranks"
          + (" (dry run, nothing stored)" if args.dry_run else ". Now run enrich videos again."))


if __name__ == "__main__":
    main()
