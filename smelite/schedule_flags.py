"""Fork feature (failure flags, arakasi1/sm-elite#143): the ⚠ on a node whose scheduled change went wrong.

A flag says that something scheduled on a node failed or was skipped: which
node, when, why, and whether an action of the Schedule dialog or a scheduled link
failed, since each is listed in a dialog of its own. It comes from ``Engine.flag_failure``, whatever scheduled
the change, and knows nothing about the jobs table. A node has one flag, its
newest failure. Each user clears it for themselves by opening the schedule;
the next failure is a new flag, so everyone sees that one again.

Flags and who has seen them are kept in ``schedule.db``, so they survive a
restart and travel with the schedule in a settings backup. Who may be sent one
is decided by ``limited_view.schedule_flags``. Only sites with node roles have
flags, since only they have the hub cards and repeater tiles that show them.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Collection
from typing import Any


# What failed.
ACTION, LINK = "action", "link"


class ScheduleFlags:
    """The flags in an open schedule database."""

    def __init__(self, db: sqlite3.Connection):
        self._db = db
        # AUTOINCREMENT: a flag replaced by a newer failure must never hand on its id, or the new one would count as
        # seen. Ids, not times, order them, since a clock without a battery can go back.
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS flags (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                node TEXT NOT NULL,
                at REAL NOT NULL,
                reason TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'action'
            );
            CREATE TABLE IF NOT EXISTS flags_seen (
                flag INTEGER NOT NULL,
                username TEXT NOT NULL,
                PRIMARY KEY (flag, username)
            );
            """
        )

    def add(self, node: str, reason: str, when: float, kind: str = ACTION) -> None:
        """Flag ``node``, in place of any flag it has."""
        with self._db:
            self._db.execute("DELETE FROM flags_seen WHERE flag IN (SELECT id FROM flags WHERE node = ?)", (node,))
            self._db.execute("DELETE FROM flags WHERE node = ?", (node,))
            self._db.execute("INSERT INTO flags (node, at, reason, kind) VALUES (?, ?, ?, ?)",
                             (node, when, reason[:300], kind))

    def newest(self) -> int:
        """The newest flag's id, 0 for none: what a schedule read now shows everything up to."""
        return self._db.execute("SELECT COALESCE(MAX(id), 0) FROM flags").fetchone()[0]

    def unseen(self, username: str, nodes: Collection[str]) -> dict[str, dict[str, Any]]:
        """Each of ``nodes`` with a flag this user hasn't seen: when it failed, why, and what it was."""
        # Newest last, so it wins where a rename (import-archive) has joined two numbers' flags.
        rows = self._db.execute(
            "SELECT node, at, reason, kind, EXISTS (SELECT 1 FROM flags_seen WHERE flag = id AND username = ?) AS seen"
            " FROM flags ORDER BY id", (username,))
        newest = {row["node"]: row for row in rows if row["node"] in nodes}
        return {node: {key: row[key] for key in ("at", "reason", "kind")} for node, row in newest.items() if not row["seen"]}

    def see(self, username: str, nodes: Collection[str], upto: int) -> None:
        """This user has seen the flags on ``nodes`` up to id ``upto``; a later failure stays flagged."""
        rows = self._db.execute("SELECT id, node FROM flags WHERE id <= ?", (upto,)).fetchall()
        with self._db:
            self._db.executemany("INSERT OR IGNORE INTO flags_seen (flag, username) VALUES (?, ?)",
                                 [(row["id"], username) for row in rows if row["node"] in nodes])
