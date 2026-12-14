"""Favorites on demand (general fix, arakasi1/sm-elite#118), through the HTTP app.

The favorites loop asks AllStarLink's ``/api/stats/<node>`` about each favorite
only while some live connection reports that its page shows favorites (the
socket action ``favorites``). A local fake server stands in for
stats.allstarlink.org, and the shared limiter is a gate the test opens one turn
at a time, so nothing waits on wall-clock time: a fetch that must not happen is
checked by the limiter's turns after the server has answered a ping.

The Keyed column (arakasi1/sm-elite#128) rides the same ``stats`` message: each
favorite's activity carries ``last_keyed``, worked out from the node's stats post,
and ``rx_keyed``, whether that post says its own receiver is keyed now.
"""

import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import aiohttp
from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase, TestServer

from smelite import monitor, stats
from smelite.astdb import NodeDirectory
from smelite.auth import AuthStore
from smelite.config import load_settings
from smelite.monitor import Engine
from smelite.server import bootstrap, forwarded, guard, headers, websocket

REPO = Path(__file__).resolve().parents[1]
HUB_DEMO = REPO / "config" / "hub-demo" / "smelite.ini"
STOCK = REPO / "config" / "smelite.ini"
# Made-up favorites in AllStarLink's public range, which the loop asks about (it skips private numbers).
FAVORITES = ("27339", "28404")


class FakeStats:
    """stats.allstarlink.org on a local port: every request counted."""

    def __init__(self):
        self.asked = []
        self.data = {}  # node -> fields of stats.data that replace the default reply's
        app = web.Application()
        app.router.add_get("/api/stats/{node}", self.answer)
        self.server = TestServer(app, port=0)

    async def answer(self, request):
        node = request.match_info["node"]
        self.asked.append(node)
        data = self.data.get(node, {"links": [], "apprptuptime": 600})
        return web.json_response({"stats": {"node": node, "data": data}})

    def url(self):
        return str(self.server.make_url("/api/stats/{node}")).replace("%7B", "{").replace("%7D", "}")


class GatedLimiter:
    """The shared stats limiter, letting one request through each time the test opens the gate."""

    def __init__(self):
        self.turns = 0
        self.gate = asyncio.Semaphore(0)

    async def wait(self):
        self.turns += 1
        await self.gate.acquire()

    async def backoff(self, seconds):
        pass


