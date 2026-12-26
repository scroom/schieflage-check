"""How visible is each group of channels, compared with how much it uploads?

    python -m schieflage.analysis.analyze --set A
    python -m schieflage.analysis.analyze --set A --mode combined --top 10 --no-shorts
    python -m schieflage.analysis.analyze --from 2027-03-01 --to 2027-04-25

--mode formal     parties consist of official channels only (v1_type, v2_party)
--mode combined   commentary channels with a clear preference are added (v3_leaning)
--mode media      only private news media, grouped by political orientation. The list is
                  study/media_orientation.csv, fixed in advance and taken from published
                  sources. Shares are shares among these media.

Columns of the result:
  share            share of all visible results
  weighted_share   the same, weighted by rank with 1/log2(rank + 1)
  ci_low, ci_high  95 % bootstrap interval; whole runs are drawn
  supply           share of the uploads in the same period
  factor           weighted_share / supply; 1 = as visible as its uploads suggest
  p, p_holm        bootstrap p-value, corrected for several groups (Holm)
  relevant         the whole interval of the factor is outside --relevance
  channels, top_channel_share   does a group depend on a single channel?

The table is printed and saved in data/results/ as CSV and JSON.
"""

import argparse
import csv
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .coding import read_csv
from .database import add_common_options, open_database, read_json


# --- Data -----------------------------------------------------------------

def group_of(channel_id, coding, scheme, mode):
    """Name of the group a channel belongs to."""
    labels = scheme["labels"]
    if not isinstance(channel_id, str):
        return labels["no_channel"]
    if channel_id not in coding:
        return labels["uncoded"]
    v1, v2, v3 = (coding[channel_id][name].strip() for name in ("v1_type", "v2_party", "v3_leaning"))
    if v1 in scheme["party_types"]:
        return scheme["parties"].get(v2, labels["unclear_party"])
    if v1 == scheme["commentary_type"] and mode == "combined":
        return scheme["parties"].get(v3, labels["unclear_party"]) if v3 not in ("", "0") else labels["no_leaning"]
    return scheme["types"].get(v1, labels["uncoded"])


def load_results(connection, args):
    """Visible results after all filters, with ranks renumbered up to --top."""
    data = pd.read_sql_query(
        "SELECT r.search_id, r.rank, r.item_type, r.channel_id, r.section, s.term, s.term_set, s.searched_at, "
        "s.run_id, u.station FROM results r JOIN searches s USING (search_id) JOIN runs u USING (run_id) "
        "WHERE s.status = 'ok' AND r.rank IS NOT NULL", connection)
    day = data.searched_at.str[:10]
    keep = pd.Series(True, index=data.index)
    if args.set:
        keep &= data.term_set == args.set
    if args.station:
        keep &= data.station == args.station
    if args.date_from:
        keep &= day >= args.date_from
    if args.date_to:
        keep &= day <= args.date_to
    if args.no_shorts:
        keep &= data.item_type != "short"
    if args.main_list_only:
        keep &= data.section.isna()
    data = data[keep].sort_values(["search_id", "rank"]).copy()
    data["rank"] = data.groupby("search_id").cumcount() + 1
    return data[data["rank"] <= args.top].copy()


def choose_supply_period(uploads, wanted):
    """Uploads of exactly one period. Periods are never added up: if they overlap,
    the same upload would count several times."""
    periods = sorted(set(zip(uploads.period_start, uploads.period_end)))
    if not wanted and len(periods) > 1:
        listing = "\n".join(f"  --supply-period {start} {end}" for start, end in periods)
        raise SystemExit(f"Uploads are stored for several periods. Please choose one:\n{listing}")
    if wanted and tuple(wanted) not in periods:
        raise SystemExit(f"No uploads are stored for {wanted[0]} to {wanted[1]}.")
    start, end = wanted or (periods[0] if periods else ("", ""))
    return uploads[(uploads.period_start == start) & (uploads.period_end == end)].copy()


