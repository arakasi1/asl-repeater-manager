"""A viewer for the OpenWebRX+ that tools/openwebrx.sh runs, and the decoding its scripts need.

It only connects to this machine: it changes bands, which nobody may do on somebody else's Web SDR.
"""

import asyncio
import json
import time
from collections.abc import Callable

import aiohttp
import numpy as np

STEPS = [
    7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97, 107,
    118, 130, 143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796, 876, 963,
    1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871, 5358, 5894,
    6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623, 27086, 29794,
    32767,
]  # the IMA ADPCM standard's
INDEX_MOVES = (-1, -1, -1, -1, 2, 4, 6, 8)
PADDING = 10  # values before the first bin of an ADPCM waterfall line
SYNC = b"SYNC"
BLOCK_BYTES = 1001  # of audio after each SYNC and its 4 bytes
WATERFALL, AUDIO, HD_AUDIO = 1, 2, 4


def adpcm(data: bytes, predictor: int = 0, index: int = 0) -> list[int]:
    """IMA ADPCM as 16-bit samples, the low half of each byte first."""
    out = []
    for byte in data:
        for code in (byte & 15, byte >> 4):
            step = STEPS[index]
            move = (step >> 3) + (step if code & 4 else 0) + (step >> 1 if code & 2 else 0) + (step >> 2 if code & 1 else 0)
            predictor = max(-32768, min(32767, predictor - move if code & 8 else predictor + move))
            index = max(0, min(88, index + INDEX_MOVES[code & 7]))
            out.append(predictor)
    return out


def waterfall_lines(data: bytes, size: int, compression: str) -> list[np.ndarray]:
    """The lines in one message's data, in dB, lowest frequency first."""
    length = size * 4 if compression == "none" else (size + PADDING) // 2
    if len(data) % length:
        raise ValueError(f"{len(data)} bytes isn't a whole number of {length}-byte lines")
    lines = [data[start:start + length] for start in range(0, len(data), length)]
    if compression == "none":
        return [np.frombuffer(line, "<f4").astype(float) for line in lines]
    return [np.array(adpcm(line)[PADDING:]) / 100 for line in lines]


def audio_blocks(stream: bytes) -> list[bytes]:
    """The ADPCM audio between one SYNC and the next, its 4 bytes of decoder state first. What came before is dropped."""
    return stream.split(SYNC)[1:]


