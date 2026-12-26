"""The public website: what it shows, and what it must never show."""

import json
import re

import pytest

from schieflage.website.build import PAGES, build

CONTACT = {"name": "Anna <b>Test</b>", "street": "Weg 1", "city": "12345 Ort", "email": "a@example.org", "hosting": "Hoster"}


@pytest.fixture
def site(server, tmp_path):
    contact = tmp_path / "contact.json"
    contact.write_text(json.dumps(CONTACT), encoding="utf-8")

    def make():
        target = build(server.storage, server.plan, contact, tmp_path / "web")
        return {name: (target / name).read_text(encoding="utf-8") for name in PAGES}
    return make


def test_before_the_first_delivery(site):
    assert "Die erste Messstation wird gerade eingerichtet" in site()["index.html"]


def test_without_an_imprint_there_is_no_website(server, tmp_path):
    incomplete = tmp_path / "contact.json"
    incomplete.write_text(json.dumps({**CONTACT, "street": " "}), encoding="utf-8")
    for path in (incomplete, tmp_path / "missing.json"):
        with pytest.raises(ValueError):
            build(server.storage, server.plan, path, tmp_path / "web")
    assert not (tmp_path / "web").exists()


def test_details_from_the_contact_file_are_escaped(site):
    page = site()["impressum.html"]
    assert "Anna &lt;b&gt;Test&lt;/b&gt;" in page and "<b>Test" not in page


def test_nothing_is_loaded_from_elsewhere(site):
    for name, page in site().items():
        loaded = re.findall(r'<(?:script|link|img|iframe)[^>]*(?:src|href)="([^"]+)"', page)
        assert loaded and all(address.startswith("static/") for address in loaded), name
        assert " style=" not in page, name  # forbidden by the Content-Security-Policy


def test_state_of_the_archive(server, station, site):
    station.run()
    server.wait(hours=7)
    station.run()
    page = site()["index.html"]
    assert "liegen 6 Suchen aus einem Tag" in page and "hat eine Messstation geliefert" in page
    assert "erste Messung" not in page


def test_who_measures_and_at_what_time_stays_private(server, station, site):
    station.run()
    for page in site().values():
        assert station.number not in page
        assert not re.search(r"\b\d{1,2}:\d{2}\b", page)
