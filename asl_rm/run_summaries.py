"""Run summaries (fork feature, #152): what was heard during each run of a scheduled link.

The figures are worked out from Last heard, not counted as key-ups arrive: it
is recorded with no page open and survives a restart, and who talked from
outside, which is never stored here, can be told apart again. They are counted
as the scheduled link is dropped and once more when nothing can change them: a
key-up in the run may still be going on then, or still be waiting for an answer
(``qsos.py``). From then on they stand by themselves, whatever Last heard drops.

**The window** runs from the scheduled link being up to it being dropped, not
between the planned times, which are kept beside it. The planned end is the one
that someone moved it to, if they did (#366). The runner says when it drops
the link. Where it didn't, because someone had moved the node by hand, the
window ends when the link was last seen in the polls. A key-up belongs to the
run when it started in the window, and then whole.

**What counts** is what was heard on the hub concerned, on both hubs when the
run joined two, or on the repeater when it went to an outside node. Repeaters'
key-ups are of their own receivers. Whatever comes in from a node we don't
watch is an outside talker, the scheduled target included: only how many
different nodes there were is kept. A key-up is unanswered by the QSO counter's
rule, which looks past both ends of the window for the answer; what is heard on
one of two joined hubs through the other answers too.

The tables are in ``totals.db``, so summaries are kept, backed up and restored
with the daily totals. They copy what they need of the scheduled link, which may
be edited, removed or restored apart from them.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, fields
from typing import TYPE_CHECKING, Any

from .qsos import ANSWER_GRACE, UNANSWERED, QsoCounter
from .scheduled_links import LINKED, WAITING, Run

if TYPE_CHECKING:
    from .history import HistoryStore
    from .totals import DailyTotals

# Where a summary is.
OPEN = "open"  # the scheduled link is up
DROPPED = "dropped"  # it isn't any more; nothing is counted yet
COUNTED = "counted"  # counted, but a key-up may still end or be answered
SETTLED = "settled"  # final

# A link seen up this recently was up until the run ended: polls come every second or so, the runner's loop every 10 s.
SEEN_LATE = 30.0
# How long past the quiet a key-up that is still going on holds up the final count. One longer is a stuck receiver.
SETTLE_MOST = 3600.0
# Runs the Stats page lists for each scheduled link: at least this many, and at most MOST_RUNS of those in the period.
LAST_RUNS = 10
MOST_RUNS = 60


@dataclass
class Summary:
    """One run of a scheduled link; its figures are there once it is counted."""

    run: int
    link: int
    name: str
    node: str
    target: str
    planned_start: float
    planned_end: float
    linked: float
    # The last time the link was seen up.
    seen: float
    dropped: float | None = None
    state: str = OPEN
    # The start of the first key-up and the end of the last, kerchunks aside.
    first_keyup: float | None = None
    last_keyup: float | None = None
    outside_talkers: int = 0
    unanswered: int = 0
    id: int | None = None
    repeaters: dict[str, Keyed] = field(default_factory=dict)


@dataclass
class Keyed:
    """What was keyed on one repeater's receiver."""

    keyups: int = 0
    kerchunks: int = 0
    talk_seconds: float = 0.0


_COLUMNS = [item.name for item in fields(Summary) if item.name != "repeaters"]


