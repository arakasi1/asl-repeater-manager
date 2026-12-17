"""Callsign names (fork feature, arakasi1/sm-elite#97): names and places from callook.info for app users and node
owners, through the HTTP app with polls answered in the test and a local fake server standing in for callook."""

import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase, TestServer

from smelite import callsigns
from smelite.astdb import NodeDirectory
from smelite.auth import AuthStore
from smelite.config import NodeConfig, load_settings
from smelite.history import LOCAL, HistoryStore, Keyup
from smelite.monitor import Engine, Hub
from smelite.server import bootstrap, forwarded, guard, headers, heard, websocket

REPO = Path(__file__).resolve().parents[1]
HUB_DEMO = REPO / "config" / "hub-demo" / "smelite.ini"
STOCK = REPO / "config" / "smelite.ini"

# The hub demo's made-up hub, an outside node whose directory entry names its owner, and app users.
HUB, OUTSIDE, APP, GUEST = "1993", "1981", "N0APP", "N0GST"
OWNER = "N0OWN"
DAY = 86400
# The startup data's keys as they were before this feature: it adds none, on or off.
BOOTSTRAP_KEYS = {
    "title", "callsign", "location", "welcome", "demo", "public", "needs_setup", "setup_code_file",
    "admin_tools", "dvswitch", "user", "nodes", "network", "sessions", "stats_page", "groups",
    "favorites", "commands", "site_theme", "disconnect_first_default",
}


def bootstrap_keys(settings):
    """The startup data's keys: BOOTSTRAP_KEYS, network_map where the network map is on, and site_tag_colors where a
    hub network colors a tag (the hub demo does both)."""
    return (BOOTSTRAP_KEYS | ({"network_map"} if settings.network_map != "no" else set())
            | ({"site_tag_colors"} if settings.site_tag_colors and settings.has_roles() else set()))


def callook(name, line2, kind="PERSON"):
    """A callook.info answer for a license, in the shape it serves (with the street address it also sends)."""
    return {"status": "VALID", "type": kind, "current": {"callsign": "X", "operClass": "GENERAL"},
            "previous": {}, "trustee": {"callsign": "", "name": ""}, "name": name,
            "address": {"line1": "1 MAIN ST", "line2": line2, "attn": ""},
            "location": {"latitude": "37.6", "longitude": "-113.1", "gridsquare": "DM37"}, "otherInfo": {}}


ANSWERS = {
    APP: callook("JANE Q DOE", "RIDGE TOWN, UT 84000"),
    GUEST: callook("ROE, RICHARD", "VALLEY TOWN, UT 84001"),
    OWNER: callook("EXAMPLE RADIO CLUB", "MESA TOWN, UT 84002", kind="CLUB"),
}


class FakeCallook:
    """callook.info on a local port: fixed answers, an INVALID status for any other call, every request counted."""

    def __init__(self, answers):
        self.answers = dict(answers)
        self.asked = []
        self.fail = False
        self.split = False
        app = web.Application()
        app.router.add_get("/{call}/json", self.answer)
        self.server = TestServer(app, port=0)

    async def answer(self, request):
        call = request.match_info["call"]
        self.asked.append(call)
        if self.fail:
            return web.Response(status=503, text="down for maintenance")
        body = json.dumps(self.answers.get(call, {"status": "INVALID"})).encode()
        if not self.split:
            return web.Response(body=body, content_type="application/json")
        # Chunked, in two pieces with a pause between, as a slow link delivers it.
        response = web.StreamResponse(headers={"Content-Type": "application/json"})
        response.enable_chunked_encoding()
        await response.prepare(request)
        await response.write(body[:20])
        await asyncio.sleep(0.1)
        await response.write(body[20:])
        await response.write_eof()
        return response

    def url(self):
        return str(self.server.make_url("/{call}/json")).replace("%7B", "{").replace("%7D", "}")


def conn(node):
    return {"node": node, "desc": "", "direction": "IN", "elapsed": "00:01:00", "state": "ESTABLISHED",
            "mode": "Transceive", "ptt": False, "since_key": -1, "since_unkey": -1}


