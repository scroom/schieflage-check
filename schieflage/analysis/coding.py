"""Channel coding: turn the ratings into one code per channel.

    python -m schieflage.analysis.coding            # after copying the server's archive
    python -m schieflage.analysis.coding --trial    # how well did the trial work?

Several people rate every channel on the server, independently of each other. This
program recalculates the hash chain of the ratings, applies the rules of
core/rating.py and takes the majority. It prints how well the raters agreed
(Krippendorff's alpha) and writes data/coding/channels_final.csv. Nothing is entered
by hand: the file can be made again from the archive at any time.

v1_type: kind of channel. v2_party: party of official channels. v3_leaning:
party a commentary channel is close to, 0 = none. Empty = does not apply.
"""

import argparse
import csv
import json
import os
from collections import Counter, defaultdict
from itertools import permutations
from pathlib import Path

from ..core.chain import check_ratings
from ..core.rating import Code, code_of, majority, preset_channels, questions_version, read_scheme
from .database import add_common_options
from .import_server import open_archive

FIELDS = ["channel_id", "channel_name", *Code._fields, "ratings", "decided_by"]
ENOUGH_AGREEMENT = {"v1_type": 0.8, "v2_party": 0.8, "v3_leaning": 0.67}  # limits of the study design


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


def read_ratings(archive, scheme, trial):
    """{channel_id: answers that count}: those of the latest round, at most as many as
    needed, the earliest first. Stops if anything was changed later."""
    problems, last_sealed = check_ratings(archive)
    if problems:
        raise SystemExit("STOPPED, nothing was calculated:\n" + "\n".join(problems[:5]))
    rounds = dict(archive.execute("SELECT channel_id, 1 + COUNT(*) FROM reopened GROUP BY channel_id").fetchall())
    ratings = defaultdict(list)
    for row in archive.execute("SELECT * FROM ratings WHERE trial = ? AND number <= ? ORDER BY number",
                               (int(trial), last_sealed)):
        counted = ratings[row["channel_id"]]
        if row["round"] == rounds.get(row["channel_id"], 1) and (trial or len(counted) < scheme["ratings_per_channel"]):
            counted.append(json.loads(row["answers"]))
    return {channel_id: answers for channel_id, answers in ratings.items() if answers}


def agreement(ratings, scheme):
    """Krippendorff's alpha for each variable and each criterion: {name: (alpha, channels)}."""
    units = defaultdict(list)
    for answers in ratings.values():
        codes = [code_of(answer, scheme) for answer in answers]
        for variable in Code._fields:
            units[variable].append([value for value in (getattr(code, variable) for code in codes) if value])
        for number, _ in scheme["criteria"]:
            units[f"criterion {number}"].append([answer["criteria"][number]["party"] for answer in answers
                                                 if "criteria" in answer])
    comparable = {name: [values for values in lists if len(values) > 1] for name, lists in units.items()}
    return {name: (krippendorff_alpha(lists), len(lists)) for name, lists in comparable.items()}


def decide(ratings, names, scheme):
    """One row per channel: from a published list, or by the majority of complete ratings."""
    rows = [{"channel_id": channel_id, "channel_name": name, **code._asdict(), "decided_by": "published list"}
            for channel_id, (name, code) in preset_channels(scheme).items()]
    for channel_id, answers in ratings.items():
        if len(answers) >= scheme["ratings_per_channel"]:
            code = majority([code_of(answer, scheme) for answer in answers], scheme)
            rows.append({"channel_id": channel_id, "channel_name": names[channel_id], **code._asdict(),
                         "ratings": len(answers), "decided_by": "majority"})
    return rows


def print_differences(ratings, names, scheme):
    print("\nDifferent codes (type/party/leaning):")
    for channel_id, answers in ratings.items():
        codes = ["/".join(value or "-" for value in code_of(answer, scheme)) for answer in answers]
        if len(set(codes)) > 1:
            print(f"  {names[channel_id][:30]:30}  {'  '.join(codes)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_options(parser)
    parser.add_argument("--trial", action="store_true", help="only look at the trial, write nothing")
    args = parser.parse_args()
    scheme, archive = read_scheme(), open_archive(args.data / "server")
    names = dict(archive.execute("SELECT channel_id, name FROM channels").fetchall())
    ratings = read_ratings(archive, scheme, args.trial)
    archive.close()

    print(f"{len(names)} channels on the list, {len(ratings)} with {'trial ' if args.trial else ''}ratings")
    if any(answer["questions"] != questions_version(scheme) for answers in ratings.values() for answer in answers):
        print("ATTENTION: some answers belong to an earlier version of the questions.")
    for name, (alpha, channels) in agreement(ratings, scheme).items():
        limit = f"  needed: {ENOUGH_AGREEMENT[name]}" if name in ENOUGH_AGREEMENT else ""
        print(f"  {name:12} alpha = {'n/a' if alpha is None else format(alpha, '.3f'):5}  ({channels} channels){limit}")
    print_differences(ratings, names, scheme)
    if not args.trial:
        rows = decide(ratings, names, scheme)
        path = args.data / "coding" / "channels_final.csv"
        path.parent.mkdir(parents=True, exist_ok=True)
        write_csv(path, rows)
        print(f"\n{len(rows)} channels decided, {sum(row['v1_type'] == scheme['undecided_type'] for row in rows)} "
              f"of them without a majority: {path}")


if __name__ == "__main__":
    main()
