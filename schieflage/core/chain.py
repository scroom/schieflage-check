"""Hash chains over all deliveries and all ratings: any later change shows up.

Each link contains the fingerprint of the one before it. Changing, removing or
inserting a delivery breaks every following link. A daily seal publishes the
last link, so that not even the operators can rebuild the chain unnoticed.
"""

import hashlib

GENESIS = "0" * 64


def fingerprint(content):
    return hashlib.sha256(content).hexdigest()


def chain_link(previous, number, station, assignment, sha256, received):
    parts = [previous, str(number), station, assignment or "-", sha256, received]
    return fingerprint("|".join(parts).encode())


def check_chain(deliveries, seals, what="Delivery"):
    """Recalculate everything. Returns (problems, number of the last sealed delivery).

    deliveries: rows with number, station, assignment, sha256, received, link,
    ordered by number. seals: rows with day, last_number, link.
    """
    problems, links, previous = [], {0: GENESIS}, GENESIS
    expected = 1
    for row in deliveries:
        if row["number"] != expected:
            problems.append(f"{what} {expected} is missing")
        link = chain_link(previous, row["number"], row["station"], row["assignment"], row["sha256"],
                          row["received"])
        if link != row["link"]:
            problems.append(f"{what} {row['number']}: the hash chain is broken")
        previous = links[row["number"]] = row["link"]
        expected = row["number"] + 1
    last_sealed = 0
    for seal in seals:
        if links.get(seal["last_number"]) != seal["link"]:
            problems.append(f"The seal of {seal['day']} does not match {what.lower()} {seal['last_number']}")
        last_sealed = max(last_sealed, seal["last_number"])
    return problems, last_sealed


def check_ratings(db):
    """The same for the ratings of channels, which form a chain of their own.
    Returns (problems, number of the last sealed rating)."""
    ratings = db.execute("SELECT number, rater AS station, channel_id AS assignment, sha256, received, link, answers "
                         "FROM ratings ORDER BY number").fetchall()
    seals = db.execute("SELECT day, last_rating AS last_number, rating_link AS link FROM seals")
    problems, last_sealed = check_chain(ratings, seals, "Rating")
    problems += [f"Rating {row['number']}: the answers were changed" for row in ratings
                 if fingerprint(row["answers"].encode()) != row["sha256"]]
    return problems, last_sealed
