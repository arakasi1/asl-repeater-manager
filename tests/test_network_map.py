"""The network map (fork feature, arakasi1/sm-elite#99), through the HTTP app.

``[site] network_map`` (``no``, ``local`` or ``asl``; default ``no``) turns on
a map of our nodes and their links. Its near layer is built on the
server from the snapshots the engine already polls and sent as ``netmap``
messages to pages that open it. What someone who isn't logged in gets under
``public = limited`` is in test_public_limited.py.
"""

import re
import tempfile
import time
import unittest
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase

from smelite import demo, netmap
from smelite.astdb import NodeDirectory
from smelite.auth import AuthStore
from smelite.config import NodeConfig, load_settings
from smelite.history import HistoryStore
from smelite.monitor import Engine
from smelite.server import bootstrap, forwarded, guard, headers, websocket

REPO = Path(__file__).resolve().parents[1]
HUB_DEMO = REPO / "config" / "hub-demo" / "smelite.ini"
STOCK = REPO / "config" / "smelite.ini"


class NetworkMapSettingTests(unittest.TestCase):
    def load(self, site):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "smelite.ini"
            path.write_text(f"[site]\n{site}", encoding="utf-8")
            return load_settings(path).network_map

    def test_off_unless_set_and_unknown_values_fall_back_to_off(self):
        self.assertEqual(self.load("title = Demo\n"), "no")
        self.assertEqual(self.load("network_map = Local\n"), "local")
        self.assertEqual(self.load("network_map = asl\n"), "asl")
        self.assertEqual(self.load("network_map = no\n"), "no")
        with self.assertLogs("smelite", "WARNING"):
            self.assertEqual(self.load("network_map = everything\n"), "no")



class MapApp(AioHTTPTestCase):
    """The hub demo's nodes on a real (not demo) engine with the map set to MODE, fed fake polls."""

    MODE = "local"
    CONFIG = HUB_DEMO

    def settings(self):
        settings = load_settings(self.CONFIG)
        settings.network_map = self.MODE
        # The hub demo's time-outs suit its script; TimeoutTests sets its own.
        for node in settings.nodes:
            for info in (node.network, *node.extra_info.values()):
                info.timeout = None
        return settings

    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        data = Path(self.tmp.name)
        settings = self.settings()
        settings.demo = False
        settings.data_dir = data
        settings.history_enabled = False
        settings.sessions_enabled = False
        self.auth = AuthStore(data / "smelite.db")
        self.engine = Engine(settings, auth=self.auth, directory=NodeDirectory(data / "astdb.txt", data / "private.txt", "", 15))
        self.polls = {}

        async def poll_node(node):
            return self.polls.get(node) or snap(node)

        self.engine._poll_node = poll_node
        app = web.Application(middlewares=[forwarded, headers, guard])
        app["engine"] = self.engine
        app.router.add_get("/api/bootstrap", bootstrap)
        app.router.add_get("/ws", websocket)
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.auth.close()
        self.tmp.cleanup()

    async def get(self, path):
        response = await self.client.get(path)
        return await response.json()

    async def poll(self, *snapshots):
        """The engine polls these snapshots, in order, as it would on a live site."""
        for snapshot in snapshots:
            self.polls[snapshot["node"]] = snapshot
            await self.engine._poll_group([snapshot["node"]], self.engine.hub.wanted())

    async def open_map(self, socket, open_=True):
        """Open (or close) the map, once the server has acted on it: the maps it sent on opening."""
        await socket.send_json({"action": "netmap", "open": open_})
        return await self.maps(socket)

    async def messages(self, socket):
        """Every message the socket has been sent so far, read up to a ping's pong."""
        await socket.send_json({"action": "ping"})
        found = []
        while True:
            message = await socket.receive_json(timeout=5)
            if message["type"] == "pong":
                return found
            found.append(message)

    async def maps(self, socket):
        return [message["data"] for message in await self.messages(socket) if message["type"] == "netmap"]


class StartupDataTests(MapApp):
    async def test_the_startup_data_names_the_map_setting(self):
        self.assertEqual((await self.get("/api/bootstrap"))["network_map"], "local")
        self.engine.settings.network_map = "asl"
        self.assertEqual((await self.get("/api/bootstrap"))["network_map"], "asl")


class MapOffTests(MapApp):
    MODE = "no"

    async def test_no_map_key_in_the_startup_data(self):
        self.assertNotIn("network_map", await self.get("/api/bootstrap"))

    async def test_opening_the_map_sends_nothing_and_polls_nothing_more(self):
        socket = await self.client.ws_connect("/ws")
        self.assertEqual(await self.open_map(socket), [])
        await self.poll(snap(HUB, conn(OUTSIDE, "IN", ptt=True)))
        self.assertEqual(await self.maps(socket), [])
        self.assertEqual(self.engine._polled(set()), set())
        await socket.close()


class PollingTests(MapApp):
    async def test_every_node_is_polled_while_a_page_has_the_map_open(self):
        self.assertEqual(self.engine._polled(set()), set())
        socket = await self.client.ws_connect("/ws")
        await self.open_map(socket)
        self.assertEqual(self.engine._polled(set()), set(OURS))
        await self.open_map(socket, False)
        self.assertEqual(self.engine._polled(set()), set())
        await socket.close()


