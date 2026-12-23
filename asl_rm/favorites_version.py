"""Fork feature (favorites version check): refuse a favorites change made from an old copy of the file.

A favorites file is shared by the whole site. The page loads it with a
version, a hash of the file's text, and sends that version back with each
change. The version covers the raw text rather than the parsed list, so a
raw edit made in the admin tools or from a shell counts as a change too.

Handlers read, check and save with no ``await`` in between, so two changes
on this server can't interleave between the check and the write.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from .favorites import Favorite, parse_favorites, safe_filename

# The version of a file that doesn't exist yet, so the first favorite on a site can start one.
MISSING = ""


class StaleFavorites(Exception):
    """The file changed after the page loaded it. Not a ValueError, so ``guard`` doesn't turn it into a 400."""

    def __init__(self) -> None:
        super().__init__("the favorites list changed since it was loaded; reload it and try again")


def read_versioned(directory: Path, name: str) -> tuple[list[Favorite], str]:
    """The file's favorites and its version. Raises FileNotFoundError or ValueError like ``load_file``."""
    path = directory / safe_filename(name)
    if not path.is_file():
        raise FileNotFoundError(name)
    data = path.read_bytes()
    return parse_favorites(data.decode("utf-8", errors="replace")), hashlib.sha256(data).hexdigest()


def load_current(directory: Path, name: str, version: object, missing_ok: bool = False) -> list[Favorite]:
    """The file's favorites, when ``version`` is the one it has now; else StaleFavorites.

    A missing file has the version ``MISSING``: with ``missing_ok`` it reads as an empty list, otherwise
    FileNotFoundError is raised. A change that sends no version is checked as ``MISSING``.
    """
    sent = version if isinstance(version, str) else MISSING
    try:
        items, current = read_versioned(directory, name)
    except FileNotFoundError:
        if not missing_ok:
            raise
        items, current = [], MISSING
    if sent != current:
        raise StaleFavorites()
    return items
