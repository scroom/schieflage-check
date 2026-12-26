"""Verwaltung auf dem Server, aufgerufen über den Befehl "schieflage".

  schieflage einladen "Anna, Hamburg"     neuen Einladungscode erzeugen
  schieflage stationen                    alle Stationen mit letzter Lieferung
  schieflage sperren STATION "Grund"      nimmt nichts mehr an, Daten bleiben
  schieflage entsperren STATION
  schieflage vergessen STATION            Name und Bundesland entfernen (Abmeldung)
  schieflage befunde [TAGE]               Auffaelliges der letzten Tage
  schieflage offen                        Auffaelliges, ueber das noch zu entscheiden ist
  schieflage entscheiden NR ja|nein "Grund"   Lieferung auswerten oder nicht
  schieflage pruefen                      ganzen Bestand nachrechnen
  schieflage abschluss                    Quervergleich und Tagessiegel (nachts)
  schieflage wache [--mail ADRESSE]       meldet ausgefallene Stationen
"""
import os
import secrets
import subprocess
import sys
from datetime import timedelta
from email.message import EmailMessage

from .app import code_hash, erstellen
from .datenbank import BERLIN, ANFANG, jetzt, text, zeit
from .quervergleich import vergleichen

STILL_NACH_TAGEN = 3
DAUERSTATION_NACH_STUNDEN = 12
# Vermerke, die nur die Form betreffen. Sie sagen nichts gegen die Ehrlichkeit
# einer Station; ob eine Suche mitzaehlt, folgt daraus ohne Entscheidung.
NUR_FORM = ("ausser_plan", "ohne_auftrag", "verspaetet", "version_unbekannt")
# Ab so vielen unvollstaendigen planmaessigen Laeufen faellt eine Station auf
UNVOLLSTAENDIG_AUFFAELLIG = 0.2


def _ort(wert):
    return zeit(wert).astimezone(BERLIN).strftime("%d.%m.%Y %H:%M") if wert else "noch nie"


def stand(db):
    return db.execute("""SELECT s.*, MAX(l.empfangen) letzte, COUNT(l.nr) anzahl,
        (SELECT COUNT(*) FROM befunde b JOIN lieferungen x USING (nr) WHERE x.station=s.station
         AND b.befund NOT IN ('ausser_plan','ohne_auftrag','verspaetet','version_unbekannt')) auffaellig
        FROM stationen s LEFT JOIN lieferungen l USING (station) GROUP BY s.station ORDER BY s.angemeldet""").fetchall()


def unvollstaendig(db, tage=14):
    """Planmaessige Laeufe, deren Frist vorbei ist: {Station: (fehlerhaft, gesamt)}.

    Wer einen Lauf anmeldet und nur liefert, was ihm gefaellt, soll auffallen.
    Einzelne Luecken sind normal (Ruhezustand, Abbruch, Sicherheitsabfrage)."""
    nun = jetzt()
    zeilen = db.execute("""SELECT a.station, a.anzahl, COUNT(l.nr) geliefert FROM auftraege a
        LEFT JOIN lieferungen l USING (auftrag) WHERE a.planmaessig=1 AND a.erteilt > ? AND a.gueltig_bis < ?
        GROUP BY a.auftrag""", (text(nun - timedelta(days=tage)), text(nun - timedelta(days=1)))).fetchall()
    ergebnis = {}
    for z in zeilen:
        fehlt, gesamt = ergebnis.get(z["station"], (0, 0))
        ergebnis[z["station"]] = (fehlt + (z["geliefert"] < z["anzahl"]), gesamt + 1)
    return ergebnis


def offene(db):
    """Inhaltlich auffaellige Lieferungen ohne Entscheidung."""
    platzhalter = ",".join("?" * len(NUR_FORM))
    return db.execute(f"""SELECT l.nr, l.station, l.begriff, l.gemessen, GROUP_CONCAT(b.befund, ', ') befunde
        FROM lieferungen l JOIN befunde b USING (nr) WHERE b.befund NOT IN ({platzhalter})
        AND l.nr NOT IN (SELECT nr FROM entscheidungen) GROUP BY l.nr ORDER BY l.nr""", NUR_FORM).fetchall()


