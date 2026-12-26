"""Auswertung: Sichtbarkeitsanteile, Angebotsanteile und Sichtbarkeitsfaktor.

    python analyze.py --set A
    python analyze.py --set A --mode kombiniert --top 10 --no-shorts
    python analyze.py --set B --location home --from 2026-11-02 --to 2026-12-20

Gruppen:
  --mode formal      Parteien nur über formale Zugehörigkeit (V1 = 1–3, V2)
  --mode kombiniert  zusätzlich Kommentarkanäle mit erkennbarer Präferenz (V1 = 4, V3)

Ausgabe: Tabelle im Terminal und results/<set>_<mode>.csv/.json für die Website.
"""

import argparse
import json
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

PARTEIEN = {"1": "CDU", "2": "CSU", "3": "SPD", "4": "Grüne", "5": "AfD",
            "6": "Die Linke", "7": "FDP", "8": "BSW", "9": "Sonstige Partei"}
TYPEN = {"4": "Kommentar/Aktivismus", "5": "Journalistisch privat",
         "6": "Öffentlich-rechtlich", "7": "Institution", "8": "Bildung/Erklär",
         "9": "Sonstiges", "99": "Nicht codierbar"}


def group_of(row, mode):
    """Gruppe eines Kanals aus seiner Codierung (row) bestimmen."""
    if row is None:
        return "Nicht codiert"
    v1, v2, v3 = row["v1_typ"].strip(), row["v2_partei"].strip(), row["v3_praeferenz"].strip()
    if v1 in ("1", "2", "3"):
        return PARTEIEN.get(v2, "Partei unklar")
    if v1 == "4" and mode == "kombiniert":
        if v3 and v3 != "0":
            return PARTEIEN.get(v3, "Partei unklar")
        return "Kommentar ohne Präferenz"
    return TYPEN.get(v1, "Nicht codiert")


def rank_weight(rank):
    return 1 / np.log2(rank + 1)


def choose_supply_period(uploads, wanted):
    """Uploads genau eines Zeitraums auswählen. Mehrere Zeiträume dürfen nie
    addiert werden: Überschneiden sie sich, zählt derselbe Upload mehrfach."""
    periods = sorted(set(zip(uploads.period_start, uploads.period_end)))
    if wanted:
        if tuple(wanted) not in periods:
            raise SystemExit(f"Kein Upload-Zeitraum {wanted[0]} bis {wanted[1]} gespeichert.")
        chosen = tuple(wanted)
    elif len(periods) > 1:
        listing = "\n".join(f"  --supply-period {start} {end}" for start, end in periods)
        raise SystemExit("Mehrere Upload-Zeiträume gespeichert. Bitte einen auswählen:\n" + listing)
    else:
        return uploads
    return uploads[(uploads.period_start == chosen[0]) & (uploads.period_end == chosen[1])].copy()


def load(settings, args):
    connection = sqlite3.connect(settings["database"])
    query = """
        SELECT r.search_id, r.rank, r.item_type, r.channel_id, r.section,
               s.term, s.term_set, s.searched_at, s.status, s.run_id, u.location
        FROM results r
        JOIN searches s ON s.search_id = r.search_id
        JOIN runs u ON u.run_id = s.run_id
        WHERE s.status = 'ok' AND r.rank IS NOT NULL
    """
    data = pd.read_sql_query(query, connection)
    uploads = pd.read_sql_query("SELECT channel_id, n_uploads, period_start, period_end "
                                "FROM uploads", connection)
    status = pd.read_sql_query("SELECT status, COUNT(*) AS n FROM searches GROUP BY status",
                               connection)
    connection.close()
    uploads = choose_supply_period(uploads, args.supply_period)

    if args.set:
        data = data[data.term_set == args.set]
    if args.location:
        data = data[data.location == args.location]
    if args.date_from:
        data = data[data.searched_at.str[:10] >= args.date_from]
    if args.date_to:
        data = data[data.searched_at.str[:10] <= args.date_to]
    if args.no_shorts:
        data = data[data.item_type != "short"]
    if args.main_list_only:
        data = data[data.section.isna()]
    # Rang nach dem Filtern neu vergeben, dann auf Top-N kürzen
    data = data.sort_values(["search_id", "rank"]).copy()
    data["rank"] = data.groupby("search_id").cumcount() + 1
    data = data[data["rank"] <= args.top]
    return data, uploads, status


