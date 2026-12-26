# Schieflage-Check

Which videos does YouTube show when people search for political terms, and does it
show some political groups more often than their uploads would suggest?

Schieflage-Check measures this without an account, at many places at the same time,
and publishes how it measures. Whether there is a tilt at all is an open question;
the tool is built so that it can also show that there is none. The first study looks
at Germany. Terms, country and language are settings, so the same question can be
asked elsewhere ([study/README.md](study/README.md)).

## How it works

```
 app/                          schieflage/server/           schieflage/analysis/
 volunteers' computers         one server                   researcher's computer

 searches YouTube in a    -->  accepts signed          -->  imports by fixed rules,
 hidden, empty browser         packages, checks them,       calculates shares, factors
 four times a day              archives them unchangeably   and confidence intervals
          \                          |                          /
           `------------ schieflage/core/: which entry has which rank --------'
```

Three ideas explain most of the code:

1. **Raw data first.** Every search stores the page's data and what was visible.
   Ranks are calculated from that and can be recalculated at any time.
2. **Ranks are calculated in one place.** Stations deliver measurements, never results.
3. **Nothing is changed or deleted.** Suspicious data is marked, and a person decides.

[docs/architecture.md](docs/architecture.md) explains the parts, the data formats and
the words used in the code.

## Try it out

You need Linux, Python 3.11 or newer and Node.js 22 or newer.

```bash
python3 -m venv .venv
.venv/bin/pip install -e .[dev]
./check.sh                                                # all quick tests

.venv/bin/python -m schieflage.analysis.demo_data         # made-up data
.venv/bin/python -m schieflage.analysis.analyze --data demo --set A

cd app && npm ci && npm start                             # the app
```

`npm start` opens the app; it does not search YouTube before you click "Measure now".
If it stops with a message about the "SUID sandbox helper" (Ubuntu 24.04 and newer), run
this once and try again:

```bash
sudo chown root node_modules/electron/dist/chrome-sandbox
sudo chmod 4755 node_modules/electron/dist/chrome-sandbox
```

`npm run package` builds the installer; it lands in `app/dist/`.

## What is where

| Path | Content |
|---|---|
| `schieflage/core/` | reads a result page, assigns ranks, hash chain |
| `schieflage/server/` | intake server, pages for rating channels, administration |
| `schieflage/analysis/` | import, statistics, channel coding |
| `app/` | app for volunteers (Electron) |
| `study/` | the study itself: terms, market, coding scheme |
| `schieflage/website/` | public website, built from the archive every hour |
| `deploy/` | installing the server |
| `tests/`, `app/tests/` | tests; `./check.sh` runs them |
| `docs/` | architecture, server setup, project log (German) |

- Set up the server: [docs/server-setup.md](docs/server-setup.md)
- Analyse data: [docs/analysis.md](docs/analysis.md)
- Change something: [CONTRIBUTING.md](CONTRIBUTING.md)

## Status

Under development. The app has been tested on Ubuntu; the server and the website
have not been set up for real yet. Before volunteers are invited, legal questions have to be settled.

**Please note:** YouTube's terms of service prohibit automated access without permission,
unless the law allows it. We consider the measurement permitted research, but no court has
settled this. The app keeps pauses, stops at every security check and never bypasses
one. It tells volunteers about this before the first measurement.

## Licence

Copyright (C) 2026 the Schieflage-Check contributors

GNU Affero General Public License, version 3 or later, see [LICENSE](LICENSE). In
short: you may use, change and share everything. Whoever shares a changed version, or
lets others use it over a network, must offer its source code as well. The licence does
not cover collected data or the name Schieflage-Check.
