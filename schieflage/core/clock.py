"""Points in time as text (UTC) and the six-hour windows measurements belong to."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

WINDOW_HOURS = 6


def utc_now():
    return datetime.now(timezone.utc)


def to_text(moment):
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(text):
    """Reads a time with a time zone. Unreadable, without a zone or absurd: None."""
    try:
        moment = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo and 2000 < moment.year < 2100 else None


def window_of(moment, zone):
    """Window in local time, e.g. "2027-03-01/12" for 12:00 to 17:59."""
    local = moment.astimezone(ZoneInfo(zone))
    return f"{local:%Y-%m-%d}/{local.hour // WINDOW_HOURS * WINDOW_HOURS:02d}"


def local_text(text, zone):
    moment = parse_time(text)
    return moment.astimezone(ZoneInfo(zone)).strftime("%Y-%m-%d %H:%M") if moment else "never"
