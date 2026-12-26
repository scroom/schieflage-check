# yt-audit – Sichtbarkeit politischer Akteure in YouTube-Suchergebnissen

Erhebungswerkzeug für Phase 1 des Forschungsdesigns: ausgeloggte YouTube-Suche
zu festgelegten Begriffen, Top 20, mehrmals täglich an mehreren Standorten.
Die Auswertung vergleicht den rangegewichteten Anteil jeder Akteursgruppe mit
ihrem Anteil am Angebot (Uploads im selben Zeitraum).

**Stand:** bereit für den Pilotbetrieb. Vier Testläufe gegen YouTube
(24./25.10.2026) haben die Erhebung gegen echte Seiten geprüft; die dabei
gefundenen Fehler und ihre Korrekturen stehen im `PROJEKTTAGEBUCH.md`.
Die Ränge folgen der Reihenfolge, in der die Seite im Browser angezeigt wird,
und zählen nur sichtbare Einträge.

**Rechtlicher Hinweis:** Die automatisierte Abfrage der Weboberfläche
widerspricht den Nutzungsbedingungen von YouTube. Vor dem Einsatz die Punkte
im Abschnitt „Rechtliches und Ethik“ des Forschungsdesigns klären. Das Skript
hält Pausen ein und bricht bei Captcha- oder Sperrseiten ab.

## Dateien

| Datei | Zweck |
| --- | --- |
| `config.yaml` | Pilot/Haupterhebung: Suchbegriffe (Sets A/B/C), Standorte, Pausen, Browser, Screenshots |
| `config_test.yaml` | Testkonfiguration: acht Begriffe, eigene Testdatenbank |
| `collect.py` | ein Messlauf: alle Begriffe suchen und speichern |
| `parse_yt.py` | liest alle Einträge aus dem in die Seite eingebetteten `ytInitialData` |
| `visibility.js` | misst im Browser Reihenfolge und Sichtbarkeit der Kacheln |
| `ranking.py` | verbindet beides zu Rängen; Fingerabdrücke von Code und Konfiguration |
| `db.py` | SQLite-Schema; ergänzt ältere Datenbanken automatisch um neue Spalten |
| `reprocess.py` | berechnet Ränge aus den gespeicherten Rohdaten neu |
| `health.py` | Qualitätsbericht, optional mit Benachrichtigung |
| `merge.py` | führt die Datenbanken mehrerer Standorte zusammen |
| `import_server.py` | übernimmt die Messungen der Stationen vom Server, nach festen Regeln |
| `enrich.py` | YouTube Data API: fehlende Kanal-IDs (Shorts), Upload-Baseline |
| `show_run.py` | zeigt die Treffer eines Laufs lesbar an |
| `coding.py` | Codierlisten, Krippendorffs Alpha, Zusammenführen von Codierungen |
| `analyze.py` | Anteile, Sichtbarkeitsfaktor, Bootstrap-Intervalle, Holm-Korrektur |
| `demo_data.py` | Zufallsdaten zum Ausprobieren der Auswertung |
| `PROJEKTTAGEBUCH.md` | alle Änderungen an Methode, Code und Konfiguration mit Datum |
| `tests/` | `test_parse.py`: Parser und Ränge; `test_tools.py`: Auswertung, Codierung, Zusammenführen, Import |
| `app/`, `server/` | App für Helfer und Annahmestelle, jeweils mit eigener Anleitung |

## Was gespeichert wird

Je Suche: eine Zeile in `searches`, die Treffer in `results` (Rang nur für
sichtbare Einträge), das Seiten-JSON (`*.json.gz`) und die Browsermessung
(`*_sichtbar.json`). Aus diesen beiden Dateien lässt sich jede Suche später
mit verbesserter Logik neu auswerten (`reprocess.py`). Screenshots nur für
eine Stichprobe (Standard 10 %), als JPEG mit begrenzter Höhe.

