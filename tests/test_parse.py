"""Test des Parsers mit einer selbst gebauten, verkürzten ytInitialData-Struktur.

Ausführen:  python -m pytest tests   (oder: python tests/test_parse.py)

Die Testdaten bilden die Formate nach, die in echten Rohdaten vom 24.10.2026
vorkamen (videoRenderer, Shorts-Raster gridShelfViewModel, "Neueste Videos"-
Liste, "Top-News"-Karussell mit gridVideoRenderer, Kanal-Treffer, Community-
Beiträge), dazu Werbung und das ältere Shorts-Regal.
Ob ein Eintrag sichtbar ist, misst collect.py im Browser – nicht dieser Test.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from parse_yt import parse_search_results  # noqa: E402


def video(video_id, title, channel, channel_id):
    return {"videoRenderer": {
        "videoId": video_id,
        "title": {"runs": [{"text": title}]},
        "ownerText": {"runs": [{"text": channel, "navigationEndpoint": {
            "browseEndpoint": {"browseId": channel_id}}}]},
    }}


FIXTURE = {"contents": {"twoColumnSearchResultsRenderer": {"primaryContents": {
    "sectionListRenderer": {"contents": [
        {"itemSectionRenderer": {"contents": [
            {"adSlotRenderer": {"content": video("AD1", "Werbung", "Werbekanal", "UCad")}},
            video("v1", "Erstes Video", "Kanal Eins", "UC1"),
            video("v2", "Zweites Video", "Kanal Zwei", "UC2"),
            {"reelShelfRenderer": {"title": {"simpleText": "Shorts"}, "items": [
                {"reelItemRenderer": {"videoId": "s1", "headline": {"simpleText": "Short eins"}}},
                {"shortsLockupViewModel": {
                    "onTap": {"innertubeCommand": {"reelWatchEndpoint": {"videoId": "s2"}}},
                    "overlayMetadata": {"primaryText": {"content": "Short zwei"}}}},
            ]}},
            {"gridShelfViewModel": {
                "header": {"sectionHeaderViewModel": {"headline": {"content": "Shorts"}}},
                "contents": [{"shortsLockupViewModel": {
                    "onTap": {"innertubeCommand": {"reelWatchEndpoint": {"videoId": "s3"}}},
                    "overlayMetadata": {"primaryText": {"content": "Short drei"}}}}]}},
            {"shelfRenderer": {"title": {"simpleText": "Top-News"}, "content": {
                "horizontalListRenderer": {"items": [{"gridVideoRenderer": {
                    "videoId": "t1", "title": {"simpleText": "Top-News eins"},
                    "shortBylineText": {"runs": [{"text": "Sender", "navigationEndpoint": {
                        "browseEndpoint": {"browseId": "UCtop"}}}]}}}]}}}},
            {"shelfRenderer": {"title": {"simpleText": "Neueste Beiträge"}, "content": {
                "horizontalListRenderer": {"items": [{"backstagePostThreadRenderer": {
                    "post": {"videoRenderer": {"videoId": "p1"}}}}]}}}},
            {"shelfRenderer": {"title": {"simpleText": "Neueste von Kanal Drei"},
                               "content": {"verticalListRenderer": {"items": [
                                   video("v3", "Drittes Video", "Kanal Drei", "UC3")]}}}},
            {"channelRenderer": {"channelId": "UC4", "title": {"simpleText": "Kanal Vier"}}},
            {"lockupViewModel": {
                "contentId": "v4", "contentType": "LOCKUP_CONTENT_TYPE_VIDEO",
                "metadata": {"lockupMetadataViewModel": {
                    "title": {"content": "Viertes Video"},
                    "image": {"decoratedAvatarViewModel": {"rendererContext": {
                        "commandContext": {"onTap": {"innertubeCommand": {
                            "browseEndpoint": {"browseId": "UC5"}}}}}}}}}}},
            video("v1", "Erstes Video (Duplikat)", "Kanal Eins", "UC1"),
        ]}},
        {"continuationItemRenderer": {"continuationEndpoint": {}}},
    ]}},
    # Seitenleiste darf nicht mitgezählt werden
    "secondaryContents": video("x9", "Seitenleiste", "Kanal X", "UCx"),
}}}


def test_order_types_and_sections():
    results = parse_search_results(FIXTURE)
    assert [r["video_id"] or r["channel_id"] for r in results] == \
        ["v1", "v2", "s1", "s2", "s3", "t1", "v3", "UC4", "v4"]
    assert [r["position"] for r in results] == list(range(1, 10))
    assert [r["item_type"] for r in results] == \
        ["video", "video", "short", "short", "short", "video", "video", "channel", "video"]
    assert results[0]["channel_id"] == "UC1"
    assert results[2]["section"] == "Shorts" and results[2]["channel_id"] is None
    assert results[4]["section"] == "Shorts"
    assert results[5]["section"] == "Top-News" and results[5]["channel_id"] == "UCtop"
    assert results[6]["section"] == "Neueste von Kanal Drei"
    assert results[8]["channel_id"] == "UC5"
    assert all(r["video_id"] not in ("AD1", "p1") for r in results)


def test_rank_visible():
    from ranking import rank_visible
    items = parse_search_results(FIXTURE)
    assert [r["shelf"] for r in items] == [-1, -1, 0, 0, 1, 2, 3, -1, -1]
    page = {"shelves": ["Shorts", "Shorts", "Top-News", "Neueste von Kanal Drei"],
            "tiles": [["v1", True, -1], ["v2", True, -1], ["s1", True, 0], ["s2", False, 0],
                      ["s3", True, 1], ["t1", False, 2], ["v3", True, 3], ["v4", True, -1]]}
    kept, n_visible, n_hidden, note = rank_visible(items, page, top_n=5)
    assert note is None
    assert n_visible == 5 and n_hidden == 2
    assert [r["rank"] for r in kept] == [1, 2, 3, None, 4, None, 5]


def test_duplicate_video_judged_per_position():
    from ranking import rank_visible
    # Fall aus dem Testlauf vom 25.10.2026: Das Karussell enthält im JSON mehr
    # Videos, als der Browser rendert. "spaet" steht im JSON in Top-News und in
    # der Liste, gerendert wird es nur in der Liste. Die Kachel in der Liste darf
    # NICHT dem Karussell-Eintrag zugeordnet werden.
    items = [
        {"item_type": "video", "video_id": "a", "section": None, "shelf": -1},
        {"item_type": "video", "video_id": "t1", "section": "Top-News", "shelf": 0},
        {"item_type": "video", "video_id": "spaet", "section": "Top-News", "shelf": 0},
        {"item_type": "video", "video_id": "spaet", "section": None, "shelf": -1},
        {"item_type": "video", "video_id": "nie", "section": None, "shelf": -1},
    ]
    page = {"shelves": ["Top-News"],
            "tiles": [["a", True, -1], ["t1", True, 0], ["spaet", True, -1]]}
    kept, n_visible, n_hidden, note = rank_visible(items, page, top_n=20)
    assert [(r["video_id"], r["section"], r["rank"]) for r in kept] == [
        ("a", None, 1), ("t1", "Top-News", 2), ("spaet", None, 3), ("spaet", "Top-News", None)]
    assert n_visible == 3 and n_hidden == 1 and note is None


def test_page_order_wins_over_json_order():
    from ranking import rank_visible
    # Fall aus dem Testlauf vom 25.10.2026 ("Politik"): Das JSON enthält ein
    # Raster mit 4 Shorts und danach 2 Videos. Angezeigt werden 2 Shorts, dann
    # die 2 Videos, dann die übrigen 2 Shorts als eigene Reihe.
    items = [{"item_type": "short", "video_id": f"s{k}", "section": "Shorts", "shelf": 0}
             for k in range(1, 5)]
    items += [{"item_type": "video", "video_id": f"m{k}", "section": None, "shelf": -1}
              for k in range(1, 3)]
    page = {"shelves": ["Shorts", "Shorts"],
            "tiles": [["s1", True, 0], ["s2", True, 0], ["m1", True, -1], ["m2", True, -1],
                      ["s3", True, 1], ["s4", True, 1]]}
    kept, n_visible, _, _ = rank_visible(items, page, top_n=20)
    assert [r["video_id"] for r in kept] == ["s1", "s2", "m1", "m2", "s3", "s4"]
    assert [r["rank"] for r in kept] == [1, 2, 3, 4, 5, 6]


def test_channel_tiles():
    from ranking import rank_visible
    def items():
        return [{"item_type": "channel", "video_id": None, "channel_id": "UC1",
                 "section": None, "shelf": -1},
                {"item_type": "video", "video_id": "v1", "section": "Neueste", "shelf": 0},
                {"item_type": "video", "video_id": "v2", "section": None, "shelf": -1}]
    with_marker = {"tiles": [["#channel", True, -1], ["v1", True, 0], ["v2", True, -1]]}
    without_marker = {"tiles": [["v1", True, 0], ["v2", True, -1]]}
    for page in (with_marker, without_marker):
        kept, _, _, _ = rank_visible(items(), page, top_n=20)
        assert [(r["item_type"], r["rank"]) for r in kept] == \
            [("channel", 1), ("video", 2), ("video", 3)]


def test_split_grid_and_extra_tiles():
    from ranking import rank_visible
    # Fall aus dem Testlauf vom 25.10.2026: Ein Shorts-Raster steht im JSON als
    # EIN Bereich, im Browser als zwei Blöcke (andere Bereichsnummern). Dazu
    # eine Kachel im Browser, die im JSON fehlt (z. B. Video in einem Beitrag).
    items = [
        {"item_type": "short", "video_id": "s1", "section": "Shorts", "shelf": 0},
        {"item_type": "short", "video_id": "s2", "section": "Shorts", "shelf": 0},
        {"item_type": "short", "video_id": "s3", "section": "Shorts", "shelf": 0},
        {"item_type": "video", "video_id": "v1", "section": None, "shelf": -1},
        {"item_type": "short", "video_id": "s9", "section": "Shorts", "shelf": 1},
    ]
    page = {"shelves": ["Shorts", "Shorts", "Beitrag", "Shorts"],
            "tiles": [["s1", True, 0], ["s2", True, 0], ["s3", False, 1],
                      ["post", True, 2], ["v1", True, -1], ["s9", True, 3]]}
    kept, n_visible, n_hidden, note = rank_visible(items, page, top_n=20)
    assert [r["rank"] for r in kept] == [1, 2, None, 3, 4]
    assert note is None


def test_hidden_carousel_copy_does_not_steal_list_entry():
    from ranking import rank_visible
    # Im Browser steht "v4" verdeckt im Karussell UND sichtbar in der Liste,
    # im JSON aber nur in der Liste. Der Listeneintrag muss sichtbar bleiben.
    items = [{"item_type": "video", "video_id": "t1", "section": "Top-News", "shelf": 0},
             {"item_type": "video", "video_id": "v4", "section": None, "shelf": -1}]
    page = {"tiles": [["t1", True, 0], ["v4", False, 0], ["v4", True, -1]]}
    kept, n_visible, n_hidden, _ = rank_visible(items, page, top_n=20)
    assert [(r["video_id"], r["rank"]) for r in kept] == [("t1", 1), ("v4", 2)]
    # Ohne Bereichserkennung im Browser (alles -1) klappt es trotzdem.
    items = [{"item_type": "short", "video_id": "s1", "section": "Shorts", "shelf": 0},
             {"item_type": "video", "video_id": "v1", "section": None, "shelf": -1}]
    page = {"tiles": [["s1", True, -1], ["v1", True, -1]]}
    kept, _, _, _ = rank_visible(items, page, top_n=20)
    assert [r["rank"] for r in kept] == [1, 2]


def test_no_tiles_gives_note():
    from ranking import rank_visible
    items = [{"item_type": "video", "video_id": "x", "section": None, "shelf": -1}]
    kept, n_visible, _, note = rank_visible(items, {"tiles": [], "shelves": []}, top_n=20)
    assert note and n_visible == 0


def test_empty():
    assert parse_search_results(None) == []
    assert parse_search_results({}) == []


if __name__ == "__main__":
    test_order_types_and_sections()
    test_rank_visible()
    test_duplicate_video_judged_per_position()
    test_page_order_wins_over_json_order()
    test_channel_tiles()
    test_split_grid_and_extra_tiles()
    test_hidden_carousel_copy_does_not_steal_list_entry()
    test_no_tiles_gives_note()
    test_empty()
    print("Alle Parser-Tests bestanden.")
