"""Liest Suchergebnisse aus dem ytInitialData-Objekt einer YouTube-Suchseite.

Statt die sichtbare Seite (DOM) auszuwerten, wird das JSON-Objekt gelesen,
das YouTube in jede Suchseite einbettet. Der Parser läuft rekursiv über das
Objekt und erkennt Ergebnisse an bekannten Schlüsselnamen, statt feste Pfade
vorauszusetzen.

Das JSON enthält auch Einträge, die auf der Seite gar nicht zu sehen sind
(eingeklappte Listen, Karussells, „Mehr anzeigen“). Ob ein Eintrag sichtbar
war, kann man dem JSON nicht zuverlässig entnehmen; das misst collect.py im
Browser (visibility.js). Dieser Parser liefert deshalb ALLE Einträge in
Seitenreihenfolge.

Abgeglichen mit echten Rohdaten vom 24.10.2026 (videoRenderer, channelRenderer,
shelfRenderer + verticalListRenderer, shelfRenderer „Top-News“ +
horizontalListRenderer + gridVideoRenderer, gridShelfViewModel +
shortsLockupViewModel).
"""

# Schlüssel, deren Inhalt Werbung ist – dort wird nicht weiter gesucht.
AD_KEYS = {
    "adSlotRenderer",
    "promotedSparklesWebRenderer",
    "promotedVideoRenderer",
    "searchPyvRenderer",
}

# Bereiche, die nicht zur Trefferliste gehören.
SKIP_KEYS = {
    "continuationItemRenderer",   # Nachladen weiterer Treffer
    "searchSubMenuRenderer",      # Filtermenü
    "backstagePostThreadRenderer",  # Community-Beiträge ("Neueste Beiträge von ...")
    "postRenderer",
}

# Container mit eigener Überschrift ("Top-News", "Shorts", "Neueste Videos von ...").
SHELF_KEYS = {
    "shelfRenderer",
    "reelShelfRenderer",
    "horizontalCardListRenderer",
    "gridShelfViewModel",
}


def _text(obj):
    """Text aus den YouTube-Formaten {"simpleText": ...}, {"runs": [...]}
    oder {"content": ...} holen."""
    if obj is None:
        return None
    if isinstance(obj, str):
        return obj
    if "simpleText" in obj:
        return obj["simpleText"]
    if "runs" in obj:
        return "".join(run.get("text", "") for run in obj["runs"])
    if "content" in obj:
        return obj["content"]
    return None


def _first_browse_id(obj):
    """Erste Kanal-ID (beginnt mit 'UC') irgendwo in obj finden."""
    if isinstance(obj, dict):
        endpoint = obj.get("browseEndpoint")
        if isinstance(endpoint, dict):
            browse_id = endpoint.get("browseId", "")
            if browse_id.startswith("UC"):
                return browse_id
        for value in obj.values():
            found = _first_browse_id(value)
            if found:
                return found
    elif isinstance(obj, list):
        for value in obj:
            found = _first_browse_id(value)
            if found:
                return found
    return None


def _owner(renderer):
    """Kanalname und Kanal-ID aus ownerText, longBylineText bzw. shortBylineText."""
    for key in ("ownerText", "longBylineText", "shortBylineText"):
        block = renderer.get(key)
        if block and block.get("runs"):
            run = block["runs"][0]
            endpoint = run.get("navigationEndpoint", {}).get("browseEndpoint", {})
            return run.get("text"), endpoint.get("browseId")
    return None, None


def _video(renderer, section):
    # videoRenderer (normale Treffer) und gridVideoRenderer (Karussell "Top-News")
    name, channel_id = _owner(renderer)
    return {
        "item_type": "video",
        "video_id": renderer.get("videoId"),
        "title": _text(renderer.get("title")),
        "channel_name": name,
        "channel_id": channel_id,
        "section": section,
    }


def _reel_item(renderer, section):
    return {
        "item_type": "short",
        "video_id": renderer.get("videoId"),
        "title": _text(renderer.get("headline")),
        "channel_name": None,
        "channel_id": None,
        "section": section,
    }


def _shorts_lockup(view_model, section):
    # Shorts-Kacheln enthalten keine Kanal-ID; die wird später
    # über die YouTube Data API ergänzt (enrich.py).
    command = view_model.get("onTap", {}).get("innertubeCommand", {})
    video_id = command.get("reelWatchEndpoint", {}).get("videoId")
    title = _text(view_model.get("overlayMetadata", {}).get("primaryText"))
    return {
        "item_type": "short",
        "video_id": video_id,
        "title": title,
        "channel_name": None,
        "channel_id": None,
        "section": section,
    }


