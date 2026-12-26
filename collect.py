"""Ein Messlauf: alle Suchbegriffe einmal auf YouTube suchen und speichern.

Aufruf (z. B. per cron viermal täglich):
    python collect.py --location home
    python collect.py --location home --terms Politik Bundestag   # Test
    python collect.py --location home --show                      # mit Fenster

Ablauf je Suche:
 1. Frischer Browserkontext ohne Cookies, Suchseite aufrufen.
 2. Cookie-Hinweis "Bevor Sie zu YouTube weitergehen" mit "Alle ablehnen"
    schließen, dann die Suchseite neu laden (gemessen wird also immer der
    Zustand "Cookies abgelehnt").
 3. Seite einmal herunterscrollen, damit alle Einträge gerendert werden.
 4. Trefferliste aus ytInitialData lesen und im Browser messen, welche
    Einträge sichtbar sind (visibility.js).
 5. Die ersten top_n SICHTBAREN Treffer speichern, dazu unsichtbare Einträge
    dazwischen (markiert), Rohdaten, Sichtbarkeitsdaten und Screenshot.

Bei einer Captcha- oder Sperrseite bricht der Lauf ab; Sperren werden
nicht umgangen.
"""

import argparse
import gzip
import json
import random
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

import yaml
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

import db
from parse_yt import parse_search_results
from ranking import code_version, config_version, rank_visible, status_for

BERLIN = ZoneInfo("Europe/Berlin")
SEARCH_URL = "https://www.youtube.com/results?search_query={}&hl=de&gl=DE"
# Als Ausdruck verpackt und sofort aufgerufen, damit die Kommentarzeilen am
# Dateianfang nicht stören.
VISIBILITY_JS = "(" + (Path(__file__).resolve().parent / "visibility.js").read_text(
    encoding="utf-8") + "\n)()"

# Der Cookie-Hinweis ist ein Overlay auf youtube.com selbst. Die Knöpfe tragen
# als Text "Alle ablehnen", als zugänglichen Namen (aria-label) aber einen
# langen Satz. Deshalb wird nach dem sichtbaren Text gesucht.
CONSENT_CONTAINERS = "ytd-consent-bump-v2-lightbox, tp-yt-paper-dialog, form[action*='consent']"
REJECT_TEXT = re.compile(r"^\s*(Alle ablehnen|Reject all)\s*$", re.IGNORECASE)
REJECT_NAME = re.compile(r"ablehnen|reject", re.IGNORECASE)


def now():
    return datetime.now(BERLIN).isoformat(timespec="seconds")


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def find_reject_button(page):
    """Sichtbaren Ablehnen-Knopf im Cookie-Hinweis suchen, sonst None."""
    containers = page.locator(CONSENT_CONTAINERS)
    candidates = [
        containers.locator("button").filter(has_text=REJECT_TEXT),
        containers.get_by_role("button", name=REJECT_NAME),
    ]
    for candidate in candidates:
        for index in range(candidate.count()):
            button = candidate.nth(index)
            if button.is_visible():
                return button
    return None


def reject_consent(page, wait_seconds=8):
    """Wartet bis zu wait_seconds auf den Cookie-Hinweis und lehnt ab."""
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        button = find_reject_button(page)
        if button is not None:
            button.click()
            try:
                button.wait_for(state="hidden", timeout=8000)
            except PlaywrightTimeout:
                return "failed"
            return "rejected"
        page.wait_for_timeout(400)
    return "none"


def is_blocked(url):
    return "/sorry/" in url or "google.com/sorry" in url


def load_results_page(page, url):
    page.goto(url, wait_until="domcontentloaded")
    if is_blocked(page.url):
        return False
    page.wait_for_function("() => window.ytInitialData", timeout=15000)
    return True


