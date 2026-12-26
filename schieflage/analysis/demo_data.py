"""Creates RANDOM data to try out the analysis before real data exists.

    python -m schieflage.analysis.demo_data
    python -m schieflage.analysis.analyze --data demo --set A
    python -m schieflage.analysis.coding agreement demo/coding/coder_A.csv demo/coding/coder_B.csv

Channels are made up and results mean nothing. The data fulfils the null
hypothesis on purpose: every channel appears about as often as its uploads
suggest, so all factors should be close to 1.
"""

import argparse
import random
import shutil
from datetime import datetime, timedelta
from pathlib import Path

from .coding import write_csv
from .database import insert, insert_results, open_database, read_json

FOLDER = Path("demo")
START, DAYS, HOURS = datetime(2027, 3, 1, 7, 30), 14, (0, 5, 10, 14)


def make_channel(number):
    v1 = random.choice(["1", "2", "3", "4", "4", "5", "5", "6", "7", "8", "9"])
    return {"channel_id": f"UCdemo{number:03d}", "channel_name": f"Demo channel {number:03d}", "coder": "A",
            "v1_type": v1, "v2_party": random.choice("12345678") if v1 in "123" else "",
            "v3_leaning": random.choice("012345678") if v1 == "4" else ""}


def second_opinion(channel):
    """Person B differs in about 10 % of the channels."""
    different = {"v1_type": random.choice("4589")} if random.random() < 0.1 else {}
    return {**channel, "coder": "B", **different}


def main():
    random.seed(42)
    shutil.rmtree(FOLDER, ignore_errors=True)
    connection = open_database(FOLDER)
    (FOLDER / "coding").mkdir()
    channels = [make_channel(number) for number in range(1, 121)]
    write_csv(FOLDER / "coding" / "channels_final.csv", channels)
    write_csv(FOLDER / "coding" / "coder_A.csv", channels)
    write_csv(FOLDER / "coding" / "coder_B.csv", [second_opinion(channel) for channel in channels])

    uploads = [random.randint(1, 40) for _ in channels]
    period = (START.date().isoformat(), (START + timedelta(days=DAYS)).date().isoformat())
    for channel, count in zip(channels, uploads):
        insert(connection, "uploads", {"channel_id": channel["channel_id"], "period_start": period[0],
                                       "period_end": period[1], "uploads": count})
    terms = read_json("study/candidate_terms.json")
    for day in range(DAYS):
        for hour in HOURS:
            for station in ("station-demo1", "station-demo2"):
                moment = (START + timedelta(days=day, hours=hour)).isoformat()
                run_id = f"{moment}_{station}"
                insert(connection, "runs", {"run_id": run_id, "started_at": moment, "station": station})
                for term_set, term in ((name, term) for name, terms_ in terms.items() for term in terms_):
                    search_id = insert(connection, "searches", {
                        "run_id": run_id, "term": term, "term_set": term_set, "searched_at": moment,
                        "status": "ok", "visible": 20})
                    drawn = random.choices(channels, weights=uploads, k=20)
                    insert_results(connection, search_id, [
                        {**channel, "position": rank, "rank": rank, "visible": 1, "item_type": "video",
                         "video_id": f"demo{random.randrange(10**6)}"} for rank, channel in enumerate(drawn, 1)])
    connection.commit()
    print(f"Random demo data created in {FOLDER}/. It has no meaning.")


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args()
    main()