class HiddenTabTests(MapApp):
    """The page says the map is closed while its tab is hidden (arakasi1/sm-elite#117), so it stops counting."""

    async def test_a_page_whose_tab_hides_stops_counting_and_gets_the_map_again_when_shown(self):
        front = await self.client.ws_connect("/ws")
        back = await self.client.ws_connect("/ws")
        await self.open_map(front)
        await self.open_map(back)
        self.assertEqual(len(self.engine.hub.map_viewers), 2)
        # One tab goes to the background: it says closed, and only the other still gets the changes.
        await self.open_map(back, False)
        self.assertEqual(len(self.engine.hub.map_viewers), 1)
        await self.poll(snap(HUB, conn(RIDGE, "IN")))
        self.assertEqual(len(await self.maps(front)), 1)
        self.assertEqual(await self.maps(back), [])
        # The last one hides too: nobody is looking, so nothing is polled for the map.
        await self.open_map(front, False)
        self.assertEqual(self.engine.hub.map_viewers, set())
        self.assertEqual(self.engine._polled(set()), set())
        # Back in front: it counts again and gets the map as it is now, at once.
        shown = await self.open_map(back)
        self.assertEqual(len(self.engine.hub.map_viewers), 1)
        self.assertEqual([[link["b"] for link in item["links"]] for item in shown], [[RIDGE]])
        self.assertEqual(self.engine._polled(set()), set(OURS))
        await front.close()
        await back.close()


class NoRolesTests(MapApp):
    """The stock demo's nodes, with no roles: the map works the same, with no labels or roles to add."""

    CONFIG = STOCK

    def settings(self):
        return stock_nodes(super().settings())

    async def test_the_map_lists_the_stock_nodes(self):
        self.assertEqual((await self.get("/api/bootstrap"))["network_map"], "local")
        socket = await self.client.ws_connect("/ws")
        await self.open_map(socket)
        await self.poll(snap("1999", conn("1998", "OUT")), snap("1998", conn("1999", "IN")))
        latest = (await self.maps(socket))[-1]
        self.assertEqual(latest["nodes"], [{"id": node, "ours": True, "online": True, "desc": f"Node {node}"}
                                           for node in ("1998", "1999")])
        self.assertEqual(latest["links"], [{"a": "1998", "b": "1999", "mode": "transceive", "dialer": "1999"}])
        await socket.close()

    async def test_a_talker_crossing_two_nodes_has_no_path(self):
        # The path is for the phone's banner on maps with hubs (arakasi1/sm-elite#260): a site with no roles gets none.
        socket = await self.client.ws_connect("/ws")
        await self.open_map(socket)
        await self.poll(snap("1999", conn("1981", "IN", ptt=True), conn("1998", "OUT")),
                        snap("1998", conn("1999", "IN", ptt=True)))
        latest = (await self.maps(socket))[-1]
        self.assertEqual([talker["node"] for talker in latest["talkers"]], ["1981"])
        self.assertNotIn("path", latest["talkers"][0])
        await socket.close()


class NoRolesMapOffTests(MapApp):
    """A stock site with the setting off: the startup data and the socket are as before."""

    MODE = "no"
    CONFIG = STOCK

    def settings(self):
        return stock_nodes(super().settings())

    async def test_no_map_in_the_startup_data_or_on_the_socket(self):
        startup = await self.get("/api/bootstrap")
        self.assertNotIn("network_map", startup)
        socket = await self.client.ws_connect("/ws")
        await socket.send_json({"action": "subscribe", "nodes": ["1998"]})
        self.assertEqual(await self.open_map(socket), [])
        await self.poll(snap("1998", conn("1999", "IN")))
        self.assertEqual({message["type"] for message in await self.messages(socket)}, {"snapshot"})
        await socket.close()


# The hub demo's made-up nodes: the hub, two of its repeaters, an outside station, an app user and a listening post.
HUB, EVENT, RIDGE, MESA = "1993", "1994", "1990", "1991"
PARTNER_HUB = "1997"
OUTSIDE, APP, LISTENER, VISITOR = "1981", "N0APP", "1982", "1984"
STATION, PARTNER = "1985", "1996"  # the station on the partner hub, and the partner repeater
OURS = ["1993", "1994", "1995", "1997", "1988", "1990", "1991", "1992", "1996"]  # in nodes.ini's order


