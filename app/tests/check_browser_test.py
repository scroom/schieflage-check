"""Checks what the app left behind in tests/browser_test.sh. Fails with an exception."""

import gzip
import json
import sys
from pathlib import Path
from urllib.request import urlopen

from schieflage.core.page_parser import parse_page
from schieflage.core.ranking import rank_entries

SHORTEST_PAUSE = 5  # seconds; the shortest pause the app accepts from a server


def make_plans(path):
    """A plan for the server, and one with short pauses for runs without a server."""
    plan = json.loads(Path("../study/plan.json").read_text(encoding="utf-8"))
    plan.update(terms={"T": ["Term from the server", "Politik"]}, screenshot_sample=1,
                pause_seconds=[SHORTEST_PAUSE, SHORTEST_PAUSE])
    path.write_text(json.dumps(plan), encoding="utf-8")
    plan.update(terms={"T": ["Politik", "Rente", "Politik aktuell"]}, pause_seconds=[1, 1], retry_pause_seconds=1)
    path.with_name("local_plan.json").write_text(json.dumps(plan), encoding="utf-8")


def ranks_of(folder, search):
    page = json.loads(gzip.decompress((folder / search["page_file"]).read_bytes()))
    measurement = json.loads((folder / search["visibility_file"]).read_text(encoding="utf-8"))
    return [entry["video_id"] for entry in rank_entries(parse_page(page), measurement, 20).entries if entry["rank"]]


def is_light(folder, search):
    """The replica turns dark if the page can see the system's colour scheme."""
    from PIL import Image
    with Image.open(folder / search["screenshot_file"]) as picture:
        return min(picture.convert("RGB").getpixel((5, 300))) > 200


def check(scenario, folder, site):
    measurements = folder / "profile" / "measurements"
    [record] = [json.loads(path.read_text(encoding="utf-8")) for path in (measurements / "runs").glob("*.json")]
    statuses = [search["status"] for search in record["searches"]]
    expected_ranks = json.loads(urlopen(f"{site}/expected").read())

    assert record["outcome"] == ("blocked" if scenario == "captcha" else "complete"), record["outcome"]
    if scenario == "captcha":
        assert statuses == ["ok", "captcha"], statuses  # stops at once, bypasses nothing
    elif scenario == "empty":
        assert set(statuses) == {"few_results"}, statuses
        return
    else:
        assert set(statuses) == {"ok"}, statuses
    good = [search for search in record["searches"] if search["status"] == "ok"]
    for search in good:
        assert ranks_of(measurements, search) == expected_ranks, search["term"]
        assert is_light(measurements, search), "the page saw the dark colours of the system"
        assert search["consent"] == "rejected"
    if scenario == "network":
        assert good[0]["attempts"] == 2
    if scenario == "comparison":
        assert [search["series"] for search in good[:3]] == ["hidden", "visible1", "visible2"]
    if scenario == "server":
        check_server(folder, record)


def check_server(folder, record):
    from schieflage.server.storage import Storage
    storage = Storage(folder / "server")
    assert storage.verify() == []
    with storage.connect() as db:
        deliveries = db.execute("SELECT * FROM deliveries ORDER BY number").fetchall()
        findings = {row["finding"] for row in db.execute("SELECT finding FROM findings")}
        assignment = db.execute("SELECT * FROM assignments").fetchone()
        assert db.execute("SELECT COUNT(*) FROM screenshots").fetchone()[0] == 2
    assert {row["term"] for row in deliveries} == {"Term from the server", "Politik"}
    assert record["assignment"] == assignment["assignment"] and assignment["planned"]
    assert findings == {"wrong_address"}, findings  # the replica is not www.youtube.com
    receipts = (folder / "profile" / "receipts.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["link"] for line in receipts] == [row["link"] for row in deliveries]


if __name__ == "__main__":
    if sys.argv[1] == "make-plan":
        make_plans(Path(sys.argv[2]))
    else:
        check(sys.argv[1], Path(sys.argv[2]), sys.argv[3])