class NamesApp:
    """The hub demo's site (not demo mode) with callsign_lookup set by ``LOOKUP``, its hub's links answered here."""

    LOOKUP = "callook"
    GAP = 0.0
    DEMO = False

    def settings(self):
        return load_settings(HUB_DEMO)

    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)
        self.callook = FakeCallook(ANSWERS)
        await self.callook.server.start_server()
        self.auth = AuthStore(self.data / "smelite.db")
        self.history = HistoryStore(self.data / "history.db")
        self.seed()
        self.links = [OUTSIDE, APP]
        self.engine = await self.start_engine()
        app = web.Application(middlewares=[forwarded, headers, guard])
        app["engine"] = self.engine
        app.router.add_get("/api/bootstrap", bootstrap)
        app.router.add_get("/api/heard", heard)
        app.router.add_get("/ws", websocket)
        return app

    async def start_engine(self):
        """An engine on this data folder, its hub's polls answered here, with callsign names started as at startup."""
        settings = self.settings()
        settings.demo = self.DEMO
        settings.data_dir = self.data
        settings.sessions_enabled = False
        settings.history_enabled = True
        settings.callsign_lookup = self.LOOKUP
        directory = NodeDirectory(self.data / "astdb.txt", self.data / "private.txt", "", 15)
        directory.rows = {OUTSIDE: {"call": OWNER, "desc": "Example link", "location": "Mesa Town UT"}}
        with mock.patch.object(callsigns, "CALLOOK_URL", self.callook.url()), mock.patch.object(callsigns, "GAP", self.GAP):
            engine = Engine(settings, auth=self.auth, directory=directory, history=self.history)

        async def answer(node):
            conns = [conn(link) for link in self.links] if node == HUB else []
            return {"node": node, "online": True, "rx_keyed": False, "conns": conns}

        engine._poll_node = answer
        # What Engine.start does for callsign names; the rest of start would poll real hosts.
        await engine.start_callsign_names()
        self.engines = [*getattr(self, "engines", []), engine]
        return engine

    def seed(self):
        """Cache rows to put in place before the engine opens the cache: none here."""

    async def asyncTearDown(self):
        for engine in self.engines:
            if engine.callsigns is not None:
                await engine.callsigns.close()
        await super().asyncTearDown()
        await self.callook.server.close()
        self.history.close()
        self.auth.close()
        self.tmp.cleanup()

    async def poll(self):
        await self.engine._poll_group([HUB], {HUB})

    async def open(self, public="read", token=None):
        """A socket subscribed to the hub, after its replay."""
        self.engine.settings.public = public
        socket = await self.client.ws_connect("/ws", headers={"Cookie": f"smelite={token}"} if token else {})
        await socket.send_json({"action": "subscribe", "nodes": [HUB]})
        await self.until_pong(socket)
        return socket

    async def until_pong(self, socket):
        """Every message up to the answer to a ping."""
        await socket.send_json({"action": "ping"})
        messages = []
        while (message := await socket.receive_json(timeout=5)) != {"type": "pong"}:
            messages.append(message)
        return messages

    async def wait_for_names(self, count):
        """Until the server holds ``count`` names."""
        for _ in range(500):
            if len(self.engine.hub.names) >= count:
                return
            await asyncio.sleep(0.01)
        self.fail(f"{count} names expected, got {sorted(self.engine.hub.names)}")

    async def names(self, socket, count):
        """The names the socket gets, merged, until ``count`` keys have a name."""
        found = {}
        while len(found) < count:
            message = await socket.receive_json(timeout=5)
            if message["type"] == "names":
                found.update(message["data"])
        return found


