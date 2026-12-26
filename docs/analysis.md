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

# 3. Two people code the channels independently
$P.coding export --coder A
$P.coding agreement data/coding/coder_A.csv data/coding/coder_B.csv
$P.coding merge data/coding/coder_A.csv data/coding/coder_B.csv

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

`--mode media` answers a different question from the other two: not which parties are
visible, but which part of the political spectrum. Its list of media is fixed before the
measurement and also contains media that never showed up. Only so does it become visible
when a part of the spectrum is missing. Nobody rates these media for the project; every
entry names a published source.

All stations count the same per search so far. How stations should be weighted is part
of the method and still has to be decided before the main study.
