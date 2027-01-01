"""The demo's made-up Web SDR (#396), asked as a page does: over its WebSocket, on a dashboard in demo mode. And its own
page (#398), whose buttons put it in every state a real one can be in.

What a real one sent (tests/web_sdr/) is the standard for the messages, their order and the compressed waterfall.
"""

import asyncio
import base64
import re
import struct
import unittest
from unittest import mock

from aiohttp import WSServerHandshakeError

from asl_rm import demo_web_sdr
from test_web_sdr import Site
from web_sdr_viewer import LIMIT, Viewer, capture, captured, dB, decode, decode_audio, kind, power, tone

ON = "[web_sdr]\nurl = demo\n"
SOCKET = "/demo-web-sdr/ws/"
NOON = 1_800_000_000 - 1_800_000_000 % 180  # the start of one of the demo's three-minute cycles
ASIDE = {"clients", "temperature", "cpuusage", "smeter"}  # the real one sends these from elsewhere, at any point


def fits(ours, real) -> bool:
    """Whether a value is put together like the real one's: the same keys and kinds of value, whatever they hold."""
    if isinstance(ours, dict) and isinstance(real, dict):
        return ours.keys() == real.keys() and all(fits(ours[key], real[key]) for key in ours)
    if isinstance(ours, list) and isinstance(real, list):
        return all(any(fits(mine, theirs) for theirs in real) for mine in ours)
    numbers = (int, float)
    if type(ours) in numbers and type(real) in numbers:
        return True
    return type(ours) is type(real)


def order(messages) -> list:
    """The kinds of message in order, with the settings each ``config`` has; lines in a row count once."""
    found = []
    for message in messages:
        what = (kind(message), *sorted(message["value"])) if kind(message) == "config" else kind(message)
        if what not in ASIDE and not (what == "waterfall" and found and found[-1] == "waterfall"):
            found.append(what)
    return found


def edges(viewer) -> tuple[float, float]:
    """The lowest and highest frequency of the band shown."""
    center, rate = viewer.config["center_freq"], viewer.config["samp_rate"]
    return center - rate / 2, center + rate / 2


class DemoWebSdrCase(unittest.IsolatedAsyncioTestCase):
    def assert_like(self, ours, real):
        """The same messages in the same order, each put together like the real one's."""
        self.assertEqual(order(ours), order(real))
        for message in ours:
            if kind(message) in ("waterfall", "features"):  # features lists what is installed, by name
                continue
            self.assertTrue(any(fits(message, other) for other in real if kind(other) == kind(message)), message)


class DecoderTests(unittest.TestCase):
    def test_it_reads_the_real_ones_lines(self):
        for name in ("waterfall-2m", "waterfall-uhf"):
            lines = [decode(message[1:]) for message in captured(name) if isinstance(message, bytes)]
            expected = [base64.b64decode(line) for line in capture(name)["expected"]["hundredths_of_a_db"]]
            self.assertEqual(lines, [list(struct.unpack(f"<{len(line) // 2}h", line)) for line in expected])


class OpeningTests(DemoWebSdrCase):
    async def test_a_viewer_gets_what_a_real_one_sends_in_the_same_order(self):
        async with Site(ON, demo=True) as site, Viewer(site.client) as viewer:
            self.assert_like(await viewer.opening(), captured("opening"))

    async def test_it_starts_on_vhf_and_names_its_radios_and_bands(self):
        async with Site(ON, demo=True) as site, Viewer(site.client) as viewer:
            opening = await viewer.opening()
            self.assertEqual((viewer.config["sdr_id"], viewer.config["profile_id"]), ("vhf", "2m"))
            self.assertEqual(edges(viewer), (145_700_000, 148_100_000))
            self.assertEqual(next(message["value"] for message in opening if kind(message) == "profiles"),
                             [{"id": "vhf|2m", "name": "VHF 2 m"}, {"id": "vhf|70cm", "name": "VHF 70 cm"}, {"id": "uhf|70cm", "name": "UHF 70 cm"}])


