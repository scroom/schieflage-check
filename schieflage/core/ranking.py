"""Combines the page's JSON with the browser measurement into a ranked list.

The page decides, not the JSON: ranks follow the order in which the browser
shows the tiles, and only visible entries get a rank.
"""

import hashlib
from pathlib import Path
from typing import NamedTuple, Optional

CORE_FILES = ("page_parser.py", "ranking.py", "visibility.js")
CHANNEL_TILE = "#channel"  # visibility.js reports channel cards under this name
MAIN_LIST = -1             # ... and tiles outside any shelf under this number


class Ranking(NamedTuple):
    entries: list            # stored entries with rank, visible and position
    visible: int
    hidden: int
    note: Optional[str]


def core_version():
    """Short fingerprint of the files that determine ranks. Stored with every search."""
    digest = hashlib.sha256()
    for name in CORE_FILES:
        digest.update(name.encode())
        digest.update((Path(__file__).parent / name).read_bytes())
    return digest.hexdigest()[:10]


def status_for(consent, visible, min_results):
    if consent in ("failed", "reappeared"):
        return f"consent_{consent}"
    return "ok" if visible >= min_results else "few_results"


def match_tiles(entries, tiles):
    """Assign each tile to at most one entry that is still free: {tile: entry}."""
    matches = {}

    def assign(fits):
        for tile, (video_id, _, shelf) in enumerate(tiles):
            if tile in matches:
                continue
            for index, entry in enumerate(entries):
                if index not in matches.values() and fits(entry, video_id, shelf):
                    matches[tile] = index
                    break

    def is_channel(entry, video_id, _):
        return video_id == CHANNEL_TILE and entry["item_type"] == "channel"

    def same_video(entry, video_id, _):
        return entry["item_type"] != "channel" and entry["video_id"] == video_id

    def same_video_and_area(entry, video_id, shelf):
        return same_video(entry, video_id, shelf) and (entry["section"] is None) == (shelf == MAIN_LIST)

    # The order matters: otherwise a hidden copy in a carousel would take the
    # entry away from the video in the main list.
    assign(is_channel)
    assign(same_video_and_area)
    assign(same_video)
    return matches


def page_order(entries, tiles):
    """[(index of entry, visible)] in the order the browser shows them.

    Tiles without an entry (reloaded results, videos in posts) are skipped.
    """
    matches = match_tiles(entries, tiles)
    order = [(matches[tile], bool(tiles[tile][1])) for tile in sorted(matches)]

    # Channel cards the browser did not report: put them before the first entry
    # that follows them in the JSON and count them as visible.
    matched = set(matches.values())
    for index, entry in enumerate(entries):
        if entry["item_type"] == "channel" and index not in matched:
            later = [place for place, (other, _) in enumerate(order) if other > index]
            order.insert(later[0] if later else len(order), (index, True))
    return order


def rank_entries(entries, measurement, top_n):
    """Give ranks in page order and stop after top_n visible entries.

    measurement is the result of visibility.js. Entries the browser did not render
    are appended as hidden if the JSON lists them before the last stored entry.
    """
    tiles = measurement.get("tiles", [])
    note = "Note: the visibility measurement found no tiles" if entries and not tiles else None

    kept, indexes, visible = [], [], 0
    for index, shown in page_order(entries, tiles):
        visible += shown
        kept.append(dict(entries[index], visible=int(shown), rank=visible if shown else None))
        indexes.append(index)
        if visible >= top_n:
            break

    for index in range(max(indexes, default=0)):
        if index not in indexes:
            kept.append(dict(entries[index], visible=0, rank=None))
    for position, entry in enumerate(kept, start=1):
        entry["position"] = position
    return Ranking(kept, visible, len(kept) - visible, note)
