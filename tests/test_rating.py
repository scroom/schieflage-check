"""Rating channels: from the invitation to the code of a channel."""

import json
import shutil
import sqlite3

import pytest

from pages import CHANNEL, package, video_ids
from schieflage.analysis import coding
from schieflage.analysis.import_server import open_archive
from schieflage.core.rating import Code, code_of, leaning, majority, read_scheme
from schieflage.server import rating

SCHEME = read_scheme()
NONE = {f"criterion-{number}": "0" for number in "1234"}
AFD, FDP = "5", "7"


class Rater:
    """A person with a browser of their own."""

    def __init__(self, server, name="Ben", *options):
        self.server, self.web = server, server.app.test_client()
        self.code = server.admin("invite-rater", name, *options)

    def log_in(self, code=None, consent="1"):
        return self.web.post("/bewerten/anmelden", data={"code": code or self.code, "consent": consent})

    def page(self):
        return self.web.get("/bewerten").get_data(as_text=True)

    def next_channel(self):
        page = self.page()
        return page.split('name="channel" value="')[1].split('"')[0] if 'name="channel"' in page else None

    def rate(self, channel=None, **answers):
        return self.web.post("/bewerten", data={"channel": channel or self.next_channel(), "type": "9",
                                                **{name.replace("_", "-"): value for name, value in answers.items()}})


@pytest.fixture
def raters(server):
    people = [Rater(server, name) for name in ("Ben", "Cem", "Dana")]
    for person in people:
        person.log_in()
    return people


def add_channels(server, *names):
    with server.storage.connect(writing=True) as db:
        for name in names:
            db.execute("INSERT INTO channels VALUES (?, ?, ?)", (name, f"Channel {name}", server.storage.now()))


def stored(server):
    return [(channel, json.loads(answers)) for channel, answers in
            server.rows("SELECT channel_id, answers FROM ratings ORDER BY number")]


def archive_for_analysis(server, tmp_path):
    server.wait(days=1)
    server.admin("close-day")
    folder = tmp_path / "copy"
    folder.mkdir(exist_ok=True)
    shutil.copy(server.folder / "backup.sqlite", folder)
    return open_archive(folder)


# --- Rules --------------------------------------------------------------------------------

@pytest.mark.parametrize("criteria, party", [
    ({"1": AFD}, AFD), ({"2": FDP}, FDP), ({"3": AFD}, "0"), ({"4": AFD}, "0"), ({"3": AFD, "4": AFD}, AFD),
    ({"3": AFD, "4": FDP}, "0"), ({"1": AFD, "2": FDP}, "0"), ({"1": AFD, "3": FDP, "4": FDP}, "0"), ({}, "0"),
])
def test_when_a_channel_counts_as_close_to_a_party(criteria, party):
    assert leaning(criteria) == party


def test_the_majority_decides_and_without_one_a_channel_is_undecided():
    none, afd, fdp, media = Code("4", v3_leaning="0"), Code("4", v3_leaning=AFD), Code("4", v3_leaning=FDP), Code("5")
    assert majority([afd, afd, none], SCHEME) == afd
    assert majority([afd, fdp, none], SCHEME) == Code("4", v3_leaning="98")
    assert majority([afd, none, media], SCHEME) == Code("4", v3_leaning="98")  # one of three is no majority
    assert majority([media, media, afd], SCHEME) == media
    assert majority([media, afd, Code("9")], SCHEME) == Code("98")
    # Party, parliamentary group or politician: it is the same party
    assert majority([Code("1", "3"), Code("2", "3"), Code("5")], SCHEME) == Code("1", "3")


# --- Access -------------------------------------------------------------------------------

