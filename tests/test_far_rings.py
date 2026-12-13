"""The network map's far rings (fork feature, arakasi1/sm-elite#100), through the HTTP app.

With ``[site] network_map = asl`` the server crawls AllStarLink's
``/api/stats/<node>`` outward from the nodes linked to ours, breadth first, and
adds what it finds to the ``netmap`` messages. A local fake server stands in for
stats.allstarlink.org, the crawler's clock is the test's, and the test takes
each crawl step itself, so nothing waits on wall-clock time.
"""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase, TestServer

from smelite import netmap_far
from smelite.astdb import NodeDirectory
from smelite.auth import AuthStore
from smelite.config import NodeConfig, load_settings
from smelite.monitor import Engine
from smelite.server import bootstrap, forwarded, guard, headers, websocket

REPO = Path(__file__).resolve().parents[1]
HUB_DEMO = REPO / "config" / "hub-demo" / "smelite.ini"

# The hub demo's made-up hub and a repeater of ours; made-up outside nodes linked to the hub, and nodes beyond them.
HUB, RIDGE = "1993", "1990"
NEAR, NEAR2 = "1981", "1982"
FAR = [str(node) for node in range(1800, 1900)]
START = 1_800_000_000.0
OURS = ["1993", "1994", "1995", "1997", "1990", "1991", "1992", "1996"]  # the hub demo's, as the near layer lists them


def stats(node, *links, keyed=False, modes="", posted=None):
    """An answer from /api/stats/<node>, in the shape AllStarLink is believed to serve (its API documents none)."""
    letters = dict(zip(links, modes)) if modes else {}
    data = {
        "keyed": keyed, "links": list(links), "nodes": ",".join(f"{letters.get(link, 'T')}{link}" for link in links),
        "linkedNodes": [{"name": link, "User_ID": "N0SRV", "server": {"Latitude": "37.1", "Longitude": "-113.5"}}
                        for link in links],
        "totalkeyups": 12, "apprptuptime": 3600,
    }
    if posted is not None:
        data["time"] = str(posted)
    return {
        "stats": {"node": node, "data": data},
        "node": {"name": node, "User_ID": "N0SRV", "Status": "Active",
                 "server": {"Latitude": "37.1", "Longitude": "-113.5", "Location": "Somewhere", "SiteName": "x"}},
    }


class FakeStats:
    """stats.allstarlink.org on a local port: fixed answers, 404 for any other node, every request counted."""

    def __init__(self):
        self.answers = {}
        self.asked = []
        self.status = 200
        self.retry_after = None
        app = web.Application()
        app.router.add_get("/api/stats/{node}", self.answer)
        self.server = TestServer(app, port=0)

    async def answer(self, request):
        node = request.match_info["node"]
        self.asked.append(node)
        if self.status != 200:
            headers = {"Retry-After": self.retry_after} if self.retry_after else {}
            return web.Response(status=self.status, text="no", headers=headers)
        if node not in self.answers:
            return web.json_response({"error": "not found"}, status=404)
        return web.json_response(self.answers[node])

    def url(self):
        return str(self.server.make_url("/api/stats/{node}")).replace("%7B", "{").replace("%7D", "}")


class FakeLimiter:
    """The site's shared stats limiter (upstream's favorites stats use it too), counting turns and back-offs."""

    def __init__(self):
        self.turns = 0
        self.backoffs = []

    async def wait(self):
        self.turns += 1

    async def backoff(self, seconds):
        self.backoffs.append(seconds)


