"""Tests für Auswertung, Zusammenführen, Codierung, Bericht und Server-Import.

    python tests/test_tools.py        (oder: python -m pytest tests)

Alle Daten sind erfunden und liegen in einem temporären Ordner.
"""

import csv
import gzip
import hashlib
import io
import json
import os
import sqlite3
import sys
import tempfile
from argparse import Namespace
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(HERE), str(HERE / "tests")]

import pandas as pd  # noqa: E402
import yaml  # noqa: E402

import analyze  # noqa: E402
import coding  # noqa: E402
import db  # noqa: E402
import health  # noqa: E402
import import_server  # noqa: E402
import merge  # noqa: E402
from test_parse import FIXTURE  # noqa: E402

NOW = "2026-12-26T12:00:00+01:00"


def quiet(function, *arguments):
    """Funktion ausführen; gibt (Rückgabe, Ausgabe) zurück. SystemExit wird zur Rückgabe."""
    output = io.StringIO()
    with redirect_stdout(output):
        try:
            value = function(*arguments)
        except SystemExit as stop:
            value = stop.code
    return value, output.getvalue()


def new_folder():
    return Path(tempfile.mkdtemp(prefix="yt-audit-test-"))


def add_search(connection, run_id, term):
    cursor = connection.execute("INSERT INTO searches (run_id, term, term_set, searched_at, status) "
                                "VALUES (?, ?, 'A', ?, 'ok')", (run_id, term, NOW))
    db.insert_results(connection, cursor.lastrowid, [
        {"position": 1, "rank": 1, "visible": 1, "item_type": "video", "video_id": "v", "channel_id": "UC1"}])
    connection.commit()


# --- Auswertung -----------------------------------------------------------

def uploads(*rows):
    return pd.DataFrame(rows, columns=["channel_id", "n_uploads", "period_start", "period_end"])


def test_upload_periods_are_never_added():
    one = uploads(("UC1", 10, "2026-11-01", "2026-11-30"))
    assert analyze.choose_supply_period(one, None).n_uploads.sum() == 10
    two = uploads(("UC1", 10, "2026-11-01", "2026-11-30"), ("UC1", 25, "2026-11-01", "2026-12-31"))
    try:
        analyze.choose_supply_period(two, None)
        raise AssertionError("mehrere Zeiträume müssen eine Auswahl verlangen")
    except SystemExit as stop:
        assert "--supply-period 2026-11-01 2026-12-31" in str(stop)
    chosen = analyze.choose_supply_period(two, ["2026-11-01", "2026-12-31"])
    assert list(chosen.n_uploads) == [25]


def test_shares_weights_and_correction():
    assert abs(analyze.rank_weight(1) - 1) < 1e-12 and abs(analyze.rank_weight(3) - 0.5) < 1e-12
    data = pd.DataFrame({"run_id": ["r", "r"], "group": ["X", "Y"], "rank": [1, 3]})
    point, samples = analyze.bootstrap_shares(data, ["X", "Y"], 10, 1)
    assert abs(point[0] - 2 / 3) < 1e-12 and samples.shape == (10, 2)
    assert [round(p, 3) for p in analyze.holm(pd.Series([0.01, 0.04, 0.03]).to_numpy())] == [0.03, 0.06, 0.06]


# --- Codierung ------------------------------------------------------------

def test_krippendorff_alpha():
    assert coding.krippendorff_alpha_nominal([["1", "1"], ["2", "2"]]) == 1
    # Von Hand: 4 Einheiten, 1 Abweichung, Werte 1:5 und 2:3 -> 1 - 7*2/30
    units = [["1", "1"], ["1", "1"], ["2", "2"], ["1", "2"]]
    assert abs(coding.krippendorff_alpha_nominal(units) - (1 - 7 * 2 / 30)) < 1e-12


def write_coder(path, codes):
    rows = [{"channel_id": cid, "channel_name": cid, "v1_typ": code} for cid, code in codes.items()]
    coding.write_csv(path, rows, coding.FIELDS)


def test_merge_keeps_decisions_made_by_hand():
    folder = new_folder()
    a, b = folder / "a.csv", folder / "b.csv"
    write_coder(a, {"UC1": "5", "UC2": "4"})
    write_coder(b, {"UC1": "5", "UC2": "8"})
    quiet(coding.command_merge, a, b, folder)
    final = coding.read_csv(folder / "channels_final.csv")
    assert set(final) == {"UC1"} and set(coding.read_csv(folder / "konflikte.csv")) == {"UC2"}
    final["UC2"] = dict(final["UC1"], channel_id="UC2", v1_typ="4", notiz="im Gespräch geklärt")
    coding.write_csv(folder / "channels_final.csv", final.values(), coding.FIELDS)
    quiet(coding.command_merge, a, b, folder)
    assert coding.read_csv(folder / "channels_final.csv")["UC2"]["notiz"] == "im Gespräch geklärt"
    assert not coding.read_csv(folder / "konflikte.csv")


