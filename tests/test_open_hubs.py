"""Open hubs (spec #240, arakasi1/sm-elite#245): a lone visitor that brings too many nodes is dropped (ADR 0008).

The demo engine on the test's clock, as the bridge watch's tests drive it: Event 2 is the open hub, with
``max_behind = 2``, visitors are dialed straight on the demo network, as DTMF would, and ``watch()`` is one round of
the watcher, which reads every node of ours fresh. With the hub demo's ``private_below = 1950``, the Statewide net
(1986) brings 4 that count (40 behind it, less 35 private ones and its own hotspot on its callsign) and the event net
(1983) brings 2.
"""

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_bridge_watch import BRIDGE, bridge
from test_manager_verbs import network
from test_node_roles import load_logged
from test_scheduled_links import CANYON, EVENT_1, EVENT_2, EVENT_GUEST, HUB, PARTNER_HUB, RunnerCase, at, nodes

from smelite import demo, demo_network, limited_view
from smelite.actions import ActionLog
from smelite.astdb import NodeDirectory
from smelite.auth import AuthStore
from smelite.config import NodeConfig, Settings, load_settings
from smelite.monitor import Engine

VISITOR, STATEWIDE = "1984", "1986"
SPARE, SPARE_2, SPARE_3 = "1957", "1958", "1959"  # public numbers nothing else in the demo uses, none in its directory
ROOT = Path(__file__).resolve().parents[1]
HUB_DEMO = ROOT / "config" / "hub-demo" / "smelite.ini"


class OpenHubSettingTests(unittest.TestCase):
    def test_max_behind_is_a_whole_number_where_unset_is_not_watched_and_0_is_a_limit(self):
        settings, logged = load_logged("""\
            [1993]
            host = hub.example
            role = hub
            max_behind = 3
            multinodes = 1994,1995,1996

            [1994]
            role = hub
            max_behind = 0

            [1995]
            role = hub

            [1996]
            role = hub
            max_behind = lots
            """)
        self.assertEqual([settings.node_info(node).max_behind for node in ("1993", "1994", "1995", "1996")],
                         [3, 0, None, None])
        self.assertEqual(logged, ["nodes.ini [1996]: ignoring max_behind = lots (expected a whole number, 0 or more)"])

    def test_behind_exempt_is_node_numbers_comma_or_space_separated_and_unset_is_none(self):
        # arakasi1/sm-elite#250
        settings, logged = load_logged("""\
            [1993]
            host = hub.example
            role = hub
            max_behind = 3
            behind_exempt = 1983, 1986 1987
            multinodes = 1994,1995

            [1994]
            role = hub
            max_behind = 0
            behind_exempt = 1957,N0XKD

            [1995]
            role = hub
            max_behind = 2
            """)
        self.assertEqual([sorted(settings.node_info(node).behind_exempt) for node in ("1993", "1994", "1995")],
                         [["1983", "1986", "1987"], ["1957"], []])
        self.assertEqual(logged, ["nodes.ini [1994]: ignoring N0XKD in behind_exempt (expected node numbers)"])

    def test_private_below_is_2000_unless_the_site_sets_it(self):
        def private_below(database):
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "smelite.ini"
                path.write_text(f"[server]\ndata_dir = data\n[database]\n{database}\n", encoding="utf-8")
                return load_settings(path).private_below

        self.assertEqual(private_below(""), 2000)
        self.assertEqual(private_below("private_below = 1950"), 1950)
        with self.assertLogs("smelite", "WARNING"):
            self.assertEqual(private_below("private_below = soon"), 2000)

    def test_the_hub_demo_makes_event_2_open(self):
        settings = load_settings(HUB_DEMO)
        self.assertEqual({node: settings.node_info(node).max_behind for node in settings.monitored_ids()
                          if settings.node_info(node).max_behind is not None}, {EVENT_2: 2})
        self.assertEqual(settings.private_below, 1950)


class OpenHubCase(RunnerCase):
    """The scheduled-links harness with Event 2 open (``max_behind = 2``) and the hub demo's private range."""

    max_behind = 2

    def site_nodes(self):
        found = nodes(self.control)
        for node in found:
            if node.node == EVENT_2:
                node.network.max_behind = self.max_behind
        return found

    def start_service(self):
        super().start_service()
        self.engine.settings.private_below = 1950

    async def watch(self, clock=None):
        """One round of the watcher, at ``clock`` or the test's time now; ``sent`` holds what it sent."""
        if clock is not None:
            self.now = at(clock)
        self.sent.clear()
        await self.engine.open_hubs.tick(self.now)

    async def settle(self, rounds=2):
        """Rounds enough for a link that is up to have its list at the hub, and be judged."""
        for _ in range(rounds):
            await self.watch()

    def silence(self, *nodes):
        """These nodes stop answering."""
        poll = self.engine._poll_node

        async def silent(node):
            return {"node": node, "online": False, "conns": [], "tree": []} if node in nodes else await poll(node)

        self.engine._poll_node = silent

    def tree(self, node=EVENT_2):
        return demo.snapshot(node, self.now, links=self.links)["tree"]

    async def watch_late(self, tree):
        """One round in which Event 2's tree is still ``tree``: a change elsewhere hasn't reached it yet."""
        poll = self.engine._poll_node

        async def late(node):
            snapshot = await poll(node)
            return {**snapshot, "tree": tree} if node == EVENT_2 else snapshot

        self.engine._poll_node = late
        try:
            await self.watch()
        finally:
            self.engine._poll_node = poll


