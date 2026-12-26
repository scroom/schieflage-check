"""Kanalcodierung: Codierlisten erzeugen, Reliabilität messen, zusammenführen.

    python coding.py export --coder A
        Schreibt codebook/todo_A.csv mit allen Kanälen, die Person A noch nicht
        codiert hat – zufällig sortiert und OHNE Angaben zur Sichtbarkeit,
        damit die Codierung blind erfolgt.

    python coding.py alpha codebook/coder_A.csv codebook/coder_B.csv
        Krippendorffs Alpha (nominal) für V1, V2, V3 und Liste der Abweichungen.

    python coding.py merge codebook/coder_A.csv codebook/coder_B.csv
        Ergänzt codebook/channels_final.csv um übereinstimmende Codes und
        schreibt codebook/konflikte.csv (zu klären; danach Ergebnis in final
        eintragen). Vorhandene Zeilen in channels_final.csv bleiben unverändert.

Codes siehe Codebuch: V1 1–9/99, V2 und V3 1–9 (V3 zusätzlich 0).
Leere Felder gelten als "nicht anwendbar".
"""

import argparse
import csv
import os
import random
import sys
from collections import Counter
from itertools import permutations
from pathlib import Path

import yaml

import db

FIELDS = ["channel_id", "channel_name", "coder", "v1_typ", "v2_partei", "v3_praeferenz",
          "i1", "i2", "i3", "i4", "v4_sicherheit", "v5_belege", "notiz", "codiert_am"]
VARIABLES = ["v1_typ", "v2_partei", "v3_praeferenz"]


def read_csv(path):
    with open(path, encoding="utf-8", newline="") as handle:
        return {row["channel_id"]: row for row in csv.DictReader(handle) if row["channel_id"]}


def write_csv(path, rows, fields):
    # Erst daneben schreiben, dann umbenennen: nie eine halb geschriebene Datei
    draft = Path(f"{path}.neu")
    with open(draft, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    os.replace(draft, path)


def same_codes(a, b):
    return all(a[v].strip() == b[v].strip() for v in VARIABLES)


def krippendorff_alpha_nominal(units):
    """units: Liste von Wertelisten je Einheit (fehlende Werte weglassen).
    Einheiten mit weniger als zwei Werten zählen nicht."""
    coincidences = Counter()
    for values in units:
        m = len(values)
        if m < 2:
            continue
        for a, b in permutations(range(m), 2):
            coincidences[(values[a], values[b])] += 1 / (m - 1)
    totals = Counter()
    for (c, _), weight in coincidences.items():
        totals[c] += weight
    n = sum(totals.values())
    if n <= 1:
        return None
    observed = sum(w for (c, k), w in coincidences.items() if c != k)
    expected = sum(totals[c] * totals[k] for c in totals for k in totals if c != k)
    if expected == 0:
        return 1.0  # alle Werte gleich: keine Varianz
    return 1 - (n - 1) * observed / expected


def command_export(settings, coder):
    connection = db.connect(settings["database"])
    pool = connection.execute(
        "SELECT channel_id, MAX(channel_name) FROM results WHERE channel_id IS NOT NULL "
        "GROUP BY channel_id").fetchall()
    done_path = Path(f"codebook/coder_{coder}.csv")
    done = read_csv(done_path) if done_path.exists() else {}
    todo = [{"channel_id": cid, "channel_name": name, "coder": coder}
            for cid, name in pool if cid not in done]
    random.shuffle(todo)
    out = Path(f"codebook/todo_{coder}.csv")
    if out.exists() and any((row["v1_typ"] or "").strip() for row in read_csv(out).values()):
        sys.exit(f"{out} enthält schon Codierungen. Bitte zuerst nach {done_path} übernehmen "
                 "oder die Datei umbenennen.")
    write_csv(out, todo, FIELDS)
    print(f"{len(todo)} Kanäle zu codieren -> {out}")
    print("Kanalseite: https://www.youtube.com/channel/<channel_id>")


def command_alpha(path_a, path_b):
    coder_a, coder_b = read_csv(path_a), read_csv(path_b)
    common = sorted(set(coder_a) & set(coder_b))
    print(f"Gemeinsam codierte Kanäle: {len(common)}")
    for variable in VARIABLES:
        units = []
        for cid in common:
            values = [row[variable].strip() for row in (coder_a[cid], coder_b[cid])
                      if row[variable].strip()]
            units.append(values)
        alpha = krippendorff_alpha_nominal(units)
        pairs = sum(1 for values in units if len(values) == 2)
        shown = "n. b." if alpha is None else f"{alpha:.3f}"
        print(f"  {variable:15} alpha = {shown:6}  ({pairs} Paare)")

    print("\nAbweichungen:")
    for cid in common:
        diffs = [v for v in VARIABLES if coder_a[cid][v].strip() != coder_b[cid][v].strip()]
        if diffs:
            name = coder_a[cid]["channel_name"]
            detail = ", ".join(f"{v}: {coder_a[cid][v] or '-'} / {coder_b[cid][v] or '-'}"
                               for v in diffs)
            print(f"  {cid}  {name}: {detail}")


def command_merge(path_a, path_b, outdir):
    coder_a, coder_b = read_csv(path_a), read_csv(path_b)
    Path(outdir).mkdir(exist_ok=True)
    final_path = Path(outdir) / "channels_final.csv"
    final = read_csv(final_path) if final_path.exists() else {}
    decided = len(final)
    added, conflicts, differing = 0, [], []
    for cid in sorted(set(coder_a) & set(coder_b)):
        a, b = coder_a[cid], coder_b[cid]
        if cid in final:  # schon entschieden, von Hand oder durch Übereinstimmung
            if same_codes(a, b) and not same_codes(a, final[cid]):
                differing.append(cid)
        elif same_codes(a, b):
            final[cid] = dict(a, coder="A+B")
            added += 1
        else:
            conflicts += [a, b]
    write_csv(final_path, final.values(), FIELDS)
    write_csv(Path(outdir) / "konflikte.csv", conflicts, FIELDS)
    only_one = set(coder_a) ^ set(coder_b)
    print(f"Schon entschieden: {decided}  neu übereinstimmend: {added}  "
          f"Konflikte: {len(conflicts) // 2}  nur einfach codiert: {len(only_one)}")
    if differing:
        print("Beide Personen codieren inzwischen anders als channels_final.csv: "
              + ", ".join(differing) + "\nZum Übernehmen die Zeile dort löschen und merge wiederholen.")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["export", "alpha", "merge"])
    parser.add_argument("files", nargs="*")
    parser.add_argument("--coder", help="Kürzel der codierenden Person (export)")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--outdir", default="codebook", help="Zielordner (merge)")
    args = parser.parse_args()

    if args.command == "export":
        if not args.coder:
            parser.error("export braucht --coder")
        settings = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
        command_export(settings, args.coder)
    elif len(args.files) != 2:
        sys.exit("Bitte genau zwei Codierdateien angeben.")
    elif args.command == "alpha":
        command_alpha(*args.files)
    else:
        command_merge(*args.files, args.outdir)


if __name__ == "__main__":
    main()