def sichern(speicher):
    """Vollständige Kopie der Datenbank für das Backup; die laufende Datei selbst
    könnte beim Kopieren gerade in Arbeit sein."""
    neu = speicher.ordner / "sicherung.sqlite.neu"
    neu.unlink(missing_ok=True)
    with speicher.verbindung() as db:
        db.execute("VACUUM INTO ?", (str(neu),))
    neu.replace(speicher.ordner / "sicherung.sqlite")


def abschluss(app):
    speicher, nun = app.speicher, jetzt()
    for nr, station, begriff, fenster, mitte in vergleichen(speicher, nun - timedelta(days=2)):
        print(f"Auffaellig: {station}, {begriff}, Fenster {fenster}: im Mittel {mitte:g} gemeinsame Treffer (Lieferung {nr})")
    with speicher.verbindung() as db:
        for station, (fehlt, gesamt) in unvollstaendig(db).items():
            if gesamt >= 5 and fehlt / gesamt > UNVOLLSTAENDIG_AUFFAELLIG:
                print(f"Auffaellig: {station}, {fehlt} von {gesamt} angemeldeten Laeufen unvollstaendig geliefert")
        if offene(db):
            print(f"{len(offene(db))} auffaellige Lieferungen warten auf eine Entscheidung: schieflage offen")
    tag = (nun.astimezone(BERLIN) - timedelta(days=1)).strftime("%Y-%m-%d")
    with speicher.verbindung(schreiben=True) as db:
        if db.execute("SELECT 1 FROM siegel WHERE tag=?", (tag,)).fetchone():
            return print(f"Siegel fuer {tag} besteht schon")
        z = db.execute("SELECT nr, kette FROM lieferungen ORDER BY nr DESC LIMIT 1").fetchone()
        nr, kette = (z["nr"], z["kette"]) if z else (0, ANFANG)
        db.execute("INSERT INTO siegel VALUES (?,?,?,?,?)",
                   (tag, nr, kette, text(nun), app.unterschreiben(f"{tag}|{nr}|{kette}")))
    print(f"Siegel {tag}: {nr} Lieferungen, {kette}")


def wache(app, argumente):
    with app.speicher.verbindung() as db:
        still = [z for z in stand(db) if not z["gesperrt"]
                 and zeit(z["letzte"] or z["angemeldet"]) < jetzt() - (
                     timedelta(hours=DAUERSTATION_NACH_STUNDEN) if z["name"].startswith("Dauerstation")
                     else timedelta(days=STILL_NACH_TAGEN))]
    if not still:
        return print("Alle Stationen liefern.")
    zeilen = [f"{z['name']} ({z['station']}): letzte Lieferung {_ort(z['letzte'])}" for z in still]
    print("\n".join(zeilen))
    if len(argumente) == 2 and argumente[0] == "--mail":
        brief = EmailMessage()
        brief["Subject"] = f"Schieflage-Check: {len(still)} Station(en) still"
        brief["To"] = brief["From"] = argumente[1]
        brief.set_content("Diese Stationen haben laenger nichts geliefert:\n\n" + "\n".join(zeilen))
        subprocess.run(["/usr/sbin/sendmail", "-t"], input=brief.as_bytes(), check=True)


