"""Packages: one search as the app delivers it, stored under its fingerprint.

A package is gzipped JSON with the search itself ("search"), the page's JSON as
text ("page") and the browser measurement ("visibility"). docs/architecture.md
describes all fields.
"""

import gzip
import json
from pathlib import Path

from .chain import fingerprint
from .page_parser import parse_page
from .ranking import rank_entries

MAX_ENTRIES = 1000  # real pages had at most 124


def package_path(folder, sha256):
    return Path(folder) / "packages" / sha256[:2] / f"{sha256}.json.gz"


def load_package(folder, sha256):
    """Raises FileNotFoundError or ValueError if the file is missing or was changed."""
    content = package_path(folder, sha256).read_bytes()
    if fingerprint(content) != sha256:
        raise ValueError(f"package {sha256[:12]} was changed")
    return json.loads(gzip.decompress(content))


def rank_package(package, top_n):
    """Raises an error if the page cannot be real. The server checks this once on arrival
    and notes "unreadable"; everything later only uses deliveries without such a finding."""
    entries, tiles = parse_page(json.loads(package["page"])), package["visibility"]["tiles"]
    if max(len(entries), len(tiles)) > MAX_ENTRIES:
        raise ValueError("too many entries")
    for entry in entries:
        for name in ("video_id", "title", "channel_name", "channel_id"):
            if not isinstance(entry[name], (str, type(None))):
                raise ValueError(f"{name} is not a text")
    return rank_entries(entries, package["visibility"], top_n)
