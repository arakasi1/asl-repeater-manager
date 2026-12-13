"""Directory tones (fork feature, arakasi1/sm-elite#98): PL tones for every node from AllStarLink's mapData, opt-in,
through the HTTP app with polls answered in the test and a local fake server standing in for stats.allstarlink.org."""

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import aiohttp
from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase, TestServer

from smelite import tones
from smelite.astdb import NodeDirectory
from smelite.auth import AuthStore
from smelite.config import NodeConfig, load_settings
from smelite.monitor import Engine
from smelite.server import bootstrap, forwarded, guard, headers, websocket

REPO = Path(__file__).resolve().parents[1]
HUB_DEMO = REPO / "config" / "hub-demo" / "smelite.ini"
STOCK = REPO / "config" / "smelite.ini"

# The hub demo's made-up hub, its repeaters (Ridge Hill has tone = 100.0 in nodes.ini, Mesa Peak none) and outside nodes.
HUB, RIDGE, MESA, CANYON = "1993", "1990", "1991", "1992"
OUTSIDE, MONITOR, VISITOR, NET = "1981", "1982", "1984", "1983"
DAY = 86400
# The tones nodes.ini sets in the hub demo, all the startup data carries with the directory off.
OWN_TONES = {"1990": "100.0", "1996": "123.0"}


def row(node, tone, call="N0XYZ", desc="Somewhere 146.520"):
    """One mapData line: node, callsign, latitude, longitude, location, description, tone."""
    return "\t".join((node, call, "37.10", "-113.50", "Ridge County", desc, tone))


# A directory listing: plain and short-form tones, a DCS code, a blank tone, nonsense, and ids that aren't nodes.
MAP_DATA = "\n".join((
    row(OUTSIDE, "100"),
    row(MONITOR, "d023"),
    row(VISITOR, ""),
    row(NET, "loud"),
    row(RIDGE, "88.5"),
    row(MESA, "131.8"),
    "node\tcallsign\tlat\tlon\tlocation\tdescription\ttone",
    "<html>not a node</html>",
)) + "\n"


class FakeMapData:
    """stats.allstarlink.org's mapData on a local port: a fixed body (or a failure), every request counted."""

    def __init__(self, body):
        self.body = body
        self.status = 200
        self.asked = 0
        app = web.Application()
        app.router.add_get("/api/stats/mapData", self.answer)
        self.server = TestServer(app, port=0)

    async def answer(self, request):
        self.asked += 1
        return web.Response(status=self.status, text=self.body, content_type="text/plain")

    def url(self):
        return str(self.server.make_url("/api/stats/mapData"))


def conn(node):
    return {"node": node, "desc": "", "direction": "IN", "elapsed": "00:01:00", "state": "ESTABLISHED",
            "mode": "Transceive", "ptt": False, "since_key": -1, "since_unkey": -1}


class TonesApp:
    """The hub demo's site (not demo mode) with ``[database] tones`` set by ``TONES``, its hub's links answered here."""

    NODE = HUB  # the node whose links are answered here
    TONES = "asl"
    DEMO = False

    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)
        self.mapdata = FakeMapData(MAP_DATA)
        await self.mapdata.server.start_server()
        self.auth = AuthStore(self.data / "smelite.db")
        self.seed()
        self.links = [OUTSIDE, MONITOR, VISITOR, NET, RIDGE, "2000001"]
        self.engine = self.make_engine()
        app = web.Application(middlewares=[forwarded, headers, guard])
        app["engine"] = self.engine
        app.router.add_get("/api/bootstrap", bootstrap)
        app.router.add_get("/ws", websocket)
        return app

    def settings(self):
        return load_settings(HUB_DEMO)

    def make_engine(self):
        """An engine on this data folder, its hub's polls answered here."""
        settings = self.settings()
        settings.demo = self.DEMO
        settings.data_dir = self.data
        settings.sessions_enabled = False
        settings.history_enabled = False
        settings.tones = self.TONES
        directory = NodeDirectory(self.data / "astdb.txt", self.data / "private.txt", "", 15)
        with mock.patch.object(tones, "MAPDATA_URL", self.mapdata.url()):
            engine = Engine(settings, auth=self.auth, directory=directory)

        async def answer(node):
            conns = [conn(link) for link in self.links] if node == self.NODE else []
            return {"node": node, "online": True, "rx_keyed": False, "conns": conns}

        engine._poll_node = answer
        return engine

    def seed(self):
        """Files to put in the data folder before the engine starts: none here."""

    async def asyncTearDown(self):
        await super().asyncTearDown()
        await self.mapdata.server.close()
        self.auth.close()
        self.tmp.cleanup()

    async def refresh(self, engine=None, now=None):
        """What the directory loop does for tones (Engine.start only reads the copy)."""
        engine = engine or self.engine
        async with aiohttp.ClientSession() as session:
            engine.http = session
            await engine.refresh_tones(now)
            engine.http = None

    async def boot_tones(self):
        response = await self.client.get("/api/bootstrap")
        data = await response.json()
        return {node["id"]: node["tone"] for node in data["nodes"] if "tone" in node}

    async def row_tones(self):
        """Each hub row's tone, from the snapshot a socket gets after a poll; None where the row has no tone key."""
        await self.engine._poll_group([self.NODE], {self.NODE})
        socket = await self.client.ws_connect("/ws")
        await socket.send_json({"action": "subscribe", "nodes": [self.NODE]})
        while (message := await socket.receive_json(timeout=5))["type"] != "snapshot":
            pass
        await socket.close()
        return {item["node"]: item.get("tone") for item in message["data"]["conns"]}