class NamesTests(NamesApp, AioHTTPTestCase):
    async def test_app_users_get_their_name_and_place_and_nodes_their_owners_name(self):
        socket = await self.open()
        await self.poll()
        self.assertEqual(await self.names(socket, 2), {
            APP: {"name": "Jane Q Doe", "place": "Ridge Town UT"},
            OUTSIDE: {"name": "EXAMPLE RADIO CLUB", "place": "Mesa Town UT"},
        })
        self.assertEqual(sorted(self.callook.asked), sorted([APP, OWNER]))
        await socket.close()

    async def test_an_answer_that_arrives_in_pieces_is_read_whole(self):
        self.callook.split = True
        self.links = [APP]
        socket = await self.open()
        await self.poll()
        self.assertEqual(await self.names(socket, 1), {APP: {"name": "Jane Q Doe", "place": "Ridge Town UT"}})
        await socket.close()

    async def test_a_license_written_last_name_first_reads_first_name_first(self):
        self.links = [GUEST]
        socket = await self.open()
        await self.poll()
        self.assertEqual(await self.names(socket, 1), {GUEST: {"name": "Richard Roe", "place": "Valley Town UT"}})
        await socket.close()

    async def test_a_page_opened_later_gets_the_names_known_so_far(self):
        first = await self.open()
        await self.poll()
        await self.names(first, 2)
        late = await self.client.ws_connect("/ws")
        await late.send_json({"action": "subscribe", "nodes": [HUB]})
        self.assertEqual(set(await self.names(late, 2)), {APP, OUTSIDE})
        for socket in (first, late):
            await socket.close()

    async def test_each_call_is_asked_once_however_often_it_is_polled(self):
        socket = await self.open()
        for _ in range(5):
            await self.poll()
        await self.names(socket, 2)
        await self.poll()
        self.assertEqual(sorted(self.callook.asked), sorted([APP, OWNER]))
        await socket.close()

    async def test_unknown_and_non_us_calls_show_nothing_and_non_us_calls_are_never_asked(self):
        self.links = ["N0XX", "VE7XYZ", "2000001", APP]
        socket = await self.open()
        await self.poll()
        self.assertEqual(await self.names(socket, 1), {APP: {"name": "Jane Q Doe", "place": "Ridge Town UT"}})
        messages = await self.until_pong(socket)
        self.assertEqual([message for message in messages if message["type"] == "names"], [])
        self.assertEqual(self.callook.asked, ["N0XX", APP])
        await socket.close()

    async def test_the_names_never_ride_the_snapshots_startup_data_or_last_heard(self):
        socket = await self.open()
        await self.poll()
        await self.names(socket, 2)
        self.history.add(Keyup(node=HUB, source=APP, desc="", started=time.time() - 10, ended=time.time() - 6))
        texts = [json.dumps(self.engine.hub.snapshots)]
        response = await self.client.get("/api/bootstrap")
        self.assertEqual(set(await response.json()), bootstrap_keys(self.engine.settings))
        for path in ("/api/bootstrap", f"/api/heard?nodes={HUB}"):
            response = await self.client.get(path)
            texts.append(await response.text())
        self.assertIn(APP, texts[-1])
        for text in texts:
            self.assertNotIn("Doe", text)
            self.assertNotIn("EXAMPLE", text)
        await socket.close()


class LastHeardNamesTests(NamesApp, AioHTTPTestCase):
    """Last heard's rows from before the service started get names too: their sources are looked up at start."""

    def seed(self):
        self.history.add(Keyup(node=HUB, source=GUEST, desc="", started=time.time() - 60, ended=time.time() - 50))

    async def test_sources_already_in_last_heard_are_looked_up_when_the_service_starts(self):
        socket = await self.client.ws_connect("/ws")
        await socket.send_json({"action": "subscribe", "nodes": [HUB]})
        self.assertEqual(await self.names(socket, 1), {GUEST: {"name": "Richard Roe", "place": "Valley Town UT"}})
        await socket.close()


