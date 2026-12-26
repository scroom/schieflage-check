"""Does the hidden browser measure the same as a visible one? Evaluates comparison runs.

    python -m schieflage.analysis.compare_series FOLDER    # measurement folder of the app

For every term the app searches three times at once: hidden, visible1, visible2.
The yardstick is the distance between the two visible ones, that is how much
YouTube varies by itself. Hidden measuring is equivalent if it is not further
away from them on average.
"""

import argparse
import gzip
import json
from collections import defaultdict
from itertools import combinations
from pathlib import Path

from ..core.page_parser import parse_page
from ..core.ranking import rank_entries

SERIES = ("visible1", "visible2", "hidden")


def results(folder, search, top_n):
    page = json.loads(gzip.decompress((folder / search["page_file"]).read_bytes()))
    measurement = json.loads((folder / search["visibility_file"]).read_text(encoding="utf-8"))
    return [entry["video_id"] or entry["channel_id"]
            for entry in rank_entries(parse_page(page), measurement, top_n).entries if entry["rank"]]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    folder = parser.parse_args().folder

    pairs = defaultdict(list)
    for path in sorted((folder / "runs").glob("*.json")):
        run = json.loads(path.read_text(encoding="utf-8"))
        if run["kind"] != "comparison":
            continue
        print(f"\n{run['run']}  ({run['outcome']})")
        by_term = defaultdict(dict)
        for search in run["searches"]:
            if search["status"] == "ok":
                by_term[search["term"]][search["series"]] = results(folder, search, run["limits"]["top_n"])
        for term, lists in by_term.items():
            parts = []
            for a, b in combinations(SERIES, 2):
                if a in lists and b in lists:
                    shared = len(set(lists[a]) & set(lists[b]))
                    same_rank = sum(x == y for x, y in zip(lists[a], lists[b]))
                    pairs[a, b].append((shared, same_rank))
                    parts.append(f"{a}/{b}: {shared:2} shared, {same_rank:2} same rank")
            print(f"  {term:24} " + " | ".join(parts))

    print("\nMeans")
    for (a, b), values in pairs.items():
        shared, same_rank = (sum(column) / len(values) for column in zip(*values))
        print(f"  {a}/{b}: {shared:.1f} shared, {same_rank:.1f} same rank  (n = {len(values)})")


if __name__ == "__main__":
    main()
