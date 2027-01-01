"""Writes tests/web_sdr/ again: what a real OpenWebRX+ sent, and what it decodes to. README.md there describes the files.

    python3 capture.py PORT

It starts tools/openwebrx.sh twice, with different settings, and stops it. About three minutes.
"""

import asyncio
import base64
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

from bands import RADIOS, Band
from client import AUDIO, PADDING, WATERFALL, Viewer, adpcm, audio_blocks, get_banned, tone

REPO = Path(__file__).resolve().parents[2]
TOOL, OUT = REPO / "tools" / "openwebrx.sh", REPO / "tests" / "web_sdr"
CONTAINER = "asl-rm-openwebrx"
TWO, SEVENTY, UHF = RADIOS["vhf"].bands["2m"], RADIOS["vhf"].bands["70cm"], RADIOS["uhf"].bands["70cm"]
DIGITAL = next(signal.freq for signal in TWO.signals if signal.kind == "dmr")
CLOSED, OPEN = 100, -150
# About this machine rather than the protocol, so each gets a made-up value.
OURS = {"temperature": 50, "cpuusage": 0.1, "battery": 100}
# The image's Python still has a decoder for IMA ADPCM, which wants the halves of each byte the other way around.
REFERENCE = """import audioop, sys
data = bytes(byte >> 4 | (byte & 15) << 4 for byte in sys.stdin.buffer.read())
sys.stdout.buffer.write(audioop.adpcm2lin(data, 2, (int(sys.argv[1]), int(sys.argv[2])))[0])"""


def packed(data: bytes | np.ndarray) -> str:
    """Bytes, or 16-bit numbers, as base64."""
    return base64.b64encode(data if isinstance(data, bytes) else data.astype("<i2").tobytes()).decode()


def reference(data: bytes, predictor: int = 0, index: int = 0) -> np.ndarray:
    """ADPCM decoded by a program that isn't ours, which ours has to agree with."""
    run = subprocess.run(["docker", "exec", "--interactive", CONTAINER, "python3", "-W", "ignore", "-c", REFERENCE, str(predictor), str(index)],
                         input=data, stdout=subprocess.PIPE, check=True)
    values = np.frombuffer(run.stdout, "<i2")
    assert values.tolist() == adpcm(data, predictor, index), "our decoder differs from the reference"
    return values


def reference_audio(stream: bytes) -> np.ndarray:
    """The reference decoder's samples for a stream of audio with SYNCs."""
    parts = [reference(block[4:], *np.frombuffer(block[:4], "<i2")[::-1].tolist())
             for block in audio_blocks(stream) if len(block) > 4]
    return np.concatenate(parts)


def events(viewer: Viewer, since: float = 0, until: float = float("inf"), kinds: tuple[int, ...] = (WATERFALL, AUDIO)) -> list[dict]:
    """What was sent and received in a stretch of time, in order, binary messages whole and in base64."""
    found = [(0.0, {"received": viewer.greeting})] if since == 0 else []
    for when, content in viewer.sent:
        found.append((when, {"sent": content}))
    for when, content in viewer.messages:
        kind = content["type"]
        found.append((when, {"received": {"type": kind, "value": OURS[kind]} if kind in OURS else content}))
    for when, kind, data in viewer.binary:
        if kind in kinds:
            found.append((when, {"binary": packed(bytes([kind]) + data)}))
    return [{"at": round(when - since, 3), **content} for when, content in sorted(found, key=lambda pair: pair[0])
            if since <= when < until]


def write(name: str, about: str, messages: list[dict], expected: dict, settings: dict | None = None) -> None:
    """One capture's file, a line for each message. settings is what the earlier config messages had added up to."""
    head = {"about": about, **({"settings": settings} if settings else {}), **({"expected": expected} if expected else {})}
    lines = ",\n".join("  " + json.dumps(message) for message in messages)
    text = json.dumps(head, indent=1)[:-2] + ',\n "messages": [\n' + lines + "\n ]\n}\n"
    (OUT / f"{name}.json").write_text(text)
    print(f"{name}: {len(messages)} messages, {len(text) // 1024} KiB")


def settings_of(viewer: Viewer) -> dict:
    """The settings in force, without the long list of colors."""
    return {key: value for key, value in viewer.config.items() if key != "waterfall_colors"}


async def on_air(viewer: Viewer, here: Band) -> float:
    """Wait until every signal of the band that comes and goes is there. Returns when."""
    def all_there() -> bool:
        latest = viewer.lines(viewer.now - 0.3)[-1:]
        return len(latest) and all(viewer.level(signal.freq, 6000, latest)[0] > -50 for signal in here.signals if not signal.steady)
    await viewer.until(all_there, "the signals")
    return viewer.now


