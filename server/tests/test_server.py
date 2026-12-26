"""Tests der Annahmestelle, einschließlich Fälschungsversuchen.

Benötigt echte Messdaten der App:  python3 tests/test_server.py <Messordner>
"""
import base64
import copy
import gzip
import hashlib
import json
import os
import random
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey  # noqa: E402
from schieflage import app as annahme, datenbank, quervergleich, verwaltung  # noqa: E402

QUELLE = Path(sys.argv[1])
UHR = [datetime(2026, 12, 26, 15, 26, 0, tzinfo=timezone.utc)]
for modul in (annahme, datenbank, quervergleich, verwaltung):
    modul.jetzt = lambda: UHR[0]
ORDNER = Path(tempfile.mkdtemp())
plan = json.loads((Path(__file__).parent.parent / "plan.json").read_text())
plan.update(bildanteil=1.0, messversionen=["85d32edace"])
(ORDNER / "plan.json").write_text(json.dumps(plan))
server = annahme.erstellen(ORDNER / "daten", ORDNER / "plan.json")
netz = server.test_client()
speicher = server.speicher
ergebnisse = []


def pruefe(name, bedingung, zusatz=""):
    ergebnisse.append(bool(bedingung))
    print(("  ok     " if bedingung else "  FEHLER ") + name, zusatz if not bedingung else "")


class Station:
    def __init__(self):
        self.schluessel, self.name = Ed25519PrivateKey.generate(), ""
        self.b64 = annahme.oeffentlich(self.schluessel)

    def senden(self, pfad, koerper=b"", schluessel=None, versatz=0, nachher=None):
        if not isinstance(koerper, bytes):
            koerper = json.dumps(koerper).encode()
        stempel = datenbank.text(UHR[0] + timedelta(seconds=versatz))
        nachricht = f"POST\n{pfad}\n{stempel}\n{hashlib.sha256(koerper).hexdigest()}"
        signatur = base64.b64encode((schluessel or self.schluessel).sign(nachricht.encode())).decode()
        antwort = netz.post(pfad, data=nachher or koerper, headers={
            "X-Station": self.name, "X-Zeit": stempel, "X-Signatur": signatur, "Content-Type": "application/octet-stream"})
        return antwort.status_code, antwort.get_json()

    def anmelden(self, code):
        status, antwort = self.senden("/api/v1/anmelden", {"einladung": code, "schluessel": self.b64, "region": "Nordrhein-Westfalen", "system": "test", "einwilligung": "test"})
        if status == 200:
            self.name = antwort["station"]
        return status, antwort


def einladen(name):
    code = "".join(random.choice("ABCDEFGH234567") for _ in range(16))
    with speicher.verbindung(schreiben=True) as db:
        db.execute("INSERT INTO einladungen VALUES (?,?,?,?,NULL)", (annahme.code_hash(code), name, datenbank.text(UHR[0]), datenbank.text(UHR[0] + timedelta(days=30))))
    return code


def neue_station(name="Test"):
    s = Station()
    s.anmelden(einladen(name))
    return s


def pakete(lauf_nr, reihe=None):
    lauf = json.loads(sorted((QUELLE / "laeufe").glob("*.json"))[lauf_nr].read_text())
    for suche in lauf["suchen"]:
        if reihe is not None and suche.get("reihe") != reihe:
            continue
        bild = QUELLE / suche["bildschirmfoto"]
        yield {"format": 1, "auftrag": None, "satz": suche["satz"], "reihe": "-", "messversion": lauf["messversion"],
               "suche": {k: suche[k] for k in ("begriff", "zeit", "status", "url", "sichtbar", "shorts")},
               "seitendaten": gzip.decompress((QUELLE / suche["rohdaten"]).read_bytes()).decode(),
               "sichtbarkeit": json.loads((QUELLE / suche["sichtbarkeit"]).read_text()),
               "bild_sha256": hashlib.sha256(bild.read_bytes()).hexdigest() if bild.exists() else None,
               "_bild": bild}


def packen(paket):
    return gzip.compress(json.dumps({k: v for k, v in paket.items() if k[0] != "_"}).encode(), mtime=0)


def befunde(nr):
    with speicher.verbindung() as db:
        return {z["befund"] for z in db.execute("SELECT befund FROM befunde WHERE nr=?", (nr,))}


