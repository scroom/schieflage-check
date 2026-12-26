"""Ränge aus den gespeicherten Rohdaten neu berechnen.

Jede Suche speichert das Seiten-JSON (*.json.gz) und die Browsermessung
(*_sichtbar.json). Wird die Auswertungslogik verbessert (parse_yt.py,
ranking.py), lassen sich damit alle bisherigen Suchen nachträglich mit der
neuen Logik auswerten – ohne neue Erhebung.

    python reprocess.py                       # alle Suchen
    python reprocess.py --run 2026-11-02T07:31_home
    python reprocess.py --dry-run             # nur anzeigen, was sich ändern würde

Pfade in der Datenbank sind relativ zum Projektordner gespeichert; das
Skript also im Projektordner aufrufen (oder --base angeben).
Suchen ohne Browsermessung (Status captcha/error) bleiben unverändert.
"""

import argparse
import gzip
import json
from pathlib import Path

import yaml

import db
from parse_yt import parse_search_results
from ranking import code_version, rank_visible, status_for


def visibility_path_for(raw_path, stored):
    if stored:
        return Path(stored)
    raw = str(raw_path)
    return Path(raw[:-len(".json.gz")] + "_sichtbar.json") if raw.endswith(".json.gz") else None


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--run", help="nur diesen Lauf")
    parser.add_argument("--base", default=".", help="Ordner, auf den sich die Pfade beziehen")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    settings = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    connection = db.connect(settings["database"])
    version = code_version()
    base = Path(args.base)

    query = ("SELECT search_id, run_id, term, consent_state, raw_path, visibility_path, "
             "n_results, n_hidden FROM searches WHERE raw_path IS NOT NULL")
    params = []
    if args.run:
        query += " AND run_id = ?"
        params.append(args.run)

    changed = missing = done = 0
    for (search_id, run_id, term, consent, raw_path, vis_stored,
         old_visible, old_hidden) in connection.execute(query, params).fetchall():
        raw = base / raw_path
        vis_rel = visibility_path_for(raw_path, vis_stored)
        vis = base / vis_rel if vis_rel else None
        if not raw.exists() or not vis or not vis.exists():
            missing += 1
            continue
        with gzip.open(raw, "rt", encoding="utf-8") as handle:
            items = parse_search_results(json.load(handle))
        page = json.loads(vis.read_text(encoding="utf-8"))
        # Messungen aus den ersten Testläufen hatten ein älteres Format
        if not (isinstance(page, dict) and isinstance(page.get("tiles"), list)
                and all(len(tile) == 3 for tile in page["tiles"])):
            missing += 1
            continue
        results, n_visible, n_hidden, note = rank_visible(items, page, settings["top_n"])
        status = status_for(consent, n_visible, settings["min_results_ok"])
        done += 1
        if (n_visible, n_hidden) != (old_visible, old_hidden):
            changed += 1
            print(f"{run_id}  {term}: sichtbar {old_visible}→{n_visible}, "
                  f"verdeckt {old_hidden}→{n_hidden}")
        if args.dry_run:
            continue
        connection.execute("DELETE FROM results WHERE search_id = ?", (search_id,))
        db.insert_results(connection, search_id, results)
        connection.execute(
            "UPDATE searches SET n_results = ?, n_hidden = ?, status = ?, error = ?, "
            "visibility_path = ?, processed_with = ? WHERE search_id = ?",
            (n_visible, n_hidden, status, note, str(vis_rel), version, search_id))
    if not args.dry_run:
        connection.commit()
    print(f"\n{done} Suchen neu berechnet (Code {version}), davon {changed} mit geänderten "
          f"Zahlen; {missing} ohne verwendbare Rohdaten übersprungen."
          + ("  [Probelauf, nichts gespeichert]" if args.dry_run else ""))


if __name__ == "__main__":
    main()
