"""Scheduled links (fork feature, #148): what is set up, and the runs in progress.

A scheduled link is a named window (days or one date, a start and an end)
during which one node is linked somewhere and then put back: a hub to an
outside node or another of our hubs, a repeater or partner hub into a hub
or onto an outside node, or a bridge into a hub (GLOSSARY.md, ADR 0005). ``scheduled_links_runner.py``
carries them out.

Times are on the dashboard host's clock, placed by ``schedule.next_run``, so a
time the clocks skip or repeat follows the Schedule dialog's rules. A window
whose end isn't after its start ends the next day; its days are the start's.

A run is a copy of the scheduled link made as it starts, with the links it
dropped. So pausing, editing or removing a scheduled link never touches a run
in progress: it still ends at the time it started with, and puts the node back.
Someone can move the end of that one run (``ScheduledLinkRunner.change_end``, #366),
also together with an edit of the end time (#368).
"""

from __future__ import annotations

import sqlite3
import unicodedata
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import asdict, astuple, dataclass, field, replace
from datetime import date, timedelta, tzinfo
from pathlib import Path
from typing import Any

from .link_alerts import ALERTS, OFF, Say, dump, load
from .schedule import DATE_RE, TIME_RE, local_minute, next_run, next_runs, run_label, when_label
from .schedule_flags import MAX_REASON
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
LEAVING = "leaving"  # the wait is over, so the end goes ahead; still linked
ENDING = "ending"  # dropping the scheduled link and making the old ones again
UNDOING = "undoing"  # the same, after a start that failed
WATCHING = "watching"  # over, but a hub that isn't answering may still have the node from a scheduled link
# What 1.2.0 and before also saved for a run past its end. It is read as WAITING (#365).
_OLD_WAIT = "waiting locally"
# In SQL, a run that keeps bridges in now: from before it dials until its end has dropped the link, or has failed to.
KEEPING = (f"keep_in = 1 AND gone = 0 AND (phase IN ('{STARTING}', '{LINKED}', '{WAITING}', '{_OLD_WAIT}', '{LEAVING}')"
           f" OR phase = '{ENDING}' AND tried IS NULL)")


@dataclass
class ScheduledLink:
    """One scheduled link, as set up.

    ``checked`` is how far its starts have been dealt with: the next start is
    the first one after it. So a start the dashboard missed is found when it
    runs again, and none is ever run twice. None, after a restore, is from now on.

    ``alerts`` are what it says on the air (link_alerts.py), and ``warned`` is the
    start whose warning has been dealt with, so that it never plays twice.
    ``waits`` is a bridge's start that waits for an outside link to end (#320).
    It is still to be made for as long as its window is open.
    ``broken`` is a saved one that is on but can't be read; it counts as off.
    ``keep_in`` is whether bridges are kept in (#319) that its runs would take out of their hubs. On a bridge's own link it
    is whether that one joins its target although it links out, and stays there for the whole window (#321).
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
    alerts: dict[str, Say] = field(default_factory=lambda: load(""))
    warned: float | None = None
    waits: float | None = None
    broken: bool = False
    keep_in: bool = False

    @property
    def waiting(self) -> bool:
        """Whether a start is still to be made that waits for an outside link to end."""
        return self.enabled and None not in (self.waits, self.checked) and self.checked < self.waits

    def keeps_waiting(self, old: ScheduledLink, now: float, zone: tzinfo | None = None) -> bool:
        """Whether the start that waits in ``old`` is still one of this link's, which is edited from it: between the same
        nodes, at that time, in a window that is still open. Nothing came of it yet, so it then goes by the new values."""
        return (old.waiting and (self.node, self.target) == (old.node, old.target)
                and self.next_start(old.waits - 60, zone) == old.waits and self.ends_after(old.waits, zone) > now)

    def next_start(self, after: float, zone: tzinfo | None = None) -> float | None:
        """When it next starts after the minute of ``after``, or None. A window the clocks skip whole has no start."""
        for _ in range(3):
            begins = next_run(self.days, self.date, self.start, after, zone)
            if begins is None or self.ends_after(begins, zone) > begins:
                return begins
            after = begins
        return None

    def starts(self, after: float, before: float, zone: tzinfo | None = None) -> list[float]:
        """Its starts after the minute of ``after`` and before ``before``, soonest first, paused or not: a hub's week
        (#269). As ``next_start`` places them, so a window the clocks skip whole has none."""
        first, last = (local_minute(stamp, zone).date() for stamp in (after, before))
        days = [day for day in (first + timedelta(days=ahead) for ahead in range((last - first).days + 1))
                if (day.isoformat() == self.date if self.date else day.weekday() in self.days)]
        return [begins for begins in next_runs(days, [self.start], after, zone, len(days))
                if begins < before and self.ends_after(begins, zone) > begins]

    def ends_after(self, begins: float, zone: tzinfo | None = None) -> float:
        """When the window that starts at ``begins`` ends."""
        ends = next_run(EVERY_DAY, "", self.end, begins - 60, zone)
        return begins if ends is None else ends

    def settings(self) -> tuple[str | int, ...]:
        """What someone set, in the order the store keeps it: all but whether it is on and how its runs went."""
        return (self.name, self.node, self.target, self.start, self.end, ",".join(map(str, self.days)), self.date, self.owner,
                dump(self.alerts), int(self.keep_in))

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
            "alerts": {which: asdict(say) for which, say in self.alerts.items()},
            "keep_in": self.keep_in,
        }