class BusyLastHeardTests(NamesApp, AioHTTPTestCase):
    """At start the most recently heard sources are looked up, however many rows each has (arakasi1/sm-elite#198)."""

    GAP = 3600.0
    ROWS = 150

    def seed(self):
        now = time.time()
        self.history.add(Keyup(node=HUB, source=APP, desc="", started=now - 5000, ended=now - 4990))
        for row in range(self.ROWS):
            for source in ("2000001", LOCAL):
                self.history.add(Keyup(node=HUB, source=source, desc="", started=now - row * 10 - 8, ended=now - row * 10))
        cache = callsigns.CallsignCache(self.data / callsigns.CACHE_FILE)
        cache.put(APP, "Jane Q Doe", "Ridge Town UT", now)
        cache.close()

    async def test_a_source_behind_many_newer_rows_gets_its_cached_name_at_start(self):
        socket = await self.open()
        await self.wait_for_names(1)
        self.assertEqual(self.engine.hub.names, {APP: {"name": "Jane Q Doe", "place": "Ridge Town UT"}})
        self.assertEqual(self.callook.asked, [])
        await socket.close()


class NoRolesBusyLastHeardTests(BusyLastHeardTests):
    """The same on a site with no role keys."""

    def settings(self):
        return NoRolesOffTests.settings(self)


class HeardLimitTests(NamesApp, AioHTTPTestCase):
    """With more sources than are looked up at start, the ones heard last are; a source's extra rows take no place."""

    def seed(self):
        now = time.time()
        for source, ages in {OUTSIDE: (40,), GUEST: (30,), APP: (10, 11, 12, 13, 5000), LOCAL: (5,)}.items():
            for age in ages:
                self.history.add(Keyup(node=HUB, source=source, desc="", started=now - age - 5, ended=now - age))

    async def start_engine(self):
        with mock.patch.object(callsigns, "HEARD_SEED", 2):
            return await super().start_engine()

    async def test_the_sources_heard_last_are_asked_newest_first(self):
        await self.wait_for_names(2)
        # The third source is first asked for once it is seen on a link.
        self.assertEqual(self.callook.asked, [APP, GUEST])
        self.links = [OUTSIDE]
        await self.poll()
        await self.wait_for_names(3)
        self.assertEqual(self.callook.asked, [APP, GUEST, OWNER])


class FullSeedTests(NamesApp, AioHTTPTestCase):
    """A start with 200 calls to ask for: they are paced like any others, and leave room for the links on the page."""

    GAP = 3600.0

    def seed(self):
        now = time.time()
        for number in range(200):
            call = f"N{number // 26 % 10}{chr(65 + number // 260)}{chr(65 + number % 26)}"
            self.history.add(Keyup(node=HUB, source=call, desc="", started=now - number - 5, ended=now - number))
        cache = callsigns.CallsignCache(self.data / callsigns.CACHE_FILE)
        cache.put(APP, "Jane Q Doe", "Ridge Town UT", now)
        cache.close()

    async def test_one_request_goes_out_and_a_cached_link_still_gets_its_name(self):
        for _ in range(500):
            if self.callook.asked:
                break
            await asyncio.sleep(0.01)
        self.links = [GUEST, OUTSIDE, APP]
        await self.poll()
        await self.wait_for_names(1)
        self.assertEqual(set(self.engine.hub.names), {APP})
        self.assertEqual(self.callook.asked, ["N0AA"])


class CacheTests(NamesApp, AioHTTPTestCase):
    """Each answer, "not found" included, is kept 30 days in sqlite, so a restart asks callook nothing new."""

    def seed(self):
        cache = callsigns.CallsignCache(self.data / callsigns.CACHE_FILE)
        now = time.time()
        cache.put(APP, "Jane Q Doe", "Ridge Town UT", now - 29 * DAY)
        cache.put(OWNER, "Stale Name", "Old Town UT", now - 31 * DAY)
        cache.put("N0XX", "", "", now - 29 * DAY)
        cache.close()

    async def test_answers_younger_than_30_days_come_from_the_cache_and_older_ones_are_asked_again(self):
        self.links = ["N0XX", OUTSIDE, APP]
        socket = await self.open()
        await self.poll()
        self.assertEqual(await self.names(socket, 2), {
            APP: {"name": "Jane Q Doe", "place": "Ridge Town UT"},
            OUTSIDE: {"name": "EXAMPLE RADIO CLUB", "place": "Mesa Town UT"},
        })
        self.assertEqual(self.callook.asked, [OWNER])
        await socket.close()

    async def test_a_not_found_answer_is_kept_too(self):
        # Asked in order: the unknown call is answered before the second call's name arrives.
        self.links = ["N0ZZ", GUEST]
        socket = await self.open()
        await self.poll()
        await self.names(socket, 1)
        self.assertEqual(self.callook.asked, ["N0ZZ", GUEST])
        await socket.close()
        # A restart: both answers come from the cache, the unknown call included.
        restarted = await self.start_engine()
        await restarted._poll_group([HUB], {HUB})
        for _ in range(500):
            if restarted.hub.names:
                break
            await asyncio.sleep(0.01)
        self.assertEqual(restarted.hub.names, {GUEST: {"name": "Richard Roe", "place": "Valley Town UT"}})
        self.assertEqual(self.callook.asked, ["N0ZZ", GUEST])