def read_orientations(path):
    """Political orientation by channel ID. Every entry needs a source."""
    with open(path, encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    without_source = [row["channel_name"] for row in rows if not row["source"].strip()]
    if without_source:
        raise SystemExit(f"{path}: source missing for {', '.join(without_source)}")
    without_id = [row["channel_name"] for row in rows if not row["channel_id"].strip()]
    if without_id:
        print(f"Note: no channel ID yet, so never found: {', '.join(without_id)}\n")
    return {row["channel_id"]: row["orientation"] for row in rows if row["channel_id"].strip()}


# --- Statistics --------------------------------------------------------------

def rank_weight(rank):
    return 1 / np.log2(rank + 1)


def bootstrap_shares(data, groups, repetitions, seed):
    """Weighted share of each group and its bootstrap samples, drawing whole runs."""
    weights = data.assign(weight=rank_weight(data["rank"]))
    per_run = weights.pivot_table(index="run_id", columns="group", values="weight", aggfunc="sum", fill_value=0.0)
    matrix = per_run.reindex(columns=groups, fill_value=0.0).to_numpy()
    generator, runs = np.random.default_rng(seed), len(matrix)
    samples = np.empty((repetitions, len(groups)))
    for index in range(repetitions):
        drawn = matrix[generator.integers(0, runs, runs)]
        samples[index] = drawn.sum(axis=0) / drawn.sum()
    return matrix.sum(axis=0) / matrix.sum(), samples


def holm(p_values):
    """Holm's correction for testing several groups at once."""
    adjusted, running = np.empty(len(p_values)), 0.0
    for position, index in enumerate(np.argsort(p_values)):
        running = max(running, min(1.0, (len(p_values) - position) * p_values[index]))
        adjusted[index] = running
    return adjusted


def stability(data):
    """Mean Jaccard similarity of the channels in successive searches of the same
    term at the same station; 1 = always the same channels."""
    values = []
    for _, block in data.groupby(["term", "station"]):
        channels = [set(search.channel_id.dropna())
                    for _, search in block.sort_values("searched_at").groupby("search_id", sort=False)]
        values += [len(a & b) / len(a | b) for a, b in zip(channels, channels[1:]) if a | b]
    return float(np.mean(values)) if values else None


def factor_columns(share, samples, supply, relevance):
    factors = samples / supply
    low, high = np.percentile(factors, [2.5, 97.5])
    return {"factor": share / supply, "factor_low": low, "factor_high": high,
            "p": min(1.0, 2 * min((factors <= 1).mean(), (factors >= 1).mean())),
            "relevant": bool(high < relevance[0] or low > relevance[1])}


def build_table(data, uploads, args):
    """data and uploads need a column "group"."""
    groups = sorted(data.group.unique())
    shares, samples = bootstrap_shares(data, groups, args.repetitions, args.seed)
    simple = data.group.value_counts(normalize=True)
    supply = uploads.groupby("group").uploads.sum() / uploads.uploads.sum() if len(uploads) else {}
    by_channel = data.assign(weight=rank_weight(data["rank"])).groupby(["group", "channel_id"]).weight.sum()

    rows = []
    for index, group in enumerate(groups):
        low, high = np.percentile(samples[:, index], [2.5, 97.5])
        own = by_channel[group] if group in by_channel.index.get_level_values(0) else pd.Series(dtype=float)
        row = {"group": group, "share": simple[group], "weighted_share": shares[index], "ci_low": low,
               "ci_high": high, "supply": supply.get(group, np.nan), "channels": len(own),
               "top_channel_share": own.max() / own.sum() if len(own) else np.nan}
        if row["supply"] > 0:
            row.update(factor_columns(shares[index], samples[:, index], row["supply"], args.relevance))
        rows.append(row)
    table = pd.DataFrame(rows)
    if "p" in table:
        tested = table.p.notna()
        table.loc[tested, "p_holm"] = holm(table.loc[tested, "p"].to_numpy())
    return table.sort_values("weighted_share", ascending=False)


# --- Output --------------------------------------------------------------------

def describe(data, uploads, connection, args):
    return {
        "set": args.set or "all", "mode": args.mode, "top": args.top, "station": args.station or "all",
        "no_shorts": args.no_shorts, "main_list_only": args.main_list_only, "relevance": args.relevance,
        "period": [data.searched_at.min()[:10], data.searched_at.max()[:10]],
        "supply_period": sorted(set(uploads.period_start) | set(uploads.period_end)),
        "stations": int(data.station.nunique()), "runs": int(data.run_id.nunique()),
        "searches": int(data.search_id.nunique()), "results": len(data), "stability_jaccard": stability(data),
        "status_of_all_searches": dict(connection.execute("SELECT status, COUNT(*) FROM searches GROUP BY status")),
    }


def save(folder, name, meta, table):
    folder.mkdir(parents=True, exist_ok=True)
    table.to_csv(folder / f"{name}.csv", index=False)
    content = {"meta": meta, "table": json.loads(table.to_json(orient="records"))}
    (folder / f"{name}.json").write_text(json.dumps(content, ensure_ascii=False, indent=1), encoding="utf-8")


def parse_arguments():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_options(parser)
    parser.add_argument("--coding", type=Path, help="default: channels_final.csv in data/coding")
    parser.add_argument("--scheme", type=Path, default=Path("study/coding_scheme.json"))
    parser.add_argument("--set", help="term set, for example A")
    parser.add_argument("--mode", choices=["formal", "combined", "media"], default="formal")
    parser.add_argument("--media", type=Path, default=Path("study/media_orientation.csv"))
    parser.add_argument("--station")
    parser.add_argument("--from", dest="date_from", metavar="DATE")
    parser.add_argument("--to", dest="date_to", metavar="DATE")
    parser.add_argument("--supply-period", nargs=2, metavar=("FROM", "TO"),
                        help="needed if uploads are stored for several periods")
    parser.add_argument("--top", type=int, default=20)
    parser.add_argument("--no-shorts", action="store_true")
    parser.add_argument("--main-list-only", action="store_true", help='leave out shelves like "Top news"')
    parser.add_argument("--relevance", type=float, nargs=2, default=[0.8, 1.25], metavar=("LOW", "HIGH"))
    parser.add_argument("--repetitions", type=int, default=2000, help="bootstrap samples")
    parser.add_argument("--seed", type=int, default=1)
    return parser.parse_args()


def main():
    args = parse_arguments()
    connection, scheme = open_database(args.data), read_json(args.scheme)
    data = load_results(connection, args)
    if data.empty:
        raise SystemExit("There is no data for this selection.")
    uploads = choose_supply_period(pd.read_sql_query("SELECT * FROM uploads", connection), args.supply_period)
    if args.mode == "media":
        orientations = read_orientations(args.media)
        for frame in (data, uploads):
            frame["group"] = frame.channel_id.map(orientations)
        data, uploads = data[data.group.notna()], uploads[uploads.group.notna()]
        if data.empty:
            raise SystemExit("None of the media on the list was visible.")
    else:
        coding = read_csv(args.coding or args.data / "coding" / "channels_final.csv")
        for frame in (data, uploads):
            frame["group"] = [group_of(channel_id, coding, scheme, args.mode) for channel_id in frame.channel_id]

    table, meta = build_table(data, uploads, args), describe(data, uploads, connection, args)
    pd.set_option("display.width", 200)
    print(json.dumps(meta, ensure_ascii=False, indent=1))
    print(table.to_string(index=False, float_format=lambda value: f"{value:.3f}"))
    if uploads.empty:
        print('\nNote: no uploads stored, so there is no factor. Run "enrich uploads" first.')
    name = f"{args.set or 'all'}_{args.mode}_top{args.top}"
    save(args.data / "results", name, meta, table)
    print(f"\nSaved: {args.data / 'results' / name}.csv and .json")


if __name__ == "__main__":
    main()
