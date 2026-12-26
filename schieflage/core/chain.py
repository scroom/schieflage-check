"""Hash chain over all deliveries: any later change to the archive shows up.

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


def check_chain(deliveries, seals):
    """Recalculate everything. Returns (problems, number of the last sealed delivery).

    deliveries: rows with number, station, assignment, sha256, received, link,
    ordered by number. seals: rows with day, last_number, link.
    """
    problems, links, previous = [], {0: GENESIS}, GENESIS
    expected = 1
    for row in deliveries:
        if row["number"] != expected:
            problems.append(f"Delivery {expected} is missing")
        link = chain_link(previous, row["number"], row["station"], row["assignment"], row["sha256"],
                          row["received"])
        if link != row["link"]:
            problems.append(f"Delivery {row['number']}: the hash chain is broken")
        previous = links[row["number"]] = row["link"]
        expected = row["number"] + 1
    last_sealed = 0
    for seal in seals:
        if links.get(seal["last_number"]) != seal["link"]:
            problems.append(f"The seal of {seal['day']} does not match delivery {seal['last_number']}")
        last_sealed = max(last_sealed, seal["last_number"])
    return problems, last_sealed
