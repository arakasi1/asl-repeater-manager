"""The network map's far rings (fork feature, arakasi1/sm-elite#100), through the HTTP app.

With ``[site] network_map = asl`` the server crawls AllStarLink's
``/api/stats/<node>`` for the nodes linked to ours and those in an open "+N"
branch, and adds what it finds to the ``netmap`` messages. A local fake server stands in for
stats.allstarlink.org, the crawler's clock is the test's, and the test takes
each crawl step itself, so nothing waits on wall-clock time.
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase, TestServer

from smelite import demo, netmap_far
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
OURS = ["1993", "1994", "1995", "1997", "1988", "1990", "1991", "1992", "1996"]  # the hub demo's, as the near layer lists them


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

    async def branch(self, socket, *nodes, open_=True):
        """Open (or close) each node's branch in turn, far enough apart that the throttle holds none back; the map then."""
        for node in nodes:
            self.now += netmap_far.MORE_GAP
            await socket.send_json({"action": "netmap-more", "node": node, "open": open_})
            latest = await self.latest(socket)
        return latest

    def branches(self, data):
        """What each open branch holds: the far nodes by the node they were opened from."""
        found = {}
        for node in data["nodes"]:
            if node.get("far"):
                found.setdefault(node["via"], []).append(node["id"])
        return found

    def more_counts(self, data):
        return {node["id"]: node["more"] for node in data["nodes"] if node.get("more")}

    def far_nodes(self, data):
        return [node["id"] for node in data["nodes"] if node.get("far")]


class FarRingsTests(FarApp):
    async def test_the_map_opens_with_no_branch_open_and_each_linked_node_s_count(self):
        self.fake.answers = {NEAR: stats(NEAR, HUB, FAR[0], FAR[1]), NEAR2: stats(NEAR2, HUB)}
        socket = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "IN"), conn(NEAR2, "IN")))
        await self.crawl(5)
        latest = await self.latest(socket)
        # Only the nodes linked to ours are asked: nothing further out is drawn until someone opens it.
        self.assertEqual(self.fake.asked, [NEAR, NEAR2])
        self.assertEqual(self.far_nodes(latest), [])
        self.assertEqual(self.more_counts(latest), {NEAR: 2})
        await socket.close()

    async def test_an_open_branch_draws_the_nodes_the_stats_link_to_it(self):
        self.fake.answers = {
            NEAR: stats(NEAR, HUB, FAR[0], FAR[1]),
            FAR[0]: stats(FAR[0], NEAR, FAR[2]),
            FAR[1]: stats(FAR[1], NEAR),
        }
        socket = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        await self.crawl(1)
        await self.branch(socket, NEAR)
        asked = self.now
        await self.crawl(2)
        latest = await self.latest(socket)
        self.assertEqual(self.fake.asked, [NEAR, FAR[0], FAR[1]])
        self.assertEqual(self.branches(latest), {NEAR: [FAR[0], FAR[1]]})
        self.assertEqual([link for link in latest["links"] if link.get("far")], [
            {"a": NEAR, "b": FAR[0], "mode": "transceive", "far": True},
            {"a": NEAR, "b": FAR[1], "mode": "transceive", "far": True},
        ])
        # What is linked to those isn't drawn: each says how many links it has beyond the map, for a branch of its own.
        self.assertEqual(self.more_counts(latest), {FAR[0]: 1})
        self.assertEqual(next(node for node in latest["nodes"] if node["id"] == FAR[0])["asof"], asked)
        await socket.close()

    async def test_each_far_link_takes_its_mode_from_the_stats_letters(self):
        self.fake.answers = {
            NEAR: stats(NEAR, HUB, FAR[0], FAR[1], FAR[2], FAR[3], modes="TTRCX"),
            FAR[0]: stats(FAR[0], NEAR, modes="T"),
            FAR[1]: stats(FAR[1], NEAR, modes="T"),
        }
        socket = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        await self.crawl(1)
        await self.branch(socket, NEAR)
        await self.crawl(4)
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
        await self.crawl(1)
        await self.branch(socket, NEAR)
        asked = self.now
        await self.crawl(1)
        latest = await self.latest(socket)
        far0 = next(node for node in latest["nodes"] if node["id"] == FAR[0])
        self.assertEqual(far0, {"id": FAR[0], "far": True, "via": NEAR, "asof": asked, "keyed": True})
        self.assertEqual((latest["talkers"], latest["audio"]), ([], []))
        await socket.close()

    async def test_our_own_nodes_are_never_asked_and_far_stats_add_no_link_to_them(self):
        # The outside node's stats say it is linked to a repeater of ours whose own poll says it isn't.
        self.fake.answers = {NEAR: stats(NEAR, HUB, RIDGE, FAR[0]), RIDGE: stats(RIDGE, NEAR), HUB: stats(HUB, NEAR)}
        socket = await self.open_map()
        await self.poll(snap(RIDGE), snap(HUB, conn(NEAR, "IN"), conn(RIDGE, "IN")))
        await self.crawl(1)
        self.assertEqual(self.more_counts(await self.latest(socket)), {NEAR: 1})  # nor do they count as links beyond
        await self.branch(socket, NEAR)
        await self.crawl(3)
        latest = await self.latest(socket)
        self.assertEqual(self.far_nodes(latest), [FAR[0]])
        self.assertNotIn(HUB, self.fake.asked)
        self.assertNotIn(RIDGE, self.fake.asked)
        ours = {node["id"] for node in latest["nodes"] if node.get("ours")}
        self.assertEqual([link for link in latest["links"] if link.get("far") and {link["a"], link["b"]} & ours], [])
        await socket.close()

    async def test_only_what_the_map_draws_leaves_the_server(self):
        self.fake.answers = {NEAR: stats(NEAR, HUB, "1801"), "1801": stats("1801", NEAR)}
        socket = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        await self.crawl(1)
        await self.branch(socket, NEAR)
        await self.crawl(1)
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
        await self.crawl(1)
        await self.branch(socket, NEAR)
        await self.crawl(2)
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
        self.assertEqual(self.far_nodes(await self.branch(socket, NEAR)), [FAR[0]])
        await socket.close()


