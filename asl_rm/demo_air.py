"""What the demo's made-up Web SDR receives (#396): who is on the air at any moment, how strong, and the waterfall of it.

``Air.signals`` is the one source of who is there and how strong, so whatever the Web SDR says of a signal agrees with
what it shows. Powers are in dB, where 0 is a signal that fills the radio's range. The noise of a whole band is ``NOISE``,
so that of a channel is NOISE + 10 log10(channel width / sample rate). A real Web SDR's level meter, which its squelch
goes by, is on this scale; its waterfall isn't, and ``FULL_BIN`` is the step between them.

The site's repeaters follow the demo's own traffic. Everyone else keeps to a script by the clock.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from functools import cache
from typing import TYPE_CHECKING

from . import demo
from .web_sdr import megahertz

if TYPE_CHECKING:
    from .monitor import Engine

FM, DMR, CARRIER = "fm", "dmr", "carrier"
NOISE = -26.0
REPEATERS = (-18.0, -21.0, -25.0)  # the site's repeaters' powers, in turn
# Working out who the demo's traffic keys costs more than a line of the waterfall, so it is asked no more often than this.
ASK_AGAIN = 0.3

BINS = 4096
PADDING = 10  # values before the first bin of a line, which a viewer throws away: its decoder settles on them
# What a bin reads for a signal that is all in it and fills the range: the power a transform of BINS gathers in a bin
# through its Hamming window (mean square 0.3974), less the 70 dB a real one takes off (tests/web_sdr/README.md).
FULL_BIN = 10 * math.log10(BINS * BINS * 0.3974) - 70


@dataclass(frozen=True)
class Band:
    """A stretch of spectrum a radio can show, in Hz."""

    name: str
    center: int
    rate: int
    start: int  # where a listener would begin

    def covers(self, frequency: int) -> bool:
        return abs(frequency - self.center) < self.rate / 2


@dataclass(frozen=True)
class Call:
    """A DMR call (#406): from ``start`` to ``end`` in seconds of its station's cycle, in slot 0 or 1, from an ID to a talkgroup."""

    start: float
    end: float
    slot: int
    source: int
    target: int
    alias: str = ""  # the text that the caller's radio sends about a second later, if it has one


@dataclass(frozen=True)
class Signal:
    """Someone on the air: where, in what kind of signal, and with how much power in all of it. ``calls`` are those in a DMR signal."""

    frequency: int
    kind: str
    power: float
    calls: tuple[Call, ...] = ()


@dataclass(frozen=True)
class Station:
    """A frequency somebody made up uses. ``overs`` are (start, end, power) in seconds of each ``cycle``, and ``calls`` what is said
    in them."""

    frequency: int
    kind: str
    overs: tuple[tuple[float, float, float], ...]
    cycle: float
    calls: tuple[Call, ...] = ()

    def signal(self, now: float) -> Signal | None:
        phase = now % self.cycle
        calls = tuple(call for call in self.calls if call.start <= phase < call.end)
        return next((Signal(self.frequency, self.kind, power, calls) for start, end, power in self.overs if start <= phase < end), None)


STATIONS = (
    # A conversation on simplex: one of the two is weaker, and they leave a moment between overs.
    Station(146_520_000, FM, ((0, 9, -24), (10, 17, -34), (18, 24, -24), (25, 36, -34)), 53),
    # Another area's repeater, whose transmitter stays up between two overs.
    Station(146_880_000, FM, ((4, 21, -30), (34, 37, -30)), 47),
    # A DMR repeater: a call in each slot, and then one in both at once. One caller's radio sends no name.
    Station(147_180_000, DMR, ((3, 10, -27), (14, 19, -27), (25, 37, -27)), 41, (
        Call(3, 10, 0, 1_999_001, 64_999, "N0APP Pat"), Call(14, 19, 1, 1_999_002, 64_998),
        Call(25, 34, 0, 1_999_003, 64_999, "N0XKD Robin"), Call(28, 37, 1, 1_999_004, 64_998, "N0XRN Casey"),
    )),
    Station(147_660_000, CARRIER, ((0, 60, -42),), 60),  # weak, and always there
    Station(444_350_000, FM, ((2, 14, -28), (30, 41, -28)), 50),  # so that the other bands aren't dead
    Station(449_300_000, FM, ((6, 18, -29), (27, 33, -29)), 44),
)


class Air:
    """Everyone the demo's radios could receive."""

    def __init__(self, engine: Engine):
        self._engine = engine
        placed = [(node, megahertz(engine.settings.node_info(node).frequency or "")) for node in engine.settings.monitored_ids()]
        self._repeaters = [(node, round(place * 1e6), REPEATERS[index % len(REPEATERS)])
                           for index, (node, place) in enumerate((node, place) for node, place in placed if place is not None)]
        self._keyed: dict[str, tuple[float, bool]] = {}  # when the demo was asked about a repeater, and what it said

    def signals(self, band: Band, now: float) -> list[Signal]:
        """Who is on the air in ``band`` at ``now``."""
        found = [Signal(frequency, FM, power) for node, frequency, power in self._repeaters
                 if band.covers(frequency) and self._transmits(node, now)]
        others = (station.signal(now) for station in STATIONS if band.covers(station.frequency))
        return found + [signal for signal in others if signal is not None]

    def _transmits(self, node: str, now: float) -> bool:
        asked, keyed = self._keyed.get(node, (-math.inf, False))
        if not asked <= now < asked + ASK_AGAIN:
            keyed = demo.snapshot(node, now, self._engine.demo_links)["tx_keyed"]
            self._keyed[node] = now, keyed
        return keyed


def waterfall_line(band: Band, signals: list[Signal]) -> bytes:
    """One line of ``band``'s waterfall, compressed the way a real Web SDR sends it: BINS levels, lowest frequency first."""
    noise = _noise()
    start = random.randrange(len(noise) - BINS)
    levels = noise[start:start + BINS]
    for signal in signals:
        for where, share in _spread(signal, band):
            level = 10 ** (levels[where] / 1000) + share * 10 ** ((signal.power + FULL_BIN) / 10)
            levels[where] = round(1000 * math.log10(level))
    return compress([levels[0]] * PADDING + levels)[0]


@cache
def _noise() -> list[int]:
    """Bins of noise in hundredths of a dB, enough that each line can start somewhere else in them: making 4096 random
    numbers for each would cost more than the rest of it. The spread is a real one's at 2.4 MS/s."""
    return [round(100 * random.gauss(NOISE + FULL_BIN - 10 * math.log10(BINS), 0.45)) for _ in range(4 * BINS)]


def _spread(signal: Signal, band: Band) -> list[tuple[int, float]]:
    """The bins a signal is in, each with its share of the power."""
    width = band.rate / BINS
    place = (signal.frequency - band.center) / width + BINS / 2
    # How far the signal swings to each side, and how soon it has faded beyond that, in Hz. Speech swings FM more or less
    # from one line to the next. A carrier is as wide as the window makes it.
    swing, fade = {FM: (random.uniform(900, 3500), 1500), DMR: (2200, 1300), CARRIER: (0, 0.75 * width)}[signal.kind]
    reach = (swing + 3.4 * fade) / width
    shares = {}
    for where in range(max(0, math.ceil(place - reach)), min(BINS, math.floor(place + reach) + 1)):
        beyond = max(0.0, abs(where - place) * width - swing)
        shares[where] = math.exp(-((beyond / fade) ** 2)) * (1 if signal.kind == CARRIER else random.uniform(0.5, 1.5))
    whole = sum(shares.values())
    return [(where, share / whole) for where, share in shares.items()]


# IMA ADPCM's step sizes. A code is a sign and three bits that say how many quarters of the step to move, and it also moves
# the place in this table.
STEPS = (
    7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130,
    143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796, 876, 963, 1060, 1166, 1282,
    1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871, 5358, 5894, 6484, 7132, 7845, 8630, 9493,
    10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623, 27086, 29794, 32767,
)
# For each place in STEPS: the step, and for each code without its sign how far it moves the value and where it leads.
CODES = tuple(
    (step, tuple((step >> 3) + (step if code & 4 else 0) + (step >> 1 if code & 2 else 0) + (step >> 2 if code & 1 else 0)
                 for code in range(8)),
     tuple(min(len(STEPS) - 1, max(0, place + move)) for move in (-1, -1, -1, -1, 2, 4, 6, 8)))
    for place, step in enumerate(STEPS))


def compress(values: list[int], value: int = 0, place: int = 0) -> tuple[bytes, int, int]:
    """An even number of values as IMA ADPCM, two in a byte, the first in its low half. It goes on from a ``value`` and its
    ``place`` in STEPS, and returns the two it ends with.

    What is made up here is far from the ends of 16 bits, so nothing has to keep the value inside them as a decoder does.
    """
    codes = []
    for wanted in values:
        step, moves, places = CODES[place]
        off = wanted - value
        if off < 0:
            code = -off * 4 // step
            if code > 7:
                code = 7
            value -= moves[code]
            codes.append(code | 8)
        else:
            code = off * 4 // step
            if code > 7:
                code = 7
            value += moves[code]
            codes.append(code)
        place = places[code]
    return bytes([low | high << 4 for low, high in zip(codes[::2], codes[1::2], strict=True)]), value, place
