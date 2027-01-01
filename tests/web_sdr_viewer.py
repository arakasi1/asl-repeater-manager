"""What the tests of the made-up Web SDR (#396) share: the captures in tests/web_sdr/, a viewer that connects to a
dashboard's made-up one, and a decoder of compressed waterfall lines. test_demo_web_sdr.py holds the decoder to the
captures, so what it makes of our lines is what a page that reads a real Web SDR makes of them.
"""

import asyncio
import base64
import json
import struct
from collections.abc import Callable
from math import cos, hypot, log10, pi, sin
from pathlib import Path

import aiohttp

CAPTURES = Path(__file__).resolve().parent / "web_sdr"
HELLO = "SERVER DE CLIENT client=test type=receiver"
WATERFALL = 1
PADDING = 10  # values before the first bin of a compressed line
LIMIT = 10  # seconds: only how long a failing test waits

AUDIO = 2
RATE = 12000  # audio samples a second
BLOCK = 1001  # bytes of compressed audio after each SYNC and its four bytes

# The IMA ADPCM standard's two tables.
STEPS = [
    7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130,
    143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796, 876, 963, 1060, 1166, 1282,
    1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871, 5358, 5894, 6484, 7132, 7845, 8630, 9493,
    10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623, 27086, 29794, 32767,
]
INDEX_MOVES = (-1, -1, -1, -1, 2, 4, 6, 8)


def capture(name: str) -> dict:
    """One of the captures, as tests/web_sdr/README.md describes them."""
    return json.loads((CAPTURES / f"{name}.json").read_text(encoding="utf-8"))


def captured(name: str) -> list[dict | str | bytes]:
    """What the real one sent in a capture, in order: each text message parsed, each binary one whole."""
    return [base64.b64decode(message["binary"]) if "binary" in message else message["received"]
            for message in capture(name)["messages"] if "sent" not in message]


def decode(line: bytes) -> list[int]:
    """A compressed waterfall line in hundredths of a dB, lowest frequency first."""
    return unpack(line, 0, 0)[PADDING:]


def decode_audio(messages: list[bytes]) -> list[int]:
    """A connection's audio messages, from its first SYNC on, as 16-bit samples."""
    stream = b"".join(message[1:] for message in messages)
    found, at = [], stream.find(b"SYNC")
    while at >= 0 and len(stream) > at + 8:
        if stream[at:at + 4] != b"SYNC":
            raise AssertionError(f"no SYNC where one has to be, at {at}")
        index, predictor = struct.unpack("<hh", stream[at + 4:at + 8])
        found += unpack(stream[at + 8:at + 8 + BLOCK], predictor, index)
        at += 8 + BLOCK
    return found


def tone(samples: list[int], tones: range = range(50, 3000, 50)) -> tuple[int, float]:
    """The strongest of some tones, in Hz, and its share of all the sound's power."""
    def strength(hertz: int) -> float:
        turn = 2 * pi * hertz / RATE
        return hypot(sum(one * cos(turn * at) for at, one in enumerate(samples)), sum(one * sin(turn * at) for at, one in enumerate(samples)))
    best = max(tones, key=strength)
    return best, 2 * strength(best) ** 2 / len(samples) / max(1, sum(one * one for one in samples))


def unpack(data: bytes, predictor: int, index: int) -> list[int]:
    """IMA ADPCM from a state on, two values in a byte, the first in its low half."""
    found = []
    for byte in data:
        for code in (byte & 15, byte >> 4):
            step = STEPS[index]
            move = (step >> 3) + (step if code & 4 else 0) + (step >> 1 if code & 2 else 0) + (step >> 2 if code & 1 else 0)
            predictor = max(-32768, min(32767, predictor - move if code & 8 else predictor + move))
            index = max(0, min(88, index + INDEX_MOVES[code & 7]))
            found.append(predictor)
    return found


def power(line: list[int], first: int, last: int) -> float:
    """The mean power of a line's bins from ``first`` to ``last``, in dB."""
    bins = line[first:last + 1]
    return dB(sum(10 ** (value / 1000) for value in bins) / len(bins))