def test_only_invited_people_get_in_and_only_with_consent(server):
    ben = Rater(server)
    add_channels(server, "UCa")
    assert "Einladungscode" in ben.page() and ben.rate("UCa").status_code == 303
    assert ben.log_in("AAAA-AAAA-AAAA-AAAA").status_code == 403
    assert ben.log_in(consent="").status_code == 400
    assert not stored(server) and "Einladungscode" in ben.page()
    assert ben.log_in(ben.code.lower().replace("-", " ")).status_code == 303
    assert ben.next_channel() == "UCa"
    ben.web.post("/bewerten/abmelden")
    assert "Einladungscode" in ben.page()
    assert ben.log_in(consent="").status_code == 303  # agreed before
    server.wait(days=31)
    assert "Einladungscode" in ben.page()


def test_neither_code_nor_session_is_stored_readably(server, raters):
    content = "".join(path.read_bytes().decode("latin-1") for path in server.folder.glob("data.sqlite*"))
    cookie = raters[0].web.get_cookie("rating", path="/bewerten")
    assert raters[0].code not in content and cookie.value not in content
    assert cookie.http_only and cookie.same_site == "Strict"


def test_other_websites_cannot_send_a_rating(server, raters):
    add_channels(server, "UCa")
    form = {"channel": "UCa", "type": "9"}
    assert raters[0].web.post("/bewerten", data=form, headers={"Origin": "https://boese.example"}).status_code == 403
    assert not stored(server)
    assert raters[0].web.post("/bewerten", data=form, headers={"Origin": "http://localhost"}).status_code == 303
    assert len(stored(server)) == 1


def test_leaving_removes_the_name_but_not_the_ratings(server, raters):
    add_channels(server, "UCa", "UCb")
    ben = raters[0]
    ben.rate()
    ben.web.post("/bewerten/aufhoeren", data={"sure": "1"})
    assert "Einladungscode" in ben.page() and ben.log_in().status_code == 403
    assert not server.rows("SELECT 1 FROM raters WHERE name = 'Ben'") and len(stored(server)) == 1
    content = "".join(path.read_bytes().decode("latin-1") for path in server.folder.glob("data.sqlite"))
    assert "Ben" not in content


# --- Rating -------------------------------------------------------------------------------

def test_a_channel_leaves_the_list_after_three_ratings(server, raters):
    add_channels(server, "UCa")
    for person in raters:
        assert person.next_channel() == "UCa"
        person.rate()
    late = Rater(server, "Eva")
    late.log_in()
    assert late.next_channel() is None and "Alles bewertet" in late.page()


def test_nobody_can_choose_channels_or_rate_twice(server, raters):
    add_channels(server, "UCa", "UCb", "UCc")
    ben = raters[0]
    first = ben.next_channel()
    assert [ben.next_channel() for _ in range(5)] == [first] * 5
    other = ({"UCa", "UCb", "UCc"} - {first}).pop()
    ben.rate(other)
    assert not stored(server)
    ben.rate(first)
    ben.rate(first)
    assert [channel for channel, _ in stored(server)] == [first]


def test_new_channels_do_not_push_aside_the_one_somebody_is_working_on(server, raters):
    add_channels(server, "UCa")
    server.wait(hours=1)
    add_channels(server, *(f"UC{number}" for number in range(10)))
    assert all(person.next_channel() == "UCa" for person in raters)


def test_nobody_loses_work_when_others_were_faster(server, raters, tmp_path):
    add_channels(server, "UCa")
    late = Rater(server, "Eva")
    late.log_in()
    assert late.next_channel() == "UCa"
    for person in raters:
        person.rate(type="8")
    late.rate("UCa", type="5")
    assert len(stored(server)) == 4
    ratings = coding.read_ratings(archive_for_analysis(server, tmp_path), SCHEME, trial=False)
    assert [answer["type"] for answer in ratings["UCa"]] == ["8"] * 3  # only the first three count


