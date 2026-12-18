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

A stretch left at one key-up is an unanswered key-up, on the day it started.
Nothing marks the moment it becomes one, so it is counted as it ends and taken
back if an answer comes: the stored figure is right whether or not the service
is running when the quiet has passed. Until then it is ``waiting``, and whoever
reads the figure leaves it out.

Every repeater has a stretch of its own too, of all it heard, its own receiver
and links alike, so a reply over a link answers a call made on it. Only a key-up
on its receiver that no hub heard is judged there: in a hub, the hub judges it.
So a key-up counts where it was heard as it was made, and a repeater joining or
leaving a hub carries what it heard with it.

Each unanswered key-up and each kerchunk is also a moment (fork feature: stats
redesign, arakasi1/sm-elite#235), so the Stats page can mark when it happened:
its day, its start, the hub it counts on (``""`` for a repeater in no hub), the
node it came from, and its kind. An unanswered key-up's moment comes and goes
with its count. A kerchunk is a moment on each hub that heard it, or on no hub
when only its repeater did.

Live counting, the recount at startup and ``import-archive --recount`` all
count through ``QsoCounter``, so they agree.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from math import inf
from statistics import median
from typing import Any, NamedTuple

QSO_QUIET = 300.0
# Key-ups a stretch needs to be a QSO: one key-up and silence is a call nobody answered.
QSO_KEYUPS = 2
# The daily figure of key-ups nobody answered.
UNANSWERED = "unanswered"
# How long past the quiet a key-up still waits: an answer keyed at the last moment shows up a poll or a relay late.
ANSWER_GRACE = 5.0
# The kinds of moment (fork feature: stats redesign, arakasi1/sm-elite#235).
NO_REPLY, KERCHUNK = "no_reply", "kerchunk"

Amounts = dict[tuple[str, str, str], float]
# Each QSO's length so far, by (day, hub, opened, node): the hub's own and each repeater's that took part.
Lengths = dict[tuple[str, str, float, str], float]


class Moment(NamedTuple):
    """When an unanswered key-up or a kerchunk happened (fork feature: stats redesign, arakasi1/sm-elite#235): its
    day, when it started, the hub it counts on (``""`` for none), the node it came from and its kind."""

    day: str
    at: float
    hub: str
    node: str
    kind: str


# Moments added (1) and taken back (-1).
Moments = dict[Moment, int]


class Call(NamedTuple):
    """A key-up counted as unanswered that an answer can still take back: the day it counts on, and when it ended.

    Also when it started and the node it came from, which name its moment.
    """

    day: str
    ended: float
    started: float
    origin: str


@dataclass
class Stretch:
    """Key-ups on one hub (or heard on one repeater) with no gap of ``quiet`` seconds."""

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
    """The open stretch on each hub and repeater, and the counts each finished transmission adds.

    ``day`` gives the day a moment falls on.
    """

    def __init__(self, hubs: Sequence[str], repeaters: Iterable[str], quiet: float, day: Callable[[float], str]):
        self.hubs = list(hubs)
        self.repeaters = set(repeaters)
        self.quiet = quiet
        self.day = day
        self.open: dict[str, Stretch] = {}
        # Each node's unanswered key-ups that might still be answered, or were the last time it heard anything.
        self.calls: dict[str, list[Call]] = {}
        # When the first of the key-ups still going on each node started: it isn't counted until it ends, but it answers.
        self.live: dict[str, float] = {}

    def hearing(self, live: Iterable[Mapping[str, Any]]) -> None:
        """Take the transmissions still going (``network.transmissions`` items), in place of the last ones given."""
        self.live = {}
        for item in live:
            for node in {*(item.get("hubs") or ()), *self._heard_by(item)}:
                self.live[node] = min(self.live.get(node, inf), float(item["started"]))

    def waiting(self, now: float) -> dict[tuple[str, str], int]:
        """Key-ups counted as unanswered that could still be answered at ``now``, by (day, node)."""
        found: dict[tuple[str, str], int] = defaultdict(int)
        for node, call in self._waiting(now):
            found[(call.day, node)] += 1
        return dict(found)

    def waiting_moments(self, now: float) -> set[Moment]:
        """The moments of the key-ups ``waiting`` counts, which whoever reads moments leaves out too."""
        return {self._moment(node, call) for node, call in self._waiting(now)}

    def _waiting(self, now: float) -> Iterator[tuple[str, Call]]:
        for node, calls in self.calls.items():
            for call in calls:
                until = call.ended + self.quiet
                if now < until + ANSWER_GRACE or self.live.get(node, inf) < until:
                    yield node, call

    def _moment(self, node: str, call: Call) -> Moment:
        """An unanswered key-up's moment: on the hub that judged it, or on no hub for a repeater's own."""
        return Moment(call.day, call.started, node if node in self.hubs else "", call.origin, NO_REPLY)

    def add(self, done: Iterable[Mapping[str, Any]]) -> tuple[Amounts, Amounts, Lengths, Moments]:
        """Take transmissions that just finished (``network.transmissions`` items).

        Returns the (day, node, metric) amounts they add, each hub's longest
        QSO so far per day, the lengths of the QSOs they added to, and the
        moments they add or take back; lengths and the longest only ever grow.
        An unanswered key-up that got its answer is an amount of -1, and its
        moment a -1; one counted and answered in the same call is in neither.
        """
        amounts: Amounts = defaultdict(float)
        longest: Amounts = {}
        lengths: Lengths = {}
        moments: Moments = defaultdict(int)
        for item in sorted(done, key=lambda item: float(item["started"])):
            start = float(item["started"])
            node = str(item.get("node"))
            hubs = [hub for hub in item.get("hubs") or () if hub in self.hubs]
            if item.get("kerchunk"):
                self._kerchunk(self.day(start), start, node, hubs, moments)
                continue
            end = float(item["ended"]) if item.get("ended") is not None else start + float(item.get("seconds") or 0)
            repeater = node if item.get("kind") == "local" and node in self.repeaters else None
            # Who it came from: the receiver it was made on, or over a link, the node at the far end.
            origin = node if item.get("kind") == "local" else str(item.get("source") or node)
            for heard_by in self._heard_by(item):
                self._judge(heard_by, start, end, heard_by == repeater and not hubs, amounts, origin, moments)
            for hub in hubs:
                stretch = self._judge(hub, start, end, True, amounts, origin, moments)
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
        return amounts, longest, lengths, {moment: change for moment, change in moments.items() if change}

    def _kerchunk(self, day: str, start: float, node: str, hubs: Sequence[str], moments: Moments) -> None:
        """A kerchunk's moment on each hub that heard it, or with none, its repeater's own."""
        if hubs:
            for hub in hubs:
                moments[Moment(day, start, hub, node, KERCHUNK)] += 1
            # A hub that missed the relay at first (monitor's ``gained``) found it later: a recount puts it there alone.
            moments[Moment(day, start, "", node, KERCHUNK)] -= 1
        elif node in self.repeaters:
            moments[Moment(day, start, "", node, KERCHUNK)] += 1

    def _heard_by(self, item: Mapping[str, Any]) -> list[str]:
        """The repeaters a transmission was heard on: the one it was made on, and those it was passed on to."""
        return [node for node in item.get("heard_on") or [str(item.get("node"))] if node in self.repeaters]

    def _judge(
        self, node: str, start: float, end: float, counts: bool, amounts: Amounts, origin: str, moments: Moments,
    ) -> Stretch:
        """The stretch a key-up heard on ``node`` belongs to, the unanswered key-ups it answers there taken back, and
        itself counted as one if it ``counts`` there and opens a stretch; their moments with them."""
        before = self.open.get(node)
        stretch = self._stretch(node, start, end)
        calls = []
        for call in self.calls.get(node, ()):
            if start - call.ended < self.quiet:
                amounts[(call.day, node, UNANSWERED)] -= 1
                moments[self._moment(node, call)] -= 1
            elif self.live.get(node, inf) - call.ended < self.quiet:
                calls.append(call)
        if counts and stretch is not before:
            amounts[(stretch.day, node, UNANSWERED)] += 1
            call = Call(stretch.day, end, start, origin)
            moments[self._moment(node, call)] += 1
            calls.append(call)
        self.calls[node] = calls
        return stretch

    def _stretch(self, node: str, start: float, end: float) -> Stretch:
        """The stretch a key-up on ``node`` belongs to: the open one, grown to hold it, or after the quiet a new one,
        which leaves the one before it as it stands."""
        stretch = self.open.get(node)
        if stretch is None or start - stretch.ended >= self.quiet:
            stretch = self.open[node] = Stretch(self.day(start), start, end, opened=start)
        stretch.started = min(stretch.started, start)
        stretch.ended = max(stretch.ended, end)
        return stretch

    def close_before(self, day: str) -> None:
        """Stop counting stretches that started before ``day``; key-ups that go on from one are still its own.

        One of a single key-up goes on: nothing but that key-up was counted, so an answer makes it that day's QSO.
        """
        for stretch in self.open.values():
            if stretch.day < day and stretch.keyups >= QSO_KEYUPS:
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