class FirstLevelTests(FarApp):
    """The first level beyond a node one of our hubs dialed out to (class Linked) is asked about with its branch closed,
    so the map knows who is keyed beyond it (arakasi1/sm-elite#254); it isn't drawn until the branch is open."""

    async def linked(self, answers, *snapshots):
        self.fake.answers = answers
        socket = await self.open_map()
        await self.poll(*snapshots)
        return socket

    def link(self, data, a, b):
        return next(link for link in data["links"] if (link["a"], link["b"]) == (a, b))

    async def test_the_first_level_beyond_a_hub_s_linked_node_is_asked_while_its_branch_is_closed(self):
        socket = await self.linked({NEAR: stats(NEAR, HUB, FAR[0], FAR[1])}, snap(HUB, conn(NEAR, "OUT")))
        await self.crawl(5)
        latest = await self.latest(socket)
        self.assertEqual(self.link(latest, HUB, NEAR)["class"], "linked")
        self.assertEqual(self.fake.asked, [NEAR, FAR[0], FAR[1]])
        # Still not drawn: the branch is closed, with the same count as before.
        self.assertEqual((self.far_nodes(latest), self.more_counts(latest)), ([], {NEAR: 2}))
        await socket.close()

    async def test_beyond_a_station_that_dialed_in_and_further_out_nothing_is_asked_until_a_branch_opens(self):
        socket = await self.linked({
            NEAR: stats(NEAR, HUB, FAR[0], FAR[1]), FAR[0]: stats(FAR[0], NEAR, FAR[2]),
            NEAR2: stats(NEAR2, HUB, FAR[3]),
        }, snap(HUB, conn(NEAR, "OUT"), conn(NEAR2, "IN")))
        await self.crawl(20)
        self.assertEqual(sorted(self.fake.asked), sorted([NEAR, NEAR2, FAR[0], FAR[1]]))
        await self.branch(socket, NEAR2)
        await self.crawl(1)
        self.assertEqual(self.fake.asked[-1], FAR[3])
        await socket.close()

    async def test_a_repeater_s_linked_node_is_asked_about_alone(self):
        # A repeater's own link out stays in its own box (decided for arakasi1/sm-elite#256): the first level is a hub's.
        socket = await self.linked({NEAR: stats(NEAR, RIDGE, FAR[0])}, snap(RIDGE, conn(NEAR, "OUT")))
        await self.crawl(5)
        self.assertEqual(self.link(await self.latest(socket), RIDGE, NEAR)["class"], "linked")
        self.assertEqual(self.fake.asked, [NEAR])
        await socket.close()

    async def test_the_linked_link_names_the_far_node_keyed_beyond_it_which_is_no_talker(self):
        posted = START - 20
        socket = await self.linked({
            NEAR: stats(NEAR, HUB, FAR[0], "1801"), FAR[0]: stats(FAR[0], NEAR), "1801": stats("1801", NEAR, keyed=True, posted=posted),
        }, snap(HUB, conn(NEAR, "OUT"), conn(NEAR2, "IN")))
        await self.crawl(4)
        latest = await self.latest(socket)
        # With its directory description, since the far node itself isn't drawn while the branch is closed.
        self.assertEqual(self.link(latest, HUB, NEAR)["far_talker"],
                         {"id": "1801", "asof": posted, "count": 1, "desc": "N0FAR Far link Far Town"})
        self.assertNotIn("far_talker", self.link(latest, HUB, NEAR2))
        self.assertEqual((self.far_nodes(latest), latest["talkers"], latest["audio"]), ([], [], []))
        await socket.close()

    async def test_with_several_keyed_it_names_the_last_to_key_up_and_counts_them_and_old_flags_are_dropped(self):
        answers = {
            NEAR: stats(NEAR, HUB, *FAR[:3]), FAR[0]: stats(FAR[0], NEAR, keyed=True, posted=START - 5),
            FAR[1]: stats(FAR[1], NEAR),
            FAR[2]: stats(FAR[2], NEAR, keyed=True, posted=START - 600),  # posted ten minutes before it was read
        }
        socket = await self.linked(answers, snap(HUB, conn(NEAR, "OUT")))
        await self.crawl(4)
        talker = self.link(await self.latest(socket), HUB, NEAR)["far_talker"]
        self.assertEqual((talker["id"], talker["count"]), (FAR[0], 1))
        # FAR[1] keys up after FAR[0]. FAR[0]'s stats are posted later this time, but it has been keyed all along.
        self.now = START + 130
        answers[FAR[0]] = stats(FAR[0], NEAR, keyed=True, posted=self.now - 1)
        answers[FAR[1]] = stats(FAR[1], NEAR, keyed=True, posted=self.now - 50)
        await self.crawl(4)
        talker = self.link(await self.latest(socket), HUB, NEAR)["far_talker"]
        self.assertEqual((talker["id"], talker["asof"], talker["count"]), (FAR[1], START + 80, 2))
        await socket.close()

    async def test_it_stays_on_the_link_with_the_branch_open(self):
        socket = await self.linked({NEAR: stats(NEAR, HUB, FAR[0]), FAR[0]: stats(FAR[0], NEAR, keyed=True)},
                                   snap(HUB, conn(NEAR, "OUT")))
        await self.crawl(2)
        latest = await self.branch(socket, NEAR)
        self.assertEqual(self.branches(latest), {NEAR: [FAR[0]]})
        self.assertEqual(self.link(latest, HUB, NEAR)["far_talker"]["id"], FAR[0])
        await socket.close()

    async def test_an_answer_not_read_again_for_five_minutes_names_nobody(self):
        # Nothing could be asked since (here every request fails): a keyed flag that old no longer says who is talking.
        socket = await self.linked({NEAR: stats(NEAR, HUB, FAR[0]), FAR[0]: stats(FAR[0], NEAR, keyed=True)},
                                   snap(HUB, conn(NEAR, "OUT")))
        await self.crawl(2)
        self.assertIn("far_talker", self.link(await self.latest(socket), HUB, NEAR))
        self.fake.status = 500
        with self.assertLogs("smelite", "WARNING"):
            await self.crawl(6, every=netmap_far.FAIL_PAUSE)
        self.assertNotIn("far_talker", self.link(await self.latest(socket), HUB, NEAR))
        await socket.close()


