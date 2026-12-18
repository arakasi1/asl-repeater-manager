"""Daily totals (fork feature): counts per node and per hub for each day, never pruned.

Last heard keeps key-ups for ``keep_days``; these totals outlive them. Every
node gets its own receiver's key-ups, kerchunks and talk time, and its
transmitter's on-air time. A key-up is never a kerchunk, so the two counts
together are every keying. With node roles, a hub's key-ups and kerchunks are
the transmissions it heard directly instead, its own receiver's and outside
talkers' included, and it also gets their length, how many outside nodes
talked, and its QSOs (``qsos.py``), with each repeater counting the QSOs it
took part in, and the key-ups nobody answered, which a repeater in no hub gets
for its own. Each QSO's length is kept in ``qso_lengths``, so a typical one can
be worked out for any range and the longest listed. A key-up belongs wholly to
the day it started; transmitter time is counted as it happens. Days run
midnight to midnight in ``[history] timezone`` (blank: the system's zone).

Transmitter time (air time) is app_rpt's own ``TxTimeToday`` for the nodes in
``air_nodes`` that answer it (``observe_air``), and is measured from polls for
the rest (``observe_tx``). The last reading per node is kept in ``airtime``, so
a restart neither loses nor repeats any.

A day's unanswered key-ups are known only if they were counted, so
``unanswered_days`` lists the days they were (``None`` is read for the rest),
and one that could still be answered is left out as the figure is read.

Fork feature (stats redesign, arakasi1/sm-elite#235): when each unanswered
key-up and kerchunk happened is kept in ``moments``, never pruned either, and
``moment_days`` lists the days they were counted on, since a day can have none.

The ``daily`` table is one row per (day, node, metric), so later features add
metrics (sessions by class) without a schema change. A change to what stored
figures mean is a step in ``totals_versions.py``.
"""

from __future__ import annotations

import time
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime, timedelta, tzinfo
from pathlib import Path
from typing import Any, NamedTuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .airtime import Reading, TxCounters, counted
from .network import ECHO_SLACK, is_kerchunk, transmissions
from .qsos import QSO_QUIET, UNANSWERED, Lengths, Moment, Moments, QsoCounter, typical
from .run_summaries import SummaryTable
from .store import SQLiteStore
from .totals_versions import convert

NODE_METRICS = ("keyups", "kerchunks", "talk_seconds", "tx_seconds")
# On a hub these count the transmissions it heard directly; on any other node, its own receiver's.
HEARD_METRICS = ("keyups", "kerchunks")
# The median QSO length: worked out from qso_lengths as the counts are read, never stored in ``daily``.
TYPICAL = "qso_typical_seconds"
HUB_METRICS = (
    "transmission_seconds", "outside_talkers",
    # QSOs and their lengths.
    "qsos", "qso_seconds", "qso_longest_seconds", TYPICAL,
)
# QSOs a repeater took part in. Only with hubs, so sites without them see no new key.
REPEATER_METRICS = ("qsos",)
# Fork feature (connection history): sessions per class, on the node they're on, by the day they connected.
SESSION_METRICS = ("sessions_club", "sessions_partner", "sessions_linked", "sessions_member", "sessions_visitor")
COUNTS = {"keyups", "kerchunks", "outside_talkers", "qsos", UNANSWERED, *SESSION_METRICS}
# Distinct per day, so they can't be summed over days; ranges give the busiest day.
PEAKS = {"outside_talkers"}
# The longest of any day, under its own name.
LONGEST = {"qso_longest_seconds"}
PERIODS = ("day", "week", "month", "year")
MAX_RANGE_DAYS = 3660
# How many kept QSO lengths (a row per QSO for the hub and for each repeater in it) one read goes through at most.
MOST_LENGTHS = 50_000
# Fork feature (stats redesign, arakasi1/sm-elite#235): the same for moments, which a noisy input can make many of.
MOST_MOMENTS = 50_000
# The rebuild recomputes the rest from Last heard; transmitter time and session counts live only here.
KEPT_ON_REBUILD = ("tx_seconds", *SESSION_METRICS)
# Polls further apart than this say nothing about the transmitter in between.
TX_GAP = 5.0
# How far before midnight the rebuild reads, so echoes find origins that started just before.
REBUILD_CONTEXT = 300.0
# How far past a recounted day's end its QSOs are followed (import-archive --recount).
RECOUNT_TAIL = 86400.0


def zone(name: str) -> tzinfo | None:
    """The zone for day boundaries: None (the system's) for a blank name."""
    name = name.strip()
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"unknown time zone {name!r}") from exc


def day_of(when: float, tz: tzinfo | None) -> str:
    """The ISO day (YYYY-MM-DD) an instant falls on."""
    return datetime.fromtimestamp(when, tz).date().isoformat()


def day_bounds(day: str, tz: tzinfo | None) -> tuple[float, float]:
    """A day's first instant and the next day's, from the calendar (DST days are 23 or 25 hours)."""
    first = date.fromisoformat(day)
    following = first + timedelta(days=1)

    def midnight(value: date) -> float:
        return datetime(value.year, value.month, value.day, tzinfo=tz).timestamp()

    return midnight(first), midnight(following)


def rounded(metric: str, value: float) -> float | int:
    """A metric's value as the totals are read: counts whole, the rest to a tenth."""
    return int(round(value)) if metric in COUNTS else round(value, 1)


