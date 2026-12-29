"""Action log: who changed what on the node, and when.

Every control action, admin change, and login is one row, with its result:
done, refused (the dashboard said no), or failed (it tried and the node or
server did not do it). Admins read all of it, operators what action_kinds.py
allows. Passwords and file contents are never stored.
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from .action_kinds import for_operators  # Fork feature (operators' Action log)
from .store import SQLiteStore

# A detail can hold why several links failed, each with Asterisk's or a gate's own words, and then the commands (#356).
MAX_DETAIL = 1000
# Each entry's result, and the filters, search and export below.
DONE = "done"
REFUSED = "refused"
FAILED = "failed"
RESULTS = (DONE, REFUSED, FAILED)
# The detail of a failed login whose typed name matches no account; such names stay out of the user choices.
UNKNOWN_USERNAME = "unknown username"
SEARCHED = ("user", "peer", "action", "node", "target", "detail", "result")
# Fork feature (operators' Action log): what an entry is read from, as SQL and its parameters. ``action_kinds.view_for``
# gives an operator's, which holds only what they may see; an admin reads the table.
View = tuple[str, list[Any]]
EVERYTHING: View = ("actions", [])


def _clip(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _where(
    *,
    since: float | None = None,
    user: str | None = None,
    action: str | None = None,
    node: str | None = None,
    result: str | None = None,
    query: str = "",
    searched: tuple[str, ...] = SEARCHED,
) -> tuple[list[str], list[Any]]:
    """SQL conditions for the filters; each word of ``query`` must appear in some column of ``searched``."""
    where: list[str] = []
    params: list[Any] = []
    if since is not None:
        where.append("at >= ?")
        params.append(since)
    for column, value in (("user", user), ("action", action), ("node", node), ("result", result)):
        if value is not None:
            # Fork feature (usernames in any case): a failed login keeps the name as typed, perhaps in capitals.
            where.append(f"{column} = ?" + (" COLLATE NOCASE" if column == "user" else ""))
            params.append(value)
    for word in query.split()[:10]:
        pattern = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append("(" + " OR ".join(f"{column} LIKE ? ESCAPE '\\'" for column in searched) + ")")
        params += [pattern] * len(searched)
    return where, params


def _clause(where: list[str]) -> str:
    return f"WHERE {' AND '.join(where)}" if where else ""


def _searched(view: View | None) -> tuple[str, ...]:
    """Fork feature (operators' Action log): the columns a search looks in; only an admin's entries have an address."""
    return SEARCHED if view is None else tuple(column for column in SEARCHED if column != "peer")


def _entry(row: sqlite3.Row) -> dict[str, Any]:
    if "peer" not in row.keys():  # Fork feature (operators' Action log): the field is left out, not blanked.
        return dict(row)
    return {
        "id": row["id"],
        "at": row["at"],
        "user": row["user"],
        "peer": row["peer"],
        "action": row["action"],
        "node": row["node"],
        "target": row["target"],
        "detail": row["detail"],
        "result": row["result"],
    }


class ActionLog(SQLiteStore):
    tables = ("actions",)

    def __init__(self, path: Path, keep_days: int = 90):
        self.keep_days = keep_days
        self._pruned_at = 0.0
        super().__init__(path)

    def _init(self) -> None:
        # Fork feature (operators' Action log): for action_kinds.view_for's SQL.
        self._db.create_function("for_operators", 1, for_operators, deterministic=True)
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS actions (
                id INTEGER PRIMARY KEY,
                at REAL NOT NULL,
                user TEXT NOT NULL,
                peer TEXT NOT NULL DEFAULT '',
                action TEXT NOT NULL,
                node TEXT NOT NULL DEFAULT '',
                target TEXT NOT NULL DEFAULT '',
                detail TEXT NOT NULL DEFAULT '',
                result TEXT NOT NULL DEFAULT 'done'
            );
            CREATE INDEX IF NOT EXISTS actions_at ON actions (at DESC);
            """
        )
        # Fork feature (action log): files from before results gain the column.
        columns = {row["name"] for row in self._db.execute("PRAGMA table_info(actions)")}
        if "result" not in columns:
            self._db.execute("ALTER TABLE actions ADD COLUMN result TEXT NOT NULL DEFAULT 'done'")
            # Files from before results logged a wrong password as its own action.
            self._db.execute("UPDATE actions SET result = ? WHERE action = 'login failed'", (FAILED,))
        self._db.commit()

    def add(
        self,
        user: str,
        action: str,
        *,
        node: str = "",
        target: str = "",
        detail: str = "",
        peer: str = "",
        result: str = DONE,
        now: float | None = None,
    ) -> None:
        now = time.time() if now is None else now
        # Fork feature (action log): an unknown result is a bug in the caller; never let it pass as done.
        result = result if result in RESULTS else FAILED
        self._db.execute(
            "INSERT INTO actions (at, user, peer, action, node, target, detail, result) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (now, _clip(user, 64), _clip(peer, 64), _clip(action, 64), _clip(node, 32), _clip(target, 64),
             _clip(detail, MAX_DETAIL), result),
        )
        self._db.commit()
        self.prune(now)

    def recent(
        self,
        limit: int = 200,
        before: float | None = None,
        before_id: int | None = None,
        *,
        view: View | None = None,
        **filters: Any,
    ) -> list[dict[str, Any]]:
        """Newest first. Page with the last row's exact ``at`` and ``id``, so equal times are neither repeated nor skipped.

        Fork feature (action log): ``filters`` are those of ``_where``: since, user, action, node, result, query.
        ``view`` is what the reader may see (``action_kinds.view_for``); None is everything, for an admin.
        """
        limit = max(1, min(limit, 1000))
        source, given = view or EVERYTHING
        where, params = _where(searched=_searched(view), **filters)
        if before is not None and before_id is None:
            where.append("at < ?")
            params.append(before)
        elif before is not None:
            where.append("(at < ? OR (at = ? AND id < ?))")
            params += [before, before, before_id]
        rows = self._db.execute(
            f"SELECT * FROM {source} {_clause(where)} ORDER BY at DESC, id DESC LIMIT ?", (*given, *params, limit),
        )
        return [_entry(row) for row in rows.fetchall()]

    def export(self, *, view: View | None = None, **filters: Any) -> Iterator[dict[str, Any]]:
        """Every matching entry, newest first, for a download."""
        source, given = view or EVERYTHING
        where, params = _where(searched=_searched(view), **filters)
        for row in self._db.execute(f"SELECT * FROM {source} {_clause(where)} ORDER BY at DESC, id DESC", (*given, *params)):
            yield _entry(row)

    def choices(self, since: float | None = None, *, view: View | None = None) -> dict[str, list[str]]:
        """The users, actions and nodes seen since ``since``, for the page's filter lists."""
        source, given = view or EVERYTHING
        where, params = _where(since=since)
        found = {}
        for key, column in (("users", "user"), ("actions", "action"), ("nodes", "node")):
            extra = [f"{column} != ''"]
            if column == "user":
                # A name typed at a failed login that matches no account may be a password, so it is not offered.
                extra.append(f"NOT (action = 'login failed' AND detail = '{UNKNOWN_USERNAME}')")
            clause = _clause([*where, *extra])
            select = f"SELECT DISTINCT {column} FROM {source} {clause}"
            if column == "user":
                # Fork feature (usernames in any case): one entry per user. With MAX, SQLite takes the name from the
                # row that has it, so a name as typed at a failed login gives way to the account's own.
                select = f"SELECT user, MAX(action != 'login failed') FROM {source} {clause} GROUP BY user COLLATE NOCASE"
            rows = self._db.execute(f"{select} ORDER BY {column}", (*given, *params))
            found[key] = [row[0] for row in rows]
        return found

    def last_logins(self) -> dict[str, float]:
        """Each account's last successful login, by its username.

        Fork feature (Users tab, #307). Logins from before the account was last added are those of an
        older account of that name, so they don't count.
        """
        rows = self._db.execute(
            """
            SELECT user, MAX(at) FROM actions LEFT JOIN (
                SELECT target AS name, MAX(id) AS added FROM actions WHERE action = 'add user' AND result = ? GROUP BY target
            ) ON name = user
            WHERE action = 'log in' AND result = ? AND id > COALESCE(added, 0) GROUP BY user
            """,
            (DONE, DONE),
        )
        return {row[0]: row[1] for row in rows}

    def prune(self, now: float | None = None) -> int:
        now = time.time() if now is None else now
        if now - self._pruned_at < 3600:
            return 0
        self._pruned_at = now
        cur = self._db.execute("DELETE FROM actions WHERE at < ?", (now - self.keep_days * 86400,))
        self._db.commit()
        return cur.rowcount
