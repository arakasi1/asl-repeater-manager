"""Fork feature (failure flags, #143): the ⚠ on a node whose scheduled change went wrong.

A flag says that something scheduled on a node failed or was skipped: which
node, when, why, and whether an action of the schedule, a scheduled message
or a scheduled link failed, since each is listed in a place of its own. It comes from ``Engine.flag_failure``, whatever scheduled
the change, and knows nothing about the jobs table. A node keeps the newest
failure of each kind, since an operator is told only of scheduled messages and
links, and shows the newest of those its user may see. Each user clears it for themselves by opening the schedule;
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
ACTION, LINK, MESSAGE = "action", "link", "message"
KINDS = (ACTION, LINK, MESSAGE)
# How much of a reason is kept, here and as the saved result of a scheduled change. What it ends with may be what to do about
# it (#354), so there is room for a scheduled link's name, two nodes' names several times and the longest refusal of a gate.
MAX_REASON = 600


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
        """Flag ``node``, in place of any flag of this kind it has."""
        with self._db:
            self._db.execute("DELETE FROM flags_seen WHERE flag IN (SELECT id FROM flags WHERE node = ? AND kind = ?)",
                             (node, kind))
            self._db.execute("DELETE FROM flags WHERE node = ? AND kind = ?", (node, kind))
            self._db.execute("INSERT INTO flags (node, at, reason, kind) VALUES (?, ?, ?, ?)",
                             (node, when, reason[:MAX_REASON], kind))

    def newest(self) -> int:
        """The newest flag's id, 0 for none: what a schedule read now shows everything up to."""
        return self._db.execute("SELECT COALESCE(MAX(id), 0) FROM flags").fetchone()[0]

    def unseen(self, username: str, nodes: Collection[str], kinds: Collection[str] = KINDS) -> dict[str, dict[str, Any]]:
        """Each of ``nodes`` with a flag of these ``kinds`` this user hasn't seen: when it failed, why, and what it was."""
        # Newest last, so it wins over one of another kind, once those seen are out, and where a rename (import-archive)
        # has joined two numbers' flags of a kind.
        rows = self._db.execute(
            "SELECT id, node, at, reason, kind, EXISTS (SELECT 1 FROM flags_seen WHERE flag = id AND username = ?) AS seen"
            " FROM flags ORDER BY id", (username,))
        newest = {(row["node"], row["kind"]): row for row in rows if row["node"] in nodes and row["kind"] in kinds}
        unseen = sorted((row for row in newest.values() if not row["seen"]), key=lambda row: row["id"])
        return {row["node"]: {key: row[key] for key in ("at", "reason", "kind")} for row in unseen}

    def see(self, username: str, nodes: Collection[str], upto: int, kinds: Collection[str] = KINDS) -> None:
        """This user has seen the flags of these ``kinds`` on ``nodes`` up to id ``upto``; a later failure stays flagged."""
        rows = self._db.execute("SELECT id, node, kind FROM flags WHERE id <= ?", (upto,)).fetchall()
        with self._db:
            self._db.executemany("INSERT OR IGNORE INTO flags_seen (flag, username) VALUES (?, ?)",
                                 [(row["id"], username) for row in rows if row["node"] in nodes and row["kind"] in kinds])
