"""Parser, ranking and hash chain. Most cases happened on real pages (October 2026)."""

import pytest

from pages import page, video
from schieflage.core.chain import GENESIS, chain_link, check_chain
from schieflage.core.clock import parse_time, window_of
from schieflage.core.page_parser import parse_page
from schieflage.core.ranking import rank_entries, status_for


def shorts_tile(video_id):
    return {"shortsLockupViewModel": {"onTap": {"innertubeCommand": {"reelWatchEndpoint": {"videoId": video_id}}},
                                      "overlayMetadata": {"primaryText": {"content": f"Short {video_id}"}}}}


def shelf(title, items, layout="verticalListRenderer"):
    return {"shelfRenderer": {"title": {"simpleText": title}, "content": {layout: {"items": items}}}}


EVERYTHING = page("Politik", [
    {"adSlotRenderer": {"content": video("ad")}},
    video("v1", "UC1"),
    {"reelShelfRenderer": {"title": {"simpleText": "Shorts"}, "items": [
        {"reelItemRenderer": {"videoId": "s1", "headline": {"simpleText": "Short one"}}}, shorts_tile("s2")]}},
    {"gridShelfViewModel": {"header": {"sectionHeaderViewModel": {"headline": {"content": "More Shorts"}}},
                            "contents": [shorts_tile("s3")]}},
    shelf("Top news", [video("t1", "UC2", "gridVideoRenderer")], "horizontalListRenderer"),
    shelf("Latest posts", [{"backstagePostThreadRenderer": {"post": video("post")}}]),
    {"channelRenderer": {"channelId": "UC4", "title": {"simpleText": "Channel four"}}},
    {"lockupViewModel": {"contentId": "v4", "contentType": "LOCKUP_CONTENT_TYPE_VIDEO", "metadata": {
        "lockupMetadataViewModel": {"title": {"content": "New format"}, "image": {"deep": {"inside": {
            "browseEndpoint": {"browseId": "UC5"}}}}}}}},
    video("v1", "UC1"),
    {"continuationItemRenderer": {"more": video("later")}},
])


def test_parser_finds_every_kind_of_entry_and_nothing_else():
    entries = parse_page(EVERYTHING)
    assert [(e["item_type"], e["video_id"], e["channel_id"], e["section"]) for e in entries] == [
        ("video", "v1", "UC1", None), ("short", "s1", None, "Shorts"), ("short", "s2", None, "Shorts"),
        ("short", "s3", None, "More Shorts"), ("video", "t1", "UC2", "Top news"),
        ("channel", None, "UC4", None), ("video", "v4", "UC5", None)]
    assert entries[0]["title"] == "Title v1" and entries[0]["channel_name"] == "Channel UC1"
    assert entries[6]["title"] == "New format"


@pytest.mark.parametrize("nothing", [None, {}, {"contents": {}}])
def test_parser_accepts_empty_pages(nothing):
    assert parse_page(nothing) == []


def entry(video_id, section=None, item_type="video"):
    return {"item_type": item_type, "video_id": video_id, "channel_id": "UC", "section": section}


def ranks(entries, tiles, top_n=20):
    ranking = rank_entries(entries, {"tiles": tiles}, top_n)
    return [(e["video_id"], e["rank"]) for e in ranking.entries]


def test_only_visible_entries_get_a_rank_and_counting_stops_at_top_n():
    entries = [entry(name) for name in "abcde"]
    tiles = [["a", True, -1], ["b", False, -1], ["c", True, -1], ["d", True, -1], ["e", True, -1]]
    assert ranks(entries, tiles, top_n=3) == [("a", 1), ("b", None), ("c", 2), ("d", 3)]
    ranking = rank_entries(entries, {"tiles": tiles}, 3)
    assert (ranking.visible, ranking.hidden, ranking.note) == (3, 1, None)