class FarToneTests(FarApp):
    TONES = {FAR[0]: "100.0"}

    async def test_a_far_node_gets_its_tone_from_the_directory_tones(self):
        self.fake.answers = {NEAR: stats(NEAR, HUB, FAR[0], FAR[1])}
        socket = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        await self.crawl(1)
        nodes = {node["id"]: node for node in (await self.branch(socket, NEAR))["nodes"]}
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
        await self.crawl(1)
        await self.branch(socket, NEAR)
        await self.crawl(240, every=0.25)  # a minute, stepping four times a second
        self.assertEqual(len(self.fake.asked), 1 + 20)
        self.assertEqual(self.limiter.turns, 1 + 20)
        await self.crawl(240, every=0.25)
        self.assertEqual(len(self.fake.asked), 1 + 40)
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


class FirstLevelBudgetTests(FarApp):
    """The first level beyond a hub's Linked node (arakasi1/sm-elite#254) is asked within the same budget, limiter,
    cache and 429 pause, after everything drawn, and no more than MAX_FIRST of it."""

    async def test_it_keeps_to_twenty_a_minute_after_an_open_branch_and_to_its_cap(self):
        self.fake.answers = {
            NEAR: stats(NEAR, HUB, *FAR[:40]), NEAR2: stats(NEAR2, HUB, *FAR[50:55]),
            **{node: stats(node, NEAR) for node in FAR[:40]}, **{node: stats(node, NEAR2) for node in FAR[50:55]},
        }
        socket = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "OUT"), conn(NEAR2, "IN")))
        await self.crawl(2)
        await self.branch(socket, NEAR2)
        await self.crawl(240, every=0.25)  # a minute, stepping four times a second
        self.assertEqual(self.fake.asked, [NEAR, NEAR2, *FAR[50:55], *FAR[:15]])
        self.assertEqual(self.limiter.turns, 2 + 20)
        await self.crawl(480, every=0.25)
        self.assertEqual(sorted(set(self.fake.asked) & set(FAR[:40])), FAR[:netmap_far.MAX_FIRST])
        await socket.close()

    async def test_a_429_pauses_it_as_any_other(self):
        self.fake.answers = {NEAR: stats(NEAR, HUB, FAR[0]), FAR[0]: stats(FAR[0], NEAR)}
        socket = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "OUT")))
        await self.crawl(1)
        self.fake.status, self.fake.retry_after = 429, "120"
        with self.assertLogs("smelite", "WARNING"):
            await self.crawl(1, every=0)
        self.assertEqual(self.limiter.backoffs, [120.0])
        self.fake.status = 200
        await self.crawl(119, every=1)
        self.assertEqual(self.fake.asked, [NEAR, FAR[0]])
        await self.crawl(5, every=1)
        # Both are due again by then: the drawn node first.
        self.assertEqual(self.fake.asked, [NEAR, FAR[0], NEAR, FAR[0]])
        await socket.close()

    async def test_the_map_still_stops_at_eighty_nodes(self):
        self.fake.answers = {NEAR: stats(NEAR, HUB, *FAR)}
        socket = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "OUT")))
        await self.crawl(1)
        latest = await self.branch(socket, NEAR)
        self.assertEqual((len(latest["nodes"]), latest["capped"]), (netmap_far.MAX_NODES, True))
        await self.crawl(400)
        # What is drawn, and MAX_FIRST of the rest of the first level: nothing else is ever asked.
        drawn = {node["id"] for node in latest["nodes"]}
        self.assertEqual(len(set(self.fake.asked) - drawn), netmap_far.MAX_FIRST)
        self.assertEqual(len((await self.latest(socket))["nodes"]), netmap_far.MAX_NODES)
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
        self.assertEqual([node for node in latest["nodes"] if set(node) - {"id", "ours", "online", "desc", "app", "timeout"}], [])
        await socket.close()


