"""Scheduled links (fork feature, arakasi1/sm-elite#148): what is set up, and the runs in progress.

A scheduled link is a named window (days or one date, a start and an end)
during which one node is linked somewhere and then put back: a hub to an
outside node or another of our hubs, or a repeater or partner hub into a hub
or onto an outside node (GLOSSARY.md, ADR 0005). ``scheduled_links_runner.py``
carries them out.

Times are on the dashboard host's clock, placed by ``schedule.next_run``, so a
time the clocks skip or repeat follows the Schedule dialog's rules. A window
whose end isn't after its start ends the next day; its days are the start's.

A run is a copy of the scheduled link made as it starts, with the links it
dropped. So pausing, editing or removing a scheduled link never touches a run
in progress: it still ends at the time it started with, and puts the node back.
"""

from __future__ import annotations

import sqlite3
import unicodedata
from collections.abc import Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta, tzinfo
from pathlib import Path
from typing import Any

from .schedule import DATE_RE, TIME_RE, next_run, run_label, when_label
from .store import SQLiteStore
from .verbs import Link, VerbError, Verbs, find_loop

MAX_LINKS = 100
MAX_NAME = 40
DAY = 24 * 60
EVERY_DAY = list(range(7))

# Where a run is. Each is saved before the commands it stands for are sent, so a restart knows what may have been.
STARTING = "starting"  # taking the node to the target; its old links may or may not be dropped yet
LINKED = "linked"  # on the target until the end
WAITING = "waiting"  # past its end, waiting for a pause on the hub (end_wait.py)
LOCAL_WAIT = "waiting locally"  # the same, listening only to the node's own people
LEAVING = "leaving"  # the wait is over, so the end goes ahead; still linked
ENDING = "ending"  # dropping the scheduled link and making the old ones again
UNDOING = "undoing"  # the same, after a start that failed


@dataclass
class ScheduledLink:
    """One scheduled link, as set up.

    ``checked`` is how far its starts have been dealt with: the next start is
    the first one after it. So a start the dashboard missed is found when it
    runs again, and none is ever run twice. None, after a restore, is from now on.
    """

    name: str
    node: str
    target: str
    start: str
    end: str
    days: list[int]
    owner: str
    date: str = ""
    enabled: bool = True
    id: int | None = None
    checked: float | None = 0.0
    last_run: float | None = None
    last_result: str = ""

    def next_start(self, after: float, zone: tzinfo | None = None) -> float | None:
        """When it next starts after the minute of ``after``, or None. A window the clocks skip whole has no start."""
        for _ in range(3):
            begins = next_run(self.days, self.date, self.start, after, zone)
            if begins is None or self.ends_after(begins, zone) > begins:
                return begins
            after = begins
        return None

    def ends_after(self, begins: float, zone: tzinfo | None = None) -> float:
        """When the window that starts at ``begins`` ends."""
        ends = next_run(EVERY_DAY, "", self.end, begins - 60, zone)
        return begins if ends is None else ends

    def settings(self) -> tuple[str, ...]:
        """What someone set, in the order the store keeps it: all but whether it is on and how its runs went."""
        return (self.name, self.node, self.target, self.start, self.end, ",".join(map(str, self.days)), self.date, self.owner)

    def when(self) -> str:
        """Its days and times in words: "Sun 19:45 to 21:00"."""
        return f"{when_label(self.days, self.date)} {self.start} to {self.end}"

    def as_dict(self, now: float, zone: tzinfo | None = None) -> dict[str, Any]:
        upcoming = self.next_start(now, zone) if self.enabled else None
        return {
            "id": self.id,
            "name": self.name,
            "node": self.node,
            "target": self.target,
            "start": self.start,
            "end": self.end,
            "days": self.days,
            "date": self.date,
            "when": self.when(),
            "owner": self.owner,
            "enabled": self.enabled,
            "last_run": self.last_run,
            "last_result": self.last_result,
            "next_run": upcoming,
            "next_run_label": "" if upcoming is None else run_label(upcoming, zone),
        }


@dataclass
class Dropped:
    """A link a run dropped, as it was. ``back`` is set once the end has dealt with it."""

    link: Link
    back: bool = False

    @property
    def remote(self) -> str:
        """The node at its far end."""
        return self.link.b


