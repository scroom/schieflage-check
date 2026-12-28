"""The intake server, including attempts to cheat."""

import gzip
import json
import os
import random
import sqlite3
from datetime import timedelta

import pytest
from conftest import TERMS, Station
from pages import pack, package, video_ids
from schieflage.core.chain import fingerprint
from schieflage.server.checks import FORMAL
from schieflage.server.signing import is_valid
from schieflage.website.build import archive_state


def answer(status, reason):
    return status, {"error": reason}


# --- Joining ------------------------------------------------------------------

def test_an_invitation_works_once(server):
    code, first, second = server.admin("invite", "Anna"), Station(server, join=False), Station(server, join=False)
    assert first.join("ABCD-EFGH-2345-2345") == answer(403, "wrong_code")
    status, joined = first.join(code.lower())
    assert status == 200 and joined["station"].startswith("station-")
    assert first.join(code)[1]["station"] == joined["station"]  # the first answer got lost
    assert second.join(code) == answer(403, "wrong_code")
    assert second.join(server.admin("invite", "Ben"), consent="") == answer(400, "consent_missing")
    assert second.join(server.admin("invite", "Ben"), region="Atlantis") == answer(400, "unknown_region")


def test_wrong_codes_neither_lock_others_out_nor_fill_the_database(server):
    before = server.rows("SELECT COUNT(*) FROM log")
    assert {Station(server, join=False).join("AAAA-AAAA-AAAA-AAAA")[0] for _ in range(40)} == {403}
    assert server.rows("SELECT COUNT(*) FROM log") == before
    assert Station(server, join=False).join(server.admin("invite", "Anna"))[0] == 200


def test_invitations_expire(server):
    code = server.admin("invite", "Anna")
    server.wait(days=31)
    assert Station(server, join=False).join(code) == answer(403, "wrong_code")


# --- Honest measurements ----------------------------------------------------------

def test_an_honest_run_is_accepted_without_findings(server, station):
    receipts = station.run()
    assert [receipt["number"] for receipt in receipts] == [1, 2, 3]
    assert server.rows("SELECT * FROM findings") == []
    assert server.storage.verify() == []


def test_the_receipt_is_signed_by_the_server(server, station):
    receipt = station.run()[0]
    server_key = server.web.get("/seals.json").get_json()["server_key"]
    message = "|".join(str(receipt[name]) for name in ("number", "link", "received", "sha256"))
    assert is_valid(server_key, receipt["signature"], message)


def test_only_the_first_measurement_in_a_window_is_planned(server, station):
    assert station.assignment("comparison")["planned"] is False
    assert station.assignment()["planned"] is True
    assert station.assignment()["planned"] is False
    server.wait(hours=6)
    assert station.assignment()["planned"] is True


def test_the_same_package_twice_gives_the_same_receipt(server, station):
    content = package("Politik", server.time, video_ids(0), station.assignment()["assignment"])
    assert station.deliver(content) == station.deliver(content)


def test_a_wrong_clock_is_answered_with_the_right_time(station):
    status, reply = station.request("/api/v1/assignment", {"kind": "measurement"}, clock_error=-3600)
    assert status == 401 and reply["server_time"] == "2026-12-26T15:26:00Z"


def test_screenshots_are_checked_against_the_fingerprint_given_before(server, station):
    server.save_plan(screenshot_sample=1)
    content = package("Politik", server.time, video_ids(0), screenshot_sha256=fingerprint(b"picture"))
    number = station.deliver(content)[1]["number"]
    assert station.request(f"/api/v1/screenshot/{number}", b"another") == answer(400, "different_screenshot")
    assert "different_screenshot" in server.findings(number)
    assert station.request(f"/api/v1/screenshot/{number}", b"picture")[0] == 200
    assert Station(server).request(f"/api/v1/screenshot/{number}", b"picture") == answer(404, "not_wanted")


# --- Attempts to cheat ---------------------------------------------------------------

def test_changed_on_the_way_or_signed_by_somebody_else(server, station):
    content, stranger = pack(package("Politik", server.time, video_ids(0))), Station(server)
    other = pack(package("Politik", server.time, video_ids(50)))
    assert station.deliver(content, sent_instead=other) == answer(401, "wrong_signature")
    assert station.deliver(content, key=stranger.key) == answer(401, "wrong_signature")


