"""Reads all entries from the ytInitialData object of a YouTube result page.

YouTube embeds this JSON object in every result page. The parser walks through
it recursively and recognises entries by their key names instead of fixed paths,
because YouTube moves things around often.

The JSON also contains entries nobody sees (collapsed lists, carousels, "Show
more"). Whether an entry was visible cannot be told from the JSON; visibility.js
measures that in the browser. This parser therefore returns ALL entries.

Checked against real pages from October and December 2026.
"""

# Advertising: nothing below these keys is read.
AD_KEYS = {
    "adSlotRenderer",
    "promotedSparklesWebRenderer",
    "promotedVideoRenderer",
    "searchPyvRenderer",
}

# Parts of the page that are not search results.
SKIP_KEYS = {
    "continuationItemRenderer",     # loads further results
    "searchSubMenuRenderer",        # filter menu
    "backstagePostThreadRenderer",  # community posts
    "postRenderer",
}

# Containers with their own heading ("Top news", "Shorts", "Latest from ...").
SHELF_KEYS = {
    "shelfRenderer",
    "reelShelfRenderer",
    "horizontalCardListRenderer",
    "gridShelfViewModel",
}


def _text(node):
    """Text from {"simpleText": ...}, {"runs": [...]} or {"content": ...}."""
    if node is None or isinstance(node, str):
        return node
    if "simpleText" in node:
        return node["simpleText"]
    if "runs" in node:
        return "".join(run.get("text", "") for run in node["runs"])
    return node.get("content")


def _first_channel_id(node):
    """First channel ID (starts with "UC") anywhere below node."""
    if isinstance(node, dict):
        endpoint = node.get("browseEndpoint")
        if isinstance(endpoint, dict) and endpoint.get("browseId", "").startswith("UC"):
            return endpoint["browseId"]
        children = node.values()
    elif isinstance(node, list):
        children = node
    else:
        return None
    for child in children:
        found = _first_channel_id(child)
        if found:
            return found
    return None


def _entry(item_type, section, video_id=None, title=None, channel_name=None, channel_id=None):
    return {"item_type": item_type, "video_id": video_id, "title": title, "channel_name": channel_name,
            "channel_id": channel_id, "section": section}


def _video(renderer, section):
    channel_name = channel_id = None
    for key in ("ownerText", "longBylineText", "shortBylineText"):
        runs = (renderer.get(key) or {}).get("runs")
        if runs:
            channel_name = runs[0].get("text")
            channel_id = runs[0].get("navigationEndpoint", {}).get("browseEndpoint", {}).get("browseId")
            break
    return _entry("video", section, renderer.get("videoId"), _text(renderer.get("title")),
                  channel_name, channel_id)


def _reel(renderer, section):
    return _entry("short", section, renderer.get("videoId"), _text(renderer.get("headline")))


def _shorts_tile(view_model, section):
    # These tiles carry no channel; analysis/enrich.py adds it later.
    command = view_model.get("onTap", {}).get("innertubeCommand", {})
    return _entry("short", section, command.get("reelWatchEndpoint", {}).get("videoId"),
                  _text(view_model.get("overlayMetadata", {}).get("primaryText")))


def _lockup(view_model, section):
    if "VIDEO" not in view_model.get("contentType", ""):
        return None
    metadata = view_model.get("metadata", {}).get("lockupMetadataViewModel", {})
    return _entry("video", section, view_model.get("contentId"), _text(metadata.get("title")),
                  channel_id=_first_channel_id(metadata))


def _channel(renderer, section):
    name = _text(renderer.get("title"))
    return _entry("channel", section, None, name, name, renderer.get("channelId"))


READERS = {
    "videoRenderer": _video,
    "gridVideoRenderer": _video,         # carousel "Top news"
    "reelItemRenderer": _reel,           # older format for Shorts
    "shortsLockupViewModel": _shorts_tile,
    "lockupViewModel": _lockup,          # newer format for videos
    "channelRenderer": _channel,
}


def _shelf_title(key, renderer):
    header = renderer.get("header", {}).get("sectionHeaderViewModel", {})
    fallback = "Shorts" if key == "reelShelfRenderer" else key
    return _text(renderer.get("title")) or _text(header.get("headline")) or fallback


def _walk(node, section, entries):
    if isinstance(node, list):
        for child in node:
            _walk(child, section, entries)
    elif isinstance(node, dict):
        for key, value in node.items():
            if key in AD_KEYS or key in SKIP_KEYS:
                continue
            if key in READERS:
                entry = READERS[key](value, section)
                if entry:
                    entries.append(entry)
            elif key in SHELF_KEYS:
                _walk(value, _shelf_title(key, value), entries)
            else:
                _walk(value, section, entries)


def parse_page(initial_data):
    """All entries in the order of the JSON.

    Each entry is a dict with item_type (video, short, channel), video_id, title,
    channel_name, channel_id and section (None = main result list, otherwise the
    heading of the shelf). Duplicates within the same section are dropped.
    """
    if not initial_data:
        return []
    columns = initial_data.get("contents", {}).get("twoColumnSearchResultsRenderer", {})
    root = columns.get("primaryContents", initial_data)  # leaves out the sidebar

    entries = []
    for section in root.get("sectionListRenderer", {}).get("contents", []):
        _walk((section.get("itemSectionRenderer") or {}).get("contents", []), None, entries)
    if not entries:  # unknown layout: better to find too much than nothing
        _walk(root, None, entries)

    unique, seen = [], set()
    for entry in entries:
        identifier = entry["video_id"] or entry["channel_id"]
        key = (entry["item_type"], identifier, entry["section"])
        if identifier and key not in seen:
            seen.add(key)
            unique.append(entry)
    return unique
