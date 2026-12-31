"""Air time from app_rpt's own counter (fork feature): ``TxTimeToday`` per repeater.

app_rpt's ``RptStatus`` / ``NodeStat`` reply carries ``TxTimeToday``, how long
the transmitter has been keyed today, and ``TxTimeSinceSystemInitialization``.
Both only grow, so the change between two reads is exact, however short the
key-ups between them. ``TxTimeToday`` goes back to 0 when app_rpt starts and
at the node's midnight, so a reading only counts from an earlier one when
nothing can have reset in between (``counted``).

``AirTimeReader`` asks each repeater beside its polls, on connections of its own. ``NodeStatReader``, what it is
made of, asks for the map's time-out warning too (``timeout_watch``), apart from it.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from typing import Any, NamedTuple

from .ami import AmiClient, AmiError, AmiNotSent, AmiPool

log = logging.getLogger(__name__)

# How long two reads may be apart and still show every reset as a drop: a reset
# between them would need more TX time since than the node had before it.
MAX_GAP_SECONDS = 60.0

# A NodeStat read waits at most this long for its reply, and after a failure the
# node isn't asked again for NODESTAT_RETRY seconds, unless its reader has a ``retry`` of its own.
NODESTAT_TIMEOUT = 2.0
NODESTAT_RETRY = 60.0

# HH:MM:SS:ms. app_rpt prints the milliseconds with %02d, so "05" and "5" are 5 ms.
_DURATION = re.compile(r"^(\d+):([0-5]\d):([0-5]\d):(\d{1,3})$")


class TxCounters(NamedTuple):
    """Transmitter time in seconds: today, and since app_rpt started."""

    today: float
    since_start: float


class Reading(NamedTuple):
    """A node's TX counters and when they were read (epoch seconds)."""

    counters: TxCounters
    read_at: float


def parse_duration(text: str) -> float | None:
    """Seconds in an app_rpt ``HH:MM:SS:ms`` time, or None if it isn't one."""
    match = _DURATION.match(text.strip())
    if not match:
        return None
    hours, minutes, seconds, millis = (int(part) for part in match.groups())
    return hours * 3600 + minutes * 60 + seconds + millis / 1000


def format_duration(seconds: float) -> str:
    """``seconds`` as app_rpt prints a TX time (the milliseconds with %02d)."""
    millis = int(round(seconds * 1000))
    whole, millis = divmod(millis, 1000)
    return f"{whole // 3600:02d}:{whole % 3600 // 60:02d}:{whole % 60:02d}:{millis:02d}"


def parse_nodestat(raw: str) -> TxCounters | None:
    """The TX counters in a NodeStat reply, by key; None for a refusal or a reply without both."""
    fields: dict[str, str] = {}
    for line in raw.splitlines():
        key, sep, value = line.partition(":")
        if sep:
            fields.setdefault(key.strip().lower(), value.strip())
    today = parse_duration(fields.get("txtimetoday", ""))
    since_start = parse_duration(fields.get("txtimesincesysteminitialization", ""))
    if today is None or since_start is None:
        return None
    return TxCounters(today, since_start)


def counted(before: TxCounters, after: TxCounters, gap: float, same_day: bool) -> float:
    """The TX time a reading adds to the one taken ``gap`` seconds before it.

    A lower count means app_rpt restarted or the node passed midnight, so the
    new reading counts from 0. A higher one only counts from the earlier
    reading if nothing can have reset in between: both from the same day, or
    close enough that a reset would have shown as a drop. Otherwise (ASL Repeater Manager
    was down across a reset) it counts from 0 too.
    """
    dropped = after.today < before.today or after.since_start < before.since_start
    if not dropped and (same_day or gap <= MAX_GAP_SECONDS):
        return after.today - before.today
    return after.today