class NoRolesTests(FarApp):
    """The stock demo's nodes, with no roles: the far rings work the same."""

    STOCK = True

    async def test_the_crawl_works_on_a_site_with_no_roles(self):
        self.fake.answers = {NEAR: stats(NEAR, "1999", FAR[0])}
        socket = await self.open_map()
        await self.poll(snap("1999", conn(NEAR, "IN")))
        await self.crawl(1)
        await self.branch(socket, NEAR)
        await self.crawl(1)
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
        self.assertEqual(self.far_nodes(await self.branch(socket, NEAR)), [FAR[0]])
        await socket.close()


    async def test_a_node_that_posts_no_stats_is_kept_as_none_without_a_warning_or_a_pause(self):
        # A registered node that posts no stats gets a 200 with "stats": null (arakasi1/sm-elite#243): it is asked again
        # only after NO_STATS_SECONDS, as a 404 is, and the crawl carries on with the next node.
        self.fake.answers = {NEAR: {"stats": None, "node": {"name": NEAR, "Status": "Active"}}, NEAR2: stats(NEAR2, HUB)}
        socket = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "IN"), conn(NEAR2, "IN")))
        with self.assertNoLogs("smelite", "WARNING"):
            await self.crawl(2)
        self.assertEqual(self.fake.asked, [NEAR, NEAR2])
        self.assertFalse(self.engine.far.cache[NEAR].found)
        await self.crawl(1, every=netmap_far.NO_STATS_SECONDS - 10)
        self.assertNotIn(NEAR, self.fake.asked[2:])
        await self.crawl(3, every=20)  # NEAR2's two minutes are long over too: one node a step
        self.assertIn(NEAR, self.fake.asked[2:])
        await socket.close()

    async def test_an_answer_with_no_stats_key_is_still_a_failure(self):
        self.fake.answers = {NEAR: {"node": {"name": NEAR}}}
        socket = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        with self.assertLogs("smelite", "WARNING") as logs:
            await self.crawl(1)
        self.assertIn("no usable answer", logs.output[0])
        await socket.close()


