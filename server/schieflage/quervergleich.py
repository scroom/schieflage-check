"""Vergleicht Stationen untereinander: gleicher Begriff, gleiches Zeitfenster.

YouTube zeigt zwei gleichzeitigen Suchenden nicht exakt dasselbe. Im Test am
26.12.2026 hatten gleichzeitige Suchen 11 bis 20 von 20 Treffern gemeinsam.
Eine Station, die weit darunter liegt, wird vermerkt und von Hand angesehen.
Die Schwelle ist vorläufig und wird im Pilot festgelegt.
"""
import gzip
import json
from collections import defaultdict
from statistics import median

from .datenbank import fenster_von, jetzt, text, zeit
from .pruefung import rangliste

MINDESTENS_ANDERE = 3
MINDESTENS_GEMEINSAM = 6


def vergleichen(speicher, seit):
    gruppen = defaultdict(dict)
    with speicher.verbindung() as db:
        for z in db.execute("SELECT nr, station, begriff, gemessen, sha256 FROM lieferungen "
                            "WHERE status='ok' AND reihe='-' AND empfangen >= ? ORDER BY nr", (text(seit),)):
            gemessen = zeit(z["gemessen"])
            if gemessen:  # je Station zählt nur die erste Messung im Fenster
                gruppen[fenster_von(gemessen), z["begriff"]].setdefault(z["station"], z)
        schon = {z["nr"] for z in db.execute("SELECT nr FROM befunde WHERE befund='weicht_stark_ab'")}
    neue = []
    for (fenster, begriff), stationen in gruppen.items():
        if len(stationen) <= MINDESTENS_ANDERE:
            continue
        treffer = {}
        for station, z in stationen.items():
            paket = json.loads(gzip.decompress(speicher.pfad("pakete", z["sha256"]).read_bytes()))
            treffer[station] = {e["video_id"] or e["channel_id"] for e in rangliste(paket)}
        for station, eigene in treffer.items():
            mitte = median(len(eigene & andere) for s, andere in treffer.items() if s != station)
            if mitte < MINDESTENS_GEMEINSAM and stationen[station]["nr"] not in schon:
                neue.append((stationen[station]["nr"], station, begriff, fenster, mitte))
    with speicher.verbindung(schreiben=True) as db:
        for nr, station, begriff, fenster, mitte in neue:
            db.execute("INSERT INTO befunde (nr, zeit, befund, einzelheiten) VALUES (?,?,?,?)",
                       (nr, text(jetzt()), "weicht_stark_ab",
                        f"{begriff}, Fenster {fenster}: im Mittel nur {mitte:g} Treffer gemeinsam"))
    return neue