class FavoritesApp(AioHTTPTestCase):
    """A real (not demo) engine with its favorites loop running, a fake stats host and the gated limiter."""

    CONFIG = HUB_DEMO

    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        data = Path(self.tmp.name)
        (data / "favorites.ini").write_text(
            "[general]\n" + "".join(f'label[] = "Hub {node}"\ncmd[] = "rpt cmd %node% ilink 3 {node}"\n' for node in FAVORITES)
        )
        self.fake = FakeStats()
        await self.fake.server.start_server()
        self.url = mock.patch.object(monitor, "STATS_NODE_URL", self.fake.url())
        self.url.start()
        settings = load_settings(self.CONFIG)
        settings.demo = False
        settings.data_dir = data
        settings.favorites_dir = data
        settings.history_enabled = False
        settings.sessions_enabled = False
        self.auth = AuthStore(data / "smelite.db")
        self.engine = Engine(settings, auth=self.auth, directory=NodeDirectory(data / "astdb.txt", data / "private.txt", "", 15))
        self.engine.http = aiohttp.ClientSession()
        self.limiter = self.engine.stats_limit = GatedLimiter()
        app = web.Application(middlewares=[forwarded, headers, guard])
        app["engine"] = self.engine
        app.router.add_get("/api/bootstrap", bootstrap)
        app.router.add_get("/ws", websocket)
        return app

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.loop_task = asyncio.create_task(self.engine._stats_loop())

    async def asyncTearDown(self):
        self.loop_task.cancel()
        await asyncio.gather(self.loop_task, return_exceptions=True)
        await self.engine.http.close()
        await super().asyncTearDown()
        await self.fake.server.close()
        self.url.stop()
        self.auth.close()
        self.tmp.cleanup()

    def log_in(self, role):
        self.auth.create_user(role, "long-password", role)
        return self.auth.create_session(self.auth.get_user(role))

    async def connect(self, public="read", token=None):
        self.engine.settings.public = public
        return await self.client.ws_connect("/ws", headers={"Cookie": f"smelite={token}"} if token else {})

    async def show(self, socket, showing=True):
        """Report whether the page shows favorites, and wait for the server to have read it (a ping after it)."""
        await socket.send_json({"action": "favorites", "showing": showing})
        await self.messages(socket)

    async def messages(self, socket):
        """Every message before the pong of a ping sent now."""
        await socket.send_json({"action": "ping"})
        found = []
        while (message := await socket.receive_json(timeout=5))["type"] != "pong":
            found.append(message)
        return found

    async def until(self, check):
        """Wait until ``check()`` holds, giving up after a few seconds so a regression fails instead of hanging."""
        async def poll():
            while not check():
                await asyncio.sleep(0.01)
        await asyncio.wait_for(poll(), 5)

    async def settle(self):
        """Let the loop run as far as it can go on its own."""
        for _ in range(50):
            await asyncio.sleep(0)

    async def fetch_one(self, socket):
        """Let one request through and return the node of the ``stats`` message it brings to ``socket``."""
        await self.messages(socket)  # earlier requests' messages, so the next ``stats`` is this one's
        turns = self.limiter.turns
        self.limiter.gate.release()
        while True:
            message = await socket.receive_json(timeout=5)
            if message["type"] == "stats":
                await self.until(lambda: self.limiter.turns > turns)  # the loop is back at the limiter
                return message["data"]["node"]

    async def first_activity(self, socket):
        """Show favorites and return the first favorite's (27339's) activity as the ``stats`` message carries it."""
        await self.show(socket)
        await self.until(lambda: self.limiter.turns == 1)
        await self.messages(socket)
        self.limiter.gate.release()
        while (message := await socket.receive_json(timeout=5))["type"] != "stats":
            pass
        self.assertEqual(message["data"]["node"], "27339")
        return message["data"]

    async def refused_then_operator(self, public, token=None):
        """A socket's "shows favorites" report starts nothing; an operator's report then does, so the loop was able to."""
        refused = await self.connect(public, token)
        await self.show(refused)
        await self.settle()
        self.assertEqual((bool(self.engine.hub.favorites), self.limiter.turns, self.fake.asked), (False, 0, []), (public, token))
        operator = await self.connect(public, self.log_in("operator"))
        await self.show(operator)
        await self.until(lambda: self.limiter.turns == 1)
        self.assertEqual(await self.fetch_one(operator), "27339")
        self.assertFalse(refused.closed)  # ignored silently, not shut
        for socket in (refused, operator):
            await socket.close()


