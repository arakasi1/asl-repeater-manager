"""The map's time-out warning on the running dashboard (#377): what the map says of each node with a ``timeout``, and
what the node is asked for it. The rules of the count are in test_timeout_count.py, and what someone who isn't logged in
gets in test_public_limited.py."""

import asyncio
import re
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from asl_rm import ami
from asl_rm.config import load_settings
from asl_rm.history import HistoryStore
from asl_rm.monitor import Engine
from test_air_time import FakeAmi, nodestat
from test_network_map import EVENT, HUB, HUB_DEMO, MESA, OUTSIDE, RIDGE, MapApp, conn, no_roles_site, snap, talked

REFUSED = "Response: Error\r\nMessage: Permission denied\r\n\r\n"


def hub_site(**timeouts):
    """The hub demo's nodes with only these time-outs, by node number."""
    with tempfile.TemporaryDirectory() as tmp:
        nodes = HUB_DEMO.with_name("nodes.ini").read_text(encoding="utf-8")
        nodes = re.sub(r"^timeout = .*\n", "", nodes, flags=re.M)
        for node, seconds in timeouts.items():
            nodes = nodes.replace(f"[{node}]\n", f"[{node}]\ntimeout = {seconds}\n")
        Path(tmp, "nodes.ini").write_text(nodes, encoding="utf-8")
        Path(tmp, "asl-rm.ini").write_text("[site]\nnetwork_map = local\n", encoding="utf-8")
        return load_settings(Path(tmp, "asl-rm.ini"))


def tx(node, *conns, up=True, **how):
    return {**snap(node, *conns, **how), "tx_keyed": up}


class TimeoutApp(MapApp):
    """A site whose nodes answer NodeStat with ``self.state``, by node: a state, a whole reply, an exception or an Event."""

    def settings(self):
        return hub_site(**{RIDGE: 180, MESA: 240})

    async def get_application(self):
        self.state, self.sent, self.now = {}, [], 1000.0
        connect = mock.AsyncMock(side_effect=lambda *args, **kwargs: FakeAmi(self.sent, self.answer))
        patcher = mock.patch.object(ami.AmiClient, "connect", connect)
        patcher.start()
        self.addCleanup(patcher.stop)
        app = await super().get_application()
        self.engine.clock = lambda: self.now
        return app

    async def asyncTearDown(self):
        if self.engine.timeouts is not None:
            await self.engine.timeouts.close()
        await super().asyncTearDown()

    def answer(self, node):
        item = self.state.get(node, "RESET")
        if isinstance(item, BaseException):
            raise item
        return nodestat(TimeOutTimerState=item) if item in ("TIMED OUT!", "ARMED", "RESET") else item

    async def at(self, now, *snapshots):
        """Poll these at ``now``, and let the reads that starts finish."""
        self.now = now
        await self.poll(*snapshots)
        if self.engine.timeouts is not None:
            await self.engine.timeouts.settled()

    async def counts(self):
        """What the map says now of each node with a count, or timed out."""
        socket = await self.client.ws_connect("/ws")
        (latest,) = await self.open_map(socket)
        await socket.close()
        return {node["id"]: {key: node[key] for key in ("tx_since", "timed_out", "unread") if key in node}
                for node in latest["nodes"] if {"tx_since", "timed_out", "unread"} & set(node)}

    def asked(self):
        return [fields["NODE"] for fields in self.sent if fields.get("COMMAND") == "NodeStat"]


