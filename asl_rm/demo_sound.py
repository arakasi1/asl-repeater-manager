"""What a listener to the demo's made-up Web SDR hears (#400): tones for whoever is on the air, and hiss for nobody. And what it
is told of a DMR call (#406).

``demo_air.Air`` says who is there and how strong, so what is heard agrees with the waterfall. A ``Receiver`` is one
listener's: it takes the settings a real one takes, goes by them, and packs its audio as a real one does (tests/web_sdr/).
It makes the sound of a sixteenth of a second at a time, in about half a millisecond.
"""

from __future__ import annotations

import math
import random
import struct
from functools import cache
from typing import Any

from .demo_air import CARRIER, DMR, FM, NOISE, Band, Call, Signal, compress

RATE = 12_000  # samples a second
PIECE = RATE // 16  # samples in a message, as a real one sends them
SECONDS = PIECE / RATE
BLOCK = 1001  # bytes of audio after each SYNC and the decoder's state
TAIL = 7  # messages that still come after the squelch has closed: a real one takes 0.4 s
LOUD = 12_000  # the tones' peak, of 32767. What is packed has no check for more than fits
# Messages' time from hearing a DMR signal until it knows what is in it, and from a call's first word until the caller's text.
FINDS, NAMES = 5, 16
CLOSE = 5_000  # Hz to the side at which a signal is still heard
DIGITAL = ("dmr", "dstar", "nxdn", "ysf", "p25", "m17", "tetra")  # modes that take no notice of the squelch
MODES = ("nfm", "am", "lsb", "usb", "cw", *DIGITAL)
TONE = [round(LOUD * math.sin(2 * math.pi * at / RATE)) for at in range(RATE)]  # one turn


def notes(frequency: int) -> tuple[int, int]:
    """The two tones, in Hz, that whoever transmits on a frequency is heard as, in turn."""
    low = 400 + frequency // 5000 % 16 * 50
    return low, low * 5 // 4


@cache
def _hiss() -> list[int]:
    """Noise, enough that each message can take another stretch of it."""
    return [max(-LOUD, min(LOUD, round(random.gauss(0, LOUD / 3)))) for _ in range(4 * RATE)]


def _whole(value: Any) -> bool:
    return type(value) is int and abs(value) < 10 ** 10


# What a real one takes for each setting; anything else makes it leave out the rest of the message, without a word.
TAKES = {
    "offset_freq": _whole, "low_cut": _whole, "high_cut": _whole,
    "mod": lambda value: isinstance(value, str) and value in MODES,
    "squelch_level": lambda value: type(value) in (int, float) and -1e6 < value < 1e6,
    "secondary_mod": lambda value: value is False,
}


def _of_slot(slot: int, **known: str) -> dict[str, str]:
    return {"protocol": "DMR", "slot": str(slot), **dict(sorted(known.items()))}


