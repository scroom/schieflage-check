"""Speicher des Servers: SQLite für die Verwaltung, Dateien für die Pakete.

Grundregel: Was einmal angenommen ist, wird nie geändert oder gelöscht. Dafür
sorgen Sperren in der Datenbank (Trigger) und eine Hashkette: Jede Lieferung
enthält den Fingerabdruck der vorherigen. Wer nachträglich etwas ändert oder
entfernt, zerstört alle folgenden Glieder. Bewertungen ("auffällig") stehen
getrennt und werden nur ergänzt.
"""
import hashlib
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

BERLIN = ZoneInfo("Europe/Berlin")
ANFANG = "0" * 64

SCHEMA = """
CREATE TABLE IF NOT EXISTS einladungen (
  code_hash TEXT PRIMARY KEY, name TEXT NOT NULL, erstellt TEXT NOT NULL,
  gueltig_bis TEXT NOT NULL, station TEXT);
CREATE TABLE IF NOT EXISTS stationen (
  station TEXT PRIMARY KEY, name TEXT NOT NULL, schluessel TEXT NOT NULL UNIQUE,
  region TEXT, system TEXT, einwilligung TEXT, angemeldet TEXT NOT NULL, gesperrt TEXT, grund TEXT);
CREATE TABLE IF NOT EXISTS auftraege (
  auftrag TEXT PRIMARY KEY, station TEXT NOT NULL REFERENCES stationen, art TEXT NOT NULL,
  erteilt TEXT NOT NULL, gueltig_bis TEXT NOT NULL, fenster TEXT NOT NULL,
  planmaessig INTEGER NOT NULL, plan TEXT NOT NULL,
  begriffe TEXT NOT NULL, anzahl INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS lieferungen (
  nr INTEGER PRIMARY KEY, station TEXT NOT NULL REFERENCES stationen, auftrag TEXT,
  satz TEXT, begriff TEXT NOT NULL, reihe TEXT NOT NULL, gemessen TEXT, empfangen TEXT NOT NULL,
  status TEXT NOT NULL, sha256 TEXT NOT NULL UNIQUE, signatur TEXT NOT NULL, signiert_am TEXT NOT NULL,
  sitzung TEXT, bild_sha256 TEXT, bild_verlangt INTEGER NOT NULL, kette TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS eine_je_suche ON lieferungen (auftrag, begriff, reihe)
  WHERE auftrag IS NOT NULL;
CREATE INDEX IF NOT EXISTS nach_sitzung ON lieferungen (sitzung);
CREATE TABLE IF NOT EXISTS bilder (nr INTEGER PRIMARY KEY REFERENCES lieferungen, empfangen TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS befunde (
  id INTEGER PRIMARY KEY, nr INTEGER NOT NULL REFERENCES lieferungen, zeit TEXT NOT NULL,
  befund TEXT NOT NULL, einzelheiten TEXT);
CREATE TABLE IF NOT EXISTS entscheidungen (
  id INTEGER PRIMARY KEY, nr INTEGER NOT NULL REFERENCES lieferungen, zeit TEXT NOT NULL,
  verwenden INTEGER NOT NULL, grund TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS siegel (
  tag TEXT PRIMARY KEY, bis_nr INTEGER NOT NULL, kette TEXT NOT NULL, erstellt TEXT NOT NULL, signatur TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS protokoll (
  id INTEGER PRIMARY KEY, zeit TEXT NOT NULL, ereignis TEXT NOT NULL, station TEXT, einzelheiten TEXT);
"""
UNVERAENDERLICH = ("lieferungen", "bilder", "befunde", "entscheidungen", "siegel", "protokoll", "auftraege")


def jetzt():
    return datetime.now(timezone.utc)


def text(zeit):
    return zeit.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def zeit(wert):
    """Liest eine Zeitangabe mit Zeitzone; ohne Zone oder unlesbar: None."""
    try:
        gelesen = datetime.fromisoformat(str(wert).replace("Z", "+00:00"))
    except ValueError:
        return None
    return gelesen if gelesen.tzinfo else None


def fenster_von(zeitpunkt):
    """Sechs-Stunden-Fenster in deutscher Zeit, z. B. 2027-03-01/12"""
    ort = zeitpunkt.astimezone(BERLIN)
    return f"{ort:%Y-%m-%d}/{ort.hour // 6 * 6:02d}"


def kettenglied(vorher, nr, station, auftrag, sha256, empfangen):
    teile = "|".join([vorher, str(nr), station, auftrag or "-", sha256, empfangen])
    return hashlib.sha256(teile.encode()).hexdigest()


