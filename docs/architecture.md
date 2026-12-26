# Architecture

## The way of a measurement

1. **Assignment.** Four times a day the app asks the server for an assignment: search
   terms in random order and a number. Only the first run of a station in each
   six-hour window is *planned*, that is, it counts. Without a server the app uses its
   built-in plan and keeps the results on the computer.
2. **Search.** For every term the app opens an empty browser (`app/src/browser.js`),
   loads the result page, rejects cookies, loads the page again, scrolls down once and
   stores two things: the JSON YouTube embeds in the page (what it contains) and the
   result of `visibility.js` (what could be seen, in which order).
3. **Package.** Both go into a signed package, directly from memory, and wait in the
   outbox until the server has accepted them (`app/src/outbox.js`).
4. **Intake.** The server checks the signature and whether the search belongs to the
   assignment (`server/intake.py`), looks for contradictions (`server/checks.py`) and
   appends the delivery to the hash chain. The station gets a signed receipt.
5. **Night.** Stations are compared with each other (`server/comparison.py`), and a seal
   of the hash chain is published.
6. **Website.** Every hour `website/build.py` writes the public pages from the archive as
   plain files. They show the state of the archive, never results or times of day.
7. **Import.** On the researcher's computer everything is recalculated and imported by
   fixed rules (`analysis/import_server.py`).
8. **Analysis.** `analysis/analyze.py` compares how visible each group is with how much
   it uploads.

## Why it is built this way

**Hidden, but not headless.** The browser draws off screen. In a window that is merely
hidden Chromium stops drawing, and tiles go missing (17 to 19 of 29 in a test). In a
comparison on 2026-12-26 hidden and visible searches did not differ more than two
visible ones; the comparison run in the app repeats this test.

**The page decides, not the JSON.** The JSON contains entries nobody sees and has a
different order in places. So the ranks follow what the browser shows.

**Only equal things are compared.** Screen size, language, time zone and colours are the
same for every station. Operating system and region stay real and are recorded.

**Cheating becomes laborious, noticeable and useless.** It cannot be prevented: whoever
rebuilds the app can sign made-up data. What helps:

| Attempt | Remedy |
|---|---|
| change files on the own computer | packages are made from memory |
| change packages on the way | signature of the station |
| measure often, hand in the best result | runs are announced, the first one counts |
| hand in only what one likes | incomplete runs do not count and are reported |
| replace a result later | one version per search |
| change the archive | hash chain, public seals, receipts at the stations |
| make up results | contradictions, sample of screenshots, comparison of stations |

**Raters answer questions, rules decide.** Nobody is asked whether a channel is close to a
party. `core/rating.py` draws the conclusion from single answers with evidence, so the
result can be recalculated and disputed. Raters see neither each other's answers nor the
position of a channel.

**Personal data.** The server knows the name an invitation was made for, the region if
given, and when a station measures. It stores no IP addresses. When someone leaves,
name and region are removed; the measurements stay under a random number, because
removing them would break the chain.

**Left out on purpose:** Docker, accounts, a message queue, a web framework in the app,
YouTube's own search API (it returns something other than the page shows).

## Glossary

| Word | Meaning |
|---|---|
| station | one installation of the app |
| run | all terms searched once, one after the other |
| search | one term searched once |
| rater | a person who rates channels; `trial` raters only test the questions |
| round | a channel is rated again from the start after an objection |
| assignment | the server's permission for one run, with its terms |
| planned | the run counts: first one of the station in its window |
| window | six hours in local time: 0, 6, 12 and 18 o'clock |
| comparison run | every term three times at once: hidden, visible1, visible2 |
| series | `main`, or one of the three searches of a comparison run |
| package / delivery | a search as a file / the server's record of it |
| finding / decision | something the checks noted / what a person decided about it |
| seal | signed end of the hash chain for one day |
| tile / entry | a result in the browser / a result in the JSON |
| shelf | block with its own heading, for example "Top news" |
| market | country, language and time zone of a study |

## Data formats

### Package (format 2)

Gzipped JSON, stored as `packages/<first two digits>/<sha256>.json.gz`.

| Field | Content |
|---|---|
| `assignment` | number of the assignment, or `null` |
| `run`, `kind`, `series`, `term_set` | where the search belongs |
| `app_version`, `measurement_version` | the latter is a fingerprint of the measuring code |
| `browser`, `user_agent`, `system` | what was measured with |
| `search` | `term`, `time`, `status`, `consent`, `url`, `visible`, `shorts`, `attempts`, `error` |
| `page` | the page's `ytInitialData` as text, or `null` |
| `visibility` | result of `visibility.js`, or `null` |
| `screenshot_sha256` | fingerprint of the screenshot; the server asks for a sample of them |

`status` is `ok`, `few_results`, `captcha`, `error`, `consent_failed` or
`consent_reappeared`.

### Requests to the server

All with `POST`, all signed with the station's Ed25519 key over method, path, time and
SHA-256 of the body, one per line (`X-Station`, `X-Time`, `X-Signature`).

| Path | Purpose |
|---|---|
| `/api/v1/join` | exchange an invitation code for a station number |
| `/api/v1/assignment` | announce a run |
| `/api/v1/delivery` | deliver a package; repeating it is harmless |
| `/api/v1/screenshot/<number>` | deliver a screenshot the server asked for |
| `/api/v1/leave` | end the participation |

Public with `GET`: `/` (status) and `/seals.json`. The pages for raters are at `/bewerten`
(`server/rating_pages.py`). They need a personal code and work without JavaScript.

### Findings

| Finding | Meaning |
|---|---|
| `not_planned`, `no_assignment`, `late`, `unknown_version` | does not count, otherwise harmless |
| `wrong_time`, `no_time`, `wrong_session`, `no_session` | time does not fit YouTube's page |
| `session_reused` | the same page was delivered before |
| `wrong_term`, `wrong_address` | the page belongs to another search |
| `foreign_tiles`, `too_few_results`, `unreadable` | order and page do not fit together |
| `different_screenshot` | not the screenshot that was announced |
| `out_of_line` | hardly any results in common with other stations |

### Database tables

Described where they are created: `server/storage.py` and `analysis/database.py`.
