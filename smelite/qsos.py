"""QSOs (fork feature): stretches of key-ups on a hub between quiet gaps.

A key-up a hub heard directly that starts ``quiet`` seconds or more after the
hub's previous one ended begins a new stretch. A stretch holding at least two
key-ups is a QSO. Kerchunks are left out altogether: they neither extend a
stretch nor break the quiet, so someone checking the repeater doesn't turn two
calls into one conversation. A QSO counts on the day its stretch started, as
soon as its second key-up has ended. On RF we can't tell who talked, so a QSO
says that a conversation happened, not who was in it. A repeater took part in a
QSO when a key-up in it came from the repeater's own receiver. A QSO's length
runs from the start of its first key-up to the end of its last; each hub keeps
the total and the longest.

Each QSO's length is also kept on its own, for the hub and each repeater that
took part, so the page can list them and say what a typical one is (the median,
``typical``). No length makes a QSO a net: nets are planned, never detected
(ADR 0005).

Live counting, the recount at startup and ``import-archive --recount`` all
count through ``QsoCounter``, so they agree.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from statistics import median
from typing import Any

QSO_QUIET = 300.0
# Key-ups a stretch needs to be a QSO: one key-up and silence is a call nobody answered.
QSO_KEYUPS = 2

Amounts = dict[tuple[str, str, str], float]
# Each QSO's length so far, by (day, hub, opened, node): the hub's own and each repeater's that took part.
Lengths = dict[tuple[str, str, float, str], float]


@dataclass
class Stretch:
    """Key-ups on one hub with no gap of ``quiet`` seconds."""

    day: str
    started: float
    ended: float
    # The start of the key-up that opened it: names the QSO, while ``started`` can still move earlier.
    opened: float = 0.0
    keyups: int = 0
    # Repeaters with a key-up in it.
    repeaters: set[str] = field(default_factory=set)
    # The length already counted, once it is a QSO.
    seconds: float = 0.0
    # A stretch from an earlier day seen again after a restart: it was counted then, so it adds nothing.
    closed: bool = False


class QsoCounter:
    """The open stretch on each hub, and the counts each finished transmission adds.

    ``day`` gives the day a moment falls on.
    """

    def __init__(self, hubs: Sequence[str], repeaters: Iterable[str], quiet: float, day: Callable[[float], str]):
        self.hubs = list(hubs)
        self.repeaters = set(repeaters)
        self.quiet = quiet
        self.day = day
        self.open: dict[str, Stretch] = {}

    def add(self, done: Iterable[Mapping[str, Any]]) -> tuple[Amounts, Amounts, Lengths]:
        """Take transmissions that just finished (``network.transmissions`` items).

        Returns the (day, node, metric) amounts they add, each hub's longest
        QSO so far per day, and the lengths of the QSOs they added to; the last
        two only ever grow.
        """
        amounts: Amounts = defaultdict(float)
        longest: Amounts = {}
        lengths: Lengths = {}
        for item in sorted(done, key=lambda item: float(item["started"])):
            if item.get("kerchunk"):
                continue
            start = float(item["started"])
            end = float(item["ended"]) if item.get("ended") is not None else start + float(item.get("seconds") or 0)
            node = str(item.get("node"))
            repeater = node if item.get("kind") == "local" and node in self.repeaters else None
            for hub in item.get("hubs") or ():
                if hub not in self.hubs:
                    continue
                stretch = self._stretch(hub, start, end)
                if stretch.closed:
                    continue
                _keyup(stretch, hub, repeater, amounts)
                if stretch.keyups >= QSO_KEYUPS:
                    length = stretch.ended - stretch.started
                    amounts[(stretch.day, hub, "qso_seconds")] += length - stretch.seconds
                    stretch.seconds = length
                    key = (stretch.day, hub, "qso_longest_seconds")
                    longest[key] = max(longest.get(key, 0.0), length)
                    for node in (hub, *stretch.repeaters):
                        lengths[(stretch.day, hub, stretch.opened, node)] = length
        return amounts, longest, lengths

    def _stretch(self, hub: str, start: float, end: float) -> Stretch:
        """The stretch a key-up on ``hub`` belongs to: the open one, grown to hold it, or after the quiet a new one,
        which leaves the one before it as it stands."""
        stretch = self.open.get(hub)
        if stretch is None or start - stretch.ended >= self.quiet:
            stretch = self.open[hub] = Stretch(self.day(start), start, end, opened=start)
        stretch.started = min(stretch.started, start)
        stretch.ended = max(stretch.ended, end)
        return stretch

    def close_before(self, day: str) -> None:
        """Stop counting stretches that started before ``day``; key-ups that go on from one are still its own."""
        for stretch in self.open.values():
            if stretch.day < day:
                stretch.closed = True


def typical(lengths: Iterable[float]) -> float:
    """A typical QSO length: the median, which one very long QSO hardly moves; 0 without any."""
    found = list(lengths)
    return median(found) if found else 0.0


def _keyup(stretch: Stretch, hub: str, repeater: str | None, amounts: Amounts) -> None:
    """Count one key-up into a stretch: the QSO at its second key-up, and each repeater as it first takes part."""
    stretch.keyups += 1
    joined = repeater is not None and repeater not in stretch.repeaters
    if joined:
        stretch.repeaters.add(repeater)
    if stretch.keyups == QSO_KEYUPS:
        amounts[(stretch.day, hub, "qsos")] += 1
        for taking_part in stretch.repeaters:
            amounts[(stretch.day, taking_part, "qsos")] += 1
    elif stretch.keyups > QSO_KEYUPS and joined:
        amounts[(stretch.day, repeater, "qsos")] += 1
