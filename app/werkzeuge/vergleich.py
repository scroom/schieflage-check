"""Wertet Vergleichsläufe der App aus: unsichtbar gegen sichtbar.

    python3 app/quelltext/werkzeuge/vergleich.py <Messordner> [Ordner mit ranking.py]

Je Suchbegriff gibt es drei gleichzeitige Suchen: u (unsichtbar), s1 und s2
(sichtbar). Maßstab ist der Abstand s1–s2, also die Schwankung, die YouTube
von sich aus erzeugt. Unsichtbar misst gleichwertig, wenn u–s1 und u–s2 im
Mittel nicht weiter auseinanderliegen.

gemeinsam:   Treffer, die in beiden Listen der ersten 20 stehen
gleicher Rang: davon auf demselben Platz
"""
import gzip
import json
import sys
from itertools import combinations
from pathlib import Path

ordner = Path(sys.argv[1])
sys.path.insert(0, sys.argv[2] if len(sys.argv) > 2 else str(Path(__file__).resolve().parents[3]))
from parse_yt import parse_search_results  # noqa: E402
from ranking import rank_visible  # noqa: E402


def treffer(suche, top_n):
    with gzip.open(ordner / suche["rohdaten"], "rt", encoding="utf-8") as datei:
        eintraege = parse_search_results(json.load(datei))
    sicht = json.loads((ordner / suche["sichtbarkeit"]).read_text(encoding="utf-8"))
    liste = rank_visible(eintraege, sicht, top_n)[0]
    # Kanalkarten haben keine Video-ID
    return [e["video_id"] or f"Kanal {e['channel_id']}" for e in liste if e["rank"]]


summen = {}
for datei in sorted((ordner / "laeufe").glob("*.json")):
    lauf = json.loads(datei.read_text(encoding="utf-8"))
    if lauf["art"] != "vergleich":
        continue
    print(f"\n{lauf['lauf']}  ({lauf['ergebnis']})")
    je_begriff = {}
    for suche in lauf["suchen"]:
        if suche["rohdaten"] and suche["status"] == "ok":
            je_begriff.setdefault(suche["begriff"], {})[suche["reihe"]] = treffer(
                suche, lauf["einstellungen"]["top_n"])
        else:
            print(f"  {suche['begriff']} {suche['reihe']}: {suche['status']} {suche['fehler'] or ''}")
    for begriff, listen in je_begriff.items():
        teile = []
        for a, b in combinations(("s1", "s2", "u"), 2):
            if a in listen and b in listen:
                gemeinsam = len(set(listen[a]) & set(listen[b]))
                gleich = sum(x == y for x, y in zip(listen[a], listen[b]))
                summen.setdefault((a, b), []).append((gemeinsam, gleich))
                teile.append(f"{a}–{b}: {gemeinsam:2} gemeinsam, {gleich:2} gleicher Rang")
        print(f"  {begriff:24} " + " | ".join(teile))

print("\nMittelwerte")
for (a, b), werte in summen.items():
    art = "zwei sichtbare" if (a, b) == ("s1", "s2") else "sichtbar gegen unsichtbar"
    print(f"  {a}–{b} ({art}): {sum(w[0] for w in werte) / len(werte):.1f} gemeinsam, "
          f"{sum(w[1] for w in werte) / len(werte):.1f} gleicher Rang  (n = {len(werte)})")