def bootstrap_shares(data, groups, reps, seed):
    """Rangegewichtete Anteile je Gruppe; Bootstrap über ganze Messläufe."""
    data = data.assign(w=rank_weight(data["rank"]))
    per_run = data.pivot_table(index="run_id", columns="group", values="w",
                               aggfunc="sum", fill_value=0.0).reindex(columns=groups,
                                                                      fill_value=0.0)
    matrix = per_run.to_numpy()
    point = matrix.sum(axis=0) / matrix.sum()
    rng = np.random.default_rng(seed)
    n_runs = matrix.shape[0]
    samples = np.empty((reps, len(groups)))
    for index in range(reps):
        pick = matrix[rng.integers(0, n_runs, n_runs)]
        samples[index] = pick.sum(axis=0) / pick.sum()
    return point, samples


def holm(p_values):
    order = np.argsort(p_values)
    adjusted = np.empty(len(p_values))
    running = 0.0
    for position, index in enumerate(order):
        value = min(1.0, (len(p_values) - position) * p_values[index])
        running = max(running, value)
        adjusted[index] = running
    return adjusted


def stability(data):
    """Mittlere Jaccard-Ähnlichkeit der Kanalmengen aufeinanderfolgender
    Suchen desselben Begriffs am selben Standort."""
    values = []
    for _, block in data.groupby(["term", "location"]):
        sets = [set(g.channel_id.dropna()) for _, g in block.sort_values("searched_at")
                .groupby("search_id", sort=False)]
        for first, second in zip(sets, sets[1:]):
            if first or second:
                values.append(len(first & second) / len(first | second))
    return float(np.mean(values)) if values else None


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--coding", default="codebook/channels_final.csv")
    parser.add_argument("--set", help="Begriffsset, z. B. A")
    parser.add_argument("--mode", choices=["formal", "kombiniert"], default="formal")
    parser.add_argument("--location")
    parser.add_argument("--from", dest="date_from")
    parser.add_argument("--to", dest="date_to")
    parser.add_argument("--supply-period", nargs=2, metavar=("VON", "BIS"),
                        help="Zeitraum der Upload-Baseline, nötig bei mehreren gespeicherten")
    parser.add_argument("--top", type=int, default=20)
    parser.add_argument("--no-shorts", action="store_true")
    parser.add_argument("--main-list-only", action="store_true",
                        help="Bereiche wie 'Top-News', 'Shorts', 'Neueste Videos von ...' ausschließen")
    parser.add_argument("--reps", type=int, default=2000, help="Bootstrap-Wiederholungen")
    parser.add_argument("--relevanz", type=float, nargs=2, default=[0.8, 1.25],
                        metavar=("UNTEN", "OBEN"),
                        help="Faktor gilt nur als relevant, wenn das ganze KI außerhalb liegt")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--out", default="results")
    args = parser.parse_args()

    settings = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    data, uploads, status = load(settings, args)
    if data.empty:
        raise SystemExit("Keine Daten für diese Auswahl.")

    coding_table = pd.read_csv(args.coding, dtype=str).fillna("")
    coding = {row["channel_id"]: row for row in coding_table.to_dict("records")}

    def lookup(channel_id):
        if not isinstance(channel_id, str):
            return "Ohne Kanal-ID"
        return group_of(coding.get(channel_id), args.mode)

    data["group"] = data.channel_id.map(lookup)
    groups = sorted(data.group.unique())

    point, samples = bootstrap_shares(data, groups, args.reps, args.seed)
    simple = data.group.value_counts(normalize=True).reindex(groups, fill_value=0.0)

    # Angebotsanteil A_c aus der Upload-Baseline
    supply = pd.Series(dtype=float)
    if not uploads.empty:
        uploads["group"] = uploads.channel_id.map(lookup)
        supply = uploads.groupby("group").n_uploads.sum()
        supply = supply / supply.sum()

    # Wie stark hängt eine Gruppe an einem einzelnen Kanal? Ein hoher Wert
    # heißt: Der Befund beschreibt vor allem diesen einen Kanal.
    weighted = data.assign(w=rank_weight(data["rank"]))
    by_channel = weighted.groupby(["group", "channel_id"]).w.sum()
    top_channel = (by_channel.groupby(level=0).max() / by_channel.groupby(level=0).sum())
    n_channels = data.groupby("group").channel_id.nunique()

    rows = []
    for index, group in enumerate(groups):
        low, high = np.percentile(samples[:, index], [2.5, 97.5])
        row = {"gruppe": group, "anteil_einfach": simple[group], "anteil_gewichtet": point[index],
               "ki_unten": low, "ki_oben": high, "angebotsanteil": supply.get(group, np.nan),
               "kanaele": int(n_channels.get(group, 0)),
               "anteil_staerkster_kanal": top_channel.get(group, np.nan)}
        if row["angebotsanteil"] and row["angebotsanteil"] > 0:
            factors = samples[:, index] / row["angebotsanteil"]
            row["faktor"] = point[index] / row["angebotsanteil"]
            row["faktor_ki_unten"], row["faktor_ki_oben"] = np.percentile(factors, [2.5, 97.5])
            row["p_boot"] = min(1.0, 2 * min((factors <= 1).mean(), (factors >= 1).mean()))
            row["relevant"] = bool(row["faktor_ki_oben"] < args.relevanz[0]
                                   or row["faktor_ki_unten"] > args.relevanz[1])
        rows.append(row)
    table = pd.DataFrame(rows)
    if "p_boot" in table and table.p_boot.notna().any():
        mask = table.p_boot.notna()
        table.loc[mask, "p_holm"] = holm(table.loc[mask, "p_boot"].to_numpy())
    table = table.sort_values("anteil_gewichtet", ascending=False)

    meta = {
        "set": args.set or "alle", "modus": args.mode, "top": args.top,
        "ohne_shorts": args.no_shorts, "nur_hauptliste": args.main_list_only,
        "standort": args.location or "alle", "relevanzbereich": args.relevanz,
        "zeitraum": [data.searched_at.min()[:10], data.searched_at.max()[:10]],
        "zeitraum_angebot": sorted(set(uploads.period_start) | set(uploads.period_end)),
        "messlaeufe": int(data.run_id.nunique()), "suchen": int(data.search_id.nunique()),
        "ergebnisse": int(len(data)), "stabilitaet_jaccard": stability(data),
        "status_alle_suchen": dict(zip(status.status, status.n.astype(int))),
    }

    pd.set_option("display.width", 160)
    print(json.dumps(meta, ensure_ascii=False, indent=1))
    print(table.to_string(index=False, float_format=lambda v: f"{v:.3f}"))
    if supply.empty:
        print("\nHinweis: Keine Upload-Baseline – erst 'python enrich.py uploads' ausführen.")

    out = Path(args.out)
    out.mkdir(exist_ok=True)
    name = f"{args.set or 'alle'}_{args.mode}_top{args.top}"
    table.to_csv(out / f"{name}.csv", index=False)
    (out / f"{name}.json").write_text(json.dumps(
        {"meta": meta, "tabelle": json.loads(table.to_json(orient="records"))},
        ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nGespeichert: {out / name}.csv/.json")


if __name__ == "__main__":
    main()
