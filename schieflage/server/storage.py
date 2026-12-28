"""Storage of the server: SQLite for the records, files for the packages.

Rule: once accepted, nothing is changed or deleted. Triggers in the database
prevent accidents, the hash chain (core/chain.py) reveals intent. Judgements
("findings", "decisions") are kept separately and only ever added to.

The only personal data are the names invitations were made for and the region.
They sit in tables without this protection, so that they can be removed.
"""

import os
import secrets
import shutil
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from ..core.chain import check_chain, check_ratings, fingerprint
from ..core.clock import to_text, utc_now
from ..core.package import package_path

SCHEMA = """
CREATE TABLE IF NOT EXISTS invitations (
  code_hash TEXT PRIMARY KEY, name TEXT NOT NULL, created TEXT NOT NULL,
  valid_until TEXT NOT NULL, station TEXT);
CREATE TABLE IF NOT EXISTS stations (
  station TEXT PRIMARY KEY, name TEXT NOT NULL, public_key TEXT NOT NULL UNIQUE,
  region TEXT, system TEXT,
  consent TEXT,                    -- version of the text the volunteer agreed to
  registered TEXT NOT NULL, blocked TEXT, reason TEXT);
CREATE TABLE IF NOT EXISTS assignments (
  assignment TEXT PRIMARY KEY, station TEXT NOT NULL REFERENCES stations,
  kind TEXT NOT NULL,              -- measurement, comparison
  issued TEXT NOT NULL, valid_until TEXT NOT NULL, window TEXT NOT NULL,
  planned INTEGER NOT NULL,        -- 1 = first measurement in its window, the only one that counts
  plan TEXT NOT NULL, terms TEXT NOT NULL,
  expected INTEGER NOT NULL);      -- number of deliveries that make the run complete
CREATE TABLE IF NOT EXISTS deliveries (
  number INTEGER PRIMARY KEY, station TEXT NOT NULL REFERENCES stations, assignment TEXT,
  term_set TEXT, term TEXT NOT NULL,
  series TEXT NOT NULL,            -- main, or hidden/visible1/visible2 in a comparison
  measured TEXT, received TEXT NOT NULL, status TEXT NOT NULL,
  sha256 TEXT NOT NULL UNIQUE,     -- fingerprint of the package, also its file name
  signature TEXT NOT NULL, signed_at TEXT NOT NULL,
  session TEXT,                    -- fingerprint of YouTube's session ID
  screenshot_sha256 TEXT, screenshot_wanted INTEGER NOT NULL,
  link TEXT NOT NULL);             -- hash chain
CREATE UNIQUE INDEX IF NOT EXISTS one_per_search ON deliveries (assignment, term, series)
  WHERE assignment IS NOT NULL;
CREATE INDEX IF NOT EXISTS by_session ON deliveries (session);
CREATE TABLE IF NOT EXISTS screenshots (
  number INTEGER PRIMARY KEY REFERENCES deliveries, received TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS findings (
  id INTEGER PRIMARY KEY, number INTEGER NOT NULL REFERENCES deliveries, time TEXT NOT NULL,
  finding TEXT NOT NULL, details TEXT);
CREATE TABLE IF NOT EXISTS decisions (
  id INTEGER PRIMARY KEY, number INTEGER NOT NULL REFERENCES deliveries, time TEXT NOT NULL,
  use INTEGER NOT NULL, reason TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS seals (
  day TEXT PRIMARY KEY, last_number INTEGER NOT NULL, link TEXT NOT NULL, created TEXT NOT NULL,
  last_rating INTEGER NOT NULL, rating_link TEXT NOT NULL,
  signature TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS raters (
  rater TEXT PRIMARY KEY, name TEXT NOT NULL,
  code_hash TEXT UNIQUE,           -- NULL = has left
  trial INTEGER NOT NULL,          -- 1 = tests the questions, ratings do not count
  invited TEXT NOT NULL, consent TEXT);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY, rater TEXT NOT NULL REFERENCES raters, valid_until TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS channels (
  channel_id TEXT PRIMARY KEY, name TEXT NOT NULL, added TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reopened (  -- each entry starts a new round for the channel
  id INTEGER PRIMARY KEY, channel_id TEXT NOT NULL REFERENCES channels, time TEXT NOT NULL,
  reason TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ratings (
  number INTEGER PRIMARY KEY, rater TEXT NOT NULL REFERENCES raters,
  channel_id TEXT NOT NULL REFERENCES channels, round INTEGER NOT NULL, trial INTEGER NOT NULL,
  answers TEXT NOT NULL,           -- JSON, see rating.py
  sha256 TEXT NOT NULL, received TEXT NOT NULL,
  link TEXT NOT NULL,              -- hash chain of its own
  UNIQUE (rater, channel_id, round));
CREATE TABLE IF NOT EXISTS log (
  id INTEGER PRIMARY KEY, time TEXT NOT NULL, event TEXT NOT NULL, station TEXT, details TEXT);
"""
APPEND_ONLY = ("assignments", "deliveries", "screenshots", "findings", "decisions", "seals", "log",
               "channels", "reopened", "ratings")
