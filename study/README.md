# The study

| File | Content |
|---|---|
| `plan.json` | what is measured; server and app both use it |
| `candidate_terms.json` | terms considered for the main study: A general, B topics, C parties |
| `coding_scheme.json` | kinds of channels and parties for the channel coding |
| `media_orientation.csv` | political orientation of private news media, each with its published source |
| `official_channels.csv` | official channels of parties and politicians (still empty) |

During a study none of this may change. Raise `version` with every change of
`plan.json`, so that the data shows which plan applied.

## plan.json

| Field | Meaning |
|---|---|
| `market` | country and language of the search, time zone, regions volunteers can choose |
| `market.reject_labels`, `reject_words` | text of the button that rejects cookies, and words in its longer description |
| `terms` | search terms, grouped in sets |
| `top_n`, `min_results` | how many visible results are ranked; fewer than `min_results` is a warning |
| `pause_seconds`, `retry_pause_seconds` | random pause between searches (from, to); pause after an error |
| `screenshot_sample` | share of searches the server asks a screenshot for |
| `assignment_minutes`, `assignments_per_day` | time limit of a run; limit per station |
| `latest_app` | newer versions are announced in the app |
| `measurement_versions` | app versions whose measurements count |

## Another country

1. Set `market` and `terms` in `plan.json`. The labels must be the exact text of
   YouTube's button in that language.
2. Adapt `coding_scheme.json` to the parties there.
3. Add a language to `app/locales/` if needed.
4. Set the address of your own server in `app/src/connection.js` and
   `deploy/apache-schieflage.conf`.
5. Start a comparison run in the app and check the screenshots. Only Germany has been
   tested so far.