print("Anmeldung")
s, code = Station(), einladen("Anna")
pruefe("falscher Code", Station().anmelden("ABCD-EFGH-2345-2345")[0] == 403)
pruefe("Code gilt", s.anmelden(code)[0] == 200)
pruefe("Wiederholung derselben Station", s.anmelden(code)[1]["station"] == s.name)
pruefe("Code nur einmal verwendbar", Station().anmelden(code)[0] == 403)
pruefe("Uhr falsch: Serverzeit genannt", s.senden("/api/v1/auftrag", {"art": "messung"}, versatz=-3600)[1].get("serverzeit"))

print("Ehrliche Messung")
status, auftrag = s.senden("/api/v1/auftrag", {"art": "messung"})
pruefe("Auftrag", status == 200 and auftrag["planmaessig"] and len(auftrag["suchen"]) == 8)
echte = list(pakete(0))
belege = []
for p in echte:
    p["auftrag"] = auftrag["auftrag"]
    UHR[0] = datenbank.zeit(p["suche"]["zeit"]) + timedelta(seconds=25)
    belege.append(s.senden("/api/v1/lieferung", packen(p)))
pruefe("acht Pakete angenommen", all(b[0] == 200 for b in belege), belege[0])
gefunden = [befunde(b[1]["nr"]) for b in belege]
pruefe("kein Befund bei echten Daten", not any(gefunden), gefunden)
b = belege[0][1]
try:
    Ed25519PublicKey.from_public_bytes(base64.b64decode(s.anmelden(code)[1]["serverschluessel"])).verify(
        base64.b64decode(b["unterschrift"]), f"{b['nr']}|{b['kette']}|{b['empfangen']}|{b['sha256']}".encode())
    beleg_echt = True
except Exception:
    beleg_echt = False
pruefe("Quittung ist vom Server unterschrieben", beleg_echt)
pruefe("Bild passt zum Fingerabdruck", s.senden(f"/api/v1/bild/{b['nr']}", echte[0]["_bild"].read_bytes())[0] == 200)
pruefe("anderes Bild abgelehnt und vermerkt", s.senden(f"/api/v1/bild/{belege[1][1]['nr']}", echte[0]["_bild"].read_bytes())[0] == 400
       and "bild_abweichend" in befunde(belege[1][1]["nr"]))
pruefe("dasselbe Paket nochmals: gleiche Quittung", s.senden("/api/v1/lieferung", packen(echte[-1]))[1].get("nr") == 8)

print("Fälschungsversuche")
fremd = neue_station("Fremd")
p = copy.deepcopy(echte[0])
daten = packen(p)
pruefe("unterwegs verändert", s.senden("/api/v1/lieferung", daten, nachher=packen(echte[1]))[0] == 401)
pruefe("mit fremdem Schlüssel", s.senden("/api/v1/lieferung", daten, schluessel=fremd.schluessel)[0] == 401)
pruefe("fremder Auftrag", fremd.senden("/api/v1/lieferung", daten)[0] in (400, 409))
p["sichtbarkeit"]["tiles"].reverse()
pruefe("zweite, geänderte Fassung derselben Suche", s.senden("/api/v1/lieferung", packen(p))[1] == {"fehler": "schon_geliefert"})
pruefe("zweiter Auftrag im Fenster zählt nicht", not s.senden("/api/v1/auftrag", {"art": "messung"})[1]["planmaessig"])


def versuch(aendern, warten=timedelta(0), bei=0):
    """Frische Station liefert eine veränderte Fassung einer echten Messung."""
    t = neue_station()
    p = copy.deepcopy(echte[bei])
    gemessen = datenbank.zeit(p["suche"]["zeit"])
    UHR[0] = gemessen - timedelta(seconds=5)
    p["auftrag"] = t.senden("/api/v1/auftrag", {"art": "messung"})[1]["auftrag"]
    aendern(p)
    UHR[0] = gemessen + timedelta(seconds=30) + warten
    status, antwort = t.senden("/api/v1/lieferung", packen(p))
    return befunde(antwort["nr"]) if status == 200 else {f"abgelehnt {status}"}


def id_tausch(p):
    for k in p["sichtbarkeit"]["tiles"][:8]:
        k[0] = "x" + k[0][1:]