class LoneVisitorTests(OpenHubCase):
    async def test_a_lone_visitor_with_more_than_max_behind_is_dropped_and_the_log_gives_the_count(self):
        self.dial(STATEWIDE, EVENT_2)
        await self.settle()
        self.assertEqual(self.sent, [f"{EVENT_2} ilink 11 {STATEWIDE}"])
        self.assertEqual(self.linked(EVENT_2), {})
        self.assertEqual(self.entries(), [("open hub drop", EVENT_2, STATEWIDE, "done")])
        self.assertEqual(self.details(), ["4 behind"])

    async def test_a_visitor_with_nothing_behind_it_stays(self):
        self.dial(VISITOR, EVENT_2)
        await self.settle(3)
        self.assertEqual((self.sent, self.entries()), ([], []))
        self.assertIn(VISITOR, self.linked(EVENT_2))

    async def test_a_lone_visitor_with_max_behind_stays(self):
        self.drop(EVENT_1, EVENT_GUEST)
        self.dial(EVENT_GUEST, EVENT_2)  # 2 that count
        await self.settle(3)
        self.assertEqual((self.sent, self.entries()), ([], []))

    async def test_a_lone_visitor_that_goes_over_later_is_dropped_on_a_later_round(self):
        self.dial(VISITOR, EVENT_2)
        await self.settle()
        self.dial(SPARE, VISITOR)  # as by DTMF on the visitor's own node, long after it connected
        self.dial(SPARE_2, VISITOR)
        await self.watch("19:10")
        self.assertEqual(self.sent, [])
        self.dial(SPARE_3, VISITOR)
        await self.watch("19:20")
        self.assertEqual(self.sent, [f"{EVENT_2} ilink 11 {VISITOR}"])
        self.assertEqual(self.details(), ["3 behind"])

    async def test_a_member_is_watched_like_a_visitor(self):
        self.engine.class_rule.set_members([STATEWIDE])
        self.dial(STATEWIDE, EVENT_2)
        await self.settle()
        self.assertEqual(self.entries(), [("open hub drop", EVENT_2, STATEWIDE, "done")])

    async def test_a_linked_net_the_hub_dialed_is_never_dropped(self):
        self.dial(EVENT_2, STATEWIDE)
        await self.settle(3)
        self.assertEqual((self.sent, self.entries()), ([], []))

    async def test_a_partner_hub_joined_to_it_is_never_dropped(self):
        # The partner hub has its own station on it, a visitor there that the open hub doesn't watch.
        self.dial(PARTNER_HUB, EVENT_2)
        await self.settle(3)
        self.assertEqual((self.sent, self.entries()), ([], []))

    async def test_an_app_user_is_never_dropped_and_leaves_a_visitor_alone(self):
        self.dial("N0XKD", EVENT_2)
        self.dial(STATEWIDE, EVENT_2)
        await self.settle()
        self.assertEqual(self.sent, [f"{EVENT_2} ilink 11 {STATEWIDE}"])
        await self.settle()
        self.assertEqual(self.sent, [])
        self.assertIn("N0XKD", self.linked(EVENT_2))

    async def test_a_hub_without_max_behind_is_not_watched(self):
        self.drop(EVENT_1, EVENT_GUEST)
        self.dial(STATEWIDE, EVENT_1)
        await self.settle(3)
        self.assertEqual((self.sent, self.entries()), ([], []))

    async def test_a_newly_connected_visitor_is_judged_only_once_its_list_has_reached_the_hub(self):
        # The demo shows the far end's whole tree at once, even while connecting; app_rpt sends it just after.
        self.dial(STATEWIDE, EVENT_2, made=self.now, connecting=5)
        await self.settle()
        self.assertEqual(self.sent, [])
        self.now += 6
        await self.watch()
        self.assertEqual(self.sent, [])
        await self.watch()
        self.assertEqual(self.sent, [f"{EVENT_2} ilink 11 {STATEWIDE}"])

    async def test_two_visitors_that_arrive_together_drop_nobody(self):
        self.dial(VISITOR, EVENT_2)
        self.dial(STATEWIDE, EVENT_2)
        await self.settle(3)
        self.assertEqual((self.sent, self.entries()), ([], []))

    async def test_on_a_hub_joined_to_it_the_visitor_is_still_alone_and_dropped(self):
        self.drop(EVENT_1, EVENT_GUEST)
        self.dial(EVENT_1, EVENT_2)
        self.dial(STATEWIDE, EVENT_2)
        await self.settle()
        self.assertEqual(self.entries(), [("open hub drop", EVENT_2, STATEWIDE, "done")])

    async def test_nobody_is_dropped_while_a_node_of_ours_in_the_group_cant_be_read(self):
        self.drop(EVENT_1, EVENT_GUEST)
        self.dial(EVENT_1, EVENT_2)
        self.dial(STATEWIDE, EVENT_2)
        poll = self.engine._poll_node
        self.silence(EVENT_1)
        await self.settle(3)
        self.assertEqual(self.sent, [])
        self.engine._poll_node = poll
        await self.watch()
        self.assertEqual(self.sent, [f"{EVENT_2} ilink 11 {STATEWIDE}"])


    async def test_a_net_that_just_left_the_group_isnt_put_behind_the_visitor_left_alone(self):
        self.drop(EVENT_1, EVENT_GUEST)
        self.dial(EVENT_1, EVENT_2)
        self.dial(EVENT_1, STATEWIDE)  # a Linked net on the hub joined to it
        self.dial(VISITOR, EVENT_2)
        await self.settle(3)
        stale = self.tree()
        self.drop(EVENT_1, STATEWIDE)
        await self.watch_late(stale)  # Event 1 no longer shows the net, but its new list hasn't reached Event 2
        await self.settle(3)
        self.assertEqual((self.sent, self.entries()), ([], []))

    async def test_a_repeater_that_leaves_a_joined_hub_with_its_net_doesnt_put_the_net_behind_the_visitor_left(self):
        self.drop(EVENT_1, EVENT_GUEST)
        self.drop(CANYON, HUB)
        self.dial(EVENT_1, EVENT_2)
        self.dial(CANYON, EVENT_1)
        self.dial(CANYON, STATEWIDE)  # a net our repeater dialed: 40 behind it, the visitor's far end not among them
        self.dial(VISITOR, EVENT_2)
        await self.settle(3)
        self.assertEqual((self.sent, self.entries()), ([], []))
        stale = self.tree()
        self.drop(EVENT_1, CANYON)
        await self.watch_late(stale)  # the repeater has left the group, but the net is still in Event 2's tree
        await self.settle(3)
        self.assertEqual((self.sent, self.entries()), ([], []))


class Private0Tests(OpenHubCase):
    max_behind = 0

    async def test_max_behind_0_drops_a_lone_visitor_with_one_node_behind_it(self):
        self.dial(VISITOR, EVENT_2)
        await self.settle()
        self.assertEqual(self.sent, [])
        self.dial("1940", VISITOR)  # private
        await self.watch()
        self.assertEqual(self.sent, [])
        self.dial(SPARE, VISITOR)
        await self.watch()
        self.assertEqual(self.details(), ["1 behind"])

    async def test_an_app_user_or_repeater_that_just_left_a_joined_hub_isnt_put_behind_the_visitor(self):
        self.drop(EVENT_1, EVENT_GUEST)
        self.dial(EVENT_1, EVENT_2)
        self.dial("N0XKD", EVENT_1)
        self.drop(CANYON, HUB)
        self.dial(EVENT_1, CANYON)
        self.dial(VISITOR, EVENT_2)
        await self.settle(3)
        for gone in ("N0XKD", CANYON):
            with self.subTest(gone=gone):
                stale = self.tree()
                self.drop(EVENT_1, gone)
                await self.watch_late(stale)
                await self.settle(3)
                self.assertEqual((self.sent, self.entries()), ([], []))

    async def test_two_unregistered_nodes_are_not_on_the_same_callsign(self):
        self.dial(SPARE, EVENT_2)
        self.dial(SPARE_2, SPARE)
        await self.settle()
        self.assertEqual(self.entries(), [("open hub drop", EVENT_2, SPARE, "done")])


class CountTests(OpenHubCase):
    max_behind = 4

    async def test_echolink_counts_like_any_public_node(self):
        self.dial(STATEWIDE, EVENT_2)  # 4: private ones and its own hotspot don't count, its two EchoLink nodes do
        await self.settle(3)
        self.assertEqual(self.sent, [])
        self.dial("3000009", STATEWIDE)
        await self.watch()
        self.assertEqual(self.details(), ["5 behind"])

    async def test_growth_once_it_isnt_alone_drops_nobody(self):
        self.dial(STATEWIDE, EVENT_2)
        await self.settle(3)
        self.dial(VISITOR, EVENT_2)
        await self.settle()
        self.dial("3000009", STATEWIDE)  # whose this is can't be told: the visitor came first
        await self.settle(3)
        self.assertEqual((self.sent, self.entries()), ([], []))