async def waterfall(viewer: Viewer, name: str, here: Band, count: int = 4) -> None:
    """Some lines with every signal on the air, the steady carriers' bins, and smeter on an empty channel meanwhile."""
    start = await viewer.listen(here.empty) + 1
    await asyncio.sleep(11)
    meter = viewer.meter(start)
    start = await on_air(viewer, here)
    await viewer.until(lambda: len(viewer.of(WATERFALL, start)) >= count, "the lines")
    messages = [event for event in events(viewer, start, kinds=(WATERFALL,)) if "binary" in event][:count]
    size, rate = viewer.config["fft_size"], viewer.config["samp_rate"]
    raw = [base64.b64decode(message["binary"])[1:] for message in messages]
    if viewer.config["fft_compression"] == "adpcm":
        decoded = {"hundredths_of_a_db": [packed(reference(line)[PADDING:]) for line in raw]}
    else:
        decoded = {"first_bins_db": [np.frombuffer(line, "<f4")[:8].round(3).tolist() for line in raw]}
    write(name, f"{count} waterfall lines of the {here.name} band, {size} bins, {viewer.config['fft_compression']}", messages, {
        **decoded,
        "fm_signals": [signal.freq for signal in here.signals if signal.kind == "fm"],
        "carriers": [{"frequency": signal.freq, "bin": round((signal.freq - here.center + rate / 2) * size / rate)}
                     for signal in here.signals if signal.kind == "carrier"],
        "empty_channel": {"frequency": here.empty, "low_cut": -4000, "high_cut": 4000, "smeter_db": round(meter.mean(), 2)},
    }, settings_of(viewer))


