# Projekttagebuch yt-audit

Alle Änderungen an Methode, Programmcode und Konfiguration mit Datum und
Begründung. Ab Beginn der Haupterhebung gehört jede Änderung hierher, mit der
`code_version` bzw. `config_version` aus `health.py`.

## 24.10.2026 – Testlauf 1 (8 Testbegriffe, Privatanschluss)

Technik läuft, aber drei Fehler, durch Abgleich mit Screenshots gefunden:

- Cookie-Hinweis „Bevor Sie zu YouTube weitergehen“ wurde nicht abgelehnt.
  Ursache: Der Knopf zeigt „Alle ablehnen“, sein zugänglicher Name ist aber ein
  langer Satz. Lösung: Suche nach sichtbarem Text, danach Seite neu laden.
- Das Karussell „Top-News“ fehlte (anderes JSON-Format: `gridVideoRenderer`).
- Eingeklappte Einträge wurden als Treffer gezählt (z. B. 10 statt 2 bei
  „Neueste Videos von …“). Lösung: Sichtbarkeit im Browser messen (`visibility.js`).

## 24.10.2026 – Testlauf 2

Cookie-Hinweis und Top-News behoben. Neuer Fehler: Sichtbarkeit wurde je
Video-ID statt je Stelle bewertet. Steht ein Video in Top-News und in der
Liste, übertrug sich die Sichtbarkeit. Lösung: jede Kachel einzeln bewerten.

## 25.10.2026 – Testlauf 3

Neuer Fehler: Das Karussell enthält im JSON 9 Videos, der Browser rendert nur 6.
Die Listenkachel eines doppelt vorkommenden Videos wurde dem Karussell
zugeordnet. Lösung: Zuordnung nach Bereich (Liste oder Regal).

## 25.10.2026 – Testlauf 4

Zwei weitere Befunde: (1) Videos in Community-Beiträgen wurden als eigener
Bereich gezählt. (2) YouTube zeigt die Seite nicht in JSON-Reihenfolge: Ein
Raster mit 10 Shorts erscheint als zwei Reihen an verschiedenen Stellen.
Lösung: Ränge folgen der Reihenfolge im Browser; das JSON liefert nur noch
Titel, Kanal und Bereich. Lauf 4 mit `reprocess.py` neu berechnet; „Politik“
und „Klimaschutz“ stimmen Kachel für Kachel mit den Screenshots überein.

## 25.10.2026 – Vorbereitung Pilotbetrieb

- Zuordnung in zwei Durchgängen (erst gleicher Bereich, dann übergreifend),
  damit eine verdeckte Kopie im Karussell keinen Listeneintrag „stiehlt“.
- Lauf-Kennung mit Sekunden (zwei Läufe in derselben Minute kollidierten).
- Ein Wiederholungsversuch je Suche nach Fehlern; Anzahl Versuche wird gespeichert.
- Browser mit echtem Fenster unter `xvfb-run` statt Headless.
- Screenshots nur als Stichprobe (10 %), JPEG, max. 5000 px hoch.
- Je Lauf `code_version` und `config_version`; je Suche `processed_with`.
- Neu: `reprocess.py`, `health.py`, `merge.py`.

## 26.12.2026 – Aktuelle Fassung auf dem Laptop eingespielt

- `health.py` stürzte bei Datenbanken von vor dem 25.10. abends ab (fehlende
  Spalten). Behoben: Die Datenbank wird beim Öffnen ergänzt.
- Alte Programmdateien und Testdatenbank liegen in `sicherung_2026-10-25/`.

## 26.12.2026 – App 0.1.0 im Test, Server und App 0.2.0 gebaut

- Kontrolllauf 14:17: 148 von 160 Rängen mit Bildschirmfotos verglichen, alle richtig.
- App 0.1.0 an YouTube: 32 von 32 Suchen gelungen. Vergleichslauf: unsichtbar
  und sichtbar unterscheiden sich nicht nachweisbar stärker als zwei sichtbare.