class LoopTests(OpenHubCase):
    """Loops (#247) are dropped from the open hub whatever ``max_behind`` is: well above anything here."""

    max_behind = 99

    async def test_a_visitor_on_the_open_hub_and_another_hub_of_ours_is_dropped_from_the_open_hub_only(self):
        self.dial(VISITOR, EVENT_2)
        self.dial(VISITOR, HUB)
        await self.watch()  # exact from the two reads: no round to wait for its list
        self.assertEqual(self.sent, [f"{EVENT_2} ilink 11 {VISITOR}"])
        self.assertEqual(self.entries(), [("open hub drop", EVENT_2, VISITOR, "done")])
        self.assertEqual(self.details(), [f"loop via {HUB}"])
        self.assertIn(VISITOR, self.linked(HUB))

    async def test_a_visitor_on_the_open_hub_and_a_hub_joined_to_it_is_a_loop_too(self):
        self.drop(EVENT_1, EVENT_GUEST)
        self.dial(EVENT_1, EVENT_2)
        self.dial(VISITOR, EVENT_2)
        self.dial(VISITOR, EVENT_1)
        await self.watch()
        self.assertEqual(self.sent, [f"{EVENT_2} ilink 11 {VISITOR}"])
        self.assertEqual(self.details(), [f"loop via {EVENT_1}"])
        self.assertIn(VISITOR, self.linked(EVENT_1))

    async def test_a_lone_visitor_with_one_of_our_hubs_behind_it_is_a_loop_named_by_where_it_came_in(self):
        self.dial(VISITOR, EVENT_2)
        await self.settle()
        self.dial(SPARE, VISITOR)  # and the spare dials our hub, so the hub and its repeaters are behind the visitor
        self.dial(SPARE, HUB)
        await self.watch()
        self.assertEqual(self.sent, [f"{EVENT_2} ilink 11 {VISITOR}"])
        self.assertEqual(self.details(), [f"loop via {HUB}"])
        self.assertIn(SPARE, self.linked(HUB))

    async def test_a_visitor_with_one_of_our_hubs_behind_it_is_judged_only_once_its_list_has_reached_the_hub(self):
        self.dial(SPARE, VISITOR)
        self.dial(SPARE, HUB)
        self.dial(VISITOR, EVENT_2, made=self.now, connecting=5)
        await self.settle()
        self.assertEqual(self.sent, [])
        self.now += 6
        await self.watch()
        self.assertEqual(self.sent, [])
        await self.watch()
        self.assertEqual(self.details(), [f"loop via {HUB}"])

    async def test_a_member_makes_a_loop_like_a_visitor(self):
        self.engine.class_rule.set_members([VISITOR])
        self.dial(VISITOR, EVENT_2)
        self.dial(VISITOR, HUB)
        await self.watch()
        self.assertEqual(self.entries(), [("open hub drop", EVENT_2, VISITOR, "done")])
        self.assertEqual(self.details(), [f"loop via {HUB}"])

    async def test_a_repeater_on_a_hub_joined_to_it_is_never_a_loop_while_it_stays_or_as_it_leaves(self):
        self.drop(EVENT_1, EVENT_GUEST)
        self.drop(CANYON, HUB)
        self.dial(EVENT_1, EVENT_2)
        self.dial(CANYON, EVENT_1)
        self.dial(VISITOR, EVENT_2)
        await self.settle(3)
        self.assertEqual((self.sent, self.entries()), ([], []))
        stale = self.tree()
        self.drop(EVENT_1, EVENT_2)  # Event 1 and Canyon leave; Event 2's tree holds them a moment longer
        await self.watch_late(stale)
        await self.settle(3)
        self.assertEqual((self.sent, self.entries()), ([], []))

    async def test_a_visitor_still_connecting_to_another_hub_of_ours_is_a_loop_once_that_link_is_up(self):
        self.dial(VISITOR, EVENT_2)
        self.dial("1974", EVENT_2)  # not alone, so only the two direct links can tell
        await self.settle()
        self.dial(VISITOR, HUB, made=self.now, connecting=5)
        await self.watch()
        self.assertEqual(self.sent, [])
        self.now += 6
        await self.watch()
        self.assertEqual(self.details(), [f"loop via {HUB}"])

    async def test_a_visitor_on_another_hub_of_ours_still_connecting_to_the_open_hub_is_a_loop_once_it_is_up(self):
        self.dial(VISITOR, HUB)
        self.dial("1974", EVENT_2)
        await self.settle()
        self.dial(VISITOR, EVENT_2, made=self.now, connecting=5)
        await self.watch()
        self.assertEqual(self.sent, [])
        self.now += 6
        await self.watch()
        self.assertEqual(self.details(), [f"loop via {HUB}"])

    async def test_a_loop_on_another_hub_is_dropped_while_a_hub_joined_to_the_open_one_cant_be_read(self):
        self.drop(EVENT_1, EVENT_GUEST)
        self.dial(EVENT_1, EVENT_2)
        self.dial(VISITOR, EVENT_2)
        self.dial(VISITOR, HUB)
        self.silence(EVENT_1)
        await self.watch()
        self.assertEqual(self.details(), [f"loop via {HUB}"])

    async def test_the_same_node_on_two_hubs_without_max_behind_is_left_alone(self):
        self.drop(EVENT_1, EVENT_GUEST)
        self.dial(VISITOR, EVENT_1)
        self.dial(VISITOR, HUB)
        await self.settle(3)
        self.assertEqual((self.sent, self.entries()), ([], []))


class Loop0Tests(LoopTests):
    max_behind = 0