@dataclass
class Run:
    """One window in progress, with its own copy of what it needs to end.

    ``made`` is False when the node was already on the target at the start:
    the end then leaves that link. ``tried`` is when the end first failed.
    """

    link_id: int
    name: str
    node: str
    target: str
    owner: str
    started: float
    ends: float
    phase: str = STARTING
    made: bool = True
    tried: float | None = None
    dropped: list[Dropped] = field(default_factory=list)
    id: int | None = None

    def remember(self, links: Iterable[Link]) -> None:
        """Add links being dropped, beside any a start that was cut short had dropped already."""
        known = {item.remote for item in self.dropped}
        self.dropped += [Dropped(link) for link in links if link.b not in known]

    def as_dict(self) -> dict[str, Any]:
        return {"link": self.link_id, "name": self.name, "node": self.node, "target": self.target,
                "ends": self.ends, "ends_label": run_label(self.ends), "made": self.made,
                "waiting": self.phase in (WAITING, LOCAL_WAIT)}


def next_on_hubs(links: Iterable[ScheduledLink], hubs: Collection[str], now: float,
                 zone: tzinfo | None = None) -> dict[str, tuple[float, ScheduledLink]]:
    """The next scheduled link to start on each hub, whichever end of it the hub is, and when; hubs with none left out.

    Read from what is set up and the clock alone, never from the runs: whoever may know only what is planned can't tell
    from it whether a start worked. Of two at one time, the first by name.
    """
    found: dict[str, tuple[float, ScheduledLink]] = {}
    for link in links:
        begins = link.next_start(now, zone) if link.enabled else None
        if begins is None:
            continue
        for hub in {link.node, link.target} & set(hubs):
            if hub not in found or (begins, link.name) < (found[hub][0], found[hub][1].name):
                found[hub] = (begins, link)
    return found


# ---- checks when one is saved ----


def clean_name(name: str) -> str:
    """The name on one line, without characters that don't show or that turn the text around them, as people who
    aren't logged in see it too (arakasi1/sm-elite#150)."""
    return " ".join("".join(" " if unicodedata.category(ch)[0] == "C" else ch for ch in name).split())


def seats(node: str, target: str, verbs: Verbs) -> set[str]:
    """The nodes that can be in only one scheduled link at a time while ``node`` is linked to ``target``.

    The node itself, since its dialed-out links are what is replaced. Not the
    target: several nodes may join one hub at once. But a partner hub sits in one
    hub at a time, so linking one of our hubs to it takes its place too.
    """
    return {node} | ({target} if target in verbs.partner_hubs and node in verbs.hubs else set())


def _windows(link: ScheduledLink, around: Iterable[date]) -> Iterator[tuple[int, int]]:
    """The link's windows that start on these days or the day before or after, as minutes of the calendar."""
    once = date.fromisoformat(link.date) if link.date else None
    begins, ends = (int(clock[:2]) * 60 + int(clock[3:]) for clock in (link.start, link.end))
    length = (ends - begins) % DAY
    for day in sorted({day + timedelta(days=step) for day in around for step in (-1, 0, 1)}):
        if day == once if once else day.weekday() in link.days:
            first = day.toordinal() * DAY + begins
            yield first, first + length


def refuse_conflicts(link: ScheduledLink, others: Sequence[ScheduledLink], verbs: Verbs, today: date) -> None:
    """Raise ValueError, naming the other, when ``link`` would overlap another on its node or close a loop with them.

    ``others`` are the ones that are on. Windows that only touch don't overlap.
    """
    if link.date:
        days = {date.fromisoformat(link.date)}
    else:
        # A week stands for every week, plus the days round each one-time link.
        days = {today + timedelta(days=ahead) for ahead in range(7)}
        for other in others:
            if other.date:
                days |= {date.fromisoformat(other.date) + timedelta(days=step) for step in (-1, 0, 1)}
    mine = list(_windows(link, days))
    theirs = [(other, list(_windows(other, days))) for other in others]
    ours = seats(link.node, link.target, verbs)
    for other, windows in theirs:
        shared = ours & seats(other.node, other.target, verbs)
        if shared and any(first < last and begins < ends for begins, last in mine for first, ends in windows):
            name = verbs.name(link.node if link.node in shared else min(shared))
            raise ValueError(f'It overlaps "{other.name}" ({other.when()}), which also links {name}')
    joins = Link(link.node, link.target)
    for begins, last in mine:
        # What is linked together changes only as a window starts, so those are the moments to check.
        starts = {begins} | {first for _, windows in theirs for first, _ends in windows if begins < first < last}
        for moment in sorted(starts):
            beside = [(other, Link(other.node, other.target)) for other, windows in theirs
                      if any(first <= moment < ends for first, ends in windows)]
            try:
                verbs.refuse_loop([joins], [planned for _, planned in beside])
            except VerbError as exc:
                loop = set(find_loop(joins, [planned for _, planned in beside if {planned.a, planned.b} <= set(verbs.hubs)]))
                names = " and ".join(dict.fromkeys(f'"{other.name}"' for other, planned in beside
                                                   if {planned.a, planned.b} <= loop))
                raise ValueError(f"{exc}, with {names} at the same time") from exc