class FarApp(AioHTTPTestCase):
    """The hub demo's nodes on a real (not demo) engine with network_map = MODE, fed fake polls and a fake stats host."""

    MODE = "asl"
    DEMO = False
    STOCK = False  # the stock demo's nodes, with no roles, instead of the hub demo's
    TONES = {}

    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        data = Path(self.tmp.name)
        self.fake = FakeStats()
        await self.fake.server.start_server()
        settings = load_settings(HUB_DEMO)
        settings.network_map = self.MODE
        settings.demo = self.DEMO
        if self.STOCK:
            settings.nodes = [NodeConfig(node=node, host="demo", port=0, user="demo", password="") for node in ("1998", "1999")]
        if self.TONES:
            settings.tones = "asl"  # arakasi1/sm-elite#98's directory tones, from a copy already on disk
            (data / "asl-mapdata.tsv").write_text("".join(f"{node}\tN0X\t37\t-113\tTown\tDesc\t{tone}\n"
                                                         for node, tone in self.TONES.items()), encoding="utf-8")
        settings.data_dir = data
        settings.history_enabled = False
        settings.sessions_enabled = False
        self.auth = AuthStore(data / "smelite.db")
        directory = NodeDirectory(data / "astdb.txt", data / "private.txt", "", 15)
        directory.rows = {"1801": {"call": "N0FAR", "desc": "Far link", "location": "Far Town"}}
        # The made-up nodes are all below 2000, AllStarLink's private range, so the tests move the public range down.
        with mock.patch.object(netmap_far, "STATS_URL", self.fake.url()), mock.patch.object(netmap_far, "PUBLIC_FROM", 1000):
            self.engine = Engine(settings, auth=self.auth, directory=directory)
        if self.engine.tones is not None:
            self.engine.tones.load_file()
        self.now = START
        self.limiter = FakeLimiter()
        if self.engine.far is not None:
            self.engine.far.clock = lambda: self.now
            self.engine.far.limiter = self.limiter
        self.polls = {}
        self.opened = {}

        async def poll_node(node):
            return self.polls.get(node) or snap(node)

        self.engine._poll_node = poll_node
        app = web.Application(middlewares=[forwarded, headers, guard])
        app["engine"] = self.engine
        app.router.add_get("/api/bootstrap", bootstrap)
        app.router.add_get("/ws", websocket)
        return app

    async def asyncTearDown(self):
        if self.engine.far is not None:
            await self.engine.far.close()
        await super().asyncTearDown()
        await self.fake.server.close()
        self.auth.close()
        self.tmp.cleanup()

    async def poll(self, *snapshots):
        for snapshot in snapshots:
            self.polls[snapshot["node"]] = snapshot
            await self.engine._poll_group([snapshot["node"]], self.engine.hub.wanted())

    async def open_map(self, socket=None):
        socket = socket or await self.client.ws_connect("/ws")
        await socket.send_json({"action": "netmap", "open": True})
        # The map as it was on opening, for latest() to fall back on when nothing changed since.
        self.opened[id(socket)] = [message["data"] for message in await self.messages(socket) if message["type"] == "netmap"]
        return socket

    async def messages(self, socket):
        await socket.send_json({"action": "ping"})
        found = []
        while (message := await socket.receive_json(timeout=5))["type"] != "pong":
            found.append(message)
        return found

    async def latest(self, socket):
        maps = self.opened.pop(id(socket), []) + [
            message["data"] for message in await self.messages(socket) if message["type"] == "netmap"]
        if maps:
            self.opened[id(socket)] = maps[-1:]
        return maps[-1] if maps else None

    async def crawl(self, steps, every=netmap_far.GAP):
        """Take ``steps`` crawl steps, the clock moving ``every`` seconds after each."""
        for _ in range(steps):
            await self.engine.far.step()
            self.now += every

    def far_nodes(self, data):
        return [node["id"] for node in data["nodes"] if node.get("far")]


