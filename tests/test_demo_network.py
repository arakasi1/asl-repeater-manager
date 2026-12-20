"""The hub demo network: a second demo config with a hub, event hubs, and repeaters."""

import unittest
from pathlib import Path
from unittest import mock

from smelite import demo, demo_network, netmap_far
from smelite.ami import AmiError
from smelite.astdb import NodeDirectory
from smelite.callsigns import directory_call
from smelite.config import NodeConfig, Settings, load_settings
from smelite.history import KeyTracker
from smelite.monitor import Engine
from smelite.network import NetworkTracker

ROOT = Path(__file__).resolve().parents[1]
HUB_DEMO = ROOT / "config" / "hub-demo" / "smelite.ini"

HUB, EVENT_1, EVENT_2 = "1993", "1994", "1995"
RIDGE, MESA, CANYON, PARTNER = "1990", "1991", "1992", "1996"
PARTNER_HUB, PARTNER_STATION = "1997", "1985"
BRIDGE = "1988"
NETWORK = [HUB, EVENT_1, EVENT_2, PARTNER_HUB, BRIDGE, RIDGE, MESA, CANYON, PARTNER]


class HubDemoConfigTests(unittest.TestCase):
    def test_config_describes_the_hub_network(self):
        settings = load_settings(HUB_DEMO)
        self.assertTrue(settings.demo)
        self.assertEqual(sorted(settings.monitored_ids()), sorted(NETWORK))
        hub = settings.node_by_id(HUB)
        self.assertEqual(hub.extras, [EVENT_1, EVENT_2, PARTNER_HUB, BRIDGE])
        self.assertIs(settings.node_by_id(EVENT_2), hub)
        # The partner's own hub shares the hub's host, and comes after the club hub so
        # the link between the two is kept on the club hub's side (it reads Partner).
        self.assertIs(settings.node_by_id(PARTNER_HUB), hub)
        partner_hub = settings.node_info(PARTNER_HUB)
        self.assertEqual((partner_hub.role, partner_hub.operator), ("hub", "VRA"))
        self.assertLess(settings.monitored_ids().index(HUB), settings.monitored_ids().index(PARTNER_HUB))
        # Repeaters sit on their own hosts, apart from the hub's.
        hosts = {settings.node_by_id(node).host for node in (RIDGE, MESA, CANYON, PARTNER)}
        self.assertEqual(len(hosts), 4)
        self.assertNotIn(hub.host, hosts)
        # Its own data directory, so it never mixes with the stock demo's history.
        stock = load_settings(ROOT / "config" / "smelite.ini")
        self.assertNotEqual(settings.data_dir, stock.data_dir)

    def test_every_node_gets_its_own_snapshot(self):
        for node in NETWORK:
            for now in (1000.0, 1017.5, 1042.0):
                snapshot = demo.snapshot(node, now)
                self.assertEqual(snapshot["node"], node)
                self.assertTrue(snapshot["online"])


def links(node, now):
    return {conn["node"]: conn for conn in demo.snapshot(node, now)["conns"]}


def keyed(node, now):
    return {conn["node"] for conn in demo.snapshot(node, now)["conns"] if conn["ptt"]}


# The script repeats every minute; the partner and the event visitor come and go every three.
CYCLE = 180.0
T0 = 1_800_000_000.0 - 1_800_000_000.0 % CYCLE