def test_a_second_version_of_the_same_search_is_refused(server, station):
    assignment = station.assignment()["assignment"]
    assert station.deliver(package("Politik", server.time, video_ids(0), assignment))[0] == 200
    assert station.deliver(package("Politik", server.time, video_ids(50), assignment)) == answer(409, "already_delivered")


@pytest.mark.parametrize("changes, reason", [
    ({"series": "visible1"}, "not_part_of_assignment"),
    ({"assignment": "f" * 32}, "unknown_assignment"),
    ({"assignment": ""}, "unreadable_package"),
    ({"format": 1}, "unreadable_package"),
    ({"visibility": {"tiles": [[1, 2, 3]]}}, "unreadable_package"),
    ({"page": None}, "unreadable_package"),
])
def test_packages_that_do_not_fit_are_refused(server, station, changes, reason):
    content = package("Politik", server.time, video_ids(0), station.assignment()["assignment"])
    assert station.deliver({**content, **changes}) == answer(400, reason)


def test_a_term_that_was_not_assigned_is_refused(server, station):
    content = package("Something else", server.time, video_ids(0), station.assignment()["assignment"])
    assert station.deliver(content) == answer(400, "not_part_of_assignment")


def test_somebody_elses_assignment_is_refused(server, station):
    content = package("Politik", server.time, video_ids(0), station.assignment()["assignment"])
    assert Station(server).deliver(content) == answer(400, "unknown_assignment")


def swap_tiles(content):
    content["visibility"]["tiles"] = [[f"other{n:06d}", True, -1] for n in range(20)]


def swap_page(content):
    content["page"] = package("Rente", content["when"], video_ids(0))["page"]


def old_page(content):
    content["page"] = package("Politik", content["when"] - timedelta(hours=3), video_ids(0))["page"]


def set_search(**changes):
    return lambda content: content["search"].update(changes)


@pytest.mark.parametrize("finding, change", [
    ("foreign_tiles", swap_tiles),
    ("wrong_term", swap_page),
    ("wrong_session", old_page),
    ("wrong_time", set_search(time="2026-12-26T12:00:00+01:00")),
    ("wrong_time", set_search(time="2026-12-27T12:00:00+01:00")),
    ("no_time", set_search(time="2026-12-26T16:26:00")),
    ("wrong_address", set_search(url="https://example.org/results?search_query=Politik")),
    ("too_few_results", lambda content: content["visibility"].update(tiles=[["video000000", True, -1]])),
    ("unknown_version", lambda content: content.update(measurement_version="own build")),
    ("no_session", lambda content: content.update(page="{}")),
    ("unreadable", lambda content: content.update(page="[1, 2")),
])
def test_contradictions_are_noted(server, station, finding, change):
    content = package("Politik", server.time, video_ids(0), station.assignment()["assignment"])
    content["when"] = server.time
    change(content)
    del content["when"]
    status, receipt = station.deliver(content)
    assert status == 200 and finding in server.findings(receipt["number"])


def test_late_and_reused_pages_are_noted(server, station):
    content = package("Politik", server.time, video_ids(0), station.assignment()["assignment"])
    server.wait(minutes=50)
    assert server.findings(station.deliver(content)[1]["number"]) == {"late"}
    copy = Station(server).deliver({**content, "assignment": None})[1]
    assert server.findings(copy["number"]) == {"no_assignment", "session_reused"}


def test_nonsense_never_crashes_the_server(station):
    for body in (b"", b"null", b"[]", b"\x1f\x8bnonsense", gzip.compress(b"[]"), gzip.compress(b"0" * 60_000_000),
                 gzip.compress(b'{"search":' + b"[" * 200_000)):
        assert station.deliver(body) == answer(400, "unreadable_package")
        assert station.request("/api/v1/assignment", body) == answer(400, "unknown_kind")


def test_randomly_damaged_packages_never_crash_the_server(server, station):
    random.seed(1)
    original = json.dumps(package("Politik", server.time, video_ids(0)))

    def damage(node):
        key = random.choice(list(node) if isinstance(node, dict) else range(len(node)))
        if isinstance(node[key], (dict, list)) and node[key] and random.random() < 0.7:
            damage(node[key])
        else:
            node[key] = random.choice([None, "", [], {}, 7, -1, True, [[None, 1]], "x" * 300])

    for _ in range(300):
        content = json.loads(original)
        damage(content)
        server.wait(minutes=10)
        assert station.deliver(content)[0] in (200, 400)
    assert server.storage.verify() == []