pruefe("Sitzung schon einmal geliefert", "sitzung_mehrfach" in versuch(lambda p: None))
pruefe("Seite eines anderen Begriffs", "begriff_passt_nicht" in versuch(lambda p: p.update(seitendaten=echte[1]["seitendaten"])))
pruefe("erfundene Kacheln", "kacheln_fremd" in versuch(id_tausch))
pruefe("zu spät geliefert", "verspaetet" in versuch(lambda p: None, timedelta(hours=2)))
pruefe("Messzeit verschoben", "zeit_passt_nicht" in versuch(lambda p: p["suche"].update(zeit="2026-12-26T20:00:00+01:00")))
pruefe("alte Seite neu datiert", "sitzung_passt_nicht" in versuch(lambda p: (p["suche"].update(zeit="2026-12-26T16:58:00+01:00")), timedelta(minutes=33)))
pruefe("Begriff, der nicht im Auftrag steht", versuch(lambda p: p["suche"].update(begriff="Etwas anderes")) == {"abgelehnt 400"})
pruefe("zweite Fassung unter anderer Reihe", versuch(lambda p: p.update(reihe="s1")) == {"abgelehnt 400"})
pruefe("leere Auftragsnummer", versuch(lambda p: p.update(auftrag="")) == {"abgelehnt 400"})
pruefe("Müll statt Paket", s.senden("/api/v1/lieferung", b"\x1f\x8bquatsch")[0] == 400)
pruefe("Entpackbombe", s.senden("/api/v1/lieferung", gzip.compress(b"0" * 60_000_000))[0] == 400)
pruefe("kaputte Struktur stürzt nicht ab", s.senden("/api/v1/lieferung", packen({**echte[0], "auftrag": None, "seitendaten": "[1,2"}))[0] == 200)
pruefe("Kachel als Zahl", s.senden("/api/v1/lieferung", packen({**echte[0], "sichtbarkeit": {"tiles": [[1, 2]]}}))[0] == 400)

print("Quervergleich")
UHR[0] = datetime(2026, 12, 26, 15, 40, tzinfo=timezone.utc)
gruppe = [neue_station(f"G{i}") for i in range(4)]
for i, reihe in enumerate(("u", "s1", "s2")):
    for p in pakete(1, reihe):
        gruppe[i].senden("/api/v1/lieferung", packen(p))
falsche = list(pakete(1, "u"))
for i, p in enumerate(falsche):  # vierte Station liefert zu jedem Begriff die Treffer eines anderen
    q = falsche[(i + 1) % 8]
    p.update(seitendaten=q["seitendaten"] + " ", sichtbarkeit=q["sichtbarkeit"])
    gruppe[3].senden("/api/v1/lieferung", packen(p))
alle = quervergleich.vergleichen(speicher, UHR[0] - timedelta(days=1))
auffaellig = [z for z in alle if z[1] in {g.name for g in gruppe}]
namen = {z[1] for z in auffaellig}
pruefe("nur die fälschende Station fällt auf", namen == {gruppe[3].name}, auffaellig)
pruefe("bei allen acht Begriffen", len(auffaellig) == 8, len(auffaellig))
pruefe("auch die Einzelfälschung von oben fällt auf", len(alle) == 9, alle)
pruefe("zweiter Durchgang meldet nichts doppelt", not quervergleich.vergleichen(speicher, UHR[0] - timedelta(days=1)))

print("Verschwiegene Läufe, Sperren, Abmelden")
UHR[0] = datetime(2026, 12, 27, 8, 0, tzinfo=timezone.utc)
stumm, fleissig = neue_station("Verschweiger"), neue_station("Fleissig")
einzeln = list(pakete(0))
for tag in range(6):
    stumm.senden("/api/v1/auftrag", {"art": "messung"})
    nummer = fleissig.senden("/api/v1/auftrag", {"art": "messung"})[1]["auftrag"]
    for p in einzeln:
        p["auftrag"] = nummer
        fleissig.senden("/api/v1/lieferung", packen(p))
    UHR[0] += timedelta(days=1)
UHR[0] += timedelta(days=1)
with speicher.verbindung() as db:
    luecken = verwaltung.unvollstaendig(db)
pruefe("angemeldet und nichts geliefert: fällt auf", luecken.get(stumm.name) == (6, 6), luecken)
pruefe("vollständig geliefert: keine Lücke", luecken.get(fleissig.name) == (0, 6), luecken)
antworten = [fleissig.senden("/api/v1/auftrag", {"art": "messung"})[0] for _ in range(21)]
pruefe("Höchstzahl Aufträge je Tag", antworten == [200] * 20 + [429], antworten)
with speicher.verbindung(schreiben=True) as db:
    db.execute("UPDATE stationen SET gesperrt='x' WHERE station=?", (stumm.name,))