- App 0.2.0: Übertragung mit Unterschrift und Warteschlange, immer helles
  Design, Foto erst nach den Vorschaubildern. Messversion `7a0c2fda4c`.
- Server (`server/`): gebaut und auf einem Test-Ubuntu 24.04 erprobt, auf dem
  VPS noch nicht eingerichtet. 40 Prüfungen mit echten Messdaten bestanden.
- Messung 17:10 lief noch mit App 0.1.0 (Protokoll: `appversion`): Nach dem
  Installieren von 0.2.0 war die alte Fassung im Hintergrund weitergelaufen.
  Ergebnis brauchbar, 8 von 8 gelungen, aber dunkle Bildschirmfotos.
- App 0.2.1 (Messversion `c364bc5b8f`): startet nach Aktualisierung selbst neu,
  zeigt ihre Version. Sprache des Systems war für Seiten abfragbar
  (`navigator.languages`), jetzt überall `de-DE`; ebenso fest: helles Design,
  Bewegung, Kontrast. Weiter erkennbar: Betriebssystem, Prozessorkerne, Speicher.
- 0.2.x ist bisher nur an der nachgebauten Trefferseite geprüft, nicht an YouTube.

## 26.12.2026 – App 0.2.1 geprüft, Bewertung des Codes, Folgerungen

- Messung 17:37 mit App 0.2.1: 8 von 8 gelungen, helle Fotos, alle Treffer der
  Top 20 zugeordnet.
- Auswertung: Upload-Zahlen verschiedener Zeiträume wurden addiert (falscher
  Angebotsanteil). Jetzt immer genau ein Zeitraum. Bisher keine echten Daten betroffen.
- `merge.py` ergänzt angefangene Läufe; `coding.py merge` überschreibt von Hand
  geklärte Fälle nicht mehr; `health.py` meldet Läufe ohne Suchen.
- Neu: `import_server.py`. Regeln für die Übernahme stehen am Dateianfang.
- Server: nimmt nur Begriffe aus dem Auftrag an, meldet unvollständige Läufe,
  Abmelden entfernt Name und Bundesland, Entscheidungen über Auffälliges.
- App 0.3.0 (Messversion `73267085da`): Hinweis auf die Nutzungsbedingungen,
  Teilnahme beenden, Zoom, absturzsichere Dateien. Messablauf unverändert.
- Gegenprobe: Von 20 eingebauten Fehlern schlagen die Tests jetzt bei allen an (vorher 9).

## 26.12.2026 – Ein gemeinsames Projekt, App 0.4.0

- Auswertung, Server und App liegen in einem Git-Projekt. Code, Kommentare und
  Anleitungen sind englisch, die App spricht Deutsch und Englisch. Lizenz: AGPL 3.
- Der Messkern (`schieflage/core`) existiert nur noch einmal. An 48 echten Seiten
  verglichen: gleiche Ränge, Titel und Kanäle wie vorher. Auch die Kennzahlen der
  Auswertung sind mit denselben Zufallsdaten unverändert.
- Weggefallen sind `collect.py`, `merge.py` und `health.py`. Ihre Aufgaben übernehmen
  App, Import und Serververwaltung. Sie stehen noch im ersten Commit.
- Land, Sprache und Zeitzone stehen in `study/plan.json`.
- Neues Paketformat 2 mit englischen Feldnamen. Der Server war noch nicht in Betrieb,
  deshalb ist nichts umzuwandeln. Messordner aus App 0.1 bis 0.3 bleiben lesbar, die
  neue Auswertung liest sie aber nicht.
- App 0.4.0: gleicher Messablauf, neue Messversion.
- Erste Messung an YouTube mit 0.4.0 um 19:06 Uhr: 8 von 8 Suchen gelungen, je 20 sichtbare
  Treffer, keine Lücken, Ränge mit altem und neuem Messkern gleich. Bei einer Probe
  mit einem Testserver nahm der Import alle 8 ohne Auffälligkeit an.