class HubDemoLinkTests(unittest.TestCase):
    def test_links_between_network_nodes_show_on_both_ends(self):
        for step in range(0, 360):
            now = T0 + step * 0.5
            for node in NETWORK:
                for other, conn in links(node, now).items():
                    if other not in NETWORK:
                        continue
                    back = links(other, now).get(node)
                    self.assertIsNotNone(back, f"{node}->{other} at {now}")
                    self.assertEqual({conn["direction"], back["direction"]}, {"IN", "OUT"})

    def test_repeaters_sit_in_the_hub_and_the_partner_hub_comes_and_goes(self):
        for now in (T0 + 5, T0 + 100, T0 + 170):
            for repeater in (RIDGE, MESA, CANYON):
                self.assertEqual([node for node in links(repeater, now) if node in NETWORK], [HUB])
            # The partner repeater sits in its own hub all the time, and only there.
            self.assertEqual(list(links(PARTNER, now)), [PARTNER_HUB])
            self.assertIn(PARTNER_STATION, links(PARTNER_HUB, now))
        # The partner hub joins the club hub for two minutes in every three.
        self.assertIn(PARTNER_HUB, links(HUB, T0 + 30))
        self.assertEqual(links(PARTNER_HUB, T0 + 30)[HUB]["direction"], "OUT")
        self.assertNotIn(PARTNER_HUB, links(HUB, T0 + 150))

    def test_a_repeater_leaves_the_hub_for_a_net_it_dialed_and_the_nets_count_the_nodes_behind_them(self):
        # Fork feature (linked wording): Canyon Point sits on the statewide net for part of each visit cycle.
        # The script itself keeps it in the hub, so tests that run in real time can count on that.
        running = demo_network.LiveLinks(links=demo_network.RUNNING_LINKS)

        def on(node, now):
            return {conn["node"]: conn for conn in demo.snapshot(node, now, links=running)["conns"]}

        now = T0 + 140
        self.assertEqual({node: conn["direction"] for node, conn in on(CANYON, now).items()}, {"1986": "OUT"})
        self.assertNotIn(CANYON, on(HUB, now))
        self.assertEqual(demo.snapshot(CANYON, now, links=running)["linked"], 41)
        self.assertEqual(on(CANYON, T0 + 170)[HUB]["elapsed"], "00:00:05")
        self.assertIn("1986", {node for node, conn in on(CANYON, T0 + 152).items() if conn["ptt"]})
        self.assertEqual(set(links(CANYON, now)), {HUB})
        # Event 1's net has twelve nodes behind it.
        self.assertEqual(demo.snapshot(EVENT_1, now)["linked"], 13)

    def test_a_new_link_has_heard_nothing_from_before_it_was_made(self):
        fresh = links(PARTNER_HUB, T0 + 1)[HUB]  # relinked one second ago
        self.assertEqual(fresh["elapsed"], "00:00:01")
        self.assertEqual((fresh["since_key"], fresh["since_unkey"]), (-1, -1))

    def test_hub_has_outside_nodes_and_an_app_client(self):
        hub = demo.snapshot(HUB, T0 + 1)
        descs = {conn["node"]: conn["desc"] for conn in hub["conns"]}
        outside = [node for node in descs if node not in NETWORK]
        self.assertGreaterEqual(len(outside), 3)
        self.assertIn("Direct client", descs.values())

    def test_one_event_hub_is_empty_most_of_the_time(self):
        empty = sum(1 for step in range(180) if not links(EVENT_2, T0 + step))
        self.assertGreater(empty, 90)
        self.assertLess(empty, 180)
        self.assertTrue(links(EVENT_1, T0 + 1))

    def test_event_2_has_a_busy_session_for_a_few_minutes_of_each_quarter_hour(self):
        # Fork feature (network map): a net with a crowd on it. The script itself leaves Event 2 as it was.
        running = demo_network.LiveLinks(links=demo_network.RUNNING_LINKS)

        def on(now):
            return {conn["node"]: conn for conn in demo.snapshot(EVENT_2, now, links=running)["conns"]}

        quarter = 1_800_000_000.0  # a quarter hour on any clock
        for now in (quarter + 60, quarter + 180, quarter + 900 + 120):
            crowd = on(now)
            apps = [node for node in crowd if not node.isdigit()]
            self.assertGreaterEqual(len(crowd), 30)
            self.assertGreater(len(apps), 12)
            self.assertGreater(len(crowd) - len(apps), 12)
            self.assertFalse(set(crowd) & set(NETWORK))
            self.assertEqual([node for node, conn in crowd.items() if conn["direction"] == "OUT"], ["1987"])
            self.assertFalse(set(links(EVENT_2, now)) - {"1984"})
        # Several of them talk, nodes and app users, and the rest have said nothing yet.
        talked = {node for second in range(60, 120) for node, conn in on(quarter + second).items() if conn["ptt"]}
        self.assertGreater(len([node for node in talked if node.isdigit()]), 1)
        self.assertGreater(len([node for node in talked if not node.isdigit()]), 1)
        self.assertGreater(len([conn for conn in on(quarter + 150).values() if conn["since_key"] < 0]), 10)
        # It comes and goes: Event 2 is as quiet as before for most of the time, but for its visitors (and the other
        # visitor already there when the open hub's visitor arrives, #246).
        busy = [second for second in range(0, 900, 5) if set(on(quarter + second)) - {"1984", "1976"}]
        self.assertEqual(busy, list(range(0, 240, 5)))