@dataclass
class Dropped:
    """A link a run dropped or is still to drop, as it was.

    ``gone`` is set once it was seen gone, so one there after that was made by
    someone else. ``back`` is set once the end has dealt with it. ``leaving`` is a
    bridge's link that an unfinished move was to drop (#344): it goes with the
    others, but doesn't come back.
    """

    link: Link
    back: bool = False
    gone: bool = False
    leaving: bool = False

    @property
    def remote(self) -> str:
        """The node at its far end."""
        return self.link.b


@dataclass(frozen=True)
class BridgeDrop:
    """Fork feature (bridges, #224): a bridge the dashboard dropped from its hub (bridge_watch.py).

    ``node`` is the bridge, ``hub`` the hub it left, and ``mode`` and ``permanent`` its link as it was, to dial again
    that way. ``source`` is the hub whose outside link it left for, its own or one joined to it, ``remote`` that
    outside node, and ``at`` when it was dropped.
    """

    node: str
    hub: str
    mode: str
    permanent: bool | None
    source: str
    remote: str
    at: float


@dataclass(frozen=True)
class BridgeKeep:
    """A choice to keep a bridge (``node``) in while one outside link is up (#317): ``remote``, the outside node, and
    ``source``, the hub of ours that dialed it."""

    node: str
    source: str
    remote: str


@dataclass(frozen=True)
class BridgeMove:
    """A bridge (``node``) that the dashboard is moving out of ``hub`` into ``target`` (#344). It is in both from the moment
    the new link is up until the old one is dropped. ``hub_dialed`` and ``target_dialed`` are whether that hub dialed its
    link, rather than the bridge."""

    node: str
    hub: str
    target: str
    hub_dialed: bool = False
    target_dialed: bool = False


@dataclass(frozen=True)
class LateLink:
    """A link of a bridge (``node``) to ``hub`` whose dial was canceled, and which may come up after all, as the command that
    canceled it wasn't taken (#350). ``hub_dialed`` is whether the hub dialed it, rather than the bridge. ``until`` is how long
    it has to show for the first time, 0 once it has. ``stays_out`` is whether the bridge was disconnected since, so that the
    link goes even when it is the bridge's only one."""

    node: str
    hub: str
    hub_dialed: bool
    until: float
    stays_out: bool = False


@dataclass(frozen=True)
class RunLink:
    """An outside link that a hub's run keeps bridges in for (#319): ``remote``, which ``source`` dialed. ``run`` is the
    run's id, ``node`` and ``target`` its own link, through which the outside link reaches other hubs (or which it is),
    and ``owner`` whose choice it is. ``starting`` is whether the run is still making its link."""

    run: int
    node: str
    target: str
    owner: str
    starting: bool
    source: str
    remote: str


