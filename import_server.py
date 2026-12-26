"""Messungen der Stationen vom Server in die Auswertungsdatenbank übernehmen.

    rsync -a root@SERVER:/var/lib/schieflage/sicherung.sqlite :/var/lib/schieflage/pakete server-daten/
    python import_server.py server-daten
    python import_server.py server-daten --dry-run     # nur anzeigen

Danach arbeiten alle übrigen Skripte (show_run, enrich, reprocess, analyze) mit
diesen Suchen genauso wie mit denen von collect.py. Der Standort ist die
Stationsnummer. Das Skript kann beliebig oft laufen.

Übernommen wird nach festen Regeln, damit niemand Ergebnisse aussuchen kann:
 1. Nur planmäßige Läufe: vorher angemeldet und die erste Messung der Station
    im jeweiligen Sechs-Stunden-Fenster.
 2. Nur vollständige Läufe: zu jedem Begriff des Auftrags ist etwas angekommen,
    und sei es eine Fehlermeldung.
 3. Nur Lieferungen, die schon ein Tagessiegel abdeckt (also ab dem Folgetag).
 4. Nicht verspätet und mit einer im Messplan zugelassenen App-Version.
 5. Inhaltlich auffällige Lieferungen warten, bis ein Mensch entschieden hat
    (auf dem Server: "schieflage offen" und "schieflage entscheiden").
Was nicht übernommen wird, steht mit Anzahl und Grund in der Ausgabe.

Vorher rechnet das Skript die Hashkette, die Siegel und den Fingerabdruck jedes
Pakets nach. Stimmt etwas nicht, bricht es ab und übernimmt nichts.
"""

import argparse
import gzip
import hashlib
import json
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

import db
from parse_yt import parse_search_results
from ranking import code_version, rank_visible, status_for

BERLIN = ZoneInfo("Europe/Berlin")
# Vermerke des Servers, die nur die Form betreffen (Regeln 1 und 4)
LATE, UNKNOWN_VERSION = "verspaetet", "version_unbekannt"
FORMAL_FINDINGS = {"ausser_plan", "ohne_auftrag", LATE, UNKNOWN_VERSION}


def open_server(folder):
    """Datenbank des Servers nur lesend öffnen, bevorzugt die nächtliche Sicherung."""
    for name in ("sicherung.sqlite", "daten.sqlite"):
        path = Path(folder) / name
        if path.exists():
            connection = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)
            connection.row_factory = sqlite3.Row
            return connection
    raise SystemExit(f"In {folder} liegt keine Datenbank des Servers.")


def check_chain(server):
    """Hashkette und Siegel nachrechnen. Gibt die Nummer der letzten versiegelten
    Lieferung zurück. Muss zu kettenglied() in server/schieflage/datenbank.py passen."""
    links, previous = {0: "0" * 64}, "0" * 64
    rows = server.execute("SELECT nr, station, auftrag, sha256, empfangen, kette FROM lieferungen ORDER BY nr")
    for expected, row in enumerate(rows, start=1):
        parts = [previous, str(row["nr"]), row["station"], row["auftrag"] or "-", row["sha256"], row["empfangen"]]
        previous = hashlib.sha256("|".join(parts).encode()).hexdigest()
        if row["nr"] != expected or previous != row["kette"]:
            raise SystemExit(f"ABBRUCH: Die Hashkette stimmt ab Lieferung {expected} nicht. Nichts übernommen.")
        links[row["nr"]] = previous
    last_sealed = 0
    for seal in server.execute("SELECT tag, bis_nr, kette FROM siegel"):
        if links.get(seal["bis_nr"]) != seal["kette"]:
            raise SystemExit(f"ABBRUCH: Das Siegel vom {seal['tag']} passt nicht. Nichts übernommen.")
        last_sealed = max(last_sealed, seal["bis_nr"])
    return last_sealed


