"""Zeigt die Ergebnisse eines Messlaufs lesbar an (Standard: der letzte Lauf).

    python show_run.py --config config_test.yaml
    python show_run.py --config config_test.yaml --term Politik
    python show_run.py --config config_test.yaml --run 2026-10-24T23:05_home

Zum Abgleich mit den Screenshots: Reihenfolge, Titel und Kanal sollten mit
dem übereinstimmen, was auf dem Bild zu sehen ist. Werbung darf nicht
auftauchen, Shorts und Einschübe sind in der Spalte "Bereich" markiert.
"""

import argparse
import sqlite3
from pathlib import Path

import yaml


def cut(text, width):
    text = text or "–"
    return text if len(text) <= width else text[:width - 1] + "…"


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--run", help="run_id, sonst der letzte Lauf")
    parser.add_argument("--term", help="nur dieser Suchbegriff")
    args = parser.parse_args()

    settings = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    connection = sqlite3.connect(settings["database"])
    latest = connection.execute("SELECT run_id FROM runs ORDER BY started_at DESC LIMIT 1").fetchone()
    if latest is None:
        raise SystemExit("Noch keine Läufe in der Datenbank.")
    run_id = args.run or latest[0]
    print(f"Lauf: {run_id}\n")

    query = ("SELECT search_id, term, status, consent_state, n_results, n_hidden, "
             "screenshot_path, error FROM searches WHERE run_id = ?")
    params = [run_id]
    if args.term:
        query += " AND term = ?"
        params.append(args.term)
    for search_id, term, status, consent, n, hidden, shot, error in connection.execute(
            query + " ORDER BY searched_at", params).fetchall():
        print(f"=== {term}  |  Status: {status}  |  Cookie-Hinweis: {consent}  |  "
              f"{n} sichtbar, {hidden} verdeckt")
        if shot:
            print(f"    Screenshot: {shot}")
        if error:
            label = "" if error.startswith("Hinweis") else "Fehler: "
            print(f"    {label}{error}")
        rows = connection.execute(
            "SELECT rank, item_type, channel_name, title, section FROM results "
            "WHERE search_id = ? ORDER BY position", (search_id,)).fetchall()
        if rows:
            print(f"    {'Rang':>4}  {'Typ':7} {'Kanal':28} {'Titel':55} Bereich")
        for rank, item_type, channel, title, section in rows:
            shown = f"{rank:>4}" if rank else "   ·"
            print(f"    {shown}  {item_type:7} {cut(channel, 28):28} {cut(title, 55):55} "
                  f"{section or ''}")
        print()

    print("Rang · = auf der Seite nicht sichtbar (eingeklappt oder im Karussell verdeckt)")
    missing = connection.execute(
        "SELECT COUNT(*) FROM results r JOIN searches s ON s.search_id = r.search_id "
        "WHERE s.run_id = ? AND r.channel_id IS NULL AND r.rank IS NOT NULL",
        (run_id,)).fetchone()[0]
    if missing:
        print(f"{missing} sichtbare Treffer ohne Kanal-ID (meist Shorts) – werden später per "
              "enrich.py ergänzt.")


if __name__ == "__main__":
    main()
