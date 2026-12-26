"""SQLite-Datenbank für Messläufe, Suchen, Ergebnisse und API-Metadaten."""

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id        TEXT PRIMARY KEY,   -- z. B. 2026-11-02T07:31_home
    started_at    TEXT NOT NULL,      -- ISO-Zeitstempel, Europe/Berlin
    location      TEXT NOT NULL,      -- Standortkennung aus config.yaml
    user_agent    TEXT,
    browser       TEXT,               -- Browser und Version
    note          TEXT,
    code_version  TEXT,               -- Fingerabdruck von collect/ranking/parse_yt/visibility
    config_version TEXT,              -- Fingerabdruck von Suchbegriffen und Messparametern
    region        TEXT                -- Bundesland, nur bei Stationen vom Server
);

CREATE TABLE IF NOT EXISTS searches (
    search_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id          TEXT NOT NULL REFERENCES runs(run_id),
    term            TEXT NOT NULL,
    term_set        TEXT NOT NULL,    -- A, B, C ...
    searched_at     TEXT NOT NULL,
    status          TEXT NOT NULL,    -- ok, few_results, captcha, error, consent_failed, consent_reappeared
    consent_state   TEXT,             -- rejected, none (kein Hinweis), failed, reappeared
    final_url       TEXT,
    n_results       INTEGER,          -- gespeicherte sichtbare Treffer (höchstens top_n)
    n_hidden        INTEGER,          -- unsichtbare Einträge davor (eingeklappt, Karussell)
    raw_path        TEXT,             -- komprimiertes ytInitialData
    visibility_path TEXT,             -- Browsermessung (visibility.js)
    screenshot_path TEXT,             -- nur bei einer Stichprobe der Suchen
    error           TEXT,             -- Fehlermeldung oder "Hinweis: ..."
    attempts        INTEGER,          -- 1 oder 2 (Wiederholung nach Fehler)
    processed_with  TEXT,             -- Codeversion der letzten Rangberechnung
    server_nr       INTEGER           -- Nummer der Lieferung auf dem Server (import_server.py)
);

CREATE TABLE IF NOT EXISTS results (
    search_id     INTEGER NOT NULL REFERENCES searches(search_id),
    position      INTEGER NOT NULL,   -- Reihenfolge auf der Seite, wie der Browser sie zeigt
    rank          INTEGER,            -- Rang unter den SICHTBAREN Einträgen, NULL = unsichtbar
    visible       INTEGER,            -- 1 sichtbar, 0 unsichtbar (eingeklappt, Karussell)
    item_type     TEXT NOT NULL,      -- video, short, channel
    video_id      TEXT,
    channel_id    TEXT,
    channel_name  TEXT,
    title         TEXT,
    section       TEXT,               -- NULL = normale Trefferliste, sonst Bereichsüberschrift
    PRIMARY KEY (search_id, position)
);

-- Ergänzt durch enrich.py (YouTube Data API)
CREATE TABLE IF NOT EXISTS videos_meta (
    video_id      TEXT PRIMARY KEY,
    channel_id    TEXT,
    channel_name  TEXT,
    published_at  TEXT,
    view_count    INTEGER,
    fetched_at    TEXT
);

CREATE TABLE IF NOT EXISTS channels_meta (
    channel_id        TEXT PRIMARY KEY,
    title             TEXT,
    uploads_playlist  TEXT,
    subscriber_count  INTEGER,
    fetched_at        TEXT
);

-- Angebotsbaseline: Uploads je Kanal im Erhebungszeitraum
CREATE TABLE IF NOT EXISTS uploads (
    channel_id    TEXT NOT NULL,
    period_start  TEXT NOT NULL,
    period_end    TEXT NOT NULL,
    n_uploads     INTEGER NOT NULL,
    fetched_at    TEXT,
    PRIMARY KEY (channel_id, period_start, period_end)
);
"""


# Spalten, die nach dem ersten Testlauf dazugekommen sind. Ältere Datenbanken
# werden beim Öffnen automatisch ergänzt (die neuen Felder bleiben dort leer).
ADDED_COLUMNS = {
    "runs": {"code_version": "TEXT", "config_version": "TEXT", "region": "TEXT"},
    "searches": {"visibility_path": "TEXT", "attempts": "INTEGER", "processed_with": "TEXT",
                 "server_nr": "INTEGER"},
}

RESULT_COLUMNS = ("position", "rank", "visible", "item_type", "video_id", "channel_id",
                  "channel_name", "title", "section")


def insert_results(connection, search_id, results):
    connection.executemany(
        f"INSERT INTO results (search_id, {', '.join(RESULT_COLUMNS)}) "
        f"VALUES (?, {', '.join('?' * len(RESULT_COLUMNS))})",
        [(search_id, *(row.get(column) for column in RESULT_COLUMNS)) for row in results])


def connect(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA foreign_keys = ON")
    connection.executescript(SCHEMA)
    columns = {row[1] for row in connection.execute("PRAGMA table_info(results)")}
    if "position" not in columns:
        connection.close()
        raise SystemExit(
            f"Die Datenbank {path} hat noch das alte Format (vor der Sichtbarkeitsmessung).\n"
            f"Bitte umbenennen oder löschen, z. B.: mv {path} {path}.alt")
    for table, wanted in ADDED_COLUMNS.items():
        present = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
        for column, kind in wanted.items():
            if column not in present:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
    connection.commit()
    return connection
