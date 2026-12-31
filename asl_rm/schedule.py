"""Scheduled node actions: link at net time, drop afterwards, play an announcement.

Jobs repeat weekly on the chosen days, or run once on a date, at a time on
the dashboard host's clock. A one-time job turns itself off after it runs. A job
runs with the permissions its owner has at run time, so removing or
restricting the owner stops their jobs.
"""

from __future__ import annotations

import json  # Fork feature (messages with blanks)
import re
import sqlite3
import time
from collections.abc import Iterable  # Fork feature (scheduled messages)
from dataclasses import dataclass, field
from datetime import MAXYEAR, date, datetime, timedelta, tzinfo  # Fork feature (next run): MAXYEAR
from typing import Any

from .commands import NODE_RE
from .monthly import Monthly, load as load_monthly  # Fork feature (monthly messages)
from .schedule_flags import MAX_REASON, ScheduleFlags  # Fork feature (failure flags)
from .store import SQLiteStore

ACTIONS = {
    "move": "Link to",  # Fork feature (scheduled verbs): first named Move, so stored as one
    "connect": "Connect",
    "monitor": "Monitor",
    "local_monitor": "Local monitor",
    "disconnect": "Disconnect",
    "remove": "Remove from hub",  # Fork feature (scheduled verbs)
    "disconnect_all": "Disconnect all",
    "play": "Play sound",
    "command": "Command",
}
LINK_ACTIONS = {"connect", "monitor", "local_monitor", "disconnect"}
# Fork feature (scheduled verbs): only on sites with node roles; schedule_verbs.py carries them out.
VERB_ACTIONS = {"move", "remove"}
DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
TIME_RE = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
MAX_JOBS = 100
CATCH_UP_MINUTES = 5
MAX_GAP_MINUTES = 120
# Fork feature (scheduled messages): how far ahead a job's next runs are looked for. The rarest repeat, the 31st
# of a month, comes 7 times a year, which is as many as a page asks for: a year and some days hold the next 7 of any.
LOOK_AHEAD_DAYS = 400
# When a play goes out: once nobody is talking, or at its time all the same. Only on sites with node roles (#371).
POLITE, PRIORITY = "polite", "priority"


