"""Print the results of a run so that they can be compared with the screenshots.

    python -m schieflage.analysis.show_run                 # the latest run
    python -m schieflage.analysis.show_run --term Politik
"""

import argparse

from .database import add_common_options, open_database


def shorten(text, width):
    text = text or "-"
    return text if len(text) <= width else text[:width - 1] + "…"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_options(parser)
    parser.add_argument("--run", help="run_id, otherwise the latest run")
    parser.add_argument("--term", help="only this search term")
    args = parser.parse_args()

    connection = open_database(args.data)
    latest = connection.execute("SELECT run_id FROM runs ORDER BY started_at DESC LIMIT 1").fetchone()
    if latest is None:
        raise SystemExit("There are no runs in the database yet.")
    run_id = args.run or latest[0]
    print(f"Run {run_id}\n")

    searches = connection.execute(
        "SELECT search_id, term, status, consent, visible, hidden, error FROM searches "
        "WHERE run_id = ? AND (? IS NULL OR term = ?) ORDER BY searched_at", (run_id, args.term, args.term))
    for search_id, term, status, consent, visible, hidden, error in searches.fetchall():
        print(f"=== {term}  |  {status}  |  consent: {consent}  |  {visible} visible, {hidden} hidden")
        if error:
            print(f"    {error}")
        for rank, item_type, channel, title, section in connection.execute(
                "SELECT rank, item_type, channel_name, title, section FROM results WHERE search_id = ? "
                "ORDER BY position", (search_id,)):
            print(f"    {rank or '·':>4}  {item_type:7} {shorten(channel, 28):28} {shorten(title, 55):55} "
                  f"{section or ''}")
        print()
    print("Rank · = not visible on the page (collapsed or hidden in a carousel)")


if __name__ == "__main__":
    main()
