"""Datenbanken mehrerer Standorte zu einer Gesamtdatenbank zusammenführen.

Jeder Standort sammelt in seine eigene Datenbank. Zur Auswertung werden sie
zusammengeführt; Suchen, die schon in der Gesamtdatenbank stehen, werden
übersprungen. Das Skript kann also beliebig oft laufen, auch während an einem
Standort gerade gemessen wird: Der Rest des Laufs kommt beim nächsten Mal dazu.

    python merge.py --target data/gesamt.sqlite data/audit.sqlite standorte/vps/audit.sqlite

Rohdaten und Screenshots werden nicht kopiert, nur die Datenbankzeilen. Damit
reprocess.py auch für fremde Standorte funktioniert, die Rohdatenordner per
rsync mit derselben Ordnerstruktur ablegen (siehe README). Die Dateinamen
enthalten den Standort und überschneiden sich daher nicht.
"""

import argparse
import sqlite3

import db

RUN_COLUMNS = ("run_id", "started_at", "location", "user_agent", "browser", "note",
               "code_version", "config_version", "region")
SEARCH_COLUMNS = ("run_id", "term", "term_set", "searched_at", "status", "consent_state",
                  "final_url", "n_results", "n_hidden", "raw_path", "visibility_path",
                  "screenshot_path", "error", "attempts", "processed_with", "server_nr")
META_TABLES = ("videos_meta", "channels_meta", "uploads")


def merge_one(target, source_path):
    db.connect(source_path).close()  # ältere Quelldatenbanken um neue Spalten ergänzen
    source = sqlite3.connect(source_path)
    known_runs = {row[0] for row in target.execute("SELECT run_id FROM runs")}
    known_searches = set(target.execute("SELECT run_id, term_set, term, searched_at FROM searches"))
    new_runs = searches = results = 0
    for run in source.execute(f"SELECT {', '.join(RUN_COLUMNS)} FROM runs").fetchall():
        if run[0] not in known_runs:
            target.execute(f"INSERT INTO runs ({', '.join(RUN_COLUMNS)}) "
                           f"VALUES ({', '.join('?' * len(RUN_COLUMNS))})", run)
            new_runs += 1
        for row in source.execute(
                f"SELECT search_id, {', '.join(SEARCH_COLUMNS)} FROM searches WHERE run_id = ?",
                (run[0],)).fetchall():
            _, run_id, term, term_set, searched_at = row[:5]
            if (run_id, term_set, term, searched_at) in known_searches:
                continue
            cursor = target.execute(
                f"INSERT INTO searches ({', '.join(SEARCH_COLUMNS)}) "
                f"VALUES ({', '.join('?' * len(SEARCH_COLUMNS))})", row[1:])
            rows = source.execute(
                f"SELECT {', '.join(db.RESULT_COLUMNS)} FROM results WHERE search_id = ?",
                (row[0],)).fetchall()
            db.insert_results(target, cursor.lastrowid,
                              [dict(zip(db.RESULT_COLUMNS, r)) for r in rows])
            searches += 1
            results += len(rows)
    for table in META_TABLES:
        columns = [row[1] for row in source.execute(f"PRAGMA table_info({table})")]
        rows = source.execute(f"SELECT {', '.join(columns)} FROM {table}").fetchall()
        target.executemany(f"INSERT OR IGNORE INTO {table} ({', '.join(columns)}) "
                           f"VALUES ({', '.join('?' * len(columns))})", rows)
    target.commit()
    source.close()
    print(f"{source_path}: {new_runs} neue Läufe, {searches} Suchen, {results} Ergebniszeilen")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--target", required=True)
    parser.add_argument("sources", nargs="+")
    args = parser.parse_args()
    target = db.connect(args.target)
    for source in args.sources:
        merge_one(target, source)
    target.close()


if __name__ == "__main__":
    main()