class SummaryTable:
    """The summaries in an open ``totals.db``."""

    def __init__(self, db: sqlite3.Connection):
        self._db = db
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS run_summaries (
                id INTEGER PRIMARY KEY,
                run INTEGER NOT NULL,
                link INTEGER NOT NULL,
                name TEXT NOT NULL,
                node TEXT NOT NULL,
                target TEXT NOT NULL,
                planned_start REAL NOT NULL,
                planned_end REAL NOT NULL,
                linked REAL NOT NULL,
                seen REAL NOT NULL,
                dropped REAL,
                state TEXT NOT NULL,
                first_keyup REAL,
                last_keyup REAL,
                outside_talkers INTEGER NOT NULL,
                unanswered INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS run_summaries_route ON run_summaries (name, node, target, linked);
            CREATE TABLE IF NOT EXISTS run_repeaters (
                summary INTEGER NOT NULL,
                node TEXT NOT NULL,
                keyups INTEGER NOT NULL,
                kerchunks INTEGER NOT NULL,
                talk_seconds REAL NOT NULL,
                PRIMARY KEY (summary, node)
            );
            """
        )

    def save(self, summary: Summary) -> None:
        with self._db:
            summary.id = self._db.execute(
                f"INSERT OR REPLACE INTO run_summaries ({', '.join(_COLUMNS)}) VALUES ({', '.join('?' * len(_COLUMNS))})",
                [getattr(summary, name) for name in _COLUMNS],
            ).lastrowid
            self._db.execute("DELETE FROM run_repeaters WHERE summary = ?", (summary.id,))
            self._db.executemany(
                "INSERT INTO run_repeaters (summary, node, keyups, kerchunks, talk_seconds) VALUES (?, ?, ?, ?, ?)",
                [(summary.id, node, keyed.keyups, keyed.kerchunks, keyed.talk_seconds)
                 for node, keyed in summary.repeaters.items()])

    def unsettled(self) -> list[Summary]:
        """Those whose figures may still change, the runs in progress among them."""
        return self._read("state != ? ORDER BY id", SETTLED)

    def going(self) -> list[Summary]:
        """The runs in progress."""
        return self._read("state = ? ORDER BY id", OPEN)

    def carry_on(self, going: Iterable[Summary]) -> None:
        """After a restore replaced the summaries: go on with the runs that were in progress here.

        One that was in progress when the backup was made is over, unless it is the same one. ``RunSummaries``
        then ends it when its link was last seen before the backup.
        """
        with self._db:
            for summary in going:
                self._db.execute("DELETE FROM run_summaries WHERE run = ? AND state = ?", (summary.run, OPEN))
        for summary in going:
            summary.id = None
            self.save(summary)

    def latest(self, since: float, until: float) -> list[Summary]:
        """For each scheduled link (by name and nodes) that ran from ``since`` to ``until``: its runs before ``until``,
        newest first, at most ``MOST_RUNS``."""
        ended = f"state IN ('{COUNTED}', '{SETTLED}')"
        routes = self._db.execute(
            f"SELECT name, node, target FROM run_summaries WHERE {ended} AND linked >= ? AND linked < ?"
            " GROUP BY name, node, target ORDER BY MAX(linked) DESC, name, node", (since, until)).fetchall()
        return [summary for route in routes for summary in self._read(
            f"name = ? AND node = ? AND target = ? AND linked < ? AND {ended} ORDER BY linked DESC LIMIT {MOST_RUNS}",
            *route, until)]

    def _read(self, where: str, *params: str | float) -> list[Summary]:
        found = [Summary(**row) for row in self._db.execute(
            f"SELECT {', '.join(_COLUMNS)} FROM run_summaries WHERE {where}", params)]
        for summary in found:
            for row in self._db.execute("SELECT * FROM run_repeaters WHERE summary = ?", (summary.id,)):
                summary.repeaters[row["node"]] = Keyed(row["keyups"], row["kerchunks"], row["talk_seconds"])
        return found


class RunSummaries:
    """Follows the runs in progress and counts each as it ends.

    ``runs`` gives the runs in progress, ``linked`` whether two nodes are linked by the last polls (None: not known),
    and ``live`` when each key-up still going on started.
    """

    def __init__(self, table: SummaryTable, daily: DailyTotals, history: HistoryStore, *,
                 runs: Callable[[], Iterable[Run]], linked: Callable[[str, str], bool | None],
                 live: Callable[[], Iterable[float]]):
        self.table = table
        self.daily = daily
        self.history = history
        self.runs = runs
        self.linked = linked
        self.live = live

    def tick(self, now: float) -> None:
        """Take note of runs that started or ended, and count those that can be."""
        runs = {run.id: run for run in self.runs()}
        known = set()
        for summary in self.table.unsettled():
            if summary.state == OPEN:
                known.add(summary.run)
                self._follow(summary, runs.get(summary.run), now)
            if summary.state == DROPPED:
                self._count(summary, now)
                summary.state = COUNTED
                self.table.save(summary)
            if summary.state == COUNTED and self._final(summary, now):
                self._count(summary, now)
                summary.state = SETTLED
                self.table.save(summary)
        for run in runs.values():
            if run.phase == LINKED and run.id not in known:
                linked = now if run.made else run.started  # one that was there already was there at the start
                self.table.save(Summary(run.id, run.link_id, run.name, run.node, run.target, run.started, run.ends, linked, now))

    def dropped(self, run: Run, now: float) -> None:
        """The runner dropped the scheduled link; ``tick`` counts."""
        for summary in self.table.unsettled():
            if summary.state == OPEN and summary.run == run.id:
                summary.dropped, summary.state = now, DROPPED
                self.table.save(summary)

    def needed_since(self) -> float | None:
        """How far back Last heard is still needed to count runs, or None. Pruning it waits for that."""
        linked = [summary.linked for summary in self.table.unsettled()]
        return min(linked) - self.daily.context if linked else None

    def _follow(self, summary: Summary, run: Run | None, now: float) -> None:
        """Note that the link is still up and when it is to end, or that the run is over without the runner having dropped it."""
        if run is not None:
            before = summary.planned_end, summary.seen
            # Not once it is ending: End now moves the end to that moment, which nobody planned. Nor one that can't be read.
            if run.phase in (LINKED, WAITING) and run.ends > run.started:
                summary.planned_end = run.ends
            if self.linked(summary.node, summary.target):
                summary.seen = now
            if (summary.planned_end, summary.seen) != before:
                self.table.save(summary)
            return
        summary.dropped = now if now - summary.seen <= SEEN_LATE else summary.seen
        summary.state = DROPPED

    def _final(self, summary: Summary, now: float) -> bool:
        """Whether every key-up of the run has ended, and none can be answered any more."""
        answered_by = summary.dropped + self.daily.qso_quiet
        if now < answered_by + ANSWER_GRACE:
            return False
        return now >= answered_by + SETTLE_MOST or all(started >= answered_by for started in self.live())

    def _count(self, summary: Summary, now: float) -> None:
        daily, quiet = self.daily, self.daily.qso_quiet
        first, last = summary.linked, summary.dropped
        # As far back and on as decides whether a key-up in the window was an answer, or got one.
        heard = daily.transmissions_between(self.history, first - daily.context, last + quiet)
        hubs = [node for node in (summary.node, summary.target) if node in daily.hubs]
        places = set(hubs or [summary.node])
        summary.first_keyup = summary.last_keyup = None
        repeaters: dict[str, Keyed] = defaultdict(Keyed)
        talkers = set()
        for item in heard:
            if not first <= item["started"] < last:
                continue
            own = item["kind"] == "local"
            if not places.intersection(item["heard_on"]) and not (own and item["node"] == summary.node):
                continue
            if own:
                keyed = repeaters[item["node"]]
                keyed.talk_seconds = round(keyed.talk_seconds + item["seconds"], 1)
                if item["kerchunk"]:
                    keyed.kerchunks += 1
                    continue
                keyed.keyups += 1
            elif item["source"] not in daily.watched:
                talkers.add(item["source"])
            summary.first_keyup = min(summary.first_keyup or item["started"], item["started"])
            summary.last_keyup = max(summary.last_keyup or item["ended"], item["ended"])
        summary.repeaters = dict(repeaters)
        summary.outside_talkers = len(talkers)
        summary.unanswered = _unanswered(heard, places, bool(hubs), quiet, lambda when: first <= when < last, now)


def _unanswered(heard: Iterable[Mapping[str, Any]], places: set[str], in_hubs: bool, quiet: float,
                inside: Callable[[float], bool], now: float) -> int:
    """The key-ups made ``inside`` the window that nobody answered, less those that still could be.

    Each place is judged on all it heard, as the QSO counter judges a repeater in no hub. A key-up on joined hubs
    counts on the one that heard it first-hand.
    """
    counter = QsoCounter([], places, quiet, lambda when: "in" if inside(when) else "out")
    judged = []
    for item in heard:
        on = [node for node in item["heard_on"] if node in places]
        if in_hubs and on:
            # On a hub every key-up it heard is its own, an outside talker's too.
            home = next((hub for hub in item["hubs"] if hub in places), on[0])
            judged.append({**item, "kind": "local", "node": home, "heard_on": on, "hubs": ()})
        elif on:
            judged.append({**item, "hubs": ()})
    amounts, _longest, _lengths, _moments = counter.add(judged)
    counted = sum(amount for (when, _node, metric), amount in amounts.items() if (when, metric) == ("in", UNANSWERED))
    return int(counted) - sum(count for (when, _node), count in counter.waiting(now).items() if when == "in")


def listed(table: SummaryTable, before: float, since: float, until: float) -> list[Summary]:
    """The runs the Stats page lists for a period from ``since`` to ``until`` whose previous one starts at ``before``.

    Scheduled links that ran in either, each with its runs in the period and as many before it as make ``LAST_RUNS``.
    """
    found, ranks = [], defaultdict(int)
    for summary in table.latest(before, until):
        route = (summary.name, summary.node, summary.target)
        ranks[route] += 1
        if summary.linked >= since or ranks[route] <= LAST_RUNS:
            found.append(summary)
    return found


def as_dict(summary: Summary, stamp: Callable[[float], str], order: Sequence[str]) -> dict[str, Any]:
    """A summary for the Stats page, its times by ``stamp`` and its repeaters in ``order``."""
    def at(when: float | None) -> str | None:
        return None if when is None else stamp(when)

    rank = {node: index for index, node in enumerate(order)}
    return {
        "name": summary.name,
        "node": summary.node,
        "target": summary.target,
        **{key: at(getattr(summary, key))
           for key in ("planned_start", "planned_end", "linked", "dropped", "first_keyup", "last_keyup")},
        "repeaters": [{"node": node, "keyups": keyed.keyups, "kerchunks": keyed.kerchunks, 
                       "talk_seconds": round(keyed.talk_seconds, 1)}
                      for node, keyed in sorted(summary.repeaters.items(), key=lambda item: rank.get(item[0], len(rank)))],
        "outside_talkers": summary.outside_talkers,
        "unanswered": summary.unanswered,
        "settled": summary.state == SETTLED,
    }
