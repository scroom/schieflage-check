"""Ränge und Sichtbarkeit aus Seiten-JSON und Browsermessung bestimmen.

Wird von collect.py (während der Erhebung) und reprocess.py (Neuberechnung
aus gespeicherten Rohdaten) gemeinsam genutzt. Kein Browser nötig.
"""

import hashlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
VERSIONED_FILES = ["collect.py", "ranking.py", "parse_yt.py", "visibility.js"]


def code_version():
    """Kurzer Fingerabdruck der Dateien, die das Messergebnis bestimmen."""
    digest = hashlib.sha256()
    for name in VERSIONED_FILES:
        path = HERE / name
        if path.exists():
            digest.update(name.encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()[:10]


def config_version(settings):
    """Fingerabdruck der Suchbegriffe und Messparameter (für die Präregistrierung)."""
    relevant = {key: settings.get(key) for key in ("term_sets", "top_n", "min_results_ok")}
    relevant["browser"] = {key: settings.get("browser", {}).get(key)
                           for key in ("locale", "timezone", "viewport", "user_agent")}
    return hashlib.sha256(repr(sorted(relevant.items())).encode()).hexdigest()[:10]


def status_for(consent, n_visible, min_results_ok):
    if consent in ("failed", "reappeared"):
        return "consent_" + consent
    return "ok" if n_visible >= min_results_ok else "few_results"


def page_order(items, tiles):
    """Bringt die Einträge aus dem JSON in die Reihenfolge, in der der Browser
    sie anzeigt, und vermerkt, ob sie sichtbar sind.

    Maßgeblich ist die Seite, nicht das JSON: YouTube zeigt z. B. ein Raster
    mit 10 Shorts als zwei Reihen an verschiedenen Stellen. Jede Kachel im
    Browser wird einem noch freien JSON-Eintrag mit derselben Video-ID
    zugeordnet, bevorzugt aus demselben Bereich (normale Liste oder Regal).
    Kacheln ohne JSON-Eintrag (nachgeladene Treffer, Beiträge) werden
    übergangen. Kanal-Kacheln ("#channel") werden der Reihe nach den
    Kanal-Einträgen zugeordnet.

    Gibt eine Liste [(Index in items, sichtbar)] in Seitenreihenfolge zurück."""
    by_video, channels, used, order = {}, [], set(), []
    for index, item in enumerate(items):
        if item["item_type"] == "channel":
            channels.append(index)
        else:
            by_video.setdefault(item["video_id"], []).append(index)

    # Zwei Durchgänge: zuerst nur Zuordnungen innerhalb desselben Bereichs
    # (normale Liste zu normaler Liste, Regal zu Regal), danach für übrige
    # Kacheln auch bereichsübergreifend. So "stiehlt" eine verdeckte Kopie im
    # Karussell nicht den Eintrag der normalen Liste.
    assigned = {}
    for same_area_only in (True, False):
        for tile_index, (video_id, shown, shelf) in enumerate(tiles):
            if tile_index in assigned:
                continue
            if video_id == "#channel":
                if same_area_only and channels:
                    assigned[tile_index] = channels.pop(0)
                continue
            free = [index for index in by_video.get(video_id, []) if index not in used]
            if same_area_only:
                free = [index for index in free
                        if (items[index]["section"] is None) == (shelf == -1)]
            if free:
                assigned[tile_index] = free[0]
                used.add(free[0])
    for tile_index in sorted(assigned):
        index = assigned[tile_index]
        used.add(index)
        order.append((index, bool(tiles[tile_index][1])))

    # Kanal-Einträge, für die der Browser keine Kachel meldet: vor den ersten
    # Eintrag setzen, der im JSON nach ihnen kommt, und als sichtbar werten.
    for index in channels:
        later = [pos for pos, (other, _) in enumerate(order) if other > index]
        order.insert(later[0] if later else len(order), (index, True))
        used.add(index)
    return order


def rank_visible(items, page, top_n):
    """Ränge in Seitenreihenfolge vergeben, nach top_n sichtbaren abbrechen.

    page: Ergebnis von visibility.js, {"tiles": [[video_id, sichtbar, bereich], ...],
    "shelves": [...]}; bereich = -1 für die normale Liste.
    Jeder gespeicherte Eintrag erhält position (Reihenfolge auf der Seite),
    rank (nur sichtbare) und visible. JSON-Einträge, die der Browser gar nicht
    gerendert hat, werden als unsichtbar hinten angehängt, soweit sie im JSON
    vor dem letzten gespeicherten Eintrag stehen."""
    tiles = page.get("tiles", [])
    note = None
    if items and not tiles:
        note = "Hinweis: Sichtbarkeitsmessung hat keine Kacheln gefunden"

    kept, visible_count, hidden_count = [], 0, 0
    for index, shown in page_order(items, tiles):
        item = items[index]
        item["visible"] = 1 if shown else 0
        if shown:
            visible_count += 1
            item["rank"] = visible_count
        else:
            hidden_count += 1
            item["rank"] = None
        kept.append(item)
        if visible_count >= top_n:
            break

    json_index = {id(item): index for index, item in enumerate(items)}
    included = {id(item) for item in kept}
    last_json_index = max((json_index[id(item)] for item in kept), default=-1)
    for item in items[:last_json_index]:
        if id(item) not in included:
            item["visible"], item["rank"] = 0, None
            hidden_count += 1
            kept.append(item)

    for position, item in enumerate(kept, start=1):
        item["position"] = position
    return kept, visible_count, hidden_count, note