def validate(link: ScheduledLink, *, others: Sequence[ScheduledLink], runs: Sequence[Run], verbs: Verbs, now: float,
             today: date, zone: tzinfo | None = None) -> ScheduledLink:
    """Clean a scheduled link from the API, raising ValueError with a message the page can show.

    ``others`` are every scheduled link but this one, ``runs`` the ones in progress.
    Who may link these nodes is the caller's to check (``Verbs.allows``).
    """
    link.name = clean_name(link.name)
    if not link.name:
        raise ValueError("give it a name")
    if len(link.name) > MAX_NAME:
        raise ValueError(f"keep the name to {MAX_NAME} characters")
    for clock, what in ((link.start, "start"), (link.end, "end")):
        if not TIME_RE.fullmatch(clock):
            raise ValueError(f"pick {'a' if what == 'start' else 'an'} {what} time")
    if link.start == link.end:
        raise ValueError("the end has to be at another time than the start")
    link.date = link.date.strip()
    if link.date:
        try:
            once = date.fromisoformat(link.date) if DATE_RE.fullmatch(link.date) else None
        except ValueError:
            once = None
        if once is None:
            raise ValueError("pick a date")
        link.days = []
    else:
        link.days = sorted({day for day in link.days if type(day) is int and 0 <= day <= 6})
        if not link.days:
            raise ValueError("pick at least one day, or a single date")
    begins = link.next_start(now, zone)
    if begins is None:
        raise ValueError("that date and time has already passed")
    refuse_conflicts(link, [other for other in others if other.enabled], verbs, today)
    for run in runs:
        if begins < run.ends and seats(link.node, link.target, verbs) & seats(run.node, run.target, verbs):
            raise ValueError(f'It would start while "{run.name}" is still running, until {run_label(run.ends, zone)}')
    return link