@dataclass
class Job:
    node: str
    action: str
    at: str
    days: list[int]
    owner: str
    target: str = ""
    permanent: bool = False
    sound: str = ""
    scope: str = "local"
    template: str = ""
    note: str = ""
    date: str = ""
    enabled: bool = True
    id: int | None = None
    created: float = field(default_factory=time.time)
    last_run: float | None = None
    last_result: str = ""
    # Fork feature (scheduled messages): more times on the same days, all later than ``at``, and the last date it runs on.
    more_times: list[str] = field(default_factory=list)
    until: str = ""
    monthly: Monthly | None = None  # Fork feature (monthly messages): in place of days and date
    # What was filled in for the message it plays, by the blank's name.
    words: dict[str, str] = field(default_factory=dict)
    mode: str = POLITE

    def as_dict(self, now: float | None = None, zone: tzinfo | None = None) -> dict[str, Any]:
        # Fork feature (next run).
        upcoming = None
        if self.enabled:
            upcoming = self.next_run(time.time() if now is None else now, zone)
        return {
            "id": self.id,
            "node": self.node,
            "action": self.action,
            "action_label": ACTIONS.get(self.action, self.action),
            "at": self.at,
            "days": self.days,
            "days_label": self.days_words(),  # Fork feature (monthly messages)
            "date": self.date,
            "owner": self.owner,
            "target": self.target,
            "permanent": self.permanent,
            "sound": self.sound,
            "scope": self.scope,
            "template": self.template,
            "note": self.note,
            "enabled": self.enabled,
            "last_run": self.last_run,
            "last_result": self.last_result,
            "next_run": upcoming,
            "next_run_label": "" if upcoming is None else run_label(upcoming, zone),
            # When it runs, where the fields above can't say it all.
            **({} if self.plain else {"when": self.when()}),
            **({"words": self.words} if self.words else {}),
            **({} if self.mode == POLITE else {"mode": self.mode}),
        }

    def runs_at(self, moment: datetime) -> bool:
        # Fork feature (scheduled messages): by the one rule below.
        return self.enabled and moment.strftime("%H:%M") in self.times and self.runs_on(moment.date())

    # Fork feature (scheduled messages): the one rule for when a job runs. ``runs_at`` and ``next_runs`` both go by it, so
    # the dates a page shows are those it runs on. A new kind of repeat goes in runs_on, when and plain.

    @property
    def times(self) -> list[str]:
        return [self.at, *self.more_times]

    @property
    def plain(self) -> bool:
        """Whether ``at``, ``days`` and ``date`` say all there is, which is all the Schedule dialog's form can edit. Nor has it
        a field for the words of a message with blanks."""
        return not self.more_times and not self.until and not self.monthly and not self.words

    def runs_on(self, day: date) -> bool:
        if self.date:
            return day.isoformat() == self.date
        if self.until and day.isoformat() > self.until:
            return False
        return self.monthly.runs_on(day) if self.monthly else day.weekday() in self.days

    def next_runs(self, now: float, zone: tzinfo | None = None, count: int = 1) -> list[float]:
        """Epoch seconds of the first ``count`` runs after the minute of ``now``, paused or not; fewer when it ends before."""
        if self.date:
            days: Iterable[date] = [date.fromisoformat(self.date)]
        else:
            today = local_minute(now, zone).date()
            days = filter(self.runs_on, (today + timedelta(days=ahead) for ahead in range(LOOK_AHEAD_DAYS)))
        return next_runs(days, self.times, now, zone, count)

    def next_run(self, now: float, zone: tzinfo | None = None) -> float | None:
        return next(iter(self.next_runs(now, zone)), None)

    def when(self) -> str:
        """When it runs, in words: "Mon Wed at 12:00 and 18:00, until Thu Dec 31, 2026"."""
        times = " and ".join(filter(None, [", ".join(self.times[:-1]), self.times[-1]]))
        ends = f", until {day_label(self.until)}" if self.until else ""
        comma = "," if self.monthly and self.monthly.before else ""  # "3rd Wednesday, 1 day before, at 12:00"
        return f"{self.days_words()}{comma} at {times}{ends}"

    def days_words(self) -> str:
        return self.monthly.label() if self.monthly else when_label(self.days, self.date)


def when_label(days: list[int], once: str = "") -> str:
    if once:
        day = date.fromisoformat(once)
        return f"Once, {DAY_NAMES[day.weekday()]} {day:%b} {day.day}, {day.year}"
    return days_label(days)


def day_label(day: str) -> str:
    """Fork feature (scheduled messages): "Thu Dec 31, 2026"."""
    found = date.fromisoformat(day)
    return f"{DAY_NAMES[found.weekday()]} {found:%b} {found.day}, {found.year}"


def days_label(days: list[int]) -> str:
    if sorted(days) == list(range(7)):
        return "Every day"
    if sorted(days) == list(range(5)):
        return "Weekdays"
    if sorted(days) == [5, 6]:
        return "Weekends"
    return " ".join(DAY_NAMES[day] for day in sorted(days))