class FavoritesOnDemandTests(FavoritesApp):
    async def test_no_page_showing_favorites_means_no_request(self):
        operator = await self.connect("read", self.log_in("operator"))
        await self.messages(operator)
        hidden = await self.connect("read", self.log_in("admin"))
        await self.show(hidden, False)
        await self.settle()
        self.assertEqual((self.limiter.turns, self.fake.asked), (0, []))
        for socket in (operator, hidden):
            await socket.close()

    async def test_a_page_showing_favorites_starts_the_requests_stalest_first(self):
        socket = await self.connect("read", self.log_in("operator"))
        await self.show(socket)
        await self.until(lambda: self.limiter.turns == 1)
        self.assertEqual(await self.fetch_one(socket), "27339")
        self.assertEqual(await self.fetch_one(socket), "28404")
        self.assertEqual(await self.fetch_one(socket), "27339")
        self.assertEqual(self.fake.asked, ["27339", "28404", "27339"])
        await socket.close()

    async def test_requests_stop_when_the_last_page_hides_favorites(self):
        first = await self.connect("read", self.log_in("operator"))
        second = await self.connect("read", self.log_in("admin"))
        await self.show(first)
        await self.show(second)
        await self.until(lambda: self.limiter.turns == 1)
        await self.fetch_one(first)
        await self.show(first, False)
        self.assertEqual(await self.fetch_one(second), "28404")  # one page still shows them
        await self.show(second, False)
        self.limiter.gate.release()  # the turn the loop was already waiting for
        await self.settle()
        self.assertEqual((self.limiter.turns, self.fake.asked), (3, ["27339", "28404"]))
        await self.show(second)  # and it starts again
        await self.until(lambda: self.limiter.turns == 4)
        self.assertEqual(await self.fetch_one(second), "27339")
        for socket in (first, second):
            await socket.close()

    async def test_requests_stop_when_the_last_page_showing_favorites_leaves(self):
        socket = await self.connect("read", self.log_in("operator"))
        await self.show(socket)
        await self.until(lambda: self.limiter.turns == 1)
        await self.fetch_one(socket)
        await socket.close()
        await self.until(lambda: not self.engine.hub.clients)
        self.limiter.gate.release()
        await self.settle()
        self.assertEqual((self.limiter.turns, self.fake.asked), (2, ["27339"]))

    async def test_a_repeated_report_counts_the_page_once(self):
        socket = await self.connect("read", self.log_in("operator"))
        await self.show(socket)
        await self.show(socket)
        await self.until(lambda: self.limiter.turns == 1)
        await self.show(socket, False)
        self.limiter.gate.release()
        await self.settle()
        self.assertEqual(self.fake.asked, [])
        await socket.close()

    async def test_a_busy_figure_from_before_a_pause_is_not_carried_over(self):
        # Busy an hour ago, quiet since: blended with that old figure, the first sample would still read busy.
        self.engine.stats.memory["27339"] = stats._Memory(txtime=0, keyups=0, at=time.time() - 3600, average=80)
        socket = await self.connect("read", self.log_in("operator"))
        await self.show(socket)
        await self.until(lambda: self.limiter.turns == 1)
        await self.messages(socket)
        self.limiter.gate.release()
        while (message := await socket.receive_json(timeout=5))["type"] != "stats":
            pass
        self.assertEqual((message["data"]["node"], message["data"]["tx_pct"], message["data"]["keyed"]), ("27339", 0, False))
        await socket.close()

    async def test_stats_turned_off_makes_no_request_with_a_page_showing_favorites(self):
        self.engine.settings.stats_enabled = False
        socket = await self.connect("read", self.log_in("operator"))
        await self.show(socket)
        await self.settle()
        self.assertEqual((self.limiter.turns, self.fake.asked), (0, []))
        await socket.close()

    async def test_someone_not_logged_in_cannot_start_it_with_limited(self):
        anonymous = await self.connect("limited")
        await self.show(anonymous)
        await self.settle()
        self.assertEqual((self.limiter.turns, self.fake.asked), (0, []))
        operator = await self.connect("limited", self.log_in("operator"))
        await self.show(operator)
        await self.until(lambda: self.limiter.turns == 1)
        self.assertEqual(await self.fetch_one(operator), "27339")
        for socket in (anonymous, operator):
            await socket.close()

    async def test_someone_not_logged_in_cannot_start_it_with_read(self):
        await self.refused_then_operator("read")

    async def test_a_viewer_cannot_start_it_with_read(self):
        await self.refused_then_operator("read", self.log_in("viewer"))

    async def test_a_viewer_cannot_start_it_with_limited(self):
        await self.refused_then_operator("limited", self.log_in("viewer"))

    async def test_an_admins_page_starts_the_requests(self):
        socket = await self.connect("limited", self.log_in("admin"))
        await self.show(socket)
        await self.until(lambda: self.limiter.turns == 1)
        self.assertEqual(await self.fetch_one(socket), "27339")
        await socket.close()


def posted(keytime, uptime, keyed=0, ago=30):
    """A stats post made ``ago`` seconds before now; returns its fields and the time it was posted."""
    time_posted = int(time.time()) - ago
    return {"links": [], "keyed": keyed, "keytime": keytime, "apprptuptime": uptime, "time": str(time_posted)}, time_posted


