"""The daily totals' data version (fork feature): what the stored figures mean, and how an older store is converted.

The version is the file's SQLite ``user_version``. ``STEPS`` is a ladder: step N
turns a store at version N into version N+1, in one transaction that also
raises the version, so each runs once and a stop halfway leaves the store as it
was. Opening the store (``TotalsStore``) and restoring a backup into it both
climb what is missing. A new store climbs every step with nothing to convert.

A change to the meaning or shape of stored figures adds a step at the end; a
new metric or table needs none. A step never changes once it has shipped, so it
spells out the metric names it reads and writes. A change the stored figures
can't be converted for has no step either: how kerchunks count in a QSO
(arakasi1/sm-elite#145) needs the key-ups themselves, so past days keep their
QSOs as counted until ``import-archive --recount`` counts them again.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable


def _key_ups_without_kerchunks(db: sqlite3.Connection) -> None:
    """Version 1 (arakasi1/sm-elite#141): key-ups never hold kerchunks, and a hub's have the names every node's have.

    Before it, ``keyups`` counted kerchunks too, and a hub's figures were
    ``transmissions`` and the ``transmission_kerchunks`` among them, beside the
    ``keyups`` of its own receiver. Those were among its transmissions, so a
    hub's day takes its new figures from the transmissions alone. A day counted
    before hubs counted kerchunks takes every transmission as a key-up.
    """
    hub_day = (
        "EXISTS (SELECT 1 FROM daily AS heard WHERE heard.day = daily.day AND heard.node = daily.node"
        " AND heard.metric IN ('transmissions', 'transmission_kerchunks'))"
    )

    def less(kerchunks: str) -> str:
        return (
            "value - COALESCE((SELECT short.value FROM daily AS short WHERE short.day = daily.day"
            f" AND short.node = daily.node AND short.metric = '{kerchunks}'), 0)"
        )

    db.execute(f"DELETE FROM daily WHERE metric IN ('keyups', 'kerchunks') AND {hub_day}")
    db.execute(f"UPDATE daily SET value = {less('kerchunks')} WHERE metric = 'keyups'")
    db.execute(
        f"INSERT INTO daily (day, node, metric, value) SELECT day, node, 'keyups', {less('transmission_kerchunks')}"
        " FROM daily WHERE metric = 'transmissions'"
    )
    db.execute("DELETE FROM daily WHERE metric = 'transmissions'")
    db.execute("UPDATE daily SET metric = 'kerchunks' WHERE metric = 'transmission_kerchunks'")
    # A count of nothing is never stored.
    db.execute("DELETE FROM daily WHERE metric = 'keyups' AND value <= 0")


STEPS: tuple[Callable[[sqlite3.Connection], None], ...] = (_key_ups_without_kerchunks,)
VERSION = len(STEPS)


def stored_version(db: sqlite3.Connection) -> int:
    """The data version of an open store; 0 for one from before versions."""
    return db.execute("PRAGMA user_version").fetchone()[0]


def convert(db: sqlite3.Connection) -> None:
    """Bring a store's figures up to ``VERSION``, a step at a time.

    Opened read only, a store that needs it fails with SQLite's "readonly"
    error, which ``SQLiteStore`` turns into "start the service once".
    """
    while stored_version(db) < VERSION:
        with db:
            db.execute("BEGIN IMMEDIATE")
            version = stored_version(db)  # read again under the lock
            if version < VERSION:
                # First, so a store opened read only fails here even with nothing to convert.
                db.execute(f"PRAGMA user_version = {version + 1}")
                STEPS[version](db)
