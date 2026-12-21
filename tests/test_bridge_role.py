"""Bridges (spec #222, arakasi1/sm-elite#223): role = bridge, a node that sits in the hub it is linked into."""

import asyncio
import unittest

from test_link_classes import HUB, ClassApp, conn, snap
from test_manager_verbs import VerbCase, network, node
from test_network import ROLES, NetworkSocket
from test_network import snap as linked
from test_network_map import MapApp
from test_network_map import conn as map_conn
from test_network_map import snap as map_snap
from test_node_roles import HUB_DEMO, NETWORK, load, load_logged
from test_scheduled_links import CANYON, EVENT_1, SiteCase

from smelite.archive import member_nodes
from smelite.config import NodeInfo, load_settings
from smelite.link_class import ClassRule
from smelite.monitor import Engine
from smelite.network import NetworkTracker

BRIDGE = "1988"  # the hub demo's bridge, untagged
TAGGED = "1980"  # made up here: a partner's bridge

BRIDGED = NETWORK + """
[1988]
role = bridge
label = DMR Bridge

[1980]
role = bridge
label = Valley Bridge
operator = VRA
"""


class BridgeConfigTests(unittest.TestCase):
    def test_role_bridge_parses_with_or_without_an_operator_tag(self):
        settings, logged = load_logged(BRIDGED.replace("multinodes = 1994,1995", "multinodes = 1994,1995,1988,1980"))
        self.assertEqual(logged, [])
        ours, theirs = settings.node_info("1988"), settings.node_info("1980")
        self.assertEqual((ours.role, ours.label, ours.operator), ("bridge", "DMR Bridge", ""))
        self.assertEqual((theirs.role, theirs.label, theirs.operator), ("bridge", "Valley Bridge", "VRA"))

    def test_a_site_with_only_bridges_has_no_roles(self):
        settings = load("""\
            [1988]
            host = hub.example
            role = bridge
            label = DMR Bridge
            """)
        self.assertEqual(settings.node_info("1988").role, "bridge")
        self.assertFalse(settings.has_roles())

    # arakasi1/sm-elite#285: what a bridge carries, the network it links to and what that network bridges onto it.
    def test_a_bridge_says_what_it_carries_and_where(self):
        settings, logged = load_logged(BRIDGED.replace("multinodes = 1994,1995", "multinodes = 1994,1995,1988,1980")
                                       .replace("label = DMR Bridge", """label = DMR Bridge
network =  Example   Net
carries = DMR TG 64999,, YSF DG-ID 20 ,
bridged_to = XLX-999 Module B, YSF 01234""", 1))
        self.assertEqual(logged, [])
        ours = settings.node_info("1988")
        self.assertEqual(ours.network_name, "Example Net")
        self.assertEqual(ours.carries, ("DMR TG 64999", "YSF DG-ID 20"))
        self.assertEqual(ours.bridged_to, ("XLX-999 Module B", "YSF 01234"))
        theirs = settings.node_info("1980")
        self.assertEqual((theirs.network_name, theirs.carries, theirs.bridged_to), ("", (), ()))

    def test_only_a_bridge_says_what_it_carries(self):
        settings, logged = load_logged("""\
            [1993]
            host = hub.example
            role = hub
            label = Hub
            network = Example Net
            carries = DMR TG 64999
            bridged_to = YSF 01234
            """)
        info = settings.node_info("1993")
        self.assertEqual((info.network_name, info.carries, info.bridged_to), ("", (), ()))
        self.assertEqual(logged, [f"nodes.ini [1993]: ignoring {key} (only a bridge's section has it)"
                                  for key in ("network", "carries", "bridged_to")])


def with_tagged_bridge(settings):
    """The hub demo with a partner's bridge (tag VRA) on the hub's host too."""
    host = settings.nodes[0]
    host.extras.append(TAGGED)
    host.extra_info[TAGGED] = NodeInfo(label="Valley Bridge", role="bridge", operator="VRA")
    return settings


class BridgeClassTests(ClassApp):
    """Sessions with a tagged bridge are Partner, with an untagged one Club."""

    def settings(self):
        return with_tagged_bridge(super().settings())

    async def test_sessions_with_a_tagged_bridge_are_partner_and_with_an_untagged_one_club(self):
        await self.engine.refresh_members()
        await self.poll(snap(HUB, conn(BRIDGE, "IN"), conn(TAGGED, "IN")))
        body = await self.get("/api/sessions", token=self.log_in("viewer"))
        self.assertEqual({item["remote"]: item["class"] for item in body["items"]}, {BRIDGE: "club", TAGGED: "partner"})

    def test_a_bridge_dialing_out_by_hand_is_not_linked(self):
        # A Linked session is an outside node a hub or repeater dialed (the glossary); a bridge is neither.
        rule = ClassRule.for_site(self.engine.settings)
        self.assertEqual(rule.classify(BRIDGE, "1981", "OUT"), "visitor")
        self.assertEqual(rule.classify(HUB, "1981", "OUT"), "linked")


class MemberNodesTests(unittest.TestCase):
    def test_a_tagged_bridges_allowlist_never_makes_members(self):
        settings = load("""\
            [1991]
            host = mesa.example
            role = repeater
            label = Mesa Peak
            multinodes = 1980

            [1980]
            role = bridge
            operator = VRA
            """)
        self.assertEqual(member_nodes(settings), ["1991"])