class HubDemoTreeTests(unittest.TestCase):
    """Fork feature (open hubs, arakasi1/sm-elite#244): each node's tree as node numbers, as app_rpt's LinkedNodes lists
    it, with made-up nodes behind the outside nets, so the open hub watch has real lists to read."""

    QUARTER = 1_800_000_000.0  # Event 2's busy session starts on a quarter hour

    def setUp(self):
        self.running = demo_network.LiveLinks(links=demo_network.RUNNING_LINKS)

    def behind(self, node, now, net):
        """The nodes in ``node``'s tree that it reaches only through ``net``, one of its links."""
        snapshot = demo.snapshot(node, now, links=self.running)
        self.assertIn(net, {conn["node"] for conn in snapshot["conns"]})
        return set(snapshot["tree"]) - {conn["node"] for conn in snapshot["conns"]}

    def test_the_tree_holds_every_node_the_count_counts(self):
        for step in range(0, 900, 3):
            now = self.QUARTER + step
            for node in NETWORK:
                for links_now in (None, self.running):
                    snapshot = demo.snapshot(node, now, links=links_now)
                    tree = snapshot["tree"]
                    self.assertEqual(len(tree), snapshot["linked"], f"{node} at {step}")
                    self.assertEqual(len(set(tree)), len(tree), f"{node} at {step}")
                    self.assertNotIn(node, tree)
                    self.assertLessEqual({conn["node"] for conn in snapshot["conns"]}, set(tree))

    def test_each_net_brings_the_nodes_it_always_has(self):
        # The counts every page has shown: 12 behind the event net, 40 behind the statewide net, 30 behind the regional net.
        self.assertEqual(len(self.behind(EVENT_1, T0 + 140, "1983")), 12)
        self.assertEqual(len(self.behind(CANYON, T0 + 140, "1986")), 40)
        self.assertEqual(demo.snapshot(CANYON, T0 + 140, links=self.running)["linked"], 41)
        crowd = demo.snapshot(EVENT_2, self.QUARTER + 60, links=self.running)
        self.assertEqual(crowd["linked"], len(crowd["conns"]) + 30)
        self.assertEqual(len(self.behind(EVENT_2, self.QUARTER + 60, "1987")), 30)

    def test_each_net_has_private_nodes_its_own_nodes_and_echolink_behind_it(self):
        directory = demo.directory(NETWORK)
        nets = {"1983": self.behind(EVENT_1, T0 + 140, "1983"), "1986": self.behind(CANYON, T0 + 140, "1986"),
                "1987": self.behind(EVENT_2, self.QUARTER + 60, "1987")}
        for net, nodes in nets.items():
            call = directory[net]["call"]
            self.assertTrue([node for node in nodes if int(node) < 1950], net)
            own = [node for node in nodes if 1950 <= int(node) <= 1999 and directory.get(node, {}).get("call") == call]
            self.assertTrue(own, net)
            self.assertTrue([node for node in nodes if len(node) == 7 and node.startswith("3")], net)
            # Each also brings someone else's public node, which a count would include.
            self.assertTrue([node for node in nodes if 1950 <= int(node) <= 1999 and directory.get(node, {}).get("call") != call], net)
        # No node is behind two nets, so with both in one tree the count is still their sum.
        self.assertFalse(nets["1983"] & nets["1986"] or nets["1983"] & nets["1987"] or nets["1986"] & nets["1987"])

    def test_nobody_behind_a_net_is_ever_linked_straight_to_one_of_our_nodes(self):
        behind = self.behind(EVENT_1, T0 + 140, "1983") | self.behind(CANYON, T0 + 140, "1986") \
            | self.behind(EVENT_2, self.QUARTER + 60, "1987")
        for step in range(0, 900, 5):
            for node in NETWORK:
                conns = demo.snapshot(node, self.QUARTER + step, links=self.running)["conns"]
                self.assertFalse(behind & {conn["node"] for conn in conns}, f"{node} at {step}")