class FarRingsTests(FarApp):
    async def test_the_crawl_adds_two_rings_from_the_stats_of_the_nodes_linked_to_ours(self):
        self.fake.answers = {
            NEAR: stats(NEAR, HUB, FAR[0], FAR[1]),
            FAR[0]: stats(FAR[0], NEAR, FAR[2]),
            FAR[1]: stats(FAR[1], NEAR),
        }
        socket = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        await self.crawl(3)
        latest = await self.latest(socket)
        self.assertEqual(self.fake.asked, [NEAR, FAR[0], FAR[1]])
        self.assertEqual(self.far_nodes(latest), [FAR[0], FAR[1]])
        self.assertEqual([link for link in latest["links"] if link.get("far")], [
            {"a": NEAR, "b": FAR[0], "mode": "transceive", "far": True},
            {"a": NEAR, "b": FAR[1], "mode": "transceive", "far": True},
        ])
        # The third ring isn't drawn: the node before it says how many links it has beyond the map.
        far0 = next(node for node in latest["nodes"] if node["id"] == FAR[0])
        self.assertEqual(far0["more"], 1)
        self.assertEqual(far0["asof"], START + netmap_far.GAP)
        await socket.close()


    async def test_each_far_link_takes_its_mode_from_the_stats_letters(self):
        self.fake.answers = {
            NEAR: stats(NEAR, HUB, FAR[0], FAR[1], FAR[2], FAR[3], modes="TTRCX"),
            FAR[0]: stats(FAR[0], NEAR, modes="T"),
            FAR[1]: stats(FAR[1], NEAR, modes="T"),
        }
        socket = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        await self.crawl(5)
        latest = await self.latest(socket)
        self.assertEqual([link for link in latest["links"] if link.get("far")], [
            {"a": NEAR, "b": FAR[0], "mode": "transceive", "far": True},
            # Receive-only from the node whose stats say R: it listens.
            {"a": NEAR, "b": FAR[1], "mode": "monitor", "listener": NEAR, "far": True},
            {"a": NEAR, "b": FAR[2], "mode": "connecting", "far": True},
            # A letter nobody knows is a plain link.
            {"a": NEAR, "b": FAR[3], "mode": "transceive", "far": True},
        ])
        await socket.close()

    async def test_a_far_node_is_keyed_only_from_its_stats_flag_and_is_no_talker(self):
        self.fake.answers = {NEAR: stats(NEAR, HUB, FAR[0]), FAR[0]: stats(FAR[0], NEAR, keyed=True)}
        socket = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        await self.crawl(2)
        latest = await self.latest(socket)
        far0 = next(node for node in latest["nodes"] if node["id"] == FAR[0])
        self.assertEqual(far0, {"id": FAR[0], "far": True, "asof": START + netmap_far.GAP, "keyed": True})
        self.assertEqual((latest["talkers"], latest["audio"]), ([], []))
        await socket.close()

    async def test_our_own_nodes_are_never_asked_and_far_stats_add_no_link_to_them(self):
        # The outside node's stats say it is linked to a repeater of ours whose own poll says it isn't.
        self.fake.answers = {NEAR: stats(NEAR, HUB, RIDGE, FAR[0]), RIDGE: stats(RIDGE, NEAR), HUB: stats(HUB, NEAR)}
        socket = await self.open_map()
        await self.poll(snap(RIDGE), snap(HUB, conn(NEAR, "IN"), conn(RIDGE, "IN")))
        await self.crawl(4)
        latest = await self.latest(socket)
        self.assertNotIn(HUB, self.fake.asked)
        self.assertNotIn(RIDGE, self.fake.asked)
        ours = {node["id"] for node in latest["nodes"] if node.get("ours")}
        self.assertEqual([link for link in latest["links"] if link.get("far") and {link["a"], link["b"]} & ours], [])
        await socket.close()

    async def test_only_what_the_map_draws_leaves_the_server(self):
        self.fake.answers = {NEAR: stats(NEAR, HUB, "1801"), "1801": stats("1801", NEAR)}
        socket = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        await self.crawl(2)
        latest = await self.latest(socket)
        far = next(node for node in latest["nodes"] if node["id"] == "1801")
        # The directory names the far node; the stats' servers, owners and figures stay on the server.
        self.assertEqual(far["desc"], "N0FAR Far link Far Town")
        text = json.dumps(latest)
        for hidden in ("N0SRV", "Latitude", "Somewhere", "totalkeyups", "Active"):
            self.assertNotIn(hidden, text)
        await socket.close()

    async def test_a_far_node_takes_the_time_its_stats_were_posted_and_old_keyed_flags_are_dropped(self):
        posted = START - 30
        self.fake.answers = {
            NEAR: stats(NEAR, HUB, FAR[0], FAR[1]),
            FAR[0]: stats(FAR[0], NEAR, keyed=True, posted=posted),
            # Keyed, but posted ten minutes before it was read: the node may have stopped posting.
            FAR[1]: stats(FAR[1], NEAR, keyed=True, posted=START - 600),
        }
        socket = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        await self.crawl(3)
        nodes = {node["id"]: node for node in (await self.latest(socket))["nodes"]}
        self.assertEqual((nodes[FAR[0]]["asof"], nodes[FAR[0]].get("keyed")), (posted, True))
        self.assertEqual((nodes[FAR[1]]["asof"], nodes[FAR[1]].get("keyed")), (START - 600, None))
        await socket.close()

    async def test_links_listed_only_as_linked_nodes_are_still_found(self):
        answer = stats(NEAR, HUB, FAR[0])
        answer["stats"]["data"].update({"links": 2, "nodes": ""})
        self.fake.answers = {NEAR: answer}
        socket = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        await self.crawl(1)
        self.assertEqual(self.far_nodes(await self.latest(socket)), [FAR[0]])
        await socket.close()


