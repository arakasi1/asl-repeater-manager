"""The demo's made-up Web SDR (#396), asked as a page does: over its WebSocket, on a dashboard in demo mode.

What a real one sent (tests/web_sdr/) is the standard for the messages, their order and the compressed waterfall.
"""

import asyncio
import base64
import struct
import unittest
from unittest import mock

from aiohttp import WSServerHandshakeError

from asl_rm import demo_web_sdr
from test_web_sdr import Site
from web_sdr_viewer import LIMIT, Viewer, capture, captured, dB, decode, kind, power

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
                         '{"type": "setfrequency", "params": {"frequency": 147000000}}', '{"type": "dspcontrol", "action": "start"}'):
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

    async def test_connections_that_say_nothing_are_few_and_short(self):
        with mock.patch.object(demo_web_sdr, "SOCKETS", 2), mock.patch.object(demo_web_sdr, "HELLO_SECONDS", 0.2):
            async with Site(ON, demo=True) as site:
                async with Viewer(site.client, hello=None) as silent, Viewer(site.client, hello="GET /") as wrong:
                    with self.assertRaises(WSServerHandshakeError) as refused:
                        await site.client.ws_connect(SOCKET)
                    self.assertEqual(refused.exception.status, 503)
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