def select_deliveries(server, last_sealed):
    """Regeln 1 bis 5 anwenden. Gibt (Aufträge, übernommene Lieferungen je Auftrag,
    Nummern der abgewiesenen, Zähler der Gründe) zurück."""
    reasons = Counter()
    findings, decisions = defaultdict(set), {}
    for row in server.execute("SELECT nr, befund FROM befunde"):
        findings[row["nr"]].add(row["befund"])
    for row in server.execute("SELECT nr, verwenden FROM entscheidungen ORDER BY id"):
        decisions[row["nr"]] = bool(row["verwenden"])  # die letzte Entscheidung gilt

    reasons["außer Plan oder ohne Anmeldung"] = server.execute(
        "SELECT COUNT(*) FROM lieferungen l LEFT JOIN auftraege a USING (auftrag) "
        "WHERE COALESCE(a.planmaessig, 0) = 0").fetchone()[0]

    orders, accepted, rejected = {}, {}, set()
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for order in server.execute("SELECT * FROM auftraege WHERE planmaessig = 1 ORDER BY erteilt"):
        deliveries = server.execute("SELECT * FROM lieferungen WHERE auftrag = ? ORDER BY nr",
                                    (order["auftrag"],)).fetchall()
        if order["gueltig_bis"] > now or any(row["nr"] > last_sealed for row in deliveries):
            reasons["noch nicht versiegelt, kommt morgen"] += len(deliveries)
            continue
        if len(deliveries) < order["anzahl"]:
            reasons["Lauf unvollständig"] += len(deliveries)
            continue
        chosen = []
        for row in deliveries:
            content = findings[row["nr"]] - FORMAL_FINDINGS
            if LATE in findings[row["nr"]]:
                reason = "verspätet"
            elif UNKNOWN_VERSION in findings[row["nr"]]:
                reason = "App-Version nicht zugelassen"
            elif content and row["nr"] not in decisions:
                reason = "auffällig, Entscheidung fehlt"
            elif not decisions.get(row["nr"], True):
                reason = "nach Prüfung ausgeschlossen"
            else:
                chosen.append(row)
                continue
            reasons[reason] += 1
            rejected.add(row["nr"])
        orders[order["auftrag"]], accepted[order["auftrag"]] = order, chosen
    return orders, accepted, rejected, reasons


def read_package(folder, sha256):
    path = Path(folder) / "pakete" / sha256[:2] / f"{sha256}.json.gz"
    if not path.exists():
        raise SystemExit(f"ABBRUCH: Paket {sha256[:12]} fehlt in {folder}. Kopie unvollständig?")
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != sha256:
        raise SystemExit(f"ABBRUCH: Paket {sha256[:12]} wurde verändert. Nichts übernommen.")
    return json.loads(gzip.decompress(content))


def store_raw(raw_dir, delivery, package):
    """Rohdaten so ablegen wie collect.py, damit reprocess.py sie findet."""
    day = delivery["gemessen"][:10]
    base = Path(raw_dir) / day / f"{day}_{delivery['station']}_{delivery['nr']}"
    base.parent.mkdir(parents=True, exist_ok=True)
    raw_path, visibility_path = Path(f"{base}.json.gz"), Path(f"{base}_sichtbar.json")
    with gzip.open(raw_path, "wt", encoding="utf-8") as handle:
        handle.write(package["seitendaten"])
    visibility_path.write_text(json.dumps(package["sichtbarkeit"], ensure_ascii=False), encoding="utf-8")
    return str(raw_path), str(visibility_path)


def insert_run(connection, order, package, region):
    started = datetime.fromisoformat(order["erteilt"].replace("Z", "+00:00")).astimezone(BERLIN)
    run_id = f"{started:%Y-%m-%dT%H:%M:%S}_{order['station']}"
    connection.execute(
        "INSERT OR IGNORE INTO runs (run_id, started_at, location, user_agent, browser, note, code_version, "
        "config_version, region) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (run_id, started.isoformat(timespec="seconds"), order["station"], package.get("kennung"),
         package.get("browser"), f"App {package.get('appversion')}, {package.get('system')}",
         package.get("messversion"), f"Plan {order['plan']}", region))
    return run_id


