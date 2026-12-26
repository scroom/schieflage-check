"""From the answers of the raters to the code of a channel.

Raters never decide whether a channel is close to a party. They answer single
questions, and the rules here draw the conclusion. That way everybody can check
it, and it can be recalculated when a rule changes.
"""

import csv
import json
from collections import Counter
from pathlib import Path
from typing import NamedTuple

from .chain import fingerprint

STUDY = Path(__file__).parents[2] / "study"
NO_PARTY = "0"


class Code(NamedTuple):
    """The three variables of the codebook."""
    v1_type: str
    v2_party: str = ""     # only official channels
    v3_leaning: str = ""   # only commentary channels, 0 = none


def read_scheme():
    return json.loads((STUDY / "coding_scheme.json").read_text(encoding="utf-8"))


def preset_channels(scheme):
    """Channels nobody has to rate, because published lists already say what they are."""
    presets = {}
    for name in ("official_channels.csv", "media_orientation.csv"):
        with open(STUDY / name, encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                if row["channel_id"].strip():
                    code = Code(row.get("v1_type") or scheme["media_type"], row.get("v2_party") or "")
                    presets[row["channel_id"].strip()] = (row["channel_name"], code)
    return presets


def leaning(criteria):
    """Party a commentary channel is close to. criteria: {"1": party or "0", ...}

    Criterion 1 or 2 is enough on its own, 3 and 4 only together. If they point to
    different parties, there is no clear leaning."""
    parties = {criteria.get(number, NO_PARTY) for number in ("1", "2")} - {NO_PARTY}
    if criteria.get("3", NO_PARTY) == criteria.get("4", NO_PARTY) != NO_PARTY:
        parties.add(criteria["3"])
    return parties.pop() if len(parties) == 1 else NO_PARTY


def code_of(answers, scheme):
    kind = answers["type"]
    if kind in scheme["party_types"]:
        return Code(kind, v2_party=answers["party"])
    if kind == scheme["commentary_type"]:
        return Code(kind, v3_leaning=leaning({n: answer["party"] for n, answer in answers["criteria"].items()}))
    return Code(kind)


def majority(codes, scheme):
    """What more than half of the raters say, first about the kind of channel, then
    about its party. Without a majority the channel counts as undecided.

    Whether an official channel belongs to a party, its parliamentary group or a
    politician makes no difference here, only which party it is."""
    def winner(values):
        value, votes = Counter(values).most_common(1)[0]
        return value if 2 * votes > len(codes) else scheme["undecided_type"]

    kinds = ["official" if code.v1_type in scheme["party_types"] else code.v1_type for code in codes]
    kind = winner(kinds)
    if kind == scheme["undecided_type"]:
        return Code(kind)
    same = [code for code, its_kind in zip(codes, kinds) if its_kind == kind]
    if kind == "official":
        return Code(same[0].v1_type, v2_party=winner(code.v2_party for code in same))
    if kind == scheme["commentary_type"]:
        return Code(kind, v3_leaning=winner(code.v3_leaning for code in same))
    return Code(kind)


def questions_version(scheme):
    """Fingerprint of the questions, stored with every answer: they might be reworded later."""
    return fingerprint(json.dumps([scheme["type_choices"], scheme["criteria"]], ensure_ascii=False).encode())