class MovingTests(DemoWebSdrCase):
    async def test_a_viewer_moves_itself_to_the_other_radio_and_nobody_else(self):
        async with Site(ON, demo=True) as site, Viewer(site.client) as viewer, Viewer(site.client) as other:
            await viewer.opening()
            await other.opening()
            await viewer.send("setsdr", params={"sdr": "uhf"})
            moved = await viewer.until(lambda message: kind(message) == "config" and message["value"].get("center_freq"))
            moved += await viewer.until(lambda message: kind(message) == "waterfall")
            while kind(moved[0]) == "waterfall":  # the old radio's, until it had been asked
                moved.pop(0)
            self.assert_like(moved, captured("radio-change"))
            self.assertEqual(viewer.config.keys() - {"waterfall_colors"}, capture("radio-change")["expected"]["settings_after"].keys())
            self.assertEqual((viewer.config["sdr_id"], viewer.config["profile_id"]), ("uhf", "70cm"))
            self.assertEqual(edges(viewer), (447_400_000, 449_800_000))
            await other.line()
            await other.line()
            self.assertEqual(other.config["sdr_id"], "vhf")

    async def test_a_band_change_reaches_everyone_on_the_radio_as_a_real_ones_does(self):
        async with Site(ON, demo=True) as site, Viewer(site.client) as viewer, Viewer(site.client) as other:
            await viewer.opening()
            await other.opening()
            await other.send("selectprofile", params={"profile": "vhf|70cm"})
            changed = await viewer.until(lambda message: kind(message) == "config" and "center_freq" in message["value"])
            changed += await viewer.until(lambda message: kind(message) == "waterfall")
            while kind(changed[0]) in ("waterfall", "clients"):
                changed.pop(0)
            self.assert_like(changed, captured("band-change"))
            self.assertEqual(changed[0]["value"]["start_offset_freq"], viewer.config["start_freq"] - 146_900_000)
            self.assertEqual((viewer.config["profile_id"], viewer.config["center_freq"], viewer.config["samp_rate"]),
                             ("70cm", 444_000_000, 2_048_000))
            self.assertEqual(viewer.config["start_offset_freq"], viewer.config["start_freq"] - 444_000_000)

    async def test_what_it_does_not_know_changes_nothing(self):
        async with Site(ON, demo=True) as site, Viewer(site.client) as viewer:
            await viewer.opening()
            before = dict(viewer.config)
            for text in ("", "hello", "[]", "3", "[" * 4000, '{"type": "setsdr"}', '{"type": "setsdr", "params": {"sdr": ["uhf"]}}',
                         '{"type": "setsdr", "params": "uhf"}', '{"type": "setsdr", "params": {"sdr": "hf"}}',
                         '{"type": "selectprofile", "params": {"profile": "vhf|6m"}}', '{"type": ["setsdr"], "params": {"sdr": "uhf"}}',
                         '{"type": "setfrequency", "params": {"frequency": 147000000}}', '{"type": "dspcontrol", "action": "stop"}'):
                await viewer.socket.send_str(text)
            await viewer.socket.send_bytes(b"\x01")
            await viewer.send("setsdr", params={"sdr": "uhf"})  # an answer to this means that all before it was read
            after = await viewer.until(lambda message: kind(message) == "config")
            self.assertEqual({kind(message) for message in after[:-1]} - {"waterfall"}, set())
            self.assertEqual({key: value for key, value in viewer.config.items() if value is not None},
                             {key: value for key, value in before.items() if viewer.config[key] is not None})


class WaterfallTests(DemoWebSdrCase):
    """What is in the lines, on a clock the test sets."""

    async def line_at(self, site, viewer, second):
        """A line made at this second of the demo's script."""
        site.engine.clock = lambda: NOON + second
        await viewer.line()  # one that may have been made before that
        return await viewer.line()

    def on_air(self, viewer, line, frequency) -> bool:
        """Whether a signal stands out of the noise there. The noise is -64, and the weakest station 30 above it."""
        middle = viewer.bin(frequency)
        return power(line, middle - 5, middle + 5) > -50

    async def test_a_line_is_as_long_as_a_real_ones_and_everyone_gets_the_same(self):
        async with Site(ON, demo=True) as site, Viewer(site.client) as viewer, Viewer(site.client) as other:
            await viewer.opening()
            await other.opening()
            await viewer.line()
            real = next(message for message in captured("waterfall-2m") if isinstance(message, bytes))
            self.assertEqual((len(viewer.got[-1]), viewer.got[-1][0]), (len(real), real[0]))
            while await other.read() != viewer.got[-1]:
                self.assertLess(len(other.got), 40)

    async def test_a_repeater_is_there_while_it_transmits_in_the_demo(self):
        places = {"vhf": {"1990": 147_300_000, "1996": 146_940_000}, "uhf": {"1991": 448_500_000}}
        async with Site(ON, demo=True) as site, Viewer(site.client) as vhf, Viewer(site.client) as uhf:
            await vhf.opening()
            await uhf.opening()
            await uhf.send("setsdr", params={"sdr": "uhf"})
            await uhf.until(lambda message: kind(message) == "config" and message["value"].get("center_freq"))
            seen = {node: set() for nodes in places.values() for node in nodes}
            for second in (1, 4, 10.5, 14.5, 18, 31.5, 45, 54, 58, 133, 145):
                for viewer, radio in ((vhf, "vhf"), (uhf, "uhf")):
                    line = await self.line_at(site, viewer, second)
                    for node, frequency in places[radio].items():
                        with self.subTest(second=second, node=node):
                            shown = self.on_air(viewer, line, frequency)
                            self.assertEqual(shown, (await site.engine.node_io.read(node))["tx_keyed"])
                            seen[node].add(shown)
            self.assertEqual(seen, {node: {True, False} for node in seen})

    async def test_others_are_on_the_air_around_them(self):
        async with Site(ON, demo=True) as site, Viewer(site.client) as viewer:
            await viewer.opening()
            peaks = []
            heard = {146_520_000: set(), 146_880_000: set(), 147_180_000: set()}  # simplex, another area's repeater, DMR
            for second in range(0, 60, 5):
                line = await self.line_at(site, viewer, second)
                for frequency, found in heard.items():
                    found.add(self.on_air(viewer, line, frequency))
                carrier = viewer.bin(147_660_000)  # weak, steady and narrow: the compression makes it weaker and a bin late
                peaks.append(max(line[carrier:carrier + 2]) - power(line, carrier - 30, carrier - 10) * 100)
            self.assertGreater(sum(peaks) / len(peaks), 500)
            self.assertEqual(heard, {frequency: {True, False} for frequency in heard})

    async def test_the_noise_is_on_the_scale_of_the_real_ones_squelch(self):
        # The sum from tests/web_sdr/README.md, on a channel with nobody on it, against what the real one's meter said.
        real = capture("waterfall-2m")
        async with Site(ON, demo=True) as site, Viewer(site.client) as viewer:
            await viewer.opening()
            size, rate = viewer.config["fft_size"], viewer.config["samp_rate"]
            self.assertEqual((size, rate), (real["settings"]["fft_size"], real["settings"]["samp_rate"]))
            line = await viewer.line()
            level = power(line, viewer.bin(146_000_000), viewer.bin(146_200_000))
            self.assertAlmostEqual(level + 70 - dB(size * 0.3974) + dB(8000 / rate), real["expected"]["empty_channel"]["smeter_db"], delta=0.3)

    async def test_it_makes_lines_only_while_someone_is_connected(self):
        async with Site(ON, demo=True) as site:
            def making():
                return sorted(task.get_name() for task in asyncio.all_tasks() if "Web SDR" in task.get_name())

            self.assertEqual(making(), [])
            async with Viewer(site.client) as viewer, Viewer(site.client) as other:
                await viewer.opening()
                await other.opening()
                self.assertEqual(making(), ["made-up Web SDR: vhf"])
                await other.send("setsdr", params={"sdr": "uhf"})
                await other.until(lambda message: kind(message) == "config" and message["value"].get("center_freq"))
                self.assertEqual(making(), ["made-up Web SDR: uhf", "made-up Web SDR: vhf"])
            async with asyncio.timeout(LIMIT):
                while making():
                    await asyncio.sleep(0.01)