def test_export_does_not_overwrite_codings():
    folder = new_folder()
    before = os.getcwd()
    os.chdir(folder)
    try:
        (folder / "codebook").mkdir()
        settings = {"database": str(folder / "a.sqlite")}
        write_coder("codebook/todo_A.csv", {"UC1": "5"})
        message, _ = quiet(coding.command_export, settings, "A")
        assert "enthält schon Codierungen" in message
        assert coding.read_csv("codebook/todo_A.csv")["UC1"]["v1_typ"] == "5"
    finally:
        os.chdir(before)


# --- Zusammenführen und Bericht -------------------------------------------

def test_merge_completes_a_run_that_was_still_going():
    folder = new_folder()
    source = db.connect(folder / "vps.sqlite")
    source.execute("INSERT INTO runs (run_id, started_at, location) VALUES ('r1', ?, 'vps')", (NOW,))
    add_search(source, "r1", "eins")
    target = db.connect(folder / "alle.sqlite")
    quiet(merge.merge_one, target, folder / "vps.sqlite")
    add_search(source, "r1", "zwei")
    for _ in range(2):  # der zweite Durchgang darf nichts verdoppeln
        quiet(merge.merge_one, target, folder / "vps.sqlite")
    assert [row[0] for row in target.execute("SELECT term FROM searches ORDER BY term")] == ["eins", "zwei"]
    assert target.execute("SELECT COUNT(*) FROM results").fetchone()[0] == 2


def test_health_reports_run_without_searches():
    folder = new_folder()
    connection = db.connect(folder / "h.sqlite")
    connection.execute("INSERT INTO runs (run_id, started_at, location) VALUES ('r1', '2999-01-01', 'home')")
    connection.commit()
    (folder / "config.yaml").write_text(yaml.safe_dump(
        {"database": str(folder / "h.sqlite"), "locations": ["home"]}), encoding="utf-8")
    before, sys.argv = sys.argv, ["health.py", "--config", str(folder / "config.yaml")]
    try:
        code, output = quiet(health.main)
    finally:
        sys.argv = before
    assert code == 1 and "KEINE Suchen" in output


# --- Import vom Server ----------------------------------------------------

SERVER_CODE = next((path for path in (HERE / "server", HERE.parent / "server")
                    if (path / "schieflage" / "datenbank.py").exists()), None)
VISIBILITY = {"tiles": [["v1", True, -1], ["v2", True, -1], ["t1", False, 2]], "shelves": []}


class FakeServer:
    """Datenordner des Servers mit dessen eigenem Schema, ohne laufenden Dienst."""

    def __init__(self):
        sys.path.insert(0, str(SERVER_CODE))
        from schieflage import datenbank
        self.code, self.folder = datenbank, new_folder()
        self.store = datenbank.Speicher(self.folder)
        with self.store.verbindung(schreiben=True) as db_:
            db_.execute("INSERT INTO stationen (station, name, schluessel, region, angemeldet) "
                        "VALUES ('station-1', 'Anna', 'k', 'Hessen', 'x')")

    def order(self, order_id, hour, terms, planned=1):
        with self.store.verbindung(schreiben=True) as db_:
            db_.execute("INSERT INTO auftraege VALUES (?, 'station-1', 'messung', ?, ?, 'f', ?, 'p1', ?, ?)",
                        (order_id, f"2026-12-01T{hour:02}:00:00Z", f"2026-12-01T{hour:02}:45:00Z", planned,
                         json.dumps(terms), len(terms)))

    def deliver(self, order_id, term, *findings, status="ok"):
        page = json.dumps(FIXTURE) if status == "ok" else None
        package = {"suche": {"begriff": term, "status": status, "cookies": "rejected", "versuche": 1,
                             "url": "u", "fehler": None}, "seitendaten": page, "messversion": "m1",
                   "sichtbarkeit": VISIBILITY if page else None, "appversion": "0.3.0", "nummer": order_id}
        content = gzip.compress(json.dumps(package).encode(), mtime=0)
        sha256 = hashlib.sha256(content).hexdigest()
        self.store.ablegen("pakete", sha256, content)
        with self.store.verbindung(schreiben=True) as db_:
            last = db_.execute("SELECT nr, kette FROM lieferungen ORDER BY nr DESC LIMIT 1").fetchone()
            nr, previous = (last["nr"] + 1, last["kette"]) if last else (1, self.code.ANFANG)
            received = "2026-12-01T12:00:00Z"
            link = self.code.kettenglied(previous, nr, "station-1", order_id, sha256, received)
            db_.execute("INSERT INTO lieferungen VALUES (?, 'station-1', ?, 'T', ?, '-', ?, ?, ?, ?, 's', 's', "
                        "NULL, NULL, 0, ?)", (nr, order_id, term, NOW, received, status, sha256, link))
            for finding in findings:
                db_.execute("INSERT INTO befunde (nr, zeit, befund) VALUES (?, 'x', ?)", (nr, finding))
        return nr

    def seal(self, day="2026-12-01"):
        with self.store.verbindung(schreiben=True) as db_:
            row = db_.execute("SELECT nr, kette FROM lieferungen ORDER BY nr DESC LIMIT 1").fetchone()
            db_.execute("INSERT INTO siegel VALUES (?, ?, ?, 'x', 's')", (day, row["nr"], row["kette"]))

    def execute(self, statement, *values):
        with self.store.verbindung(schreiben=True) as db_:
            db_.execute(statement, values)