def test_every_claim_needs_evidence(server, raters):
    add_channels(server, "UCa")
    ben = raters[0]
    answer = ben.rate(type="4", **{**NONE, "criterion-1": AFD})
    assert answer.status_code == 400 and "Bitte gib einen Beleg an" in answer.get_data(as_text=True)
    for wrong in ("http://youtube.com/x", "javascript:alert(1)", "https://", "https://[", "video"):
        assert ben.rate(type="4", **{**NONE, "criterion-1": AFD, "evidence-1": wrong}).status_code == 400
    assert ben.rate(type="4").status_code == 400          # criteria not answered
    assert ben.rate(type="1").status_code == 400          # party missing
    assert ben.rate(type="77").status_code == 400
    kept = ben.rate(type="4", note="<b>Meine Notiz</b>", **{**NONE, "criterion-1": AFD}).get_data(as_text=True)
    assert "&lt;b&gt;Meine Notiz&lt;/b&gt;</textarea>" in kept and 'value="5" selected' in kept
    assert not stored(server)
    ben.rate(type="4", **{**NONE, "criterion-1": AFD, "evidence-1": "https://www.youtube.com/watch?v=x"})
    answers = stored(server)[0][1]
    assert code_of(answers, SCHEME) == Code("4", v3_leaning=AFD)
    assert answers["criteria"]["1"]["evidence"].endswith("watch?v=x")


def test_the_page_tells_nothing_about_others_or_the_position(server, raters, station):
    station.run()
    server.admin("channels")
    before = raters[1].page()
    raters[0].rate(type="8")
    assert raters[1].page() == before


def test_a_channel_is_rated_again_by_all_after_an_objection(server, raters, tmp_path):
    add_channels(server, "UCa")
    for person in raters:
        person.rate(type="8")
    server.wait(hours=1)
    server.admin("reopen", "UCa", "objection of 2027-01-05")
    raters[0].rate(type="9")
    server.admin("reopen", "UCa", "another one")
    for person in raters:
        assert person.next_channel() == "UCa"
        person.rate(type="5")
    assert len(stored(server)) == 7
    ratings = coding.read_ratings(archive_for_analysis(server, tmp_path), SCHEME, trial=False)
    assert [answer["type"] for answer in ratings["UCa"]] == ["5"] * 3


def test_a_trial_uses_the_same_channels_for_all_and_never_counts(server, raters, tmp_path):
    add_channels(server, *(f"UC{number}" for number in range(30)))
    alex, ina = Rater(server, "Alex", "--trial"), Rater(server, "Ina", "--trial")
    orders = []
    for person in (alex, ina):
        person.log_in()
        orders.append([])
        while channel := person.next_channel():
            orders[-1].append(channel)
            person.rate()
    assert orders[0] == orders[1] and len(orders[0]) == SCHEME["trial_channels"]
    assert "Probelauf" in alex.page() or "Alles bewertet" in alex.page()
    archive = archive_for_analysis(server, tmp_path)
    assert not coding.read_ratings(archive, SCHEME, trial=False)
    assert len(coding.read_ratings(archive, SCHEME, trial=True)) == 20


# --- Channel list ---------------------------------------------------------------------------

def test_visible_channels_get_on_the_list_by_themselves(server, station):
    station.run()
    server.admin("close-day")
    assert server.rows("SELECT channel_id, name FROM channels") == [(CHANNEL, f"Channel {CHANNEL}")]
    server.admin("close-day")
    assert len(server.rows("SELECT * FROM channels")) == 1


def test_channels_from_published_lists_need_no_rating(server, station, monkeypatch):
    monkeypatch.setattr(rating, "preset_channels", lambda _: {CHANNEL: ("Known", Code("5"))})
    station.run()
    server.admin("channels")
    assert not server.rows("SELECT * FROM channels")


def test_suspicious_deliveries_add_channels_only_after_approval(server, station):
    assignment, measured = station.assignment()["assignment"], server.time
    server.wait(seconds=20)
    receipt = station.deliver(package("Politik", measured, video_ids(1), assignment))[1]
    with server.storage.connect(writing=True) as db:
        server.storage.add_finding(db, receipt["number"], "wrong_time")
    server.admin("channels")
    assert not server.rows("SELECT * FROM channels")
    station.run()  # moves the mark beyond the suspicious one
    server.admin("decide", str(receipt["number"]), "yes", "checked")
    server.admin("channels")
    assert len(server.rows("SELECT * FROM channels")) == 1