- Übereinstimmung der Top 20 mit dem Lauf davor: 103 von 153 Videos nach 89 Minuten
  (vorher 119 von 152 nach 44 und 125 von 152 nach 27 Minuten, App 0.1.0 und 0.2.1).

## 26.12.2026 – Website, App 0.4.1

- Entscheidung: Erst einen durchgehend funktionierenden Prototyp bauen, danach bei
  Digitalcourage und anderen anfragen. Bis dahin messen nur eigene Stationen.
- Website unter `schieflage/website`: Startseite, Verfahren, Impressum, Datenschutz.
  Sie entsteht stündlich aus dem Archiv und zeigt noch keine Ergebnisse. Uhrzeiten
  fehlen absichtlich, weil sie bei wenigen Stationen zeigen, wann jemand zu Hause ist.
- Die Startseite beginnt mit dem Anlass in eigenen Worten: Gespräch mit Freunden, Test im
  privaten Fenster, daraus Frage und Vorhaben. Sie sagt, dass ein Test nichts beweist.
- Anschrift und E-Mail stehen nur in `/etc/schieflage/contact.json` auf dem Server.
- App 0.4.1: Der Hinweis zu den Nutzungsbedingungen war unvollständig. Sie verbieten
  automatisierte Abfragen nur, soweit das Gesetz sie nicht erlaubt. Messablauf unverändert.

## 26.12.2026 – Vorergebnisse und Bewertung auf der Website

- Die Startseite nennt erste Zahlen, ausdrücklich als nicht repräsentativ. Grundlage: die
  vier gewöhnlichen Läufe vom 26.12. (16:26, 17:10, 17:36, 19:06 Uhr), je 20 sichtbare
  Treffer, ohne Kanaltreffer. „Bundestag“: 72 Treffer, 42 mit bekanntem Kanal, 25 davon
  AfD-Fraktion (14 verschiedene Videos), übrige 30 Shorts ohne Kanalangabe. „Politik“:
  79 Treffer, kein Kanal mit Parteinamen, 38 WELT Nachrichtensender. Gezählt wurde nur,
  was am Kanalnamen erkennbar ist.
- Entscheidung: Ausgewertet wird mit parteinahen Kanälen (`--mode combined`) und zum
  Vergleich nur mit offiziellen (`--mode formal`). Bei „Politik“ fände die formale
  Auswertung nichts. Die Kriterien aus dem Codebuch stehen jetzt auf der Methodenseite.
- Die grobe Einordnung vom Oktober nach Titeln wird nicht veröffentlicht, weil sie nicht
  nach dem Codebuch und nicht von mehreren Personen gemacht wurde.

## 26.12.2026 – Vorergebnisse um Oktober und Nachrichtenmedien ergänzt

- Grundlage: Lauf 4 vom 25.10. (00:17 Uhr, 156 Treffer, 120 mit bekanntem Kanal) und die vier
  Läufe vom 26.12. (616 Treffer, 461 mit bekanntem Kanal), jeweils ohne Kanaltreffer.
- Private Nachrichtenmedien, Oktober / Dezember: WELT 31/137, BILD 5/11, F.A.Z. 3/4, NIUS mit
  „Achtung, Reichelt!“ 3/10, Weltwoche 0/4, Apollo News 0/4, DIE ZEIT 1/3, ntv 3/6,
  wallstreetONLINE 0/4, POLITICO 0/1, Cicero 0/1. Summe 46/185.
- Mitgezählt: „Ronzheimer und 2 weitere“ bei BILD (1/1), gemeinsame Videos mit „WELT
  Netzreporter“ bei WELT (0/2). Öffentlich-rechtliche Kanäle: 30/104.
- Einordnung nur nach veröffentlichten Quellen: eurotopics (WELT, BILD, F.A.Z. konservativ;
  DIE ZEIT linksliberal; Weltwoche rechts) und Klawitter 2025, MedienPädagogik 59 (NIUS).
  Apollo News steht nicht auf der Website, weil dafür noch eine geeignete Quelle fehlt.