def run_import(fake, connection):
    settings = {"raw_dir": str(fake.folder / "raw"), "top_n": 20, "min_results_ok": 2}
    server = import_server.open_server(fake.folder)
    try:
        return quiet(import_server.import_all, connection, server, fake.folder, settings)[0]
    finally:
        server.close()


def test_import_applies_the_rules():
    if SERVER_CODE is None:
        return print("übersprungen: Server-Quelltext nicht gefunden")
    fake = FakeServer()
    fake.order("a", 1, ["eins", "zwei"])
    fake.deliver("a", "eins")
    fake.deliver("a", "zwei", status="error")
    fake.order("b", 7, ["eins", "zwei"])         # unvollständig: "zwei" fehlt
    fake.deliver("b", "eins")
    fake.order("c", 8, ["eins"], planned=0)      # zweite Messung im selben Fenster
    fake.deliver("c", "eins", "ausser_plan")
    fake.order("d", 13, ["eins", "zwei"])
    fake.deliver("d", "eins", "verspaetet")
    odd = fake.deliver("d", "zwei", "weicht_stark_ab")
    connection = db.connect(fake.folder / "auswertung.sqlite")

    added, _, reasons = run_import(fake, connection)
    assert added == 0 and reasons["noch nicht versiegelt, kommt morgen"] == 5
    fake.seal()
    added, _, reasons = run_import(fake, connection)
    assert added == 2
    assert {k: v for k, v in reasons.items() if v} == {
        "außer Plan oder ohne Anmeldung": 1, "Lauf unvollständig": 1, "verspätet": 1,
        "auffällig, Entscheidung fehlt": 1}
    rows = connection.execute("SELECT term, status, n_results FROM searches ORDER BY term").fetchall()
    assert rows == [("eins", "ok", 3), ("zwei", "error", 0)]
    assert [row[0] for row in connection.execute(
        "SELECT video_id FROM results WHERE rank IS NOT NULL AND video_id IS NOT NULL ORDER BY rank")] == ["v1", "v2"]
    assert run_import(fake, connection)[0] == 0  # nichts doppelt

    # Entscheidung für, dann gegen die auffällige Lieferung
    fake.execute("INSERT INTO entscheidungen (nr, zeit, verwenden, grund) VALUES (?, 'x', 1, 'geprüft')", odd)
    assert run_import(fake, connection)[0] == 1
    fake.execute("INSERT INTO entscheidungen (nr, zeit, verwenden, grund) VALUES (?, 'x', 0, 'doch nicht')", odd)
    added, removed, _ = run_import(fake, connection)
    assert (added, removed) == (0, 1)

    # Abmeldung wirkt auch auf die Auswertung
    fake.execute("UPDATE stationen SET region = NULL")
    run_import(fake, connection)
    assert connection.execute("SELECT DISTINCT region FROM runs").fetchall() == [(None,)]


def test_import_stops_when_something_was_changed():
    if SERVER_CODE is None:
        return print("übersprungen: Server-Quelltext nicht gefunden")
    fake = FakeServer()
    fake.order("a", 1, ["eins"])
    fake.deliver("a", "eins")
    fake.seal()
    package = next((fake.folder / "pakete").rglob("*.json.gz"))
    original = package.read_bytes()
    package.chmod(0o644)
    package.write_bytes(original + b"x")
    connection = db.connect(fake.folder / "auswertung.sqlite")
    assert "wurde verändert" in str(run_import(fake, connection))
    package.write_bytes(original)
    raw = sqlite3.connect(fake.folder / "daten.sqlite")
    raw.execute("DROP TRIGGER lieferungen_update")
    raw.execute("UPDATE lieferungen SET station = 'station-2'")
    raw.commit()
    assert "Hashkette stimmt ab Lieferung 1 nicht" in str(run_import(fake, connection))


def test_copies_of_the_measuring_core_are_identical():
    # Diese Dateien liegen auch bei Server und App. Wer eine ändert, muss alle ändern.
    app = next((path for path in (HERE / "app" / "quelltext", HERE.parent / "app")
                if (path / "src" / "visibility.js").exists()), None)
    pairs = [(HERE / "visibility.js", app and app / "src" / "visibility.js")]
    pairs += [(HERE / name, SERVER_CODE and SERVER_CODE / "schieflage" / name)
              for name in ("parse_yt.py", "ranking.py")]
    for original, copy in pairs:
        if copy:
            assert original.read_bytes() == copy.read_bytes(), f"{copy} weicht von {original.name} ab"


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_") and callable(test):
            test()
            print(f"ok  {name}")