class Receiver:
    """One listener's settings, and the audio that comes of them."""

    def __init__(self, band: Band):
        self._set: dict[str, Any] = {"offset_freq": band.start - band.center, "low_cut": -4000, "high_cut": 4000, "mod": "nfm",
                                     "squelch_level": -150, "secondary_mod": False}
        self._tail = 0  # messages still to come after the squelch closed
        self._turn = 0  # where in TONE the tone is, so that one piece goes on where the last ended
        self._pieces = 0
        self._left = 0  # bytes until the next SYNC
        self._value = self._place = 0  # the packing's state
        self._heard = 0  # for how many messages' time there has been a DMR signal
        self._calls: dict[int, tuple[Call, int]] = {}  # by slot, what was told of, and when by _heard

    def tune(self, params: dict[str, Any]) -> None:
        for name, value in params.items():
            takes = TAKES.get(name)
            if takes is None:
                continue
            if not takes(value):
                return
            if name in ("offset_freq", "mod") and value != self._set[name]:
                self._heard, self._calls = 0, {}  # another decoder, which has heard nothing yet
            self._set[name] = value

    def hear(self, band: Band, signals: list[Signal]) -> bytes | None:
        """The next message's audio, or None while there is none to send."""
        here = self._here(band, signals)
        strongest = max(here, key=lambda signal: signal.power, default=None)
        mode = self._set["mod"]
        if mode in DIGITAL:
            return self._pack(self._tones(strongest.frequency)) if strongest and strongest.kind == mode else None
        if self._level(band, here) > self._set["squelch_level"]:
            self._tail = TAIL
        elif self._tail:
            self._tail -= 1
        else:
            return None
        if strongest and strongest.kind == FM:
            return self._pack(self._tones(strongest.frequency))
        start = random.randrange(len(_hiss()) - PIECE)
        hiss = _hiss()[start:start + PIECE]
        return self._pack([value // 16 for value in hiss] if strongest and strongest.kind == CARRIER else hiss)

    def meter(self, band: Band, signals: list[Signal]) -> float:
        """How strong the channel is, as the power a real one's ``smeter`` message has: 1 fills the radio's range."""
        return 10 ** (self._level(band, self._here(band, signals)) / 10)

    def told(self, band: Band, signals: list[Signal]) -> list[dict[str, str]]:
        """What there is to say of DMR calls since the last time, as a real one's ``metadata`` messages (tests/web_sdr/audio-dmr.json).
        It is to be asked as often as ``hear``. Each message has all that is known of a slot, and one with no source ends its call."""
        if self._set["mod"] != DMR:
            return []
        signal = next((one for one in self._here(band, signals) if one.kind == DMR), None)
        ends = [_of_slot(slot, sync="data") for slot, (call, _since) in self._calls.items() if signal is None or call not in signal.calls]
        self._calls = {slot: told for slot, told in self._calls.items() if signal is not None and told[0] in signal.calls}
        if signal is None:
            heard, self._heard = self._heard, 0
            return [*ends, _of_slot(0), _of_slot(1)] if heard >= FINDS else []
        self._heard += 1
        if self._heard < FINDS:
            return []
        found = [_of_slot(1, sync="data"), _of_slot(0, sync="data")] if self._heard == FINDS else ends
        for call in signal.calls:
            known = {"source": str(call.source), "target": str(call.target), "type": "group"}
            if call.slot not in self._calls:
                self._calls[call.slot] = call, self._heard
                found += [_of_slot(call.slot, sync=sync, **known) for sync in ("data", "voice")]
            elif call.alias and self._heard == self._calls[call.slot][1] + NAMES:
                found.append(_of_slot(call.slot, sync="voice", talkeralias=call.alias, **known))
        return found

    def _here(self, band: Band, signals: list[Signal]) -> list[Signal]:
        """Whoever is on the channel."""
        frequency = band.center + self._set["offset_freq"]
        return [signal for signal in signals if abs(signal.frequency - frequency) <= CLOSE]

    def _level(self, band: Band, here: list[Signal]) -> float:
        """What the squelch goes by: the channel's noise and everyone on it, in dB."""
        width = max(1, self._set["high_cut"] - self._set["low_cut"])
        return 10 * math.log10(10 ** (NOISE / 10) * width / band.rate + sum(10 ** (signal.power / 10) for signal in here))

    def _tones(self, frequency: int) -> list[int]:
        """The first note for half a second, then the second for a quarter."""
        self._pieces += 1
        hertz = notes(frequency)[self._pieces % 12 >= 8]
        start, self._turn = self._turn, (self._turn + hertz * PIECE) % RATE
        return [TONE[(start + hertz * at) % RATE] for at in range(PIECE)]

    def _pack(self, samples: list[int]) -> bytes:
        """Compressed, with a SYNC and the decoder's state before every BLOCK bytes."""
        out = []
        while samples:
            if not self._left:
                out.append(struct.pack("<4shh", b"SYNC", self._place, self._value))
                self._left = BLOCK
            count = min(self._left, len(samples) // 2)
            data, self._value, self._place = compress(samples[:2 * count], self._value, self._place)
            out.append(data)
            self._left -= count
            samples = samples[2 * count:]
        return b"".join(out)