FORGOTTEN = "(left)"
MIN_FREE_BYTES = 10 * 1024 ** 3  # other services on the same disk need room as well


class Storage:
    def __init__(self, folder, clock=utc_now):
        self.folder, self.clock = Path(folder), clock
        self.folder.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript(SCHEMA)
            for table in APPEND_ONLY:
                for action in ("UPDATE", "DELETE"):
                    db.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_{action.lower()} BEFORE {action} ON {table} "
                               f"BEGIN SELECT RAISE(ABORT, '{table}: entries cannot be changed'); END")

    def now(self):
        return to_text(self.clock())

    @contextmanager
    def connect(self, writing=False):
        """One transaction: everything inside is stored, or nothing at all."""
        db = sqlite3.connect(self.folder / "data.sqlite", timeout=20, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("PRAGMA recursive_triggers=ON")  # otherwise REPLACE gets around the triggers
        db.execute("PRAGMA secure_delete=ON")       # overwrite removed names instead of just freeing them
        try:
            db.execute("BEGIN IMMEDIATE" if writing else "BEGIN")
            yield db
            if db.in_transaction:
                db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    # --- Records ---------------------------------------------------------
    def log(self, db, event, station=None, details=None):
        db.execute("INSERT INTO log (time, event, station, details) VALUES (?, ?, ?, ?)",
                   (self.now(), event, station, details))

    def add_finding(self, db, number, finding, details=""):
        """details may come from outside, so only printable characters are kept."""
        details = "".join(letter if letter.isprintable() else "?" for letter in details)
        db.execute("INSERT INTO findings (number, time, finding, details) VALUES (?, ?, ?, ?)",
                   (number, self.now(), finding, details))

    def forget_station(self, db, station):
        """Remove everything that connects a station with a person. The measurements
        stay under the random station number."""
        db.execute("UPDATE invitations SET name = ? WHERE station = ?", (FORGOTTEN, station))
        db.execute("UPDATE stations SET name = ?, region = NULL, system = NULL, reason = NULL, "
                   "blocked = COALESCE(blocked, ?) WHERE station = ?", (FORGOTTEN, self.now(), station))
        self.log(db, "left", station)

    # --- Files: named after their fingerprint, read-only once written ------
    def has_space(self):
        return shutil.disk_usage(self.folder).free > MIN_FREE_BYTES

    def file_path(self, kind, sha256):
        if kind == "packages":
            return package_path(self.folder, sha256)
        return self.folder / kind / sha256[:2] / f"{sha256}.jpg"

    def store_file(self, kind, sha256, content):
        target = self.file_path(kind, sha256)
        if target.exists():
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        draft = target.with_name(f".{target.name}.{secrets.token_hex(4)}")
        with open(draft, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(draft, 0o440)
        os.replace(draft, target)

    # --- Checking and backing up -------------------------------------------
    def verify(self):
        """Recalculate the whole archive. Returns a list of problems; empty = intact."""
        with self.connect() as db:
            deliveries = db.execute("SELECT * FROM deliveries ORDER BY number").fetchall()
            problems, _ = check_chain(deliveries, db.execute("SELECT * FROM seals"))
            problems += check_ratings(db)[0]
        for row in deliveries:
            path = self.file_path("packages", row["sha256"])
            if not path.exists():
                problems.append(f"Delivery {row['number']}: file is missing")
            elif fingerprint(path.read_bytes()) != row["sha256"]:
                problems.append(f"Delivery {row['number']}: file was changed")
        return problems

    def back_up(self):
        """Complete copy for the backup; the live file might be in use while copying."""
        draft = self.folder / "backup.sqlite.new"
        draft.unlink(missing_ok=True)
        source = sqlite3.connect(self.folder / "data.sqlite", timeout=20)
        source.execute("VACUUM INTO ?", (str(draft),))
        source.close()
        draft.replace(self.folder / "backup.sqlite")