def main():
    befehl, *rest = sys.argv[1:] or ["hilfe"]
    if befehl not in {"einladen", "stationen", "sperren", "entsperren", "vergessen", "befunde", "offen", "entscheiden", "pruefen", "abschluss", "wache"}:
        return print(__doc__)
    os.umask(0o027)
    app = erstellen()
    speicher = app.speicher
    if befehl == "abschluss":
        abschluss(app)
        return sichern(speicher)
    if befehl == "wache":
        return wache(app, rest)
    if befehl == "pruefen":
        fehler = speicher.kette_pruefen()
        print("\n".join(fehler) if fehler else "Bestand unversehrt: Hashkette, Dateien und Siegel stimmen.")
        return sys.exit(bool(fehler))
    with speicher.verbindung(schreiben=True) as db:
        if befehl == "einladen":
            if not rest:
                return print('Bitte einen Namen angeben: schieflage einladen "Anna, Hamburg"')
            alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
            code = "-".join("".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(4))
            db.execute("INSERT INTO einladungen VALUES (?,?,?,?,NULL)",
                       (code_hash(code), rest[0], text(jetzt()), text(jetzt() + timedelta(days=30))))
            print(f"Einladung fuer {rest[0]}: {code}\nGilt 30 Tage und nur einmal. Der Code wird nicht gespeichert.")
        elif befehl == "stationen":
            luecken = unvollstaendig(db)
            for z in stand(db):
                fehlt, gesamt = luecken.get(z["station"], (0, 0))
                print(f"{z['station']}  {z['name'][:24]:24}  {z['region'] or '-':22}  {z['anzahl']:6} Lieferungen, "
                      f"{z['auffaellig']} auffaellig, {fehlt} von {gesamt} Laeufen unvollstaendig, letzte {_ort(z['letzte'])}{'  GESPERRT' if z['gesperrt'] else ''}")
        elif befehl in ("sperren", "entsperren"):
            grund = rest[1] if len(rest) > 1 else ""
            wert = text(jetzt()) if befehl == "sperren" else None
            anzahl = db.execute("UPDATE stationen SET gesperrt=?, grund=? WHERE station=?", (wert, grund, rest[0] if rest else "")).rowcount
            if anzahl:
                speicher.melden(db, befehl, rest[0])  # der Grund koennte Namen enthalten
            print(f"{befehl}: {rest[0]}" if anzahl else "Station nicht gefunden")
        elif befehl == "vergessen":
            if not rest or not db.execute("SELECT 1 FROM stationen WHERE station=?", (rest[0],)).fetchone():
                return print("Station nicht gefunden")
            speicher.station_vergessen(db, rest[0])
            print(f"{rest[0]}: Name und Bundesland entfernt. Die Sicherung wird heute Nacht erneuert.")
        elif befehl == "offen":
            for z in offene(db):
                print(f"Nr. {z['nr']}  {z['station']}  {_ort(z['gemessen'])}  {z['begriff'][:22]:22}  {z['befunde']}")
        elif befehl == "entscheiden":
            if len(rest) != 3 or rest[1] not in ("ja", "nein") or not rest[0].isdigit():
                return print('Aufruf: schieflage entscheiden NR ja|nein "Grund"')
            if not db.execute("SELECT 1 FROM lieferungen WHERE nr=?", (rest[0],)).fetchone():
                return print("Lieferung nicht gefunden")
            db.execute("INSERT INTO entscheidungen (nr, zeit, verwenden, grund) VALUES (?,?,?,?)",
                       (rest[0], text(jetzt()), int(rest[1] == "ja"), rest[2]))
            print(f"Lieferung {rest[0]} wird {'ausgewertet' if rest[1] == 'ja' else 'nicht ausgewertet'}: {rest[2]}")
        elif befehl == "befunde":
            seit = text(jetzt() - timedelta(days=int(rest[0]) if rest else 7))
            for z in db.execute("SELECT b.*, l.station, l.begriff FROM befunde b JOIN lieferungen l USING (nr) "
                                "WHERE b.zeit > ? ORDER BY b.id", (seit,)):
                print(f"{_ort(z['zeit'])}  {z['station']}  Nr. {z['nr']}  {z['begriff'][:22]:22}  {z['befund']}  {z['einzelheiten'] or ''}")


if __name__ == "__main__":
    main()
