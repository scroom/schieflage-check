"""Builds small result pages like YouTube's, and packages like the app's."""

import base64
import gzip
import json
from datetime import datetime
from urllib.parse import quote


CHANNEL = "UC" + "1" * 22


def video(video_id, channel=CHANNEL, renderer="videoRenderer"):
    return {renderer: {
        "videoId": video_id, "title": {"runs": [{"text": f"Title {video_id}"}]},
        "ownerText": {"runs": [{"text": f"Channel {channel}", "navigationEndpoint": {
            "browseEndpoint": {"browseId": channel}}}]}}}


def session_id(started, salt="x"):
    """Protobuf with a time stamp in field 5, like YouTube's visitorData."""
    name, seconds = salt.encode()[:100], int(started.timestamp())
    data = bytes([0x0A, len(name)]) + name + bytes([0x28])
    while seconds > 127:
        data += bytes([seconds % 128 | 128])
        seconds //= 128
    return quote(base64.urlsafe_b64encode(data + bytes([seconds])).decode())


def page(term, blocks, started=datetime(2026, 12, 26, 15, 26).astimezone(), salt="x"):
    return {
        "responseContext": {"webResponseContextExtensionData": {
            "ytConfigData": {"visitorData": session_id(started, salt)}}},
        "header": {"filters": [{"searchEndpoint": {"query": term}}]},
        "contents": {"twoColumnSearchResultsRenderer": {
            "primaryContents": {"sectionListRenderer": {"contents": [{"itemSectionRenderer": {"contents": blocks}}]}},
            "secondaryContents": video("sidebar0000")}},
    }


def video_ids(first, count=20):
    """IDs with the 11 characters YouTube uses."""
    return [f"video{number:06d}" for number in range(first, first + count)]


def package(term, measured, ids, assignment=None, started=None, **changes):
    """A package as the app would deliver it for a page with these videos."""
    started = started or measured
    return {
        "format": 2, "assignment": assignment, "term_set": "T", "series": "main", "app_version": "0.4.0",
        "measurement_version": "v1", "browser": "chromium", "user_agent": "Mozilla", "system": "test",
        "search": {"term": term, "time": measured.isoformat(), "status": "ok", "consent": "rejected", "attempts": 1,
                   "url": f"https://www.youtube.com/results?search_query={quote(term)}&hl=de&gl=DE", "error": None},
        "page": json.dumps(page(term, [video(video_id) for video_id in ids], started, f"{term}{ids[0]}{started}")),
        "visibility": {"tiles": [[video_id, True, -1] for video_id in ids], "shelves": []},
        "screenshot_sha256": None, **changes,
    }


def pack(content):
    return gzip.compress(json.dumps(content).encode(), mtime=0)