class DemoTests(FarApp):
    """Demo mode crawls the hub demo's made-up stats (arakasi1/sm-elite#253), never AllStarLink: the fake stands in
    for the HTTP answers only, so the budget, the shared limiter and the cache work as they do on a live site."""

    DEMO = True

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.engine.directory.rows.update(demo.directory(self.engine.settings.monitored_ids()))  # as start() does

    async def linked(self, *snapshots):
        socket = await self.open_map()
        await self.poll(*snapshots)
        return socket

    async def test_a_linked_node_shows_its_count_and_opens_onto_made_up_far_nodes(self):
        socket = await self.linked(snap("1994", conn("1983", "OUT")))
        await self.crawl(1)
        self.assertEqual(self.more_counts(await self.latest(socket)), {"1983": 1})
        latest = await self.branch(socket, "1983")
        await self.crawl(1)
        latest = await self.latest(socket)
        self.assertEqual(self.branches(latest), {"1983": ["1950"]})
        far = next(node for node in latest["nodes"] if node["id"] == "1950")
        self.assertEqual((far["desc"], far["more"]), ("N0NET Net control hotspot Fairgrounds", 1))
        # Nothing went to AllStarLink (here the local fake host), and each answer took its turn on the shared limiter.
        self.assertEqual((self.fake.asked, self.limiter.turns), ([], 2))
        await socket.close()

    async def test_the_station_on_the_partner_hub_shows_its_count(self):
        socket = await self.linked(snap("1997", conn("1985", "IN")))
        await self.crawl(1)
        self.assertEqual(self.more_counts(await self.latest(socket)), {"1985": 2})
        await socket.close()

    async def test_a_far_talker_is_keyed_now_and_then(self):
        # The net control's hotspot is keyed from 30 s to 110 s of each three-minute visit cycle; START begins one.
        self.now = START + 40
        socket = await self.linked(snap("1994", conn("1983", "OUT")))
        await self.crawl(1)
        await self.branch(socket, "1983")
        await self.crawl(1)
        self.assertEqual(self.keyed(await self.latest(socket)), {"1950"})
        self.now = START + 170  # both answers are over two minutes old, so they are asked again
        await self.crawl(2)
        self.assertEqual(self.keyed(await self.latest(socket)), set())
        await socket.close()

    def keyed(self, data):
        return {node["id"] for node in data["nodes"] if node.get("keyed")}

    async def test_each_answer_is_kept_two_minutes(self):
        # 1983 is Event 1's Linked node, so the first level beyond it (1950) is asked about too (arakasi1/sm-elite#254).
        socket = await self.linked(snap("1994", conn("1983", "OUT")))
        await self.crawl(119, every=1)
        self.assertEqual(self.limiter.turns, 2)
        await self.crawl(2, every=1)
        self.assertEqual(self.limiter.turns, 3)
        await socket.close()

    async def test_the_linked_node_names_its_keyed_net_control_while_its_branch_is_closed(self):
        # The net control's hotspot is keyed from 30 s to 110 s of each three-minute visit cycle; START begins one.
        self.now = START + 40
        socket = await self.linked(snap("1994", conn("1983", "OUT")))
        await self.crawl(2)
        latest = await self.latest(socket)
        link = next(link for link in latest["links"] if (link["a"], link["b"]) == ("1994", "1983"))
        self.assertEqual({key: link["far_talker"][key] for key in ("id", "count", "desc")},
                         {"id": "1950", "count": 1, "desc": "N0NET Net control hotspot Fairgrounds"})
        self.assertEqual((self.far_nodes(latest), self.fake.asked), ([], []))
        # Once its stats no longer say it is keyed, the line goes.
        self.now = START + 170
        await self.crawl(2)
        latest = await self.latest(socket)
        self.assertEqual([link for link in latest["links"] if "far_talker" in link], [])
        await socket.close()