def keeps(node: str, metric: str, keep: Sequence[str], hubs: Sequence[str]) -> bool:
    """Whether replacing a day leaves this figure as stored: ``keep`` names it, and it isn't what a hub heard."""
    return metric in keep and not (node in hubs and metric in HEARD_METRICS)


_ADD = (
    "INSERT INTO daily (day, node, metric, value) VALUES (?, ?, ?, ?)"
    " ON CONFLICT (day, node, metric) DO UPDATE SET value = value + excluded.value"
)


class DayCount(NamedTuple):
    """One day counted again from Last heard (import-archive --recount): its (node, metric) values and QSO lengths,
    and its moments."""

    values: dict[tuple[str, str], float]
    lengths: Lengths
    moments: frozenset[Moment] = frozenset()


class _Counted(NamedTuple):
    """Days counted from Last heard: (day, node, metric) amounts, QSO lengths, outside talkers per (day, hub),
    the QSO counter as it was left, the days that had rows, and the moments."""

    amounts: dict[tuple[str, str, str], float]
    lengths: Lengths
    seen: dict[tuple[str, str], set[str]]
    counter: QsoCounter
    days: set[str]
    moments: set[Moment]


def heard_as(kerchunk: Any) -> str:
    """The count a keying goes to: a kerchunk is never a key-up."""
    return "kerchunks" if kerchunk else "keyups"


