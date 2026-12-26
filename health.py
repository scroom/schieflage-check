"""Qualitätsbericht über die letzten Stunden der Erhebung.

    python health.py                     # letzte 24 Stunden
    python health.py --hours 72
    python health.py --webhook https://ntfy.sh/mein-geheimes-thema

Prüft je Standort: Gab es Läufe? Wie viele Suchen hatten Fehler, Captcha,
Probleme mit dem Cookie-Hinweis, zu wenige Treffer oder Hinweise der
Sichtbarkeitsmessung? Lief überall dieselbe Code- und Konfigurationsversion?

Rückgabewert 0 = alles in Ordnung, 1 = Auffälligkeiten (für cron/Monitoring).
Mit --webhook wird der Bericht zusätzlich als Text per HTTP-POST verschickt
(z. B. an ntfy, Gotify oder einen Home-Assistant-Webhook) – nur bei
Auffälligkeiten, außer mit --always.
"""

import argparse
import sys
from datetime import datetime, timedelta
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

import yaml

import db

BERLIN = ZoneInfo("Europe/Berlin")
PROBLEM_STATUS = ("error", "captcha", "few_results", "consent_failed", "consent_reappeared")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--hours", type=float, default=24)
    parser.add_argument("--max-problem-share", type=float, default=0.05,
                        help="ab diesem Anteil problematischer Suchen gilt ein Standort als auffällig")
    parser.add_argument("--webhook", help="URL für eine Benachrichtigung per HTTP-POST")
    parser.add_argument("--always", action="store_true", help="Webhook auch ohne Auffälligkeiten")
    args = parser.parse_args()

    settings = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    connection = db.connect(settings["database"])  # ergänzt ältere Datenbanken
    since = (datetime.now(BERLIN) - timedelta(hours=args.hours)).isoformat(timespec="seconds")

    lines, problems = [f"yt-audit Qualitätsbericht seit {since[:16].replace('T', ' ')}"], []
    for location in settings["locations"]:
        runs = connection.execute(
            "SELECT run_id, code_version, config_version FROM runs "
            "WHERE location = ? AND started_at >= ? ORDER BY started_at", (location, since)
        ).fetchall()
        if not runs:
            lines.append(f"\n[{location}] KEINE Läufe")
            problems.append(f"{location}: keine Läufe")
            continue
        run_ids = [row[0] for row in runs]
        marks = ",".join("?" * len(run_ids))
        status = dict(connection.execute(
            f"SELECT status, COUNT(*) FROM searches WHERE run_id IN ({marks}) GROUP BY status",
            run_ids).fetchall())
        total = sum(status.values())
        notes = connection.execute(
            f"SELECT COUNT(*) FROM searches WHERE run_id IN ({marks}) AND error LIKE 'Hinweis%'",
            run_ids).fetchone()[0]
        visible = connection.execute(
            f"SELECT AVG(n_results), AVG(n_hidden) FROM searches "
            f"WHERE run_id IN ({marks}) AND status = 'ok'", run_ids).fetchone()
        errors = connection.execute(
            f"SELECT term, error FROM searches WHERE run_id IN ({marks}) AND status = 'error' "
            f"ORDER BY searched_at DESC LIMIT 3", run_ids).fetchall()
        versions = {(row[1], row[2]) for row in runs}
        if not total:  # Lauf begonnen, aber noch keine Suche gespeichert
            lines.append(f"\n[{location}] {len(runs)} Läufe, aber KEINE Suchen")
            problems.append(f"{location}: Läufe ohne Suchen")
            continue

        bad = sum(status.get(key, 0) for key in PROBLEM_STATUS)
        lines.append(f"\n[{location}] {len(runs)} Läufe, {total} Suchen, "
                     f"{bad} problematisch ({100 * bad / total:.0f} %)")
        lines.append("  Status: " + ", ".join(f"{k} {v}" for k, v in sorted(status.items())))
        if visible[0] is not None:
            lines.append(f"  Ø sichtbar {visible[0]:.1f}, Ø verdeckt {visible[1]:.1f}, "
                         f"Hinweise der Sichtbarkeitsmessung: {notes}")
        lines.append("  Versionen (Code, Konfiguration): "
                     + "; ".join(f"{c or '–'}, {k or '–'}" for c, k in sorted(versions, key=str)))
        for term, error in errors:
            first_line = (error or "").strip().splitlines()[0] if error else ""
            lines.append(f"  Fehler bei „{term}“: {first_line[:120]}")

        if status.get("captcha"):
            problems.append(f"{location}: Captcha/Sperre")
        if total and bad / total > args.max_problem_share:
            problems.append(f"{location}: {100 * bad / total:.0f} % problematische Suchen")
        if total and notes / total > args.max_problem_share:
            problems.append(f"{location}: viele Hinweise der Sichtbarkeitsmessung")

    all_versions = {row for row in connection.execute(
        "SELECT DISTINCT code_version, config_version FROM runs WHERE started_at >= ?", (since,))}
    if len(all_versions) > 1:
        problems.append("unterschiedliche Code- oder Konfigurationsversionen im Zeitraum")

    lines.append("\nERGEBNIS: " + ("in Ordnung" if not problems else "AUFFÄLLIG – " + "; ".join(problems)))
    report = "\n".join(lines)
    print(report)

    if args.webhook and (problems or args.always):
        request = Request(args.webhook, data=report.encode("utf-8"), method="POST",
                          headers={"Title": "yt-audit", "Content-Type": "text/plain; charset=utf-8"})
        try:
            urlopen(request, timeout=20).read()
        except Exception as error:
            print(f"Webhook fehlgeschlagen: {error}", file=sys.stderr)
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
