"""Compares stations with each other: same term, same time window.

YouTube does not show exactly the same to two people searching at the same time.
In the test of 2026-12-26 simultaneous searches had 11 to 20 of 20 results in
common. A station far below that is noted and looked at by a person. The
threshold is provisional and will be set in the pilot.
"""

from collections import defaultdict
from statistics import median
from typing import NamedTuple

from ..core.clock import parse_time, to_text, window_of
from ..core.package import load_package, rank_package
from .checks import TRUSTED

FINDING = "out_of_line"
MIN_OTHER_STATIONS = 3
MIN_SHARED_RESULTS = 6


class Outlier(NamedTuple):
    number: int
    station: str
    term: str
    window: str
    shared: float  # median number of results shared with the other stations


def group_by_window(db, since, zone):
    """{(window, term): {station: delivery}}, only the first one of each station."""
    groups = defaultdict(dict)
    for row in db.execute("SELECT number, station, term, measured, sha256 FROM deliveries "
                          f"WHERE status = 'ok' AND series = 'main' AND received >= ? AND {TRUSTED} ORDER BY number",
                          (to_text(since),)):
        measured = parse_time(row["measured"])
        if measured:
            groups[window_of(measured, zone), row["term"]].setdefault(row["station"], row)
    return groups


def compare_stations(storage, plan, since):
    """Note deliveries that are out of line. Returns the new ones."""
    with storage.connect() as db:
        groups = group_by_window(db, since, plan["market"]["timezone"])
        noted = {row["number"] for row in db.execute("SELECT number FROM findings WHERE finding = ?", (FINDING,))}

    outliers = []
    for (window, term), stations in groups.items():
        if len(stations) <= MIN_OTHER_STATIONS:
            continue
        results = {}
        for station, row in stations.items():
            entries = rank_package(load_package(storage.folder, row["sha256"]), plan["top_n"]).entries
            results[station] = {entry["video_id"] or entry["channel_id"] for entry in entries if entry["rank"]}
        for station, own in results.items():
            shared = median(len(own & other) for name, other in results.items() if name != station)
            number = stations[station]["number"]
            if shared < MIN_SHARED_RESULTS and number not in noted:
                outliers.append(Outlier(number, station, term, window, shared))

    with storage.connect(writing=True) as db:
        for outlier in outliers:
            storage.add_finding(db, outlier.number, FINDING, f"{outlier.term}, window {outlier.window}: "
                                f"only {outlier.shared:g} results shared with the others")
    return outliers
