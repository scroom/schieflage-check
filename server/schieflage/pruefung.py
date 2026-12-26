"""Prüft ein Paket auf Widersprüche. Auffälliges wird vermerkt, nicht verworfen.

Kein einzelnes Merkmal beweist eine Fälschung. Wer die App umbaut, kann jedes
davon nachahmen. Zusammen machen sie es aber aufwendig, und der Vergleich mit
anderen Stationen (quervergleich.py) zeigt, ob das Ergebnis aus der Reihe fällt.
"""
import base64
import hashlib
import json
import re
from datetime import datetime, timezone
from urllib.parse import parse_qs, unquote, urlparse

from .datenbank import frist, zeit
from .parse_yt import parse_search_results
from .ranking import rank_visible

VIDEO_ID = re.compile(r"^[\w-]{11}$")


def _protobuf(daten):
    """Felder der obersten Ebene; genügt für die Sitzungskennung."""
    stelle = 0

    def zahl():
        nonlocal stelle
        wert = verschiebung = 0
        while True:
            byte = daten[stelle]
            stelle += 1
            wert |= (byte & 127) << verschiebung
            verschiebung += 7
            if byte < 128:
                return wert
            if verschiebung > 70:
                raise ValueError("Zahl zu lang")

    while stelle < len(daten):
        kopf = zahl()
        feld, art = kopf >> 3, kopf & 7
        if art == 0:
            yield feld, zahl()
        elif art == 2:
            laenge = zahl()
            yield feld, daten[stelle:stelle + laenge]
            stelle += laenge
        elif art in (1, 5):
            stelle += 8 if art == 1 else 4
        else:
            return


def sitzung_lesen(seite):
    """YouTube vergibt je Browsersitzung eine Kennung mit Zeitstempel.
    Gibt (Fingerabdruck der Kennung, Zeitpunkt) zurück. Die Kennung selbst wird
    nicht gebraucht; jede Suche der App hat ihre eigene Wegwerf-Sitzung."""
    antwort = seite.get("responseContext") or {}
    kennung = antwort.get("visitorData") or (((antwort.get("webResponseContextExtensionData") or {})
                                              .get("ytConfigData") or {}).get("visitorData"))
    if not isinstance(kennung, str):
        return None, None
    fingerabdruck = hashlib.sha256(kennung.encode()).hexdigest()
    try:
        roh = base64.urlsafe_b64decode(unquote(kennung) + "==")
        sekunden = next(w for f, w in _protobuf(roh) if f == 5 and isinstance(w, int))
        return fingerabdruck, datetime.fromtimestamp(sekunden, timezone.utc)
    except (ValueError, IndexError, StopIteration, OverflowError, OSError):
        return fingerabdruck, None


def _suchwoerter(knoten, gefunden):
    """Suchwörter, für die YouTube die Seite gebaut hat (stehen u. a. in den Filtern)."""
    if isinstance(knoten, dict):
        ziel = knoten.get("searchEndpoint")
        if isinstance(ziel, dict) and isinstance(ziel.get("query"), str):
            gefunden.add(ziel["query"].casefold().strip())
        for wert in knoten.values():
            _suchwoerter(wert, gefunden)
    elif isinstance(knoten, list):
        for wert in knoten:
            _suchwoerter(wert, gefunden)
    return gefunden


def rangliste(paket, top_n=20):
    """Ränge rechnet immer der Server, nie die Station."""
    seite = json.loads(paket["seitendaten"])
    eintraege, _, _ = rank_visible(parse_search_results(seite), paket["sichtbarkeit"], top_n)[:3]
    return sorted((e for e in eintraege if e["rank"]), key=lambda e: e["rank"])


def paket_pruefen(paket, auftrag, plan, empfangen, versionen):
    """Gibt (Liste von (Befund, Einzelheiten), Sitzungs-Fingerabdruck) zurück."""
    befunde = []
    merken = lambda befund, einzelheiten="": befunde.append((befund, einzelheiten))  # noqa: E731
    suche = paket["suche"]
    gemessen = zeit(suche.get("zeit"))

    if auftrag is None:
        merken("ohne_auftrag", "nicht vorab angemeldet")
    else:
        erteilt, bis = zeit(auftrag["erteilt"]), zeit(auftrag["gueltig_bis"])
        if empfangen > bis:
            merken("verspaetet", f"{(empfangen - bis).total_seconds() / 60:.0f} Minuten nach Fristende")
        if gemessen and not (erteilt - frist(5) <= gemessen <= bis):
            merken("zeit_passt_nicht", "gemessen ausserhalb des Auftrags")
        if not auftrag["planmaessig"]:
            merken("ausser_plan", "nicht die erste Messung in diesem Zeitfenster")
    if gemessen is None:
        merken("zeit_fehlt")
    elif gemessen > empfangen + frist(5):
        merken("zeit_passt_nicht", "Messzeit liegt in der Zukunft")
    if versionen and paket.get("messversion") not in versionen:
        merken("version_unbekannt", str(paket.get("messversion"))[:40])

    if suche.get("status") in ("error", "captcha") or not paket.get("seitendaten"):
        return befunde, None

    seite = json.loads(paket["seitendaten"])
    sitzung, begonnen = sitzung_lesen(seite)
    if sitzung is None or begonnen is None:
        merken("sitzung_fehlt")
    elif gemessen and not (-frist(1) <= gemessen - begonnen <= frist(5)):
        merken("sitzung_passt_nicht", f"Sitzung begann {(gemessen - begonnen).total_seconds():.0f} s vor der Messung")

    begriff = str(suche.get("begriff", "")).casefold().strip()
    if begriff not in _suchwoerter(seite, set()):
        merken("begriff_passt_nicht", "Seite gehoert zu einer anderen Suche")
    adresse = urlparse(suche.get("url") or "")
    if adresse.hostname not in ("www.youtube.com",) \
            or parse_qs(adresse.query).get("search_query", [""])[0].casefold().strip() != begriff:
        merken("adresse_passt_nicht")

    # Die sichtbaren Kacheln müssen aus derselben Seite stammen
    bekannt = {e["video_id"] for e in parse_search_results(seite)}
    oben = [k[0] for k in paket["sichtbarkeit"]["tiles"] if k[1] and VIDEO_ID.match(str(k[0]))][:20]
    fremd = [k for k in oben if k not in bekannt]
    if len(fremd) > 2:
        merken("kacheln_fremd", f"{len(fremd)} von {len(oben)} nicht in den Seitendaten")
    if plan and suche.get("status") == "ok":
        liste = rangliste(paket, plan["top_n"])
        if len(liste) < plan["min_treffer"]:
            merken("zu_wenige_treffer", str(len(liste)))
    return befunde, sitzung
