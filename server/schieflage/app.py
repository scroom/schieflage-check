"""Annahmestelle für die Messstationen (Flask).

Jede Anfrage einer Station ist mit ihrem eigenen Schlüssel unterschrieben.
IP-Adressen werden weder gelesen noch gespeichert.
"""
import base64
import hashlib
import json
import os
import random
import re
import secrets
import zlib
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from flask import Flask, g, jsonify, render_template_string, request

from .datenbank import ANFANG, Speicher, fenster_von, frist, jetzt, kettenglied, text, zeit
from .pruefung import paket_pruefen

FORMAT = 1
MAX_ENTPACKT = 40 * 1024 * 1024
REIHEN = {"-", "u", "s1", "s2"}
ARTEN = {"messung": {"-"}, "vergleich": {"u", "s1", "s2"}}  # Art des Laufs: zugehörige Reihen
STATUS = {"ok", "few_results", "captcha", "error", "consent_failed", "consent_reappeared"}
REGIONEN = ["Baden-Württemberg", "Bayern", "Berlin", "Brandenburg", "Bremen", "Hamburg", "Hessen",
            "Mecklenburg-Vorpommern", "Niedersachsen", "Nordrhein-Westfalen", "Rheinland-Pfalz",
            "Saarland", "Sachsen", "Sachsen-Anhalt", "Schleswig-Holstein", "Thüringen", ""]


class Abgelehnt(Exception):
    def __init__(self, status, fehler, **mehr):
        super().__init__(fehler)
        self.status, self.antwort = status, {"fehler": fehler, **mehr}


def code_hash(code):
    return hashlib.sha256(re.sub(r"[^A-Z2-7]", "", code.upper()).encode()).hexdigest()


def serverschluessel(ordner):
    datei = Path(ordner) / "server.key"
    if not datei.exists():
        roh = Ed25519PrivateKey.generate().private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        griff = os.open(datei, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o400)
        with os.fdopen(griff, "wb") as ziel:
            ziel.write(roh)
    return serialization.load_pem_private_key(datei.read_bytes(), None)