class NearLayerTests(MapApp):
    async def test_an_open_map_gets_our_nodes_their_links_and_app_users(self):
        socket = await self.client.ws_connect("/ws")
        await self.open_map(socket)
        await self.poll(
            snap(HUB, conn(RIDGE, "IN"), conn(OUTSIDE, "IN"), conn(APP, "IN"), conn(LISTENER, "IN", mode="Monitor"),
                 conn(MESA, "OUT", state="CONNECTING", mode="Connecting")),
            snap(RIDGE, conn(HUB, "OUT")),
        )
        latest = (await self.maps(socket))[-1]
        self.assertEqual(latest["nodes"], [
            *({"id": node, "ours": True, "online": node in (HUB, RIDGE),
               **({"desc": f"Node {node}"} if node in (HUB, RIDGE) else {})} for node in OURS),
            {"id": OUTSIDE, "desc": f"Station {OUTSIDE}"},
            {"id": LISTENER, "desc": f"Station {LISTENER}"},
            {"id": APP, "desc": f"Station {APP}", "app": True},
        ])
        self.assertEqual(latest["links"], [
            # Classes as the hub table shows them (no allowlists read here, so the outside links are visitors).
            {"a": HUB, "b": RIDGE, "mode": "transceive", "class": "club"},
            {"a": HUB, "b": MESA, "mode": "connecting"},
            {"a": HUB, "b": OUTSIDE, "mode": "transceive", "class": "visitor"},
            # The listening post dialed the hub in monitor mode: it listens, the hub doesn't hear it.
            {"a": HUB, "b": LISTENER, "mode": "monitor", "listener": LISTENER, "class": "visitor"},
            {"a": HUB, "b": APP, "mode": "transceive", "class": "visitor"},
        ])
        self.assertEqual((latest["talkers"], latest["audio"]), ([], []))
        await socket.close()

    async def test_without_asl_a_hub_s_linked_link_names_no_far_talker_and_nothing_is_asked(self):
        # Who is keyed beyond a node a hub dialed out to comes only from AllStarLink's stats (arakasi1/sm-elite#254).
        socket = await self.client.ws_connect("/ws")
        await self.open_map(socket)
        await self.poll(snap(HUB, conn(OUTSIDE, "OUT")))
        latest = (await self.maps(socket))[-1]
        self.assertEqual(latest["links"], [{"a": HUB, "b": OUTSIDE, "mode": "transceive", "class": "linked"}])
        self.assertIsNone(self.engine.far)
        await socket.close()

    async def test_sent_on_change_only_so_timers_and_row_order_send_nothing(self):
        socket = await self.client.ws_connect("/ws")
        await self.poll(snap(HUB, conn(RIDGE, "IN"), conn(OUTSIDE, "IN")))
        self.assertEqual(len(await self.open_map(socket)), 1)  # the map as it is, on opening
        later = conn(OUTSIDE, "IN")
        later["elapsed"], later["since_unkey"] = "00:10:05", 4
        await self.poll(snap(HUB, later, conn(RIDGE, "IN")))
        self.assertEqual(await self.maps(socket), [])
        await self.poll(snap(HUB, conn(RIDGE, "IN")))
        maps = await self.maps(socket)
        self.assertEqual([[link["b"] for link in item["links"]] for item in maps], [[RIDGE]])
        # Closed, it gets no more.
        await self.open_map(socket, False)
        await self.poll(snap(HUB))
        self.assertEqual(await self.maps(socket), [])
        await socket.close()

    async def test_when_a_station_was_last_heard_is_sent_once_per_key_up(self):
        socket = await self.client.ws_connect("/ws")
        await self.open_map(socket)
        found = []
        for now, since in ((5000.2, 60), (5001.1, 60), (5002.0, 61), (5003.4, 63), (5090.7, 2)):
            self.engine.clock = lambda now=now: now
            await self.poll(snap(HUB, talked(OUTSIDE, since)))
            await self.poll(snap(RIDGE))
            found += [node["heard"] for item in await self.maps(socket) for node in item["nodes"] if "heard" in node]
        # The first poll of the hub and of the repeater are changes too, then only the key-up is.
        self.assertEqual(found, [4940, 4940, 5089])
        await socket.close()

    async def latest(self, *snapshots):
        self.engine.clock = lambda: 5000.0  # a link that is keyed has been for a second (``conn``)
        socket = await self.client.ws_connect("/ws")
        await self.open_map(socket)
        await self.poll(*snapshots)
        maps = await self.maps(socket)
        await socket.close()
        return maps[-1]

    async def test_a_repeater_keyed_on_its_receiver_is_the_talker_and_its_audio_goes_out_through_the_hub(self):
        latest = await self.latest(
            snap(RIDGE, conn(HUB, "OUT"), rx=True),
            snap(MESA, conn(HUB, "OUT", ptt=True)),
            snap(HUB, conn(RIDGE, "IN", ptt=True), conn(MESA, "IN"), conn(OUTSIDE, "IN"), conn(APP, "IN"),
                 conn(LISTENER, "IN", mode="Monitor"), conn(VISITOR, "OUT", mode="Monitor")),
        )
        self.assertEqual(latest["talkers"], [{"node": RIDGE, "kind": "rf", "since": 5000}])
        # Out to everything linked to the hub, except the net the hub only listens to.
        self.assertEqual(latest["audio"], [[RIDGE, HUB], [HUB, MESA], [HUB, OUTSIDE], [HUB, LISTENER], [HUB, APP]])

    async def test_an_outside_talker_is_heard_through_the_hub_but_not_where_our_node_says_it_is_not(self):
        latest = await self.latest(
            snap(RIDGE, conn(HUB, "OUT", ptt=True)),
            snap(MESA, conn(HUB, "OUT")),  # its own poll hasn't caught up: no audio drawn to it
            snap(HUB, conn(RIDGE, "IN"), conn(MESA, "IN"), conn(OUTSIDE, "IN", ptt=True), conn(APP, "IN"),
                 conn(LISTENER, "IN", mode="Monitor")),
        )
        self.assertEqual(latest["talkers"], [{"node": OUTSIDE, "kind": "link", "since": 4999}])
        self.assertEqual(latest["audio"], [[HUB, RIDGE], [OUTSIDE, HUB], [HUB, LISTENER], [HUB, APP]])

    async def test_one_of_ours_heard_keyed_with_nothing_behind_it_yet_is_the_talker(self):
        latest = await self.latest(snap(RIDGE, conn(HUB, "OUT")), snap(HUB, conn(RIDGE, "IN", ptt=True)))
        self.assertEqual((latest["talkers"], latest["audio"]), ([{"node": RIDGE, "kind": "link", "since": 4999}], [[RIDGE, HUB]]))

    async def test_a_monitor_link_between_two_of_ours_keeps_its_arrow_whichever_side_says_so(self):
        # The repeater dialed the hub in monitor mode; only the repeater's row says so.
        latest = await self.latest(snap(HUB, conn(RIDGE, "IN")), snap(RIDGE, conn(HUB, "OUT", mode="Monitor")))
        self.assertEqual([{key: link[key] for key in ("a", "b", "mode", "listener")} for link in latest["links"]],
                         [{"a": HUB, "b": RIDGE, "mode": "monitor", "listener": RIDGE}])

    async def dialer(self, *snapshots):
        """Who dialed the link between the club hub and the partner's hub, by a map opened after these polls."""
        await self.poll(*snapshots)
        socket = await self.client.ws_connect("/ws")
        (opened,) = await self.open_map(socket)
        await socket.close()
        links = [link for link in opened["links"] if {link["a"], link["b"]} == {HUB, PARTNER_HUB}]
        self.assertEqual(len(links), 1)
        return links[0].get("dialer")

    async def test_a_join_of_two_hubs_names_the_one_that_dialed_whichever_end_reports_it(self):
        dialed, answered = snap(PARTNER_HUB, conn(HUB, "OUT")), snap(HUB, conn(PARTNER_HUB, "IN"))
        self.assertEqual(await self.dialer(answered, dialed), PARTNER_HUB)
        self.assertEqual(await self.dialer(dialed, answered), PARTNER_HUB)
        self.assertEqual(await self.dialer(answered, snap(PARTNER_HUB, online=False)), PARTNER_HUB)
        self.assertEqual(await self.dialer(snap(HUB, online=False), dialed), PARTNER_HUB)

    async def test_a_join_still_connecting_names_its_dialer_too(self):
        dialing = snap(PARTNER_HUB, conn(HUB, "OUT", state="CONNECTING", mode="Connecting"))
        self.assertEqual(await self.dialer(dialing), PARTNER_HUB)

    async def test_a_join_whose_dialer_is_not_known_names_none(self):
        self.assertIsNone(await self.dialer(snap(HUB, conn(PARTNER_HUB, "")), snap(PARTNER_HUB, conn(HUB, ""))))
        # One end's row fills in for the other's, and two that disagree settle nothing.
        self.assertEqual(await self.dialer(snap(HUB, conn(PARTNER_HUB, "")), snap(PARTNER_HUB, conn(HUB, "OUT"))), PARTNER_HUB)
        self.assertIsNone(await self.dialer(snap(HUB, conn(PARTNER_HUB, "OUT")), snap(PARTNER_HUB, conn(HUB, "OUT"))))

    async def test_a_page_that_has_not_opened_the_map_gets_none(self):
        socket = await self.client.ws_connect("/ws")
        await socket.send_json({"action": "subscribe", "nodes": [HUB]})
        await self.poll(snap(HUB, conn(OUTSIDE, "IN")))
        self.assertEqual(await self.maps(socket), [])
        await socket.close()


