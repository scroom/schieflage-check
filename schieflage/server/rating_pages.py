"""Pages for the people who rate channels, at /bewerten. What they do is in rating.py.

The pages work without JavaScript. IP addresses are neither read nor stored.
"""

from urllib.parse import urlsplit

from flask import Blueprint, current_app, make_response, redirect, render_template, request

from ..core.rating import read_scheme
from . import rating
from .intake import Rejected

COOKIE = "rating"
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'self'; font-src 'self'; img-src 'self'; "
                               "form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin", "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex",
}
pages = Blueprint("rating", __name__, url_prefix="/bewerten")


@pages.before_request
def refuse_other_websites():
    """Other websites must not be able to send a form in the name of a rater."""
    origin = request.headers.get("Origin")
    if request.method == "POST" and origin and urlsplit(origin).netloc != request.host:
        return "Diese Anfrage kam von einer anderen Website.", 403


@pages.after_request
def add_headers(answer):
    answer.headers.update(HEADERS)
    return answer


def logged_in():
    return rating.rater_of(current_app.storage, request.cookies.get(COOKIE))


def show_next(rater, form=None, problems=None, status=200):
    scheme = read_scheme()
    waiting = rating.open_channels(current_app.storage, rater, scheme)
    if not waiting:
        return render_template("rating_done.html", rater=rater)
    return render_template("rating_form.html", rater=rater, scheme=scheme, channel=waiting[0], left=len(waiting),
                           form=form or {}, problems=problems or {}), status


@pages.get("")
def start():
    rater = logged_in()
    return show_next(rater) if rater else render_template("rating_login.html", problem=None)


@pages.post("/anmelden")
def log_in():
    try:
        token = rating.log_in(current_app.storage, request.form.get("code", ""), bool(request.form.get("consent")))
    except Rejected as error:
        return render_template("rating_login.html", problem=error.answer["error"]), error.http_status
    answer = make_response(redirect("/bewerten", 303))
    local = urlsplit(f"//{request.host}").hostname in ("127.0.0.1", "localhost")
    answer.set_cookie(COOKIE, token, max_age=rating.SESSION_DAYS * 86400, path="/bewerten",
                      httponly=True, samesite="Strict", secure=not local)
    return answer


@pages.post("")
def submit():
    rater = logged_in()
    if rater is None:
        return redirect("/bewerten", 303)
    scheme = read_scheme()
    answers, problems = rating.read_answers(request.form, scheme)
    if problems:
        return show_next(rater, request.form, problems, 400)
    try:
        rating.store_rating(current_app.storage, rater, request.form.get("channel", ""), answers, scheme)
    except Rejected:  # sent twice, or complete in the meantime: simply go on
        pass
    return redirect("/bewerten", 303)


@pages.post("/abmelden")
def log_out():
    rating.log_out(current_app.storage, request.cookies.get(COOKIE))
    return leave_page()


@pages.post("/aufhoeren")
def stop():
    rater = logged_in()
    if rater is not None and request.form.get("sure"):
        rating.forget_rater(current_app.storage, rater["rater"])
        return leave_page()
    return redirect("/bewerten", 303)


def leave_page():
    answer = make_response(redirect("/bewerten", 303))
    answer.delete_cookie(COOKIE, path="/bewerten")
    return answer
