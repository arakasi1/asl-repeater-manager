"""import-archive --window (fork feature, arakasi1/sm-elite#91): fill a time window from the activity logs.

The plain import fills only whole days before each store's first record for a node (``Cutoff``). A store
that began recording partway through a day leaves the hours before that unfilled, and a live session
dating back to when its link came up pulls the store's first day earlier still. ``--window FROM..TO``
fills connection history and Last heard with what started in ``[start, end)``, part of a day included,
skipping what the stores already hold:

- Last heard: a log key-up matches a stored row on the same node and source whose time overlaps it,
  give or take ``MARGIN``. The logs have whole seconds, and a link's logged RXKEY often trails the live
  row's start by several seconds while the ends agree.
- Connection history: a log session matches a stored one on the same node and far end whose time
  overlaps it. A session left open (no ``disconnected``) runs on forever, so a live session dating back
  to when its link came up covers the log's copy.

It runs ``plan_sessions`` and ``plan_heard`` with a ``WindowGate`` in place of the whole-day cutoff,
and writes what they plan: the rows, and the sessions' counts by class. The daily key-up totals are
never written: a part-day figure would count as held from then on, and the plain import could never
correct it. Never today, which the service records itself.
"""

from __future__ import annotations

import math
import sqlite3
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, tzinfo
from typing import Any, ClassVar, Generic, TypeVar

from .archive import (HISTORY_DB, SESSIONS_DB, Context, Event, HeardPlan, Plan, SessionsPlan, open_read_only,
                      plan_heard, plan_sessions, plural, window_moment)
from .history import LOCAL, Keyup
from .sessions import CLASSES
from .totals import day_bounds, day_of

# Seconds either side of a log key-up within which a stored row is the same transmission.
MARGIN = 2.0
HEARD_MATCH = "SELECT 1 FROM heard WHERE node = ? AND source = ? AND started <= ? AND ended >= ? LIMIT 1"
SESSION_MATCH = ("SELECT 1 FROM sessions WHERE node = ? AND remote = ? AND connected <= ?"
                 " AND (disconnected IS NULL OR disconnected >= ?) LIMIT 1")


@dataclass(frozen=True)
class Window:
    """``[start, end)`` in epoch seconds, ``end`` clipped to the start of today; ``given_end`` is the end as given."""

    start: float
    end: float
    given_end: float
    tz: tzinfo | None

    @classmethod
    def build(cls, first: str, last: str, tz: tzinfo | None, today: str) -> Window:
        """The window from ``--window``'s text, read in ``tz`` (the days' zone); a blank end is open."""
        start = _instant(first, tz, end=False) if first else -math.inf
        given_end = _instant(last, tz, end=True) if last else math.inf
        return cls(start, min(given_end, day_bounds(today, tz)[0]), given_end, tz)

    @property
    def clipped(self) -> bool:
        """Whether the window as given reached into today, and so was cut short at its start."""
        return self.given_end > self.end

    def holds(self, when: float) -> bool:
        """Whether ``when`` is in the window, as cut short."""
        return self.start <= when < self.end

    def cut_as_today(self, when: float) -> bool:
        """Whether ``when`` was in the window as given but is today (or later), which is left to the service."""
        return self.clipped and self.start <= when < self.given_end and when >= self.end

    def text(self) -> str:
        """The window as given, in the report: ``2026-12-02 00:00 to 2026-12-02 12:00``."""
        start = self.local(self.start) if self.start > -math.inf else "the start of the logs"
        end = self.local(self.given_end) if self.given_end < math.inf else "today"
        return f"{start} to {end}"

    def local(self, when: float) -> str:
        """An instant as the report shows it, in the days' zone."""
        moment = datetime.fromtimestamp(when, self.tz)
        return moment.strftime("%Y-%m-%d %H:%M" if moment.second == 0 else "%Y-%m-%d %H:%M:%S")


def _instant(text: str, tz: tzinfo | None, end: bool) -> float:
    # The wall-clock time is placed in the zone as given, so a DST day keeps its 23 or 25 hours.
    return window_moment(text, end).replace(tzinfo=tz).timestamp()


@dataclass
class WindowGate:
    """A window run's gate: rows that started in the window and that the store doesn't hold.

    It counts the rest: already stored by (node, day), and by node those outside the window or today.
    """

    window: Window
    db: sqlite3.Connection | None
    match: str
    margin: float = 0.0
    stored: Counter[tuple[str, str]] = field(default_factory=Counter)
    outside: Counter[str] = field(default_factory=Counter)
    today: Counter[str] = field(default_factory=Counter)

    def admits(self, node: str, far: str, day: str, started: float, ended: float) -> bool:
        """Whether the row started in the window and the store holds no row it overlaps; counted when not."""
        if not self.window.holds(started):
            (self.today if self.window.cut_as_today(started) else self.outside)[node] += 1
            return False
        # Never clipped to the window: the matching row may start long before it, or just after its end.
        found = self.db is not None and self.db.execute(
            self.match, (node, far, ended + self.margin, started - self.margin)).fetchone() is not None
        if found:
            self.stored[(node, day)] += 1
        return not found

    def close(self) -> None:
        """Close the store, when there is one."""
        if self.db is not None:
            self.db.close()

    def left_alone(self, what: str) -> list[str]:
        """The report's lines for rows outside the window and today's, by node."""
        found = [f"  {node}: {plural(count, what)} outside the window, left alone."
                 for node, count in sorted(self.outside.items())]
        return found + [f"  {node}: {plural(count, what)} today, left to the service."
                        for node, count in sorted(self.today.items())]