class BridgeVerbTests(VerbCase):
    """A bridge is never a target of Link to: not a hub's, not a repeater's."""

    control = "direct"  # so a repeater may be linked to outside nodes, as a bridge would look
    nodes = [*network("direct"), node(BRIDGE, "bridge", "DMR Bridge")]

    async def test_a_hub_is_refused_link_to_a_bridge(self):
        status, data = await self.post("link", node=HUB, target=BRIDGE, confirm=True)
        self.assertEqual((status, data["error"]), (400, "DMR Bridge is a bridge. Use Add to move it into Hub"))
        self.assertEqual(self.sent, [])

    async def test_a_repeater_is_refused_link_to_a_bridge(self):
        status, data = await self.post("move", node=CANYON, target=BRIDGE, confirm=True)
        self.assertEqual((status, data["error"]), (400, "pick a hub or a node outside the network"))
        self.assertEqual(self.sent, [])


class BridgeScheduledLinkTests(SiteCase):
    """A bridge is never offered for a scheduled link, and the server refuses one to it."""

    def site_nodes(self):
        return [*super().site_nodes(), node(BRIDGE, "bridge", "DMR Bridge")]

    async def test_a_bridge_is_not_among_the_nodes_offered(self):
        _, listed = await self.call("GET")
        self.assertNotIn(BRIDGE, listed["nodes"])
        self.assertIn(HUB, listed["nodes"])

    async def test_a_scheduled_link_of_or_to_a_bridge_is_refused(self):
        await self.refused("1988 is not one of the hubs", node=BRIDGE, target=EVENT_1)
        await self.refused("pick a hub or a node outside the network", target=BRIDGE)
        await self.refused("is a bridge", node=HUB, target=BRIDGE)
        self.assertEqual(self.store.links(), [])


class BridgePlaceTests(unittest.TestCase):
    """A bridge is in the hub it has an established link to, as a repeater is; it is neither hub nor repeater."""

    def setUp(self):
        self.tracker = NetworkTracker({**ROLES, BRIDGE: NodeInfo(label="DMR Bridge", role="bridge")})

    def test_a_bridge_is_placed_by_its_links_and_a_move_is_news(self):
        self.assertTrue(self.tracker.observe(linked(BRIDGE, HUB), 100.0))
        self.assertEqual(self.tracker.payload()["bridges"], {BRIDGE: {"hubs": [HUB]}})
        self.assertFalse(self.tracker.observe(linked(BRIDGE, HUB), 101.0))
        self.assertTrue(self.tracker.observe(linked(BRIDGE), 102.0))
        self.assertEqual(self.tracker.payload()["bridges"], {BRIDGE: {"hubs": []}})
        self.assertNotIn(BRIDGE, self.tracker.payload()["repeaters"])
        self.assertNotIn(BRIDGE, self.tracker.payload()["hubs"])

    def test_a_bridge_that_cant_be_read_is_placed_by_the_hubs(self):
        for hub in ("1993", "1994", "1995"):
            self.tracker.observe(linked(hub, *([BRIDGE] if hub == HUB else [])), 100.0)
        self.assertEqual(self.tracker.payload()["bridges"], {BRIDGE: {"hubs": [HUB]}})

    def test_a_site_with_only_a_bridge_or_no_roles_has_no_network(self):
        for roles in ({BRIDGE: NodeInfo(role="bridge")}, {"1998": NodeInfo(), "1999": NodeInfo()}):
            tracker = NetworkTracker(roles)
            for number in roles:
                self.assertFalse(tracker.observe(linked(number, HUB), 100.0))
            self.assertFalse(tracker.active)
            self.assertEqual(tracker.payload(), {"hubs": [], "repeaters": {}})

    def test_a_site_without_a_bridge_sends_what_it_did(self):
        tracker = NetworkTracker(ROLES)
        tracker.observe(linked("1990", HUB), 100.0)
        self.assertEqual(set(tracker.payload()), {"hubs", "repeaters"})


class BridgeNetworkMessageTests(unittest.IsolatedAsyncioTestCase):
    async def run_until(self, engine, done, timeout=3.0):
        task = asyncio.create_task(engine._poll_loop())
        try:
            deadline = asyncio.get_running_loop().time() + timeout
            while not done():
                self.assertLess(asyncio.get_running_loop().time(), deadline, "timed out")
                await asyncio.sleep(0.05)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def test_the_hub_demo_places_its_bridge_in_the_hub(self):
        engine = Engine(load_settings(HUB_DEMO), auth=None, directory=None)
        socket = NetworkSocket()
        engine.hub.add(socket)
        engine.hub.subscribe(socket, {HUB})

        def placed():
            messages = socket.of("network")
            return messages and messages[-1]["data"].get("bridges", {}).get(BRIDGE, {}).get("hubs") == [HUB]

        await self.run_until(engine, placed)
        last = socket.of("network")[-1]["data"]
        self.assertEqual(list(last["bridges"]), [BRIDGE])
        self.assertEqual(last["hubs"], ["1993", "1994", "1995", "1997"])
        self.assertEqual(list(last["repeaters"]), ["1990", "1991", "1992", "1996"])


class BridgeOnTheMapTests(MapApp):
    async def test_the_map_has_the_bridge_as_one_of_ours_and_its_link_is_no_join(self):
        socket = await self.client.ws_connect("/ws")
        await self.open_map(socket)
        await self.poll(map_snap(HUB, map_conn(BRIDGE, "IN")), map_snap(BRIDGE, map_conn(HUB, "OUT")))
        latest = (await self.maps(socket))[-1]
        self.assertIn({"id": BRIDGE, "ours": True, "online": True, "desc": f"Node {BRIDGE}"}, latest["nodes"])
        link = next(link for link in latest["links"] if {link["a"], link["b"]} == {HUB, BRIDGE})
        # Only a join between two hubs names who dialed: the bridge is drawn as a card, as a repeater is.
        self.assertNotIn("dialer", link)
        await socket.close()


if __name__ == "__main__":
    unittest.main()