class FarToneTests(FarApp):
    TONES = {FAR[0]: "100.0"}

    async def test_a_far_node_gets_its_tone_from_the_directory_tones(self):
        self.fake.answers = {NEAR: stats(NEAR, HUB, FAR[0], FAR[1])}
        socket = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        await self.crawl(1)
        nodes = {node["id"]: node for node in (await self.latest(socket))["nodes"]}
        self.assertEqual((nodes[FAR[0]].get("tone"), nodes[FAR[1]].get("tone")), ("100.0", None))
        await socket.close()

    async def test_private_nodes_are_never_asked(self):
        self.engine.far.public_from = netmap_far.PUBLIC_FROM
        socket = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        await self.crawl(3)
        self.assertEqual(self.fake.asked, [])
        await socket.close()


class BudgetTests(FarApp):
    def many(self):
        self.fake.answers = {NEAR: stats(NEAR, HUB, *FAR[:40]), **{node: stats(node, NEAR) for node in FAR[:40]}}

    async def test_no_more_than_twenty_requests_a_minute_each_waiting_its_turn_on_the_shared_limiter(self):
        self.many()
        socket = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        await self.crawl(240, every=0.25)  # a minute, stepping four times a second
        self.assertEqual(len(self.fake.asked), 20)
        self.assertEqual(self.limiter.turns, 20)
        await self.crawl(240, every=0.25)
        self.assertEqual(len(self.fake.asked), 40)
        await socket.close()

    async def test_a_429_pauses_the_crawl_and_the_shared_limiter_for_its_retry_after(self):
        self.many()
        socket = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        self.fake.status, self.fake.retry_after = 429, "120"
        with self.assertLogs("smelite", "WARNING"):
            await self.crawl(1, every=0)
        self.assertEqual(self.limiter.backoffs, [120.0])
        self.fake.status = 200
        await self.crawl(119, every=1)
        self.assertEqual(self.fake.asked, [NEAR])
        await self.crawl(2, every=1)
        self.assertEqual(self.fake.asked, [NEAR, NEAR])
        await socket.close()

    async def test_each_answer_is_kept_two_minutes(self):
        self.fake.answers = {NEAR: stats(NEAR, HUB)}
        socket = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        await self.crawl(119, every=1)
        self.assertEqual(self.fake.asked, [NEAR])
        await self.crawl(2, every=1)
        self.assertEqual(self.fake.asked, [NEAR, NEAR])
        await socket.close()

    async def test_a_failed_request_degrades_quietly_with_a_warning(self):
        self.many()
        self.fake.answers[NEAR2] = stats(NEAR2, HUB)
        socket = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "IN"), conn(NEAR2, "IN")))
        self.fake.status = 500
        with self.assertLogs("smelite", "WARNING") as logs:
            await self.crawl(1, every=0)
        self.assertIn("far rings pause", logs.output[0])
        latest = await self.latest(socket)
        self.assertEqual(self.far_nodes(latest), [])
        self.assertEqual(len(latest["nodes"]), len(OURS) + 2)  # the near layer as before
        # The crawl rests a minute, then carries on with the next node; the one that failed waits its two minutes.
        self.fake.status = 200
        await self.crawl(59, every=1)
        self.assertEqual(self.fake.asked, [NEAR])
        await self.crawl(2, every=1)
        self.assertEqual(self.fake.asked, [NEAR, NEAR2])
        await self.crawl(60, every=1)
        self.assertEqual(self.fake.asked, [NEAR, NEAR2, NEAR])
        await socket.close()

    async def test_a_failure_is_forgotten_once_its_wait_is_over(self):
        self.fake.answers = {NEAR: stats(NEAR, HUB), NEAR2: stats(NEAR2, HUB)}
        socket = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "IN"), conn(NEAR2, "IN")))
        self.fake.status = 500
        with self.assertLogs("smelite", "WARNING"):
            await self.crawl(1, every=netmap_far.FAIL_PAUSE)
            await self.crawl(1, every=netmap_far.CACHE_SECONDS + 10)
            await self.crawl(1)
        self.assertEqual(self.fake.asked, [NEAR, NEAR2, NEAR])
        # NEAR2's failure is past its wait, so only the latest is kept: what is kept stays small.
        self.assertEqual(list(self.engine.far._failed), [NEAR])
        await socket.close()