def _day_lines(added: Mapping[tuple[str, str], str], stored: Counter[tuple[str, str]], what: str) -> list[str]:
    """Each node's days, each with what is added and how many were already stored."""
    found = []
    for node in sorted({node for node, _day in [*added, *stored]}):
        found.append(f"  {node}:")
        for day in sorted({day for owner, day in [*added, *stored] if owner == node}):
            parts = [added[(node, day)]] if (node, day) in added else []
            if stored[(node, day)]:
                parts.append(f"{plural(stored[(node, day)], what)} already stored, left alone")
            found.append(f"    {day}: {'; '.join(parts)}")
    return found


Row = TypeVar("Row")


@dataclass
class WindowPayload(Generic[Row]):
    """A payload's plan in a window run: what it adds by node and day, and what it skips.

    Subclasses say how to read their rows: each row's node and start, and a day's rows in the report.
    """

    base: Any
    gate: WindowGate
    title: ClassVar[str] = ""
    what: ClassVar[str] = ""

    def enabled(self) -> bool:
        """Whether the payload's store is on."""
        raise NotImplementedError

    def node(self, row: Row) -> str:
        """The node a row is on."""
        raise NotImplementedError

    def started(self, row: Row) -> float:
        """When a row started, which decides its day."""
        raise NotImplementedError

    def describe(self, rows: list[Row]) -> str:
        """A node's rows to add on one day, as the report words them."""
        raise NotImplementedError

    def days(self) -> set[str]:
        """The days that have anything to add."""
        return {day_of(self.started(row), self.base.tz) for row in self.base.rows}

    def lines(self) -> list[str]:
        """The report: each node's days with what is added and what was already stored, then what was left alone."""
        if not self.enabled():
            return self.base.lines()
        by_day: dict[tuple[str, str], list[Row]] = {}
        for row in self.base.rows:
            by_day.setdefault((self.node(row), day_of(self.started(row), self.base.tz)), []).append(row)
        added = {key: self.describe(rows) for key, rows in by_day.items()}
        found = [f"{self.title}:", *_day_lines(added, self.gate.stored, self.what)]
        if not added:
            found.append("  Nothing to add.")
        return found + self.gate.left_alone(self.what) + self.base.notes()

    def apply(self) -> None:
        """Write the planned rows (and for sessions, their counts by class)."""
        self.base.apply()


@dataclass
class WindowSessions(WindowPayload[dict[str, Any]]):
    """The sessions a window run adds, with their counts by class, and those it skips."""

    base: SessionsPlan
    title: ClassVar[str] = "Connection history"
    what: ClassVar[str] = "session"

    def enabled(self) -> bool:
        return self.base.settings.sessions_enabled

    def node(self, row: dict[str, Any]) -> str:
        return row["node"]

    def started(self, row: dict[str, Any]) -> float:
        return row["connected"]

    def describe(self, rows: list[dict[str, Any]]) -> str:
        classes = Counter(row["class"] for row in rows)
        by_class = ", ".join(f"{classes[name]} {name}" for name in CLASSES if classes[name])
        return f"{plural(len(rows), 'session')} ({by_class})"


@dataclass
class WindowHeard(WindowPayload[Keyup]):
    """The Last heard key-ups a window run adds, and those it skips."""

    base: HeardPlan
    title: ClassVar[str] = "Last heard"
    what: ClassVar[str] = "key-up"

    def enabled(self) -> bool:
        return self.base.settings.history_enabled

    def node(self, row: Keyup) -> str:
        return row.node

    def started(self, row: Keyup) -> float:
        return row.started

    def describe(self, rows: list[Keyup]) -> str:
        local = sum(1 for keyup in rows if keyup.source == LOCAL)
        parts = [f"{local} from its own receiver" if local else "",
                 f"{len(rows) - local} from links" if len(rows) > local else ""]
        return f"{plural(len(rows), 'key-up')} ({', '.join(part for part in parts if part)})"


@dataclass
class WindowSummary:
    """The window, what a window run leaves alone, and the recount to run next. Writes nothing itself."""

    window: Window
    days: Sequence[str]

    def lines(self) -> list[str]:
        """The report's closing lines: the window, where it was cut, the totals left alone and the recount."""
        found = [f"Window: {self.window.text()}."]
        if self.window.clipped:
            found.append(f"  Cut short at the start of today ({self.window.local(self.window.end)}): today is left to"
                         " the service.")
        found.append("  Daily totals: key-ups, kerchunks and talk time left alone on every day, since a window may"
                     " cover only part of one. The plain import (without --window) fills whole days before each"
                     " node's first record. Session counts by class follow the sessions added.")
        if self.days:
            found.append(f"  Next: run import-archive --recount {min(self.days)}..{max(self.days)} for the hub"
                         " figures, QSOs and nets on those days.")
        return found

    def apply(self) -> None:
        """Nothing to write."""


def plan_window(context: Context, events: Sequence[Event], first: str, last: str) -> list[Plan]:
    """The plans of a ``--window FROM..TO`` run: connection history, Last heard and the summary.

    The stores are read only while planning, so a dry run may run beside the service.
    """
    data_dir = context.settings.data_dir
    window = Window.build(first, last, context.tz, context.today)
    sessions_gate = WindowGate(window, open_read_only(data_dir / SESSIONS_DB, "sessions"), SESSION_MATCH)
    try:
        heard_gate = WindowGate(window, open_read_only(data_dir / HISTORY_DB, "heard"), HEARD_MATCH, MARGIN)
        try:
            sessions = WindowSessions(plan_sessions(context, events, sessions_gate), sessions_gate)
            heard = WindowHeard(plan_heard(context, events, heard_gate), heard_gate)
        finally:
            heard_gate.close()
    finally:
        sessions_gate.close()
    return [sessions, heard, WindowSummary(window, sorted(sessions.days() | heard.days()))]