@dataclass
class Run:
    """One window in progress, with its own copy of what it needs to end.

    ``made`` is False when the node was already on the target at the start:
    the end then leaves that link. ``gone`` is set once the link the run made
    was seen gone, so one there after that was made by someone else. ``start`` is
    the window's start as its alerts say it, "" in a run from before it was kept. ``tried``
    is when the end first failed. ``window_ends`` is when it was to end before someone first changed that, None until then:
    what it may be moved to goes by it (#366). ``broken`` says what of a saved run can't be
    read, and what comes of that.

    ``unread`` are our hubs that didn't answer as it started: the node may be
    linked to one, and would be in two hubs. With each is whether that link would
    have to come back at the end. It wouldn't when it is an earlier scheduled
    link's: that has to go even when this run is over (``WATCHING``). They are kept apart from the rest
    (``ScheduledLinkStore.hub_read``), since a link made by hand settles one too.

    ``brings`` are the outside links, as (the hub that dialed, the node), that a hub's run keeping bridges in brought to a
    hub as it started: what it keeps in one that comes there later for. Kept apart too, as the bridge watcher ends them.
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
    alerts: dict[str, Say] = field(default_factory=lambda: load(""))
    gone: bool = False
    broken: str = ""
    start: str = ""
    unread: dict[str, bool] = field(default_factory=dict)
    keep_in: bool = False
    brings: list[tuple[str, str]] = field(default_factory=list)
    window_ends: float | None = None

    def remember(self, links: Iterable[Link], leaving: Collection[str] = ()) -> None:
        """Add links being dropped, beside any a start that was cut short or an earlier run had dropped already. Those to
        ``leaving`` don't come back."""
        known = {item.remote: item for item in self.dropped}
        for link in links:
            if link.b in known:
                known[link.b].gone = False  # there again, so to be dropped
            else:
                self.dropped.append(Dropped(link, leaving=link.b in leaving))

    @property
    def unrestored(self) -> list[Dropped]:
        """The links the start dropped that the end has yet to make again."""
        return [item for item in self.dropped if not (item.back or item.leaving)]

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "link": self.link_id, "name": self.name, "node": self.node, "target": self.target,
                "ends": self.ends, "ends_label": run_label(self.ends), "made": self.made,
                "waiting": self.phase == WAITING, "ending": self.phase in (LEAVING, ENDING)}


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
    aren't logged in see it too (#150)."""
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


def starts_during(link: ScheduledLink, begins: float, run: Run, verbs: Verbs) -> bool:
    """Whether a start of ``link`` at ``begins`` would take a node that ``run`` has until its end."""
    return begins < run.ends and bool(seats(link.node, link.target, verbs) & seats(run.node, run.target, verbs))