class TalkerPathTests(MapApp):
    """``path`` on a talker (arakasi1/sm-elite#260): the nodes of ours its audio crosses on its way in, for the phone's
    banner. Sent only where it crosses two or more: on one hub's map, the one it is heard on goes without saying."""

    async def paths(self, *snapshots):
        """Each talker's path, by its node, on the map these polls give; None for a talker with none."""
        self.engine.clock = lambda: 5000.0
        socket = await self.client.ws_connect("/ws")
        await self.open_map(socket)
        await self.poll(*snapshots)
        maps = await self.maps(socket)
        await socket.close()
        return {talker["node"]: talker.get("path") for talker in maps[-1]["talkers"]}

    async def test_a_station_on_the_partner_hub_comes_in_through_it_and_the_hub_it_has_joined(self):
        found = await self.paths(
            snap(PARTNER_HUB, conn(STATION, "IN", ptt=True), conn(HUB, "OUT")),
            snap(HUB, conn(PARTNER_HUB, "IN", ptt=True), conn(RIDGE, "IN"), conn(OUTSIDE, "IN")),
            snap(RIDGE, conn(HUB, "OUT", ptt=True)),
        )
        self.assertEqual(found, {STATION: [[PARTNER_HUB], [HUB]]})

    async def test_a_repeater_s_audio_goes_through_its_hub_to_the_joined_one_and_not_to_the_other_repeaters(self):
        rf = (snap(RIDGE, conn(HUB, "OUT"), rx=True), snap(MESA, conn(HUB, "OUT", ptt=True)))
        alone = snap(HUB, conn(RIDGE, "IN", ptt=True), conn(MESA, "IN"), conn(OUTSIDE, "IN"))
        self.assertEqual(await self.paths(*rf, alone), {RIDGE: None})
        joined = snap(HUB, conn(RIDGE, "IN", ptt=True), conn(MESA, "IN"), conn(PARTNER_HUB, "OUT"))
        found = await self.paths(*rf, joined, snap(PARTNER_HUB, conn(HUB, "IN", ptt=True), conn(PARTNER, "IN")))
        self.assertEqual(found, {RIDGE: [[HUB], [PARTNER_HUB]]})

    async def test_a_station_on_a_repeater_s_own_link_comes_in_through_the_repeater_and_its_hub(self):
        found = await self.paths(
            snap(MESA, conn(OUTSIDE, "OUT", ptt=True), conn(HUB, "OUT")),
            snap(HUB, conn(MESA, "IN", ptt=True), conn(RIDGE, "IN")),
        )
        self.assertEqual(found, {OUTSIDE: [[MESA], [HUB]]})

    async def test_from_a_hub_joined_to_two_others_both_are_one_step_on(self):
        found = await self.paths(
            snap(HUB, conn(OUTSIDE, "IN", ptt=True), conn(PARTNER_HUB, "OUT"), conn(EVENT, "OUT")),
            snap(PARTNER_HUB, conn(HUB, "IN", ptt=True)),
            snap(EVENT, conn(HUB, "IN", ptt=True)),
        )
        self.assertEqual(found, {OUTSIDE: [[HUB], [EVENT, PARTNER_HUB]]})

    async def test_two_talkers_each_have_their_own_way_in(self):
        found = await self.paths(
            snap(PARTNER_HUB, conn(STATION, "IN", ptt=True), conn(HUB, "OUT", ptt=True)),
            snap(HUB, conn(PARTNER_HUB, "IN", ptt=True), conn(OUTSIDE, "IN", ptt=True)),
        )
        self.assertEqual(found, {STATION: [[PARTNER_HUB], [HUB]], OUTSIDE: [[HUB], [PARTNER_HUB]]})


