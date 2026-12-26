# Contributing

Everybody should be able to check how we measure. So the most important rule is:
**write code that somebody understands who sees it for the first time.**

## Making a change

1. Run `./check.sh`. It takes a few seconds and never contacts YouTube.
2. Make the change, with a test that fails without it.
3. Run `./check.sh` again. If you touched the app's measuring part or
   `visibility.js`, run `./check.sh --all` as well: the real app then measures a
   replica of the result page (needs `xvfb`, takes a few minutes).

Found a way to break into the server or to slip in false measurements? Please do not
open a public issue, write to kontakt@schieflage-check.de first.

## Where do I find ...?

| I want to ... | Look here |
|---|---|
| teach the parser a new kind of tile | `core/page_parser.py` (`READERS`) and `TILE` in `core/visibility.js` |
| change how ranks are assigned | `core/ranking.py` |
| change what the hidden browser does | `app/src/search.js`, conditions in `app/src/browser.js` |
| change or translate texts of the app | `app/locales/`; a new language is one new file |
| add a check for suspicious packages | `server/checks.py` |
| change texts or design of the website | `website/templates/`, `website/static/` |
| change which data counts | rules at the top of `analysis/import_server.py` |
| change the statistics | `analysis/analyze.py` |
| change terms, country or pauses | `study/plan.json` |

## Things that depend on each other

The tests tell you if you forget one of these:

- **Measuring part of the app** (`browser.js`, `page_scripts.js`, `search.js`, `run.js`,
  `visibility.js`): every change gives a new measurement version. Add it to
  `measurement_versions` in `study/plan.json`, on the server too. Otherwise the server
  marks new measurements as `unknown_version` and they do not count.
- **Texts:** every language needs the same keys and placeholders.

The tests cannot tell you these:

- **Consent text** (`join_*` in `app/locales/`): if its meaning changes, raise
  `CONSENT_VERSION` in `app/src/connection.js`.
- **During a study** nothing that influences the measurement may change. Note every
  change in the project log.

## Style

- English names and comments, whole words, one word for one thing (see the glossary in
  [docs/architecture.md](docs/architecture.md)).
- One task per function and file. If a function needs section headings, split it.
- Comments explain why, not what.
- Prefer the obvious way over the short one.
- No new dependency if a few lines do the job.