class SoundTests(DemoWebSdrCase):
    """What a listener gets, on a clock the test sets. It is held to the decoder, and the decoder to the real one's audio."""

    SIMPLEX, CALLS, EMPTY, CARRIER = 146_520_000, 147_180_000, 146_200_000, 147_660_000  # STATIONS in demo_air.py
    STOP = {"squelch_level": 100}
    TALKS = NOON - NOON % 53 + 2  # somebody on SIMPLEX, in the first of the overs, which is 9 seconds long

    async def viewer_at(self, site, viewer, moment):
        """A viewer that has had its opening, at this moment of the demo's script."""
        site.engine.clock = lambda: moment
        await viewer.opening()

    def test_the_decoder_reads_a_real_ones_audio(self):
        for name in ("audio-fm", "audio-stop"):
            expected = capture(name)["expected"]
            samples = decode_audio([message for message in captured(name) if kind(message) == "audio"])
            self.assertEqual(len(samples), expected["samples"])
            self.assertEqual(tone(samples[:1200])[0], expected["tone_hz"])

    async def test_nobody_gets_audio_who_hasnt_asked_for_it(self):
        async with Site(ON, demo=True) as site, Viewer(site.client) as viewer, Viewer(site.client) as other:
            await self.viewer_at(site, viewer, self.TALKS)
            await other.opening()
            await other.send("dspcontrol", params={"squelch_level": -150})  # tuning alone isn't enough
            await viewer.listen(self.SIMPLEX)
            await viewer.hear(4)
            await other.line()
            self.assertNotIn("audio", [kind(message) for message in other.got])

    async def test_it_is_packed_as_a_real_ones_and_in_time(self):
        async with Site(ON, demo=True) as site, Viewer(site.client) as viewer:
            await self.viewer_at(site, viewer, self.TALKS)
            await viewer.listen(self.SIMPLEX)
            heard = await viewer.hear(20)
            real = {len(message) for message in captured("audio-fm") if kind(message) == "audio"}
            self.assertEqual({len(message) for message in heard}, real)
            self.assertEqual(len(decode_audio(heard)) % 750, 0, "it begins with a SYNC")

    async def test_each_signal_has_tones_of_its_own_and_an_empty_channel_hisses(self):
        found = {}
        async with Site(ON, demo=True) as site:
            for name, frequency, cycle, second in (("simplex", self.SIMPLEX, 53, 2), ("repeater", 146_880_000, 47, 5), ("nobody", self.EMPTY, 53, 2),
                                                   ("between overs", self.SIMPLEX, 53, 9.5), ("carrier", self.CARRIER, 60, 2), ("calls", self.CALLS, 41, 5)):
                async with Viewer(site.client) as viewer:
                    await self.viewer_at(site, viewer, NOON - NOON % cycle + second)
                    await viewer.listen(frequency)
                    samples = decode_audio(await viewer.hear(4))
                    found[name] = (*tone(samples[200:1400]), max(map(abs, samples[200:])))
        for name in ("simplex", "repeater"):
            self.assertGreater(found[name][1], 0.9, name)
        self.assertNotEqual(found["simplex"][0], found["repeater"][0])
        for name in ("nobody", "between overs", "calls"):
            self.assertLess(found[name][1], 0.3, name)
            self.assertGreater(found[name][2], 3000, name)
        self.assertLess(found["carrier"][2], found["nobody"][2] / 4, "a carrier is quiet")

    async def test_a_repeater_is_heard_while_it_transmits(self):
        async with Site(ON, demo=True) as site:
            for second in (1, 18, 58, 133):
                async with Viewer(site.client) as viewer:
                    await self.viewer_at(site, viewer, NOON + second)
                    await viewer.listen(147_300_000)
                    heard = tone(decode_audio(await viewer.hear(4))[200:1400])[1] > 0.9
                    self.assertEqual(heard, (await site.engine.node_io.read("1990"))["tx_keyed"], second)

    async def test_closing_the_squelch_ends_it_after_a_moment_and_opening_it_brings_it_back(self):
        async with Site(ON, demo=True) as site, Viewer(site.client) as viewer:
            await self.viewer_at(site, viewer, self.TALKS)
            await viewer.listen(self.SIMPLEX)
            await viewer.hear(3)
            await viewer.send("dspcontrol", params=self.STOP)
            start = len(viewer.got)
            for _ in range(12):  # more than a second
                await viewer.line()
            after = [kind(message) for message in viewer.got[start:]]
            self.assertTrue(4 <= after.count("audio") <= 9, after.count("audio"))
            self.assertNotIn("audio", after[len(after) // 2 + 3:])
            self.assertIn("waterfall", after)
            await viewer.send("dspcontrol", params={"squelch_level": -150})
            heard = [message for message in viewer.got if kind(message) == "audio"] + await viewer.hear(6)
            self.assertEqual(len(decode_audio(heard)), 750 * len(heard), "it carries on in the middle of a block")

    async def test_the_squelch_goes_by_the_signal_on_the_channel(self):
        """By the sum in tests/web_sdr/README.md: -50.8 for the noise in FM, and a signal's own power, here -24, over it."""
        async with Site(ON, demo=True) as site:
            for frequency, squelch, opens in ((self.EMPTY, -52, True), (self.EMPTY, -49, False), (self.SIMPLEX, -26, True), (self.SIMPLEX, -22, False)):
                async with Viewer(site.client) as viewer:
                    await self.viewer_at(site, viewer, self.TALKS)
                    await viewer.listen(frequency, squelch)
                    start = len(viewer.got)
                    for _ in range(4):
                        await viewer.line()
                    self.assertEqual("audio" in [kind(message) for message in viewer.got[start:]], opens, (frequency, squelch))

    async def test_the_meter_says_how_strong_it_is_with_and_without_sound(self):
        """As the real one sends it: a power, four times a second, and by the same sum that the squelch goes by."""
        def metered(message):
            return kind(message) == "smeter"

        self.assertTrue(fits({"type": "smeter", "value": 0.5}, next(filter(metered, captured("audio-fm")))))
        async with Site(ON, demo=True) as site, Viewer(site.client) as viewer:
            await self.viewer_at(site, viewer, self.TALKS)
            self.assertEqual(list(filter(metered, viewer.got)), [], "not before it listens")
            for frequency, filters, level in ((self.SIMPLEX, {}, -24), (self.EMPTY, {}, -50.8), (self.EMPTY, {"mod": "usb", "low_cut": 150, "high_cut": 2750}, -55.7)):
                for squelch in (-150, 100):
                    await viewer.listen(frequency, squelch, **filters)
                    await viewer.until(metered)  # it can have been on its way
                    heard = await viewer.until(metered)
                    self.assertAlmostEqual(dB(heard[-1]["value"]), level, delta=0.1)
            start = len(viewer.got)
            for _ in range(8):
                await viewer.until(metered)
            lines = [kind(message) for message in viewer.got[start:]].count("waterfall")
            self.assertTrue(14 <= lines <= 22, f"two seconds have 18 lines, and there were {lines}")

    async def test_a_digital_mode_plays_on_with_the_squelch_closed_and_has_only_its_own_calls(self):
        async with Site(ON, demo=True) as site, Viewer(site.client) as viewer:
            await self.viewer_at(site, viewer, NOON - NOON % 41 + 5)
            await viewer.listen(self.CALLS, mod="dmr", low_cut=-6250, high_cut=6250)
            self.assertGreater(tone(decode_audio(await viewer.hear(4))[200:1400])[1], 0.9)
            await viewer.send("dspcontrol", params=self.STOP)
            await viewer.hear(12)
            await viewer.listen(self.SIMPLEX, mod="dmr")
            start = len(viewer.got)
            for _ in range(12):
                await viewer.line()
            self.assertNotIn("audio", [kind(message) for message in viewer.got[start + 30:]])

    async def calls_heard(self, site, viewer, start, seconds, **params):
        """What it says of the calls from a moment of the DMR repeater's script on, each message with the second of the script."""
        begins = NOON - NOON % 41 + start
        await self.viewer_at(site, viewer, begins)
        await viewer.listen(self.CALLS, **{"mod": "dmr", "low_cut": -6250, "high_cut": 6250, **params})
        found = []
        for step in range(round(seconds * 4)):  # the script goes on by a quarter of a second with each reading of the meter
            site.engine.clock = lambda now=begins + step / 4: now
            for message in await viewer.until(lambda message: kind(message) == "smeter"):
                if kind(message) == "metadata":
                    found.append((start + step / 4, message["value"]))
        return found

    async def test_a_call_is_told_of_as_a_real_one_does_while_its_signal_is_there(self):
        real = [message["value"] for message in captured("audio-dmr") if kind(message) == "metadata"]
        async with Site(ON, demo=True) as site, Viewer(site.client) as viewer:
            heard = await self.calls_heard(site, viewer, 2, 10)
        ours = [value for _, value in heard]
        self.assertEqual([list(value) for value in ours], [list(value) for value in real], "the same fields in the same order")
        for key in ("protocol", "slot", "sync", "type", "target"):
            self.assertEqual([value.get(key) for value in ours], [value.get(key) for value in real])
        self.assertRegex(ours[-4]["talkeralias"], r"^N0[A-Z]{3} \w+$")
        self.assertTrue(3 <= heard[0][0] < 4, heard[0])
        self.assertTrue(10 <= heard[-1][0] < 11, heard[-1])

    async def test_the_last_two_calls_are_on_at_once_each_in_its_slot(self):
        async with Site(ON, demo=True) as site, Viewer(site.client) as viewer:
            heard = await self.calls_heard(site, viewer, 24, 14)
        slots = {}
        both = []
        for when, value in heard:
            slots[value["slot"]] = value.get("source")
            if all(slots.get(slot) for slot in "01"):
                both.append(when)
        self.assertGreater(both[-1] - both[0], 0)
        self.assertEqual(slots, {"0": None, "1": None})

    async def test_only_a_listener_in_dmr_is_told_of_calls(self):
        async with Site(ON, demo=True) as site, Viewer(site.client) as viewer:
            self.assertEqual(await self.calls_heard(site, viewer, 4, 3, mod="nfm", low_cut=-4000, high_cut=4000), [])

    async def test_what_it_wont_take_ends_the_message(self):
        async with Site(ON, demo=True) as site, Viewer(site.client) as viewer:
            await self.viewer_at(site, viewer, self.TALKS)
            await viewer.listen(self.SIMPLEX)
            await viewer.hear(2)
            for wrong in ({"offset_freq": 40000.5}, {"offset_freq": 10 ** 400}, {"offset_freq": True}, {"mod": "new"}, {"mod": ["nfm"]}, {"low_cut": "x"}, {"high_cut": None},
                          {"secondary_mod": 3}, {"squelch_level": "100"}, {"squelch_level": float("inf")}, {"squelch_level": 10 ** 400}):
                await viewer.send("dspcontrol", params={**wrong, **({} if "squelch_level" in wrong else self.STOP)})
            await viewer.send("connectionproperties", params={"output_rate": 12000, "hd_output_rate": 48000})
            self.assertGreater(tone(decode_audio((await viewer.hear(24))[-4:])[:600])[1], 0.8, "it is still open and where it was")

    async def test_on_another_radio_it_takes_another_start_and_on_another_band_none(self):
        with mock.patch.object(demo_web_sdr, "BAND_SECONDS", 0):
            async with Site(ON, demo=True) as site, Viewer(site.client) as viewer:
                await self.viewer_at(site, viewer, self.TALKS)
                await viewer.listen(self.SIMPLEX)
                await viewer.hear(2)
                await viewer.send("selectprofile", params={"profile": "vhf|70cm"})
                await viewer.until(lambda message: kind(message) == "config" and "center_freq" in message["value"])
                await viewer.hear(4)
                await viewer.send("setsdr", params={"sdr": "uhf"})
                await viewer.until(lambda message: kind(message) == "config" and message["value"].get("center_freq"))
                start = len(viewer.got)
                await viewer.send("dspcontrol", params={"squelch_level": -150})
                for _ in range(4):
                    await viewer.line()
                self.assertNotIn("audio", [kind(message) for message in viewer.got[start:]])
                await viewer.send("dspcontrol", action="start")
                await viewer.hear(1)

    async def test_it_makes_sound_only_for_who_listens(self):
        async with Site(ON, demo=True) as site:
            def making():
                return [task for task in asyncio.all_tasks() if "Web SDR: sound" in task.get_name()]

            async with Viewer(site.client) as viewer, Viewer(site.client) as other:
                await self.viewer_at(site, viewer, self.TALKS)
                await other.opening()
                self.assertEqual(making(), [])
                for _ in range(5):
                    await viewer.listen(self.SIMPLEX)
                await viewer.hear(1)
                self.assertEqual(len(making()), 1)
            async with asyncio.timeout(LIMIT):
                while making():
                    await asyncio.sleep(0.01)


class WhoTests(DemoWebSdrCase):
    async def test_it_is_not_there_without_the_setting_or_outside_demo_mode(self):
        for section, demo in (("", True), (ON, False), ("[web_sdr]\nurl = https://sdr.example\n", True)):
            with self.subTest(section, demo=demo):
                async with Site(section, demo=demo) as site:
                    self.assertEqual([route for route in site.client.app.router.routes() if "sdr" in route.resource.canonical], [])
                    for admin in (False, True):
                        self.assertEqual((await site.get(SOCKET, admin=admin)).status, 404)

    async def test_to_someone_who_may_not_have_it_there_is_nothing_there(self):
        async with Site(ON + "access = login\n", demo=True) as site:
            for method in ("GET", "POST", "PUT", "OPTIONS"):
                here, nowhere = [await site.get(path, method=method) for path in (SOCKET, "/nothing/ws/")]
                self.assertEqual((here.status, await here.text()), (404, await nowhere.text()))
                self.assertEqual(here.headers.keys(), nowhere.headers.keys())
            with self.assertRaises(WSServerHandshakeError) as refused:
                await site.client.ws_connect(SOCKET)
            self.assertEqual(refused.exception.status, 404)
            async with Viewer(site.client, headers={"Cookie": f"asl-rm={site.token}"}) as viewer:
                await viewer.opening()

    async def test_a_wrong_request_to_it_is_no_entry_in_the_action_log(self):
        async with Site(ON, demo=True) as site:
            site.engine.actions = mock.Mock()
            for method in ("POST", "DELETE"):
                self.assertGreaterEqual((await site.get(SOCKET, admin=True, method=method)).status, 400)
            self.assertEqual(site.engine.actions.mock_calls, [])

    async def test_another_sites_page_may_not_connect(self):
        async with Site(ON, demo=True) as site:
            with self.assertRaises(WSServerHandshakeError) as refused:
                await site.client.ws_connect(SOCKET, headers={"Origin": "https://elsewhere.example"})
            self.assertEqual(refused.exception.status, 403)

    async def test_it_closes_when_the_login_it_was_opened_with_ends(self):
        with mock.patch.object(demo_web_sdr, "LOGIN_SECONDS", 0):
            async with Site(ON + "access = login\n", demo=True) as site:
                async with Viewer(site.client, headers={"Cookie": f"asl-rm={site.token}"}) as viewer:
                    await viewer.opening()
                    site.auth.drop_session(site.token)
                    await viewer.rest()  # aiohttp 3.8 closes it with another code than the one it is given


class ButtonTests(DemoWebSdrCase):
    """Its own page, and what each button does for the people connected and for the next one."""

    PAGE = "/demo-web-sdr/"
    ACTIONS = ("band", "busy", "full", "ban", "radio", "silent", "stop", "start")

    async def press(self, site, action, headers=None):
        """A button, as a plain request. It answers with the page."""
        reply = await site.client.post(self.PAGE + action, headers=headers or {})
        self.assertEqual((reply.status, str(reply.url.path)), (200, self.PAGE))
        return await reply.text()

    async def until_it_says(self, site, text):
        async with asyncio.timeout(LIMIT):
            while text not in await (await site.get(self.PAGE)).text():
                await asyncio.sleep(0.01)

    async def refused(self, site, reason, headers=None):
        """The next viewer is refused as a real one does it."""
        async with Viewer(site.client, headers) as viewer:
            await viewer.rest()
            self.assert_like(viewer.got, captured("refused-full"))
            self.assertEqual((viewer.got[-1], viewer.code), ({"type": "backoff", "reason": reason}, 1006))

    async def welcome(self, site, headers=None):
        async with Viewer(site.client, headers) as viewer:
            await viewer.opening()
            await viewer.line()

    async def test_its_page_says_it_is_made_up_and_has_a_button_for_each_state(self):
        async with Site(ON, demo=True) as site:
            reply = await site.get(self.PAGE)
            text = await reply.text()
            self.assertEqual((reply.status, reply.content_type, reply.headers["Cache-Control"]), (200, "text/html", "no-store"))
            self.assertIn("made up", text)
            self.assertEqual(re.findall(r'<form method="post" action="([a-z]+)">', text), list(self.ACTIONS))

    async def test_only_what_is_there_answers(self):
        async with Site(ON, demo=True) as site:
            for path, method, status in ((self.PAGE, "POST", 405), (self.PAGE + "full", "GET", 405), (self.PAGE + "nothing", "POST", 404),
                                         (self.PAGE + "ws", "POST", 404)):
                self.assertEqual((await site.get(path, method=method)).status, status, (path, method))
            reply = await site.client.post(self.PAGE + "full", headers={"Origin": "https://elsewhere.example"})
            self.assertEqual(reply.status, 403)
            await self.welcome(site)

    async def test_a_button_is_no_entry_in_the_action_log(self):
        async with Site(ON, demo=True) as site:
            site.engine.actions = mock.Mock()
            for path in (self.PAGE, self.PAGE + "start", self.PAGE + "nothing"):
                await site.get(path, admin=True, method="POST")
            self.assertEqual(site.engine.actions.mock_calls, [])

    async def test_the_band_changes_for_everyone_and_returns_once_they_have_left(self):
        with mock.patch.object(demo_web_sdr, "IDLE_SECONDS", 0.05), mock.patch.object(demo_web_sdr, "BAND_SECONDS", 0):
            async with Site(ON, demo=True) as site:
                async with Viewer(site.client) as viewer, Viewer(site.client) as other:
                    await viewer.opening()
                    await other.opening()
                    for band in ("70cm", "2m", "70cm"):
                        await self.press(site, "band")
                        for one in (viewer, other):
                            await one.until(lambda message: kind(message) == "config" and "center_freq" in message["value"])
                            self.assertEqual(one.config["profile_id"], band)
                await self.until_it_says(site, "VHF is on 2 m")
                await self.press(site, "band")  # with nobody there
                await self.until_it_says(site, "VHF is on 2 m")

    async def test_it_keeps_the_band_while_someone_is_there(self):
        with mock.patch.object(demo_web_sdr, "IDLE_SECONDS", 0.05):
            async with Site(ON, demo=True) as site, Viewer(site.client) as viewer:
                await viewer.opening()
                await self.welcome(site)  # someone else, who leaves
                await self.press(site, "band")
                await viewer.until(lambda message: kind(message) == "config" and "center_freq" in message["value"])
                for _ in range(4):  # about half a second
                    await viewer.line()
                self.assertEqual(viewer.config["profile_id"], "70cm")

    async def test_busy_leaves_fewer_than_a_quarter_of_the_places(self):
        async with Site(ON, demo=True) as site, Viewer(site.client) as viewer:
            await viewer.opening()
            await self.press(site, "busy")
            await viewer.until(lambda message: message == {"type": "clients", "value": 16})
            self.assertEqual(viewer.config["max_clients"], 20)
            async with Viewer(site.client) as other:  # there is still room for who wants to listen
                await other.opening()
                await viewer.until(lambda message: message == {"type": "clients", "value": 17})
            await self.press(site, "start")
            await viewer.until(lambda message: message == {"type": "clients", "value": 1})

    async def test_full_tells_everyone_and_the_next_one(self):
        async with Site(ON, demo=True) as site, Viewer(site.client) as viewer:
            await viewer.opening()
            await self.press(site, "full")
            await viewer.rest()
            self.assertEqual((viewer.got[-1], viewer.code), ({"type": "backoff", "reason": "Too many clients"}, 1006))
            await self.refused(site, "Too many clients")
            await self.press(site, "start")
            await self.welcome(site)

    async def test_a_ban_is_for_the_visitors_own_address_and_only_one_of_its_connections_is_told(self):
        here, elsewhere, near = ({"X-Forwarded-For": address} for address in ("2001:db8::1", "192.0.2.9", "2001:db8::2"))
        async with Site(ON, demo=True) as site:
            site.engine.settings.trusted_proxies = ("127.0.0.1",)
            async with Viewer(site.client, here) as first, Viewer(site.client, elsewhere) as other:
                await first.opening()
                await other.opening()
                async with Viewer(site.client, here) as second:
                    await second.opening()
                    self.assertIn("Your address is banned", await self.press(site, "ban", here))
                    await first.rest()
                    await second.rest()
                self.assertEqual(second.got[-1], captured("refused-banned")[-1])
                self.assertNotIn("backoff", [kind(message) for message in first.got])
                self.assertEqual((first.code, second.code), (1006, 1006))
                await self.refused(site, "Client address banned", here)
                await self.refused(site, "Client address banned", near)  # one visitor can have all of a /64
                await other.line()
                self.assertNotIn("Your address is banned", await (await site.client.get(self.PAGE, headers=elsewhere)).text())
            await self.press(site, "start", here)
            await self.welcome(site, here)

    async def test_a_ban_ends_by_itself(self):
        with mock.patch.object(demo_web_sdr, "BAN_SECONDS", 0.2):
            async with Site(ON, demo=True) as site:
                await self.press(site, "ban")
                await self.until_it_says(site, "Your address is not banned")
                await self.welcome(site)

    async def test_a_lost_radio_moves_its_viewers_to_the_other_and_the_last_one_leaves_none(self):
        async with Site(ON, demo=True) as site, Viewer(site.client) as viewer:
            await viewer.opening()
            await self.press(site, "radio")
            moved = await viewer.until(lambda message: kind(message) == "config" and message["value"].get("center_freq"))
            self.assertEqual([message["value"] for message in moved if kind(message) == "profiles"], [[{"id": "uhf|70cm", "name": "UHF 70 cm"}]])
            real = [captured("no-radio")[index] for index in (0, 3)]  # its two radios failed together
            self.assert_like([message for message in moved if kind(message) in ("profiles", "log_message")], real)
            self.assertEqual(order(moved)[-4:], ["log_message", *order(captured("radio-change"))[:3]])
            self.assertEqual(viewer.config["sdr_id"], "uhf")
            async with Viewer(site.client) as other:
                await other.opening()
                self.assertEqual(other.config["sdr_id"], "uhf")
                await other.send("setsdr", params={"sdr": "vhf"})
                await other.send("selectprofile", params={"profile": "vhf|70cm"})
                await self.press(site, "radio")
                for one in (viewer, other):
                    end = await one.until(lambda message: kind(message) == "sdr_error")
                    while kind(end[0]) != "profiles":
                        end.pop(0)
                    self.assert_like(end, captured("no-radio")[2:])
            async with Viewer(site.client) as late:
                opening = await late.opening()
                self.assertEqual(next(message for message in opening if kind(message) == "sdr_error"), captured("no-radio")[-1])
                self.assertEqual([message["value"] for message in opening if kind(message) == "profiles"], [[]])
                await self.press(site, "start")
                for one in (viewer, late):  # they were still connected
                    back = await one.until(lambda message: kind(message) == "profiles")
                    self.assertEqual(len(back[-1]["value"]), 3)
                    self.assertEqual(one.config["sdr_id"], "vhf")
                    await one.line()

    async def test_silent_it_sends_no_more_lines_and_says_nothing(self):
        async with Site(ON, demo=True) as site, Viewer(site.client) as viewer:
            await viewer.opening()
            await viewer.line()
            await self.press(site, "silent")
            async with Viewer(site.client) as other:
                self.assertNotIn("waterfall", [kind(message) for message in await other.opening()])
                before = await viewer.until(lambda message: message == {"type": "clients", "value": 2})
                self.assertEqual({kind(message) for message in before} - {"waterfall", "clients"}, set())
                with mock.patch.object(demo_web_sdr, "waterfall_line", side_effect=AssertionError("it made one")):
                    await other.send("setsdr", params={"sdr": "uhf"})
                    moved = await other.until(lambda message: kind(message) == "bands")
                    self.assertNotIn("waterfall", [kind(message) for message in moved])
                await self.press(site, "start")
                await viewer.line()
                await other.line()

    async def test_stopped_nothing_answers_but_its_page(self):
        async with Site(ON, demo=True) as site, Viewer(site.client) as viewer:
            await viewer.opening()
            await self.press(site, "stop")
            await viewer.rest()
            self.assertNotIn("backoff", [kind(message) for message in viewer.got])
            self.assertEqual(viewer.code, 1006)
            with self.assertRaises(WSServerHandshakeError) as refused:
                await site.client.ws_connect(SOCKET)
            self.assertEqual(refused.exception.status, 503)
            await self.press(site, "start")
            await self.welcome(site)


class LimitTests(DemoWebSdrCase):
    async def test_a_viewer_too_many_is_told_so_as_a_real_one_does_it(self):
        with mock.patch.object(demo_web_sdr, "PLACES", 2):
            async with Site(ON, demo=True) as site, Viewer(site.client) as first:
                await first.opening()
                async with Viewer(site.client) as second:
                    await second.opening()
                    await first.until(lambda message: message == {"type": "clients", "value": 2})
                    async with Viewer(site.client) as third:
                        await third.rest()
                        self.assert_like(third.got, captured("refused-full"))
                        self.assertEqual(third.got[-1], captured("refused-full")[-1])
                        self.assertEqual(third.code, 1006)
                await first.until(lambda message: message == {"type": "clients", "value": 1})
                async with Viewer(site.client) as fourth:
                    await fourth.opening()

    async def test_connections_that_say_nothing_are_few(self):
        with mock.patch.object(demo_web_sdr, "SOCKETS", 2), mock.patch.object(demo_web_sdr, "HELLO_SECONDS", 120):
            async with Site(ON, demo=True) as site, Viewer(site.client, hello=None), Viewer(site.client, hello=None):
                with self.assertRaises(WSServerHandshakeError) as refused:
                    await site.client.ws_connect(SOCKET)
                self.assertEqual(refused.exception.status, 503)

    async def test_connections_that_say_nothing_are_short(self):
        with mock.patch.object(demo_web_sdr, "SOCKETS", 2), mock.patch.object(demo_web_sdr, "HELLO_SECONDS", 0.2):
            async with Site(ON, demo=True) as site:
                async with Viewer(site.client, hello=None) as silent, Viewer(site.client, hello="GET /") as wrong:
                    await silent.rest()
                    await wrong.rest()
                    self.assertEqual(silent.got + wrong.got, [])
                async with Viewer(site.client) as viewer:
                    await viewer.opening()

    async def test_a_viewer_that_sends_too_much_is_let_go(self):
        async with Site(ON, demo=True) as site:
            async with Viewer(site.client) as long:
                await long.opening()
                await long.send("dspcontrol", params={"mod": "n" * 5000})
                await long.rest()
                self.assertEqual(long.code, 1009)
            async with Viewer(site.client) as many:
                await many.opening()
                for _ in range(200):
                    await many.send("dspcontrol", params={"squelch_level": -60})
                await many.rest()
                self.assertEqual(many.code, 1008)

    async def test_hopping_between_radios_makes_no_more_lines(self):
        made = []
        real = demo_web_sdr.waterfall_line
        with mock.patch.object(demo_web_sdr, "waterfall_line", lambda *args: made.append(args) or real(*args)):
            async with Site(ON, demo=True) as site, Viewer(site.client) as viewer:
                await viewer.opening()
                for _ in range(20):
                    await viewer.send("setsdr", params={"sdr": "uhf"})
                    await viewer.send("setsdr", params={"sdr": "vhf"})
                for _ in range(20):
                    await viewer.until(lambda message: kind(message) == "config" and message["value"].get("sdr_id") == "vhf"
                                       and message["value"].get("center_freq"))
                self.assertLess(len(made), 20)

    async def test_a_dashboard_that_stops_lets_its_viewers_go(self):
        async with Site(ON, demo=True) as site:
            viewer = await Viewer(site.client).__aenter__()
            await viewer.opening()
            stopping = asyncio.create_task(site.client.server.close())
            await viewer.rest()
            async with asyncio.timeout(LIMIT):
                await stopping


if __name__ == "__main__":
    unittest.main()
