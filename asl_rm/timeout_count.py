"""How long each of our nodes has transmitted without a break, for the map's time-out warning (#377).

app_rpt's ``totime`` counts how long a node has *wanted* to transmit without a break, across talkers, link traffic
included. Nothing says how far it has got, so ``TimeoutCounts`` keeps a count of its own for each node with a ``timeout``.
Two things start it over, and both are needed:

- the transmitter drops, by a poll's ``tx_keyed`` or a ``RPT_TXKEYED`` key event (a drop can be shorter than a poll);
- ``NodeStat`` says the timer is reset. The transmitter stays up through the hang time, though app_rpt has
  restarted its timer by then.

A read can miss a short reset, so the count can be early. It is late only where the polls began in the middle of a
transmission (the dashboard started, the node came back, or nothing had needed it polled): then it runs from the first
poll that saw it. Without key events any start is that of a poll, less than a second after the real one.

``NodeStat`` alone says a node is timed out, and that lasts until it says otherwise, whoever stops talking, or until
the node is seen to transmit again while it can't be read. The count then goes by transmitter drops alone, and says so
(``unread``), since the page has to guess.

It has no clock, tasks or connections: the engine feeds it, and ``wanted`` tells it when to ask.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from .netmap import STALE

# NodeStat's TimeOutTimerState, as app_rpt prints it.
TIMED_OUT, ARMED, RESET = "TIMED OUT!", "ARMED", "RESET"


def parse_state(raw: str) -> str | None:
    """The time-out timer's state in a NodeStat reply; None for a refusal or a reply without one of the three."""
    for line in raw.splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip().lower() == "timeouttimerstate":
            state = value.strip().upper()
            return state if state in (TIMED_OUT, ARMED, RESET) else None
    return None


@dataclass
class _Count:
    polled: float
    transmitting: bool = False
    # When the transmitter last came up or dropped: an answer asked for before then says nothing of now.
    changed: float = float("-inf")
    since: float | None = None
    # With no count running while it transmits: the last time the timer was seen not running.
    rested: float | None = None
    timed_out: bool = False
    unread: bool = False
    # Whether NodeStat has been asked since it last stopped transmitting, which may have been a time-out.
    settled: bool = False


class TimeoutCounts:
    """The count of each of ``nodes``; any other node's polls, events and answers are ignored."""

    def __init__(self, nodes: Iterable[str]) -> None:
        self.nodes = frozenset(nodes)
        self._counts: dict[str, _Count] = {}

    def polled(self, node: str, online: bool, keyed: bool, now: float) -> None:
        """A poll saw the transmitter up or down, or the node away."""
        if node not in self.nodes:
            return
        count = self._counts.get(node)
        if not online:
            self._counts.pop(node, None)
            return
        if count is None or now - count.polled > STALE:
            count = self._counts[node] = _Count(now)
        count.polled = now
        self._transmits(count, keyed, now)

    def keyed(self, node: str, on: bool, now: float) -> None:
        """A key event said the transmitter came up or dropped."""
        if node in self.nodes:
            self._transmits(self._counts.setdefault(node, _Count(now)), on, now)

    def read(self, node: str, state: str | None, asked: float) -> None:
        """What NodeStat, asked at ``asked``, says of the timer (``parse_state``); None when it couldn't be read."""
        count = self._counts.get(node)
        if count is None:
            return
        count.unread = state is None
        if state is None:
            if count.transmitting and count.rested is None:
                count.timed_out = False  # it came up since it last said so, and nobody can say it still is
            if count.transmitting and count.since is None and not count.timed_out:
                count.since = count.rested
            count.settled = not count.transmitting and not count.timed_out
            return
        if asked < count.changed:
            return
        count.timed_out = state == TIMED_OUT
        count.settled = not count.transmitting and not count.timed_out
        if not count.transmitting:
            return
        if state != ARMED:
            count.since, count.rested = None, asked
        elif count.since is None:
            count.since = count.rested

    def wanted(self, node: str) -> bool:
        """Whether NodeStat is worth asking now."""
        count = self._counts.get(node)
        return count is not None and (count.transmitting or count.timed_out or not count.settled)

    def shown(self, node: str, now: float) -> dict[str, Any]:
        """What the map says of a node: ``timed_out``, or since when it counts (``tx_since``), with ``unread`` while
        NodeStat can't be read. Empty with nothing running, or when the node wasn't polled lately."""
        count = self._counts.get(node)
        if count is None or now - count.polled > STALE:
            return {}
        if count.timed_out:
            return {"timed_out": True}
        if count.since is None:
            return {}
        return {"tx_since": round(count.since, 1), **({"unread": True} if count.unread else {})}

    @staticmethod
    def _transmits(count: _Count, on: bool, now: float) -> None:
        if on == count.transmitting:
            return
        count.transmitting, count.changed, count.settled = on, now, False
        count.since, count.rested = (now if on else None), None
        if on and count.unread:
            count.timed_out = False  # nobody can say it cleared, but a timed-out node doesn't transmit