class DemoLocalTests(FarApp):
    DEMO = True
    MODE = "local"

    async def test_a_demo_without_asl_never_crawls(self):
        self.assertIsNone(self.engine.far)


class StockDemoTests(FarApp):
    DEMO = True
    STOCK = True

    async def test_the_stock_demo_never_crawls_even_with_asl(self):
        self.assertIsNone(self.engine.far)


class BranchTests(FarApp):
    """A "+N" opens a branch and a second click closes it."""

    async def linked(self, answers, *near):
        """A page with the map open, these nodes linked to the hub and their stats read."""
        self.fake.answers = answers
        socket = await self.open_map()
        await self.poll(snap(HUB, *(conn(node, "IN") for node in near)))
        await self.crawl(len(near))
        return socket

    async def chain(self, length):
        """As ``linked``, with one node linked to the hub, a far one linked to that, and so on; all but the last open."""
        nodes = [NEAR, *FAR[:length]]
        ends = [HUB, *nodes, FAR[length]]
        answers = {node: stats(node, ends[at], ends[at + 2]) for at, node in enumerate(nodes)}
        socket = await self.linked(answers, NEAR)
        for node in nodes[:-1]:
            await self.branch(socket, node)
            await self.crawl(1)
        return socket, nodes

    async def test_closing_a_branch_puts_its_count_back(self):
        socket = await self.linked({NEAR: stats(NEAR, HUB, FAR[0], FAR[1])}, NEAR)
        self.assertEqual(self.more_counts(await self.branch(socket, NEAR)), {})
        latest = await self.branch(socket, NEAR, open_=False)
        self.assertEqual((self.far_nodes(latest), self.more_counts(latest)), ([], {NEAR: 2}))
        self.assertEqual([link for link in latest["links"] if link.get("far")], [])
        await socket.close()

    async def test_a_click_says_open_or_close_so_two_pages_clicking_at_once_agree(self):
        socket = await self.linked({NEAR: stats(NEAR, HUB, FAR[0])}, NEAR)
        for _ in range(2):
            self.assertEqual(self.branches(await self.branch(socket, NEAR)), {NEAR: [FAR[0]]})
        for _ in range(2):
            self.assertEqual(self.branches(await self.branch(socket, NEAR, open_=False)), {})
        # A page from before the map could close a branch sends no "open": it meant to open one.
        self.now += netmap_far.MORE_GAP
        await socket.send_json({"action": "netmap-more", "node": NEAR})
        self.assertEqual(self.branches(await self.latest(socket)), {NEAR: [FAR[0]]})
        await socket.close()

    async def test_closing_a_branch_closes_the_ones_opened_inside_it(self):
        socket, nodes = await self.chain(2)
        self.assertEqual(self.branches(await self.latest(socket)), {NEAR: [FAR[0]], FAR[0]: [FAR[1]]})
        self.assertEqual(self.branches(await self.branch(socket, NEAR, open_=False)), {})
        # Opened again it starts with its own nodes only, and the closed ones take none of the eight places.
        self.assertEqual(self.branches(await self.branch(socket, NEAR)), {NEAR: [FAR[0]]})
        self.assertEqual(self.engine.far.expanded, [NEAR])
        await socket.close()

    async def test_a_far_node_in_two_open_branches_is_drawn_once_where_it_was_first(self):
        answers = {NEAR: stats(NEAR, HUB, FAR[0], FAR[1]), NEAR2: stats(NEAR2, HUB, FAR[1], FAR[2])}
        socket = await self.linked(answers, NEAR, NEAR2)
        self.assertEqual(self.more_counts(await self.latest(socket)), {NEAR: 2, NEAR2: 2})
        latest = await self.branch(socket, NEAR2)
        self.assertEqual(self.branches(latest), {NEAR2: [FAR[1], FAR[2]]})
        self.assertEqual(self.more_counts(latest), {NEAR: 1})
        # The branch opened first keeps it; the link between them is still in the message, for the details.
        latest = await self.branch(socket, NEAR)
        self.assertEqual(self.branches(latest), {NEAR2: [FAR[1], FAR[2]], NEAR: [FAR[0]]})
        self.assertIn({"a": NEAR, "b": FAR[1], "mode": "transceive", "far": True}, latest["links"])
        latest = await self.branch(socket, NEAR2, open_=False)
        self.assertEqual(self.branches(latest), {NEAR: [FAR[0], FAR[1]]})
        await socket.close()

    async def test_a_ninth_branch_closes_the_oldest_one_it_is_not_inside(self):
        # NEAR2's branch is the second oldest; the rest are NEAR's and six more, each opened inside the last.
        chain = [NEAR, *FAR[:8]]
        ends = [HUB, *chain, FAR[8]]
        answers = {node: stats(node, ends[at], ends[at + 2]) for at, node in enumerate(chain)}
        socket = await self.linked({**answers, NEAR2: stats(NEAR2, HUB, FAR[50])}, NEAR, NEAR2)
        await self.branch(socket, NEAR, NEAR2)
        for node in chain[1:7]:
            await self.crawl(2)
            await self.branch(socket, node)
        await self.crawl(2)
        self.assertEqual(self.engine.far.expanded, [NEAR, NEAR2, *chain[1:7]])
        # Closing NEAR's, the oldest, would take the node just clicked off the map with it.
        latest = await self.branch(socket, chain[7])
        self.assertEqual(self.branches(latest), {node: [inner] for node, inner in zip(chain, chain[1:])})
        # Inside all eight, a node offers no branch: there is none it could close to make room.
        await self.crawl(2)
        self.assertEqual(self.more_counts(await self.latest(socket)), {NEAR2: 1})
        await socket.close()


