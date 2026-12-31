"""The hub demo's time-outs (#377): its script has a case of each thing the map's warning goes by, with the repeaters'
transmitters, key events and NodeStat agreeing about it. Each test reads one hour's quarter with every link up."""

import unittest
from pathlib import Path
from unittest import mock

from asl_rm import demo_network
from asl_rm.config import load_settings
from asl_rm.monitor import Engine
from asl_rm.timeout_count import parse_state

HUB_DEMO = Path(__file__).resolve().parent.parent / "config" / "hub-demo" / "asl-rm.ini"
RIDGE, CANYON = "1990", "1992"
CYCLE = 1_800_000_000 - 1_800_000_000 % 180  # the partner hub is joined for the first two minutes, and the bridge is in


class DemoTimeoutTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.links = demo_network.LiveLinks(links=demo_network.RUNNING_LINKS)

    def state(self, node, second):
        return parse_state(demo_network.nodestat(node, CYCLE + second, links=self.links))

    def tx(self, node, second):
        return demo_network.snapshot(node, CYCLE + second, self.links)["tx_keyed"]

    def test_the_script_and_nodes_ini_have_the_same_time_outs(self):
        settings = load_settings(HUB_DEMO)
        self.assertEqual({node: settings.node_info(node).timeout for node in settings.monitored_ids()
                          if settings.node_info(node).timeout}, demo_network.TOTIME)

    async def count(self, node, start, end):
        """The map's count of ``node`` at each second, as the engine keeps it, polled and read as in the demo."""
        now = CYCLE + start
        engine = Engine(load_settings(HUB_DEMO), auth=None, directory=mock.Mock(rows={}))
        engine.clock = lambda: now
        events = [event for event in demo_network.key_events({node}, CYCLE + start, CYCLE + end, self.links) if event[2] == "RPT_TXKEYED"]
        found = {}
        for step in range(int((end - start) / 0.4)):
            now = CYCLE + start + 0.4 * step
            while events and events[0][0] <= now:
                when, _node, _event, value = events.pop(0)
                engine.timeouts.counts.keyed(node, value == 1, when)
            engine.timeouts.polled(demo_network.snapshot(node, now, self.links))
            await engine.timeouts.settled()
            shown = engine.timeouts.on_map(node)
            found[round(now - CYCLE, 1)] = "timed out" if "timed_out" in shown else round(shown["tx_since"] - CYCLE, 1) if shown else None
        await engine.timeouts.close()
        return found

    async def test_a_quick_reply_shares_the_count_and_gets_the_warning(self):
        found = await self.count(RIDGE, 0, 15)
        # Ridge Hill's own talker until 7, then the bridge's until 9.5, then Mesa Peak: one count from the first.
        self.assertEqual({found[second] for second in (3.2, 6.8, 8.0, 9.2, 10.8)}, {2.0})
        limit = demo_network.TOTIME[RIDGE]
        self.assertLess(2 + limit - 8.0, limit // 2 + 1)  # the warning's second half has begun in the reply
        self.assertGreater(2 + limit, 11.6)  # and it ends before the time-out

    async def test_a_longer_gap_starts_it_over(self):
        found = await self.count(RIDGE, 0, 20)
        self.assertIsNone(found[14.0])
        self.assertEqual(found[16.0], 15.0)

    async def test_it_times_out_on_link_traffic_and_stays_so_after_the_talker_unkeys(self):
        found = await self.count(RIDGE, 12, 34)
        self.assertEqual(found[24.4], 15.0)
        self.assertEqual({found[second] for second in (26.4, 27.6, 28.8)}, {"timed out"})
        self.assertIsNone(found[31.2])
        self.assertFalse(self.tx(RIDGE, 27))
        self.assertEqual(found[33.6], 32.0)

    async def test_a_long_hang_time_holds_the_transmitter_up_through_a_reset(self):
        self.assertTrue(all(self.tx(CANYON, 2 + step / 4) for step in range(4 * 28)))
        self.assertEqual([self.state(CANYON, second) for second in (5, 13, 16)], ["ARMED", "RESET", "ARMED"])
        found = await self.count(CANYON, 0, 20)
        self.assertEqual(found[8.0], 2.0)
        self.assertTrue(13.5 <= found[17.2] <= 15.2, found[17.2])

    async def test_a_drop_shorter_than_a_poll_shows_only_in_the_key_events(self):
        events = [(round(when - CYCLE, 1), value) for when, _node, event, value in
                  demo_network.key_events({RIDGE}, CYCLE + 35, CYCLE + 39.5, self.links) if event == "RPT_TXKEYED"]
        self.assertEqual(events, [(36.9, 0), (37.1, 1), (38.5, 0)])
        found = await self.count(RIDGE, 30, 39)
        self.assertEqual((found[36.4], found[37.2]), (32.0, 37.1))


if __name__ == "__main__":
    unittest.main()