class KeyedTests(FavoritesApp):
    """``last_keyed``: when the favorite's own receiver last keyed, or null when its stats can't say."""

    async def keyed(self, data):
        self.fake.data["27339"] = data
        socket = await self.connect("read", self.log_in("operator"))
        activity = await self.first_activity(socket)
        await socket.close()
        return activity

    async def test_a_node_keyed_now_was_keyed_when_the_key_up_began(self):
        data, at = posted(keytime=4, uptime=7200, keyed=1)
        activity = await self.keyed(data)
        self.assertEqual((activity["keyed"], activity["rx_keyed"], activity["last_keyed"]), (True, True, at - 4))

    async def test_a_node_keyed_minutes_ago_counts_from_its_post_not_from_our_check(self):
        data, at = posted(keytime=600, uptime=86400, ago=300)
        activity = await self.keyed(data)
        self.assertEqual((activity["keyed"], activity["last_keyed"]), (False, at - 600))

    async def test_a_hub_with_no_radio_has_no_keyed_time(self):
        # app_rpt sets the last-keyed time at startup, so on a node with no receiver keytime tracks uptime.
        data, _ = posted(keytime=86398, uptime=86400)
        self.assertIsNone((await self.keyed(data))["last_keyed"])

    async def test_a_repeater_not_keyed_since_restart_has_no_keyed_time(self):
        data, _ = posted(keytime=3655, uptime=3600)
        self.assertIsNone((await self.keyed(data))["last_keyed"])

    async def test_a_key_up_just_over_a_minute_after_startup_counts(self):
        data, at = posted(keytime=3500, uptime=3600)
        self.assertEqual((await self.keyed(data))["last_keyed"], at - 3500)

    async def without(self, missing):
        data, _ = posted(keytime=60, uptime=3600)
        del data[missing]
        return (await self.keyed(data))["last_keyed"]

    async def test_no_keytime_gives_no_keyed_time(self):
        self.assertIsNone(await self.without("keytime"))

    async def test_no_post_time_gives_no_keyed_time(self):
        self.assertIsNone(await self.without("time"))

    async def test_no_uptime_gives_no_keyed_time(self):
        # Without it, a hub's startup keytime can't be told from a real key-up.
        self.assertIsNone(await self.without("apprptuptime"))

    async def test_a_reply_without_the_fields_gives_no_keyed_time(self):
        socket = await self.connect("read", self.log_in("operator"))
        self.assertIsNone((await self.first_activity(socket))["last_keyed"])
        await socket.close()

    async def test_unreadable_fields_give_no_keyed_time_and_the_rest_still_arrives(self):
        data, _ = posted(keytime="soon", uptime=3600)
        data["time"] = "yesterday"
        data["links"] = ["2001", "2002"]
        activity = await self.keyed(data)
        self.assertEqual((activity["last_keyed"], activity["links"], activity["error"]), (None, 2, None))

    async def test_link_audio_lights_the_dot_but_not_the_receiver(self):
        # Transmitting 8 s of the last 10 with its receiver unkeyed: link audio, which Keyed never counts.
        data, _ = posted(keytime=600, uptime=86400)
        data["totaltxtime"] = 8
        self.fake.data["27339"] = data
        socket = await self.connect("read", self.log_in("operator"))
        await self.show(socket)
        await self.until(lambda: self.limiter.turns == 1)  # past the loop's reset of figures from before it started
        self.engine.stats.memory["27339"] = stats._Memory(txtime=0, keyups=0, at=time.time() - 10, average=0)
        await self.messages(socket)
        self.limiter.gate.release()
        while (message := await socket.receive_json(timeout=5))["type"] != "stats":
            pass
        await socket.close()
        activity = message["data"]
        self.assertEqual(activity["node"], "27339")
        self.assertEqual((activity["keyed"], activity["rx_keyed"]), (True, False))

    async def test_the_receiver_is_keyed_when_its_stats_say_1(self):
        data, _ = posted(keytime=4, uptime=7200, keyed="1")
        self.assertIs((await self.keyed(data))["rx_keyed"], True)

    async def test_a_keyed_flag_of_string_0_is_not_keyed(self):
        data, _ = posted(keytime=4, uptime=7200, keyed="0")
        self.assertIs((await self.keyed(data))["rx_keyed"], False)


class NoRolesFavoritesOnDemandTests(FavoritesApp):
    """The stock demo's nodes, with no roles: the same rule, and the startup data is unchanged."""

    CONFIG = STOCK

    async def test_an_operators_page_showing_favorites_starts_the_requests(self):
        socket = await self.connect("read", self.log_in("operator"))
        await self.settle()
        self.assertEqual(self.limiter.turns, 0)
        await self.show(socket)
        await self.until(lambda: self.limiter.turns == 1)
        self.assertEqual(await self.fetch_one(socket), "27339")
        await socket.close()

    async def test_an_admins_page_showing_favorites_starts_the_requests(self):
        socket = await self.connect("read", self.log_in("admin"))
        await self.show(socket)
        await self.until(lambda: self.limiter.turns == 1)
        self.assertEqual(await self.fetch_one(socket), "27339")
        await socket.close()

    async def test_a_page_not_logged_in_starts_nothing(self):
        await self.refused_then_operator("read")

    async def test_a_viewers_page_starts_nothing(self):
        await self.refused_then_operator("read", self.log_in("viewer"))

    async def test_a_favorites_activity_carries_its_keyed_time(self):
        data, at = posted(keytime=90, uptime=86400)
        self.fake.data["27339"] = data
        socket = await self.connect("read", self.log_in("operator"))
        self.assertEqual((await self.first_activity(socket))["last_keyed"], at - 90)
        await socket.close()

    async def test_the_startup_data_carries_nothing_new(self):
        self.engine.settings.public = "read"
        reply = await (await self.client.get("/api/bootstrap")).json()
        self.assertIs(reply["network"], False)
        self.assertEqual(reply["favorites"], ["favorites.ini"])
        self.assertFalse([key for key in reply if "favorites" in key and key != "favorites"])


if __name__ == "__main__":
    unittest.main()