def render_everything(page):
    """Einmal bis zum Ende scrollen, damit alle Kacheln gerendert werden."""
    height = page.evaluate("() => document.documentElement.scrollHeight")
    position = 0
    while position < height:
        position += 700
        page.evaluate(f"window.scrollTo(0, {position})")
        page.wait_for_timeout(150)
        height = min(page.evaluate("() => document.documentElement.scrollHeight"), 20000)
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(800)


def take_screenshot(page, settings, path):
    """Screenshot als JPEG, auf eine Höchsthöhe begrenzt (spart viel Platz)."""
    options = settings.get("screenshots", {})
    width = settings["browser"]["viewport"]["width"]
    height = page.evaluate("() => document.documentElement.scrollHeight")
    page.screenshot(path=str(path), type="jpeg", quality=int(options.get("quality", 55)),
                    full_page=True,
                    clip={"x": 0, "y": 0, "width": width,
                          "height": min(height, int(options.get("max_height", 5000)))})


def wants_screenshot(settings):
    options = settings.get("screenshots")
    if options is None:  # altes Format: save_screenshots: true/false
        return bool(settings.get("save_screenshots"))
    return random.random() < float(options.get("probability", 0.1))


def search_once(browser, settings, term, raw_dir, location):
    """Eine Suche in einem eigenen Browserkontext. Gibt (record, results) zurück."""
    context_options = {
        "locale": settings["browser"]["locale"],
        "timezone_id": settings["browser"]["timezone"],
        "viewport": settings["browser"]["viewport"],
    }
    if settings["browser"].get("user_agent"):
        context_options["user_agent"] = settings["browser"]["user_agent"]

    context = browser.new_context(**context_options)
    page = context.new_page()
    record = {"searched_at": now(), "status": "error", "consent_state": None,
              "final_url": None, "n_results": 0, "n_hidden": 0, "raw_path": None,
              "visibility_path": None, "screenshot_path": None, "error": None}
    results = []
    url = SEARCH_URL.format(quote_plus(term))
    try:
        if not load_results_page(page, url):
            record["status"], record["final_url"] = "captcha", page.url
            return record, results

        consent = reject_consent(page)
        if consent == "rejected":
            # Neu laden: gemessen wird die Seite im Zustand "abgelehnt".
            if not load_results_page(page, url):
                record["status"], record["final_url"] = "captcha", page.url
                return record, results
            if find_reject_button(page) is not None:
                consent = "reappeared"
        record["consent_state"] = consent
        record["final_url"] = page.url

        render_everything(page)
        initial_data = page.evaluate("() => window.ytInitialData")
        visibility = page.evaluate(VISIBILITY_JS)

        # Rohdaten zuerst sichern: Aus ihnen lässt sich alles neu berechnen.
        stamp = datetime.now(BERLIN).strftime("%Y-%m-%dT%H%M%S")
        day_dir = Path(raw_dir) / stamp[:10]
        day_dir.mkdir(parents=True, exist_ok=True)
        base = day_dir / f"{stamp}_{location}_{slug(term)}"
        raw_path = Path(f"{base}.json.gz")
        with gzip.open(raw_path, "wt", encoding="utf-8") as handle:
            json.dump(initial_data, handle, ensure_ascii=False)
        vis_path = Path(f"{base}_sichtbar.json")
        vis_path.write_text(json.dumps(visibility, ensure_ascii=False), encoding="utf-8")
        record["raw_path"], record["visibility_path"] = str(raw_path), str(vis_path)

        if wants_screenshot(settings):
            shot_path = Path(f"{base}.jpg")
            take_screenshot(page, settings, shot_path)
            record["screenshot_path"] = str(shot_path)

        items = parse_search_results(initial_data)
        results, n_visible, n_hidden, note = rank_visible(items, visibility, settings["top_n"])
        record["n_results"], record["n_hidden"] = n_visible, n_hidden
        record["error"] = note
        record["status"] = status_for(consent, n_visible, settings["min_results_ok"])
    except Exception as error:  # Fehler protokollieren, Lauf fortsetzen
        record["error"] = f"{type(error).__name__}: {error}"[:500]
    finally:
        context.close()
    return record, results