class MapTests(TimeoutApp):
    async def test_link_traffic_counts_on_each_repeater_that_transmits_it_from_when_it_began(self):
        self.state = {RIDGE: "ARMED", MESA: "ARMED"}
        await self.at(1000.0, tx(RIDGE, talked(HUB, 0, ptt=True)))
        await self.at(1002.0, tx(MESA, talked(HUB, 2, ptt=True)))
        # Another talker takes over with no break: the counts go on.
        await self.at(1005.0, tx(RIDGE, rx=True), tx(MESA, talked(HUB, 0, ptt=True)))
        self.assertEqual(await self.counts(), {RIDGE: {"tx_since": 1000.0}, MESA: {"tx_since": 1002.0}})

    async def test_the_map_says_what_time_it_is_here_so_a_page_with_a_wrong_clock_counts_right(self):
        self.now = 1234.5
        socket = await self.client.ws_connect("/ws")
        await socket.send_json({"action": "netmap", "open": True})
        opened = await self.messages(socket)
        await self.at(1236.5, tx(RIDGE))
        times = [message["now"] for message in [*opened, *await self.messages(socket)] if message["type"] == "netmap"]
        self.assertEqual(times, [1234.5, 1236.5])
        await socket.close()

    async def test_the_count_is_sent_once_and_not_with_every_poll(self):
        self.state = {RIDGE: "ARMED"}
        socket = await self.client.ws_connect("/ws")
        await self.open_map(socket)
        for step in range(8):
            await self.at(1000.0 + step, tx(RIDGE))
        self.assertEqual(len(await self.maps(socket)), 1)
        await socket.close()

    async def test_a_reset_between_two_overs_in_the_hang_time_starts_it_over(self):
        self.state = {RIDGE: "ARMED"}
        await self.at(1000.0, tx(RIDGE, rx=True))
        self.state = {RIDGE: "RESET"}
        await self.at(1005.0, tx(RIDGE))
        self.state = {RIDGE: "ARMED"}
        await self.at(1007.0, tx(RIDGE, rx=True))
        self.assertEqual(await self.counts(), {RIDGE: {"tx_since": 1005.0}})

    async def test_timed_out_shows_after_the_talker_unkeys_until_the_state_changes(self):
        self.state = {RIDGE: "TIMED OUT!"}
        await self.at(1000.0, tx(RIDGE, rx=True))
        await self.at(1002.0, tx(RIDGE, up=False))
        await self.at(1009.0, tx(RIDGE, up=False))
        self.assertEqual(await self.counts(), {RIDGE: {"timed_out": True}})
        self.state = {RIDGE: "RESET"}
        await self.at(1011.0, tx(RIDGE, up=False))
        self.assertEqual(await self.counts(), {})

    async def test_a_hub_s_time_out_is_not_on_the_map_and_named_once_in_the_log(self):
        with self.assertLogs("asl_rm", "WARNING") as logged:
            engine = Engine(hub_site(**{HUB: 180, EVENT: 120, RIDGE: 240}), auth=None, directory=self.engine.directory)
        (line,) = [line for line in logged.output if "timeout" in line]
        self.assertIn(f"{HUB}, {EVENT}", line)
        self.assertIn("no effect", line)
        self.engine.settings.nodes = engine.settings.nodes
        self.engine.timeouts = engine.timeouts
        engine.timeouts.clock = self.engine.clock
        await self.at(1000.0, tx(HUB), tx(RIDGE, up=False))
        socket = await self.client.ws_connect("/ws")
        (latest,) = await self.open_map(socket)
        self.assertEqual({node["id"]: node["timeout"] for node in latest["nodes"] if "timeout" in node}, {RIDGE: 240})
        self.assertNotIn("tx_since", str(latest))
        self.assertNotIn(HUB, self.asked())
        await socket.close()