def test_the_page_decides_about_the_order_not_the_json():
    # The JSON has four Shorts, then two videos. The page showed two Shorts, the
    # videos, and the other Shorts in a second row.
    entries = [entry(f"s{n}", "Shorts", "short") for n in range(1, 5)] + [entry("m1"), entry("m2")]
    tiles = [["s1", True, 0], ["s2", True, 0], ["m1", True, -1], ["m2", True, -1], ["s3", True, 1], ["s4", True, 1]]
    assert ranks(entries, tiles) == [("s1", 1), ("s2", 2), ("m1", 3), ("m2", 4), ("s3", 5), ("s4", 6)]


def test_a_hidden_copy_in_the_carousel_does_not_take_the_place_of_the_video_in_the_list():
    entries = [entry("t1", "Top news"), entry("v4")]
    assert ranks(entries, [["t1", True, 0], ["v4", False, 0], ["v4", True, -1]]) == [("t1", 1), ("v4", 2)]


def test_a_video_in_carousel_and_list_is_judged_in_each_place():
    # The browser rendered "late" only in the list, the JSON has it in both places
    entries = [entry("a"), entry("t1", "Top news"), entry("late", "Top news"), entry("late"), entry("never")]
    ranking = rank_entries(entries, {"tiles": [["a", True, -1], ["t1", True, 0], ["late", True, -1]]}, 20)
    assert [(e["video_id"], e["section"], e["rank"]) for e in ranking.entries] == [
        ("a", None, 1), ("t1", "Top news", 2), ("late", None, 3), ("late", "Top news", None)]


@pytest.mark.parametrize("reported", [True, False])
def test_channel_cards_count_even_if_the_browser_does_not_report_them(reported):
    entries = [entry(None, None, "channel"), entry("v1", "Latest"), entry("v2")]
    tiles = ([["#channel", True, -1]] if reported else []) + [["v1", True, 0], ["v2", True, -1]]
    assert ranks(entries, tiles) == [(None, 1), ("v1", 2), ("v2", 3)]


def test_tiles_that_are_missing_in_the_json_are_skipped():
    assert ranks([entry("v1"), entry("v2")], [["v1", True, -1], ["post", True, 0], ["v2", True, -1]]) == [
        ("v1", 1), ("v2", 2)]


def test_a_measurement_without_tiles_is_noted():
    ranking = rank_entries([entry("v1")], {"tiles": []}, 20)
    assert ranking.visible == 0 and "no tiles" in ranking.note


def test_status():
    assert status_for("rejected", 20, 10) == "ok"
    assert status_for("rejected", 9, 10) == "few_results"
    assert status_for("reappeared", 20, 10) == "consent_reappeared"


def chain(count):
    rows, previous = [], GENESIS
    for number in range(1, count + 1):
        previous = chain_link(previous, number, "s", None, f"sha{number}", "now")
        rows.append({"number": number, "station": "s", "assignment": None, "sha256": f"sha{number}",
                     "received": "now", "link": previous})
    return rows


def test_chain_reveals_every_change():
    rows = chain(5)
    seal = {"day": "d", "last_number": 5, "link": rows[4]["link"]}
    assert check_chain(rows, [seal]) == ([], 5)
    assert check_chain([dict(row, station="x") if row["number"] == 3 else row for row in rows], [])[0]
    assert check_chain(rows[:2] + rows[3:], [])[0]      # one removed from the middle
    assert check_chain(rows[:4], []) == ([], 0)         # the last one removed ...
    assert check_chain(rows[:4], [seal])[0]             # ... is only revealed by the seal


def test_windows_follow_local_time():
    assert window_of(parse_time("2027-03-01T11:30:00Z"), "Europe/Berlin") == "2027-03-01/12"
    assert window_of(parse_time("2027-07-01T22:30:00Z"), "Europe/Berlin") == "2027-07-02/00"
    assert parse_time("2027-03-01T11:30:00") is None and parse_time("nonsense") is None