class BudgetTests(NamesApp, AioHTTPTestCase):
    """Requests are paced: with an hour between them, three new calls cost one request."""

    GAP = 3600.0

    async def test_requests_are_paced(self):
        self.links = [APP, GUEST, OUTSIDE]
        socket = await self.open()
        await self.poll()
        self.assertEqual(await self.names(socket, 1), {APP: {"name": "Jane Q Doe", "place": "Ridge Town UT"}})
        # A visitor's page, the startup data and Last heard cause nothing more.
        visitor = await self.open("limited")
        for path in ("/api/bootstrap", f"/api/heard?nodes={HUB}"):
            await self.client.get(path)
        await self.poll()
        await self.until_pong(socket)
        self.assertEqual(self.callook.asked, [APP])
        for each in (socket, visitor):
            await each.close()


class CachedWhilePacedTests(NamesApp, AioHTTPTestCase):
    """A call already in the cache never waits behind calls that must be asked."""

    GAP = 3600.0

    def seed(self):
        cache = callsigns.CallsignCache(self.data / callsigns.CACHE_FILE)
        cache.put(APP, "Jane Q Doe", "Ridge Town UT", time.time())
        cache.put("N0SEC", "Sam Sample", "Fair Town UT", time.time())
        cache.close()

    async def test_cached_names_show_while_the_next_request_waits(self):
        self.links = [GUEST, OUTSIDE, APP]
        socket = await self.open()
        await self.poll()
        self.assertEqual(set(await self.names(socket, 2)), {APP, GUEST})
        self.assertEqual(self.callook.asked, [GUEST])
        # And one that turns up while a request waits its turn.
        self.links = [GUEST, OUTSIDE, APP, "1990"]
        self.engine.directory.rows["1990"] = {"call": "N0SEC", "desc": "", "location": ""}
        await self.poll()
        self.assertEqual(await self.names(socket, 1), {"1990": {"name": "Sam Sample", "place": "Fair Town UT"}})
        await socket.close()


class FailureTests(NamesApp, AioHTTPTestCase):
    async def test_a_failed_lookup_logs_a_warning_shows_nothing_and_is_not_cached(self):
        self.callook.fail = True
        socket = await self.open()
        with self.assertLogs("smelite", level="WARNING") as logged:
            await self.poll()
            for _ in range(500):
                if logged.records:
                    break
                await asyncio.sleep(0.01)
        self.assertIn("callook", logged.output[0])
        messages = await self.until_pong(socket)
        self.assertEqual([message for message in messages if message["type"] == "names"], [])
        # Not cached as "not found", and not asked again on every poll.
        await self.poll()
        self.assertEqual(len(self.callook.asked), 1)
        cache = callsigns.CallsignCache(self.data / callsigns.CACHE_FILE)
        self.assertIsNone(cache.get(self.callook.asked[0], time.time()))
        cache.close()
        await socket.close()


class ReplayTests(unittest.IsolatedAsyncioTestCase):
    """The names kept for a late page's replay are the latest published, up to MAX_NAMES."""

    async def test_a_name_published_again_is_kept_over_older_ones(self):
        hub = Hub()
        with mock.patch.object(callsigns, "MAX_NAMES", 2):
            for key in (APP, GUEST, APP, OUTSIDE):
                await hub.publish_names({key: {"name": key, "place": ""}})
        self.assertEqual(set(hub.names), {APP, OUTSIDE})