class AskingTests(TimeoutApp):
    async def test_it_asks_about_once_a_second_while_transmitting_or_timed_out_and_not_otherwise(self):
        self.state = {RIDGE: "ARMED"}
        await self.at(1000.0, tx(RIDGE, up=False), tx(HUB))
        self.sent.clear()
        for step in range(25):  # 10 s of a repeater's polls
            await self.at(1002.0 + 0.4 * step, tx(RIDGE), tx(HUB))
        self.assertTrue(8 <= len(self.asked()) <= 11, self.asked())
        self.state = {RIDGE: "RESET"}
        await self.at(1014.0, tx(RIDGE, up=False))
        self.sent.clear()
        for step in range(10):
            await self.at(1015.0 + step, tx(RIDGE, up=False))
        self.assertEqual(self.asked(), [])
        self.assertIsNone(self.engine.history)  # with Last heard off, too

    async def test_a_slow_answer_never_holds_up_a_poll_and_the_count_goes_by_drops(self):
        never = asyncio.Event()
        self.state = {RIDGE: never}
        with mock.patch("asl_rm.airtime.NODESTAT_TIMEOUT", 0.05):
            self.now = 1000.0
            for step in range(5):
                self.now = 1000.0 + step
                await self.poll(tx(RIDGE))  # not waiting for the read
            self.assertEqual(self.engine.hub.polled[RIDGE], 1004.0)
            self.assertEqual(self.asked(), [])  # the read is a task of its own: no poll waited even for it to start
            with self.assertLogs("asl_rm", "WARNING") as logged:
                await self.engine.timeouts.settled()
        self.assertEqual(len(logged.output), 1)
        self.assertEqual(self.engine._held, {})
        self.assertEqual(await self.counts(), {RIDGE: {"tx_since": 1000.0, "unread": True}})
        await self.at(1005.0, tx(RIDGE, up=False))
        await self.at(1006.0, tx(RIDGE))
        self.assertEqual(await self.counts(), {RIDGE: {"tx_since": 1006.0, "unread": True}})

    async def test_a_refusal_is_logged_once_and_a_later_answer_counts(self):
        self.state = {RIDGE: REFUSED}
        with self.assertLogs("asl_rm", "WARNING") as logged:
            for step in range(60):
                await self.at(1000.0 + step, tx(RIDGE))
        self.assertEqual(len(logged.output), 1)
        self.assertLess(len(self.asked()), 8)
        self.state = {RIDGE: "TIMED OUT!"}
        for step in range(60, 72):
            await self.at(1000.0 + step, tx(RIDGE))
        self.assertEqual(await self.counts(), {RIDGE: {"timed_out": True}})


class NoTimeoutTests(TimeoutApp):
    def settings(self):
        return hub_site()

    async def test_a_site_with_none_asks_nothing_and_sends_nothing_new(self):
        for step in range(4):
            await self.at(1000.0 + step, tx(RIDGE), tx(HUB, conn(OUTSIDE, "IN", ptt=True)))
        self.assertEqual(self.sent, [])
        self.assertEqual(await self.counts(), {})
        socket = await self.client.ws_connect("/ws")
        await socket.send_json({"action": "netmap", "open": True})
        (message,) = [message for message in await self.messages(socket) if message["type"] == "netmap"]
        self.assertEqual(set(message), {"type", "data"})
        await socket.close()


class MapOffTests(TimeoutApp):
    MODE = "no"

    def settings(self):
        settings = hub_site(**{RIDGE: 180})
        settings.network_map = self.MODE
        return settings

    async def test_with_the_map_off_nothing_is_asked(self):
        await self.at(1000.0, tx(RIDGE))
        self.assertEqual(self.sent, [])


class NoRolesTests(TimeoutApp):
    def settings(self):
        return no_roles_site("timeout = 180\n", "")

    async def test_a_node_with_no_role_has_the_same_count(self):
        self.state = {"1998": "ARMED"}
        await self.at(1000.0, tx("1998", talked(OUTSIDE, 0, ptt=True)), tx("1999"))
        self.assertEqual(await self.counts(), {"1998": {"tx_since": 1000.0}})
        self.assertEqual(set(self.asked()), {"1998"})


class KeyEventTests(TimeoutApp):
    async def get_application(self):
        app = await super().get_application()
        self.engine.settings.history_enabled = True
        self.engine.history = HistoryStore(Path(self.tmp.name) / "history.db")
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.engine.history.close()

    async def test_a_drop_between_two_polls_starts_it_over_and_makes_no_key_up(self):
        self.state = {RIDGE: "ARMED"}
        start = self.now = time.time()
        listener = self.engine.key_listener
        await listener.up([RIDGE], start - 5)
        await self.at(start, tx(RIDGE))
        for value, when in (("0", start + 2.1), ("1", start + 2.3)):
            await listener.receive({"event": "RPT_TXKEYED", "node": RIDGE, "eventvalue": value}, when)
        await self.at(start + 2.5, tx(RIDGE))
        self.assertEqual(await self.counts(), {RIDGE: {"tx_since": round(start + 2.3, 1)}})
        self.assertEqual(self.engine.keys.open, {})
        self.assertEqual(self.engine.history.recent([RIDGE]), [])


if __name__ == "__main__":
    unittest.main()