def test_limits_per_day(station):
    assert [station.request("/api/v1/assignment", {"kind": "measurement"})[0] for _ in range(21)] == [200] * 20 + [429]


# --- Comparing stations -----------------------------------------------------------------

def test_only_the_station_that_is_out_of_line_is_noted(server):
    stations = [Station(server) for _ in range(4)]
    for position, station in enumerate(stations):
        station.run(first_video=5000 if position == 3 else position * 3)  # honest ones share most results
        server.wait(minutes=-1)
    server.admin("close-day")
    server.admin("close-day")  # the second time must not note anything twice
    noted = server.rows("SELECT d.station, d.term FROM findings f JOIN deliveries d USING (number) "
                        "WHERE finding = 'out_of_line'")
    assert sorted(noted) == sorted((stations[3].number, term) for term in TERMS)


def test_announced_runs_that_are_not_delivered_are_noticed(server, capsys):
    silent, honest = Station(server, "Silent"), Station(server, "Honest")
    for day in range(6):
        silent.assignment()
        honest.run(first_video=1000 * day)
        server.wait(days=1)
    server.wait(days=1)
    server.admin("close-day")
    output = capsys.readouterr().out
    assert f"{silent.number}, 6 of 6 announced runs are incomplete" in output
    assert honest.number not in output


# --- Administration --------------------------------------------------------------------------

def test_blocking_and_unblocking(server, station):
    server.admin("block", station.number, "reason")
    assert station.request("/api/v1/assignment", {"kind": "measurement"}) == answer(403, "blocked")
    server.admin("unblock", station.number)
    assert station.request("/api/v1/assignment", {"kind": "measurement"})[0] == 200


@pytest.mark.parametrize("by_admin", [True, False])
def test_leaving_removes_the_name_and_keeps_the_measurements(server, by_admin):
    station = Station(server, "Anna Example")
    station.run()
    if by_admin:
        server.admin("forget", station.number)
    else:
        assert station.request("/api/v1/leave", {}) == (200, {"left": True})
    assert server.rows("SELECT name, region FROM stations") == [("(left)", None)]
    assert len(server.rows("SELECT * FROM deliveries")) == 3 and server.storage.verify() == []
    assert station.request("/api/v1/assignment", {"kind": "measurement"}) == answer(403, "blocked")
    connection = sqlite3.connect(server.folder / "data.sqlite")
    connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    connection.close()
    server.storage.back_up()
    for name in ("data.sqlite", "backup.sqlite"):
        assert b"Anna Example" not in (server.folder / name).read_bytes()


def test_suspicious_deliveries_wait_for_a_decision(server, station, capsys):
    content = package("Politik", server.time, video_ids(0))
    swap_tiles(content)
    station.deliver(content)
    capsys.readouterr()
    server.admin("open")
    assert "foreign_tiles" in capsys.readouterr().out
    server.admin("decide", "1", "no", "tiles made up")
    capsys.readouterr()
    server.admin("open")
    assert capsys.readouterr().out == ""


def test_quiet_stations_are_reported(server, capsys):
    normal, permanent = Station(server, "Anna"), Station(server, "Permanent: VPS")
    capsys.readouterr()

    def reported():
        server.admin("watch")
        output = capsys.readouterr().out
        return normal.number in output, permanent.number in output

    assert reported() == (False, False)
    server.wait(hours=13)
    assert reported() == (False, True)
    server.wait(days=3)
    assert reported() == (True, True)


# --- Archive ------------------------------------------------------------------------------------

@pytest.mark.parametrize("statement", [
    "UPDATE deliveries SET term = 'x'", "DELETE FROM deliveries", "DELETE FROM findings", "UPDATE seals SET link = 'x'",
    "INSERT OR REPLACE INTO seals SELECT * FROM seals",
])
def test_the_database_refuses_changes(server, station, statement):
    server.save_plan(measurement_versions=[])  # causes a finding
    station.run()
    server.admin("close-day")
    with pytest.raises(sqlite3.IntegrityError, match="cannot be changed"), server.storage.connect(writing=True) as db:
        db.execute(statement)


def test_changes_that_get_around_the_database_are_revealed(server, station):
    station.run()
    server.admin("close-day")
    assert server.storage.verify() == []
    file = next((server.folder / "packages").rglob("*.json.gz"))
    original = file.read_bytes()
    file.chmod(0o644)
    file.write_bytes(original + b"x")
    assert any("file was changed" in problem for problem in server.storage.verify())
    file.write_bytes(original)

    raw = sqlite3.connect(server.folder / "data.sqlite")
    raw.execute("DROP TRIGGER deliveries_delete")
    raw.execute("DELETE FROM deliveries WHERE number = 3")
    raw.commit()
    assert any("seal" in problem for problem in server.storage.verify())