class RetryTests(unittest.IsolatedAsyncioTestCase):
    """A failed call waits RETRY_SECONDS before it is asked again; once that is over it is forgotten."""

    async def test_failed_calls_are_forgotten_once_their_wait_is_over(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = callsigns.CallsignCache(Path(tmp) / callsigns.CACHE_FILE)

            async def publish(names):
                pass

            async def fail(call):
                return None

            names = callsigns.CallsignNames(cache, publish, lambda key: key, "http://127.0.0.1:9/{call}", 0)
            names._ask = fail
            clock = [1_000_000.0]
            with mock.patch.object(callsigns, "time", mock.Mock(time=lambda: clock[0])):
                for call in (APP, GUEST):
                    self.assertIsNone(await names._fetch(call))
                    clock[0] += callsigns.RETRY_SECONDS + 1
                await names._fetch(OWNER)
            self.assertEqual(set(names._retry), {OWNER})
            cache.close()


class OffTests(NamesApp, AioHTTPTestCase):
    """With the setting off (the default), nothing is asked, nothing is sent and nothing is stored."""

    LOOKUP = ""

    async def test_no_fetch_no_names_and_no_cache_file(self):
        socket = await self.open()
        await self.poll()
        messages = await self.until_pong(socket)
        self.assertIn("snapshot", [message["type"] for message in messages])
        self.assertNotIn("names", [message["type"] for message in messages])
        self.assertEqual(self.callook.asked, [])
        self.assertFalse((self.data / callsigns.CACHE_FILE).exists())
        response = await self.client.get("/api/bootstrap")
        self.assertEqual(set(await response.json()), bootstrap_keys(self.engine.settings))
        await socket.close()

    async def test_last_heard_is_not_read_at_start(self):
        with mock.patch.object(self.engine, "history") as history:
            await self.engine.start_callsign_names()
        self.assertEqual(history.mock_calls, [])


class NoRolesOffTests(OffTests):
    """A site with no role keys and the setting off: the same."""

    def settings(self):
        settings = load_settings(STOCK)
        settings.nodes = [NodeConfig(node=HUB, host="demo", port=0, user="demo", password="", label="Demo node")]
        return settings


class NoRolesOnTests(NamesApp, AioHTTPTestCase):
    """The feature works on any site, roles or none."""

    def settings(self):
        return NoRolesOffTests.settings(self)

    async def test_names_on_a_site_with_no_roles(self):
        socket = await self.open()
        await self.poll()
        self.assertEqual(set(await self.names(socket, 2)), {APP, OUTSIDE})
        await socket.close()


class DemoTests(NamesApp, AioHTTPTestCase):
    """Demo mode never asks callook: only what is already in the cache shows."""

    DEMO = True

    def seed(self):
        cache = callsigns.CallsignCache(self.data / callsigns.CACHE_FILE)
        cache.put(APP, "Jane Q Doe", "Ridge Town UT", time.time())
        cache.close()

    async def test_demo_mode_reads_the_cache_and_asks_nothing(self):
        self.links = [GUEST, APP]
        socket = await self.open()
        await self.poll()
        self.assertEqual(await self.names(socket, 1), {APP: {"name": "Jane Q Doe", "place": "Ridge Town UT"}})
        self.assertEqual(self.callook.asked, [])
        await socket.close()


class SettingTests(unittest.TestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "smelite.ini"
            path.write_text(text, encoding="utf-8")
            return load_settings(path).callsign_lookup

    def test_off_by_default_callook_turns_it_on_and_anything_else_is_off_with_a_warning(self):
        self.assertEqual(self.load("[server]\n"), "")
        self.assertEqual(self.load("[database]\ncallsign_lookup = Callook\n"), "callook")
        self.assertEqual(self.load("[database]\ncallsign_lookup = no\n"), "")
        with self.assertLogs("smelite", level="WARNING"):
            self.assertEqual(self.load("[database]\ncallsign_lookup = qrz\n"), "")


if __name__ == "__main__":
    unittest.main()
