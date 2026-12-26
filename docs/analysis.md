# Analysing the data

All commands run in the project folder. `--help` explains each of them.

```bash
P=".venv/bin/python -m schieflage.analysis"

# 1. Copy the archive and import it
rsync -a root@SERVER:/var/lib/schieflage/{backup.sqlite,packages} data/server/
$P.import_server

# 2. Add channels to Shorts and count uploads (needs a YouTube API key)
export YT_API_KEY=...
$P.enrich videos
$P.enrich uploads --start 2027-03-01 --end 2027-04-25 --extra study/official_channels.csv

# 3. From the ratings to one code per channel (see below)
$P.coding

# 4. Results
$P.analyze --set A
$P.analyze --set A --mode combined
$P.analyze --set A --mode media
```

| Command | Purpose |
|---|---|
| `show_run` | print the results of a run, to compare them with screenshots |
| `reprocess` | recalculate all ranks after the parser was improved |
| `compare_series` | does the hidden browser measure the same as a visible one? |
| `demo_data` | made-up data for trying things out |

## Rating channels

Three invited people rate every channel at `https://daten.DOMAIN/bewerten`. All on the
server:

```bash
schieflage invite-rater "Alex" --trial   # tests the questions with 20 channels, never counts
schieflage invite-rater "Ben"            # prints the personal code
schieflage channels                      # progress; does not show any results
schieflage reopen UC... "objection with evidence, 2027-01-05"
```

Channels get on the list by themselves every night, as soon as they were visible in a
search. Channels in `study/official_channels.csv` and `study/media_orientation.csv` need
no rating.

`coding` recalculates the hash chain of the ratings, applies the rules in
`core/rating.py`, takes the majority and prints Krippendorff's alpha. `coding --trial`
does the same for the trial without writing anything. The questions, their wording and
the number of raters are in `study/coding_scheme.json`. Do not change them once the main
study has begun; the program warns if answers belong to different versions.

Whom to invite: people with different political views and without a party office. The
software does not ask for anybody's views on purpose, and please do not note them either.
Political opinions are specially protected data (Art. 9 GDPR).

## What the numbers mean

`--mode media` answers a different question from the other two: not which parties are
visible, but which part of the political spectrum. Its list of media is fixed before the
measurement and also contains media that never showed up. Only so does it become visible
when a part of the spectrum is missing. Nobody rates these media for the project; every
entry names a published source.

All stations count the same per search so far. How stations should be weighted is part
of the method and still has to be decided before the main study.