class HubDemoTrafficTests(unittest.TestCase):
    def test_rf_keyup_echoes_across_every_linked_node(self):
        now = T0 + 4  # Ridge Hill keys up at 2 s for 5 s; the partner is linked
        ridge = demo.snapshot(RIDGE, now)
        self.assertTrue(ridge["rx_keyed"])
        self.assertEqual(keyed(RIDGE, now), set())
        self.assertEqual(keyed(HUB, now), {RIDGE})
        for other, source in ((MESA, HUB), (CANYON, HUB), (PARTNER_HUB, HUB), (PARTNER, PARTNER_HUB)):
            self.assertEqual(keyed(other, now), {source}, other)
            snapshot = demo.snapshot(other, now)
            self.assertTrue(snapshot["tx_keyed"])
            self.assertFalse(snapshot["rx_keyed"])
        # Unlinked hubs hear none of it.
        self.assertEqual(keyed(EVENT_1, now), set())

    def test_unlinked_partner_does_not_reach_the_hub(self):
        now = T0 + 120 + 53  # the partner's RF key-up while it is out of the hub
        self.assertTrue(demo.snapshot(PARTNER, now)["rx_keyed"])
        self.assertEqual(keyed(PARTNER_HUB, now), {PARTNER})
        self.assertEqual(keyed(HUB, now), set())

    def test_an_outside_station_talks_on_the_partner_hub(self):
        now = T0 + 24  # in the join window: it reaches the club hub too
        self.assertEqual(keyed(PARTNER_HUB, now), {PARTNER_STATION})
        self.assertEqual(keyed(PARTNER, now), {PARTNER_HUB})
        self.assertEqual(keyed(HUB, now), {PARTNER_HUB})
        later = now + 120  # out of the window: only the partner's own network hears it
        self.assertEqual(keyed(PARTNER_HUB, later), {PARTNER_STATION})
        self.assertEqual(keyed(HUB, later), set())

    def test_outside_talker_on_the_hub_reaches_the_repeaters(self):
        now = T0 + 18
        self.assertEqual(keyed(HUB, now), {"1981"})
        for repeater in (RIDGE, MESA, CANYON):
            self.assertEqual(keyed(repeater, now), {HUB})
            self.assertTrue(demo.snapshot(repeater, now)["tx_keyed"])

    def test_someone_on_the_bridges_talkgroup_is_on_the_air_in_the_hub(self):
        # Fork feature (bridges, #228): its card's activity is the hub's on-the-air line naming it, which every page gets.
        settings = load_settings(HUB_DEMO)
        running = demo_network.LiveLinks(links=demo_network.RUNNING_LINKS)
        tracker = NetworkTracker({node: settings.node_info(node) for node in settings.monitored_ids()})
        for now, talking in ((T0 + 8.5, True), (T0 + 12, False)):
            self.assertEqual(demo.snapshot(BRIDGE, now, links=running)["rx_keyed"], talking)
            hub = demo.snapshot(HUB, now, links=running)
            self.assertEqual(BRIDGE in {conn["node"] for conn in hub["conns"] if conn["ptt"]}, talking)
            tracker.observe(hub, now)
            self.assertEqual(BRIDGE in {origin["node"] for origin in tracker.on_air(HUB, now)}, talking)

    def test_an_id_keys_only_its_own_transmitter(self):
        now = T0 + 27
        canyon = demo.snapshot(CANYON, now)
        self.assertTrue(canyon["tx_keyed"] and canyon["tx_extra"])
        self.assertFalse(canyon["rx_keyed"])
        self.assertEqual(keyed(HUB, now), set())

    def test_tracker_records_origin_echoes_and_a_kerchunk(self):
        tracker = KeyTracker()
        finished = []
        now = T0
        while now < T0 + 60:
            for node in NETWORK:
                done, _changed = tracker.observe(demo.snapshot(node, now), now)
                finished.extend(done)
            now += 0.4
        ridge = [k for k in finished if k.node == RIDGE and k.source == "local" and k.started < T0 + 8]
        self.assertEqual(len(ridge), 1)
        echoes = [k for k in finished if k.node in (HUB, MESA, CANYON) and k.source in (RIDGE, HUB) and k.started < T0 + 8]
        self.assertEqual(len(echoes), 3)
        for echo in echoes:
            # Echoes overlap the origin in time.
            self.assertLess(echo.started, ridge[0].ended)
            self.assertGreater(echo.ended, ridge[0].started)
        kerchunk = [k for k in finished if k.node == MESA and k.source == "local" and T0 + 9 < k.started < T0 + 12]
        self.assertEqual(len(kerchunk), 1)
        self.assertLess(kerchunk[0].ended - kerchunk[0].started, 1.5)


