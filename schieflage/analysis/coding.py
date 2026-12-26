"""Channel coding: who runs a channel, and which side does it take?

Two people code independently; the codes are defined in study/coding_scheme.json.

    python -m schieflage.analysis.coding export --coder A
        Writes data/coding/todo_A.csv with all channels person A has not coded
        yet: in random order and WITHOUT any hint of their visibility, so that
        coding stays blind. Fill it in and collect the rows in coder_A.csv.

    python -m schieflage.analysis.coding agreement data/coding/coder_A.csv data/coding/coder_B.csv
        Krippendorff's alpha (nominal) for each variable, and all differences.

    python -m schieflage.analysis.coding merge data/coding/coder_A.csv data/coding/coder_B.csv
        Adds matching codes to channels_final.csv and lists the rest in
        conflicts.csv. Settle those together and enter the result in
        channels_final.csv; existing rows there are never changed.

v1_type: kind of channel. v2_party: party of official channels. v3_leaning:
party preferred by commentary channels, 0 = none. Empty = does not apply.
"""

import argparse
import csv
import os
import random
import sys
from collections import Counter
from itertools import permutations
from pathlib import Path

from .database import add_common_options, open_database

FIELDS = ["channel_id", "channel_name", "coder", "v1_type", "v2_party", "v3_leaning",
          "i1", "i2", "i3", "i4", "v4_confidence", "v5_evidence", "note", "coded_on"]
VARIABLES = ["v1_type", "v2_party", "v3_leaning"]


def read_csv(path):
    with open(path, encoding="utf-8", newline="") as handle:
        return {row["channel_id"]: row for row in csv.DictReader(handle) if row["channel_id"]}


def write_csv(path, rows):
    draft = Path(f"{path}.new")  # write first, then rename: never a half-written file
    with open(draft, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    os.replace(draft, path)


def codes(row):
    return tuple((row[variable] or "").strip() for variable in VARIABLES)


def krippendorff_alpha(units):
    """Nominal alpha. units: one list of values per channel, missing values left out."""
    coincidences = Counter()
    for values in units:
        for first, second in permutations(values, 2):
            coincidences[first, second] += 1 / (len(values) - 1)
    totals = Counter()
    for (value, _), weight in coincidences.items():
        totals[value] += weight
    n = sum(totals.values())
    if n <= 1:
        return None
    observed = sum(weight for (a, b), weight in coincidences.items() if a != b)
    expected = sum(totals[a] * totals[b] for a in totals for b in totals if a != b)
    return 1 - (n - 1) * observed / expected if expected else 1.0  # everything the same: no variance


def export(connection, folder, coder):
    todo_path, done_path = folder / f"todo_{coder}.csv", folder / f"coder_{coder}.csv"
    if todo_path.exists() and any(any(codes(row)) for row in read_csv(todo_path).values()):
        sys.exit(f"{todo_path} already contains codes. Move them to {done_path} or rename the file first.")
    done = read_csv(done_path) if done_path.exists() else {}
    channels = connection.execute("SELECT channel_id, MAX(channel_name) FROM results "
                                  "WHERE channel_id IS NOT NULL GROUP BY channel_id")
    todo = [{"channel_id": channel_id, "channel_name": name, "coder": coder}
            for channel_id, name in channels if channel_id not in done]
    random.shuffle(todo)
    folder.mkdir(parents=True, exist_ok=True)
    write_csv(todo_path, todo)
    print(f"{len(todo)} channels to code: {todo_path}")
    print("Channel page: https://www.youtube.com/channel/<channel_id>")


def agreement(path_a, path_b):
    coder_a, coder_b = read_csv(path_a), read_csv(path_b)
    common = sorted(set(coder_a) & set(coder_b))
    print(f"Channels coded by both: {len(common)}")
    for position, variable in enumerate(VARIABLES):
        units = [[code for code in (codes(coder_a[c])[position], codes(coder_b[c])[position]) if code]
                 for c in common]
        alpha = krippendorff_alpha(units)
        pairs = sum(len(values) == 2 for values in units)
        print(f"  {variable:11} alpha = {'n/a' if alpha is None else format(alpha, '.3f')}  ({pairs} pairs)")
    print("\nDifferences:")
    for channel_id in common:
        differences = [f"{variable}: {a or '-'} / {b or '-'}" for variable, a, b
                       in zip(VARIABLES, codes(coder_a[channel_id]), codes(coder_b[channel_id])) if a != b]
        if differences:
            print(f"  {channel_id}  {coder_a[channel_id]['channel_name']}: {', '.join(differences)}")


def merge(path_a, path_b, folder):
    folder.mkdir(parents=True, exist_ok=True)
    coder_a, coder_b = read_csv(path_a), read_csv(path_b)
    final_path = folder / "channels_final.csv"
    final = read_csv(final_path) if final_path.exists() else {}
    already, conflicts, outdated = len(final), [], []
    for channel_id in sorted(set(coder_a) & set(coder_b)):
        a, b = coder_a[channel_id], coder_b[channel_id]
        if channel_id in final:  # decided before, by agreement or by hand
            if codes(a) == codes(b) != codes(final[channel_id]):
                outdated.append(channel_id)
        elif codes(a) == codes(b):
            final[channel_id] = dict(a, coder="A+B")
        else:
            conflicts += [a, b]
    write_csv(final_path, final.values())
    write_csv(folder / "conflicts.csv", conflicts)
    print(f"Decided before: {already}  new agreements: {len(final) - already}  conflicts: {len(conflicts) // 2}  "
          f"coded by one person only: {len(set(coder_a) ^ set(coder_b))}")
    if outdated:
        print("Both coders now agree on something else than channels_final.csv: " + ", ".join(outdated)
              + "\nTo take it over, delete these rows there and merge again.")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_options(parser)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("export").add_argument("--coder", required=True, help="initials of the coder")
    for name in ("agreement", "merge"):
        command = commands.add_parser(name)
        command.add_argument("coder_a", type=Path)
        command.add_argument("coder_b", type=Path)
    args = parser.parse_args()
    folder = args.data / "coding"
    if args.command == "export":
        export(open_database(args.data), folder, args.coder)
    elif args.command == "agreement":
        agreement(args.coder_a, args.coder_b)
    else:
        merge(args.coder_a, args.coder_b, folder)


if __name__ == "__main__":
    main()
