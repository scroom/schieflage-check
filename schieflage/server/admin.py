"""Administration of the server. On the server call it as "schieflage COMMAND".

Daily work:
  invite "Anna, Hamburg"        create an invitation code
  stations                      all stations with their last delivery
  open                          suspicious deliveries waiting for a decision
  decide 123 yes|no "reason"    use this delivery in the analysis, or not
  findings [--days 7]           everything the checks noted

Now and then:
  block STATION "reason"        accept nothing more; the data stays
  unblock STATION
  forget STATION                remove name and region (someone has left)
  verify                        recalculate the whole archive

Rating channels:
  invite-rater "Ben" [--trial]  create a personal code; ratings of a trial do not count
  raters                        who has rated how many channels
  channels                      how many channels are finished (never the results)
  reopen CHANNEL "reason"       have a channel rated again, for example after an objection
  forget-rater RATER            remove name and access (someone has left)

Runs by itself:
  close-day                     seal the day, compare stations, list new channels, back up
  watch [--mail ADDRESS]        report quiet stations, a missing backup and a full disk
  website                       build the public website
"""

import argparse
import secrets
import subprocess
import sys
import time
from datetime import timedelta
from email.message import EmailMessage
from zoneinfo import ZoneInfo

from ..core.chain import GENESIS
from ..core.clock import local_text, parse_time, to_text
from ..core.rating import read_scheme
from ..website.build import build as build_website
from . import rating
from .api import create_app, plan_file, read_plan
from .checks import NOT_FORMAL
from .comparison import compare_stations
from .intake import code_hash
from .signing import sign

INVITATION_DAYS = 30
PERMANENT_PREFIX = "Permanent"   # stations with such a name must deliver around the clock
QUIET_AFTER = timedelta(days=3)
PERMANENT_QUIET_AFTER = timedelta(hours=12)
INCOMPLETE_SHARE = 0.2           # from this share of incomplete runs a station is reported
INCOMPLETE_MIN_RUNS = 5
BACKUP_OVERDUE = timedelta(days=2)


# --- Queries --------------------------------------------------------------

def station_overview(db):
    return db.execute(f"""
        SELECT s.*, MAX(d.received) AS last, COUNT(d.number) AS deliveries,
               (SELECT COUNT(DISTINCT f.number) FROM findings f JOIN deliveries x USING (number)
                WHERE x.station = s.station AND {NOT_FORMAL}) AS suspicious
        FROM stations s LEFT JOIN deliveries d USING (station)
        GROUP BY s.station ORDER BY s.registered""").fetchall()


def incomplete_runs(db, now, days=14):
    """{station: (incomplete, all)} for planned runs of the last days.

    Whoever announces a run and delivers only what they like should be noticed.
    Single gaps are normal (standby, cancelled, security check by YouTube)."""
    counts = {}
    for row in db.execute("""
            SELECT a.station, a.expected, COUNT(d.number) AS delivered
            FROM assignments a LEFT JOIN deliveries d USING (assignment)
            WHERE a.planned = 1 AND a.issued > ? AND a.valid_until < ? GROUP BY a.assignment""",
                          (to_text(now - timedelta(days=days)), to_text(now - timedelta(days=1)))):
        incomplete, total = counts.get(row["station"], (0, 0))
        counts[row["station"]] = (incomplete + (row["delivered"] < row["expected"]), total + 1)
    return counts


def open_cases(db):
    return db.execute(f"""
        SELECT d.number, d.station, d.term, d.measured, GROUP_CONCAT(f.finding, ', ') AS findings
        FROM deliveries d JOIN findings f USING (number)
        WHERE {NOT_FORMAL} AND d.number NOT IN (SELECT number FROM decisions)
        GROUP BY d.number ORDER BY d.number""").fetchall()


def quiet_stations(db, now):
    def limit(row):
        return PERMANENT_QUIET_AFTER if row["name"].startswith(PERMANENT_PREFIX) else QUIET_AFTER
    return [row for row in station_overview(db)
            if not row["blocked"] and now - parse_time(row["last"] or row["registered"]) > limit(row)]


def new_code():
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
    return "-".join("".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(4))


# --- Commands ---------------------------------------------------------------