async def audio(viewer: Viewer, name: str, about: str, since: float, until: float, hertz: int, whole: bool = False) -> None:
    """A stretch of audio from its first message on, and what it decodes to: every sample if whole, or else its tone."""
    stream = b"".join(viewer.of(AUDIO, since, until))
    compressed = viewer.config["audio_compression"] == "adpcm"
    values = reference_audio(stream) if compressed else np.frombuffer(stream[:len(stream) // 2 * 2], "<i2")
    heard, share = tone(values / 32768, viewer.RATE)
    assert abs(heard - hertz) < 15 and share > 0.9, f"{name}: heard {heard:.0f} Hz, {share:.0%} of it"
    write(name, about, events(viewer, since, until, (AUDIO,)), {
        "rate": viewer.RATE, "tone_hz": hertz, "samples": len(values),
        **({"pcm": packed(values)} if whole else {}),
    }, settings_of(viewer))


async def first(port: int) -> None:
    """Everything that needs the usual settings: compressed waterfall and audio."""
    async with Viewer(port) as viewer:
        await viewer.ready()
        # The whole of the opening has come by the time the processor's use has; a few lines are enough of the rest.
        await viewer.until(lambda: viewer.seen("cpuusage") and len(viewer.of(WATERFALL)) > 2, "the whole opening")
        opening = events(viewer, kinds=(WATERFALL,))
        spare = [event for event in opening if "binary" in event][3:]
        write("opening", "everything a viewer gets when it connects, with its first three waterfall lines",
              [event for event in opening if event not in spare], {"settings_after": settings_of(viewer)})

        await waterfall(viewer, "waterfall-2m", TWO)
        start = await viewer.tune(TWO.signals[0].freq) + 1
        await asyncio.sleep(2.2)
        await audio(viewer, "audio-fm", "a second of an FM signal with a 1000 Hz tone; it begins in the middle of a block",
                    start, start + 1, 1000, whole=True)

        # Stop and Listen again, with the whole of the second between.
        await asyncio.sleep(1)  # what waited while the last capture was decoded
        start = viewer.now
        await asyncio.sleep(0.4)
        await viewer.send("dspcontrol", params={"squelch_level": CLOSED})
        await asyncio.sleep(1.5)
        await viewer.send("dspcontrol", params={"squelch_level": OPEN})
        await asyncio.sleep(0.6)
        await audio(viewer, "audio-stop", "FM, the squelch closed and opened again: the gap is where no audio came",
                    start, viewer.now, 1000)

        # From one call's end to the next one's, less most of the quiet between: an end is a slot with nothing else said of it.
        start = await viewer.tune(DIGITAL, "dmr", (-6250, 6250)) + 1

        def ends() -> list[float]:
            return [when for when, message in viewer.messages if when > start and message["type"] == "metadata"
                    and message["value"].keys() == {"protocol", "slot"}]
        await viewer.until(ends, "the end of a call")
        await asyncio.sleep(3)
        begun, before = viewer.now, len(ends())
        await viewer.until(lambda: len(ends()) >= before + 2, "the end of the next")
        await asyncio.sleep(0.5)
        await audio(viewer, "audio-dmr", "one DMR call from before it to after it, and what the Web SDR says of it",
                    begun, viewer.now, 1031)

        async with Viewer(port, "somebody else") as other:
            await other.ready()
            start = viewer.now
            await other.send("selectprofile", params={"profile": "vhf|70cm"})
            await viewer.until(lambda: viewer.config["center_freq"] == SEVENTY.center, "the band")
            await asyncio.sleep(0.6)
            write("band-change", "somebody else changes the band of the radio, 2 m to 70 cm", events(viewer, start, kinds=(WATERFALL,)),
                  {"settings_after": settings_of(viewer)})
            await other.send("selectprofile", params={"profile": "vhf|2m"})
            await viewer.until(lambda: viewer.config["center_freq"] == TWO.center, "the band")

        start = viewer.now
        await viewer.send("setsdr", params={"sdr": "uhf"})
        await viewer.until(lambda: viewer.config["center_freq"] == UHF.center, "the radio")
        await viewer.until(lambda: len(viewer.of(WATERFALL, start)) > 2, "its lines")
        write("radio-change", "the viewer moves itself to the other radio", events(viewer, start, kinds=(WATERFALL,)),
              {"settings_after": settings_of(viewer)})
        await waterfall(viewer, "waterfall-uhf", UHF)

        # Short of processor time, the server puts several lines in one message.
        size = len(viewer.of(WATERFALL)[-1])
        start = viewer.now
        subprocess.run(["docker", "update", "--cpus", "0.04", CONTAINER], check=True, stdout=subprocess.DEVNULL)
        await viewer.until(lambda: any(len(data) == 2 * size for data in viewer.of(WATERFALL, start)), "two lines at once", 120)
        subprocess.run(["docker", "update", "--cpus", "4", CONTAINER], check=True, stdout=subprocess.DEVNULL)
        both = next(data for data in viewer.of(WATERFALL, start) if len(data) == 2 * size)
        write("waterfall-two-lines", "two waterfall lines in one message, from a server short of processor time",
              [{"at": 0, "binary": packed(bytes([WATERFALL]) + both)}],
              {"hundredths_of_a_db": [packed(reference(line)[PADDING:]) for line in (both[:size], both[size:])]}, settings_of(viewer))

    await get_banned(port, "192.0.2.3")
    async with Viewer(port, "banned", "192.0.2.3") as viewer:
        await viewer.until(lambda: viewer.seen("backoff"), "the refusal")
        write("refused-banned", "the whole of a connection from a banned address; then the server closes it", events(viewer), {})


async def second(port: int) -> None:
    """Without compression, with room for one viewer; then its radios go away."""
    async with Viewer(port) as viewer:
        await viewer.ready()
        async with Viewer(port) as other:
            await other.until(lambda: other.seen("backoff"), "the refusal")
            write("refused-full", "the whole of a connection to a full Web SDR; then the server closes it", events(other), {})
        await waterfall(viewer, "waterfall-2m-none", TWO)
        start = await viewer.tune(TWO.signals[0].freq) + 1
        await asyncio.sleep(1.5)
        await audio(viewer, "audio-fm-none", "a quarter of a second of the same signal, uncompressed", start, start + 0.25, 1000)
        start = viewer.now
        subprocess.run(["docker", "kill", f"{CONTAINER}-signals"], check=True, stdout=subprocess.DEVNULL)
        await viewer.until(lambda: viewer.seen("sdr_error"), "the end of the radios", 90)
        quiet = [event for event in events(viewer, start, kinds=()) if event["received"]["type"] not in (*OURS, "smeter")]
        write("no-radio", "both radios fail: nothing for a while, then this, and the connection stays open", quiet, {})


def main() -> None:
    """Make every file."""
    port = sys.argv[1]
    OUT.mkdir(exist_ok=True)
    for part, settings in ((first, ()), (second, ("fft_compression=none", "audio_compression=none", "fft_size=1024", "max_clients=1"))):
        changes = [word for setting in settings for word in ("--set", setting)]
        subprocess.run([TOOL, "start", port, *changes], check=True)
        try:
            asyncio.run(part(int(port)))
        finally:
            subprocess.run([TOOL, "stop"], check=True)


if __name__ == "__main__":
    main()
