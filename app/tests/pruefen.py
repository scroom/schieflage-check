"""Liest App-Daten mit dem vorhandenen Auswertungsmodul und vergleicht mit dem Soll der Testseite."""
import glob, gzip, json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[2])
from parse_yt import parse_search_results
from ranking import rank_visible
v = lambda n: f"video{n:06d}"
fehler = 0
SOLL = [None, v(1), v(2), v(100), v(101), v(102), v(3), v(4)] + [v(200 + i) for i in range(5)] + [v(5 + i) for i in range(7)]
for datei in sorted(glob.glob(sys.argv[1] + "/laeufe/*.json")):
    lauf = json.loads(Path(datei).read_text())
    print(lauf["lauf"], lauf["art"], "→", lauf["ergebnis"], "| Messversion", lauf["messversion"])
    for s in lauf["suchen"]:
        zeile = f"  {s['begriff']:22} {s.get('reihe') or '':3}{s['status']:12} sichtbar {s['sichtbar']:2} Cookies {s['cookies']} Versuche {s.get('versuche')} {s['fehler'] or ''}"
        if s["rohdaten"]:
            daten = json.load(gzip.open(Path(sys.argv[1]) / s["rohdaten"], "rt", encoding="utf-8"))
            sicht = json.loads((Path(sys.argv[1]) / s["sichtbarkeit"]).read_text())
            ergebnis = rank_visible(parse_search_results(daten), sicht, 20)[0]
            ist = [e["video_id"] for e in ergebnis if e["rank"]]
            fehler += ist != SOLL and s["status"] == "ok"
            zeile += " | Ränge " + ("RICHTIG" if ist == SOLL else f"FALSCH {ist}") + f" | Shorts {len(s['shorts'])}"
        print(zeile)
sys.exit(bool(fehler))