def validate(link: ScheduledLink, *, others: Sequence[ScheduledLink], runs: Sequence[Run], verbs: Verbs, now: float,
             today: date, zone: tzinfo | None = None, old: ScheduledLink | None = None) -> ScheduledLink:
    """Clean a scheduled link from the API, raising ValueError with a message the page can show.

    ``others`` are every scheduled link but this one, ``runs`` the ones in progress. ``old`` is the link before an edit:
    a one-time one isn't over while its start still waits.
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
    if begins is None and not (old is not None and link.keeps_waiting(old, now, zone)):
        raise ValueError("that date and time has already passed")
    refuse_conflicts(link, [other for other in others if other.enabled], verbs, today)
    for run in runs:
        if begins is not None and starts_during(link, begins, run, verbs):
            raise ValueError(f'It would start while "{run.name}" is still running, until {run_label(run.ends, zone)}')
    return link


class ScheduledLinkStore(SQLiteStore):
    """``scheduled_links.db``: the scheduled links, the runs in progress and the links each run dropped.

    Also the bridges the dashboard dropped from their hubs (``bridge_drops``, #224), which aren't in ``tables``: backups
    from before them are still good. Nor are the choices to keep a bridge in (``bridge_keeps``, #317), the outside
    links that runs keep bridges in for (``run_links``, #319), the moves of bridges to finish (``bridge_moves``, #344),
    the canceled links of bridges that may come up after all (``bridge_late``, #350), and which links of a bridge were told
    to go as its drop was saved, by an Undo (``bridge_told``, #351) or a round (#353).
    """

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
            CREATE TABLE IF NOT EXISTS bridge_drops (
                node TEXT NOT NULL,
                hub TEXT NOT NULL,
                mode TEXT NOT NULL,
                permanent INTEGER,
                source TEXT NOT NULL,
                remote TEXT NOT NULL,
                at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS bridge_keeps (
                node TEXT NOT NULL,
                source TEXT NOT NULL,
                remote TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS bridge_moves (
                node TEXT NOT NULL,
                hub TEXT NOT NULL,
                target TEXT NOT NULL,
                hub_dialed INTEGER NOT NULL,
                target_dialed INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS bridge_late (
                node TEXT NOT NULL,
                hub TEXT NOT NULL,
                hub_dialed INTEGER NOT NULL,
                until REAL NOT NULL,
                stays_out INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS bridge_told (
                node TEXT NOT NULL,
                hub TEXT NOT NULL,
                at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS run_links (
                run INTEGER NOT NULL,
                source TEXT NOT NULL,
                remote TEXT NOT NULL
            );
            """
        )
        # Alerts (#151), and what was seen gone, came later than these tables.
        for table, column in (("links", "alerts TEXT NOT NULL DEFAULT ''"), ("links", "warned REAL"),
                              ("runs", "alerts TEXT NOT NULL DEFAULT ''"), ("runs", "gone INTEGER NOT NULL DEFAULT 0"),
                              ("dropped", "gone INTEGER NOT NULL DEFAULT 0"),
                              ("dropped", "unread INTEGER NOT NULL DEFAULT 0"),
                              ("dropped", "leaving INTEGER NOT NULL DEFAULT 0"),  # #344
                              ("runs", "start TEXT NOT NULL DEFAULT ''"),  # #201
                              ("links", "keep_in INTEGER NOT NULL DEFAULT 0"),  # #319
                              ("runs", "keep_in INTEGER NOT NULL DEFAULT 0"),
                              ("links", "waits REAL"),  # #320
                              ("runs", "window_ends REAL")):  # #366
            if column.split()[0] not in {row["name"] for row in self._db.execute(f"PRAGMA table_info({table})")}:
                self._db.execute(f"ALTER TABLE {table} ADD COLUMN {column}")

    def restore_from(self, path: Path) -> None:
        """Take the scheduled links from a backup, but never its runs.

        Those were in progress when the backup was made. A run in progress now
        stays, so the node it moved is still put back. Starts that passed since
        the backup weren't missed.
        """
        running = self.runs()
        out = self.bridge_drops()  # live too, so they come back
        kept = self.bridge_keeps()  # and so are the choices to keep one in (#317)
        moves = self.bridge_moves()  # and the moves to finish (#344)
        late = self.late_links()  # and the canceled links that may come up (#350)
        told = self.told_to_go()  # and the links that may be going (#351)
        super().restore_from(path)
        with self._db:
            self._db.execute("DELETE FROM dropped")
            self._db.execute("DELETE FROM runs")
            self._db.execute("DELETE FROM run_links")
            self._db.execute("UPDATE links SET checked = NULL")
            for run in running:
                # The backup may have given the id to another link.
                self._write_run(replace(run, link_id=0))
                self._write_apart(run)
            self._db.execute("DELETE FROM bridge_drops")
            for drop in out:
                self._write_bridge_drop(drop)
            self._db.execute("DELETE FROM bridge_keeps")
            self._write_bridge_keeps(kept)
            self._db.execute("DELETE FROM bridge_moves")
            self._write_bridge_moves(moves)
            self._db.execute("DELETE FROM bridge_late")
            self._write_late(late)
            self._db.execute("DELETE FROM bridge_told")
            self._write_told_to_go(told)

    # ---- the scheduled links ----

    @staticmethod
    def _link(row: sqlite3.Row) -> ScheduledLink:
        fields = dict(row)
        try:
            fields["days"] = [int(day) for day in fields["days"].split(",") if day]
            if not all(TIME_RE.fullmatch(clock) for clock in (fields["start"], fields["end"])):
                raise ValueError("no such time")
            if fields["date"]:
                date.fromisoformat(fields["date"])
            if not isinstance(fields["checked"], float | None) or not set(fields["days"]) <= set(EVERY_DAY):
                raise ValueError("no such day")
            fields["alerts"] = load(fields["alerts"])
        except (AttributeError, TypeError, ValueError):
            fields |= {"days": [], "date": "", "alerts": load(""), "broken": bool(fields["enabled"]), "enabled": False}
        fields |= {"enabled": bool(fields["enabled"]), "keep_in": bool(fields["keep_in"])}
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
                "INSERT INTO links (name, node, target, start, end, days, date, owner, alerts, keep_in, checked)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (*link.settings(), now))
        link.id, link.checked = added.lastrowid, now
        return link

    def edited(self, link: ScheduledLink, now: float) -> ScheduledLink:
        """An edited link as ``update`` saves it: turned on, and with a start that waits still waiting unless the edit takes
        it away."""
        old = self.get(link.id)
        waits = old is not None and link.keeps_waiting(old, now)
        return replace(link, enabled=True, checked=old.checked if waits else now, waits=old.waits if waits else None)

    def update(self, link: ScheduledLink, now: float, *runs: Run) -> None:
        """Save an edited link and turn it on again; its last run stays, and a start that waits goes on waiting unless the
        edit takes it away. A warning played already isn't repeated, unless the link is another one now. ``runs`` that
        change with it (#368) are saved too: all of it or nothing."""
        checked = self.edited(link, now).checked
        with self._db:
            self._db.execute(
                "UPDATE links SET name = ?, node = ?, target = ?, start = ?, end = ?, days = ?, date = ?, owner = ?, alerts = ?,"
                " keep_in = ?, checked = ?, warned = CASE WHEN node = ? AND target = ? THEN warned END, enabled = 1 WHERE id = ?",
                (*link.settings(), checked, link.node, link.target, link.id))
            for run in runs:
                self._write_run(run)

    def set_enabled(self, link_id: int, enabled: bool, now: float) -> None:
        """Pause or resume a link; the starts it was paused through weren't missed."""
        with self._db:
            self._db.execute("UPDATE links SET enabled = ?, checked = ? WHERE id = ?", (int(enabled), now, link_id))

    def delete(self, link_id: int) -> None:
        with self._db:
            self._db.execute("DELETE FROM links WHERE id = ?", (link_id,))

    def checked(self, link: ScheduledLink, upto: float) -> None:
        """The link's starts up to ``upto`` are dealt with. A one-time link is done then, and turns itself off.

        One that someone edited, paused, resumed or removed since ``link`` was read is left as they made it.
        """
        with self._db:
            self._checked(link, upto)

    def _checked(self, link: ScheduledLink, upto: float) -> None:
        if self._is(link, link.checked, link.enabled):
            self._db.execute("UPDATE links SET checked = ?, enabled = enabled AND date = '' WHERE id = ?", (upto, link.id))

    def _is(self, link: ScheduledLink, checked: float | None, enabled: bool) -> bool:
        """Whether the saved link is still this one, with ``checked`` as a run left it: whatever a person does changes that."""
        now = self.get(link.id)
        return now is not None and (now.settings(), now.checked, now.enabled) == (link.settings(), checked, enabled)

    def warned(self, link_id: int, begins: float) -> None:
        """The warning of the start at ``begins`` has been dealt with, played or not."""
        with self._db:
            self._db.execute("UPDATE links SET warned = ? WHERE id = ?", (begins, link_id))

    def waits(self, link_id: int, begins: float) -> None:
        """The start at ``begins`` waits for an outside link to end."""
        with self._db:
            self._db.execute("UPDATE links SET waits = ? WHERE id = ?", (begins, link_id))

    def report(self, link_id: int, when: float, result: str) -> None:
        """What last happened to the link, for the list."""
        with self._db:
            self._db.execute("UPDATE links SET last_run = ?, last_result = ? WHERE id = ?", (when, result[:MAX_REASON], link_id))

    # ---- the runs in progress ----

    def runs(self) -> list[Run]:
        dropped: dict[int, list[Dropped]] = {}
        unread: dict[int, dict[str, bool]] = {}
        nodes = {}
        brings: dict[int, list[tuple[str, str]]] = {}
        for row in self._db.execute("SELECT * FROM run_links ORDER BY rowid"):
            brings.setdefault(row["run"], []).append((row["source"], row["remote"]))
        rows = self._db.execute("SELECT * FROM runs ORDER BY id").fetchall()
        for row in rows:
            nodes[row["id"]] = row["node"]
        for row in self._db.execute("SELECT * FROM dropped ORDER BY rowid"):
            if row["unread"]:
                unread.setdefault(row["run"], {})[row["remote"]] = not row["back"]
                continue
            permanent = None if row["permanent"] is None else bool(row["permanent"])
            link = Link(nodes.get(row["run"], ""), row["remote"], row["mode"], permanent, bool(row["up"]))
            dropped.setdefault(row["run"], []).append(Dropped(link, bool(row["back"]), bool(row["gone"]), bool(row["leaving"])))
        return [replace(self._run(row, dropped.get(row["id"], []), unread.get(row["id"], {})), brings=brings.get(row["id"], []))
                for row in rows]

    @staticmethod
    def _run(row: sqlite3.Row, dropped: list[Dropped], unread: dict[str, bool]) -> Run:
        """A run as saved. One whose times can't be read is over: the node must not stay on the target for good."""
        broken = ""
        try:
            alerts = load(row["alerts"])
        except (AttributeError, TypeError, ValueError):
            alerts, broken = {which: Say(OFF) for which in ALERTS}, "its alerts can't be read, so it plays none"
        started, ends, tried, window_ends = (row[key] if isinstance(row[key], float) else None
                                             for key in ("started", "ends", "tried", "window_ends"))
        if started is None or ends is None:
            started, ends, broken = started or 0.0, 0.0, "its times can't be read, so it ends now"
        start = row["start"] if isinstance(row["start"], str) and TIME_RE.fullmatch(row["start"]) else ""
        phase = WAITING if row["phase"] == _OLD_WAIT else row["phase"]
        return Run(row["link"], row["name"], row["node"], row["target"], row["owner"], started, ends, phase,
                   bool(row["made"]), tried, dropped, row["id"], alerts, bool(row["gone"]), broken, start, unread,
                   bool(row["keep_in"]), window_ends=window_ends)

    def under_way(self) -> list[Run]:
        """The runs that aren't over: without those that only watch a silent hub."""
        return [run for run in self.runs() if run.phase != WATCHING]

    def begin(self, link: ScheduledLink, run: Run, earlier: Run | None = None) -> None:
        """Save a run as it starts, in place of an ``earlier`` one whose links it takes over.

        Its start is dealt with from here on, whatever happens next, unless ``defer`` takes that back.
        """
        with self._db:
            self._checked(link, run.started)
            self._write_run(run)
            self._write_apart(run)
            if earlier is not None:
                self._end(earlier)

    def defer(self, link: ScheduledLink, run: Run, earlier: Run | None = None) -> None:
        """Take ``begin`` back: nothing came of the start, so it is still to be made, unless someone changed the link since."""
        with self._db:
            self._end(run)
            if self._is(link, run.started, link.enabled and not link.date):
                self._db.execute("UPDATE links SET checked = ?, enabled = ? WHERE id = ?",
                                 (link.checked, int(link.enabled), link.id))
            if earlier is not None:
                self._write_run(earlier)
                self._write_apart(earlier)
        run.id = None

    def save(self, *runs: Run) -> None:
        """Save where each run is, and every link it has dropped: all of them or none."""
        with self._db:
            for run in runs:
                self._write_run(run)

    def _write_run(self, run: Run) -> None:
        written = self._db.execute(
            "INSERT OR REPLACE INTO runs (id, link, name, node, target, owner, started, ends, phase, made, tried, alerts, gone,"
            " start, keep_in, window_ends) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (run.id, run.link_id, run.name, run.node, run.target, run.owner, run.started, run.ends, run.phase,
             int(run.made), run.tried, dump(run.alerts), int(run.gone), run.start, int(run.keep_in),
             run.window_ends))
        run.id = written.lastrowid
        self._db.execute("DELETE FROM dropped WHERE run = ? AND unread = 0", (run.id,))
        self._db.executemany(
            "INSERT INTO dropped (run, remote, mode, permanent, up, back, gone, leaving) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [(run.id, item.remote, item.link.mode, None if item.link.permanent is None else int(item.link.permanent),
              int(item.link.up), int(item.back), int(item.gone), int(item.leaving)) for item in run.dropped])

    def _write_apart(self, run: Run) -> None:
        """What a run is saved with once, as it isn't the runner alone that ends it."""
        self._db.executemany("INSERT INTO dropped (run, remote, mode, up, back, unread) VALUES (?, ?, '', 0, ?, 1)",
                             [(run.id, hub, int(not comes_back)) for hub, comes_back in run.unread.items()])
        self._db.executemany("INSERT INTO run_links (run, source, remote) VALUES (?, ?, ?)",
                             [(run.id, *link) for link in run.brings])

    def hub_read(self, hub: str, *, node: str = "", run: Run | None = None) -> None:
        """It is known now how ``hub`` and a run's node are linked: that run's, or any run's of ``node``."""
        with self._db:
            self._db.execute(
                "DELETE FROM dropped WHERE unread = 1 AND remote = ? AND run IN (SELECT id FROM runs WHERE id = ? OR node = ?)",
                (hub, run and run.id, node))

    def end(self, run: Run) -> None:
        """The run is over."""
        with self._db:
            self._end(run)

    def _end(self, run: Run) -> None:
        self._db.execute("DELETE FROM dropped WHERE run = ?", (run.id,))
        self._db.execute("DELETE FROM run_links WHERE run = ?", (run.id,))
        self._db.execute("DELETE FROM runs WHERE id = ?", (run.id,))

    # ---- fork feature (bridges, #224): the bridges the dashboard dropped ----

    def bridge_drops(self, *, node: str = "", hub: str = "") -> list[BridgeDrop]:
        """The bridges out of their hubs because the dashboard dropped them: every one, or a bridge's, or a hub's."""
        rows = self._db.execute("SELECT * FROM bridge_drops WHERE ? IN ('', node) AND ? IN ('', hub) ORDER BY rowid",
                                (node, hub))
        return [BridgeDrop(row["node"], row["hub"], row["mode"], None if row["permanent"] is None else bool(row["permanent"]),
                           row["source"], row["remote"], row["at"]) for row in rows]

    def bridge_dropped(self, drop: BridgeDrop, told: Mapping[tuple[str, str], float] | None = None) -> None:
        """Save a bridge's drop before it is sent, in place of any earlier one of that bridge: it goes back to one hub.

        ``told`` has the links to hubs that are told to go with that, and when, as in ``told_to_go`` (#351, #353). They may
        still show after a restart, and so may the bridge's others there from before. Kept until they are seen gone or dialed
        anew (``forget_told``), or the drop is forgotten."""
        with self._db:
            self._write_bridge_drop(drop)
            if told:
                self._db.executemany("DELETE FROM bridge_told WHERE node = ? AND hub = ?", told)
                self._write_told_to_go(told)

    def told_to_go(self) -> dict[tuple[str, str], float]:
        """When each link of a bridge to a hub was told to go as a drop was saved, by a round or an Undo, as (bridge, hub)."""
        return {(row["node"], row["hub"]): row["at"] for row in self._db.execute("SELECT * FROM bridge_told ORDER BY rowid")}

    def forget_told(self, joins: Iterable[tuple[str, str]]) -> None:
        """These links, as (bridge, hub), aren't ones that were told to go any more. Each round asks, so nothing is written
        where none was."""
        if gone := self.told_to_go().keys() & set(joins):
            with self._db:
                self._db.executemany("DELETE FROM bridge_told WHERE node = ? AND hub = ?", gone)

    def _write_told_to_go(self, told: Mapping[tuple[str, str], float]) -> None:
        self._db.executemany("INSERT INTO bridge_told (node, hub, at) VALUES (?, ?, ?)",
                             [(*join, at) for join, at in told.items()])

    def _write_bridge_drop(self, drop: BridgeDrop) -> None:
        self._db.execute("DELETE FROM bridge_drops WHERE node = ?", (drop.node,))
        self._db.execute(
            "INSERT INTO bridge_drops (node, hub, mode, permanent, source, remote, at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (drop.node, drop.hub, drop.mode, None if drop.permanent is None else int(drop.permanent), drop.source,
             drop.remote, drop.at))

    def window_hubs(self, node: str) -> set[str]:
        """The hubs where a bridge's own scheduled link keeps it in now, whatever they link out to (#321): the target of a
        run of its own that is to do so, until its end has dropped the bridge there or has failed to."""
        return {row["target"] for row in self._db.execute(f"SELECT target FROM runs WHERE node = ? AND {KEEPING}", (node,))}

    def run_links(self) -> list[RunLink]:
        """The outside links that hubs' runs keep bridges in for now (#319): each until it has ended, or its run's end has
        dropped the run's own link or has failed to."""
        return [RunLink(row["id"], row["node"], row["target"], row["owner"], row["phase"] == STARTING, row["source"], row["remote"])
                for row in self._db.execute("SELECT runs.id, node, target, owner, phase, source, remote FROM run_links"
                                            f" JOIN runs ON runs.id = run WHERE {KEEPING} ORDER BY run_links.rowid")]

    def end_run_links(self, links: Iterable[RunLink]) -> None:
        """These links ended, so a later one to the same node is one that nobody chose to keep a bridge in for."""
        with self._db:
            self._db.executemany("DELETE FROM run_links WHERE run = ? AND source = ? AND remote = ?",
                                 [(link.run, link.source, link.remote) for link in links])

    def bridge_back(self, node: str, hub: str) -> None:
        """Forget a bridge's drop from a hub: it is back, or someone linked it somewhere else."""
        with self._db:
            if self._db.execute("DELETE FROM bridge_drops WHERE node = ? AND hub = ?", (node, hub)).rowcount:
                self._db.execute("DELETE FROM bridge_told WHERE node = ?", (node,))

    # ---- the choices to keep a bridge in (#317) ----

    def bridge_keeps(self) -> list[BridgeKeep]:
        """Every choice to keep a bridge in for an outside link."""
        return [BridgeKeep(*row) for row in self._db.execute("SELECT node, source, remote FROM bridge_keeps ORDER BY rowid")]

    def keep_bridges(self, keeps: Iterable[BridgeKeep]) -> None:
        """Save these choices, before their link is dialed."""
        with self._db:
            self._write_bridge_keeps(keeps)

    def _write_bridge_keeps(self, keeps: Iterable[BridgeKeep]) -> None:
        for keep in keeps:
            self._delete_bridge_keep(keep)
            self._db.execute("INSERT INTO bridge_keeps (node, source, remote) VALUES (?, ?, ?)",
                             (keep.node, keep.source, keep.remote))

    def _delete_bridge_keep(self, keep: BridgeKeep) -> None:
        self._db.execute("DELETE FROM bridge_keeps WHERE node = ? AND source = ? AND remote = ?",
                         (keep.node, keep.source, keep.remote))

    def forget_keeps(self, keeps: Iterable[BridgeKeep]) -> None:
        """Forget these choices: their links ended, or no longer reach the bridge."""
        with self._db:
            for keep in keeps:
                self._delete_bridge_keep(keep)

    # ---- the moves of bridges (#344) ----

    def bridge_moves(self, *, node: str = "") -> list[BridgeMove]:
        """The moves of bridges whose old link hasn't been seen gone: every one, or a bridge's."""
        rows = self._db.execute("SELECT node, hub, target, hub_dialed, target_dialed FROM bridge_moves "
                                "WHERE ? IN ('', node) ORDER BY rowid", (node,))
        return [BridgeMove(*nodes, bool(hub_dialed), bool(target_dialed)) for *nodes, hub_dialed, target_dialed in rows]

    def save_moves(self, moves: Collection[BridgeMove], *, instead_of: Collection[BridgeMove] = ()) -> None:
        """Save these moves before their dial, in place of any earlier ones of the same bridges and of ``instead_of``."""
        with self._db:
            self._db.executemany("DELETE FROM bridge_moves WHERE node = ?", [(move.node,) for move in (*moves, *instead_of)])
            self._write_bridge_moves(moves)

    def _write_bridge_moves(self, moves: Iterable[BridgeMove]) -> None:
        self._db.executemany("INSERT INTO bridge_moves (node, hub, target, hub_dialed, target_dialed) VALUES (?, ?, ?, ?, ?)",
                             [astuple(move) for move in moves])

    def late_links(self, *, node: str = "") -> list[LateLink]:
        """The canceled links of bridges that may come up after all, or have (#350): every one, or a bridge's."""
        rows = self._db.execute("SELECT node, hub, hub_dialed, until, stays_out FROM bridge_late WHERE ? IN ('', node) "
                                "ORDER BY rowid", (node,))
        return [LateLink(node, hub, bool(hub_dialed), until, bool(stays_out))
                for node, hub, hub_dialed, until, stays_out in rows]

    def save_late(self, links: Iterable[LateLink]) -> None:
        """Save these, each in place of an earlier one of the same bridge and hub."""
        with self._db:
            self._write_late(links)

    def _write_late(self, links: Iterable[LateLink]) -> None:
        for link in links:
            self._delete_late(link.node, link.hub)
            self._db.execute("INSERT INTO bridge_late (node, hub, hub_dialed, until, stays_out) VALUES (?, ?, ?, ?, ?)",
                             astuple(link))

    def _delete_late(self, node: str, hub: str) -> None:
        self._db.execute("DELETE FROM bridge_late WHERE node = ? AND hub = ?", (node, hub))

    def forget_late(self, joins: Iterable[tuple[str, str]]) -> None:
        """No link between these, as (bridge, hub), is a canceled one any more."""
        with self._db:
            for join in joins:
                self._delete_late(*join)

    def forget_move(self, move: BridgeMove) -> None:
        """This move is over: the bridge isn't in both of its hubs."""
        with self._db:
            self._db.execute("DELETE FROM bridge_moves WHERE node = ? AND hub = ? AND target = ?",
                             (move.node, move.hub, move.target))