pruefe("gesperrte Station darf nichts mehr", stumm.senden("/api/v1/auftrag", {"art": "messung"}) == (403, {"fehler": "gesperrt"}))
ohne = Station()
pruefe("ohne Einwilligung keine Anmeldung", ohne.senden("/api/v1/anmelden", {
    "einladung": einladen("X"), "schluessel": ohne.b64, "region": ""})[1] == {"fehler": "einwilligung_fehlt"})
with speicher.verbindung() as db:
    vorher = db.execute("SELECT COUNT(*) FROM lieferungen").fetchone()[0]
pruefe("Abmelden", fleissig.senden("/api/v1/abmelden", {})[1] == {"abgemeldet": True})
with speicher.verbindung() as db:
    z = db.execute("SELECT * FROM stationen WHERE station=?", (fleissig.name,)).fetchone()
    pruefe("Name und Bundesland sind weg, Messungen bleiben", (z["name"], z["region"]) == ("(abgemeldet)", None)
           and db.execute("SELECT COUNT(*) FROM lieferungen").fetchone()[0] == vorher)
    db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
pruefe("Name steht auch nicht mehr in der Datei", b"Fleissig" not in (ORDNER / "daten" / "daten.sqlite").read_bytes())
pruefe("danach keine Messung mehr möglich", fleissig.senden("/api/v1/auftrag", {"art": "messung"})[0] == 403)
from contextlib import redirect_stdout  # noqa: E402
from io import StringIO  # noqa: E402
neu = neue_station("Neuling")
for tage, erwartet in ((2, False), (2, True)):
    UHR[0] += timedelta(days=tage)
    with redirect_stdout(StringIO()) as ausgabe:
        verwaltung.wache(server, [])
    pruefe(f"Ausfallmeldung {'nach vier' if erwartet else 'noch nicht nach zwei'} stillen Tagen", (neu.name in ausgabe.getvalue()) == erwartet)
UHR[0] = datetime(2026, 12, 26, 15, 40, tzinfo=timezone.utc)

print("Archiv")
verwaltung.abschluss(server)
pruefe("Bestand unversehrt", not speicher.kette_pruefen(), speicher.kette_pruefen())
pfad = ORDNER / "daten" / "daten.sqlite"
for tat in ("UPDATE lieferungen SET begriff='x' WHERE nr=2", "DELETE FROM lieferungen WHERE nr=2", "DELETE FROM befunde",
            "INSERT OR REPLACE INTO siegel VALUES ('2026-12-25',0,'x','x','x')"):
    try:
        with speicher.verbindung(schreiben=True) as db:
            db.execute(tat)
        geschuetzt = False
    except sqlite3.IntegrityError:
        geschuetzt = True
    pruefe(f"gesperrt: {tat[:34]}", geschuetzt)
with speicher.verbindung() as db:
    z = db.execute("SELECT * FROM lieferungen WHERE nr=3").fetchone()
datei = speicher.pfad("pakete", z["sha256"])
sicher = datei.read_bytes()
os.chmod(datei, 0o640)
datei.write_bytes(sicher + b"x")
pruefe("Datei geändert: fällt auf", any("Lieferung 3" in f for f in speicher.kette_pruefen()))
datei.write_bytes(sicher)
db = sqlite3.connect(pfad)
db.execute("DROP TRIGGER lieferungen_delete")
db.execute("DELETE FROM lieferungen WHERE nr=(SELECT MAX(nr) FROM lieferungen)")
db.commit()
pruefe("letzte Lieferung trotz Sperre entfernt: Siegel schlägt an", speicher.kette_pruefen(), speicher.kette_pruefen())
db.execute("DELETE FROM lieferungen WHERE nr=4")
db.commit()
pruefe("Lieferung aus der Mitte entfernt: Kette schlägt an", any("Lieferung 4 fehlt" in f for f in speicher.kette_pruefen()))
pruefe("Statusseite", netz.get("/").status_code == 200 and netz.get("/siegel.json").get_json()["siegel"])
print(f"{sum(ergebnisse)} von {len(ergebnisse)} bestanden")
sys.exit(not all(ergebnisse))