class OffTests(TonesApp, AioHTTPTestCase):
    """Off by default: nothing is asked, and the page gets what it did before."""

    TONES = ""

    async def test_with_the_setting_off_nothing_is_fetched_and_no_tone_keys_are_added(self):
        self.assertIsNone(self.engine.tones)
        await self.refresh()
        self.assertEqual(self.mapdata.asked, 0)
        self.assertEqual(await self.boot_tones(), OWN_TONES)
        self.assertEqual(set((await self.row_tones()).values()), {None})
        self.assertFalse((self.data / tones.CACHE_FILE).exists())


class StockOffTests(TonesApp, AioHTTPTestCase):
    """A site with no roles (the stock demo's nodes) and the setting off: no tone keys, nothing asked."""

    NODE = "1998"
    TONES = ""

    def settings(self):
        settings = load_settings(STOCK)
        settings.nodes = [
            NodeConfig(node="1998", host="demo", port=0, user="demo", password="", voters=["1998"], label="Demo repeater"),
            NodeConfig(node="1999", host="demo", port=0, user="demo", password="", label="Second demo"),
        ]
        return settings

    async def test_a_site_without_roles_serves_what_it_did_before(self):
        await self.refresh()
        self.assertEqual(self.mapdata.asked, 0)
        self.assertEqual(await self.boot_tones(), {})
        self.assertEqual(set((await self.row_tones()).values()), {None})


class StockTonesTests(TonesApp, AioHTTPTestCase):
    """Directory tones work on any site: a site without roles gets them on its nodes and their links too."""

    NODE = "1998"
    settings = StockOffTests.settings

    async def test_a_site_without_roles_gets_the_tones_of_its_nodes_and_their_links(self):
        self.mapdata.body = MAP_DATA + row("1998", "141.3") + "\n"
        await self.refresh()
        self.assertEqual(await self.boot_tones(), {"1998": "141.3"})
        self.assertEqual((await self.row_tones())[OUTSIDE], "100.0")


class DirectoryTonesTests(TonesApp, AioHTTPTestCase):
    async def test_every_listed_node_with_a_tone_gets_it_on_its_hub_row(self):
        await self.refresh()
        self.assertEqual(self.mapdata.asked, 1)
        rows = await self.row_tones()
        # A blank tone, an unreadable one and a node the directory doesn't list carry no tone.
        self.assertEqual(rows, {OUTSIDE: "100.0", MONITOR: "D023", VISITOR: None, NET: None, RIDGE: "100.0",
                                "2000001": None})

    async def test_a_tone_in_nodes_ini_wins_and_our_nodes_without_one_get_the_directorys(self):
        await self.refresh()
        # Ridge Hill: 100.0 in nodes.ini, 88.5 in the directory. Mesa Peak: none in nodes.ini, 131.8 in the directory.
        self.assertEqual(await self.boot_tones(), {**OWN_TONES, MESA: "131.8"})
        self.assertEqual((await self.row_tones())[RIDGE], "100.0")


    async def test_the_network_maps_outside_nodes_carry_their_tones(self):
        await self.refresh()
        await self.engine._poll_group([HUB], {HUB})
        socket = await self.client.ws_connect("/ws")
        await socket.send_json({"action": "netmap", "open": True})
        while (message := await socket.receive_json(timeout=5))["type"] != "netmap":
            pass
        await socket.close()
        outside = {node["id"]: node.get("tone") for node in message["data"]["nodes"] if not node.get("ours")}
        self.assertEqual(outside, {OUTSIDE: "100.0", MONITOR: "D023", VISITOR: None, NET: None, "2000001": None})

    async def test_mapdata_is_fetched_once_a_day_and_a_restart_inside_the_day_reads_the_copy(self):
        now = time.time()
        await self.refresh(now=now)
        await self.refresh(now=now + 60)
        await self.refresh(now=now + DAY - 60)
        self.assertEqual(self.mapdata.asked, 1)
        restarted = self.make_engine()
        await self.refresh(restarted, now=now + 3600)
        self.assertEqual(self.mapdata.asked, 1)
        self.assertEqual(restarted.tone_of(OUTSIDE), "100.0")
        await self.refresh(now=now + DAY + 1)
        self.assertEqual(self.mapdata.asked, 2)

    async def test_a_tone_written_out_reads_like_the_bare_tone(self):
        self.mapdata.body = "\n".join((row(OUTSIDE, "PL 100.0"), row(MONITOR, "88.5 Hz"), row(VISITOR, " 67 "))) + "\n"
        await self.refresh()
        self.assertEqual([self.engine.tone_of(node) for node in (OUTSIDE, MONITOR, VISITOR)], ["100.0", "88.5", "67.0"])