class ArrivalTests(OpenHubCase):
    """arakasi1/sm-elite#246: beside other outside links, what a newcomer brings in its arrival window is its own."""

    async def rounds(self, count=1, seconds=2):
        """``count`` rounds, the test's clock moving on ``seconds`` before each."""
        for _ in range(count):
            self.now += seconds
            await self.watch()

    async def before_newcomer(self):
        """Rounds enough for what is linked now to be settled and past every arrival window."""
        await self.rounds(3)
        await self.rounds(seconds=30)

    def clear(self, *nodes):
        """Every link of these nodes is gone, as between two cases."""
        self.links.links = [link for link in self.links.links if not {link.caller, link.callee} & set(nodes)]

    async def test_a_newcomer_beside_another_visitor_that_brings_too_many_is_dropped_and_the_other_stays(self):
        self.dial(VISITOR, EVENT_2)
        await self.before_newcomer()
        self.dial(STATEWIDE, EVENT_2)
        await self.rounds(2)
        self.assertEqual(self.entries(), [("open hub drop", EVENT_2, STATEWIDE, "done")])
        self.assertEqual(self.details(), ["4 behind"])
        self.assertEqual(set(self.linked(EVENT_2)), {VISITOR})

    async def test_a_dropped_newcomer_that_dials_in_again_beside_another_visitor_is_dropped_again(self):
        self.dial(SPARE, EVENT_2)
        await self.before_newcomer()
        self.dial(STATEWIDE, EVENT_2)
        await self.rounds(3)  # dropped, and gone
        self.dial(STATEWIDE, EVENT_2)  # a permanent link redials: its own drop is no other link's change
        await self.rounds(2)
        self.assertEqual(self.sent, [f"{EVENT_2} ilink 11 {STATEWIDE}"])

    async def test_a_newcomer_redialing_within_one_round_beside_another_visitor_is_dropped_again(self):
        self.dial(SPARE, EVENT_2)
        await self.before_newcomer()
        self.dial(STATEWIDE, EVENT_2)
        await self.rounds(2)
        self.assertEqual(self.sent, [f"{EVENT_2} ilink 11 {STATEWIDE}"])
        self.now += 2
        self.dial(STATEWIDE, EVENT_2, made=self.now - 1)  # back before a round could see it gone (#249)
        await self.watch()
        self.assertEqual(self.sent, [f"{EVENT_2} ilink 11 {STATEWIDE}"])

    async def test_a_link_redialing_within_one_round_is_a_change_in_a_newcomers_window(self):
        self.dial(SPARE, EVENT_2)
        await self.before_newcomer()
        self.dial(VISITOR, EVENT_2)
        await self.rounds(2)
        self.now += 2
        self.drop(SPARE, EVENT_2)
        self.dial(SPARE, EVENT_2, made=self.now - 1)  # the other visitor dropped and dialed in again within the round
        await self.watch()
        for spare in (SPARE_2, SPARE_3, "1974"):
            self.dial(spare, VISITOR)
        await self.rounds(3)
        self.assertEqual(self.entries(), [])

    async def test_a_newcomer_that_links_more_nodes_in_within_its_window_is_dropped_once_that_puts_it_over(self):
        self.drop(EVENT_1, EVENT_GUEST)
        self.dial(EVENT_GUEST, EVENT_2)  # a visitor that has been there a while, with its 2
        await self.before_newcomer()
        self.dial(VISITOR, EVENT_2)
        await self.rounds(2)
        for spare in (SPARE, SPARE_2):  # as by DTMF on the visitor's own node, seconds after it connected
            self.dial(spare, VISITOR)
            await self.rounds()
        self.assertEqual(self.entries(), [])
        self.dial(SPARE_3, VISITOR)
        await self.rounds()
        self.assertEqual(self.sent, [f"{EVENT_2} ilink 11 {VISITOR}"])
        self.assertEqual(self.details(), ["3 behind"])
        self.assertIn(EVENT_GUEST, self.linked(EVENT_2))

    async def test_nodes_that_drop_off_a_net_and_come_back_in_a_newcomers_window_arent_its_growth(self):
        self.dial(EVENT_2, "1987")  # a net Event 2 dialed, with three more on it
        for spare in (SPARE, SPARE_2, SPARE_3):
            self.dial(spare, "1987")
        await self.before_newcomer()
        self.dial(VISITOR, EVENT_2)
        await self.rounds(2)
        for spare in (SPARE, SPARE_2, SPARE_3):  # each gone a round: the tree ends as it was when the newcomer came
            self.drop(spare, "1987")
            await self.rounds()
            self.dial(spare, "1987")
            await self.rounds()
        await self.rounds(3)
        self.assertEqual(self.entries(), [])

    async def test_one_of_ours_that_drops_out_of_the_tree_and_comes_back_in_a_newcomers_window_is_no_loop(self):
        self.dial(EVENT_2, "1987")  # a net Event 2 dialed, which a node on a net the hub dialed is on too
        self.dial(HUB, SPARE)
        self.dial(SPARE, "1987")
        await self.before_newcomer()
        self.dial(VISITOR, EVENT_2)
        await self.rounds(2)
        self.drop(SPARE, "1987")  # the hub leaves Event 2's tree for a round, its own links unchanged
        await self.rounds()
        self.dial(SPARE, "1987")
        await self.rounds(3)
        self.assertEqual(self.entries(), [])

    async def test_growth_after_a_newcomers_window_beside_another_outside_link_drops_nobody(self):
        self.drop(EVENT_1, EVENT_GUEST)
        self.dial(EVENT_GUEST, EVENT_2)
        await self.before_newcomer()
        self.dial(VISITOR, EVENT_2)
        await self.rounds(2)
        await self.rounds(seconds=8)  # 10 s since it was first seen: its window is over
        for spare in (SPARE, SPARE_2, SPARE_3):
            self.dial(spare, VISITOR)
        await self.rounds(3)
        self.assertEqual(self.entries(), [])

    async def test_growth_while_another_outside_link_stirred_in_the_window_drops_nobody(self):
        def appears():
            self.dial("1974", EVENT_2)

        def changes():
            self.drop(STATEWIDE, EVENT_2)
            self.dial(STATEWIDE, EVENT_2, mode="Monitor")

        def drops():
            self.drop(SPARE, EVENT_2)

        def links_out():
            self.dial(EVENT_2, SPARE_2)

        for stir in (appears, changes, drops, links_out):
            with self.subTest(stir.__name__):
                self.clear(EVENT_2, VISITOR)
                self.dial(STATEWIDE, EVENT_2)
                self.dial(SPARE, EVENT_2)
                await self.before_newcomer()
                logged = len(self.entries())
                self.dial(VISITOR, EVENT_2)
                await self.rounds(2)
                stir()
                await self.rounds(2)
                for spare in (SPARE_3, "1976", "1977"):
                    self.dial(spare, VISITOR)
                await self.rounds(3)
                self.assertEqual(self.entries()[logged:], [])

    async def test_two_newcomers_in_one_window_drop_nobody(self):
        for apart in (0, 1, 4):  # rounds 2 s apart: 8 s, still inside one 10 s window
            with self.subTest(apart=apart):
                self.clear(EVENT_2)
                self.dial(SPARE, EVENT_2)
                await self.before_newcomer()
                logged = len(self.entries())
                self.dial(VISITOR, EVENT_2)
                await self.rounds(apart)
                self.dial(STATEWIDE, EVENT_2)
                await self.rounds(3)
                self.assertEqual(self.entries()[logged:], [])

    async def test_a_hub_joined_to_another_of_ours_or_linked_out_to_a_net_still_drops_a_newcomer_at_arrival(self):
        def joined():
            self.dial(EVENT_1, EVENT_2)  # Event 1 keeps its guest net, an outside link with 2 that count

        def linked_out():
            self.dial(EVENT_2, "1987")  # a net Event 2 dialed, 2 that count

        for group in (joined, linked_out):
            with self.subTest(group.__name__):
                self.clear(EVENT_2)
                group()
                await self.before_newcomer()
                self.dial(STATEWIDE, EVENT_2)
                await self.rounds(2)
                self.assertEqual(self.sent, [f"{EVENT_2} ilink 11 {STATEWIDE}"])
        self.assertEqual(self.details(), ["4 behind"])  # the second drop of it is counted for later (#249)

    async def test_changes_on_our_own_nodes_in_a_window_arent_pinned_on_the_newcomer(self):
        self.drop(CANYON, HUB)
        self.dial(CANYON, STATEWIDE)  # a repeater on a net it dialed, 4 that count

        def repeater_joins():
            self.dial(CANYON, EVENT_2)

        def hub_links_out():
            self.dial(EVENT_2, "1987")

        def hub_joins():  # one of ours, through ours: never a loop
            self.dial(HUB, EVENT_2)

        for change in (repeater_joins, hub_links_out, hub_joins):
            with self.subTest(change.__name__):
                self.clear(EVENT_2)
                self.dial(SPARE, EVENT_2)
                await self.before_newcomer()
                logged = len(self.entries())
                self.dial(VISITOR, EVENT_2)
                await self.rounds(2)
                change()
                await self.rounds(3)
                self.assertEqual(self.entries()[logged:], [])
                self.assertIn(VISITOR, self.linked(EVENT_2))

    async def test_a_newcomer_beside_another_visitor_that_brings_one_of_our_nodes_is_dropped_as_a_loop(self):
        self.dial(SPARE, EVENT_2)
        self.dial(HUB, SPARE_2)  # a net the hub dialed, which the newcomer is on too
        self.dial(VISITOR, SPARE_2)
        await self.before_newcomer()
        self.dial(VISITOR, EVENT_2)
        await self.rounds(2)
        self.assertEqual(self.entries(), [("open hub drop", EVENT_2, VISITOR, "done")])
        self.assertEqual(self.details(), [f"loop via {HUB}"])
        self.assertIn(SPARE, self.linked(EVENT_2))

    async def test_ours_reaching_the_tree_through_another_visitor_in_a_window_isnt_pinned_on_the_newcomer(self):
        self.dial(SPARE, EVENT_2)
        self.dial(SPARE_2, SPARE)  # the other visitor's own node
        await self.before_newcomer()
        self.dial(VISITOR, EVENT_2)
        await self.rounds(2)
        self.dial(HUB, SPARE_2)  # the hub dials it: the loop is through the other visitor, which can't be told
        await self.rounds(3)
        self.assertEqual(self.entries(), [])

    async def test_a_connecting_newcomer_is_dropped_only_once_it_was_established_a_round_before(self):
        self.dial(VISITOR, EVENT_2)
        await self.before_newcomer()
        self.dial(STATEWIDE, EVENT_2, made=self.now, connecting=5)
        await self.rounds(3)
        self.assertEqual(self.sent, [])
        await self.rounds()
        self.assertEqual(self.sent, [f"{EVENT_2} ilink 11 {STATEWIDE}"])

    async def test_links_up_at_a_restart_are_past_their_window(self):
        self.dial(STATEWIDE, EVENT_2)
        self.dial(VISITOR, EVENT_2)
        await self.restart()
        await self.rounds(2)
        for spare in (SPARE, SPARE_2, SPARE_3):
            self.dial(spare, VISITOR)
        await self.rounds(3)
        self.assertEqual(self.entries(), [])

    async def test_a_window_while_a_node_of_ours_in_the_group_cant_be_read_pins_nothing(self):
        self.drop(EVENT_1, EVENT_GUEST)
        self.dial(EVENT_1, EVENT_2)
        self.dial(SPARE, EVENT_2)
        await self.before_newcomer()
        self.dial(VISITOR, EVENT_2)
        await self.rounds(2)
        poll = self.engine._poll_node
        self.silence(EVENT_1)
        await self.rounds()
        self.engine._poll_node = poll
        await self.rounds()
        for spare in (SPARE_2, SPARE_3, "1974"):
            self.dial(spare, VISITOR)
        await self.rounds(3)
        self.assertEqual(self.entries(), [])

    async def test_a_newcomer_on_a_hub_without_max_behind_is_not_watched(self):
        self.dial(STATEWIDE, EVENT_1)  # beside Event 1's guest net
        await self.rounds(3)
        self.assertEqual(self.sent, [])