class HeardTests(unittest.TestCase):
    """``heard``: when each outside node and app user last keyed up (arakasi1/sm-elite#162), from its link's key timer.

    app_rpt counts that timer in whole seconds, so the clock minus the timer wobbles by a second or so between polls of
    the same key-up.
    """

    def setUp(self):
        self.settings = load_settings(HUB_DEMO)
        self.snapshots, self.polled, self.sent = {}, {}, None

    def poll(self, now, *snapshots):
        """The map after these snapshots arrived at ``now``, given the one before it."""
        for snapshot in snapshots:
            self.snapshots[snapshot["node"]] = snapshot
            self.polled[snapshot["node"]] = now
        self.sent = netmap.build(self.settings, self.snapshots, self.polled, self.sent)
        return self.sent

    def heard(self):
        return {node["id"]: node["heard"] for node in self.sent["nodes"] if "heard" in node}

    def test_the_last_key_up_of_each_outside_node_and_app_user_and_none_for_one_never_heard_or_ours(self):
        self.poll(5000.0, snap(HUB, talked(RIDGE, 12), talked(OUTSIDE, 40), talked(APP, 900), conn(LISTENER, "IN")))
        self.assertEqual(self.heard(), {OUTSIDE: 4960, APP: 4100})

    def test_one_key_up_keeps_its_second_through_the_polls_so_the_map_is_sent_once_per_change(self):
        # The station keys up at 995.2 and unkeys at 1001.7. The timers are app_rpt's: whole seconds of its clock, read
        # up to a second before the reply is here.
        keyed = [self.poll(now, snap(HUB, talked(OUTSIDE, since, ptt=True)))
                 for now, since in ((995.9, 0), (996.3, 1), (997.1, 1), (1000.95, 5), (1001.35, 6))]
        for later in keyed[1:]:
            self.assertEqual(later, keyed[0])
        quiet = [self.poll(now, snap(HUB, talked(OUTSIDE, since)))
                 for now, since in ((1002.03, 6), (1002.9, 8), (1003.4, 7), (1063.6, 67), (4600.2, 3605))]
        self.assertEqual(quiet[0], {**keyed[0], "talkers": [], "audio": []})
        for later in quiet[1:]:
            self.assertEqual(later, quiet[0])
        # Its next key-up is a change.
        self.poll(4610.4, snap(HUB, talked(OUTSIDE, 3)))
        self.assertEqual(self.heard(), {OUTSIDE: 4607})

    def test_a_station_on_two_of_our_hubs_goes_by_the_one_that_heard_it_last(self):
        first = self.poll(2000.0, snap(HUB, talked(OUTSIDE, 30)), snap(EVENT, talked(OUTSIDE, 500)))
        self.assertEqual(self.heard(), {OUTSIDE: 1970})
        # The hubs are read in turn, and each counts on its own clock.
        for now, event in ((2000.6, talked(OUTSIDE, 501)), (2001.9, talked(OUTSIDE, 501))):
            self.assertEqual(self.poll(now, snap(EVENT, event)), first)
            self.assertEqual(self.poll(now + 0.5, snap(HUB, talked(OUTSIDE, round(now) - 1970))), first)
        # It keys up where both hear it: one change, whichever hub is read first.
        second = self.poll(2100.2, snap(EVENT, talked(OUTSIDE, 0)))
        self.assertEqual(self.heard(), {OUTSIDE: 2100})
        self.assertEqual(self.poll(2101.4, snap(HUB, talked(OUTSIDE, 2))), second)
        self.assertEqual(self.poll(2102.6, snap(EVENT, talked(OUTSIDE, 2)), snap(HUB, conn(OUTSIDE, "IN"))), second)

    def test_a_node_that_has_not_been_read_lately_counts_from_when_it_was(self):
        first = self.poll(3000.0, snap(HUB, talked(OUTSIDE, 10)))
        self.assertEqual(self.poll(3090.0, snap(RIDGE)), {**first, "nodes": self.sent["nodes"]})
        self.assertEqual(self.heard(), {OUTSIDE: 2990})