def oeffentlich(schluessel):
    return base64.b64encode(schluessel.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()


def json_lesen():
    daten = request.get_json(force=True, silent=True)
    return daten if isinstance(daten, dict) else {}


def entpacken(daten):
    entpacker = zlib.decompressobj(31)
    inhalt = entpacker.decompress(daten, MAX_ENTPACKT)
    if entpacker.unconsumed_tail or not entpacker.eof or entpacker.unused_data:
        raise ValueError("Paket zu groß oder unvollständig")
    return inhalt


def paket_lesen(daten):
    """Nur die Form wird hier verlangt; den Inhalt beurteilt pruefung.py."""
    paket = json.loads(entpacken(daten))
    suche, sicht = paket["suche"], paket.get("sichtbarkeit")
    if paket["format"] != FORMAT or not isinstance(suche["begriff"], str) or len(suche["begriff"]) > 200:
        raise ValueError("Format")
    if suche["status"] not in STATUS or paket.get("reihe", "-") not in REIHEN:
        raise ValueError("Status")
    if paket.get("auftrag") is not None and not re.fullmatch(r"[0-9a-f]{32}", str(paket["auftrag"])):
        raise ValueError("Auftrag")
    if paket.get("bild_sha256") is not None and not re.fullmatch(r"[0-9a-f]{64}", str(paket["bild_sha256"])):
        raise ValueError("Bild")
    if paket.get("seitendaten") is not None:
        if not isinstance(paket["seitendaten"], str):
            raise ValueError("Seitendaten")
        for kachel in sicht["tiles"]:
            if not (isinstance(kachel, list) and len(kachel) >= 2 and isinstance(kachel[0], str)):
                raise ValueError("Kacheln")
    elif suche["status"] == "ok":
        raise ValueError("Seitendaten fehlen")
    return paket


def erstellen(ordner=None, plandatei=None):
    ordner = Path(ordner or os.environ.get("SCHIEFLAGE_DATEN", "/var/lib/schieflage"))
    plandatei = Path(plandatei or os.environ.get("SCHIEFLAGE_PLAN", "/etc/schieflage/plan.json"))
    speicher = Speicher(ordner)
    schluessel = serverschluessel(ordner)
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024
    app.json.ensure_ascii = False
    app.speicher = speicher

    def plan():
        return json.loads(plandatei.read_text(encoding="utf-8"))

    def unterschreiben(nachricht):
        return base64.b64encode(schluessel.sign(nachricht.encode())).decode()

    def beleg(z):
        nachricht = f"{z['nr']}|{z['kette']}|{z['empfangen']}|{z['sha256']}"
        return {"nr": z["nr"], "kette": z["kette"], "empfangen": z["empfangen"], "sha256": z["sha256"],
                "unterschrift": unterschreiben(nachricht), "bild_erwuenscht": bool(z["bild_verlangt"])}

    def unterschrift_pruefen(schluessel_b64):
        stempel = request.headers.get("X-Zeit", "")
        gesendet = zeit(stempel)
        if gesendet is None or abs(gesendet - jetzt()) > frist(5):
            raise Abgelehnt(401, "uhrzeit", serverzeit=text(jetzt()))
        g.sha256 = hashlib.sha256(request.get_data()).hexdigest()
        g.signatur, g.signiert_am = request.headers.get("X-Signatur", ""), stempel
        nachricht = f"{request.method}\n{request.path}\n{stempel}\n{g.sha256}"
        try:
            Ed25519PublicKey.from_public_bytes(base64.b64decode(schluessel_b64, validate=True)).verify(
                base64.b64decode(g.signatur, validate=True), nachricht.encode())
        except (InvalidSignature, ValueError):
            raise Abgelehnt(401, "unterschrift")

    def station_pruefen():
        with speicher.verbindung() as db:
            z = db.execute("SELECT * FROM stationen WHERE station=?", (request.headers.get("X-Station", ""),)).fetchone()
        if z is None:
            raise Abgelehnt(401, "unbekannte_station")
        unterschrift_pruefen(z["schluessel"])
        if z["gesperrt"]:
            raise Abgelehnt(403, "gesperrt")
        return z["station"]

    @app.errorhandler(Abgelehnt)
    def abgelehnt(fehler):
        return jsonify(fehler.antwort), fehler.status

    @app.errorhandler(413)
    def zu_gross(_):
        return jsonify({"fehler": "zu_gross"}), 413

    @app.post("/api/v1/anmelden")
    def anmelden():
        daten = json_lesen()
        neu, region = str(daten.get("schluessel", "")), str(daten.get("region", ""))
        unterschrift_pruefen(neu)
        if region not in REGIONEN:
            raise Abgelehnt(400, "region")
        if not daten.get("einwilligung"):  # Fassung des Textes, dem zugestimmt wurde
            raise Abgelehnt(400, "einwilligung_fehlt")
        with speicher.verbindung(schreiben=True) as db:
            z = db.execute("SELECT station FROM stationen WHERE schluessel=?", (neu,)).fetchone()
            if z:  # Antwort ging beim ersten Mal verloren
                return jsonify({"station": z["station"], "serverschluessel": oeffentlich(schluessel)})
            versuche = db.execute("SELECT COUNT(*) FROM protokoll WHERE ereignis='einladung_falsch' AND zeit > ?",
                                  (text(jetzt() - frist(60)),)).fetchone()[0]
            einladung = None if versuche >= 30 else db.execute(
                "SELECT * FROM einladungen WHERE code_hash=? AND station IS NULL AND gueltig_bis > ?",
                (code_hash(str(daten.get("einladung", ""))), text(jetzt()))).fetchone()
            if einladung is None:
                speicher.melden(db, "einladung_falsch")
            else:
                station = "station-" + secrets.token_hex(4)
                db.execute("INSERT INTO stationen (station, name, schluessel, region, system, einwilligung, angemeldet) "
                           "VALUES (?,?,?,?,?,?,?)",
                           (station, einladung["name"], neu, region, str(daten.get("system", ""))[:60],
                            str(daten["einwilligung"])[:20], text(jetzt())))
                db.execute("UPDATE einladungen SET station=? WHERE code_hash=?", (station, einladung["code_hash"]))
                speicher.melden(db, "angemeldet", station)
        if einladung is None:
            raise Abgelehnt(429 if versuche >= 30 else 403, "einladung")
        return jsonify({"station": station, "serverschluessel": oeffentlich(schluessel)})

    @app.post("/api/v1/abmelden")
    def abmelden():
        """Der Helfer beendet seine Teilnahme selbst, ohne Rückfrage bei uns."""
        station = station_pruefen()
        with speicher.verbindung(schreiben=True) as db:
            speicher.station_vergessen(db, station)
        return jsonify({"abgemeldet": True})

    @app.post("/api/v1/auftrag")
    def auftrag():
        """Meldet einen Lauf an, bevor er beginnt. Nur der erste je Zeitfenster zählt:
        So kann niemand mehrfach messen und das genehmste Ergebnis abliefern."""
        station = station_pruefen()
        daten = json_lesen()
        art = daten.get("art")
        if art not in ARTEN:
            raise Abgelehnt(400, "art")
        p, nun = plan(), jetzt()
        satz_je_begriff = {b: satz for satz, liste in p["begriffe"].items() for b in liste}
        suchen = [{"satz": satz, "begriff": b} for b, satz in satz_je_begriff.items()]
        random.SystemRandom().shuffle(suchen)
        nummer, fenster = secrets.token_hex(16), fenster_von(nun)
        with speicher.verbindung(schreiben=True) as db:
            heute = db.execute("SELECT COUNT(*) FROM auftraege WHERE station=? AND erteilt > ?",
                               (station, text(nun - frist(24 * 60)))).fetchone()[0]
            if heute >= p["auftraege_je_tag"]:
                raise Abgelehnt(429, "zu_viele_auftraege")
            schon = db.execute("SELECT 1 FROM auftraege WHERE station=? AND fenster=? AND planmaessig=1",
                               (station, fenster)).fetchone()
            planmaessig = int(art == "messung" and not schon)
            bis = nun + frist(p["frist_minuten"])
            db.execute("INSERT INTO auftraege VALUES (?,?,?,?,?,?,?,?,?,?)",
                       (nummer, station, art, text(nun), text(bis), fenster, planmaessig, p["version"],
                        json.dumps(list(satz_je_begriff), ensure_ascii=False), len(suchen) * len(ARTEN[art])))
        return jsonify({"auftrag": nummer, "gueltig_bis": text(bis), "planmaessig": bool(planmaessig), "suchen": suchen,
                        "plan": p["version"], "neueste_app": p["neueste_app"],
                        "einstellungen": {k: p[k] for k in ("top_n", "min_treffer", "pause_sekunden", "pause_nach_fehler_sekunden")}})

    @app.post("/api/v1/lieferung")
    def lieferung():
        station = station_pruefen()
        daten, empfangen, p = request.get_data(), jetzt().replace(microsecond=0), plan()
        with speicher.verbindung() as db:
            z = db.execute("SELECT * FROM lieferungen WHERE sha256=?", (g.sha256,)).fetchone()
            if z:
                if z["station"] != station:
                    raise Abgelehnt(409, "gehoert_anderer_station")
                return jsonify(beleg(z))
        try:
            paket = paket_lesen(daten)
        except (ValueError, KeyError, TypeError, zlib.error, RecursionError):
            raise Abgelehnt(400, "paket_unlesbar")
        suche, reihe, nummer = paket["suche"], paket.get("reihe", "-"), paket.get("auftrag")
        with speicher.verbindung() as db:
            a = db.execute("SELECT * FROM auftraege WHERE auftrag=? AND station=?", (nummer, station)).fetchone() if nummer else None
        if nummer and a is None:
            raise Abgelehnt(400, "auftrag_unbekannt")
        if a and (suche["begriff"] not in json.loads(a["begriffe"]) or reihe not in ARTEN[a["art"]]):
            raise Abgelehnt(400, "nicht_im_auftrag")
        try:
            befunde, sitzung = paket_pruefen(paket, a, p, empfangen, p["messversionen"])
        except (ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError) as fehler:
            befunde, sitzung = [("nicht_auswertbar", type(fehler).__name__)], None

        speicher.ablegen("pakete", g.sha256, daten)
        with speicher.verbindung(schreiben=True) as db:
            if a is None:
                heute = db.execute("SELECT COUNT(*) FROM lieferungen WHERE station=? AND auftrag IS NULL AND empfangen > ?",
                                   (station, text(empfangen - frist(24 * 60)))).fetchone()[0]
                if heute >= 400:
                    raise Abgelehnt(429, "zu_viele_lieferungen")
            doppelt = a and db.execute("SELECT nr, sha256 FROM lieferungen WHERE auftrag=? AND begriff=? AND reihe=?",
                                       (nummer, suche["begriff"], reihe)).fetchone()
            if doppelt:
                speicher.melden(db, "zweite_fassung", station, f"zu Lieferung {doppelt['nr']}: {g.sha256}")
            else:
                if sitzung:
                    frueher = db.execute("SELECT nr FROM lieferungen WHERE sitzung=?", (sitzung,)).fetchone()
                    if frueher:
                        befunde.append(("sitzung_mehrfach", f"schon in Lieferung {frueher['nr']}"))
                letzte = db.execute("SELECT nr, kette FROM lieferungen ORDER BY nr DESC LIMIT 1").fetchone()
                nr, vorher = (letzte["nr"] + 1, letzte["kette"]) if letzte else (1, ANFANG)
                z = {"nr": nr, "station": station, "auftrag": nummer, "satz": str(paket.get("satz") or "")[:20],
                     "begriff": suche["begriff"], "reihe": reihe, "gemessen": str(suche.get("zeit") or "")[:40],
                     "empfangen": text(empfangen), "status": suche["status"], "sha256": g.sha256,
                     "signatur": g.signatur, "signiert_am": g.signiert_am, "sitzung": sitzung,
                     "bild_sha256": paket.get("bild_sha256"),
                     "bild_verlangt": int(bool(paket.get("bild_sha256")) and secrets.randbelow(1000) < p["bildanteil"] * 1000),
                     "kette": kettenglied(vorher, nr, station, nummer, g.sha256, text(empfangen))}
                db.execute(f"INSERT INTO lieferungen ({','.join(z)}) VALUES ({','.join(':' + k for k in z)})", z)
                for befund, einzelheiten in befunde:
                    db.execute("INSERT INTO befunde (nr, zeit, befund, einzelheiten) VALUES (?,?,?,?)",
                               (nr, text(empfangen), befund, einzelheiten))
        if doppelt:
            raise Abgelehnt(409, "schon_geliefert")
        return jsonify(beleg(z))

    @app.post("/api/v1/bild/<int:nr>")
    def bild(nr):
        """Stichprobe: Das Bild wird erst verlangt, wenn sein Fingerabdruck schon abgegeben ist."""
        station = station_pruefen()
        with speicher.verbindung() as db:
            z = db.execute("SELECT * FROM lieferungen WHERE nr=? AND station=? AND bild_verlangt=1", (nr, station)).fetchone()
        if z is None:
            raise Abgelehnt(404, "nicht_verlangt")
        passt = g.sha256 == z["bild_sha256"]
        if passt:
            speicher.ablegen("bilder", g.sha256, request.get_data())
        with speicher.verbindung(schreiben=True) as db:
            if passt:
                db.execute("INSERT OR IGNORE INTO bilder VALUES (?,?)", (nr, text(jetzt())))
            else:
                db.execute("INSERT INTO befunde (nr, zeit, befund, einzelheiten) VALUES (?,?,?,?)",
                           (nr, text(jetzt()), "bild_abweichend", g.sha256))
        if not passt:
            raise Abgelehnt(400, "bild_abweichend")
        return jsonify({"angenommen": True})

    @app.get("/siegel.json")
    def siegel():
        with speicher.verbindung() as db:
            zeilen = [dict(z) for z in db.execute("SELECT * FROM siegel ORDER BY tag")]
        return jsonify({"serverschluessel": oeffentlich(schluessel), "siegel": zeilen})

    @app.get("/")
    def startseite():
        with speicher.verbindung() as db:
            seit = text(jetzt() - frist(24 * 60))
            werte = {
                "lieferungen": db.execute("SELECT COUNT(*) FROM lieferungen").fetchone()[0],
                "heute": db.execute("SELECT COUNT(*) FROM lieferungen WHERE empfangen > ?", (seit,)).fetchone()[0],
                "stationen": db.execute("SELECT COUNT(DISTINCT station) FROM lieferungen WHERE empfangen > ?", (seit,)).fetchone()[0],
                "siegel": db.execute("SELECT tag, kette FROM siegel ORDER BY tag DESC LIMIT 1").fetchone(),
            }
        return render_template_string(SEITE, **werte)

    app.unterschreiben = unterschreiben
    return app


SEITE = """<!doctype html><html lang="de"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<meta name="robots" content="noindex"><title>Schieflage-Check: Datenannahme</title>
<style>body{font:16px/1.5 system-ui,sans-serif;max-width:40rem;margin:3rem auto;padding:0 1rem;color:#1d2726;background:#f5f6f4}
dt{color:#5a6665}dd{margin:0 0 .8rem;font-size:1.4rem;font-weight:600}code{overflow-wrap:anywhere}</style>
<h1>Schieflage-Check</h1><p>Hier liefern die Messstationen ihre Daten ab.</p>
<dl><dt>Stationen in den letzten 24 Stunden</dt><dd>{{ stationen }}</dd>
<dt>Suchen in den letzten 24 Stunden</dt><dd>{{ heute }}</dd><dt>Suchen insgesamt</dt><dd>{{ lieferungen }}</dd></dl>
{% if siegel %}<p>Siegel vom {{ siegel.tag }}: <code>{{ siegel.kette }}</code><br>
<a href="/siegel.json">Alle Tagessiegel</a></p>{% endif %}</html>"""