class WhenTests(FarApp):
    async def test_nothing_is_asked_while_no_page_has_the_map_open(self):
        self.fake.answers = {NEAR: stats(NEAR, HUB)}
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        self.assertIsNone(await self.engine.far.step())
        socket = await self.open_map()
        await self.crawl(1)
        self.assertEqual(self.fake.asked, [NEAR])
        await socket.send_json({"action": "netmap", "open": False})
        await self.messages(socket)
        self.now += netmap_far.CACHE_SECONDS
        await self.crawl(5)
        self.assertEqual(self.fake.asked, [NEAR])
        await socket.close()


class LocalTests(FarApp):
    MODE = "local"

    async def test_with_local_there_is_no_crawl_and_the_map_is_as_before(self):
        self.assertIsNone(self.engine.far)
        socket = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        latest = await self.latest(socket)
        self.assertEqual(set(latest), {"nodes", "links", "talkers", "audio"})
        self.assertEqual([node for node in latest["nodes"] if set(node) - {"id", "ours", "online", "desc", "app"}], [])
        await socket.close()


class NoRolesTests(FarApp):
    """The stock demo's nodes, with no roles: the far rings work the same."""

    STOCK = True

    async def test_the_crawl_works_on_a_site_with_no_roles(self):
        self.fake.answers = {NEAR: stats(NEAR, "1999", FAR[0])}
        socket = await self.open_map()
        await self.poll(snap("1999", conn(NEAR, "IN")))
        await self.crawl(2)
        self.assertEqual(self.fake.asked, [NEAR, FAR[0]])
        self.assertEqual(self.far_nodes(await self.latest(socket)), [FAR[0]])
        await socket.close()


class NoRolesMapOffTests(FarApp):
    """A stock site with the map off: no crawl, and a "+N" message does nothing."""

    MODE = "no"
    STOCK = True

    async def test_nothing_is_asked_or_sent(self):
        self.assertIsNone(self.engine.far)
        self.fake.answers = {NEAR: stats(NEAR, "1999", FAR[0])}
        socket = await self.client.ws_connect("/ws")
        await socket.send_json({"action": "subscribe", "nodes": ["1999"]})
        await socket.send_json({"action": "netmap", "open": True})
        await socket.send_json({"action": "netmap-more", "node": NEAR})
        await self.poll(snap("1999", conn(NEAR, "IN")))
        self.assertEqual({message["type"] for message in await self.messages(socket)}, {"snapshot"})
        self.assertEqual(self.fake.asked, [])
        await socket.close()


class OddAnswerTests(FarApp):
    async def test_digits_from_other_scripts_are_not_node_numbers(self):
        # A node number is ASCII digits: "1802" in Arabic-Indic digits, or a superscript, is no node at all.
        odd = "\u0661\u0668\u0660\u0662"
        self.fake.answers = {NEAR: stats(NEAR, HUB, FAR[0], odd, "\u00b2")}
        self.fake.answers[NEAR]["stats"]["data"]["linkedNodes"] += [odd, "\u00b2", "1\u00b2"]
        socket = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        await self.crawl(1)
        self.assertEqual(self.far_nodes(await self.latest(socket)), [FAR[0]])
        await socket.close()


class DemoTests(FarApp):
    DEMO = True

    async def test_demo_mode_never_crawls(self):
        self.assertIsNone(self.engine.far)