class SinceTests(unittest.TestCase):
    """``since`` on each talker: the epoch second its key-up started (arakasi1/sm-elite#163), for the map's TX timer.

    A link talker's comes from its link's key timer, in whole seconds like ``heard``. A node's own receiver has no timer,
    so the engine says when it started (``rx_since``).
    """

    def setUp(self):
        self.settings = load_settings(HUB_DEMO)
        self.snapshots, self.polled, self.sent = {}, {}, None

    def poll(self, now, *snapshots, rx_since=None):
        """The map after these snapshots arrived at ``now``, given the one before it."""
        for snapshot in snapshots:
            self.snapshots[snapshot["node"]] = snapshot
            self.polled[snapshot["node"]] = now
        self.sent = netmap.build(self.settings, self.snapshots, self.polled, self.sent, rx_since)
        return self.sent

    def since(self):
        return {talker["node"]: talker["since"] for talker in self.sent["talkers"]}

    def test_a_link_talker_counts_from_its_key_timer_through_its_key_up_and_is_gone_after(self):
        # It keys up at 995.2; the timers are app_rpt's, whole seconds read up to a second before the reply is here.
        keyed = [self.poll(now, snap(HUB, talked(OUTSIDE, since, ptt=True)))
                 for now, since in ((995.9, 0), (996.3, 1), (997.1, 1), (1000.95, 5), (1001.35, 6))]
        self.assertEqual(self.since(), {OUTSIDE: 996})
        for later in keyed[1:]:
            self.assertEqual(later, keyed[0])
        self.poll(1002.0, snap(HUB, talked(OUTSIDE, 7, since_unkey=0)))
        self.assertEqual(self.sent["talkers"], [])
        self.poll(1012.0, snap(HUB, talked(OUTSIDE, 1, ptt=True, since_unkey=10)))
        self.assertEqual(self.since(), {OUTSIDE: 1011})

    def test_a_map_opened_mid_transmission_has_the_start_at_once(self):
        self.poll(2000.0, snap(HUB, talked(OUTSIDE, 95, ptt=True)), snap(RIDGE, rx=True), rx_since={RIDGE: 1861.8})
        self.assertEqual(self.since(), {RIDGE: 1862, OUTSIDE: 1905})

    def test_a_talker_who_rekeys_between_two_polls_counts_from_the_new_key_up(self):
        self.poll(1000.0, snap(HUB, talked(OUTSIDE, 20, ptt=True)), snap(RIDGE, rx=True), rx_since={RIDGE: 900.0})
        self.poll(1001.0, snap(HUB, talked(OUTSIDE, 0, ptt=True, since_unkey=1)), snap(RIDGE, rx=True), rx_since={RIDGE: 1000.7})
        self.assertEqual(self.since(), {RIDGE: 1001, OUTSIDE: 1001})

    def test_a_key_up_from_before_the_last_page_closed_the_map_is_not_carried_over(self):
        # The last map sent is an old one: both keyed up again while nobody looked.
        self.poll(1000.0, snap(HUB, talked(OUTSIDE, 20, ptt=True)), snap(RIDGE, rx=True), rx_since={RIDGE: 980.0})
        self.poll(1600.0, snap(HUB, talked(OUTSIDE, 45, ptt=True, since_unkey=60)), snap(RIDGE, rx=True), rx_since={RIDGE: 1570.0})
        self.assertEqual(self.since(), {RIDGE: 1570, OUTSIDE: 1555})

    def test_a_station_heard_on_two_of_our_hubs_has_one_start_that_holds_still(self):
        first = self.poll(2000.2, snap(HUB, talked(OUTSIDE, 30, ptt=True)), snap(EVENT, talked(OUTSIDE, 29, ptt=True)))
        self.assertEqual(self.since(), {OUTSIDE: 1970})
        for now, hub, since in ((2000.9, EVENT, 31), (2001.3, HUB, 31), (2002.8, EVENT, 31), (2003.1, HUB, 34)):
            self.assertEqual(self.poll(now, snap(hub, talked(OUTSIDE, since, ptt=True))), first)
        # It keys up again. One hub is read before the other, which still has the old key-up: one change, not three.
        self.poll(2050.0, snap(HUB, talked(OUTSIDE, 2, ptt=True, since_unkey=4)))
        self.assertEqual(self.since(), {OUTSIDE: 1970})
        self.poll(2050.6, snap(EVENT, talked(OUTSIDE, 2, ptt=True, since_unkey=4)))
        self.assertEqual(self.since(), {OUTSIDE: 2048})
        self.poll(2051.1, snap(HUB, talked(OUTSIDE, 3, ptt=True, since_unkey=5)))
        self.assertEqual(self.since(), {OUTSIDE: 2048})

    def test_a_talker_whose_link_moves_to_another_hub_keeps_its_start(self):
        self.poll(3000.0, snap(HUB, talked(OUTSIDE, 60, ptt=True)))
        # The new link's timers start with the link, so they say nothing of the audio before it.
        for now in (3002.0, 3003.0, 3040.0):
            self.poll(now, snap(HUB), snap(EVENT, talked(OUTSIDE, int(now - 3001), ptt=True)))
            self.assertEqual(self.since(), {OUTSIDE: 2940})
        # On its new hub it keys up again.
        self.poll(3050.0, snap(EVENT, talked(OUTSIDE, 3, ptt=True, since_unkey=5)))
        self.assertEqual(self.since(), {OUTSIDE: 3047})

    def test_one_of_ours_named_a_link_until_its_own_poll_catches_up_keeps_its_start(self):
        self.poll(4000.0, snap(RIDGE, conn(HUB, "OUT")), snap(HUB, talked(RIDGE, 1, ptt=True)))
        self.assertEqual(self.sent["talkers"], [{"node": RIDGE, "kind": "link", "since": 3999}])
        for now, started in ((4000.4, 3998.9), (4020.0, 3998.9)):
            self.poll(now, snap(RIDGE, conn(HUB, "OUT"), rx=True), rx_since={RIDGE: started})
            self.assertEqual(self.sent["talkers"], [{"node": RIDGE, "kind": "rf", "since": 3999}])
        # And the other way round, when the repeater's poll sees the end first. The hub's link was keyed a while already.
        self.poll(4021.0, snap(RIDGE, conn(HUB, "OUT")), snap(HUB, talked(RIDGE, 90, ptt=True)))
        self.assertEqual(self.sent["talkers"], [{"node": RIDGE, "kind": "link", "since": 3999}])

    def test_a_key_up_nothing_times_counts_from_the_poll_that_saw_it(self):
        untimed = {**conn(OUTSIDE, "IN", ptt=True), "since_key": -1}
        first = self.poll(5000.4, snap(HUB, untimed), snap(RIDGE, rx=True))
        self.assertEqual(self.since(), {RIDGE: 5000, OUTSIDE: 5000})
        self.assertEqual(self.poll(5009.0, snap(HUB, untimed), snap(RIDGE, rx=True)), first)

    def test_without_the_times_of_the_polls_no_talker_has_a_start(self):
        made = netmap.build(self.settings, {HUB: snap(HUB, talked(OUTSIDE, 5, ptt=True)), RIDGE: snap(RIDGE, rx=True)})
        self.assertEqual(made["talkers"], [{"node": RIDGE, "kind": "rf"}, {"node": OUTSIDE, "kind": "link"}])