def test_status_page(server, station):
    station.run()
    server.admin("close-day")
    assert b"Searches in total" in server.web.get("/").data
    assert len(server.web.get("/seals.json").get_json()["seals"]) == 1


# --- Manipulated stations with a valid invitation --------------------------------------

def tampered(station, change, term="Politik"):
    """A package whose page was changed by hand. Returns the number of the delivery."""
    server, assignment = station.server, station.assignment()["assignment"]
    content = package(term, server.time, video_ids(500), assignment)
    server.wait(seconds=20)
    page = json.loads(content["page"])
    change(content, page)
    content["page"] = json.dumps(page)
    status, receipt = station.deliver(content)
    assert status == 200
    return receipt["number"]


def first_video(page):
    results = page["contents"]["twoColumnSearchResultsRenderer"]["primaryContents"]["sectionListRenderer"]
    return results["contents"][0]["itemSectionRenderer"]["contents"][0]["videoRenderer"]


@pytest.mark.parametrize("change", [
    lambda content, page: page.update(contents=5),
    lambda content, page: first_video(page)["ownerText"]["runs"][0].update(text={"x": 1}),
    lambda content, page: first_video(page).update(title=7),
    lambda content, page: content["visibility"].update(tiles=[[f"x{number}", True, -1] for number in range(1001)]),
    lambda content, page: content["search"].update(time="0001-01-01T00:00:00+14:00"),
], ids=["no page", "channel name", "title", "too many tiles", "absurd time"])
def test_a_manipulated_package_stops_neither_the_night_nor_the_website(server, station, change):
    station.run()
    honest = archive_state(server.storage, server.plan)
    server.wait(hours=6)
    number = tampered(station, change)
    assert server.findings(number) - FORMAL
    assert archive_state(server.storage, server.plan)["terms"] == honest["terms"]
    server.wait(days=1)
    server.admin("close-day")
    assert server.rows("SELECT last_number FROM seals") == [(number,)]


def test_the_day_is_sealed_and_backed_up_even_if_the_comparison_fails(server, station, monkeypatch):
    station.run()
    server.wait(days=1)
    monkeypatch.setattr("schieflage.server.admin.compare_stations", lambda *_: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        server.admin("close-day")
    assert server.rows("SELECT last_number FROM seals") == [(3,)] and (server.folder / "backup.sqlite").exists()


def test_refused_packages_leave_no_files(server, station):
    assignment = station.assignment()["assignment"]
    answers = [station.deliver(package("Politik", server.time, video_ids(first), assignment))[0]
               for first in range(5)]
    assert answers == [200, 409, 409, 409, 409]
    assert len(list((server.folder / "packages").rglob("*.gz"))) == 1


def test_a_full_disk_stops_deliveries_and_is_reported(server, station, monkeypatch, capsys):
    monkeypatch.setattr("schieflage.server.storage.MIN_FREE_BYTES", 10 ** 18)
    content = package("Politik", server.time, video_ids(1))
    assert station.deliver(content) == answer(503, "no_space")  # the app tries again later
    assert not list(server.folder.rglob("*.gz"))
    server.admin("watch")
    assert "disk is almost full" in capsys.readouterr().out
    monkeypatch.undo()
    assert station.deliver(content)[0] == 200


def test_nothing_that_controls_a_terminal_gets_into_the_archive(server, station, capsys):
    assert station.deliver(package("\x1b]0;x\x07", server.time, video_ids(1)))[0] == 400
    station.deliver(package("Politik", server.time, video_ids(1), measurement_version="\x1b[2Jv9"))
    capsys.readouterr()
    server.admin("findings")
    assert "?[2Jv9" in capsys.readouterr().out


def test_a_missing_backup_is_reported(server, monkeypatch, capsys):
    server.admin("close-day")
    capsys.readouterr()
    server.admin("watch")
    assert "backup" not in capsys.readouterr().out
    os.utime(server.folder / "backup.sqlite", (0, 0))
    os.utime(server.folder / "server.key", (0, 0))
    server.admin("watch")
    assert "backup are missing" in capsys.readouterr().out