class HubDemoCommandTests(unittest.IsolatedAsyncioTestCase):
    def engine(self):
        return Engine(load_settings(HUB_DEMO), auth=None, directory=NodeDirectory(Path("x"), Path("y"), "", 15))

    async def test_repeaters_refuse_commands_like_a_read_only_login(self):
        engine = self.engine()
        for repeater in (RIDGE, MESA, CANYON, PARTNER):
            result = await engine.run_command(f"rpt cmd {repeater} ilink 3 {HUB}", repeater)
            self.assertTrue(result.startswith("Error: "), result)
            with self.assertRaises(AmiError):
                await engine.access_change(repeater, "allow", "2001", "", True)

    async def test_the_hub_host_accepts_commands(self):
        engine = self.engine()
        for node in (HUB, EVENT_1, EVENT_2, PARTNER_HUB):
            result = await engine.run_command(f"rpt cmd {node} ilink 3 {RIDGE}", node)
            self.assertFalse(result.startswith("Error"), result)
        await engine.access_change(HUB, "allow", "2001", "", True)


class HubDemoDirectoryTests(unittest.IsolatedAsyncioTestCase):
    async def started(self, settings):
        engine = Engine(settings, auth=None, directory=NodeDirectory(Path("x"), Path("y"), "", 15))
        with mock.patch.object(Engine, "_poll_loop"), mock.patch.object(Engine, "_stats_loop"), \
                mock.patch.object(Engine, "_directory_loop"), mock.patch.object(Engine, "_schedule_loop"):
            await engine.start()
        await engine.close()
        return engine

    async def test_network_names_are_in_the_directory(self):
        engine = await self.started(load_settings(HUB_DEMO))
        self.assertEqual(engine.describe(RIDGE), "N0RDG Ridge Hill 146.640 Ridge County")
        self.assertIn(EVENT_1, engine.directory.rows)
        # Fork feature (open hubs, arakasi1/sm-elite#244): a node behind the event net, on the net's own callsign.
        self.assertEqual(directory_call(engine.directory, "1950"), directory_call(engine.directory, "1983"))

    async def test_stock_demo_directory_is_unchanged(self):
        settings = Settings(demo=True, nodes=[
            NodeConfig(node="1998", host="demo", port=0, user="demo", password=""),
            NodeConfig(node="1999", host="demo", port=0, user="demo", password=""),
        ])
        engine = await self.started(settings)
        self.assertEqual(set(engine.directory.rows), set(demo.DEMO_DIRECTORY))
        self.assertEqual(engine.describe(RIDGE), "Private")


