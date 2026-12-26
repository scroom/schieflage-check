# Schieflage-Check – App 0.3.0 (Testversion)

Misst im Hintergrund, welche Videos YouTube bei politischen Suchbegriffen
zeigt. Ohne Anmeldung bleibt alles auf diesem Rechner. Mit Einladungscode
überträgt sie die Ergebnisse an `daten.schieflage-check.de` (Server: siehe
`../server/ANLEITUNG.md`).

## Installieren und entfernen (Ubuntu)

    sudo apt install ~/yt-audit/app/schieflage-check_0.3.0_amd64.deb
    sudo apt remove schieflage-check

**Beim Aktualisieren von 0.1.0 oder 0.2.0 die App vorher über „Beenden“ schließen.**
Sonst läuft im Hintergrund die alte Fassung weiter. Ab 0.2.1 startet sich die App
nach einer Aktualisierung selbst neu. Die laufende Version steht unten im Fenster.

Das Programm liegt in `/opt/Schieflage-Check`. Einstellungen und Messungen
liegen in `~/.config/Schieflage-Check`, solange kein anderer Ordner gewählt ist.
Beim Entfernen bleiben sie erhalten und können gelöscht werden.

## Bedienung

- **Jetzt messen:** alle Begriffe einmal, unsichtbar. „Zuschauen“ zeigt die
  aufgerufenen Seiten im Fenster und beeinflusst die Messung nicht.
- **Fenster schließen** beendet die App nicht. Beenden über den Knopf oder das
  Symbol in der Leiste.
- **Automatisch messen:** eine Messung je Zeitfenster (0–6, 6–12, 12–18,
  18–24 Uhr) zu zufälliger Minute. Verpasste Fenster werden nicht nachgeholt.
- **Vergleichslauf:** misst jeden Begriff gleichzeitig unsichtbar und zweimal in
  sichtbaren Fenstern. Die Fenster öffnen und schließen sich selbst.
- Zeigt YouTube eine Sicherheitsabfrage, bricht die Messung ab und die
  Automatik pausiert einen Tag. Die Abfrage wird nicht umgangen.

- **Ergebnisse übertragen …:** Einladungscode eingeben und zustimmen. Lässt sich
  jederzeit anhalten. „Teilnahme beenden …“ löscht Name und Bundesland auf dem
  Server; die gelieferten Messungen bleiben dort ohne Namen. Ist der Server nicht erreichbar, wartet das Ergebnis und
  wird nachgeliefert.

- **Größer und kleiner:** Strg + Plus, Strg + Minus, Strg + 0.

Die automatisierte Abfrage widerspricht den Nutzungsbedingungen von YouTube. Die
App weist vor der ersten Messung darauf hin.

## Daten

- `laeufe/*.json`: Protokoll je Lauf (Versionen, Einstellungen, Status je Suche,
  IDs der Shorts)
- `roh/<Datum>/`: je Suche Seitendaten (`.json.gz`), Sichtbarkeitsmessung
  (`_sichtbar.json`) und Bildschirmfoto (`.jpg`, bis 7000 Pixel hoch)

- `quittungen.jsonl`: Belege des Servers über jede angenommene Suche

Schlüssel und Anmeldung der Station liegen in `~/.config/Schieflage-Check/teilnahme.json`.
Die Datei bitte nicht weitergeben.

Das Format der Rohdaten entspricht `collect.py`, Ränge berechnet weiterhin
`ranking.py`. Vergleichslauf auswerten:

    python3 app/quelltext/werkzeuge/vergleich.py <Messordner>

## Entwickeln

Einmal `npm ci`, dann:

| Befehl | Zweck |
|---|---|
| `npm start` | App aus dem Quelltext starten |
| `npm test` | Tests ohne Fenster: Dateien, Warteschlange, Unterschriften, Zeitplan |
| `tests/lauf.sh messung -` | misst an einer nachgebauten Trefferseite und prüft die Ränge |
| `tests/zusammen.sh messung ausfall` | App und Server zusammen, mit Serverausfall |
| `npm run paket` | Installationspaket bauen |

Die beiden Skripte brauchen `xvfb` und den Ordner mit Auswertung und Server;
YouTube wird dabei nie aufgerufen.

Wer `messung.js`, `lauf.js` oder `visibility.js` ändert, bekommt eine neue
Messversion. `npm test` meldet dann, dass sie in `server/plan.json` fehlt. Der
Text der Einwilligung steht in `ui/index.html`; ändert sich der Inhalt, muss
`EINWILLIGUNG` in `src/verbindung.js` hochgezählt werden.

## Noch nicht enthalten

Automatische Aktualisierung (die App weist nur darauf hin), Autostart, Erkennung getakteter
Verbindungen, Pakete für Windows und macOS, Signatur.
