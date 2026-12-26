"""HTTP interface of the server (Flask). IP addresses are neither read nor stored.

Every request of a station carries a signature over method, path, time and body.
What a request does is decided in intake.py. The pages for rating channels are in
rating_pages.py.
"""

import json
import os
from datetime import timedelta
from pathlib import Path

from flask import Flask, g, jsonify, render_template, request

from ..core.chain import fingerprint
from ..core.clock import parse_time, to_text, utc_now
from . import intake
from .intake import Rejected
from .rating_pages import pages as rating_pages
from .signing import is_valid, load_or_create_key, public_text, request_message, sign
from .storage import Storage

MAX_BODY_BYTES = 8 * 1024 * 1024
MAX_CLOCK_ERROR = timedelta(minutes=5)


def data_folder():
    return Path(os.environ.get("SCHIEFLAGE_DATA", "/var/lib/schieflage"))


def plan_file():
    return Path(os.environ.get("SCHIEFLAGE_PLAN", "/etc/schieflage/plan.json"))


def read_plan(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def create_app(folder=None, plan_path=None, clock=utc_now):
    storage = Storage(folder or data_folder(), clock)
    key = load_or_create_key(storage.folder)
    app = Flask(__name__, static_folder="../website/static")
    app.register_blueprint(rating_pages)
    app.config["MAX_CONTENT_LENGTH"] = MAX_BODY_BYTES
    app.storage, app.key = storage, key

    def plan():  # read every time, so that changes need no restart
        return read_plan(plan_path or plan_file())

    def json_body():
        body = request.get_json(force=True, silent=True)
        return body if isinstance(body, dict) else {}

    def check_signature(public_key):
        g.signed_at, g.signature = request.headers.get("X-Time", ""), request.headers.get("X-Signature", "")
        sent = parse_time(g.signed_at)
        if sent is None or abs(sent - clock()) > MAX_CLOCK_ERROR:
            raise Rejected(401, "wrong_clock", server_time=to_text(clock()))
        message = request_message(request.method, request.path, g.signed_at, fingerprint(request.get_data()))
        if not is_valid(public_key, g.signature, message):
            raise Rejected(401, "wrong_signature")

    def signed_station():
        """The station that sent this request, after checking its signature."""
        with storage.connect() as db:
            row = db.execute("SELECT * FROM stations WHERE station = ?",
                             (request.headers.get("X-Station", ""),)).fetchone()
        if row is None:
            raise Rejected(401, "unknown_station")
        check_signature(row["public_key"])
        if row["blocked"]:
            raise Rejected(403, "blocked")
        return row["station"]

    def receipt(delivery):
        """Signed proof of what was accepted. The station keeps it."""
        fields = {name: delivery[name] for name in ("number", "link", "received", "sha256")}
        message = "|".join(str(value) for value in fields.values())
        return {**fields, "signature": sign(key, message), "screenshot_wanted": bool(delivery["screenshot_wanted"])}

    @app.errorhandler(Rejected)
    def rejected(error):
        return jsonify(error.answer), error.http_status

    @app.errorhandler(413)
    def too_large(_):
        return jsonify({"error": "too_large"}), 413

    @app.post("/api/v1/join")
    def join():
        body = {name: str(json_body().get(name) or "")
                for name in ("public_key", "invitation", "region", "consent", "system")}
        check_signature(body["public_key"])
        station = intake.join(storage, plan(), body["public_key"], body["invitation"], body["region"],
                              body["consent"], body["system"])
        return jsonify({"station": station, "server_key": public_text(key)})

    @app.post("/api/v1/leave")
    def leave():
        intake.leave(storage, signed_station())
        return jsonify({"left": True})

    @app.post("/api/v1/assignment")
    def assignment():
        station = signed_station()
        return jsonify(intake.issue_assignment(storage, plan(), station, json_body().get("kind")))

    @app.post("/api/v1/delivery")
    def delivery():
        station = signed_station()
        return jsonify(receipt(intake.accept_delivery(storage, plan(), station, request.get_data(),
                                                      g.signature, g.signed_at)))

    @app.post("/api/v1/screenshot/<int:number>")
    def screenshot(number):
        intake.accept_screenshot(storage, signed_station(), number, request.get_data())
        return jsonify({"accepted": True})

    @app.get("/seals.json")
    def seals():
        with storage.connect() as db:
            rows = [dict(row) for row in db.execute("SELECT * FROM seals ORDER BY day")]
        return jsonify({"server_key": public_text(key), "seals": rows})

    @app.get("/")
    def status_page():
        day_ago = to_text(clock() - timedelta(days=1))
        with storage.connect() as db:
            today = db.execute("SELECT COUNT(*) AS searches, COUNT(DISTINCT station) AS stations FROM deliveries "
                               "WHERE received > ?", (day_ago,)).fetchone()
            total = db.execute("SELECT COUNT(*) FROM deliveries").fetchone()[0]
            seal = db.execute("SELECT * FROM seals ORDER BY day DESC LIMIT 1").fetchone()
        return render_template("status.html", today=today, total=total, seal=seal)

    return app
