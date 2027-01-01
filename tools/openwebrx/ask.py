"""Puts questions about the protocol to the OpenWebRX+ that tools/openwebrx.sh runs, and prints what it answered.

    python3 ask.py PORT [QUESTION]...     # all of them without a name; --list names them

Nothing here passes or fails: it prints what was seen, to compare with the comment on #393 after a change of image.
"""

import argparse
import asyncio
import subprocess

import numpy as np

from bands import RADIOS
from client import AUDIO, WATERFALL, Viewer, audio_blocks, get_banned, tone

CONTAINER = "asl-rm-openwebrx"
TWO, SEVENTY, UHF = RADIOS["vhf"].bands["2m"], RADIOS["vhf"].bands["70cm"], RADIOS["uhf"].bands["70cm"]
FM = TWO.signals[0].freq
DMR, M17 = (next(signal.freq for signal in TWO.signals if signal.kind == kind) for kind in ("dmr", "m17"))
WIDE = (-6250, 6250)
CLOSED, OPEN = 100, -150
WINDOW_POWER = 0.3974  # the mean square of a Hamming window, which the server's FFT uses


def sound(viewer: Viewer, since: float, until: float = float("inf")) -> str:
    """What was heard in a stretch of time."""
    samples = viewer.heard(since, until)
    hertz, share = tone(samples, viewer.RATE)
    return f"{len(samples) / viewer.RATE:.1f} s of audio, {hertz:.0f} Hz ({share:.0%} of it)" if len(samples) else "no audio"


def arrivals(viewer: Viewer, since: float, until: float = float("inf")) -> list[float]:
    """When audio arrived, in seconds after since."""
    return [when - since for when, kind, _ in viewer.binary if kind == AUDIO and since <= when < until]


async def band(viewer: Viewer, profile: str) -> float:
    """Change the radio's band for everyone. Only ever on our own container."""
    return await viewer.send("selectprofile", params={"profile": profile})


async def opening(port: int) -> None:
    """What arrives when, from a radio that has to start first and from one that runs."""
    for start in ("the first viewer", "a second one"):
        async with Viewer(port) as first:
            await first.ready()
            async with Viewer(port) as second:
                await second.ready()
                await asyncio.sleep(2)
                viewer = first if start == "the first viewer" else second
                events = [(when, content["type"]) for when, content in viewer.messages]
                events += [(next(when for when, kind, _ in viewer.binary if kind == WATERFALL), "first waterfall line")]
                print(f"{start}: {viewer.greeting}")
                print("  " + ", ".join(f"{kind} {when:.2f}" for when, kind in sorted(events) if when < viewer.now))