class Admin:
    def __init__(self, app, plan):
        self.storage, self.key, self.plan = app.storage, app.key, plan
        self.zone = plan["market"]["timezone"]

    def invite(self, args):
        code, now = new_code(), self.storage.clock()
        with self.storage.connect(writing=True) as db:
            db.execute("INSERT INTO invitations VALUES (?, ?, ?, ?, NULL)",
                       (code_hash(code), args.name, to_text(now), to_text(now + timedelta(days=INVITATION_DAYS))))
        print(f"Invitation for {args.name}: {code}")
        print(f"Valid for {INVITATION_DAYS} days and only once. The code itself is not stored.")
        return code

    def stations(self, _):
        with self.storage.connect() as db:
            gaps = incomplete_runs(db, self.storage.clock())
            for row in station_overview(db):
                incomplete, total = gaps.get(row["station"], (0, 0))
                print(f"{row['station']}  {row['name'][:24]:24}  {row['region'] or '-':22}  "
                      f"{row['deliveries']:6} deliveries, {row['suspicious']} suspicious, "
                      f"{incomplete} of {total} runs incomplete, last {local_text(row['last'], self.zone)}"
                      f"{'  BLOCKED' if row['blocked'] else ''}")

    def open(self, _):
        with self.storage.connect() as db:
            for row in open_cases(db):
                print(f"No. {row['number']}  {row['station']}  {local_text(row['measured'], self.zone)}  "
                      f"{row['term'][:22]:22}  {row['findings']}")

    def decide(self, args):
        with self.storage.connect(writing=True) as db:
            if not db.execute("SELECT 1 FROM deliveries WHERE number = ?", (args.number,)).fetchone():
                sys.exit(f"There is no delivery {args.number}.")
            db.execute("INSERT INTO decisions (number, time, use, reason) VALUES (?, ?, ?, ?)",
                       (args.number, self.storage.now(), int(args.use == "yes"), args.reason))
        print(f"Delivery {args.number} will {'' if args.use == 'yes' else 'not '}be used: {args.reason}")

    def findings(self, args):
        since = to_text(self.storage.clock() - timedelta(days=args.days))
        with self.storage.connect() as db:
            for row in db.execute("SELECT f.*, d.station, d.term FROM findings f JOIN deliveries d USING (number) "
                                  "WHERE f.time > ? ORDER BY f.id", (since,)):
                print(f"{local_text(row['time'], self.zone)}  {row['station']}  No. {row['number']}  "
                      f"{row['term'][:22]:22}  {row['finding']}  {row['details'] or ''}")

    def _change_station(self, station, statement, *values):
        with self.storage.connect(writing=True) as db:
            if not db.execute(statement, (*values, station)).rowcount:
                sys.exit(f"There is no station {station}.")

    def block(self, args):
        self._change_station(args.station, "UPDATE stations SET blocked = ?, reason = ? WHERE station = ?",
                             self.storage.now(), args.reason)
        print(f"{args.station} is blocked.")

    def unblock(self, args):
        self._change_station(args.station, "UPDATE stations SET blocked = NULL, reason = NULL WHERE station = ?")
        print(f"{args.station} may deliver again.")

    def forget(self, args):
        self._change_station(args.station, "UPDATE stations SET region = NULL WHERE station = ?")
        with self.storage.connect(writing=True) as db:
            self.storage.forget_station(db, args.station)
        print(f"{args.station}: name and region removed. The backup copy is renewed tonight.")

    def verify(self, _):
        problems = self.storage.verify()
        if problems:
            sys.exit("\n".join(problems))
        print("The archive is intact: hash chain, files and seals match.")

    def close_day(self, _):
        """Seal first and back up in any case: the rest opens packages from outside."""
        now = self.storage.clock()
        self.seal_yesterday(now)
        try:
            self.look_for_suspicious(now)
            self.list_channels()
        finally:
            self.storage.back_up()

    def look_for_suspicious(self, now):
        for outlier in compare_stations(self.storage, self.plan, now - timedelta(days=2)):
            print(f"Suspicious: {outlier.station}, {outlier.term}, window {outlier.window}: "
                  f"only {outlier.shared:g} shared results (delivery {outlier.number})")
        with self.storage.connect() as db:
            for station, (incomplete, total) in incomplete_runs(db, now).items():
                if total >= INCOMPLETE_MIN_RUNS and incomplete / total > INCOMPLETE_SHARE:
                    print(f"Suspicious: {station}, {incomplete} of {total} announced runs are incomplete")
            waiting = len(open_cases(db))
            if waiting:
                print(f"{waiting} suspicious deliveries wait for a decision: schieflage open")

    def seal_yesterday(self, now):
        yesterday = (now.astimezone(ZoneInfo(self.zone)) - timedelta(days=1)).strftime("%Y-%m-%d")
        with self.storage.connect(writing=True) as db:
            if not db.execute("SELECT 1 FROM seals WHERE day = ?", (yesterday,)).fetchone():
                ends = []
                for table in ("deliveries", "ratings"):
                    last = db.execute(f"SELECT number, link FROM {table} ORDER BY number DESC LIMIT 1").fetchone()
                    ends += (last["number"], last["link"]) if last else (0, GENESIS)
                message = "|".join(str(part) for part in (yesterday, *ends))
                db.execute("INSERT INTO seals (day, last_number, link, last_rating, rating_link, created, signature) "
                           "VALUES (?, ?, ?, ?, ?, ?, ?)", (yesterday, *ends, to_text(now), sign(self.key, message)))
                print(f"Seal {yesterday}: {ends[0]} deliveries, {ends[2]} ratings, {ends[1]}")

    # Rating channels
    def invite_rater(self, args):
        code = new_code()
        rating.add_rater(self.storage, args.name, code, args.trial)
        print(f"Personal code for {args.name}: {code}")
        print("It stays valid until the person leaves, so it has to be kept like a password. "
              + ("Trial: the ratings do not count." if args.trial else "The code itself is not stored."))
        return code

    def raters(self, _):
        with self.storage.connect() as db:
            for row in db.execute("SELECT r.*, COUNT(x.number) AS ratings, MAX(x.received) AS last FROM raters r "
                                  "LEFT JOIN ratings x USING (rater) GROUP BY rater ORDER BY invited"):
                print(f"{row['rater']}  {row['name'][:24]:24}  {row['ratings']:4} ratings, last "
                      f"{local_text(row['last'], self.zone)}{'  trial' if row['trial'] else ''}")

    def list_channels(self):
        added = rating.collect_channels(self.storage, self.plan, read_scheme())
        if added:
            print(f"{added} new channels to rate")

    def channels(self, _):
        self.list_channels()
        needed = read_scheme()["ratings_per_channel"]
        with self.storage.connect() as db:
            states = [row["ratings"] for row in rating.channel_states(db, trial=False)]
        print(f"{len(states)} channels: {sum(count >= needed for count in states)} finished, "
              f"{sum(0 < count < needed for count in states)} begun, {states.count(0)} not yet rated")

    def reopen(self, args):
        if not rating.reopen(self.storage, args.channel, args.reason):
            sys.exit(f"There is no channel {args.channel} on the list.")
        print(f"{args.channel} will be rated again by everybody: {args.reason}")

    def forget_rater(self, args):
        if not rating.forget_rater(self.storage, args.rater):
            sys.exit(f"There is no rater {args.rater}.")
        print(f"{args.rater}: name and access removed. The backup copy is renewed tonight.")

    def watch(self, args):
        with self.storage.connect() as db:
            quiet = quiet_stations(db, self.storage.clock())
        problems = [f"{row['name']} ({row['station']}): last delivery {local_text(row['last'], self.zone)}"
                    for row in quiet]
        files = [self.storage.folder / name for name in ("backup.sqlite", "server.key")]  # the key: when it all began
        newest = max(file.stat().st_mtime for file in files if file.exists())
        if time.time() - newest > BACKUP_OVERDUE.total_seconds():
            problems.append("The nightly seal and backup are missing. Log: journalctl -u schieflage-close-day")
        if not self.storage.has_space():
            problems.append("The disk is almost full. No deliveries are accepted at the moment.")
        if not problems:
            return print("Everything is fine.")
        report = "\n".join(problems)
        print(report)
        if args.mail:
            mail = EmailMessage()
            mail["Subject"] = f"Schieflage-Check: {len(problems)} problem(s)"
            mail["To"] = mail["From"] = args.mail
            mail.set_content(report + "\n")
            subprocess.run(["/usr/sbin/sendmail", "-t"], input=mail.as_bytes(), check=True)

    def website(self, _):
        try:
            print(f"Website built in {build_website(self.storage, self.plan)}")
        except ValueError as problem:
            sys.exit(f"The website was not built: {problem}")