def insert_search(connection, settings, run_id, delivery, package, version):
    search, results = package["suche"], []
    record = {"status": search["status"], "n_results": 0, "n_hidden": 0, "raw": None, "visibility": None,
              "error": search.get("fehler")}
    if package.get("seitendaten"):
        record["raw"], record["visibility"] = store_raw(settings["raw_dir"], delivery, package)
        items = parse_search_results(json.loads(package["seitendaten"]))
        results, record["n_results"], record["n_hidden"], note = rank_visible(
            items, package["sichtbarkeit"], settings["top_n"])
        record["status"] = status_for(search.get("cookies"), record["n_results"], settings["min_results_ok"])
        record["error"] = note or record["error"]
    cursor = connection.execute(
        "INSERT INTO searches (run_id, term, term_set, searched_at, status, consent_state, final_url, "
        "n_results, n_hidden, raw_path, visibility_path, error, attempts, processed_with, server_nr) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (run_id, delivery["begriff"], delivery["satz"], delivery["gemessen"], record["status"],
         search.get("cookies"), search.get("url"), record["n_results"], record["n_hidden"], record["raw"],
         record["visibility"], record["error"], search.get("versuche"), version, delivery["nr"]))
    db.insert_results(connection, cursor.lastrowid, results)


def remove_rejected(connection, rejected):
    """Suchen entfernen, die inzwischen auffällig oder ausgeschlossen sind."""
    removed = 0
    for search_id, nr in connection.execute(
            "SELECT search_id, server_nr FROM searches WHERE server_nr IS NOT NULL").fetchall():
        if nr in rejected:
            connection.execute("DELETE FROM results WHERE search_id = ?", (search_id,))
            connection.execute("DELETE FROM searches WHERE search_id = ?", (search_id,))
            removed += 1
    return removed


def import_all(connection, server, folder, settings):
    """Gibt (neue Suchen, entfernte Suchen, Zähler der Gründe) zurück."""
    last_sealed = check_chain(server)
    orders, accepted, rejected, reasons = select_deliveries(server, last_sealed)
    regions = {row["station"]: row["region"] for row in server.execute("SELECT station, region FROM stationen")}
    known = {row[0] for row in connection.execute("SELECT server_nr FROM searches WHERE server_nr IS NOT NULL")}
    version, added = code_version(), 0
    for order_id, deliveries in accepted.items():
        for delivery in deliveries:
            if delivery["nr"] in known:
                continue
            package = read_package(folder, delivery["sha256"])
            run_id = insert_run(connection, orders[order_id], package, regions[delivery["station"]])
            insert_search(connection, settings, run_id, delivery, package, version)
            added += 1
    # Wer sich abgemeldet hat, dessen Bundesland verschwindet auch hier
    for station, region in regions.items():
        connection.execute("UPDATE runs SET region = ? WHERE location = ?", (region, station))
    return added, remove_rejected(connection, rejected), reasons


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", help="Kopie des Datenordners vom Server")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    settings = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    server = open_server(args.folder)
    if args.dry_run:
        _, accepted, _, reasons = select_deliveries(server, check_chain(server))
        print(f"{sum(map(len, accepted.values()))} Suchen erfüllen die Regeln (Probelauf, nichts gespeichert)")
    else:
        connection = db.connect(settings["database"])
        added, removed, reasons = import_all(connection, server, args.folder, settings)
        connection.commit()
        print(f"{added} Suchen übernommen, {removed} nachträglich entfernt")
    print("Nicht übernommen:")
    for reason, count in reasons.most_common():
        if count:
            print(f"  {count:6}  {reason}")


if __name__ == "__main__":
    main()