def _lockup(view_model, section):
    # Neueres Kachelformat. Kanal-ID wird gesucht, nicht über festen Pfad.
    content_type = view_model.get("contentType", "")
    if "VIDEO" not in content_type:
        return None
    metadata = view_model.get("metadata", {}).get("lockupMetadataViewModel", {})
    return {
        "item_type": "video",
        "video_id": view_model.get("contentId"),
        "title": _text(metadata.get("title")),
        "channel_name": None,
        "channel_id": _first_browse_id(metadata),
        "section": section,
    }


def _channel(renderer, section):
    return {
        "item_type": "channel",
        "video_id": None,
        "title": _text(renderer.get("title")),
        "channel_name": _text(renderer.get("title")),
        "channel_id": renderer.get("channelId"),
        "section": section,
    }


def _shelf_title(key, renderer):
    title = _text(renderer.get("title"))
    if not title:
        header = renderer.get("header", {})
        title = _text(header.get("sectionHeaderViewModel", {}).get("headline"))
    if title:
        return title
    if key == "reelShelfRenderer":
        return "Shorts"
    return key


def _walk(obj, section, out):
    if isinstance(obj, list):
        for value in obj:
            _walk(value, section, out)
        return
    if not isinstance(obj, dict):
        return

    for key, value in obj.items():
        if key in AD_KEYS or key in SKIP_KEYS:
            continue
        if key in ("videoRenderer", "gridVideoRenderer"):
            out.append(_video(value, section))
        elif key == "reelItemRenderer":
            out.append(_reel_item(value, section))
        elif key == "shortsLockupViewModel":
            out.append(_shorts_lockup(value, section))
        elif key == "lockupViewModel":
            item = _lockup(value, section)
            if item:
                out.append(item)
        elif key == "channelRenderer":
            out.append(_channel(value, section))
        elif key in SHELF_KEYS:
            _walk(value, _shelf_title(key, value), out)
        elif isinstance(value, (dict, list)):
            _walk(value, section, out)


def parse_search_results(initial_data):
    """Gibt ALLE Einträge der Trefferseite in Seitenreihenfolge zurück.

    Jedes Ergebnis ist ein dict mit position (ab 1), item_type (video, short,
    channel), video_id, title, channel_name, channel_id und section
    (None = normale Trefferliste, sonst Überschrift des Bereichs).
    Doppelte Einträge innerhalb desselben Bereichs werden entfernt.
    """
    if not initial_data:
        return []
    root = initial_data
    two_column = initial_data.get("contents", {}).get("twoColumnSearchResultsRenderer")
    if two_column and "primaryContents" in two_column:
        root = two_column["primaryContents"]

    # Jeder Eintrag merkt sich seinen obersten Block in der Trefferliste
    # (itemSectionRenderer.contents[i]). Einträge eines Bereichs teilen sich
    # einen Block; daraus ergibt sich die Bereichsnummer für den Abgleich
    # mit dem Browser (visibility.js).
    items = []
    sections = root.get("sectionListRenderer", {}).get("contents", [])
    for section_index, section in enumerate(sections):
        item_section = section.get("itemSectionRenderer")
        if not item_section:
            continue
        for block_index, block in enumerate(item_section.get("contents", [])):
            start = len(items)
            _walk(block, None, items)
            for item in items[start:]:
                item["block"] = (section_index, block_index)
    if not items:
        _walk(root, None, items)

    results = []
    seen = set()
    for item in items:
        identifier = item["video_id"] or item["channel_id"]
        if identifier is None:
            continue
        key = (item["item_type"], identifier, item["section"])
        if key in seen:
            continue
        seen.add(key)
        item["position"] = len(results) + 1
        results.append(item)

    # Bereichsnummer: -1 = normale Liste, sonst laufende Nummer der Bereiche
    # in Seitenreihenfolge (nur Bereiche mit mindestens einem Eintrag).
    shelf_numbers = {}
    for item in results:
        if item["section"] is None:
            item["shelf"] = -1
        else:
            block = item.get("block") or ("ohne-block", item["section"])
            shelf_numbers.setdefault(block, len(shelf_numbers))
            item["shelf"] = shelf_numbers[block]
        item.pop("block", None)
    return results
