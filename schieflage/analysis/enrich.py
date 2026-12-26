"""Metadata and supply from the official YouTube Data API v3.

Put the API key into the environment variable YT_API_KEY (Google Cloud Console:
enable "YouTube Data API v3", create an API key).

    python -m schieflage.analysis.enrich videos
        Adds channel, upload date and views for all videos and Shorts in the
        results. Shorts come without a channel, so this is needed for them.

    python -m schieflage.analysis.enrich uploads --start 2027-03-01 --end 2027-04-25 \\
        --extra study/official_channels.csv
        Counts the uploads of every known channel in the period. This is the
        supply the visibility is compared with.

Each request costs 1 unit for up to 50 entries; the default quota is 10,000 units a
day. The API's own search is deliberately NOT used.
"""

import argparse
import csv
import json
import os
import sys
import time
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

from .database import add_common_options, open_database

API = "https://www.googleapis.com/youtube/v3/"


def api_get(endpoint, **params):
    params["key"] = os.environ["YT_API_KEY"]
    url = API + endpoint + "?" + urlencode(params)
    for attempt in range(3):
        try:
            with urlopen(url, timeout=30) as response:
                return json.load(response)
        except HTTPError as error:
            if error.code in (500, 503) and attempt < 2:
                time.sleep(5)
                continue
            raise


def chunks(values, size=50):
    for index in range(0, len(values), size):
        yield values[index:index + size]


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def enrich_videos(connection):
    rows = connection.execute(
        "SELECT DISTINCT video_id FROM results WHERE video_id IS NOT NULL "
        "AND video_id NOT IN (SELECT video_id FROM videos_meta)").fetchall()
    video_ids = [row[0] for row in rows]
    print(f"{len(video_ids)} videos without metadata")
    for batch in chunks(video_ids):
        data = api_get("videos", part="snippet,statistics", id=",".join(batch), maxResults=50)
        for item in data.get("items", []):
            snippet, stats = item["snippet"], item.get("statistics", {})
            connection.execute(
                "INSERT OR REPLACE INTO videos_meta VALUES (?, ?, ?, ?, ?, ?)",
                (item["id"], snippet["channelId"], snippet["channelTitle"],
                 snippet["publishedAt"], int(stats.get("viewCount", 0)), now()))
        connection.commit()

    # Fill in missing channels in the results, mostly Shorts
    connection.execute(
        "UPDATE results SET channel_id = (SELECT channel_id FROM videos_meta v "
        "WHERE v.video_id = results.video_id), channel_name = (SELECT channel_name "
        "FROM videos_meta v WHERE v.video_id = results.video_id) "
        "WHERE channel_id IS NULL AND video_id IN (SELECT video_id FROM videos_meta)")
    connection.commit()
    missing = connection.execute(
        "SELECT COUNT(*) FROM results WHERE channel_id IS NULL").fetchone()[0]
    print(f"{missing} results are still without a channel (deleted or private videos?)")


def channel_pool(connection, extra_csv):
    pool = {row[0] for row in connection.execute(
        "SELECT DISTINCT channel_id FROM results WHERE channel_id IS NOT NULL")}
    if extra_csv:
        with open(extra_csv, encoding="utf-8") as handle:
            pool |= {row["channel_id"] for row in csv.DictReader(handle) if row["channel_id"]}
    return sorted(pool)


def enrich_channels(connection, channel_ids):
    known = {row[0] for row in connection.execute("SELECT channel_id FROM channels_meta")}
    missing = [channel_id for channel_id in channel_ids if channel_id not in known]
    for batch in chunks(missing):
        data = api_get("channels", part="snippet,contentDetails,statistics",
                       id=",".join(batch), maxResults=50)
        for item in data.get("items", []):
            uploads = item["contentDetails"]["relatedPlaylists"]["uploads"]
            subscribers = item.get("statistics", {}).get("subscriberCount")
            connection.execute(
                "INSERT OR REPLACE INTO channels_meta VALUES (?, ?, ?, ?, ?)",
                (item["id"], item["snippet"]["title"], uploads,
                 int(subscribers) if subscribers else None, now()))
        connection.commit()


def count_uploads(playlist_id, start, end):
    """Count uploads published between start and end. The playlist is sorted newest
    first, so counting stops at the first page that is entirely older than start."""
    count, page_token = 0, None
    while True:
        params = {"part": "contentDetails", "playlistId": playlist_id, "maxResults": 50}
        if page_token:
            params["pageToken"] = page_token
        try:
            data = api_get("playlistItems", **params)
        except HTTPError as error:
            if error.code == 404:
                return None
            raise
        dates = [item["contentDetails"].get("videoPublishedAt", "")[:10]
                 for item in data.get("items", [])]
        count += sum(1 for day in dates if start <= day <= end)
        page_token = data.get("nextPageToken")
        if not page_token or (dates and all(day and day < start for day in dates)):
            return count


def enrich_uploads(connection, start, end, extra_csv):
    pool = channel_pool(connection, extra_csv)
    print(f"{len(pool)} channels")
    enrich_channels(connection, pool)
    rows = connection.execute(
        "SELECT channel_id, uploads_playlist FROM channels_meta WHERE channel_id IN (%s)"
        % ",".join("?" * len(pool)), pool).fetchall()
    for number, (channel_id, playlist_id) in enumerate(rows, start=1):
        upload_count = count_uploads(playlist_id, start, end)
        if upload_count is None:
            continue
        connection.execute(
            "INSERT OR REPLACE INTO uploads VALUES (?, ?, ?, ?, ?)",
            (channel_id, start, end, upload_count, now()))
        if number % 25 == 0:
            connection.commit()
            print(f"  {number}/{len(rows)}")
    connection.commit()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_options(parser)
    parser.add_argument("command", choices=["videos", "uploads"])
    parser.add_argument("--start", help="YYYY-MM-DD (uploads)")
    parser.add_argument("--end", help="YYYY-MM-DD (uploads)")
    parser.add_argument("--extra", help="CSV with a column channel_id: official channels")
    args = parser.parse_args()

    if "YT_API_KEY" not in os.environ:
        sys.exit("The environment variable YT_API_KEY is missing.")
    connection = open_database(args.data)

    if args.command == "videos":
        enrich_videos(connection)
    else:
        if not (args.start and args.end):
            parser.error("uploads needs --start and --end")
        enrich_uploads(connection, args.start, args.end, args.extra)


if __name__ == "__main__":
    main()