class StartOfKeyUpTests(MapApp):
    """What the engine knows of a key-up before anyone opens the map (arakasi1/sm-elite#163): pages are on other sections,
    or nobody is looking and Last heard keeps the polls going."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.now = 1000.0
        self.engine.clock = lambda: self.now

    async def polled_at(self, now, *snapshots):
        self.now = now
        await self.poll(*snapshots)

    async def opened(self, socket):
        (latest,) = await self.open_map(socket)
        return {talker["node"]: talker["since"] for talker in latest["talkers"]}

    async def test_a_repeater_keyed_before_the_map_was_opened_counts_from_the_first_poll_that_saw_it(self):
        for now in (1000.0, 1004.0, 1008.0):
            await self.polled_at(now, snap(RIDGE, rx=True))
        socket = await self.client.ws_connect("/ws")
        self.assertEqual(await self.opened(socket), {RIDGE: 1000})
        # It stays so through the polls, and through closing the map and opening it again.
        await self.polled_at(1012.0, snap(RIDGE, rx=True))
        self.assertEqual(await self.maps(socket), [])
        await self.open_map(socket, False)
        await self.polled_at(1016.0, snap(RIDGE, rx=True))
        self.assertEqual(await self.opened(socket), {RIDGE: 1000})
        await socket.close()

    async def test_a_talker_who_keys_up_again_while_no_page_has_the_map_open_counts_from_then(self):
        socket = await self.client.ws_connect("/ws")
        self.now = 1010.0
        await self.poll(snap(RIDGE, rx=True), snap(HUB, talked(OUTSIDE, 10, ptt=True)))
        self.assertEqual(await self.opened(socket), {RIDGE: 1010, OUTSIDE: 1000})
        await self.open_map(socket, False)
        # The station left and came back, so its link's timers are new too.
        await self.polled_at(1015.0, snap(RIDGE), snap(HUB))
        await self.polled_at(1020.0, snap(RIDGE, rx=True), snap(HUB, talked(OUTSIDE, 2, ptt=True)))
        self.assertEqual(await self.opened(socket), {RIDGE: 1020, OUTSIDE: 1018})
        await socket.close()

    async def test_a_key_up_from_before_the_polls_stopped_is_neither_shown_nor_carried_on(self):
        # With Last heard off nothing is polled while no page is open, so what was read last can be old.
        await self.polled_at(1000.0, snap(RIDGE, rx=True), snap(HUB, talked(OUTSIDE, 10, ptt=True)))
        self.now = 1600.0
        socket = await self.client.ws_connect("/ws")
        self.assertEqual(await self.opened(socket), {})
        await self.polled_at(1600.5, snap(RIDGE, rx=True))
        await self.polled_at(1600.6, snap(HUB, talked(OUTSIDE, 4, ptt=True)))
        latest = (await self.maps(socket))[-1]
        self.assertEqual({talker["node"]: talker["since"] for talker in latest["talkers"]}, {RIDGE: 1600, OUTSIDE: 1597})
        await socket.close()


class PollIntervalTests(MapApp):
    """A ``pollinterval`` longer than netmap.STALE: no node is read less often than every second whatever it says, so a
    long key-up stays on the map with the start it had."""

    def settings(self):
        return no_roles_site("pollinterval = 15\n", "pollinterval = 60\n")

    async def test_a_long_key_up_shows_all_along_with_one_start(self):
        socket = await self.client.ws_connect("/ws")
        await self.open_map(socket)
        step = self.engine._poll_interval(self.engine._polled(set()))
        sent, now = [], 1000.0
        self.engine.clock = lambda: now
        while now < 1060.0:
            await self.poll(snap("1999", rx=True), snap("1998", talked(OUTSIDE, int(now - 990), ptt=True)))
            sent += await self.maps(socket)
            now += step
        self.assertEqual([{talker["node"]: talker["since"] for talker in message["talkers"]} for message in sent],
                         [{"1999": 1000}, {"1999": 1000, OUTSIDE: 990}])
        await socket.close()


class KeyEventStartTests(MapApp):
    """With Last heard on, a repeater's key-up starts where its key events say, as in its row there."""

    async def get_application(self):
        app = await super().get_application()
        self.engine.settings.history_enabled = True
        self.engine.history = HistoryStore(Path(self.tmp.name) / "history.db")
        return app

    async def asyncTearDown(self):
        self.engine.history.close()
        await super().asyncTearDown()

    async def test_the_start_is_the_key_event_s_not_the_poll_s(self):
        start = time.time()
        self.engine.clock = lambda: start + 30
        listener = self.engine.key_listener
        await listener.up([RIDGE], start - 60)
        await listener.receive({"event": "RPT_RXKEYED", "node": RIDGE, "eventvalue": "1"}, start)
        await self.poll(snap(RIDGE, rx=True))
        socket = await self.client.ws_connect("/ws")
        (opened,) = await self.open_map(socket)
        self.assertEqual(opened["talkers"], [{"node": RIDGE, "kind": "rf", "since": round(start)}])
        await socket.close()