- „Bundestag“: AfD-Fraktion 7 von 18 und 25 von 42 Treffern mit bekanntem Kanal.

## 26.12.2026 – Zweite Frage: Breite des politischen Spektrums

- Neben der Parteinähe wird jetzt getrennt untersucht, ob das Spektrum privater Nachrichten-
  medien vorkommt (`analyze --mode media`). Anlass sind die Probeläufe; sie dürfen deshalb
  nicht als Beleg für diese Hypothese dienen, dafür zählt nur die Hauptmessung.
- `study/media_orientation.csv`: Ausrichtung je Medium mit veröffentlichter Quelle, ohne
  eigenes Urteil. Die Liste steht vor der Messung fest. Kanalnummern von taz, SPIEGEL und
  Süddeutscher fehlen noch. Der stern hat bei eurotopics keine Angabe und fehlt.
- Rechts der Mitte (WELT, BILD, F.A.Z., NIUS, Weltwoche): 42 von 46 und 166 von 185 Treffern.

## 26.12.2026 – Bewertungsseite für Kanäle

- Drei eingeladene Personen je Kanal, Mehrheit entscheidet, sonst „nicht eindeutig“. Ersetzt
  das bisherige Verfahren mit zwei CSV-Dateien und Einigung von Hand.
- Gefragt werden einzelne Kriterien mit Beleg; die Nähe zu einer Partei leitet
  `core/rating.py` ab. Zeigen Kriterien auf verschiedene Parteien, gilt: keine Nähe.
- Antworten bilden eine eigene Hashkette, das Tagessiegel umfasst jetzt beide Ketten.
- Probelauf: alle Testpersonen bekommen dieselben 20 Kanäle in derselben Reihenfolge, sonst
  ließe sich nichts vergleichen. Probelauf-Antworten zählen nie.
- Wird ein Kanal fertig, während noch jemand daran sitzt, wird die vierte Antwort gespeichert,
  es zählen aber nur die ersten drei.
- Politische Haltung der Bewertenden wird bewusst nicht erfasst (Art. 9 DSGVO).
- Umfang bisher: 64 verschiedene Kanäle in den vier Läufen vom 26.12., davon 7 bereits in
  der Medienliste. Es kommen je Lauf nur wenige neue dazu.

## 29.12.2026 – Sicherheitsprüfung vor der Installation auf dem Server

Selbst geprüft und mit nachgestellten Angriffen belegt, keine unabhängige Prüfung. Behoben:

- Ohne Einladung: 30 falsche Codes je Stunde sperrten den Beitritt für alle, und jeder falsche
  Code vergrößerte die Datenbank. Zähler entfernt, Codes mit 80 Zufallsbits sind nicht zu erraten.
- Ohne Einladung: Zwei langsame Verbindungen legten die Annahme lahm. Jetzt mit Threads.
- Mit Einladung: Abgelehnte Pakete blieben auf der Festplatte liegen. Unter 10 GB freiem Platz
  nimmt der Server nichts mehr an, die App versucht es später erneut.
- Mit Einladung: Manipulierte Seiten konnten Siegel, Sicherung und Website verhindern. Unmögliche
  Pakete gelten als `unreadable`. Alles, was Pakete öffnet, nutzt nur unverdächtige
  (`checks.TRUSTED`). Versiegelt wird jetzt vor dem Vergleich, gesichert in jedem Fall.
- Die Wache meldet auch fehlende Sicherungen und eine volle Festplatte.
- Alle Dienste mit fremden Daten laufen abgeschottet, die Website-Adresse führt kein PHP aus.

Geprüft: `install.sh`, Dienste und Zeitpläne unter echtem systemd, der Weg durch Apache, acht
echte Suchen ohne Befund. In den gespeicherten Seiten steht keine IP-Adresse. Messteil der App
unverändert.

## Offen

- Suchbegriffe für Pilot und Haupterhebung endgültig festlegen.