def parse_arguments(arguments):
    parser = argparse.ArgumentParser(prog="schieflage", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND", help=argparse.SUPPRESS)
    commands.add_parser("invite").add_argument("name")
    for name in ("stations", "open", "verify", "close-day", "website", "raters", "channels"):
        commands.add_parser(name)
    decide = commands.add_parser("decide")
    decide.add_argument("number", type=int)
    decide.add_argument("use", choices=["yes", "no"])
    decide.add_argument("reason")
    commands.add_parser("findings").add_argument("--days", type=int, default=7)
    block = commands.add_parser("block")
    block.add_argument("station")
    block.add_argument("reason")
    for name in ("unblock", "forget"):
        commands.add_parser(name).add_argument("station")
    invite_rater = commands.add_parser("invite-rater")
    invite_rater.add_argument("name")
    invite_rater.add_argument("--trial", action="store_true")
    reopen = commands.add_parser("reopen")
    reopen.add_argument("channel")
    reopen.add_argument("reason")
    commands.add_parser("forget-rater").add_argument("rater")
    commands.add_parser("watch").add_argument("--mail")
    return parser.parse_args(arguments)


def main(arguments=None):
    args = parse_arguments(arguments)
    admin = Admin(create_app(), read_plan(plan_file()))
    getattr(admin, args.command.replace("-", "_"))(args)


if __name__ == "__main__":
    main()