class SharedTests(FarApp):
    async def visitor(self):
        """A socket from someone who isn't logged in, under public = limited."""
        self.engine.settings.public = "limited"
        return await self.open_map()

    async def test_every_page_shares_one_cache_so_a_second_page_asks_nothing_more(self):
        self.fake.answers = {NEAR: stats(NEAR, HUB, FAR[0]), FAR[0]: stats(FAR[0], NEAR)}
        first = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        await self.crawl(2)
        second = await self.visitor()
        await self.crawl(20)
        self.assertEqual(self.fake.asked, [NEAR, FAR[0]])
        self.assertEqual(self.far_nodes(await self.latest(second)), [FAR[0]])
        for socket in (first, second):
            await socket.close()

    async def test_a_plus_n_click_draws_that_branch_and_its_nodes_are_asked_in_turn(self):
        self.fake.answers = {
            NEAR: stats(NEAR, HUB, FAR[0]), FAR[0]: stats(FAR[0], NEAR, FAR[1]), FAR[1]: stats(FAR[1], FAR[0], FAR[2]),
        }
        socket = await self.visitor()
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        await self.crawl(2)
        await socket.send_json({"action": "netmap-more", "node": FAR[0]})
        latest = await self.latest(socket)
        self.assertEqual(self.far_nodes(latest), [FAR[0], FAR[1]])
        self.assertNotIn("more", next(node for node in latest["nodes"] if node["id"] == FAR[0]))
        await self.crawl(1)
        self.assertEqual(self.fake.asked, [NEAR, FAR[0], FAR[1]])
        self.assertEqual(next(node for node in (await self.latest(socket))["nodes"] if node["id"] == FAR[1])["more"], 1)
        await socket.close()

    async def test_a_visitor_clicking_everything_spends_no_more_than_the_budget(self):
        hubs = FAR[:20]
        self.fake.answers = {NEAR: stats(NEAR, HUB, *hubs),
                             **{node: stats(node, NEAR, *(str(int(node) + 100 + 20 * i) for i in range(3))) for node in hubs}}
        socket = await self.visitor()
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        await self.crawl(21)
        with mock.patch.object(netmap_far, "MORE_GAP", 0):  # as if each click came a second after the last
            for node in [*hubs, "1999", HUB, "nonsense"]:
                await socket.send_json({"action": "netmap-more", "node": node})
            await self.messages(socket)
        # Eight branches at most, for everyone: one more closes the oldest, so no one can hold them all.
        self.assertEqual(self.engine.far.expanded, hubs[-netmap_far.MAX_EXPANDED:])
        asked = len(self.fake.asked)
        await self.crawl(240, every=0.25)
        self.assertEqual(len(self.fake.asked) - asked, 20)
        # The branches close when the last page closes the map; the next page starts from two rings.
        await socket.close()
        await asyncio.sleep(0)
        socket = await self.open_map()
        self.assertEqual(self.engine.far.expanded, [])
        await socket.close()

    async def test_each_page_s_plus_n_clicks_count_one_a_second(self):
        # Each click redraws the map for every page, so a page sending them as fast as it can is held back.
        self.fake.answers = {NEAR: stats(NEAR, HUB, FAR[0], FAR[1], FAR[4]), **{
            node: stats(node, NEAR, str(int(node) + 100)) for node in (FAR[0], FAR[1], FAR[4])}}
        first = await self.visitor()
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        await self.crawl(4)
        for node in (FAR[0], FAR[1]):
            await first.send_json({"action": "netmap-more", "node": node})
        await self.messages(first)
        self.assertEqual(self.engine.far.expanded, [FAR[0]])
        second = await self.visitor()  # another page's click isn't held back by the first page's
        await second.send_json({"action": "netmap-more", "node": FAR[1]})
        await self.messages(second)
        self.assertEqual(self.engine.far.expanded, [FAR[0], FAR[1]])
        self.now += netmap_far.MORE_GAP
        await first.send_json({"action": "netmap-more", "node": FAR[4]})
        await self.messages(first)
        self.assertEqual(self.engine.far.expanded, [FAR[0], FAR[1], FAR[4]])
        for socket in (first, second):
            await socket.close()

    async def test_the_map_stops_at_eighty_nodes_and_says_so(self):
        self.fake.answers = {NEAR: stats(NEAR, HUB, *FAR)}
        socket = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        await self.crawl(1)
        latest = await self.latest(socket)
        self.assertEqual(len(latest["nodes"]), netmap_far.MAX_NODES)
        self.assertIs(latest["capped"], True)
        await self.crawl(200)
        drawn = {node["id"] for node in latest["nodes"]}
        self.assertTrue(set(self.fake.asked) <= drawn)
        await socket.close()

def conn(node, direction, ptt=False, mode="Transceive", state="ESTABLISHED"):
    return {
        "node": node, "desc": f"Station {node}", "ip": "192.0.2.7", "reconnects": 0, "direction": direction,
        "elapsed": "00:10:00", "state": state, "mode": mode, "ptt": ptt, "since_key": 1 if ptt else -1,
        "since_unkey": -1,
    }


def snap(node, *conns, rx=False, online=True):
    return {"node": node, "desc": f"Node {node}", "online": online, "rx_keyed": rx, "tx_keyed": False,
            "conns": list(conns)}


if __name__ == "__main__":
    unittest.main()