class NodeStatReader:
    """Reads NodeStat beside the nodes' polls, never in their way.

    Each read is a task of its own, at most one per node at a time, on the
    reader's own AMI connections (one per host). A request that times out leaves
    its reply on the way, so the connection it went out on has to close; that
    must never be the poll's. So a refused, garbled, slow or failed read never
    fails a poll, never makes one wait and never holds off the poll's connection.

    What ``parse`` makes of each reply goes to ``observe`` with when it was
    asked for, None when the read failed or ``parse`` found nothing; a node that
    fails is asked again ``retry`` seconds later, and its failure and recovery
    are logged once, as ``name``'s: ``missing`` is what a reply without it
    lacks, and ``instead`` what happens then. In the demo, ``demo`` answers.
    """

    def __init__(
        self,
        parse: Callable[[str], Any],
        observe: Callable[[str, Any, float], None],
        *,
        name: str,
        missing: str,
        instead: str,
        retry: float = NODESTAT_RETRY,
        demo: Callable[[str, float], str] | None = None,
    ) -> None:
        self.parse = parse
        self.observe = observe
        self.name, self.missing, self.instead = name, missing, instead
        self.retry = retry
        self.demo = demo
        self.pool = AmiPool()
        # The reads in flight, by node.
        self.reading: dict[str, asyncio.Task] = {}
        # When each node was last asked, and how long to wait before asking again.
        self._asked: dict[str, tuple[float, float]] = {}
        self._failing: set[str] = set()

    def ask(self, node: str, login: dict[str, Any] | None, now: float, cadence: float) -> None:
        """Start a read of ``node`` over AMI ``login`` if one is due and none is in flight; never waits for it."""
        then, wait = self._asked.get(node, (0.0, 0.0))
        if node in self.reading or 0 <= now - then < wait:
            return
        self._asked[node] = (now, cadence)
        task = asyncio.create_task(self._read(node, login, now, cadence), name=f"nodestat {node}")
        self.reading[node] = task
        task.add_done_callback(lambda done: self._done(node, done))

    async def settled(self) -> None:
        """Wait for the reads in flight to finish."""
        await asyncio.gather(*self.reading.values(), return_exceptions=True)

    async def close(self) -> None:
        """Stop the reads in flight and close the reader's connections."""
        tasks = list(self.reading.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self.pool.close()

    def _done(self, node: str, task: asyncio.Task) -> None:
        if self.reading.get(node) is task:
            del self.reading[node]
        if not task.cancelled() and task.exception() is not None:
            log.error("%s: counting NodeStat on %s failed", self.name, node, exc_info=task.exception())

    async def _read(self, node: str, login: dict[str, Any] | None, now: float, cadence: float) -> None:
        try:
            found = self.parse(await self._nodestat(node, login, now))
            problem = f"no {self.missing} in the reply" if found is None else ""
        except Exception as exc:
            found, problem = None, str(exc) or type(exc).__name__
        if found is None:
            self._asked[node] = (now, max(cadence, self.retry))
            if node not in self._failing:
                self._failing.add(node)
                log.warning("%s: NodeStat on %s failed (%s); %s", self.name, node, problem, self.instead)
        elif node in self._failing:
            self._failing.discard(node)
            log.info("%s: NodeStat on %s answers again", self.name, node)
        self.observe(node, found, now)

    async def _nodestat(self, node: str, login: dict[str, Any] | None, now: float) -> str:
        if self.demo is not None:
            return self.demo(node, now)
        if login is None:
            return ""

        async def read(client: AmiClient) -> str:
            return await client.request(
                ["ACTION: RptStatus", "COMMAND: NodeStat", f"NODE: {node}"], timeout=NODESTAT_TIMEOUT
            )

        try:
            return await self.pool.call(login, read)
        except AmiNotSent:
            raise
        except AmiError:
            # Nothing else uses this connection between reads, so it can have died with Asterisk
            # unnoticed; the pool has dropped it, and one more try goes out on a fresh one.
            return await self.pool.call(login, read)


class AirTimeReader(NodeStatReader):
    """Reads repeaters' TX counters, for ``observe`` (``DailyTotals.observe_air``)."""

    def __init__(
        self,
        observe: Callable[[str, TxCounters | None, float], None],
        demo: Callable[[str, float], str] | None = None,
    ) -> None:
        super().__init__(parse_nodestat, observe, name="air time", missing="TX time",
                         instead="measuring its TX time from polls", demo=demo)
