"""Import from the server, statistics and channel coding."""

import csv
import gzip
from collections import Counter

import numpy as np
import pandas as pd
import pytest
from conftest import TERMS
from pages import package, video_ids
from schieflage.analysis import analyze, coding, import_server
from schieflage.analysis.database import insert, insert_results, open_database, read_json


# --- Import --------------------------------------------------------------------------

@pytest.fixture
def imported(server, tmp_path):
    """Runs an import and returns (added, removed, reasons)."""
    connection = open_database(tmp_path / "analysis")

    def run():
        server.storage.back_up()
        added, removed, reasons = import_server.import_all(connection, server.folder, server.plan, server.time)
        return added, removed, +Counter(reasons)
    run.query = lambda sql: connection.execute(sql).fetchall()
    return run


def test_a_complete_run_arrives_once_it_is_sealed(server, station, imported):
    station.run()
    server.wait(hours=1)
    assert imported() == (0, 0, {"not sealed yet, follows tomorrow": 3})
    server.admin("close-day")
    assert imported() == (3, 0, {})
    assert imported() == (0, 0, {})  # nothing twice
    assert imported.query("SELECT term, status, visible FROM searches ORDER BY term") == [
        (term, "ok", 20) for term in sorted(TERMS)]
    assert imported.query("SELECT video_id FROM results JOIN searches USING (search_id) "
                          "WHERE term = 'Politik' ORDER BY rank") == [(name,) for name in video_ids(0)]
    assert imported.query("SELECT station, region FROM runs") == [(station.number, "Hessen")]


def test_what_is_left_out_and_why(server, station, imported):
    station.run(terms=TERMS[:2])                       # incomplete
    station.run(first_video=1000)                      # second run in the same window
    server.wait(hours=6)
    assignment, measured = station.assignment()["assignment"], server.time
    late = package("Politik", measured, video_ids(2000), assignment)
    odd = package("Rente", measured, video_ids(3000), assignment)
    odd["visibility"]["tiles"] = [[f"other{n:06d}", True, -1] for n in range(20)]
    failed = package("Migration", measured, video_ids(0), assignment, page=None, visibility=None)
    failed["search"].update(status="error", error="Page not reachable")
    station.deliver(odd)
    station.deliver(failed)
    server.wait(minutes=50)
    station.deliver(late)
    server.admin("close-day")

    assert imported() == (1, 0, {"run incomplete": 2, "not planned or not announced": 3, "late": 1,
                                 "suspicious, decision missing": 1})
    assert imported.query("SELECT term, status, error FROM searches") == [("Migration", "error", "Page not reachable")]

    number = str(server.rows("SELECT number FROM deliveries WHERE term = 'Rente' ORDER BY number DESC")[0][0])
    server.admin("decide", number, "yes", "looked at it")
    assert imported()[:2] == (1, 0)
    server.admin("decide", number, "no", "changed my mind")
    assert imported()[:2] == (0, 1)


def test_regions_disappear_when_someone_leaves(server, station, imported):
    station.run()
    server.wait(hours=1)
    server.admin("close-day")
    imported()
    server.admin("forget", station.number)
    imported()
    assert imported.query("SELECT region FROM runs") == [(None,)]


def test_nothing_is_imported_from_an_archive_that_was_changed(server, station, imported):
    station.run()
    server.wait(hours=1)
    server.admin("close-day")
    file = next((server.folder / "packages").rglob("*.json.gz"))
    content = file.read_bytes()
    file.chmod(0o644)
    file.write_bytes(gzip.compress(b"{}"))
    with pytest.raises(SystemExit, match="was changed"):
        imported()
    file.write_bytes(content)
    with server.storage.connect(writing=True) as db:
        db.execute("DROP TRIGGER deliveries_update")
        db.execute("UPDATE deliveries SET received = 'x' WHERE number = 2")
    with pytest.raises(SystemExit, match="hash chain is broken"):
        imported()


# --- Statistics -------------------------------------------------------------------------

def test_rank_weights_and_shares():
    assert analyze.rank_weight(1) == 1 and analyze.rank_weight(3) == 0.5
    data = pd.DataFrame({"run_id": ["r", "r"], "group": ["X", "Y"], "rank": [1, 3]})
    shares, samples = analyze.bootstrap_shares(data, ["X", "Y"], 10, seed=1)
    assert shares == pytest.approx([2 / 3, 1 / 3]) and samples.shape == (10, 2)


def test_holm_correction():
    assert analyze.holm(np.array([0.01, 0.04, 0.03])) == pytest.approx([0.03, 0.06, 0.06])


def test_upload_periods_are_never_added_up():
    columns = ["channel_id", "uploads", "period_start", "period_end"]
    one = pd.DataFrame([("UC1", 10, "2027-03-01", "2027-03-31")], columns=columns)
    two = pd.concat([one, pd.DataFrame([("UC1", 25, "2027-03-01", "2027-04-25")], columns=columns)])
    assert list(analyze.choose_supply_period(one, None).uploads) == [10]
    with pytest.raises(SystemExit, match="--supply-period 2027-03-01 2027-04-25"):
        analyze.choose_supply_period(two, None)
    assert list(analyze.choose_supply_period(two, ["2027-03-01", "2027-04-25"]).uploads) == [25]
    assert analyze.choose_supply_period(one[:0], None).empty