def validate(job: Job, *, nodes: list[str], commands: set[str], sounds: set[str], today: date | None = None,
             verbs: bool = False) -> Job:
    """Clean a job from the API, raising ValueError with a message the page can show.

    ``verbs`` is whether the site has node roles, and so the manager verbs Link to and Remove from hub, and Polite or Priority.
    """
    if job.node not in nodes:
        raise ValueError("pick one of this server's nodes")
    if job.action not in ACTIONS or (job.action in VERB_ACTIONS and not verbs):  # Fork feature (scheduled verbs)
        raise ValueError("pick an action")
    if not TIME_RE.fullmatch(job.at):
        raise ValueError("pick a time")
    job.date = job.date.strip()
    if job.monthly:  # Fork feature (monthly messages)
        if job.date or job.days:
            raise ValueError("pick one way to repeat")
    elif job.date:
        try:
            once = date.fromisoformat(job.date) if DATE_RE.fullmatch(job.date) else None
        except ValueError:
            once = None
        if once is None:
            raise ValueError("pick a date")
        if once < (today or date.today()):
            raise ValueError("that date has already passed")
        job.days = []
    else:
        days = sorted({int(day) for day in job.days if isinstance(day, int) and not isinstance(day, bool) and 0 <= day <= 6})
        if not days:
            raise ValueError("pick at least one day, or a date for a one-time action")
        job.days = days
    job.target = job.target.strip()
    if job.action in LINK_ACTIONS | VERB_ACTIONS:  # Fork feature (scheduled verbs): those have a target too.
        if not NODE_RE.fullmatch(job.target):
            raise ValueError("the target must be a node number")
        if job.target == job.node:
            raise ValueError("a node cannot link to itself")
    elif job.action == "command":
        if job.template not in commands:
            raise ValueError("pick a command from commands.ini")
        if "%" in job.template and not NODE_RE.fullmatch(job.target):
            raise ValueError("this command needs a target node number")
        if "%" not in job.template:
            job.target = ""
    else:
        job.target = ""
    if job.action == "play":
        if job.sound not in sounds:
            raise ValueError("pick a saved sound")
        if job.scope not in {"local", "links"}:
            raise ValueError("pick where to play it")
        if verbs and job.mode not in (POLITE, PRIORITY):
            raise ValueError("pick polite or priority")
    else:
        job.sound = ""
        job.scope = "local"
    if job.action != "play" or not verbs:
        job.mode = POLITE
    if job.action != "command":
        job.template = ""
    job.permanent = bool(job.permanent) and job.action in {"connect", "monitor", "local_monitor"}
    job.note = " ".join(job.note.split())[:80]
    return job


def local_minute(stamp: float, zone: tzinfo | None = None) -> datetime:
    """Naive wall-clock time for an epoch second; ``fold`` is 1 in a repeated hour."""
    return datetime.fromtimestamp(stamp, zone).replace(tzinfo=None)