class Speicher:
    def __init__(self, ordner):
        self.ordner = Path(ordner)
        self.ordner.mkdir(parents=True, exist_ok=True)
        with self.verbindung() as db:
            db.executescript(SCHEMA)
            for tabelle in UNVERAENDERLICH:
                for tat in ("UPDATE", "DELETE"):
                    db.execute(f"CREATE TRIGGER IF NOT EXISTS {tabelle}_{tat.lower()} BEFORE {tat} ON {tabelle} "
                               f"BEGIN SELECT RAISE(ABORT, '{tabelle}: Eintraege sind unveraenderlich'); END")

    @contextmanager
    def verbindung(self, schreiben=False):
        db = sqlite3.connect(self.ordner / "daten.sqlite", timeout=20, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("PRAGMA recursive_triggers=ON")  # sonst umgeht REPLACE die Sperren
        db.execute("PRAGMA secure_delete=ON")  # Entferntes wird überschrieben, nicht nur freigegeben
        try:
            if schreiben:
                db.execute("BEGIN IMMEDIATE")
            yield db
            if db.in_transaction:
                db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    def melden(self, db, ereignis, station=None, einzelheiten=None):
        db.execute("INSERT INTO protokoll (zeit, ereignis, station, einzelheiten) VALUES (?,?,?,?)",
                   (text(jetzt()), ereignis, station, einzelheiten))

    def station_vergessen(self, db, station):
        """Entfernt alles, was eine Station mit einem Menschen verbindet. Die
        Messungen bleiben unter der zufälligen Stationsnummer erhalten."""
        db.execute("UPDATE einladungen SET name='(abgemeldet)' WHERE station=?", (station,))
        db.execute("UPDATE stationen SET name='(abgemeldet)', region=NULL, system=NULL, grund=NULL, "
                   "gesperrt=COALESCE(gesperrt, ?) WHERE station=?", (text(jetzt()), station))
        self.melden(db, "abgemeldet", station)

    # --- Dateien: Name = Fingerabdruck des Inhalts, danach nur noch lesbar ---
    def pfad(self, art, sha256):
        endung = {"pakete": ".json.gz", "bilder": ".jpg"}[art]
        return self.ordner / art / sha256[:2] / (sha256 + endung)

    def ablegen(self, art, sha256, inhalt):
        ziel = self.pfad(art, sha256)
        if ziel.exists():
            return
        ziel.parent.mkdir(parents=True, exist_ok=True)
        neu = ziel.with_name(f".{ziel.name}.{os.getpid()}")
        with open(neu, "wb") as datei:
            datei.write(inhalt)
            datei.flush()
            os.fsync(datei.fileno())
        os.chmod(neu, 0o440)
        os.replace(neu, ziel)

    # --- Prüfung des ganzen Bestands -----------------------------------------
    def kette_pruefen(self):
        """Rechnet alles nach. Gibt eine Liste von Fehlern zurück, leer = unversehrt."""
        fehler, vorher, erwartet = [], ANFANG, 1
        with self.verbindung() as db:
            siegel = {z["bis_nr"]: z for z in db.execute("SELECT * FROM siegel")}
            for z in db.execute("SELECT * FROM lieferungen ORDER BY nr"):
                if z["nr"] != erwartet:
                    fehler.append(f"Lieferung {erwartet} fehlt")
                    erwartet = z["nr"]
                glied = kettenglied(vorher, z["nr"], z["station"], z["auftrag"], z["sha256"], z["empfangen"])
                if glied != z["kette"]:
                    fehler.append(f"Lieferung {z['nr']}: Hashkette stimmt nicht")
                datei = self.pfad("pakete", z["sha256"])
                if not datei.exists():
                    fehler.append(f"Lieferung {z['nr']}: Datei fehlt")
                elif hashlib.sha256(datei.read_bytes()).hexdigest() != z["sha256"]:
                    fehler.append(f"Lieferung {z['nr']}: Datei wurde veraendert")
                if z["nr"] in siegel and siegel[z["nr"]]["kette"] != z["kette"]:
                    fehler.append(f"Siegel vom {siegel[z['nr']]['tag']} passt nicht zu Lieferung {z['nr']}")
                vorher, erwartet = z["kette"], z["nr"] + 1
            for bis_nr, s in siegel.items():
                if bis_nr >= erwartet:
                    fehler.append(f"Siegel vom {s['tag']}: Lieferungen nach {erwartet - 1} fehlen")
        return fehler


def frist(minuten):
    return timedelta(minutes=minuten)