def test_only_real_channel_numbers_get_into_links(server, station):
    assignment, measured = station.assignment()["assignment"], server.time
    content = package("Politik", measured, video_ids(1), assignment)
    content["page"] = content["page"].replace(CHANNEL, "UC/../../redirect?q=boese.example")
    server.wait(seconds=20)
    assert station.deliver(content)[0] == 200
    server.admin("channels")
    assert not server.rows("SELECT * FROM channels")


def test_a_double_click_does_not_end_in_an_error(server, raters, monkeypatch):
    add_channels(server, "UCa")
    ben = raters[0]
    states = rating.unrated_channels
    seen = []
    # Both requests read the list before one of them has stored its rating
    monkeypatch.setattr(rating, "unrated_channels", lambda *args: seen or seen.extend(states(*args)) or seen)
    assert [ben.rate("UCa").status_code for _ in range(2)] == [303, 303]
    assert len(stored(server)) == 1


# --- Archive and result -----------------------------------------------------------------------

@pytest.mark.parametrize("statement", [
    "UPDATE ratings SET answers = '{}'", "DELETE FROM ratings", "INSERT OR REPLACE INTO ratings SELECT * FROM ratings",
    "UPDATE channels SET name = 'x'", "DELETE FROM reopened",
])
def test_the_database_refuses_to_change_ratings(server, raters, statement):
    add_channels(server, "UCa")
    raters[0].rate()
    server.admin("reopen", "UCa", "x")
    with pytest.raises(sqlite3.IntegrityError, match="cannot be changed"), server.storage.connect(writing=True) as db:
        db.execute(statement)


def test_changed_or_removed_ratings_are_revealed(server, raters, tmp_path):
    add_channels(server, "UCa")
    for person in raters:
        person.rate()
    archive_for_analysis(server, tmp_path)
    assert server.storage.verify() == []

    def tamper(statement):
        raw = sqlite3.connect(server.folder / "data.sqlite")
        raw.execute("DROP TRIGGER IF EXISTS ratings_update")
        raw.execute("DROP TRIGGER IF EXISTS ratings_delete")
        raw.execute(statement)
        raw.commit()
        raw.close()
        return " ".join(server.storage.verify())

    assert "answers were changed" in tamper(
        "UPDATE ratings SET answers = replace(answers, '\"9\"', '\"5\"') WHERE number = 1")
    assert "seal" in tamper("DELETE FROM ratings WHERE number = 3")
    archive_for_analysis(server, tmp_path)
    with pytest.raises(SystemExit, match="STOPPED"):
        coding.read_ratings(archive_for_analysis(server, tmp_path), SCHEME, trial=False)


def test_from_ratings_to_the_final_list(server, raters, tmp_path, monkeypatch, capsys):
    add_channels(server, "UCa", "UCb")
    claim = {**NONE, "criterion-2": AFD, "evidence-2": "https://example.org"}
    for person, answers in zip(raters, (claim, claim, NONE)):
        while channel := person.next_channel():
            person.rate(**({"type": "4", **answers} if channel == "UCa" else {"type": "7"}))
    archive_for_analysis(server, tmp_path).close()
    (tmp_path / "server").mkdir()
    shutil.copy(server.folder / "backup.sqlite", tmp_path / "server")
    monkeypatch.setattr("sys.argv", ["coding", "--data", str(tmp_path)])
    capsys.readouterr()
    coding.main()
    printed = capsys.readouterr().out
    final = coding.read_csv(tmp_path / "coding" / "channels_final.csv")
    assert (final["UCa"]["v1_type"], final["UCa"]["v3_leaning"]) == ("4", AFD) and final["UCb"]["v1_type"] == "7"
    assert "v1_type      alpha = 1.000  (2 channels)" in printed and "Channel UCa" in printed
    assert "Ben" not in "".join(final["UCa"].values()) + printed