Je Lauf werden `code_version` und `config_version` protokolliert, kurze
Fingerabdrücke von Programmcode und Suchbegriffen. Ändert sich einer davon
während der Erhebung, meldet `health.py` das, und die Änderung gehört ins
Projekttagebuch.

Platzbedarf: ca. 15–20 MB pro Standort und Tag, also rund 1 GB für acht Wochen.

## Installation

```bash
cd ~/yt-audit
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/playwright install --with-deps chromium   # auf Servern; installiert auch xvfb
.venv/bin/python tests/test_parse.py && .venv/bin/python tests/test_tools.py
mkdir -p logs
```

Auf einem Desktop reicht `playwright install chromium`; `xvfb` dann einmal per
`sudo apt install xvfb` nachinstallieren, falls nicht vorhanden.

## Kontrolllauf vor dem Start

```bash
.venv/bin/python collect.py --config config_test.yaml --location home --show
.venv/bin/python show_run.py --config config_test.yaml
```

Einträge mit `·` statt Rang waren auf der Seite nicht sichtbar. Für den
Abgleich die Screenshots in `data/test_raw/<Datum>/` öffnen.

## Dauerbetrieb

**Warum `xvfb-run`:** `config.yaml` startet den Browser mit echtem Fenster
(`headless: false`). Ein Headless-Browser meldet sich als „HeadlessChrome“ und
kann anders behandelt werden. `xvfb-run` stellt einen unsichtbaren Bildschirm
bereit, auf dem Desktop öffnet sich also kein Fenster.

**Warum `flock`:** verhindert, dass zwei Läufe gleichzeitig starten, falls ein
Lauf länger dauert oder von Hand gestartet wurde.

### crontab je Standort (`crontab -e`)

Pfad und Standort (`home` bzw. `vps`) anpassen. Den API-Schlüssel nur auf dem
Rechner eintragen, der die Daten zusammenführt.

```cron
CRON_TZ=Europe/Berlin
P=/home/NAME/yt-audit
YT_API_KEY=hier-den-schluessel-eintragen

# Erhebung viermal täglich, Start zufällig 0–10 Minuten nach der vollen Zeit
30 7,12,17,21 * * * cd $P && sleep $(shuf -i 0-600 -n 1) && flock -n /tmp/yt-audit.lock xvfb-run -a .venv/bin/python collect.py --location home >> logs/collect.log 2>&1

# Täglich: Kanal-IDs der Shorts ergänzen und Qualitätsbericht
15 23 * * * cd $P && flock /tmp/yt-audit.lock .venv/bin/python enrich.py videos >> logs/enrich.log 2>&1
30 23 * * * cd $P && .venv/bin/python health.py --webhook https://ntfy.sh/EIN-GEHEIMES-THEMA >> logs/health.log 2>&1
```

Der Qualitätsbericht meldet sich per Webhook nur bei Auffälligkeiten
(Captcha, mehr als 5 % problematische Suchen, fehlende Läufe, Versionswechsel).
Statt ntfy geht jeder Dienst, der Text per HTTP-POST annimmt, z. B. ein
Home-Assistant-Webhook. Ohne `--webhook` landet der Bericht nur im Log.

### Zweiter Standort zusammenführen

Auf dem zentralen Rechner (z. B. täglich um 23:00, vor `enrich.py`):

```cron
0 23 * * * cd $P && rsync -a vps:yt-audit/data/raw/ data/raw/ && rsync -a vps:yt-audit/data/audit.sqlite standorte/vps.sqlite && flock /tmp/yt-audit.lock .venv/bin/python merge.py --target data/audit.sqlite standorte/vps.sqlite >> logs/merge.log 2>&1
```

Die Rohdaten-Dateinamen enthalten den Standort und überschneiden sich nicht.
`merge.py` überspringt Suchen, die schon übernommen wurden, und kann beliebig
oft laufen, auch während gerade gemessen wird. Ordner `standorte/` vorher anlegen; SSH-Zugang per Schlüssel.

### Sicherung