async def level(port: int) -> None:
    """The waterfall's level on and beside an empty channel, as the squelch's, against smeter there."""
    async with Viewer(port) as viewer:
        await viewer.ready()
        for name, here in (("vhf|2m", TWO), ("vhf|70cm", SEVENTY), ("uhf|70cm", UHF)):
            if name == "uhf|70cm":
                await viewer.send("setsdr", params={"sdr": "uhf"})
            else:
                await band(viewer, name)
            await viewer.until(lambda: viewer.config["center_freq"] == here.center, "the band")
            await asyncio.sleep(1)
            for mod, cut in (("nfm", (-4000, 4000)), ("dmr", WIDE), ("usb", (150, 2750))):
                start = await viewer.listen(here.empty, mod, cut) + 1.5
                await asyncio.sleep(11.5)
                size, rate, width = viewer.config["fft_size"], viewer.config["samp_rate"], cut[1] - cut[0]
                lines = viewer.lines(start)
                to_squelch = 70 - 10 * np.log10(size * WINDOW_POWER) + 10 * np.log10(width / rate)
                on = viewer.level(here.empty + sum(cut) // 2, width, lines) + to_squelch
                beside = np.array([viewer.level(here.empty + side * 50_000, 90_000, lines) for side in (-1, 1)]) + to_squelch
                meter = viewer.meter(start)
                print(f"{rate} S/s, {size} bins, {viewer.config['fft_compression']}, {mod} {width} Hz: "
                      f"smeter {meter.mean():.2f} (+-{meter.std():.2f}, {len(meter)} readings); from the waterfall "
                      f"{on.mean():.2f} on the channel, {beside.mean():.2f} beside it; "
                      f"difference {beside.mean() - meter.mean():+.2f} dB")


async def stop(port: int) -> None:
    """Whether a closed squelch ends FM audio, and an open one brings it back."""
    async with Viewer(port) as viewer:
        await viewer.ready()
        await viewer.listen(FM)
        await asyncio.sleep(2)
        for closed in (0, CLOSED, 1000, -1000):
            shut = await viewer.send("dspcontrol", params={"squelch_level": closed})
            await asyncio.sleep(12)
            again = await viewer.send("dspcontrol", params={"squelch_level": OPEN})
            await asyncio.sleep(2)
            late = arrivals(viewer, shut, again)
            back = arrivals(viewer, again)
            print(f"FM, squelch {closed}: the last audio came {late[-1]:.2f} s after; then none for {12 - late[-1]:.1f} s, while "
                  f"{len(viewer.seen('smeter', shut, again))} smeter and {len(viewer.of(WATERFALL, shut, again))} waterfall "
                  f"messages came. Open again: audio after {back[0]:.2f} s, {sound(viewer, again + 0.5)}")
        for mod, cut in (("am", (-4000, 4000)), ("usb", (150, 2750)), ("lsb", (-2750, -150)), ("cw", (700, 900))):
            start = await viewer.tune(FM, mod, cut)
            await asyncio.sleep(2)
            shut = await viewer.send("dspcontrol", params={"squelch_level": CLOSED})
            await asyncio.sleep(3)
            print(f"{mod}: {sound(viewer, start + 0.5, shut)}; closed, {sound(viewer, shut + 1)} after the first second")



async def digital(port: int) -> None:
    """The same from DMR, which ignores the squelch, and what is said of the call."""
    async with Viewer(port) as viewer:
        await viewer.ready()
        for closed in (OPEN, CLOSED):
            start = await viewer.listen(DMR, "dmr", WIDE, closed)
            await asyncio.sleep(17)
            print(f"DMR, squelch {closed}: {sound(viewer, start)}")
        for when, content in viewer.messages:
            if content["type"] == "metadata" and when > start:
                print(f"  {when - start:5.2f} {content['value']}")
        for freq, mod in ((DMR, "dmr"), (M17, "m17")):
            start = await viewer.tune(freq, mod, WIDE, CLOSED)
            await asyncio.sleep(9)
            shut = await viewer.tune(freq, "nfm", squelch=CLOSED)
            print(f"{mod}, squelch closed: {sound(viewer, start + 1, shut)}")
            await asyncio.sleep(17)
            late = arrivals(viewer, shut)
            print(f"  to FM with the squelch closed: last audio after {late[-1] if late else 0:.2f} s, "
                  f"{sound(viewer, shut + 1)} after the first second, across two calls")
            again = await viewer.tune(freq, mod, WIDE)
            await asyncio.sleep(9)
            blocks = {len(block) - 4 for block in audio_blocks(b"".join(viewer.of(AUDIO, start)))[:-1]}
            print(f"  back to {mod}: {sound(viewer, again)}; bytes between SYNCs since the start: {blocks}")


async def sounds(port: int) -> None:
    """In which kind of message each mode sends its sound: 2, or 4 and 6 for those the dashboard can't play."""
    async with Viewer(port) as viewer:
        await viewer.ready()
        await viewer.until(lambda: viewer.seen("modes"), "the modes")
        for mode in viewer.seen("modes")[-1]["value"]:
            if mode["type"] != "analog":  # the others ride on one of these
                continue
            cut = mode.get("bandpass") or {"low_cut": -4000, "high_cut": 4000}
            freq = next((signal.freq for signal in TWO.signals if signal.kind == mode["modulation"]), FM)
            start = await viewer.listen(freq, mode["modulation"], (cut["low_cut"], cut["high_cut"])) + 0.6
            await asyncio.sleep(9 if freq != FM else 4)  # a call comes and goes
            kinds = {kind: len(viewer.of(kind, start)) for kind in sorted({kind for when, kind, _ in viewer.binary if when >= start} - {WATERFALL})}
            print(f"{mode['modulation']:8} " + (", ".join(f"{count} of type {kind}" for kind, count in kinds.items()) or "nothing, with no signal of its kind"))


async def refusals(port: int) -> None:
    """What a setting the server won't take does to the others in its message, here a squelch that should close."""
    async with Viewer(port) as viewer:
        await viewer.ready()
        for name, value in (("offset_freq", FM - TWO.center), ("offset_freq", FM - TWO.center + 0.5), ("mod", "no such mode")):
            await viewer.listen(FM)
            await asyncio.sleep(1)
            sent = await viewer.send("dspcontrol", params={name: value, "squelch_level": CLOSED})
            await asyncio.sleep(3)
            said = [content for when, content in viewer.messages if when > sent and content["type"] in ("log_message", "demodulator_error")]
            print(f"{name} {value}, then the squelch: {sound(viewer, sent + 1)} after the first second; the server said {said or 'nothing'}")


async def change(port: int) -> None:
    """A listener while somebody else changes the band, and changes it back."""
    async with Viewer(port) as listener, Viewer(port, "somebody else") as other:
        await listener.ready()
        await other.ready()
        await listener.listen(FM, squelch=-40)
        await asyncio.sleep(2)
        for profile, here in (("vhf|70cm", SEVENTY), ("vhf|2m", TWO)):
            moved = await band(other, profile) - other.now + listener.now
            await asyncio.sleep(4)
            print(f"{profile}: {sound(listener, moved + 1)} before tuning again")
            for when, content in listener.messages:
                if when > moved - 0.1 and content["type"] not in ("smeter", "temperature", "cpuusage"):
                    print(f"  {when - moved:.3f} {content}")
            gaps = np.diff([when for when, kind, _ in listener.binary if kind == WATERFALL and when > moved - 1])
            audio = np.diff([when for when, kind, _ in listener.binary if kind == AUDIO and when > moved - 1])
            print(f"  longest gap in the waterfall {gaps.max():.2f} s, in the audio {audio.max():.2f} s")
            tuned = await listener.tune(here.signals[0].freq, squelch=-40)
            await asyncio.sleep(3)
            print(f"  tuned again without start: {sound(listener, tuned + 0.5)}")


async def radio(port: int) -> None:
    """A listener who moves to the other radio and back."""
    async with Viewer(port) as viewer, Viewer(port, "somebody else") as other:
        await viewer.ready()
        await other.ready()
        await viewer.listen(FM, squelch=-40)
        await asyncio.sleep(2)
        for sdr, here in (("uhf", UHF), ("vhf", TWO)):
            moved = await viewer.send("setsdr", params={"sdr": sdr})
            await asyncio.sleep(5)
            print(f"to {sdr}: {sound(viewer, moved + 1)} before tuning again; the other viewer is on "
                  f"{other.config['sdr_id']}, {other.config['center_freq']}")
            for when, content in viewer.messages:
                if when > moved and content["type"] not in ("smeter", "temperature", "cpuusage"):
                    print(f"  {when - moved:.3f} {content}")
            lines = [when - moved for when, kind, _ in viewer.binary if kind == WATERFALL and when > moved]
            print(f"  waterfall lines from {lines[0]:.2f} s, longest gap {np.diff(lines).max():.2f} s")
            tuned = await viewer.tune(here.signals[0].freq, squelch=-40)
            await asyncio.sleep(3)
            print(f"  tuned again without start: {sound(viewer, tuned + 0.5)}")
            tuned = await viewer.send("dspcontrol", action="start")
            await asyncio.sleep(3)
            print(f"  after start: {sound(viewer, tuned + 0.5)}")


async def reconnect(port: int) -> None:
    """Breaks of 20 seconds: one viewer, then six tabs at one address that leave together and come back 2 s apart."""
    async with Viewer(port, "watcher", "192.0.2.1") as watcher:
        await watcher.ready()
        for tabs in (1, 6):
            for _ in range(3):
                viewers = [Viewer(port, f"tab {number}", "192.0.2.2") for number in range(tabs)]
                for viewer in viewers:
                    await viewer.__aenter__()
                    await viewer.until(lambda: viewer.of(WATERFALL) or viewer.seen("backoff"), "a picture")
                came = watcher.now
                await asyncio.sleep(3)
                left = watcher.now
                await asyncio.gather(*(viewer.__aexit__() for viewer in viewers))
                await watcher.until(lambda: watcher.seen("clients")[-1]["value"] == 1, "them to leave")
                refused = [viewer.seen("backoff") for viewer in viewers if viewer.seen("backoff")]
                print(f"{tabs} at once: all had a picture by {came:.0f} s, refused: {refused or 'none'}; "
                      f"the server noticed them leave within {watcher.now - left:.2f} s")
                await asyncio.sleep(20)


async def ban(port: int) -> None:
    """How many connections from one address get it banned, and how a ban looks. Each try has an address of its own."""
    async with Viewer(port, "watcher", "192.0.2.1") as watcher:
        await watcher.ready()
        for number, apart in enumerate((0, 0, 0, 0.2, 1, 1.4, 2), 10):
            viewers = await get_banned(port, f"192.0.2.{number}", apart)
            refused = [viewer for viewer in viewers if viewer.seen("backoff")]
            print(f"{apart} s apart: {f'banned at connection {len(viewers)}' if refused else f'{len(viewers)} without a ban'}; "
                  f"{sum(not viewer.seen('backoff') and viewer.dropped for viewer in viewers)} others closed without a reason, "
                  f"codes {({viewer.socket.close_code for viewer in viewers})}")
            async with Viewer(port, "later", f"192.0.2.{number}") as viewer:
                await asyncio.sleep(1)
                print(f"  the next try: {[viewer.greeting, *(content['type'] for _, content in viewer.messages)][:3]} "
                      f"{viewer.seen('backoff')}")
        print(f"another address meanwhile: still connected {watcher.closed is None}")


async def lines(port: int) -> None:
    """Whether two waterfall lines come in one message: undisturbed, short of processor time, and after a hang."""
    async with Viewer(port) as viewer:
        await viewer.ready()
        await viewer.listen(FM)  # a listener is more work for the server
        size = viewer.config["fft_size"]
        length = size * 4 if viewer.config["fft_compression"] == "none" else (size + 10) // 2

        async def count(what: str, seconds: float) -> None:
            since = viewer.now
            await asyncio.sleep(seconds)
            found = [len(data) / length for data in viewer.of(WATERFALL, since)]
            print(f"{what}: {len(found)} messages in {seconds:.0f} s, with lines in each: {sorted(set(found))}, "
                  f"{sum(number != 1 for number in found)} not exactly one")

        await count("undisturbed", 60)
        try:
            for processors in ("0.05", "0.03"):
                subprocess.run(["docker", "update", "--cpus", processors, CONTAINER], check=True, stdout=subprocess.DEVNULL)
                await count(f"with {processors} of a processor", 20)
        finally:
            subprocess.run(["docker", "update", "--cpus", "4", CONTAINER], check=True, stdout=subprocess.DEVNULL)
        for _ in range(5):
            subprocess.run(["docker", "pause", CONTAINER], check=True, stdout=subprocess.DEVNULL)
            await asyncio.sleep(1.5)
            subprocess.run(["docker", "unpause", CONTAINER], check=True, stdout=subprocess.DEVNULL)
            await count("after a hang of 1.5 s", 3)


async def schedule(port: int) -> None:
    """Whether a radio left on another band is back on its scheduled one after a break."""
    for away in (5, 20):
        async with Viewer(port) as viewer:
            await viewer.ready()
            await band(viewer, "vhf|70cm")
            await viewer.until(lambda: viewer.config["profile_id"] == "70cm", "the band")
            await asyncio.sleep(1)
        await asyncio.sleep(away)
        async with Viewer(port) as viewer:
            await viewer.ready()
            print(f"left on 70cm, away {away} s: found it on {viewer.config['profile_id']}")
            await band(viewer, "vhf|2m")
            await asyncio.sleep(1)


QUESTIONS = {ask.__name__: ask for ask in (
    opening, level, stop, digital, sounds, refusals, change, radio, reconnect, ban, lines, schedule)}


def main() -> None:
    """Ask the questions named, or all of them."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", action="store_true")
    parser.add_argument("port", type=int, nargs="?")
    parser.add_argument("question", nargs="*", choices=[*QUESTIONS, []])
    args = parser.parse_args()
    if args.list:
        for name, ask in QUESTIONS.items():
            print(f"{name:10} {ask.__doc__}")
        return
    if args.port is None:
        parser.error("which port is it on?")
    for name in args.question or QUESTIONS:
        print(f"\n== {name}: {QUESTIONS[name].__doc__}")
        asyncio.run(QUESTIONS[name](args.port))


if __name__ == "__main__":
    main()