def save_search(connection, run_id, term, set_name, record, results, attempts, version):
    cursor = connection.execute(
        "INSERT INTO searches (run_id, term, term_set, searched_at, status, consent_state, "
        "final_url, n_results, n_hidden, raw_path, visibility_path, screenshot_path, error, "
        "attempts, processed_with) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (run_id, term, set_name, record["searched_at"], record["status"],
         record["consent_state"], record["final_url"], record["n_results"],
         record["n_hidden"], record["raw_path"], record["visibility_path"],
         record["screenshot_path"], record["error"], attempts, version))
    db.insert_results(connection, cursor.lastrowid, results)
    connection.commit()


def launch_browser(playwright, headless):
    try:
        return playwright.chromium.launch(headless=headless)
    except Exception as error:
        if not headless and "display" in str(error).lower():
            raise SystemExit(
                "Kein Bildschirm gefunden. Auf Servern und im cron bitte mit xvfb-run starten:\n"
                "  xvfb-run -a .venv/bin/python collect.py ...") from error
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--location", required=True)
    parser.add_argument("--terms", nargs="*", help="nur diese Begriffe (Test)")
    parser.add_argument("--show", action="store_true", help="Browserfenster anzeigen")
    parser.add_argument("--note", default=None, help="Notiz zum Lauf")
    args = parser.parse_args()

    settings = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    if args.location not in settings["locations"]:
        parser.error(f"Unbekannter Standort {args.location!r}, siehe config.yaml")

    jobs = [(term, set_name) for set_name, terms in settings["term_sets"].items()
            for term in terms]
    if args.terms:
        jobs = [job for job in jobs if job[0] in args.terms]
    random.shuffle(jobs)

    connection = db.connect(settings["database"])
    run_id = f"{datetime.now(BERLIN).strftime('%Y-%m-%dT%H:%M:%S')}_{args.location}"
    version = code_version()
    retry_wait = settings.get("retry_wait_seconds", 30)

    with sync_playwright() as playwright:
        headless = settings["browser"]["headless"] and not args.show
        browser = launch_browser(playwright, headless)
        probe = browser.new_page()
        user_agent = settings["browser"].get("user_agent") or probe.evaluate("navigator.userAgent")
        probe.close()

        connection.execute(
            "INSERT INTO runs (run_id, started_at, location, user_agent, browser, note, "
            "code_version, config_version) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (run_id, now(), args.location, user_agent, f"chromium {browser.version}", args.note,
             version, config_version(settings)))
        connection.commit()
        print(f"Lauf {run_id} · Code {version} · Konfiguration {config_version(settings)}")

        for index, (term, set_name) in enumerate(jobs):
            if index > 0:
                time.sleep(random.uniform(*settings["delay_seconds"]))
            record, results = search_once(browser, settings, term, settings["raw_dir"],
                                          args.location)
            attempts = 1
            if record["status"] == "error":
                # Ein zweiter Versuch nach kurzer Pause (Netzwerk-Aussetzer u. Ä.)
                time.sleep(retry_wait)
                record, results = search_once(browser, settings, term, settings["raw_dir"],
                                              args.location)
                attempts = 2
            save_search(connection, run_id, term, set_name, record, results, attempts, version)
            print(f"{record['status']:18} {record['n_results']:3} sichtbar, "
                  f"{record['n_hidden']:3} verdeckt  Cookie: {record['consent_state']}  "
                  f"[{set_name}] {term}")
            if record["error"]:
                label = "" if record["error"].startswith("Hinweis") else "Fehler: "
                print(f"    {label}{record['error']}")

            if record["status"] == "captcha":
                print("Sperr- oder Captcha-Seite erkannt – Lauf wird beendet.")
                break

        browser.close()
    connection.close()


if __name__ == "__main__":
    main()