Wöchentlich den Ordner `data/` sichern, z. B. in die Nextcloud. Die Datenbank
dabei mit `sqlite3 data/audit.sqlite ".backup data/sicherung.sqlite"`
kopieren, nicht während eines laufenden Schreibvorgangs per `cp`.

## YouTube-API-Schlüssel

1. In der [Google Cloud Console](https://console.cloud.google.com/) ein Projekt anlegen.
2. Unter „APIs & Dienste → Bibliothek“ die **YouTube Data API v3** aktivieren.
3. Unter „Anmeldedaten“ einen **API-Schlüssel** erstellen und auf die YouTube Data API v3 beschränken.
4. Schlüssel in die crontab (siehe oben) bzw. zum Testen `export YT_API_KEY=...`.

Das Tageskontingent von 10.000 Einheiten reicht weit: `enrich.py videos`
braucht eine Einheit je 50 Videos.

## Auswertung

```bash
.venv/bin/python reprocess.py --dry-run                     # prüfen, ob neue Logik etwas ändert
.venv/bin/python enrich.py uploads --start 2026-11-02 --end 2026-12-20 --extra codebook/offizielle_kanaele.csv
.venv/bin/python analyze.py --set A                         # Hauptanalyse, formal
.venv/bin/python analyze.py --set A --mode kombiniert       # inkl. Präferenz (V3)
.venv/bin/python analyze.py --set A --main-list-only        # ohne Top-News/Shorts/Regale
```

Sind Uploads für mehrere Zeiträume gespeichert, verlangt `analyze.py` eine
Auswahl mit `--supply-period VON BIS`. `coding.py merge` ändert vorhandene Zeilen in
`channels_final.csv` nie; von Hand geklärte Konflikte bleiben also erhalten.

Kanäle codieren (blind, ohne Sichtbarkeitsangaben):

```bash
.venv/bin/python coding.py export --coder A      # -> codebook/todo_A.csv
.venv/bin/python coding.py alpha codebook/coder_A.csv codebook/coder_B.csv
.venv/bin/python coding.py merge codebook/coder_A.csv codebook/coder_B.csv
```

### Spalten der Auswertung

| Spalte | Bedeutung |
| --- | --- |
| `anteil_einfach` | Anteil an allen sichtbaren Treffern |
| `anteil_gewichtet` | rangegewichteter Anteil, Gewicht 1/log2(Rang+1) |
| `ki_unten`, `ki_oben` | 95-%-Bootstrap-Intervall (gezogen werden ganze Messläufe) |
| `angebotsanteil` | Anteil an den Uploads des Kanalpools |
| `kanaele` | Anzahl verschiedener Kanäle der Gruppe |
| `anteil_staerkster_kanal` | Anteil des sichtbarsten Kanals an der Sichtbarkeit der Gruppe |
| `faktor` | Sichtbarkeitsfaktor = gewichteter Anteil / Angebotsanteil |
| `p_boot`, `p_holm` | Bootstrap-p-Wert, Holm-korrigiert |
| `relevant` | ganzes Intervall des Faktors liegt außerhalb 0,8–1,25 (`--relevanz`) |

## Checkliste Pilotwoche

- [ ] Kontrolllauf mit aktueller Version: alle Suchen `ok`, `Cookie: rejected`, keine Hinweise
- [ ] cron an beiden Standorten eingerichtet, erster Lauf im Log sichtbar
- [ ] Nach drei Tagen: `health.py --hours 72` ohne Auffälligkeiten
- [ ] Fünf Screenshots pro Woche mit `show_run.py` abgleichen
- [ ] API-Schlüssel eingerichtet, Anteil Treffer ohne Kanal-ID nach `enrich.py` nahe 0
- [ ] Unterscheiden sich Privatanschluss und Rechenzentrum deutlich?
- [ ] Liste offizieller Partei-, Fraktions- und Jugendkanäle in `codebook/offizielle_kanaele.csv`
- [ ] Suchbegriffe endgültig festlegen; danach `config.yaml` nicht mehr ändern