def next_shown(at: str, now: float, within: float, zone: tzinfo | None = None) -> float | None:
    """When the clock next shows ``at`` (HH:MM) after the minute of ``now``, at most ``within`` seconds from now, or None.

    Not ``next_run``, which says when something that repeats runs as the clocks change. Someone who gives a time now means
    the one they will see: the second one too while an hour is repeated, and never one that the clocks skip.
    """
    this_minute = int(now // 60) * 60
    return next((float(stamp) for stamp in range(this_minute + 60, int(now + within) + 1, 60)
                 if f"{local_minute(stamp, zone):%H:%M}" == at), None)


def due_minutes(last: float | datetime, now: float | datetime, zone: tzinfo | None = None) -> list[datetime]:
    """Local minutes to run for the whole minutes after ``last`` up to ``now``, oldest first.

    ``last`` and ``now`` are epoch seconds (``datetime`` is accepted and converted),
    so a clock that goes back finds nothing new and catch-up covers at most a few
    real minutes. When clocks fall back the repeated hour is skipped, since it
    already ran; when they spring forward the local minutes that never happen run
    together at the gap.
    """
    if isinstance(last, datetime):
        last = last.timestamp()
    if isinstance(now, datetime):
        now = now.timestamp()
    end = int(now // 60) * 60
    stamp = max(int(last // 60) * 60 + 60, end - (CATCH_UP_MINUTES - 1) * 60)
    found = []
    while stamp <= end:
        moment = local_minute(stamp, zone)
        if not moment.fold:
            gap = moment - local_minute(stamp - 60, zone)
            if timedelta(minutes=1) < gap <= timedelta(minutes=MAX_GAP_MINUTES + 1):
                skipped = moment - gap + timedelta(minutes=1)
                while skipped < moment:
                    found.append(skipped)
                    skipped += timedelta(minutes=1)
            found.append(moment)
        stamp += 60
    return found


def next_run(days: list[int], once: str, at: str, now: float, zone: tzinfo | None = None) -> float | None:
    """Fork feature (next run): epoch second of the first run after the minute of ``now``, or None.

    Runs are weekly on ``days``, or on the date ``once`` when it is set, at ``at``
    (HH:MM). ``due_minutes`` confirms the minute, so a time the clocks skip or
    repeat is placed where the scheduler really runs it.
    """
    today = local_minute(now, zone).date()
    # Two weeks: today's time may have passed, and a zone can skip a whole day.
    dates = [date.fromisoformat(once)] if once else [today + timedelta(days=ahead) for ahead in range(15)]
    return next(iter(next_runs((day for day in dates if once or day.weekday() in days), [at], now, zone)), None)


def next_runs(days: Iterable[date], times: list[str], now: float, zone: tzinfo | None = None, count: int = 1) -> list[float]:
    """Fork feature (scheduled messages): epoch seconds of the first ``count`` runs after the minute of ``now``, at each of
    ``times`` on each of ``days``, both soonest first. Times that run in the same minute, as two the clocks skip do, are
    one run."""
    this_minute = int(now // 60) * 60
    found: list[float] = []
    for day in days:
        if day.year == MAXYEAR:  # Zone math can pass the last year.
            continue
        for at in times:
            hour, minute = map(int, at.split(":"))
            ran = _ran_at(datetime(day.year, day.month, day.day, hour, minute), this_minute, zone)
            if ran is not None and ran not in found:
                found.append(ran)
        if len(found) >= count:
            break
    return found[:count]


def _ran_at(wanted: datetime, this_minute: int, zone: tzinfo | None) -> float | None:
    """The epoch second in which the local minute ``wanted`` runs, when that is after ``this_minute``."""
    try:
        stamp = int(wanted.replace(tzinfo=zone).timestamp())
        # A skipped time reads as up to the gap's length after the minute it runs in.
        for ran in range(stamp, max(this_minute, stamp - (MAX_GAP_MINUTES + 1) * 60), -60):
            if wanted in due_minutes(ran - 60, ran, zone):
                return float(ran)
    except (OverflowError, ValueError, OSError):
        pass  # Further ahead than this host's clock can hold (32-bit systems stop at 2038).
    return None


def run_label(stamp: float, zone: tzinfo | None = None) -> str:
    """Fork feature (next run): "Sun Dec 20, 19:45 MST", in the zone in force at that moment."""
    moment = datetime.fromtimestamp(stamp, zone).astimezone(zone)
    return f"{DAY_NAMES[moment.weekday()]} {moment:%b} {moment.day}, {moment:%H:%M} {moment.tzname() or ''}".rstrip()


class ScheduleStore(SQLiteStore):
    tables = ("jobs",)

    def _init(self) -> None:
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY,
                node TEXT NOT NULL,
                action TEXT NOT NULL,
                at TEXT NOT NULL,
                days TEXT NOT NULL,
                owner TEXT NOT NULL,
                target TEXT NOT NULL DEFAULT '',
                permanent INTEGER NOT NULL DEFAULT 0,
                sound TEXT NOT NULL DEFAULT '',
                scope TEXT NOT NULL DEFAULT 'local',
                template TEXT NOT NULL DEFAULT '',
                note TEXT NOT NULL DEFAULT '',
                date TEXT NOT NULL DEFAULT '',
                enabled INTEGER NOT NULL DEFAULT 1,
                created REAL NOT NULL,
                last_run REAL,
                last_result TEXT NOT NULL DEFAULT ''
            );
            """
        )
        columns = {row["name"] for row in self._db.execute("PRAGMA table_info(jobs)")}
        # '' is what a job from before has, so it runs as it did.
        for added in ("date", "more_times", "until", "monthly", "words", "mode"):
            if added not in columns:
                self._db.execute(f"ALTER TABLE jobs ADD COLUMN {added} TEXT NOT NULL DEFAULT ''")
        self._db.commit()
        # Fork feature (scheduled messages): an id isn't given out again while the service runs. A play that waits for a
        # quiet moment goes by its job's id, and would otherwise take the next job added for the one removed meanwhile.
        highest = self._db.execute("SELECT COALESCE(MAX(id), 0) FROM jobs").fetchone()[0]
        self._last_id = max(getattr(self, "_last_id", 0), highest)
        self.flags = ScheduleFlags(self._db)  # Fork feature (failure flags)

    def _job(self, row: sqlite3.Row) -> Job:
        return Job(
            id=row["id"],
            node=row["node"],
            action=row["action"],
            at=row["at"],
            days=[int(day) for day in row["days"].split(",") if day],
            owner=row["owner"],
            target=row["target"],
            permanent=bool(row["permanent"]),
            sound=row["sound"],
            scope=row["scope"],
            template=row["template"],
            note=row["note"],
            date=row["date"],
            enabled=bool(row["enabled"]),
            created=row["created"],
            last_run=row["last_run"],
            last_result=row["last_result"],
            # Fork feature (scheduled messages): the columns _init adds for them.
            more_times=[at for at in row["more_times"].split(",") if at],
            until=row["until"],
            monthly=load_monthly(row["monthly"]),
            words=json.loads(row["words"] or "{}"),
            mode=PRIORITY if row["mode"] == PRIORITY else POLITE,
        )

    def jobs(self) -> list[Job]:
        rows = self._db.execute("SELECT * FROM jobs ORDER BY date != '', date, at, node, id").fetchall()
        return [self._job(row) for row in rows]

    def get(self, job_id: int) -> Job | None:
        row = self._db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return None if row is None else self._job(row)

    def add(self, job: Job) -> Job:
        count = self._db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        if count >= MAX_JOBS:
            raise ValueError(f"there are already {MAX_JOBS} scheduled actions")
        # The id is chosen here (see _init).
        cur = self._db.execute(
            """
            INSERT INTO jobs (id, node, action, at, days, owner, target, permanent, sound, scope, template, note, date,
                              more_times, until, monthly, words, mode, enabled, created)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (self._last_id + 1, *self._fields(job), int(job.enabled), job.created),
        )
        self._db.commit()
        job.id = self._last_id = cur.lastrowid
        return job

    @staticmethod
    def _fields(job: Job) -> tuple:
        return (
            job.node, job.action, job.at, ",".join(map(str, job.days)), job.owner, job.target,
            int(job.permanent), job.sound, job.scope, job.template, job.note, job.date,
            ",".join(job.more_times), job.until, job.monthly.stored() if job.monthly else "",
            json.dumps(job.words) if job.words else "", "" if job.mode == POLITE else job.mode,
        )

    def update(self, job: Job) -> Job:
        """Save an edited job and turn it on again; its run history stays."""
        self._db.execute(
            """
            UPDATE jobs SET node = ?, action = ?, at = ?, days = ?, owner = ?, target = ?, permanent = ?, sound = ?,
                            scope = ?, template = ?, note = ?, date = ?, more_times = ?, until = ?, monthly = ?, words = ?,
                            mode = ?, enabled = 1
            WHERE id = ?
            """,
            (*self._fields(job), job.id),
        )
        self._db.commit()
        job.enabled = True
        return job

    def set_enabled(self, job_id: int, enabled: bool) -> None:
        self._db.execute("UPDATE jobs SET enabled = ? WHERE id = ?", (int(enabled), job_id))
        self._db.commit()

    def delete(self, job_id: int) -> None:
        self._db.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
        self._db.commit()

    def finished(self, job_id: int, when: float, result: str) -> None:
        self._db.execute("UPDATE jobs SET last_run = ?, last_result = ? WHERE id = ?", (when, result[:MAX_REASON], job_id))
        self._db.commit()