class ScheduledLinkStore(SQLiteStore):
    """``scheduled_links.db``: the scheduled links, the runs in progress and the links each run dropped."""

    tables = ("links", "runs", "dropped")

    def _init(self) -> None:
        # AUTOINCREMENT: a run outlives a removed link, and must not pass to a new one with its id.
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS links (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                node TEXT NOT NULL,
                target TEXT NOT NULL,
                start TEXT NOT NULL,
                end TEXT NOT NULL,
                days TEXT NOT NULL,
                date TEXT NOT NULL DEFAULT '',
                owner TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                checked REAL,
                last_run REAL,
                last_result TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                link INTEGER NOT NULL,
                name TEXT NOT NULL,
                node TEXT NOT NULL,
                target TEXT NOT NULL,
                owner TEXT NOT NULL,
                started REAL NOT NULL,
                ends REAL NOT NULL,
                phase TEXT NOT NULL,
                made INTEGER NOT NULL,
                tried REAL
            );
            CREATE TABLE IF NOT EXISTS dropped (
                run INTEGER NOT NULL,
                remote TEXT NOT NULL,
                mode TEXT NOT NULL,
                permanent INTEGER,
                up INTEGER NOT NULL,
                back INTEGER NOT NULL DEFAULT 0
            );
            """
        )

    def restore_from(self, path: Path) -> None:
        """Take the scheduled links from a backup, but never its runs.

        Those were in progress when the backup was made. A run in progress now
        stays, so the node it moved is still put back. Starts that passed since
        the backup weren't missed.
        """
        running = self.runs()
        super().restore_from(path)
        with self._db:
            self._db.execute("DELETE FROM dropped")
            self._db.execute("DELETE FROM runs")
            self._db.execute("UPDATE links SET checked = NULL")
            for run in running:
                # The backup may have given the id to another link.
                self._write_run(replace(run, link_id=0))

    # ---- the scheduled links ----

    @staticmethod
    def _link(row: sqlite3.Row) -> ScheduledLink:
        fields = dict(row)
        fields["days"] = [int(day) for day in fields["days"].split(",") if day]
        fields["enabled"] = bool(fields["enabled"])
        return ScheduledLink(**fields)

    def links(self) -> list[ScheduledLink]:
        return [self._link(row) for row in self._db.execute("SELECT * FROM links ORDER BY date != '', date, start, name, id")]

    def get(self, link_id: int) -> ScheduledLink | None:
        row = self._db.execute("SELECT * FROM links WHERE id = ?", (link_id,)).fetchone()
        return None if row is None else self._link(row)

    def add(self, link: ScheduledLink, now: float) -> ScheduledLink:
        if self._db.execute("SELECT COUNT(*) FROM links").fetchone()[0] >= MAX_LINKS:
            raise ValueError(f"there are already {MAX_LINKS} scheduled links")
        with self._db:
            added = self._db.execute(
                "INSERT INTO links (name, node, target, start, end, days, date, owner, checked)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (*link.settings(), now))
        link.id, link.checked = added.lastrowid, now
        return link

    def update(self, link: ScheduledLink, now: float) -> None:
        """Save an edited link and turn it on again; its last run stays."""
        with self._db:
            self._db.execute(
                "UPDATE links SET name = ?, node = ?, target = ?, start = ?, end = ?, days = ?, date = ?, owner = ?,"
                " checked = ?, enabled = 1 WHERE id = ?", (*link.settings(), now, link.id))

    def set_enabled(self, link_id: int, enabled: bool, now: float) -> None:
        """Pause or resume a link; the starts it was paused through weren't missed."""
        with self._db:
            self._db.execute("UPDATE links SET enabled = ?, checked = ? WHERE id = ?", (int(enabled), now, link_id))

    def delete(self, link_id: int) -> None:
        with self._db:
            self._db.execute("DELETE FROM links WHERE id = ?", (link_id,))

    def checked(self, link: ScheduledLink, upto: float) -> None:
        """The link's starts up to ``upto`` are dealt with. A one-time link is done then, and turns itself off."""
        with self._db:
            self._checked(link, upto)

    def _checked(self, link: ScheduledLink, upto: float) -> None:
        self._db.execute("UPDATE links SET checked = ?, enabled = enabled AND date = '' WHERE id = ?", (upto, link.id))

    def report(self, link_id: int, when: float, result: str) -> None:
        """What last happened to the link, for the list."""
        with self._db:
            self._db.execute("UPDATE links SET last_run = ?, last_result = ? WHERE id = ?", (when, result[:300], link_id))

    # ---- the runs in progress ----

    def runs(self) -> list[Run]:
        dropped: dict[int, list[Dropped]] = {}
        nodes = {}
        rows = self._db.execute("SELECT * FROM runs ORDER BY id").fetchall()
        for row in rows:
            nodes[row["id"]] = row["node"]
        for row in self._db.execute("SELECT * FROM dropped ORDER BY rowid"):
            permanent = None if row["permanent"] is None else bool(row["permanent"])
            link = Link(nodes.get(row["run"], ""), row["remote"], row["mode"], permanent, bool(row["up"]))
            dropped.setdefault(row["run"], []).append(Dropped(link, bool(row["back"])))
        return [
            Run(row["link"], row["name"], row["node"], row["target"], row["owner"], row["started"], row["ends"],
                row["phase"], bool(row["made"]), row["tried"], dropped.get(row["id"], []), row["id"])
            for row in rows
        ]

    def begin(self, link: ScheduledLink, run: Run) -> None:
        """Save a run as it starts. Its start is dealt with from here on, whatever happens next."""
        with self._db:
            self._checked(link, run.started)
            self._write_run(run)

    def save(self, run: Run) -> None:
        """Save where the run is, and every link it has dropped."""
        with self._db:
            self._write_run(run)

    def _write_run(self, run: Run) -> None:
        written = self._db.execute(
            "INSERT OR REPLACE INTO runs (id, link, name, node, target, owner, started, ends, phase, made, tried)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (run.id, run.link_id, run.name, run.node, run.target, run.owner, run.started, run.ends, run.phase,
             int(run.made), run.tried))
        run.id = written.lastrowid
        self._db.execute("DELETE FROM dropped WHERE run = ?", (run.id,))
        self._db.executemany(
            "INSERT INTO dropped (run, remote, mode, permanent, up, back) VALUES (?, ?, ?, ?, ?, ?)",
            [(run.id, item.remote, item.link.mode, None if item.link.permanent is None else int(item.link.permanent),
              int(item.link.up), int(item.back)) for item in run.dropped])

    def end(self, run: Run) -> None:
        """The run is over."""
        with self._db:
            self._db.execute("DELETE FROM dropped WHERE run = ?", (run.id,))
            self._db.execute("DELETE FROM runs WHERE id = ?", (run.id,))
