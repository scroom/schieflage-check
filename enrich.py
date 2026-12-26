"""Metadaten und Angebotsbaseline über die offizielle YouTube Data API v3.

API-Schlüssel in der Umgebungsvariable YT_API_KEY ablegen
(Google Cloud Console -> YouTube Data API v3 aktivieren -> API-Schlüssel).

    python enrich.py videos
        Ergänzt Kanal-ID, Upload-Datum und Aufrufe für alle Videos/Shorts
        aus den Suchergebnissen (fehlende Kanal-IDs bei Shorts!).

    python enrich.py uploads --start 2026-11-02 --end 2026-12-20 [--extra codebook/offizielle_kanaele.csv]
        Zählt für jeden Kanal im Kanalpool die Uploads im Zeitraum
        (Grundlage für den Angebotsanteil A_c).

Kontingent: videos.list, channels.list und playlistItems.list kosten je
1 Einheit pro Aufruf (bis 50 Einträge); das Standardkontingent beträgt
10.000 Einheiten pro Tag. Die Suche (search.list) wird bewusst NICHT genutzt.
"""

import argparse
import csv
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

import yaml

import db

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


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def enrich_videos(connection):
    rows = connection.execute(
        "SELECT DISTINCT video_id FROM results WHERE video_id IS NOT NULL "
        "AND video_id NOT IN (SELECT video_id FROM videos_meta)").fetchall()
    video_ids = [row[0] for row in rows]
    print(f"{len(video_ids)} Videos ohne Metadaten")
    for batch in chunks(video_ids):
        data = api_get("videos", part="snippet,statistics", id=",".join(batch), maxResults=50)
        for item in data.get("items", []):
            snippet, stats = item["snippet"], item.get("statistics", {})
            connection.execute(
                "INSERT OR REPLACE INTO videos_meta VALUES (?, ?, ?, ?, ?, ?)",
                (item["id"], snippet["channelId"], snippet["channelTitle"],
                 snippet["publishedAt"], int(stats.get("viewCount", 0)), stamp()))
        connection.commit()

    # Fehlende Kanal-IDs in den Ergebnissen nachtragen (v. a. Shorts)
    connection.execute(
        "UPDATE results SET channel_id = (SELECT channel_id FROM videos_meta v "
        "WHERE v.video_id = results.video_id), channel_name = (SELECT channel_name "
        "FROM videos_meta v WHERE v.video_id = results.video_id) "
        "WHERE channel_id IS NULL AND video_id IN (SELECT video_id FROM videos_meta)")
    connection.commit()
    missing = connection.execute(
        "SELECT COUNT(*) FROM results WHERE channel_id IS NULL").fetchone()[0]
    print(f"Ergebnisse ohne Kanal-ID danach: {missing} (gelöschte/private Videos?)")


def channel_pool(connection, extra_csv):
    pool = {row[0] for row in connection.execute(
        "SELECT DISTINCT channel_id FROM results WHERE channel_id IS NOT NULL")}
    if extra_csv:
        with open(extra_csv, encoding="utf-8") as handle:
            pool |= {row["channel_id"] for row in csv.DictReader(handle) if row["channel_id"]}
    return sorted(pool)


def enrich_channels(connection, channel_ids):
    known = {row[0] for row in connection.execute("SELECT channel_id FROM channels_meta")}
    todo = [cid for cid in channel_ids if cid not in known]
    for batch in chunks(todo):
        data = api_get("channels", part="snippet,contentDetails,statistics",
                       id=",".join(batch), maxResults=50)
        for item in data.get("items", []):
            uploads = item["contentDetails"]["relatedPlaylists"]["uploads"]
            subscribers = item.get("statistics", {}).get("subscriberCount")
            connection.execute(
                "INSERT OR REPLACE INTO channels_meta VALUES (?, ?, ?, ?, ?)",
                (item["id"], item["snippet"]["title"], uploads,
                 int(subscribers) if subscribers else None, stamp()))
        connection.commit()


def count_uploads(playlist_id, start, end):
    """Uploads mit Veröffentlichungsdatum in [start, end] zählen.
    Die Upload-Playlist ist in der Regel neueste zuerst sortiert; sobald
    eine ganze Seite älter als start ist, wird abgebrochen."""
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
    print(f"Kanalpool: {len(pool)} Kanäle")
    enrich_channels(connection, pool)
    rows = connection.execute(
        "SELECT channel_id, uploads_playlist FROM channels_meta WHERE channel_id IN (%s)"
        % ",".join("?" * len(pool)), pool).fetchall()
    for number, (channel_id, playlist_id) in enumerate(rows, start=1):
        n_uploads = count_uploads(playlist_id, start, end)
        if n_uploads is None:
            continue
        connection.execute(
            "INSERT OR REPLACE INTO uploads VALUES (?, ?, ?, ?, ?)",
            (channel_id, start, end, n_uploads, stamp()))
        if number % 25 == 0:
            connection.commit()
            print(f"  {number}/{len(rows)}")
    connection.commit()


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["videos", "uploads"])
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--start", help="YYYY-MM-DD (uploads)")
    parser.add_argument("--end", help="YYYY-MM-DD (uploads)")
    parser.add_argument("--extra", help="CSV mit Spalte channel_id: offizielle Kanäle")
    args = parser.parse_args()

    if "YT_API_KEY" not in os.environ:
        sys.exit("Umgebungsvariable YT_API_KEY fehlt.")
    settings = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    connection = db.connect(settings["database"])

    if args.command == "videos":
        enrich_videos(connection)
    else:
        if not (args.start and args.end):
            parser.error("uploads braucht --start und --end")
        enrich_uploads(connection, args.start, args.end, args.extra)


if __name__ == "__main__":
    main()