class SharedTests(FarApp):
    async def visitor(self):
        """A socket from someone who isn't logged in, under public = limited."""
        self.engine.settings.public = "limited"
        return await self.open_map()

    async def test_every_page_shares_one_cache_and_the_open_branches(self):
        self.fake.answers = {NEAR: stats(NEAR, HUB, FAR[0]), FAR[0]: stats(FAR[0], NEAR)}
        first = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        await self.crawl(1)
        await self.branch(first, NEAR)
        await self.crawl(1)
        second = await self.visitor()
        await self.crawl(20)
        self.assertEqual(self.fake.asked, [NEAR, FAR[0]])
        self.assertEqual(self.far_nodes(await self.latest(second)), [FAR[0]])
        # One page's click closes it for the other.
        await self.branch(second, NEAR, open_=False)
        self.assertEqual(self.far_nodes(await self.latest(first)), [])
        for socket in (first, second):
            await socket.close()

    async def test_a_plus_n_click_draws_that_branch_and_its_nodes_are_asked_in_turn(self):
        self.fake.answers = {
            NEAR: stats(NEAR, HUB, FAR[0]), FAR[0]: stats(FAR[0], NEAR, FAR[1]), FAR[1]: stats(FAR[1], FAR[0], FAR[2]),
        }
        socket = await self.visitor()
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        await self.crawl(1)
        await self.branch(socket, NEAR)
        await self.crawl(1)
        latest = await self.branch(socket, FAR[0])
        self.assertEqual(self.branches(latest), {NEAR: [FAR[0]], FAR[0]: [FAR[1]]})
        self.assertEqual(self.more_counts(latest), {})
        await self.crawl(1)
        self.assertEqual(self.fake.asked, [NEAR, FAR[0], FAR[1]])
        self.assertEqual(self.more_counts(await self.latest(socket)), {FAR[1]: 1})
        await socket.close()

    async def test_a_visitor_clicking_everything_spends_no_more_than_the_budget(self):
        near = [str(node) for node in range(1960, 1980)]
        self.fake.answers = {node: stats(node, HUB, *(str(int(node) - 100 - 20 * i) for i in range(3))) for node in near}
        socket = await self.visitor()
        await self.poll(snap(HUB, *(conn(node, "IN") for node in near)))
        await self.crawl(20)
        latest = await self.branch(socket, *near, "1999", HUB, "nonsense")
        # Eight branches at most, for everyone: one more closes the oldest, so no one can hold them all.
        self.assertEqual(list(self.branches(latest)), near[-netmap_far.MAX_EXPANDED:])
        asked = len(self.fake.asked)
        await self.crawl(240, every=0.25)
        self.assertEqual(len(self.fake.asked) - asked, 20)
        await socket.close()

    async def test_the_branches_close_when_the_last_page_closes_the_map(self):
        self.fake.answers = {NEAR: stats(NEAR, HUB, FAR[0], FAR[1])}
        first = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        await self.crawl(1)
        await self.branch(first, NEAR)
        second = await self.open_map()
        await first.send_json({"action": "netmap", "open": False})
        await self.messages(first)
        # One page still has it open, so the branch stays, for a page that opens the map now too.
        self.assertEqual(self.branches(await self.latest(await self.open_map(first))), {NEAR: [FAR[0], FAR[1]]})
        for socket in (first, second):
            await socket.send_json({"action": "netmap", "open": False})
            await self.messages(socket)
        latest = await self.latest(await self.open_map(first))
        self.assertEqual((self.far_nodes(latest), self.more_counts(latest)), ([], {NEAR: 2}))
        for socket in (first, second):
            await socket.close()

    async def test_each_page_s_plus_n_clicks_count_one_a_second(self):
        # Each click redraws the map for every page, so a page sending them as fast as it can is held back.
        near = ["1970", "1971", "1972"]
        self.fake.answers = {node: stats(node, HUB, str(int(node) - 100)) for node in near}
        first = await self.visitor()
        await self.poll(snap(HUB, *(conn(node, "IN") for node in near)))
        await self.crawl(3)
        for node in near[:2]:
            await first.send_json({"action": "netmap-more", "node": node})
        await self.messages(first)
        self.assertEqual(self.engine.far.expanded, near[:1])
        second = await self.visitor()  # another page's click isn't held back by the first page's
        await second.send_json({"action": "netmap-more", "node": near[1]})
        await self.messages(second)
        self.assertEqual(self.engine.far.expanded, near[:2])
        self.now += netmap_far.MORE_GAP
        await first.send_json({"action": "netmap-more", "node": near[2]})
        await self.messages(first)
        self.assertEqual(self.engine.far.expanded, near)
        for socket in (first, second):
            await socket.close()

    async def test_the_map_stops_at_eighty_nodes_and_says_so(self):
        self.fake.answers = {NEAR: stats(NEAR, HUB, *FAR)}
        socket = await self.open_map()
        await self.poll(snap(HUB, conn(NEAR, "IN")))
        await self.crawl(1)
        self.assertNotIn("capped", await self.latest(socket))
        latest = await self.branch(socket, NEAR)
        self.assertEqual(len(latest["nodes"]), netmap_far.MAX_NODES)
        self.assertIs(latest["capped"], True)
        self.assertEqual(self.more_counts(latest), {NEAR: len(FAR) - len(self.far_nodes(latest))})
        await self.crawl(200)
        drawn = {node["id"] for node in latest["nodes"]}
        self.assertTrue(set(self.fake.asked) <= drawn)
        # The branch that filled the map still closes, which makes room again.
        latest = await self.branch(socket, NEAR, open_=False)
        self.assertEqual((self.far_nodes(latest), latest.get("capped")), ([], None))
        await socket.close()

    async def test_a_map_full_of_linked_nodes_says_so_before_anyone_clicks(self):
        near = [str(node) for node in range(1900, 1975)]
        self.fake.answers = {near[0]: stats(near[0], HUB, FAR[0])}
        socket = await self.open_map()
        await self.poll(snap(HUB, *(conn(node, "IN") for node in near)))
        self.assertNotIn("capped", await self.latest(socket))  # nothing beyond it is known yet
        await self.crawl(1)
        latest = await self.latest(socket)
        self.assertEqual((self.more_counts(latest), latest.get("capped")), ({near[0]: 1}, True))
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