class TotalsStore(SQLiteStore):
    # Backups from before air time have no airtime table; _init adds it after a restore.
    tables = ("daily",)

    def _init(self) -> None:
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS daily (
                day TEXT NOT NULL,
                node TEXT NOT NULL,
                metric TEXT NOT NULL,
                value REAL NOT NULL DEFAULT 0,
                PRIMARY KEY (day, node, metric)
            );
            CREATE TABLE IF NOT EXISTS airtime (
                node TEXT PRIMARY KEY,
                today REAL NOT NULL,
                since_start REAL NOT NULL,
                read_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS qso_lengths (
                day TEXT NOT NULL,
                hub TEXT NOT NULL,
                opened REAL NOT NULL,
                node TEXT NOT NULL,
                seconds REAL NOT NULL,
                PRIMARY KEY (hub, opened, node)
            );
            -- Covers the read of a range's QSO lengths (``hub_lengths``), which logged-out pages make.
            CREATE INDEX IF NOT EXISTS qso_lengths_read ON qso_lengths (day, node, seconds);
            -- The days unanswered key-ups were counted on, so a day from before they were isn't read as having none.
            CREATE TABLE IF NOT EXISTS unanswered_days (day TEXT PRIMARY KEY);
            -- Fork feature (stats redesign, arakasi1/sm-elite#235): each unanswered key-up and kerchunk, with the
            -- hub it counts on ('' for a repeater in no hub) and the node it came from; and the days counted with them.
            CREATE TABLE IF NOT EXISTS moments (
                day TEXT NOT NULL,
                at REAL NOT NULL,
                hub TEXT NOT NULL,
                node TEXT NOT NULL,
                kind TEXT NOT NULL,
                PRIMARY KEY (hub, at, node, kind)
            );
            CREATE INDEX IF NOT EXISTS moments_read ON moments (day);
            CREATE TABLE IF NOT EXISTS moment_days (day TEXT PRIMARY KEY);
            """
        )
        self._db.commit()
        convert(self._db)
        self.run_summaries = SummaryTable(self._db)

    def restore_from(self, path: Path) -> None:
        """Fork feature (run summaries): a scheduled link's run in progress goes on being followed."""
        going = self.run_summaries.going()
        super().restore_from(path)
        self.run_summaries.carry_on(going)

    def add(self, amounts: Mapping[tuple[str, str, str], float]) -> None:
        """Add to (day, node, metric) values, or take back from them: never below nothing, and never a new row."""
        self._db.executemany(_ADD, [(*key, amount) for key, amount in amounts.items() if amount > 0])
        self._db.executemany(
            "UPDATE daily SET value = MAX(0, value + ?) WHERE day = ? AND node = ? AND metric = ?",
            [(amount, *key) for key, amount in amounts.items() if amount < 0],
        )
        self._db.commit()

    def counting_unanswered_and_moments(self, days: Iterable[str]) -> None:
        """Note that unanswered key-ups, and their moments and kerchunks', are counted on ``days``, before their first
        key-ups are added.

        A day that has some already was begun before they were counted, so it isn't noted.
        """
        days = list(days)
        for table in ("unanswered_days", "moment_days"):
            self._db.executemany(
                f"INSERT OR IGNORE INTO {table} (day) SELECT ? WHERE NOT EXISTS"
                " (SELECT 1 FROM daily WHERE day = ? AND metric IN (?, ?))",
                [(day, day, *HEARD_METRICS) for day in days],
            )
        self._db.commit()

    def unanswered_days(self, first: str, last: str) -> set[str]:
        """The days from ``first`` to ``last`` on which unanswered key-ups were counted."""
        rows = self._db.execute("SELECT day FROM unanswered_days WHERE day >= ? AND day <= ?", (first, last))
        return {row["day"] for row in rows}

    def change_moments(self, moments: Moments) -> None:
        """Fork feature (stats redesign, arakasi1/sm-elite#235): add moments (1) and take them back (-1)."""
        self._db.executemany("INSERT OR IGNORE INTO moments (day, at, hub, node, kind) VALUES (?, ?, ?, ?, ?)",
                             [moment for moment, change in moments.items() if change > 0])
        self._db.executemany("DELETE FROM moments WHERE at = ? AND hub = ? AND node = ? AND kind = ?",
                             [(moment.at, moment.hub, moment.node, moment.kind)
                              for moment, change in moments.items() if change < 0])
        self._db.commit()

    def moments(self, first: str, last: str, hubs: Sequence[str]) -> tuple[list[Moment], bool]:
        """The moments on ``hubs`` from ``first`` to ``last``, by when; whether ``MOST_MOMENTS`` left out the oldest.

        Fork feature (stats redesign, arakasi1/sm-elite#235). Read like ``qso_list``: one row past the cap says it cut.
        """
        if not hubs:
            return [], False
        # Only the hubs' own count towards the cap, newest first, so a cut leaves out the oldest of them.
        marks = ",".join("?" for _ in hubs)
        rows = self._db.execute(
            f"SELECT day, at, hub, node, kind FROM moments WHERE day >= ? AND day <= ? AND hub IN ({marks})"
            f" ORDER BY day DESC, at DESC LIMIT {MOST_MOMENTS + 1}", (first, last, *hubs),
        ).fetchall()
        found = [Moment(*row) for row in rows[:MOST_MOMENTS]]
        return sorted(found, key=lambda moment: moment.at), len(rows) > MOST_MOMENTS

    def day_moments(self, day: str) -> frozenset[Moment]:
        """One day's moments as stored, hub-less ones included."""
        rows = self._db.execute("SELECT day, at, hub, node, kind FROM moments WHERE day = ?", (day,))
        return frozenset(Moment(*row) for row in rows)

    def moment_days(self, first: str, last: str) -> set[str]:
        """Fork feature (stats redesign, arakasi1/sm-elite#236): the days from ``first`` to ``last`` counted with
        moments."""
        rows = self._db.execute("SELECT day FROM moment_days WHERE day >= ? AND day <= ?", (first, last))
        return {row["day"] for row in rows}

    def detail_from(self) -> str | None:
        """The first day counted with moments, or None."""
        return self._db.execute("SELECT MIN(day) FROM moment_days").fetchone()[0]

    def readings(self, nodes: Iterable[str]) -> dict[str, Reading]:
        """The last saved app_rpt reading of each of ``nodes`` that has one."""
        wanted = set(nodes)
        return {
            row["node"]: Reading(TxCounters(row["today"], row["since_start"]), row["read_at"])
            for row in self._db.execute("SELECT node, today, since_start, read_at FROM airtime")
            if row["node"] in wanted
        }

    def save_air(
        self,
        amounts: Mapping[tuple[str, str, str], float],
        readings: Mapping[str, Reading],
        forget: Iterable[str],
    ) -> None:
        """Add air time and save the readings it was counted to, together, so neither is ever saved alone."""
        with self._db:
            self._db.executemany(_ADD, [(*key, amount) for key, amount in amounts.items() if amount])
            self._db.executemany(
                "INSERT OR REPLACE INTO airtime (node, today, since_start, read_at) VALUES (?, ?, ?, ?)",
                [(node, *reading.counters, reading.read_at) for node, reading in readings.items()],
            )
            self._db.executemany("DELETE FROM airtime WHERE node = ?", [(node,) for node in forget])

    def raise_to(self, values: Mapping[tuple[str, str, str], float]) -> None:
        """Set (day, node, metric) values that only grow, keeping a higher stored one."""
        self._db.executemany(
            "INSERT INTO daily (day, node, metric, value) VALUES (?, ?, ?, ?)"
            " ON CONFLICT (day, node, metric) DO UPDATE SET value = MAX(value, excluded.value)",
            [(*key, value) for key, value in values.items()],
        )
        self._db.commit()

    def raise_lengths(self, lengths: Lengths) -> None:
        """Set QSOs' lengths, which only grow, keeping a longer stored one."""
        self._put_lengths(lengths.items())
        self._db.commit()

    def _put_lengths(self, lengths: Iterable[tuple[tuple[str, str, float, str], float]]) -> None:
        self._db.executemany(
            "INSERT INTO qso_lengths (day, hub, opened, node, seconds) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT (hub, opened, node) DO UPDATE SET seconds = MAX(seconds, excluded.seconds)",
            [(*key, seconds) for key, seconds in lengths],
        )

    def replace_day(
        self, day: str, values: Mapping[tuple[str, str], float], keep: Sequence[str] = (), lengths: Lengths | None = None,
        nodes: Sequence[str] | None = None, hubs: Sequence[str] = (), unanswered: bool = False,
        moments: Iterable[Moment] | None = None,
    ) -> None:
        """Replace one day's values, except the metrics in ``keep``, and its QSOs' lengths.

        With ``nodes``, only theirs, and the lengths of QSOs on their hubs: other nodes' records stay as stored.
        On ``hubs``, key-ups and kerchunks are replaced even when ``keep`` names them (``keeps``).
        ``unanswered`` says that the values hold the day's unanswered key-ups, none included.
        Given ``moments`` (fork feature: stats redesign, arakasi1/sm-elite#235), the day's moments are replaced too
        (with ``nodes``, those on their hubs and their own), and the day is noted as counted with them; without, the
        stored ones stay.
        """
        marks, heard = (",".join("?" for _ in names) or "''" for names in (keep, hubs))
        replaced = f"(metric NOT IN ({marks}) OR (node IN ({heard}) AND metric IN (?, ?)))"
        mine, mine_lengths, named = "", "", ()
        if nodes is not None:
            names, named = ",".join("?" for _ in nodes) or "''", tuple(nodes)
            mine, mine_lengths = f" AND node IN ({names})", f" AND hub IN ({names}) AND node IN ({names})"
        with self._db:
            self._db.execute(f"DELETE FROM daily WHERE day = ? AND {replaced}{mine}",
                             (day, *keep, *hubs, *HEARD_METRICS, *named))
            self._db.executemany(
                "INSERT INTO daily (day, node, metric, value) VALUES (?, ?, ?, ?)",
                [(day, node, metric, value) for (node, metric), value in values.items() if value and not keeps(node, metric, keep, hubs)],
            )
            self._db.execute(f"DELETE FROM qso_lengths WHERE day = ?{mine_lengths}", (day, *named, *named))
            self._put_lengths((key, seconds) for key, seconds in (lengths or {}).items() if key[0] == day)
            if unanswered:
                self._db.execute("INSERT OR IGNORE INTO unanswered_days (day) VALUES (?)", (day,))
            if moments is not None:
                mine_moments = "" if nodes is None else f" AND (hub IN ({names}) OR (hub = '' AND node IN ({names})))"
                self._db.execute(f"DELETE FROM moments WHERE day = ?{mine_moments}", (day, *named, *named))
                self._db.executemany("INSERT OR IGNORE INTO moments (day, at, hub, node, kind) VALUES (?, ?, ?, ?, ?)",
                                     [moment for moment in moments if moment.day == day])
                self._db.execute("INSERT OR IGNORE INTO moment_days (day) VALUES (?)", (day,))

    def lengths(self, day: str) -> Lengths:
        """One day's QSO lengths as stored, by (day, hub, opened, node)."""
        rows = self._db.execute("SELECT day, hub, opened, node, seconds FROM qso_lengths WHERE day = ?", (day,))
        return {(row["day"], row["hub"], row["opened"], row["node"]): row["seconds"] for row in rows}

    def hub_lengths(self, first: str, last: str, hubs: Sequence[str]) -> list[tuple[str, str, float]]:
        """Each QSO kept on ``hubs`` from ``first`` to ``last``, as (day, hub, seconds).

        One pass over ``qso_lengths_read``, which covers it, newest day first.
        People who aren't logged in can ask for it, so it stops after
        ``MOST_LENGTHS`` rows, and what is older isn't in it.
        """
        if not hubs:
            return []
        marks = ",".join("?" for _ in hubs)
        rows = self._db.execute(
            "SELECT day, node, seconds FROM (SELECT day, node, seconds FROM qso_lengths WHERE day >= ? AND day <= ?"
            f" ORDER BY day DESC LIMIT {MOST_LENGTHS}) WHERE node IN ({marks})",
            (first, last, *hubs),
        )
        return [(row["day"], row["node"], row["seconds"]) for row in rows]

    def qso_list(self, first: str, last: str, hubs: Sequence[str]) -> tuple[dict[str, list[tuple[float, float]]], bool]:
        """Each hub's QSOs from ``first`` to ``last`` as (when its first key-up started, seconds), by when they started.

        Fork feature (stats redesign, arakasi1/sm-elite#234): one pass for all the hubs, which stops as ``hub_lengths``
        does, and whether that cap left any out (the oldest).
        """
        found: dict[str, list[tuple[float, float]]] = {hub: [] for hub in hubs}
        if not hubs:
            return found, False
        # One row past the cap says whether it cut; it is the oldest, so it is the one dropped.
        rows = self._db.execute(
            "SELECT node, hub, opened, seconds FROM qso_lengths WHERE day >= ? AND day <= ?"
            f" ORDER BY day DESC LIMIT {MOST_LENGTHS + 1}", (first, last),
        ).fetchall()
        cut = len(rows) > MOST_LENGTHS
        wanted = set(hubs)
        for row in rows[:MOST_LENGTHS]:
            if row["hub"] == row["node"] and row["node"] in wanted:
                found[row["node"]].append((row["opened"], row["seconds"]))
        for qsos in found.values():
            qsos.sort()
        return found, cut

    def first_days(self, metrics: Sequence[str]) -> dict[str, str]:
        """Each node's earliest day with a value for any of ``metrics`` (import-archive fills only the days before it)."""
        marks = ",".join("?" for _ in metrics)
        rows = self._db.execute(f"SELECT node, MIN(day) AS first FROM daily WHERE metric IN ({marks}) GROUP BY node",
                                tuple(metrics))
        return {row["node"]: row["first"] for row in rows}

    def rows(self, first: str, last: str) -> list[tuple[str, str, str, float]]:
        """Every (day, node, metric, value) from ``first`` to ``last`` inclusive."""
        return [
            (row["day"], row["node"], row["metric"], row["value"])
            for row in self._db.execute(
                "SELECT day, node, metric, value FROM daily WHERE day >= ? AND day <= ? ORDER BY day", (first, last)
            )
        ]


class DailyTotals:
    """Count finished key-ups and transmissions into ``TotalsStore``, by day.

    ``watched`` is every node we watch, ``hubs`` the ones with ``role = hub``
    (empty without roles, so no hub totals are kept), and ``repeaters`` the
    ones whose key-ups can be kerchunks (None without roles: any node's).
    ``air_nodes`` are the nodes whose TX time is read from app_rpt when they answer.
    """

    def __init__(
        self,
        store: TotalsStore,
        watched: Sequence[str],
        hubs: Sequence[str],
        tz: tzinfo | None,
        kerchunk_seconds: float,
        repeaters: Sequence[str] | None = None,
        air_nodes: Sequence[str] = (),
        qso_quiet: float = QSO_QUIET,
    ):
        self.store = store
        self.watched = list(watched)
        self.hubs = list(hubs)
        self.tz = tz
        self.kerchunk_seconds = kerchunk_seconds
        self.repeaters = None if repeaters is None else list(repeaters)
        # Outside nodes heard per (day, hub). Only counts are stored, never who talked.
        self._talkers: dict[tuple[str, str], set[str]] = {}
        self._tx_seen: dict[str, tuple[bool, float]] = {}
        self._tx_pending: dict[tuple[str, str, str], float] = defaultdict(float)
        self.air_nodes = set(air_nodes)
        # Each node's last app_rpt reading. Polling measures TX time only for nodes without one;
        # the TX time counted from readings, and the readings changed or forgotten since the
        # last flush, are saved together.
        self._readings: dict[str, Reading] = {}
        self._read_pending: dict[tuple[str, str, str], float] = defaultdict(float)
        self._readings_changed: set[str] = set()
        self._readings_forgotten: set[str] = set()
        self._load_readings()
        self.qso_quiet = qso_quiet
        self.qsos = QsoCounter(self.hubs, self.repeaters or (), qso_quiet, self.day)
        # The nodes with a figure for unanswered key-ups; none without node roles.
        self.judged = [*self.hubs, *(self.repeaters or ())]
        self._waiting: dict[tuple[str, str], int] = {}

    def _load_readings(self) -> None:
        """Take the saved readings as they are, dropping anything not yet saved."""
        self._readings = self.store.readings(self.air_nodes) if self.air_nodes else {}
        self._read_pending = defaultdict(float)
        self._readings_changed, self._readings_forgotten = set(), set()

    def day(self, when: float) -> str:
        """The day (``YYYY-MM-DD`` in the totals' zone) a moment falls on."""
        return day_of(when, self.tz)

    def count(self, finished: Iterable[Mapping[str, Any]], done: Iterable[Mapping[str, Any]]) -> bool:
        """Count key-ups that just ended (``Keyup.as_dict``) and transmissions just finished; True if any counted."""
        finished, done = list(finished), list(done)
        if self.judged:
            self.store.counting_unanswered_and_moments({self.day(float(row["started"])) for row in (*finished, *done)})
        amounts, talkers = self._tally(finished, done, self._talkers)
        qsos, longest, lengths, moments = self.qsos.add(done)
        for key, amount in qsos.items():
            amounts[key] += amount
        if amounts:
            self.store.add(amounts)
        if lengths:
            self.store.raise_lengths(lengths)
        if moments:
            self.store.change_moments(moments)
        if talkers or longest:
            # Only recent days' talkers are held, so a day seen afresh never lowers its stored count.
            self.store.raise_to({**talkers, **longest})
        return bool(amounts)

    def hearing(self, live: Iterable[Mapping[str, Any]]) -> None:
        """Take the transmissions still going on: one may be the answer a key-up waits for."""
        self.qsos.hearing(live)

    def stopped_waiting(self, now: float) -> bool:
        """Whether the key-ups that could still be answered changed since this was last asked.

        Nothing else tells that the time to answer one ran out, which changes the figure as it is read.
        """
        before, self._waiting = self._waiting, self.qsos.waiting(now)
        return self._waiting != before

    def _tally(
        self,
        finished: Iterable[Mapping[str, Any]],
        done: Iterable[Mapping[str, Any]],
        seen: dict[tuple[str, str], set[str]],
    ) -> tuple[dict[tuple[str, str, str], float], dict[tuple[str, str, str], float]]:
        """Amounts to add, and outside talker counts per (day, hub) after adding to ``seen``."""
        amounts: dict[tuple[str, str, str], float] = defaultdict(float)
        for row in finished:
            if row.get("kind") != "local":
                continue
            key = (self.day(float(row["started"])), str(row["node"]))
            amounts[(*key, "talk_seconds")] += float(row.get("seconds") or 0)
            # A hub's own receiver is among the transmissions it heard, counted below.
            if row["node"] not in self.hubs:
                amounts[(*key, heard_as(is_kerchunk(row, self.kerchunk_seconds, self.repeaters)))] += 1
        talkers: dict[tuple[str, str, str], float] = {}
        for item in done:
            day = self.day(float(item["started"]))
            outside = self._outside(item)
            for hub in item.get("hubs") or ():
                if hub not in self.hubs:
                    continue
                amounts[(day, hub, heard_as(item.get("kerchunk")))] += 1
                amounts[(day, hub, "transmission_seconds")] += float(item.get("seconds") or 0)
                if outside is not None:
                    heard = seen.setdefault((day, hub), set())
                    heard.add(outside)
                    talkers[(day, hub, "outside_talkers")] = len(heard)
        return amounts, talkers

    def rebuild(self, history: Any, now: float) -> None:
        """Recount today from the stored Last heard rows (``HistoryStore``), keeping transmitter time.

        Past days are recounted only by ``import-archive --recount`` (``recount``): their rows may already be pruned.
        """
        day = self.day(now)
        end = day_bounds(day, self.tz)[1]
        found = self._count(history, day, day, end, self.qsos.live)
        self.qsos = found.counter
        # A QSO begun yesterday was counted then, as far as it went; it only holds off a new one now.
        self.qsos.close_before(day)
        values = {(node, metric): value for (_day, node, metric), value in found.amounts.items()}
        self.store.replace_day(day, values, keep=KEPT_ON_REBUILD, lengths=found.lengths, unanswered=bool(self.judged),
                               moments=found.moments if self.judged else None)
        self._talkers = {key: heard for key, heard in self._talkers.items() if key[0] != day}
        self._talkers.update(found.seen)
        # After a restore, air time counts on from the restored readings, which match the restored totals.
        self._load_readings()

    def recount(self, history: Any, first: str, last: str) -> dict[str, DayCount]:
        """Fork feature (import-archive --recount): past days counted again from the stored Last heard rows.

        For each day from ``first`` to ``last`` with rows, its (node, metric)
        values and its QSOs' lengths, as ``rebuild`` counts today: the evening
        before is context, and a QSO going on past midnight is read on for up
        to ``RECOUNT_TAIL``, since it counts on the day it started. Nothing is
        stored, and the live counter's state is left alone.
        """
        found = self._count(history, first, last, day_bounds(last, self.tz)[1] + RECOUNT_TAIL)
        days = {day: DayCount({}, {}) for day in found.days}
        for (day, node, metric), value in found.amounts.items():
            days.setdefault(day, DayCount({}, {})).values[(node, metric)] = value
        for key, seconds in found.lengths.items():
            days.setdefault(key[0], DayCount({}, {})).lengths[key] = seconds
        by_day: dict[str, set[Moment]] = defaultdict(set)
        for moment in found.moments:
            by_day[moment.day].add(moment)
        for day, moments in by_day.items():
            days[day] = days.setdefault(day, DayCount({}, {}))._replace(moments=frozenset(moments))
        return days

    def _count(
        self, history: Any, first: str, last: str, until: float, live: Mapping[str, float] | None = None,
    ) -> _Counted:
        """Count the days from ``first`` to ``last`` from the Last heard rows that started before ``until``.

        ``live`` is when the first key-up still going on each node started (``QsoCounter.live``).
        """
        start, end = day_bounds(first, self.tz)[0], day_bounds(last, self.tz)[1]
        rows = [row for row in history.between(self.watched, start - self.context, until) if not row.get("live")]
        mine = [row for row in rows if start <= row["started"] < end]
        merged = self._transmissions(rows, until)
        found = [item for item in merged if start <= item["started"] < end]
        seen: dict[tuple[str, str], set[str]] = {}
        amounts, talkers = self._tally(mine, found, seen)
        counter = QsoCounter(self.hubs, self.repeaters or (), self.qso_quiet, self.day)
        counter.live = dict(live or {})
        qsos, longest, lengths, moments = counter.add(merged)

        def inside(key: tuple) -> bool:
            return first <= key[0] <= last

        for key, amount in qsos.items():
            if inside(key):
                amounts[key] += amount
        amounts.update(talkers)
        amounts.update({key: value for key, value in longest.items() if inside(key)})
        lengths = {key: seconds for key, seconds in lengths.items() if inside(key)}
        # A fresh counter takes nothing back that it didn't add, so what is left are the moments.
        kept = {moment for moment, change in moments.items() if change > 0 and inside(moment)}
        return _Counted(dict(amounts), lengths, seen, counter, {self.day(row["started"]) for row in mine}, kept)

    def _transmissions(self, rows: list[dict[str, Any]], now: float) -> list[dict[str, Any]]:
        """``network.transmissions`` over a whole day, a burst of overlapping key-ups at a time.

        Echoes join an origin only when their spans overlap, so bursts separated
        by quiet gaps merge alone; one merge over a busy day is quadratic.
        """
        found: list[dict[str, Any]] = []
        burst: list[dict[str, Any]] = []
        burst_end = 0.0
        for row in sorted(rows, key=lambda item: item["started"]):
            if burst and row["started"] > burst_end + 2 * ECHO_SLACK:
                found += self._merge(burst, now)
                burst = []
            burst_end = max(burst_end, row["ended"]) if burst else row["ended"]
            burst.append(row)
        if burst:
            found += self._merge(burst, now)
        return found

    @property
    def context(self) -> float:
        """How far before a moment to read Last heard to count from it on: back far enough to see whether the first
        traffic goes on from what came before, and whether that was one key-up or a QSO already."""
        return REBUILD_CONTEXT + 2 * self.qso_quiet

    def transmissions_between(self, history: Any, start: float, end: float) -> list[dict[str, Any]]:
        """The finished transmissions in Last heard (``HistoryStore``) that started from ``start`` to ``end``."""
        return self._transmissions(history.between(self.watched, start, end), end)

    def _merge(self, rows: list[dict[str, Any]], now: float) -> list[dict[str, Any]]:
        return transmissions(
            rows, self.watched, self.hubs, now=now, kerchunk_seconds=self.kerchunk_seconds, repeaters=self.repeaters
        )

    def observe_tx(self, snapshot: Mapping[str, Any], now: float) -> None:
        """Measure transmitter time from one poll; it is saved by ``flush``.

        A poll only sees the transmitter's state, so time between two polls
        counts in full when both saw it keyed and half when one did. Gaps over
        TX_GAP (polling stalled, or the node was unreadable) count nothing.
        """
        node = str(snapshot.get("node"))
        if not snapshot.get("online"):
            self._tx_seen.pop(node, None)
            return
        keyed = bool(snapshot.get("tx_keyed"))
        before = self._tx_seen.get(node)
        self._tx_seen[node] = (keyed, now)
        if before is None:
            return
        was_keyed, then = before
        gap = now - then
        if not (was_keyed or keyed) or gap <= 0 or gap > TX_GAP or node in self._readings:
            return
        self._tx_pending[(self.day(then), node, "tx_seconds")] += gap * (was_keyed + keyed) / 2

    def observe_air(self, node: str, counters: TxCounters | None, now: float) -> None:
        """Count app_rpt's TX time from one read (``airtime.parse_nodestat``); it is saved by ``flush``.

        The first reading is only a starting point: polling counted until then.
        None (refused, garbled, unanswered) forgets the reading, so polling
        measures the node again until app_rpt answers.
        """
        if node not in self.air_nodes:
            return
        if counters is None:
            if self._readings.pop(node, None) is not None:
                self._readings_forgotten.add(node)
            self._readings_changed.discard(node)
            return
        before = self._readings.get(node)
        self._readings[node] = Reading(counters, now)
        self._readings_changed.add(node)
        self._readings_forgotten.discard(node)
        if before is None:
            return
        then = before.read_at
        amount = counted(before.counters, counters, now - then, self.day(then) == self.day(now))
        if amount:
            self._read_pending[(self.day(now), node, "tx_seconds")] += amount

    def flush(self, now: float) -> bool:
        """Save measured transmitter time; True when there was any."""
        pending, self._tx_pending = self._tx_pending, defaultdict(float)
        air_seconds, self._read_pending = self._read_pending, defaultdict(float)
        readings = {node: self._readings[node] for node in self._readings_changed if node in self._readings}
        forget = self._readings_forgotten
        self._readings_changed, self._readings_forgotten = set(), set()
        # Talkers are only needed for days a key-up can still finish on.
        keep = {self.day(now), self.day(now - 86400)}
        self._talkers = {key: seen for key, seen in self._talkers.items() if key[0] in keep}
        if air_seconds or readings or forget:
            self.store.save_air(air_seconds, readings, forget)
        if not pending:
            return bool(air_seconds)
        self.store.add(pending)
        return True

    def _outside(self, item: Mapping[str, Any]) -> str | None:
        """The outside node a transmission came from, if it came from one."""
        source = str(item.get("source"))
        if item.get("kind") == "local" or source in self.watched:
            return None
        return source

    def today(self, now: float) -> dict[str, Any]:
        """Today's counters for every node: ``{"day", "nodes": {node: {metric: value}}}``.

        With hubs, also ``qso_quiet_seconds``, so the page can say what a QSO is.
        """
        day = self.day(now)
        rows, counted = self._rows(day, day, now)
        nodes = self._with_typical(self._fill(rows), self.store.hub_lengths(day, day, self.hubs))
        self._with_unanswered(nodes, rows, counted)
        found = {"day": day, "nodes": nodes}
        if self.hubs:
            found["qso_quiet_seconds"] = self.qso_quiet
        return found

    def range(
        self, first: str, last: str, by: str = "day", nodes: Sequence[str] | None = None, now: float | None = None,
    ) -> dict[str, Any]:
        """Totals from ``first`` to ``last`` (ISO days, inclusive) in periods of a day, week, month or year.

        Weeks run Monday to Sunday; the first and last periods are cut to the
        range. Counts and seconds are sums. Outside talkers are only known per
        day, so a period gives its busiest day's count as ``outside_talkers_peak``.
        A typical QSO is the middle one of the period's QSOs, not of its days.
        With node roles, ``unanswered_uncounted_days`` is how many days with
        key-ups are from before unanswered ones were counted: they add nothing,
        and a node's ``unanswered`` is None when the period has no others.
        Key-ups that could still be answered at ``now`` (default: the time it is) are left out.
        """
        try:
            start, end = date.fromisoformat(first), date.fromisoformat(last)
        except (TypeError, ValueError) as exc:
            raise ValueError("from and to must be days like 2026-12-09") from exc
        if end < start:
            raise ValueError("to must not be before from")
        if (end - start).days >= MAX_RANGE_DAYS:
            raise ValueError(f"a range can be at most {MAX_RANGE_DAYS} days")
        if by not in PERIODS:
            raise ValueError(f"by must be one of {', '.join(PERIODS)}")
        nodes = self.watched if nodes is None else list(nodes)
        rows, counted = self._rows(start.isoformat(), end.isoformat(), time.time() if now is None else now)
        lengths = self.store.hub_lengths(start.isoformat(), end.isoformat(), [hub for hub in self.hubs if hub in nodes])
        spans = [(low.isoformat(), high.isoformat()) for low, high in _periods(start, end, by)]
        starts = [low for low, _high in spans]
        inside: list[list[tuple[str, str, str, float]]] = [[] for _ in spans]
        for row in rows:
            inside[bisect_right(starts, row[0]) - 1].append(row)
        qsos: list[list[tuple[str, str, float]]] = [[] for _ in spans]
        for item in lengths:
            qsos[bisect_right(starts, item[0]) - 1].append(item)
        periods = []
        for (low, high), found, held in zip(spans, inside, qsos):
            period = {"start": low, "end": high, "nodes": self._with_typical(self._fill(found, nodes, peak=True), held)}
            periods.append({**period, **self._with_unanswered(period["nodes"], found, counted)})
        total = self._with_typical(self._fill(rows, nodes, peak=True), lengths)
        return {
            "from": start.isoformat(),
            "to": end.isoformat(),
            "by": by,
            "periods": periods,
            "total": total,
            **self._with_unanswered(total, rows, counted),
        }

    def moments(self, first: str, last: str, now: float | None = None) -> tuple[dict[str, list[Moment]], bool]:
        """Fork feature (stats redesign, arakasi1/sm-elite#235): each hub's moments from ``first`` to ``last``, by when,
        and whether the cap cut them (``TotalsStore.moments``).

        Key-ups that could still be answered at ``now`` (default: the time it is) are left out, as from the counts.
        """
        found, cut = self.store.moments(first, last, self.hubs)
        waiting = self.qsos.waiting_moments(time.time() if now is None else now)
        hubs: dict[str, list[Moment]] = {hub: [] for hub in self.hubs}
        for moment in found:
            if moment not in waiting:
                hubs[moment.hub].append(moment)
        return hubs, cut

    def _rows(self, first: str, last: str, now: float) -> tuple[list[tuple[str, str, str, float]], set[str]]:
        """The stored values from ``first`` to ``last`` as they read at ``now``, and the days with unanswered key-ups
        counted: those that could still be answered are left out, and so is the figure of any other day."""
        rows = self.store.rows(first, last)
        if not self.judged:
            return rows, set()
        counted = self.store.unanswered_days(first, last)
        waiting = self.qsos.waiting(now)
        return [
            (day, node, metric, max(0, value - waiting.get((day, node), 0)) if metric == UNANSWERED else value)
            for day, node, metric, value in rows if metric != UNANSWERED or day in counted
        ], counted

    def _with_unanswered(
        self, nodes: dict[str, dict], rows: Iterable[tuple[str, str, str, float]], counted: set[str]
    ) -> dict[str, int]:
        """Set ``nodes``' unanswered key-ups to None where none of the days with key-ups in ``rows`` had them counted.

        Returns how many days those are, as ``range`` gives it; nothing without node roles.
        """
        if not self.judged:
            return {}
        heard = {day for day, _node, metric, value in rows if metric in HEARD_METRICS and value}
        if heard and not heard & counted:
            for node in self.judged:
                if node in nodes:
                    nodes[node][UNANSWERED] = None
        return {"unanswered_uncounted_days": len(heard - counted)}

    def _with_typical(self, nodes: dict[str, dict], lengths: Iterable[tuple[str, str, float]]) -> dict[str, dict]:
        """``nodes`` with each hub's typical QSO length, from its QSOs' kept lengths: unlike the rest, it can't be
        added up from the days'. QSOs counted before lengths were kept aren't in it."""
        kept: dict[str, list[float]] = defaultdict(list)
        for _day, hub, seconds in lengths:
            kept[hub].append(seconds)
        for hub, found in kept.items():
            if hub in nodes:
                nodes[hub][TYPICAL] = rounded(TYPICAL, typical(found))
        return nodes

    def _blank(self, node: str, peak: bool = False) -> dict[str, float | int]:
        metrics = NODE_METRICS + (HUB_METRICS if node in self.hubs else ())
        if self.hubs and self.repeaters is not None and node in self.repeaters:
            metrics += REPEATER_METRICS
        if node in self.judged:
            metrics += (UNANSWERED,)
        return {(f"{metric}_peak" if peak and metric in PEAKS else metric): 0 for metric in metrics}

    def _fill(
        self, rows: Iterable[tuple[str, str, str, float]], nodes: Sequence[str] | None = None, peak: bool = False
    ) -> dict[str, dict]:
        nodes = self.watched if nodes is None else nodes
        found = {node: self._blank(node, peak) for node in nodes}
        for _day, node, metric, value in rows:
            if node not in found:
                continue
            if metric in PEAKS:
                name = f"{metric}_peak" if peak else metric
                found[node][name] = rounded(metric, max(found[node].get(name, 0), value))
            elif metric in LONGEST:
                found[node][metric] = rounded(metric, max(found[node].get(metric, 0), value))
            else:
                found[node][metric] = rounded(metric, found[node].get(metric, 0) + value)
        return found


def _periods(start: date, end: date, by: str) -> list[tuple[date, date]]:
    """Calendar periods covering [start, end], each cut to the range."""
    found = []
    cursor = start
    while cursor <= end:
        if by == "day":
            following = cursor + timedelta(days=1)
        elif by == "week":
            following = cursor + timedelta(days=7 - cursor.weekday())
        elif by == "month":
            following = date(cursor.year + cursor.month // 12, cursor.month % 12 + 1, 1)
        else:
            following = date(cursor.year + 1, 1, 1)
        found.append((cursor, min(end, following - timedelta(days=1))))
        cursor = following
    return found
