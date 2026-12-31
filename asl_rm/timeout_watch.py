"""The engine's side of the map's time-out warning (#377): who has a count, when NodeStat is asked, and what the map gets.

The count itself is ``timeout_count.TimeoutCounts``. Each poll, and each ``RPT_TXKEYED`` key event, goes to it, and while
a node transmits or is timed out ``NodeStat`` is asked about once a second, and once more after each drop, in case that
was a time-out. That is apart from the air time figures'
reader and on connections of its own, so it needs no Last heard, changes none of those figures and never holds up a poll.

A hub has no count: its own time-out doesn't stop audio between its links.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from . import limited_view, netmap
from .airtime import NodeStatReader
from .timeout_count import TimeoutCounts, parse_state

log = logging.getLogger("asl_rm")

# How often a node is asked. A little under a second, so polls a second apart each ask.
CADENCE = 0.9
# How long a node that failed to answer is left alone: short beside a time-out of minutes, since the count is a guess
# until it answers.
RETRY = 10.0


class TimeoutWatch:
    """Keeps the count of each of ``nodes``; ``login`` says how each is asked, or ``demo`` answers for it."""

    def __init__(self, nodes: list[str], login: Callable[[str], dict[str, Any] | None], clock: Callable[[], float],
                 demo: Callable[[str, float], str] | None = None) -> None:
        self.counts = TimeoutCounts(nodes)
        self.login = login
        self.clock = clock
        self.reader = NodeStatReader(parse_state, self.counts.read, name="time-outs", missing="time-out state",
                                     instead="its time-out warning can come early", retry=RETRY, demo=demo)

    @classmethod
    def for_engine(cls, engine: Any, demo: Callable[[str, float], str] | None = None) -> TimeoutWatch | None:
        """The engine's; None with the map off, which alone shows it, or with no ``timeout`` that counts."""
        settings = engine.settings
        timed = [node for node in settings.monitored_ids() if settings.node_info(node).timeout]
        hubs = [node for node in timed if not netmap.times_out(settings.node_info(node))]
        if hubs:
            log.warning("nodes.ini: timeout has no effect on a hub (%s): its own time-out doesn't stop audio between its links",
                        ", ".join(hubs))
        nodes = [node for node in timed if node not in hubs]
        if not nodes or not netmap.is_on(settings):
            return None

        def login(node: str) -> dict[str, Any] | None:
            cfg = settings.node_by_id(node)
            return cfg.ami() if cfg is not None else None

        return cls(nodes, login, lambda: engine.clock(), demo)

    def polled(self, snapshot: dict[str, Any]) -> None:
        """One poll of a node, and a read of its NodeStat if one is due; never waits for it."""
        node, now = str(snapshot.get("node")), self.clock()
        self.counts.polled(node, bool(snapshot.get("online")), bool(snapshot.get("tx_keyed")), now)
        if self.counts.wanted(node):
            self.reader.ask(node, self.login(node), now, CADENCE)

    def keyed(self, node: str, on: bool, now: float) -> None:
        """A key event said a node's transmitter came up or dropped."""
        self.counts.keyed(node, on, now)

    def on_map(self, node: str) -> dict[str, Any]:
        """What the map message says of ``node``, cut to what everyone may see."""
        return limited_view.public_timeout(self.counts.shown(node, self.clock()))

    async def settled(self) -> None:
        """Wait for the reads in flight to finish."""
        await self.reader.settled()

    async def close(self) -> None:
        """Stop the reads in flight and close the connections."""
        await self.reader.close()