class PacingTests(OpenHubCase):
    async def test_a_drop_refused_is_logged_and_sent_again_later_not_every_round(self):
        self.on_send = lambda command, local: "Error: try later"
        self.dial(STATEWIDE, EVENT_2)
        await self.settle()
        self.assertEqual(self.entries(), [("open hub drop", EVENT_2, STATEWIDE, "failed")])
        self.assertEqual(self.details(), ["4 behind: try later"])
        await self.watch("19:00:10")
        self.assertEqual(self.sent, [])
        self.on_send = None
        await self.watch("19:00:31")
        self.assertEqual(self.sent, [f"{EVENT_2} ilink 11 {STATEWIDE}"])
        self.assertEqual(self.linked(EVENT_2), {})

    async def test_what_leaves_a_visitor_no_longer_alone_is_no_longer_behind_it(self):
        self.on_send = lambda command, local: "Error: try later"
        self.dial(VISITOR, EVENT_2)
        await self.settle()
        for spare in (SPARE, SPARE_2, SPARE_3):
            self.dial(spare, VISITOR)
        await self.watch()
        self.assertEqual(self.details(), ["3 behind: try later"])
        self.dial("1974", EVENT_2)
        await self.watch()
        self.drop(SPARE, VISITOR)
        self.drop(SPARE_2, VISITOR)
        self.on_send = None
        await self.watch("19:00:31")
        self.assertEqual(self.sent, [])

    async def test_a_round_the_hub_doesnt_answer_doesnt_send_a_refused_drop_again_early(self):
        self.on_send = lambda command, local: "Error: try later"
        self.dial(STATEWIDE, EVENT_2)
        await self.settle()
        self.assertEqual(len(self.entries()), 1)
        poll = self.engine._poll_node
        self.silence(EVENT_2)
        await self.watch("19:00:02")
        self.engine._poll_node = poll
        for second in (4, 6, 8):
            await self.watch(f"19:00:0{second}")
            self.assertEqual(self.sent, [], second)
        await self.watch("19:00:31")
        self.assertEqual(self.sent, [f"{EVENT_2} ilink 11 {STATEWIDE}"])

    async def test_a_node_that_dials_in_again_is_judged_again(self):
        self.dial(STATEWIDE, EVENT_2)
        await self.settle()
        await self.watch()
        self.dial(STATEWIDE, EVENT_2)
        await self.settle()
        self.assertEqual(self.sent, [f"{EVENT_2} ilink 11 {STATEWIDE}"])
        self.assertEqual(len(self.entries()), 1)  # #249: dropped again so soon, it waits for the next summary line

    async def test_a_lone_visitor_already_up_at_a_restart_is_still_judged(self):
        self.dial(VISITOR, EVENT_2)
        await self.settle()
        await self.restart()
        self.dial(SPARE, VISITOR)
        self.dial(SPARE_2, VISITOR)
        self.dial(SPARE_3, VISITOR)
        await self.settle()
        self.assertEqual(self.details(), ["3 behind"])


class RedialTests(OpenHubCase):
    """A node that comes back after each drop (arakasi1/sm-elite#249): dropped each time, logged in full once and then
    once per 10 minutes with a count, and the hub has a ⚠ naming it until it stays away 10 minutes."""

    async def comes_back(self, clock, gap=1):
        """The net dials in again, ``gap`` seconds before a round at ``clock``: within one round, so no read saw it gone."""
        self.now = at(clock)
        self.dial(STATEWIDE, EVENT_2, made=self.now - gap)
        await self.watch()

    async def test_one_back_within_a_round_is_dropped_again_at_once(self):
        self.dial(STATEWIDE, EVENT_2)
        await self.settle()
        await self.comes_back("19:00:04")
        self.assertEqual(self.sent, [f"{EVENT_2} ilink 11 {STATEWIDE}"])
        self.assertEqual(self.linked(EVENT_2), {})

    async def test_it_is_logged_in_full_once_then_once_per_10_minutes_with_a_count(self):
        self.dial(STATEWIDE, EVENT_2)
        await self.settle()
        for minute in range(1, 10):
            await self.comes_back(f"19:0{minute}")
        self.assertEqual(self.details(), ["4 behind"])
        await self.comes_back("19:10")
        await self.comes_back("19:11")
        self.assertEqual(self.details(), ["4 behind", "dropped 9 more times"])
        await self.watch("19:19:59")
        self.assertEqual(len(self.entries()), 2)
        await self.watch("19:20")  # it stopped coming back: what the log hasn't had yet, all the same
        self.assertEqual(self.details(), ["4 behind", "dropped 9 more times", "dropped 2 more times"])
        self.assertEqual(self.entries()[-1], ("open hub drop", EVENT_2, STATEWIDE, "done"))
        await self.watch("19:40")
        self.assertEqual(len(self.entries()), 3)

    async def test_one_back_after_10_minutes_away_is_logged_in_full_again(self):
        self.dial(STATEWIDE, EVENT_2)
        await self.settle()
        await self.comes_back("19:05")
        await self.watch("19:10")  # gone, so judged afresh when it comes back
        await self.comes_back("19:15")
        await self.watch()
        self.assertEqual(self.details(), ["4 behind", "dropped 1 more time", "4 behind"])

    async def test_one_seen_gone_before_it_comes_back_counts_the_same(self):
        self.dial(STATEWIDE, EVENT_2)
        await self.settle()
        await self.watch("19:00:02")  # gone
        self.dial(STATEWIDE, EVENT_2, made=self.now)
        await self.settle()
        self.assertEqual(self.sent, [f"{EVENT_2} ilink 11 {STATEWIDE}"])
        await self.watch("19:10")
        self.assertEqual(self.details(), ["4 behind", "dropped 1 more time"])

    async def test_a_failed_drop_is_logged_in_full_and_counts_for_nothing(self):
        self.dial(STATEWIDE, EVENT_2)
        await self.settle()
        self.on_send = lambda command, local: "Error: try later"
        await self.comes_back("19:01")
        self.on_send = None
        await self.watch("19:01:31")
        await self.watch("19:11:31")
        self.assertEqual(self.details(), ["4 behind", "4 behind: try later", "dropped 1 more time"])

    async def test_a_drop_sent_again_because_the_first_never_showed_is_no_return(self):
        self.on_send = lambda command, local: "OK"  # taken, but the link stays
        self.dial(STATEWIDE, EVENT_2)
        await self.settle()
        await self.watch("19:00:31")
        self.assertEqual(self.sent, [f"{EVENT_2} ilink 11 {STATEWIDE}"])
        self.assertEqual(self.details(), ["4 behind", "4 behind"])
        self.assertIsNone(self.warned())

    def warned(self, user="ada"):
        """Event 2's flag as this user's page gets it (ada is an admin, op may control the hub and two others), or None."""
        return limited_view.flags_for(self.engine, self.auth.get_user(user)).get(EVENT_2)

    async def test_the_hub_has_a_warning_naming_it_while_it_keeps_coming_back_until_it_stays_away_10_minutes(self):
        self.dial(STATEWIDE, EVENT_2)
        await self.settle()
        self.assertIsNone(self.warned())  # dropped once: not coming back, so far
        await self.comes_back("19:01")
        await self.comes_back("19:02")
        flag = {"at": at("19:00"), "kind": "open hub", "cause": "redial", "node": STATEWIDE,
                "reason": f"{STATEWIDE} (N0SWN) keeps dialing in to Event 2 after each drop"}
        self.assertEqual(self.warned(), flag)
        self.assertIsNone(self.warned("op"))  # op may not control Event 2
        await self.watch("19:11:59")
        self.assertEqual(self.warned(), flag)
        await self.watch("19:12")
        self.assertIsNone(self.warned())
        self.assertEqual(self.flags(), {})  # nothing stored

    async def test_two_nodes_that_keep_coming_back_each_have_one(self):
        self.dial(STATEWIDE, EVENT_2)
        await self.settle()
        await self.comes_back("19:01")
        self.dial(SPARE, EVENT_2)
        for behind in (SPARE_2, SPARE_3, "1974"):
            self.dial(behind, SPARE)
        await self.settle()
        self.now = at("19:02")
        self.dial(SPARE, EVENT_2, made=self.now - 1)
        await self.watch()
        flag = self.warned()
        self.assertEqual([flag["node"], *(also["node"] for also in flag["also"])], [STATEWIDE, SPARE])

    async def test_a_stored_failure_and_its_warning_both_show(self):
        await self.engine.flag_failure(EVENT_2, "Sunday Net: failed", 1.0, kind="link")
        self.dial(STATEWIDE, EVENT_2)
        await self.settle()
        await self.comes_back("19:01")
        flag = self.warned()
        self.assertEqual((flag["kind"], flag["reason"]), ("link", "Sunday Net: failed"))
        self.assertEqual([(also["kind"], also["node"]) for also in flag["also"]], [("open hub", STATEWIDE)])
        flags = self.engine.schedule.flags
        flags.see("ada", [EVENT_2], flags.newest())  # the schedule was opened: the stored one goes
        self.assertEqual(self.warned()["kind"], "open hub")
        self.assertNotIn("also", self.warned())

    async def test_a_flag_on_a_hub_without_max_behind_is_as_before(self):
        await self.engine.flag_failure(HUB, "Sunday Net: failed", 1.0, kind="link")
        self.dial(STATEWIDE, EVENT_2)
        await self.settle()
        await self.comes_back("19:01")
        self.assertEqual(limited_view.flags_for(self.engine, self.auth.get_user("op")),
                         {HUB: {"at": 1.0, "reason": "Sunday Net: failed", "kind": "link"}})

    async def test_pages_are_told_only_as_it_changes(self):
        told = []

        async def publish_flags():
            told.append({hub: [flag["node"] for flag in flags] for hub, flags in self.engine.open_hubs.warnings.items()})

        self.engine.hub.publish_flags = publish_flags
        self.dial(STATEWIDE, EVENT_2)
        await self.settle()
        for minute in range(1, 4):
            await self.comes_back(f"19:0{minute}")
        await self.watch("19:13")
        self.assertEqual(told, [{EVENT_2: [STATEWIDE]}, {}])

    async def test_a_restart_starts_the_count_again_from_nothing_stored(self):
        self.dial(STATEWIDE, EVENT_2)
        await self.settle()
        await self.comes_back("19:01")
        await self.restart()
        self.assertIsNone(self.warned())
        self.dial(STATEWIDE, EVENT_2, made=self.now)
        await self.settle()
        self.assertEqual(self.details(), ["4 behind", "4 behind"])
        self.assertIsNone(self.warned())
        await self.watch("19:20")
        self.assertEqual(len(self.entries()), 2)  # the one before the restart is never summed up