def dB(power: float) -> float:
    return 10 * log10(power)


class Viewer:
    """One connection to a dashboard's made-up Web SDR. It reads only when asked, and keeps everything in order."""

    def __init__(self, client, headers: dict | None = None, hello: str | None = HELLO):
        self.client, self.headers, self.hello = client, headers or {}, hello
        self.got: list[dict | str | bytes] = []
        self.config: dict = {}
        self.code: int | None = None  # what the other side closed it with

    async def __aenter__(self) -> "Viewer":
        address = (await (await self.client.get("/api/bootstrap", headers=self.headers)).json())["web_sdr"]["url"]
        self.socket = await self.client.ws_connect(f"/{address}ws/", headers=self.headers)
        if self.hello is not None:
            await self.socket.send_str(self.hello)
        return self

    async def __aexit__(self, *_exc) -> None:
        await self.socket.close()

    async def send(self, kind: str, **content) -> None:
        await self.socket.send_str(json.dumps({"type": kind, **content}))

    async def read(self) -> dict | str | bytes | None:
        """The next message, or None when the other side has closed."""
        message = await self.socket.receive()
        if message.type is aiohttp.WSMsgType.BINARY:
            self.got.append(message.data)
        elif message.type is aiohttp.WSMsgType.TEXT:
            self.got.append(json.loads(message.data) if message.data.startswith("{") else message.data)
            if kind(self.got[-1]) == "config":
                self.config.update(self.got[-1]["value"])
        else:
            # An older aiohttp's close_code is then that of its own answer.
            self.code = message.data if message.type is aiohttp.WSMsgType.CLOSE else self.socket.close_code
            return None
        return self.got[-1]

    async def until(self, done: Callable[[dict | str | bytes], bool]) -> list[dict | str | bytes]:
        """Everything that comes up to and including the first message that ``done`` takes."""
        start = len(self.got)
        async with asyncio.timeout(LIMIT):  # for all of it, since lines never stop coming
            while (message := await self.read()) is not None:
                if done(message):
                    return self.got[start:]
        raise AssertionError(f"it closed first, after {[kind(message) for message in self.got[start:]]}")

    async def opening(self) -> list[dict | str | bytes]:
        """Everything a viewer gets when it connects."""
        return await self.until(lambda message: kind(message) == "cpuusage")

    async def line(self) -> list[int]:
        """The next waterfall line, decoded."""
        return decode((await self.until(lambda message: kind(message) == "waterfall"))[-1][1:])

    async def listen(self, frequency: int, squelch: float = -150, **params) -> None:
        """Tune and start the audio, as a page does."""
        await self.send("dspcontrol", params={"squelch_level": squelch, "offset_freq": frequency - self.config["center_freq"], "mod": "nfm",
                                              "low_cut": -4000, "high_cut": 4000, "secondary_mod": False, **params})
        await self.send("dspcontrol", action="start")

    async def hear(self, count: int) -> list[bytes]:
        """The next audio messages."""
        found = []
        for _ in range(count):
            found.append((await self.until(lambda message: kind(message) == "audio"))[-1])
        return found

    async def rest(self) -> None:
        """Read until the other side closes."""
        async with asyncio.timeout(LIMIT):
            while await self.read() is not None:
                pass

    def bin(self, frequency: int) -> int:
        """Where a frequency is in a line of the band shown."""
        center, rate, size = (self.config[key] for key in ("center_freq", "samp_rate", "fft_size"))
        return round((frequency - center + rate / 2) * size / rate)


def kind(message: dict | str | bytes) -> str:
    """What a message is: a JSON message's type, ``greeting``, ``waterfall`` or ``audio``."""
    if isinstance(message, bytes):
        return {WATERFALL: "waterfall", AUDIO: "audio"}.get(message[0], f"binary {message[0]}")
    return message["type"] if isinstance(message, dict) else "greeting"