class TimeoutTests(MapApp):
    """``timeout`` in nodes.ini (arakasi1/sm-elite#163) reaches the page with the map, which is all that uses it."""

    def settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            nodes = HUB_DEMO.with_name("nodes.ini").read_text(encoding="utf-8")
            nodes = re.sub(r"^timeout = .*\n", "", nodes, flags=re.M)
            for node, seconds in ((EVENT, 180), (RIDGE, 240)):  # the event hub has a hostless section under multinodes
                nodes = nodes.replace(f"[{node}]\n", f"[{node}]\ntimeout = {seconds}\n")
            Path(tmp, "nodes.ini").write_text(nodes, encoding="utf-8")
            Path(tmp, "smelite.ini").write_text("[site]\nnetwork_map = local\n", encoding="utf-8")
            return load_settings(Path(tmp, "smelite.ini"))

    async def test_each_of_our_nodes_that_has_one_carries_it_on_the_map(self):
        socket = await self.client.ws_connect("/ws")
        await self.open_map(socket)
        await self.poll(snap(HUB, conn(OUTSIDE, "IN")))
        latest = (await self.maps(socket))[-1]
        self.assertEqual({node["id"]: node["timeout"] for node in latest["nodes"] if "timeout" in node}, {EVENT: 180, RIDGE: 240})
        await socket.close()

    async def test_the_startup_data_does_not_carry_it(self):
        self.assertEqual([node for node in (await self.get("/api/bootstrap"))["nodes"] if "timeout" in node], [])


class NoRolesTimeoutTests(MapApp):
    """``timeout`` on a site with no roles: the node that has one carries it, and nothing else changes."""

    def settings(self):
        return no_roles_site("timeout = 180\n", "")

    async def test_it_goes_with_the_map_and_not_the_startup_data(self):
        socket = await self.client.ws_connect("/ws")
        await self.open_map(socket)
        await self.poll(snap("1998", conn("1999", "IN")), snap("1999", conn("1998", "OUT")))
        self.assertEqual((await self.maps(socket))[-1]["nodes"], [
            {"id": "1998", "ours": True, "online": True, "desc": "Node 1998", "timeout": 180},
            {"id": "1999", "ours": True, "online": True, "desc": "Node 1999"}])
        self.assertEqual([node for node in (await self.get("/api/bootstrap"))["nodes"] if "timeout" in node], [])
        await socket.close()


class StockDemoHeardTests(unittest.TestCase):
    """The stock demo's timers count the way app_rpt's do, so its map is quiet between its scripted key-ups."""

    def test_its_map_changes_only_when_someone_keys_or_unkeys(self):
        settings = stock_nodes(load_settings(STOCK))
        sent, changes, start = None, [], 1_800_000_000
        for step in range(48 * 5):
            now = start + step / 5
            message = netmap.build(settings, {"1998": demo.snapshot("1998", now)}, {"1998": now}, sent)
            if message != sent:
                changes.append(now - start)
            sent = message
        # The script: local RF for 6 s, the reflector for 6, an ID (nobody talking) for 6, the reflector again for 6.
        self.assertEqual(changes, [0, 6, 12, 18, 24, 30, 36, 42])


def talked(node, since_key, ptt=False, since_unkey=-1):
    """A link whose far end last keyed up ``since_key`` seconds ago, as app_rpt counts them, and unkeyed ``since_unkey`` ago."""
    return {**conn(node, "IN", ptt=ptt), "since_key": since_key, "since_unkey": since_unkey}


def stock_nodes(settings):
    """The stock demo's nodes, which its config leaves to demo mode, as plain stanzas with no roles."""
    settings.nodes = [NodeConfig(node=node, host="demo", port=0, user="demo", password="") for node in ("1998", "1999")]
    return settings


def no_roles_site(*keys):
    """Two nodes with no roles, 1998 and 1999, read from a nodes.ini with these lines added to each."""
    with tempfile.TemporaryDirectory() as tmp:
        nodes = "".join(f"[{node}]\nhost = demo.invalid\nuser = demo\npass = demo\n{extra}"
                        for node, extra in zip(("1998", "1999"), keys, strict=True))
        Path(tmp, "nodes.ini").write_text(nodes, encoding="utf-8")
        Path(tmp, "smelite.ini").write_text("[site]\nnetwork_map = local\n", encoding="utf-8")
        return load_settings(Path(tmp, "smelite.ini"))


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