class FailureTests(TonesApp, AioHTTPTestCase):
    """A failed download keeps the copy from two days ago, with a warning, and waits before asking again."""

    def seed(self):
        cache = self.data / tones.CACHE_FILE
        cache.write_text(row(OUTSIDE, "123.0") + "\n", encoding="utf-8")
        self.then = time.time() - 2 * DAY
        os.utime(cache, (self.then, self.then))

    async def failed(self, status=200, body=MAP_DATA):
        self.mapdata.status, self.mapdata.body = status, body
        now = time.time()
        with self.assertLogs("smelite", "WARNING") as logged:
            await self.refresh(now=now)
        self.assertEqual(self.mapdata.asked, 1)
        self.assertIn("keeping the last copy", "\n".join(logged.output))
        self.assertEqual((await self.row_tones())[OUTSIDE], "123.0")
        self.assertEqual(await self.boot_tones(), OWN_TONES)
        self.assertEqual((self.data / tones.CACHE_FILE).read_text(encoding="utf-8"), row(OUTSIDE, "123.0") + "\n")
        # Not asked again for a while, then asked.
        await self.refresh(now=now + 600)
        self.assertEqual(self.mapdata.asked, 1)
        self.mapdata.status, self.mapdata.body = 200, MAP_DATA
        await self.refresh(now=now + tones.RETRY_SECONDS + 1)
        self.assertEqual(self.mapdata.asked, 2)
        self.assertEqual(self.engine.tone_of(OUTSIDE), "100.0")

    async def test_an_error_status_keeps_the_last_copy(self):
        await self.failed(status=503, body="down for maintenance")

    async def test_too_many_requests_keeps_the_last_copy(self):
        await self.failed(status=429, body="slow down")

    async def test_a_page_with_no_node_lines_keeps_the_last_copy(self):
        await self.failed(body="<html><body>Home | Status | Help</body></html>")

    async def test_a_body_far_bigger_than_mapdata_keeps_the_last_copy(self):
        with mock.patch.object(tones, "MAX_BODY", len(MAP_DATA) + 10):
            await self.failed(body=MAP_DATA * 10)

    async def test_a_server_that_isnt_there_keeps_the_last_copy(self):
        await self.mapdata.server.close()
        now = time.time()
        with self.assertLogs("smelite", "WARNING") as logged:
            await self.refresh(now=now)
        self.assertIn("keeping the last copy", "\n".join(logged.output))
        self.assertEqual(self.engine.tone_of(OUTSIDE), "123.0")


class DemoTests(TonesApp, AioHTTPTestCase):
    """Demo mode reads the copy in its data folder and never asks AllStarLink."""

    DEMO = True

    async def test_demo_mode_reads_the_copy_and_never_fetches(self):
        (self.data / tones.CACHE_FILE).write_text(row(OUTSIDE, "100.0") + "\n", encoding="utf-8")
        await self.refresh(now=time.time() + 10 * DAY)
        self.assertEqual(self.mapdata.asked, 0)
        self.assertEqual(self.engine.tone_of(OUTSIDE), "100.0")


class SettingTests(unittest.TestCase):
    def load(self, value):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "smelite.ini"
            path.write_text(f"[database]\ntones = {value}\n", encoding="utf-8")
            return load_settings(path).tones

    def test_only_asl_turns_it_on_and_anything_else_is_off_with_a_warning(self):
        self.assertEqual(self.load(" ASL "), "asl")
        self.assertEqual(self.load("no"), "")
        with self.assertLogs("smelite", "WARNING") as logged:
            self.assertEqual(self.load("yes"), "")
        self.assertIn("tones", logged.output[0])

    def test_it_is_off_by_default(self):
        self.assertEqual(load_settings(STOCK).tones, "")
        self.assertEqual(load_settings(HUB_DEMO).tones, "")


if __name__ == "__main__":
    unittest.main()
