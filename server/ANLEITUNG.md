# Schieflage-Check: Annahmestelle auf dem VPS

Nimmt die Messungen der Stationen an, prüft sie und legt sie unveränderbar ab.
**Noch ist nichts eingerichtet.** Diese Anleitung ist zum Durchlesen gedacht.

## Was auf dem Server passiert

| | |
|---|---|
| Neue Pakete | `python3-flask`, `python3-cryptography`, `gunicorn` aus den Ubuntu-Quellen, dazu das, was sie selbst brauchen |
| Neuer Benutzer | `schieflage`, ohne Anmeldung und ohne Rechte außerhalb seines Datenordners |
| Programm | `/opt/schieflage`, Messplan in `/etc/schieflage/plan.json` |
| Daten | `/var/lib/schieflage`, etwa 1 GB je Station in acht Wochen |
| Dienste | Annahme (nur für Apache erreichbar), Tagesabschluss 0:20 Uhr, Wache 9:00 Uhr |
| Apache | eine neue Subdomain, in einem eigenen Schritt |

Mail, Nextcloud, WordPress und Firewall bleiben, wie sie sind.

## Voraussetzung

Die Domain ist registriert, und `daten.schieflage-check.de` zeigt per DNS
(A-Eintrag, bei IPv6 auch AAAA) auf den VPS.

## 1. Kopieren (auf dem Laptop)

    scp -r ~/yt-audit/server root@DEIN-SERVER:/root/schieflage-server

## 2. Einrichten (auf dem Server)

Vorher ansehen, was das Skript tut:

    less /root/schieflage-server/einrichtung/einrichten.sh

Dann starten. An die Adresse gehen Meldungen, wenn eine Station ausfällt:

    bash /root/schieflage-server/einrichtung/einrichten.sh --mail DEINE@ADRESSE

Am Ende steht "Fertig". Von außen ist der Dienst jetzt noch nicht erreichbar.

## 3. Subdomain (auf dem Server)

    cp /root/schieflage-server/einrichtung/apache-schieflage.conf /etc/apache2/sites-available/schieflage.conf
    a2enmod proxy proxy_http
    a2ensite schieflage
    apache2ctl configtest

Nur wenn dort `Syntax OK` steht:

    systemctl reload apache2
    certbot --apache --redirect -d daten.schieflage-check.de

Danach zeigt `https://daten.schieflage-check.de` eine kleine Statusseite.

## 4. Erste Station: dein Laptop

    schieflage einladen "Anna, Laptop"

Den Code in der App unter „Ergebnisse übertragen …“ eingeben, einmal messen, dann:

    schieflage stationen
    schieflage befunde

Es sollten acht Suchen angekommen sein und keine Befunde dastehen.

## 5. Sicherung

`/var/lib/schieflage` in das Borg-Backup auf den Odroid aufnehmen. Die laufende
Datenbank `daten.sqlite` kann beim Kopieren gerade in Arbeit sein; gültig ist
deshalb die Kopie `sicherung.sqlite`, die jede Nacht um 0:20 Uhr entsteht.
Die Datei `server.key` gehört dazu: Ohne sie erkennen die Apps den Server nicht wieder.

## Verwalten

    schieflage stationen                  Stationen und letzte Lieferung
    schieflage einladen "Name, Ort"       Einladungscode, gilt 30 Tage und einmal
                                          (Name mit "Dauerstation" beginnen: Meldung
                                          schon nach 12 Stunden statt 3 Tagen)
    schieflage sperren STATION "Grund"    nimmt nichts mehr an, Daten bleiben
    schieflage vergessen STATION          Name und Bundesland entfernen; Helfer können
                                          das in der App auch selbst auslösen
    schieflage befunde 7                  Auffälliges der letzten 7 Tage
    schieflage offen                      Auffälliges, über das du entscheiden musst
    schieflage entscheiden 123 nein "Grund"   diese Lieferung nicht auswerten
    schieflage pruefen                    ganzen Bestand nachrechnen

Suchbegriffe, Pausen und der Anteil der Bildstichproben stehen in
`/etc/schieflage/plan.json`; Änderungen gelten ab dem nächsten Auftrag. Bitte
jedes Mal `version` anpassen, damit in den Daten steht, welcher Plan galt.

### Neue App-Version freigeben

Steht die Messversion einer App nicht in `messversionen` (in
`/etc/schieflage/plan.json`), zählen ihre Messungen nicht. Vor dem Verteilen einer
neuen App also dort ergänzen und `neueste_app` anpassen. Den richtigen Wert
enthält die mitgelieferte `plan.json`.

### Auswerten

