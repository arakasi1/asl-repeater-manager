"""The network map (fork feature, arakasi1/sm-elite#99), through the HTTP app.

``[site] network_map`` (``no``, ``local`` or ``asl``; default ``no``) turns on
a map of our nodes and their links. Its near layer is built on the
server from the snapshots the engine already polls and sent as ``netmap``
messages to pages that open it. What someone who isn't logged in gets under
``public = limited`` is in test_public_limited.py.
"""

import tempfile
import unittest
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase

from smelite import demo, netmap
from smelite.astdb import NodeDirectory
from smelite.auth import AuthStore
from smelite.config import NodeConfig, load_settings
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
OURS = ["1993", "1994", "1995", "1997", "1990", "1991", "1992", "1996"]  # in nodes.ini's order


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
        self.assertEqual(latest["talkers"], [{"node": RIDGE, "kind": "rf"}])
        # Out to everything linked to the hub, except the net the hub only listens to.
        self.assertEqual(latest["audio"], [[RIDGE, HUB], [HUB, MESA], [HUB, OUTSIDE], [HUB, LISTENER], [HUB, APP]])

    async def test_an_outside_talker_is_heard_through_the_hub_but_not_where_our_node_says_it_is_not(self):
        latest = await self.latest(
            snap(RIDGE, conn(HUB, "OUT", ptt=True)),
            snap(MESA, conn(HUB, "OUT")),  # its own poll hasn't caught up: no audio drawn to it
            snap(HUB, conn(RIDGE, "IN"), conn(MESA, "IN"), conn(OUTSIDE, "IN", ptt=True), conn(APP, "IN"),
                 conn(LISTENER, "IN", mode="Monitor")),
        )
        self.assertEqual(latest["talkers"], [{"node": OUTSIDE, "kind": "link"}])
        self.assertEqual(latest["audio"], [[HUB, RIDGE], [OUTSIDE, HUB], [HUB, LISTENER], [HUB, APP]])

    async def test_one_of_ours_heard_keyed_with_nothing_behind_it_yet_is_the_talker(self):
        latest = await self.latest(snap(RIDGE, conn(HUB, "OUT")), snap(HUB, conn(RIDGE, "IN", ptt=True)))
        self.assertEqual((latest["talkers"], latest["audio"]), ([{"node": RIDGE, "kind": "link"}], [[RIDGE, HUB]]))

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


def talked(node, since_key, ptt=False):
    """A link whose far end last keyed up ``since_key`` seconds ago, as app_rpt counts them."""
    return {**conn(node, "IN", ptt=ptt), "since_key": since_key}


def stock_nodes(settings):
    """The stock demo's nodes, which its config leaves to demo mode, as plain stanzas with no roles."""
    settings.nodes = [NodeConfig(node=node, host="demo", port=0, user="demo", password="") for node in ("1998", "1999")]
    return settings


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