class HubDemoAllStarStatsTests(unittest.TestCase):
    """Fork feature (map while talking, arakasi1/sm-elite#253): the made-up AllStarLink stats the far rings read in
    demo mode, as the crawl reads an answer, at a moment of the clock given to them."""

    def setUp(self):
        self.running = demo_network.LiveLinks(links=demo_network.RUNNING_LINKS)

    def stats(self, node, now):
        payload = demo_network.allstar_stats(node, now, self.running)
        self.assertIsNotNone(payload, node)
        return netmap_far.parse_stats(payload, now)

    def test_a_linked_node_s_stats_list_who_it_is_linked_to(self):
        # The event net: Event 1, which dialed it, and the nodes in its tree linked straight to it, private and EchoLink
        # ones too, as AllStarLink would list them; the crawl drops those itself.
        self.assertEqual(set(self.stats("1983", T0 + 140).links),
                         {EVENT_1, "1950", "3000002", *map(str, range(1901, 1910))})
        # Its net control's hotspot has the other public node on the net linked to it, a branch inside the branch.
        self.assertEqual(set(self.stats("1950", T0 + 140).links), {"1983", "1953"})
        self.assertEqual(set(self.stats("1953", T0 + 140).links), {"1950"})

    def test_the_station_on_the_partner_hub_has_made_up_nodes_on_it(self):
        self.assertEqual(set(self.stats(PARTNER_STATION, T0 + 140).links), {PARTNER_HUB, "1975", "1980"})

    def test_the_stats_follow_the_links_up_now(self):
        # Canyon Point is on the statewide net from 125 s to 165 s of each visit cycle; a link made from the page counts too.
        self.assertIn(CANYON, self.stats("1986", T0 + 140).links)
        self.assertNotIn(CANYON, self.stats("1986", T0 + 20).links)
        self.running.apply(f"rpt cmd {HUB} ilink 3 1986", HUB, T0 + 20)
        self.assertEqual(self.stats("1986", T0 + 30).links[HUB], "T")
        # A node that dialed one of ours to listen only (monitor) says so: the end that says R listens.
        self.assertEqual(self.stats("1982", T0 + 30).links[HUB], "R")

    def test_far_talkers_are_keyed_now_and_then(self):
        for node in ("1950", "1953", "1975", "1980", "1952", "1956"):
            keyed = {second for second in range(0, 180, 5) if self.stats(node, T0 + second).keyed}
            self.assertTrue(keyed, node)
            # Each for a minute or so of each three: long enough that the crawl's two-minute cache sees it some passes.
            self.assertTrue(40 <= len(keyed) * 5 <= 120, node)
        # The station on the partner hub, and the regional net, have two keyed at once part of the time.
        for pair in (("1975", "1980"), ("1952", "1956")):
            self.assertTrue([second for second in range(0, 180, 5)
                             if all(self.stats(node, T0 + second).keyed for node in pair)], pair)
        self.assertFalse(any(self.stats("1983", T0 + second).keyed for second in range(0, 180, 5)))

    def test_a_node_the_demo_has_no_stats_for_gets_none(self):
        for node in ("2345", "1973", "N0APP", "27339"):  # unknown, no directory entry, an app user, the stock demo's
            self.assertIsNone(demo_network.allstar_stats(node, T0, self.running), node)

    def test_the_made_up_far_nodes_stay_clear_of_the_demo_s_own(self):
        directory = demo.directory(NETWORK)
        made_up = ("1975", "1980")
        others = [entry["call"] for node, entry in directory.items() if node not in made_up]
        for node in made_up:
            self.assertNotIn(node, {*demo_network.NODES, *demo.DEMO_NODES, *demo_network.IPS})
            # Public to the demo's crawl (at or above its private_below), but not a number AllStarLink hands out.
            self.assertTrue(1950 <= int(node) < 2000)
            call = directory[node]["call"]
            self.assertTrue(call.startswith("N0X"), call)
            self.assertNotIn(call, [*others, *demo_network.CROWD_APPS])


class StockDemoUnchangedTests(unittest.TestCase):
    def test_stock_nodes_keep_their_synthetic_state(self):
        busy = demo.snapshot("1998", 1_800_000_003.0)  # phase 3: local RF
        self.assertEqual(busy["node"], "1998")
        self.assertTrue(busy["rx_keyed"])
        self.assertEqual([conn["node"] for conn in busy["conns"]], ["27339", "28404", "3000001"])
        self.assertEqual(busy["linked"], 7)
        self.assertNotIn("tree", busy)  # Fork feature (open hubs, arakasi1/sm-elite#244): the hub demo's only
        second = demo.snapshot("1999", 1_800_000_003.0)
        self.assertEqual((second["node"], second["conns"]), ("1999", []))
        # Any other node number still gets the stock repeater's payload, as tests rely on.
        self.assertEqual(demo.snapshot("2000", 1_800_000_003.0)["node"], "1998")

    def test_stock_commands_are_accepted(self):
        self.assertEqual(demo.command_result("rpt cmd 1998 ilink 3 2000", "1998"), "OK: demo accepted `rpt cmd 1998 ilink 3 2000`")
        self.assertEqual(demo.command_result("core show uptime"), "OK: demo accepted `core show uptime`")


if __name__ == "__main__":
    unittest.main()
