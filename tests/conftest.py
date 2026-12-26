"""Shared set-up: a server with a clock that can be moved, and stations that talk to it."""

import base64
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, str(Path(__file__).parent))

from pages import pack, package, video_ids  # noqa: E402
from schieflage.core.chain import fingerprint  # noqa: E402
from schieflage.core.clock import to_text  # noqa: E402
from schieflage.server.admin import Admin, parse_arguments  # noqa: E402
from schieflage.server.api import create_app  # noqa: E402
from schieflage.server.signing import public_text, request_message  # noqa: E402

TERMS = ["Politik", "Rente", "Migration"]


class Server:
    def __init__(self, folder):
        self.time = datetime(2026, 12, 26, 15, 26, tzinfo=timezone.utc)
        self.plan = json.loads((Path(__file__).parent.parent / "study" / "plan.json").read_text(encoding="utf-8"))
        self.plan.update(terms={"T": TERMS}, screenshot_sample=0, measurement_versions=["v1"])
        self.plan_path, self.folder = folder / "plan.json", folder / "data"
        self.save_plan()
        self.app = create_app(self.folder, self.plan_path, clock=lambda: self.time)
        self.storage, self.web = self.app.storage, self.app.test_client()

    def save_plan(self, **changes):
        self.plan.update(changes)
        self.plan_path.write_text(json.dumps(self.plan), encoding="utf-8")

    def wait(self, **duration):
        self.time += timedelta(**duration)

    def admin(self, *arguments):
        args = parse_arguments(list(arguments))
        return getattr(Admin(self.app, self.plan), args.command.replace("-", "_"))(args)

    def rows(self, query, *values):
        with self.storage.connect() as db:
            return [tuple(row) for row in db.execute(query, values)]

    def findings(self, number):
        return {row[0] for row in self.rows("SELECT finding FROM findings WHERE number = ?", number)}


class Station:
    def __init__(self, server, name="Test", join=True):
        self.server, self.key, self.number = server, Ed25519PrivateKey.generate(), ""
        if join:
            self.number = self.join(server.admin("invite", name))[1]["station"]

    def request(self, address, body=b"", key=None, clock_error=0, sent_instead=None):
        """Signed request; returns (status, answer). sent_instead: body exchanged on the way."""
        content = body if isinstance(body, bytes) else json.dumps(body).encode()
        time = to_text(self.server.time + timedelta(seconds=clock_error))
        message = request_message("POST", address, time, fingerprint(content))
        signature = base64.b64encode((key or self.key).sign(message.encode())).decode()
        response = self.server.web.post(address, data=sent_instead or content, headers={
            "X-Station": self.number, "X-Time": time, "X-Signature": signature,
            "Content-Type": "application/octet-stream"})
        return response.status_code, response.get_json()

    def join(self, invitation, **changes):
        return self.request("/api/v1/join", {
            "invitation": invitation, "public_key": public_text(self.key), "region": "Hessen", "system": "test",
            "consent": "2026-12-26", **changes})

    def assignment(self, kind="measurement"):
        return self.request("/api/v1/assignment", {"kind": kind})[1]

    def deliver(self, content, **options):
        return self.request("/api/v1/delivery", content if isinstance(content, bytes) else pack(content), **options)

    def run(self, first_video=0, terms=TERMS):
        """An honest run. Returns the receipts."""
        assignment, receipts = self.assignment()["assignment"], []
        for position, term in enumerate(terms):
            measured = self.server.time
            self.server.wait(seconds=20)
            ids = video_ids(first_video + 100 * position)
            receipts.append(self.deliver(package(term, measured, ids, assignment,
                                                 started=measured - timedelta(seconds=len(receipts))))[1])
        return receipts


@pytest.fixture
def server(tmp_path):
    return Server(tmp_path)


@pytest.fixture
def station(server):
    return Station(server)