Auf dem Laptop im Ordner `yt-audit`:

    rsync -a root@DEIN-SERVER:/var/lib/schieflage/sicherung.sqlite :/var/lib/schieflage/pakete server-daten/
    .venv/bin/python import_server.py server-daten

Das Skript rechnet vorher Kette, Siegel und Pakete nach. Die Regeln, was
übernommen wird, stehen am Anfang von `import_server.py`.

### Wiederherstellen

1. Dienst anhalten: `systemctl stop schieflage`
2. Den gesicherten Ordner nach `/var/lib/schieflage` zurückspielen, mit `server.key`.
3. `sicherung.sqlite` nach `daten.sqlite` kopieren, vorhandene `daten.sqlite-wal`
   und `daten.sqlite-shm` löschen.
4. `chown -R schieflage:schieflage /var/lib/schieflage`
5. `systemctl start schieflage`, danach `schieflage pruefen`.

Lieferungen seit der letzten Sicherung fehlen dann auf dem Server. Die Stationen
haben dafür unterschriebene Quittungen.

## Wieder entfernen

    bash /root/schieflage-server/einrichtung/entfernen.sh

Die Daten bleiben liegen, bis du sie selbst löschst.

## Wie Ergebnisse geschützt sind

**Unterwegs und im Archiv**

- Jede Station unterschreibt jede Lieferung mit einem eigenen Schlüssel.
- Zu jeder Suche nimmt der Server genau ein Ergebnis an. Es gibt keinen Weg, es
  später zu ändern oder zu löschen, auch nicht über die Verwaltung.
- Jede Lieferung enthält den Fingerabdruck der vorherigen. Jede Nacht kommt ein
  Siegel dazu, öffentlich unter `/siegel.json`. Die Stationen behalten
  unterschriebene Quittungen. Ändert später jemand etwas, auch wir selbst,
  passen diese Belege nicht mehr zusammen.

**Vor dem Absenden**

- Messungen müssen vorher angemeldet werden, und je Sechs-Stunden-Fenster zählt
  nur die erste. Mehrfach messen und das Passende abliefern geht nicht.
- Wer anmeldet und dann nur einen Teil liefert, dessen Lauf zählt nicht mit. Ab
  einem Fünftel unvollständiger Läufe meldet der Tagesabschluss die Station.
- Angenommen werden nur Suchen, die im Auftrag stehen.
- Die App sendet direkt aus dem Arbeitsspeicher. Änderungen an den Dateien im
  Messordner wirken nicht.
- Ränge berechnet nur der Server.

**Was sich nicht verhindern lässt**

Wer das Programm selbst umbaut, kann erfundene Daten richtig unterschreiben. Dagegen
hilft nur der Abgleich: Der Server vermerkt Widersprüche (falscher Begriff,
unpassende Uhrzeit, fremde oder doppelte Seiten, unpassende Bilder) und
Stationen, deren Treffer weit von denen der anderen abweichen. Das greift ab vier
Stationen im selben Zeitfenster. Auffälliges wird vermerkt und von Hand
angesehen, nie automatisch gelöscht. Die Schwelle ist vorläufig, sie wird im
Pilot festgelegt.

| Vermerk | Bedeutung |
|---|---|
| `ausser_plan`, `ohne_auftrag`, `verspaetet` | zählt nicht zur Hauptauswertung, sonst harmlos |
| `zeit_passt_nicht`, `sitzung_passt_nicht` | Messzeit passt nicht zur Seite von YouTube |
| `sitzung_mehrfach` | dieselbe Seite wurde schon einmal geliefert |
| `begriff_passt_nicht`, `adresse_passt_nicht` | Seite gehört zu einer anderen Suche |
| `kacheln_fremd`, `nicht_auswertbar` | Reihenfolge und Seite passen nicht zusammen |
| `bild_abweichend` | Bild ist nicht das, was angekündigt war |
| `weicht_stark_ab` | kaum gemeinsame Treffer mit den anderen Stationen |
| `version_unbekannt` | App-Version, die nicht im Messplan steht |

## Wenn jemand aufhört

„Teilnahme beenden“ in der App oder `schieflage vergessen` entfernt Name,
Bundesland und Betriebssystem und sperrt die Station. Die Messungen bleiben unter
der zufälligen Stationsnummer, weil sonst Kette und Siegel zerstört würden. In
älteren Borg-Sicherungen steht der Name noch, bis sie ablaufen. Ob diese Lösung
rechtlich genügt, gehört in die Rechtsklärung vor dem Start mit Helfern.

## Testen

    python3 tests/test_server.py ../app/messung

Spielt mit echten Messdaten 54 Prüfungen durch, darunter die Fälschungsversuche.