class UnreadTests(OpenHubCase):
    """A node of ours in the open hub's group that doesn't answer holds up the watch there (arakasi1/sm-elite#249):
    after a minute the hub has a ⚠ naming it, until it answers or leaves the group."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.dial(EVENT_1, EVENT_2)
        await self.settle()
        self.answers = self.engine._poll_node

    def warned(self):
        return [(flag["kind"], flag["cause"], flag["node"], flag["at"])
                for flags in self.engine.open_hubs.warnings.values() for flag in flags]

    async def test_after_a_minute_the_hub_names_it_until_it_answers(self):
        self.silence(EVENT_1)
        await self.watch("19:00:00")
        await self.watch("19:00:58")
        self.assertEqual(self.engine.open_hubs.warnings, {})
        await self.watch("19:01:00")
        self.assertEqual(self.warned(), [("open hub", "unread", EVENT_1, at("19:00"))])
        [flag] = self.engine.open_hubs.warnings[EVENT_2]
        self.assertTrue(flag["reason"].startswith(EVENT_1), flag["reason"])
        self.engine._poll_node = self.answers
        await self.watch("19:01:02")
        self.assertEqual(self.engine.open_hubs.warnings, {})

    async def test_it_goes_once_the_node_leaves_the_group(self):
        self.silence(EVENT_1)
        await self.watch("19:00:00")
        await self.watch("19:01:00")
        self.assertEqual(set(self.engine.open_hubs.warnings), {EVENT_2})
        self.drop(EVENT_1, EVENT_2)
        await self.watch("19:01:02")
        self.assertEqual(self.engine.open_hubs.warnings, {})

    async def test_one_back_for_a_round_starts_its_minute_again(self):
        self.silence(EVENT_1)
        await self.watch("19:00:00")
        self.engine._poll_node = self.answers
        await self.watch("19:00:30")
        self.silence(EVENT_1)
        await self.watch("19:00:32")
        await self.watch("19:01:20")
        self.assertEqual(self.engine.open_hubs.warnings, {})
        await self.watch("19:01:32")
        self.assertEqual(self.warned(), [("open hub", "unread", EVENT_1, at("19:00:32"))])

    async def test_a_node_of_ours_outside_the_group_or_the_open_hub_itself_gives_none(self):
        for silent in (CANYON, EVENT_2):
            with self.subTest(silent):
                self.engine._poll_node = self.answers
                self.silence(silent)
                await self.watch("19:00:00")
                await self.watch("19:02:00")
                self.assertEqual(self.engine.open_hubs.warnings, {})


class RedialBridgeTests(OpenHubCase):
    def site_nodes(self):
        return [*super().site_nodes(), bridge()]

    async def test_its_warning_and_the_bridges_both_show(self):
        self.dial(BRIDGE, EVENT_2)
        self.dial(EVENT_2, "1987")  # the hub links out: the bridge leaves
        await self.engine.bridge_watch.tick(self.now)
        self.drop(EVENT_2, "1987")
        self.on_send = lambda command, local: "Error: no route" if local == BRIDGE else None
        await self.engine.bridge_watch.tick(self.now + 1)  # its return is refused
        await self.engine.bridge_watch.tick(self.now + 2)
        self.dial(STATEWIDE, EVENT_2)
        await self.settle()
        self.now = at("19:01")
        self.dial(STATEWIDE, EVENT_2, made=self.now - 1)
        await self.watch()
        flag = limited_view.flags_for(self.engine, self.auth.get_user("ada"))[EVENT_2]
        self.assertEqual((flag["kind"], flag["bridge"]), ("bridge", BRIDGE))
        self.assertEqual([(also["kind"], also["node"]) for also in flag["also"]], [("open hub", STATEWIDE)])


class ExemptTests(OpenHubCase):
    """Event 2's exempt nodes (arakasi1/sm-elite#250) are never dropped there, whatever they bring, loops included; a
    loop through one gives the hub a ⚠ naming it until the loop goes."""

    def site_nodes(self):
        found = super().site_nodes()
        for node in found:
            if node.node == EVENT_2:
                node.network.behind_exempt = (STATEWIDE, VISITOR)
        return found

    def warned(self, user="ada"):
        """Event 2's flag as this user's page gets it (ada is an admin, op may control the hub and two others), or None."""
        return limited_view.flags_for(self.engine, self.auth.get_user(user)).get(EVENT_2)

    async def test_one_with_more_than_max_behind_stays_and_is_logged_nowhere_as_a_drop(self):
        self.dial(STATEWIDE, EVENT_2)  # 4 behind it
        await self.settle(3)
        self.assertEqual((self.sent, self.entries()), ([], []))
        self.assertIn(STATEWIDE, self.linked(EVENT_2))
        self.assertIsNone(self.warned())

    async def test_one_on_another_hub_of_ours_too_stays_and_the_hub_has_a_warning_until_the_loop_goes(self):
        self.dial(VISITOR, EVENT_2)
        self.dial(VISITOR, HUB)
        await self.watch()
        await self.watch("19:01")
        self.assertEqual((self.sent, self.entries()), ([], []))
        self.assertIn(VISITOR, self.linked(EVENT_2))
        flag = {"at": at("19:00"), "kind": "open hub", "cause": "loop", "node": VISITOR,
                "reason": f"{VISITOR} (N0VIS) is exempt on Event 2 but makes a loop via Hub"}
        self.assertEqual(self.warned(), flag)
        self.assertIsNone(self.warned("op"))  # op may not control Event 2
        self.drop(VISITOR, HUB)
        await self.watch()
        self.assertIsNone(self.warned())
        self.assertEqual((self.sent, self.entries(), self.flags()), ([], [], {}))

    async def test_one_with_one_of_our_hubs_behind_it_stays_and_the_hub_has_a_warning_until_the_loop_goes(self):
        self.dial(VISITOR, EVENT_2)
        await self.settle()
        self.dial(SPARE, VISITOR)  # and the spare dials our hub, so the hub and its repeaters are behind the visitor
        self.dial(SPARE, HUB)
        await self.watch()
        self.assertEqual((self.sent, self.entries()), ([], []))
        self.assertEqual((self.warned()["cause"], self.warned()["reason"]),
                         ("loop", f"{VISITOR} (N0VIS) is exempt on Event 2 but makes a loop via Hub"))
        self.drop(SPARE, HUB)
        await self.settle()
        self.assertIsNone(self.warned())
        self.assertEqual((self.sent, self.entries()), ([], []))

    async def test_its_warning_for_one_of_ours_behind_it_stays_while_another_visitor_is_there_too(self):
        # With two outside links, which brought our hub can't be told from the tree: the loop is still there.
        self.dial(VISITOR, EVENT_2)
        await self.settle()
        self.dial(SPARE, VISITOR)
        self.dial(SPARE, HUB)
        await self.watch()
        flag = self.warned()
        self.dial("1974", EVENT_2)
        await self.watch("19:01")
        await self.watch("19:01:02")
        self.assertEqual(self.warned(), flag)
        self.drop(SPARE, HUB)
        await self.settle()
        self.assertIsNone(self.warned())
        self.assertEqual((self.sent, self.entries()), ([], []))

    async def test_its_warning_stays_as_it_was_while_the_node_of_ours_it_is_via_isnt_answering(self):
        self.dial(VISITOR, EVENT_2)
        self.dial(VISITOR, HUB)
        await self.watch()
        flag = self.warned()
        poll = self.engine._poll_node
        self.silence(HUB)
        await self.watch("19:01")
        self.assertEqual(self.warned(), flag)
        self.engine._poll_node = poll
        await self.watch()
        self.assertEqual(self.warned(), flag)
        self.drop(VISITOR, HUB)
        await self.watch()
        self.assertIsNone(self.warned())

    async def test_its_warning_goes_with_the_exempt_link_even_while_the_node_of_ours_it_is_via_isnt_answering(self):
        self.dial(VISITOR, EVENT_2)
        self.dial(VISITOR, HUB)
        await self.watch()
        self.silence(HUB)
        self.drop(VISITOR, EVENT_2)
        await self.watch("19:01")
        self.assertIsNone(self.warned())


class ExemptPerHubTests(OpenHubCase):
    """The exempt list is per hub (arakasi1/sm-elite#250): Event 1 is open too, and Event 2 alone lists the net."""

    def site_nodes(self):
        found = super().site_nodes()
        for node in found:
            if node.node == EVENT_1:
                node.network.max_behind = 2
            if node.node == EVENT_2:
                node.network.behind_exempt = (STATEWIDE,)
        return found

    async def test_the_same_node_is_watched_on_an_open_hub_where_it_isnt_listed(self):
        self.drop(EVENT_1, EVENT_GUEST)
        self.dial(STATEWIDE, EVENT_2)
        await self.settle(3)
        self.assertEqual((self.sent, self.entries()), ([], []))
        self.drop(STATEWIDE, EVENT_2)
        await self.watch()
        self.dial(STATEWIDE, EVENT_1)
        await self.settle()
        self.assertEqual(self.sent, [f"{EVENT_1} ilink 11 {STATEWIDE}"])
        self.assertEqual(self.details(), ["4 behind"])

    async def test_on_both_it_is_dropped_from_the_other_for_the_loop_and_the_loop_gone_warns_nobody(self):
        self.drop(EVENT_1, EVENT_GUEST)
        self.dial(STATEWIDE, EVENT_2)
        self.dial(STATEWIDE, EVENT_1)
        await self.watch()
        self.assertEqual(self.sent, [f"{EVENT_1} ilink 11 {STATEWIDE}"])
        self.assertEqual(self.details(), [f"loop via {EVENT_2}"])
        self.assertIn(STATEWIDE, self.linked(EVENT_2))
        self.assertEqual(self.engine.open_hubs.warnings, {})  # its other end is being dropped: no loop left to tell of
        await self.settle()
        self.assertEqual(self.engine.open_hubs.warnings, {})

    async def test_while_the_other_refuses_its_drop_the_loop_stays_told_through_each_resend(self):
        self.on_send = lambda command, local: "Error: try later"
        self.drop(EVENT_1, EVENT_GUEST)
        self.dial(STATEWIDE, EVENT_2)
        self.dial(STATEWIDE, EVENT_1)
        await self.watch()  # refused
        await self.watch("19:00:02")
        [flag] = self.engine.open_hubs.warnings[EVENT_2]
        self.assertEqual((flag["cause"], flag["node"]), ("loop", STATEWIDE))
        await self.watch("19:00:31")
        self.assertEqual(self.sent, [f"{EVENT_1} ilink 11 {STATEWIDE}"])  # sent again
        self.assertEqual(self.engine.open_hubs.warnings[EVENT_2], [flag])


class Page:
    """A page on the live connection: the messages it was sent."""

    def __init__(self):
        self.messages = []

    async def send_json(self, payload):
        self.messages.append(payload)


class MarkCase(OpenHubCase):
    """What managers see (arakasi1/sm-elite#248): the count behind a watched link that stays, or its loop, and the
    hub's count that can't be pinned on any link, as the page of an admin, who may control every hub, is sent them."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.page = Page()
        self.engine.hub.add(self.page)
        self.engine.hub.show_open_hub_marks(self.page, lambda marks: marks)

    def told(self):
        """The last ``open_hub_marks`` message the page was sent, {} for none."""
        sent = [message["data"] for message in self.page.messages if message["type"] == "open_hub_marks"]
        return sent[-1] if sent else {}


class MarkTests(MarkCase):
    async def test_a_visitor_with_max_behind_or_fewer_is_marked_with_the_count(self):
        self.drop(EVENT_1, EVENT_GUEST)
        self.dial(EVENT_GUEST, EVENT_2)  # 2 that count
        await self.settle(3)
        self.assertEqual(self.told(), {EVENT_2: {"behind": {EVENT_GUEST: 2}}})
        self.drop(EVENT_GUEST, EVENT_2)
        await self.watch()
        self.assertEqual(self.told(), {})

    async def test_a_visitor_with_nothing_behind_it_gets_no_mark(self):
        self.dial(VISITOR, EVENT_2)
        await self.settle(3)
        self.assertEqual(self.page.messages, [])

    async def test_one_with_more_than_max_behind_is_dropped_never_marked(self):
        self.dial(STATEWIDE, EVENT_2)
        await self.settle(3)
        self.assertEqual(self.entries(), [("open hub drop", EVENT_2, STATEWIDE, "done")])
        self.assertEqual(self.page.messages, [])

    async def test_a_loop_is_marked_until_its_drop_shows(self):
        self.dial(VISITOR, EVENT_2)
        self.dial(VISITOR, HUB)
        await self.watch()
        self.assertEqual(self.sent, [f"{EVENT_2} ilink 11 {VISITOR}"])
        self.assertEqual(self.told(), {EVENT_2: {"behind": {VISITOR: "loop"}}})
        await self.watch()
        self.assertEqual(self.told(), {})

    async def test_what_cant_be_pinned_on_a_visitor_is_the_hubs_count_until_it_goes(self):
        self.dial(VISITOR, EVENT_2)
        self.dial(STATEWIDE, EVENT_2)  # together: whose its 4 are can't be told
        await self.settle(3)
        self.assertEqual(self.sent, [])
        self.assertEqual(self.told(), {EVENT_2: {"unplaced": 4}})
        self.drop(STATEWIDE, EVENT_2)
        await self.watch()
        self.assertEqual(self.told(), {})

    async def test_beside_a_net_the_hub_dialed_the_hubs_count_is_its_visitors_and_links(self):
        self.dial(VISITOR, EVENT_2)
        self.dial(EVENT_2, "1987")  # up together, as after a restart: the net's 2 can't be told from the visitor's
        await self.settle(3)
        self.assertEqual(self.told(), {EVENT_2: {"unplaced": 2, "unplaced_links": True}})

    async def test_nets_the_hub_dialed_with_no_visitor_beside_them_give_no_count(self):
        self.dial(EVENT_2, "1983")
        self.dial(EVENT_2, "1987")
        await self.settle(3)
        self.assertEqual(self.page.messages, [])

    async def test_what_was_pinned_on_a_link_is_left_out_of_the_hubs_count(self):
        self.dial(EVENT_2, "1987")  # alone, so its 2 are pinned on it
        await self.settle(3)
        self.dial(VISITOR, EVENT_2)
        await self.settle(2)
        self.dial(SPARE, VISITOR)  # whose can't be told: the net's or the visitor's
        await self.settle(2)
        self.assertEqual(self.told(), {EVENT_2: {"unplaced": 1, "unplaced_links": True}})

    async def test_the_hubs_count_goes_while_a_node_of_ours_in_the_group_cant_be_read(self):
        self.drop(EVENT_1, EVENT_GUEST)
        self.dial(EVENT_1, EVENT_2)
        self.dial(VISITOR, EVENT_2)
        self.dial(STATEWIDE, EVENT_2)
        await self.settle(3)
        self.assertEqual(self.told(), {EVENT_2: {"unplaced": 4}})
        self.silence(EVENT_1)
        await self.watch()
        self.assertEqual(self.told(), {})

    async def test_a_hub_without_max_behind_is_never_marked(self):
        self.dial(EVENT_GUEST, HUB)  # 2 that count, on the hub, which isn't open
        self.dial(VISITOR, EVENT_1)
        self.dial(STATEWIDE, EVENT_1)
        await self.settle(3)
        self.assertEqual(self.page.messages, [])


class ExemptMarkTests(MarkCase):
    """An exempt node (arakasi1/sm-elite#250) stays whatever it brings, so its row has the count however many, and its
    loop while that lasts."""

    def site_nodes(self):
        found = super().site_nodes()
        for node in found:
            if node.node == EVENT_2:
                node.network.behind_exempt = (STATEWIDE, VISITOR)
        return found

    async def test_one_with_more_than_max_behind_stays_marked_with_the_count(self):
        self.dial(STATEWIDE, EVENT_2)
        await self.settle(3)
        self.assertEqual((self.sent, self.entries()), ([], []))
        self.assertEqual(self.told(), {EVENT_2: {"behind": {STATEWIDE: 4}}})

    async def test_its_loop_is_marked_until_the_loop_goes(self):
        self.dial(VISITOR, EVENT_2)
        self.dial(VISITOR, HUB)
        await self.settle(3)
        self.assertEqual(self.sent, [])
        self.assertEqual(self.told(), {EVENT_2: {"behind": {VISITOR: "loop"}}})
        self.drop(VISITOR, HUB)
        await self.watch()
        self.assertEqual(self.told(), {})


class RunningEngineTests(OpenHubCase):
    async def test_the_running_engine_drops_it_with_no_page_open(self):
        with mock.patch("smelite.open_hubs.EVERY", 0.01):
            await self.engine.start()
            self.dial(STATEWIDE, EVENT_2)
            for _ in range(500):
                if not self.linked(EVENT_2):
                    break
                await asyncio.sleep(0.01)
        self.assertEqual(self.linked(EVENT_2), {})
        self.assertEqual(self.entries()[-1], ("open hub drop", EVENT_2, STATEWIDE, "done"))


class BridgeTests(OpenHubCase):
    def site_nodes(self):
        return [*super().site_nodes(), bridge()]

    async def test_a_bridge_in_the_open_hub_is_never_dropped(self):
        self.dial(BRIDGE, EVENT_2)
        self.dial(STATEWIDE, EVENT_2)
        await self.settle(3)
        self.assertEqual(self.entries(), [("open hub drop", EVENT_2, STATEWIDE, "done")])
        self.assertIn(BRIDGE, self.linked(EVENT_2))


class BareEngineCase(unittest.IsolatedAsyncioTestCase):
    """An engine built as the server builds it, never started; the demo's clock is set by hand."""

    async def engine(self, nodes=None, settings=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data = Path(tmp.name)
        if settings is None:
            settings = Settings(demo=True, data_dir=data)
            settings.nodes = nodes
        settings.data_dir = data
        auth = AuthStore(data / "smelite.db")
        self.addCleanup(auth.close)
        engine = Engine(settings, auth, NodeDirectory(data / "a.txt", data / "b.txt", "", 15), actions=ActionLog(data / "a.db"))
        self.addAsyncCleanup(engine.close)
        return engine


class SitesWithoutOpenHubsTests(BareEngineCase):
    async def test_no_hub_with_max_behind_or_no_roles_means_no_watcher(self):
        stock = [NodeConfig(node="1998", host="demo", port=0, user="demo", password="")]
        for found in (network(), stock):
            self.assertIsNone((await self.engine(found)).open_hubs)

    async def test_max_behind_on_a_repeater_watches_nothing(self):
        found = network()
        found[4].network.max_behind = 2  # Ridge Hill
        self.assertIsNone((await self.engine(found)).open_hubs)


class ExemptWithoutOpenHubsTests(BareEngineCase):
    async def test_behind_exempt_on_a_hub_without_max_behind_means_no_watcher(self):
        # arakasi1/sm-elite#250: the list alone changes nothing.
        found = network()
        found[2].network.behind_exempt = (STATEWIDE,)  # Event 2
        self.assertIsNone((await self.engine(found)).open_hubs)


class HubDemoTests(BareEngineCase):
    async def test_the_running_hub_demo_drops_its_visitor_each_time_it_links_a_second_node_in_and_nobody_else(self):
        # The crowd on Event 2 (a net it dialed, 33 visitors and app users) is pinned on nobody, and another visitor
        # stays. Each visit cycle the visitor dials in beside it, links a node with two behind it in, is dropped
        # (#246), and comes back the next cycle to do it again.
        engine = await self.engine(settings=load_settings(HUB_DEMO))
        self.assertIsNotNone(engine.open_hubs)
        sent = []
        answer = engine.run_command

        async def recorded(command, local):
            sent.append(command)
            return await answer(command, local)

        engine.run_command = recorded
        start = at("19:00")
        for step in range(0, int(demo_network.CROWD_CYCLE), 2):
            engine.clock = lambda: start + step
            await engine.open_hubs.tick(start + step)
        visits = int(demo_network.CROWD_CYCLE // demo_network.VISIT_CYCLE)
        self.assertEqual(sent, [f"rpt cmd {EVENT_2} ilink 11 {VISITOR}"] * visits)
        # The first drop in full, then the ones since, 10 minutes on (#249).
        self.assertEqual([row["detail"] for row in reversed(engine.actions.recent())],
                         ["3 behind", f"dropped {visits - 2} more times"])