def test_groups_follow_the_coding_scheme():
    scheme = read_json("study/coding_scheme.json")
    coded = {"UC1": {"v1_type": "1", "v2_party": "3", "v3_leaning": ""},
             "UC2": {"v1_type": "4", "v2_party": "", "v3_leaning": "7"},
             "UC3": {"v1_type": "4", "v2_party": "", "v3_leaning": "0"}}
    names = {mode: [analyze.group_of(channel, coded, scheme, mode) for channel in ("UC1", "UC2", "UC3", "UC9", None)]
             for mode in ("formal", "combined")}
    assert names["formal"] == ["SPD", "Kommentar/Aktivismus", "Kommentar/Aktivismus", "Nicht codiert", "Ohne Kanal-ID"]
    assert names["combined"] == ["SPD", "FDP", "Kommentar ohne Präferenz", "Nicht codiert", "Ohne Kanal-ID"]


def test_analysis_from_database_to_table(tmp_path, monkeypatch, capsys):
    """Two channels, one always first and one always second, with the same number of uploads."""
    connection = open_database(tmp_path)
    for run in range(5):
        insert(connection, "runs", {"run_id": f"r{run}", "started_at": "x", "station": "s"})
        search = insert(connection, "searches", {"run_id": f"r{run}", "term": "t", "term_set": "A", "status": "ok",
                                                 "searched_at": f"2027-03-0{run + 1}T12:00:00+01:00"})
        insert_results(connection, search, [
            {"position": rank, "rank": rank, "visible": 1, "item_type": "video", "channel_id": f"UC{rank}"}
            for rank in (1, 2)])
    for channel in ("UC1", "UC2"):
        insert(connection, "uploads", {"channel_id": channel, "period_start": "a", "period_end": "b", "uploads": 5})
    connection.commit()
    (tmp_path / "coding").mkdir()
    coding.write_csv(tmp_path / "coding" / "channels_final.csv", [
        {"channel_id": "UC1", "v1_type": "1", "v2_party": "1"}, {"channel_id": "UC2", "v1_type": "1", "v2_party": "3"}])

    monkeypatch.setattr("sys.argv", ["analyze", "--data", str(tmp_path), "--set", "A", "--repetitions", "50"])
    analyze.main()
    table = {row["group"]: row for row in read_json(tmp_path / "results" / "A_formal_top20.json")["table"]}
    second = 1 / np.log2(3)
    assert table["CDU"]["weighted_share"] == pytest.approx(1 / (1 + second))
    assert table["CDU"]["factor"] == pytest.approx(2 / (1 + second)) and table["CDU"]["supply"] == 0.5
    assert table["SPD"]["share"] == 0.5 and table["SPD"]["channels"] == 1


def test_every_media_orientation_names_its_source(tmp_path):
    orientations = analyze.read_orientations("study/media_orientation.csv")
    assert set(orientations.values()) <= {"links", "linksliberal", "liberal", "konservativ", "rechts"}
    path = tmp_path / "media.csv"
    path.write_text("channel_id,channel_name,orientation,source\nUC1,Blatt,links,\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="Blatt"):
        analyze.read_orientations(path)


# --- Channel coding -----------------------------------------------------------------------

def test_krippendorffs_alpha():
    assert coding.krippendorff_alpha([["1", "1"], ["2", "2"]]) == 1
    # By hand: 4 channels, 1 difference, value "1" five times, "2" three times: 1 - 7 * 2 / 30
    units = [["1", "1"], ["1", "1"], ["2", "2"], ["1", "2"]]
    assert coding.krippendorff_alpha(units) == pytest.approx(1 - 7 * 2 / 30)
    assert coding.krippendorff_alpha([["1"]]) is None


def write_coder(path, codes):
    coding.write_csv(path, [{"channel_id": channel, "channel_name": channel, "v1_type": code}
                            for channel, code in codes.items()])


def test_merging_never_overwrites_what_was_settled_by_hand(tmp_path):
    a, b, final_path = tmp_path / "a.csv", tmp_path / "b.csv", tmp_path / "channels_final.csv"
    write_coder(a, {"UC1": "5", "UC2": "4"})
    write_coder(b, {"UC1": "5", "UC2": "8"})
    coding.merge(a, b, tmp_path)
    final = coding.read_csv(final_path)
    assert set(final) == {"UC1"} and set(coding.read_csv(tmp_path / "conflicts.csv")) == {"UC2"}
    final["UC2"] = dict(final["UC1"], channel_id="UC2", note="settled together")
    coding.write_csv(final_path, final.values())
    coding.merge(a, b, tmp_path)
    assert coding.read_csv(final_path)["UC2"]["note"] == "settled together"
    assert not coding.read_csv(tmp_path / "conflicts.csv")


def test_export_does_not_overwrite_codes(tmp_path):
    write_coder(tmp_path / "todo_A.csv", {"UC1": "5"})
    with pytest.raises(SystemExit, match="already contains codes"):
        coding.export(open_database(tmp_path), tmp_path, "A")


def test_the_list_of_official_channels_has_the_expected_columns():
    with open("study/official_channels.csv", encoding="utf-8", newline="") as handle:
        assert csv.DictReader(handle).fieldnames == ["channel_id", "channel_name", "v1_type", "v2_party", "source"]
