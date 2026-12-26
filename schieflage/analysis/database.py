"""The analysis database and the options all analysis commands share.

Everything lives in one data folder (default: data/):
  data/analysis.sqlite   this database
  data/server/           copy of the server's archive, never changed here
"""

import json
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id               TEXT PRIMARY KEY,  -- 2027-03-01T07:31:05_station-1a2b3c4d
    started_at           TEXT NOT NULL,     -- local time of the market
    station              TEXT NOT NULL,
    region               TEXT,              -- as given by the volunteer
    browser              TEXT,
    user_agent           TEXT,
    note                 TEXT,
    measurement_version  TEXT,              -- fingerprint of the app's measuring code
    plan                 TEXT               -- version of the study plan
);
CREATE TABLE IF NOT EXISTS searches (
    search_id      INTEGER PRIMARY KEY,
    run_id         TEXT NOT NULL REFERENCES runs(run_id),
    term           TEXT NOT NULL,
    term_set       TEXT NOT NULL,
    searched_at    TEXT NOT NULL,
    status         TEXT NOT NULL,   -- ok, few_results, captcha, error, consent_failed, consent_reappeared
    consent        TEXT,            -- rejected, none (no banner), failed, reappeared
    url            TEXT,
    visible        INTEGER,         -- stored visible results (at most top_n)
    hidden         INTEGER,         -- hidden entries before them (collapsed, carousel)
    error          TEXT,            -- error message or "Note: ..."
    attempts       INTEGER,         -- 1, or 2 after a failed first attempt
    sha256         TEXT,            -- package in data/server/packages
    server_number  INTEGER UNIQUE,  -- number of the delivery on the server
    core_version   TEXT             -- code that calculated the ranks
);
CREATE TABLE IF NOT EXISTS results (
    search_id     INTEGER NOT NULL REFERENCES searches(search_id),
    position      INTEGER NOT NULL,  -- order on the page, hidden entries included
    rank          INTEGER,           -- rank among the VISIBLE entries, NULL = hidden
    visible       INTEGER NOT NULL,
    item_type     TEXT NOT NULL,     -- video, short, channel
    video_id      TEXT,
    channel_id    TEXT,
    channel_name  TEXT,
    title         TEXT,
    section       TEXT,              -- NULL = main result list, otherwise the heading of the shelf
    PRIMARY KEY (search_id, position)
);

-- Added by enrich.py (YouTube Data API)
CREATE TABLE IF NOT EXISTS videos_meta (
    video_id TEXT PRIMARY KEY, channel_id TEXT, channel_name TEXT, published_at TEXT,
    view_count INTEGER, fetched_at TEXT
);
CREATE TABLE IF NOT EXISTS channels_meta (
    channel_id TEXT PRIMARY KEY, title TEXT, uploads_playlist TEXT, subscriber_count INTEGER, fetched_at TEXT
);
CREATE TABLE IF NOT EXISTS uploads (          -- supply: uploads per channel and period
    channel_id TEXT NOT NULL, period_start TEXT NOT NULL, period_end TEXT NOT NULL,
    uploads INTEGER NOT NULL, fetched_at TEXT, PRIMARY KEY (channel_id, period_start, period_end)
);
"""
RESULT_COLUMNS = ("position", "rank", "visible", "item_type", "video_id", "channel_id", "channel_name",
                  "title", "section")


def add_common_options(parser):
    parser.add_argument("--data", type=Path, default=Path("data"), help="data folder (default: data)")
    parser.add_argument("--plan", type=Path, default=Path("study/plan.json"), help="study plan")


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def open_database(data_folder):
    Path(data_folder).mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(Path(data_folder) / "analysis.sqlite")
    connection.execute("PRAGMA foreign_keys = ON")
    connection.executescript(SCHEMA)
    return connection


def insert(connection, table, record):
    """Insert a dict as a row. Returns the row number."""
    columns, places = ", ".join(record), ", ".join("?" * len(record))
    return connection.execute(f"INSERT INTO {table} ({columns}) VALUES ({places})", tuple(record.values())).lastrowid


def insert_results(connection, search_id, entries):
    for entry in entries:
        insert(connection, "results",
               {"search_id": search_id, **{name: entry.get(name) for name in RESULT_COLUMNS}})