def audio_samples(stream: bytes, compression: str) -> np.ndarray:
    """Audio messages' data, joined, as samples from -1 to 1."""
    if compression == "none":
        return np.frombuffer(stream[:len(stream) // 2 * 2], "<i2") / 32768
    out: list[int] = []
    for block in audio_blocks(stream):
        if len(block) > 4:
            index, predictor = np.frombuffer(block[:4], "<i2").tolist()
            out += adpcm(block[4:], predictor, index)
    return np.array(out) / 32768


def tone(samples: np.ndarray, rate: int) -> tuple[float, float]:
    """The strongest frequency and the share of the sound's power within 30 Hz of it. Nothing to hear is (0, 0)."""
    if len(samples) < rate // 10:
        return 0.0, 0.0
    power = np.abs(np.fft.rfft(samples * np.hanning(len(samples)))) ** 2
    hertz = np.fft.rfftfreq(len(samples), 1 / rate)
    power[hertz < 50] = 0
    best = hertz[power.argmax()]
    return float(best), float(power[np.abs(hertz - best) < 30].sum() / power.sum())


class Viewer:
    """One connection. Everything that arrives is kept, with the time since it opened."""

    RATE = 12000
    _last_opened = 0.0

    def __init__(self, port: int, name: str = "viewer", address: str | None = None, spaced: bool = True) -> None:
        self.url = f"http://127.0.0.1:{port}/ws/"
        self.name, self.address, self.spaced = name, address, spaced
        self.messages: list[tuple[float, dict]] = []
        self.binary: list[tuple[float, int, bytes]] = []
        self.sent: list[tuple[float, dict]] = []
        self.config: dict = {}
        self.greeting = ""
        self.closed: float | None = None
        self.dropped = False  # the server closed it, before we did

    async def __aenter__(self) -> "Viewer":
        # Several at once from one address get it banned.
        while self.spaced and (wait := Viewer._last_opened + 2 - time.monotonic()) > 0:
            await asyncio.sleep(wait)
        Viewer._last_opened = self.opened = time.monotonic()
        self.session = aiohttp.ClientSession()
        # The server believes this header from a private address, so one machine can be several visitors.
        headers = {"X-Forwarded-For": self.address} if self.address else None
        self.socket = await self.session.ws_connect(self.url, headers=headers, max_msg_size=0)
        await self.socket.send_str(f"SERVER DE CLIENT client={self.name} type=receiver")
        self.reader = asyncio.create_task(self._read())
        return self

    async def __aexit__(self, *_: object) -> None:
        self.dropped = self.closed is not None
        await self.socket.close()
        await self.reader
        await self.session.close()

    @property
    def now(self) -> float:
        """Seconds since it connected."""
        return time.monotonic() - self.opened

    async def _read(self) -> None:
        async for message in self.socket:
            if message.type is aiohttp.WSMsgType.BINARY:
                self.binary.append((self.now, message.data[0], message.data[1:]))
            elif message.type is aiohttp.WSMsgType.TEXT and not self.greeting:
                self.greeting = message.data
            elif message.type is aiohttp.WSMsgType.TEXT:
                content = json.loads(message.data)
                self.messages.append((self.now, content))
                if content["type"] == "config":
                    self.config.update(content["value"])
        self.closed = self.now

    async def until(self, ready: Callable[[], object], what: str, limit: float = 40) -> None:
        """Wait for something to be true."""
        end = self.now + limit
        while not ready():
            if self.now > end or self.closed is not None:
                raise TimeoutError(f"{'closed' if self.closed else 'nothing'} while waiting for {what}")
            await asyncio.sleep(0.02)

    async def ready(self) -> None:
        """Wait for the whole opening: the radio's settings, a waterfall line and the lists."""
        await self.until(lambda: self.seen("profiles") and self.of(WATERFALL) and "center_freq" in self.config, "the opening")

    async def send(self, kind: str, **content: object) -> float:
        """Send one message. Returns when."""
        self.sent.append((self.now, {"type": kind, **content}))
        await self.socket.send_str(json.dumps(self.sent[-1][1]))
        return self.now

    async def listen(self, freq: int, mod: str = "nfm", cut: tuple[int, int] = (-4000, 4000), squelch: float = -150) -> float:
        """Tune, and start the audio. Returns when."""
        await self.send("connectionproperties", params={"output_rate": self.RATE, "hd_output_rate": 48000})
        await self.tune(freq, mod, cut, squelch)
        return await self.send("dspcontrol", action="start")

    async def tune(self, freq: int, mod: str = "nfm", cut: tuple[int, int] = (-4000, 4000), squelch: float = -150) -> float:
        """Everything a listener sets, in one message. Returns when."""
        return await self.send("dspcontrol", params={
            "offset_freq": freq - self.config["center_freq"], "mod": mod, "low_cut": cut[0], "high_cut": cut[1],
            "squelch_level": squelch, "secondary_mod": False})

    def seen(self, kind: str, since: float = 0, until: float = float("inf")) -> list[dict]:
        """The JSON messages of a type that arrived in a stretch of time."""
        return [content for when, content in self.messages if content["type"] == kind and since <= when < until]

    def of(self, kind: int, since: float = 0, until: float = float("inf")) -> list[bytes]:
        """The binary messages of a type that arrived in a stretch of time, without their first byte."""
        return [data for when, number, data in self.binary if number == kind and since <= when < until]

    def heard(self, since: float = 0, until: float = float("inf")) -> np.ndarray:
        """What the audio of a stretch of time decodes to."""
        return audio_samples(b"".join(self.of(AUDIO, since, until)), self.config["audio_compression"])

    def lines(self, since: float = 0, until: float = float("inf")) -> np.ndarray:
        """The waterfall of a stretch of time, a row for each line."""
        found = [waterfall_lines(data, self.config["fft_size"], self.config["fft_compression"])
                 for data in self.of(WATERFALL, since, until)]
        return np.array([line for lines in found for line in lines])

    def meter(self, since: float = 0, until: float = float("inf")) -> np.ndarray:
        """The signal levels that arrived, in dB."""
        return 10 * np.log10(np.array([message["value"] for message in self.seen("smeter", since, until)]))

    def level(self, freq: int, width: int, lines: np.ndarray) -> np.ndarray:
        """The mean power of each line between width / 2 below and above a frequency, in dB."""
        center, rate, size = (self.config[key] for key in ("center_freq", "samp_rate", "fft_size"))
        first, last = (round((edge - center + rate / 2) * size / rate) for edge in (freq - width / 2, freq + width / 2))
        return 10 * np.log10((10 ** (lines[:, first:last + 1] / 10)).mean(axis=1))


async def get_banned(port: int, address: str, apart: float = 0.2) -> list[Viewer]:
    """Connect from one address, each a moment after the last, until it is banned or has ten. Returns the connections."""
    viewers: list[Viewer] = []
    while len(viewers) < 10 and not any(viewer.seen("backoff") for viewer in viewers):
        viewers.append(Viewer(port, f"tab {len(viewers) + 1}", address, spaced=False))
        await viewers[-1].__aenter__()
        await asyncio.sleep(apart)
    await asyncio.sleep(1)
    for viewer in viewers:
        await viewer.__aexit__()
    return viewers
