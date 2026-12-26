"""Erzeugt ZUFÄLLIGE Demodaten, um Auswertung und Codierskripte auszuprobieren,
bevor echte Daten vorliegen. Die Kanäle sind erfunden, die Ergebnisse bedeutungslos.

Die Demodaten erfüllen absichtlich die Nullhypothese: Jeder Kanal erscheint
ungefähr so oft, wie es seinem Upload-Anteil entspricht. Die Faktoren sollten
also nahe 1 liegen. Abweichungen zeigen, wie stark Zufall und Rangeffekte
allein wirken.

    python demo_data.py
    python analyze.py --config demo/config.yaml --coding demo/channels_final.csv --set A
    python coding.py alpha demo/coder_A.csv demo/coder_B.csv
"""

import csv
import random
from datetime import datetime, timedelta
from pathlib import Path

import yaml

import db

random.seed(42)
DEMO = Path("demo")
DEMO.mkdir(exist_ok=True)
for old in DEMO.glob("*.sqlite"):
    old.unlink()

settings = yaml.safe_load(Path("config.yaml").read_text(encoding="utf-8"))
settings["database"] = str(DEMO / "audit.sqlite")
(DEMO / "config.yaml").write_text(yaml.safe_dump(settings, allow_unicode=True), encoding="utf-8")

# 120 erfundene Kanäle mit zufälliger Codierung
channels = []
for number in range(1, 121):
    v1 = random.choice(["1", "2", "3", "4", "4", "5", "5", "6", "7", "8", "9"])
    v2 = random.choice("12345678") if v1 in "123" else ""
    v3 = random.choice("012345678") if v1 == "4" else ""
    channels.append({"channel_id": f"UCdemo{number:03d}", "channel_name": f"Demo-Kanal {number:03d}",
                     "v1_typ": v1, "v2_partei": v2, "v3_praeferenz": v3})

fields = ["channel_id", "channel_name", "coder", "v1_typ", "v2_partei", "v3_praeferenz",
          "i1", "i2", "i3", "i4", "v4_sicherheit", "v5_belege", "notiz", "codiert_am"]


def write(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


write(DEMO / "channels_final.csv", channels)
write(DEMO / "coder_A.csv", [dict(c, coder="A") for c in channels])
coder_b = []
for channel in channels:  # Person B weicht in ca. 10 % der Fälle bei V1 ab
    row = dict(channel, coder="B")
    if random.random() < 0.1:
        row["v1_typ"] = random.choice(["4", "5", "8", "9"])
    coder_b.append(row)
write(DEMO / "coder_B.csv", coder_b)

# Upload-Zahlen je Kanal (Angebot); die Auswahl in den Suchen folgt diesem Angebot
uploads = {c["channel_id"]: random.randint(1, 40) for c in channels}


def weighted_sample(pool, weights, k):
    """Jeder Platz wird unabhängig proportional zum Upload-Anteil besetzt
    (ein Kanal kann mehrfach vorkommen, wie in echten Trefferlisten)."""
    return random.choices(pool, weights=[weights[c["channel_id"]] for c in pool], k=k)


connection = db.connect(settings["database"])
start = datetime(2026, 11, 2, 7, 30)
terms = [(t, s) for s, ts in settings["term_sets"].items() for t in ts]
for day in range(14):
    for hour in (0, 5, 10, 14):
        for location in ("home", "vps"):
            moment = start + timedelta(days=day, hours=hour)
            run_id = f"{moment:%Y-%m-%dT%H:%M}_{location}"
            connection.execute("INSERT INTO runs (run_id, started_at, location, user_agent, "
                               "browser, note) VALUES (?, ?, ?, ?, ?, ?)",
                               (run_id, moment.isoformat(), location, "demo", "demo", "Demodaten"))
            for term, set_name in terms:
                cursor = connection.execute(
                    "INSERT INTO searches (run_id, term, term_set, searched_at, status, "
                    "consent_state, n_results) VALUES (?, ?, ?, ?, 'ok', 'rejected', 20)",
                    (run_id, term, set_name, moment.isoformat()))
                picks = weighted_sample(channels, uploads, 20)
                connection.executemany(
                    "INSERT INTO results (search_id, position, rank, visible, item_type, "
                    "video_id, channel_id, channel_name, title, section) "
                    "VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?, NULL)",
                    [(cursor.lastrowid, rank, rank, random.choice(["video"] * 4 + ["short"]),
                      f"vid{random.randint(1, 10**6)}", c["channel_id"], c["channel_name"],
                      "Demo") for rank, c in enumerate(picks, start=1)])
connection.executemany("INSERT INTO uploads VALUES (?, ?, ?, ?, ?)",
                       [(c["channel_id"], "2026-11-02", "2026-11-15", uploads[c["channel_id"]], "demo")
                        for c in channels])
connection.commit()
print(f"Demodaten in {DEMO}/ erzeugt (zufällig, ohne Aussagekraft).")
