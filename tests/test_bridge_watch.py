"""Bridges (spec #222, #224): a bridge leaves its hub while the hub links out, and rejoins after (ADR 0007).

The demo engine on the test's clock, as the scheduled-links runner tests drive it: the bridge 1988 dials into the hub,
and ``watch()`` is one round of the watcher, which reads the links fresh.
"""

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_manager_verbs import VerbCase, network
from test_scheduled_links import (
    CANYON, EVENT_1, EVENT_2, EVENT_GUEST, HUB, PARTNER_HUB, STATEWIDE, BackupTests, RunnerCase, at,
)

from asl_rm.astdb import NodeDirectory
from asl_rm.auth import AuthStore
from asl_rm.config import NodeConfig, NodeInfo, Settings
from asl_rm.demo_network import Link as DemoLink
from asl_rm.monitor import Engine
from asl_rm.scheduled_links import BridgeKeep, ScheduledLinkStore

BRIDGE = "1988"  # the hub demo's bridge, untagged
NET = "1987"
VISITOR = "1984"


def bridge(number=BRIDGE, label="DMR Bridge", operator=""):
    return NodeConfig(node=number, host="demo", port=0, user="demo", password="", label=label,
                      network=NodeInfo(role="bridge", label=label, operator=operator))


class BridgeCase(RunnerCase):
    """The scheduled-links harness with the bridge on the site, dialed into the hub (permanent, transceive).

    ``sent`` records each command as it leaves, after ``Engine.run_command`` has dropped a bridge before its hub dials
    out (#229), so it has them in the order they went; a reply ``on_send`` makes up still goes through that.
    """

    recorded_at = "_run_command"

    def site_nodes(self):
        return [*super().site_nodes(), bridge()]

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.dial(BRIDGE, HUB)

    async def watch(self, clock=None):
        """One round of the watcher, at ``clock`` or the test's time now; ``sent`` holds what it sent."""
        if clock is not None:
            self.now = at(clock)
        self.sent.clear()
        await self.engine.bridge_watch.tick(self.now)

    def out(self):
        """The bridge's saved drops, as (hub, the hub that linked out, the outside node)."""
        return [(drop.hub, drop.source, drop.remote) for drop in self.engine.scheduled_links.bridge_drops(node=BRIDGE)]

    def silence(self, *nodes):
        """These nodes stop answering, until ``silence()`` again."""
        poll = getattr(self, "_poll", None) or self.engine._poll_node
        self._poll = poll

        async def silent(node):
            return {"node": node, "online": False, "conns": []} if node in nodes else await poll(node)

        self.engine._poll_node = silent


class LeaveAndReturnTests(BridgeCase):
    async def test_an_outside_link_made_on_the_network_drops_the_bridge_and_its_end_brings_it_back_as_it_was(self):
        # Made straight on the demo network, as DTMF, Allmon3 or the console would.
        self.drop(BRIDGE, HUB)
        self.dial(BRIDGE, HUB, mode="Monitor", permanent=False)
        await self.watch()
        self.assertEqual(self.sent, [])
        self.dial(HUB, STATEWIDE)
        await self.watch()
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}"])
        self.assertEqual(self.linked(BRIDGE), {})
        await self.watch()
        self.assertEqual(self.sent, [])
        self.drop(HUB, STATEWIDE)
        await self.watch()
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 2 {HUB}"])
        self.assertEqual(self.linked(BRIDGE), {HUB: ("OUT", "Monitor", False)})
        await self.watch()
        self.assertEqual((self.sent, self.out()), ([], []))

    async def test_each_leave_and_return_is_in_the_action_log_with_the_outside_node(self):
        self.dial(HUB, STATEWIDE)
        await self.watch()
        self.assertEqual(self.out(), [(HUB, HUB, STATEWIDE)])
        self.drop(HUB, STATEWIDE)
        await self.watch()
        self.assertEqual(self.entries(), [("bridge leave", BRIDGE, HUB, "done"), ("bridge return", BRIDGE, HUB, "done")])
        self.assertEqual(self.details(), [f"while Hub is linked to {STATEWIDE}",
                                          f"Hub no longer links out; it left while Hub was linked to {STATEWIDE}"])
        self.assertEqual(self.linked(BRIDGE), {HUB: ("OUT", "Transceive", True)})

    async def test_with_two_outside_links_it_comes_back_only_after_both_end(self):
        self.dial(HUB, STATEWIDE)
        self.dial(HUB, NET)
        await self.watch()
        self.assertEqual(self.linked(BRIDGE), {})
        self.drop(HUB, STATEWIDE)
        await self.watch()
        self.assertEqual((self.sent, self.linked(BRIDGE)), ([], {}))
        self.assertEqual(self.out(), [(HUB, HUB, NET)])  # out for the one that is left
        self.drop(HUB, NET)
        await self.watch()
        self.assertEqual(set(self.linked(BRIDGE)), {HUB})

    async def test_an_outside_link_still_connecting_drops_it_and_keeps_it_out(self):
        self.dial(HUB, STATEWIDE, made=self.now, connecting=60)
        await self.watch()
        self.assertEqual((self.sent, self.linked(BRIDGE)), ([f"{BRIDGE} ilink 11 {HUB}"], {}))
        await self.watch()
        self.assertEqual(self.sent, [])

    async def test_a_command_refused_is_tried_again_later_not_every_round(self):
        self.on_send = lambda command, local: "Error: try later" if local == BRIDGE else None
        self.dial(HUB, STATEWIDE)
        await self.watch()
        self.assertEqual(self.entries(), [("bridge leave", BRIDGE, HUB, "failed")])
        self.assertEqual(set(self.linked(BRIDGE)), {HUB})
        await self.watch("19:00:10")
        self.assertEqual(self.sent, [])
        self.on_send = None
        await self.watch("19:01")
        self.assertEqual((self.sent, self.linked(BRIDGE)), ([f"{BRIDGE} ilink 11 {HUB}"], {}))

    async def test_a_return_stuck_connecting_is_sent_again_later_not_every_round(self):
        self.dial(HUB, STATEWIDE)
        await self.watch()
        self.drop(HUB, STATEWIDE)
        # Asterisk takes the return, but the link never gets past connecting.
        self.on_send = lambda command, local: "OK" if local == BRIDGE else None
        await self.watch("19:00:10")
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 13 {HUB}"])
        self.dial(BRIDGE, HUB, made=self.now, connecting=3600)
        await self.watch("19:00:20")
        self.assertEqual(self.sent, [])
        await self.watch("19:00:41")
        self.assertEqual((self.sent, self.out()), ([f"{BRIDGE} ilink 13 {HUB}"], [(HUB, HUB, STATEWIDE)]))


class JoinedHubTests(BridgeCase):
    async def test_a_hub_joined_to_its_hub_linking_out_drops_it_until_the_join_ends(self):
        self.dial(EVENT_1, HUB)  # Event 1 is on its guest's net, which is outside
        await self.watch()
        self.assertEqual((self.sent, self.out()), ([f"{BRIDGE} ilink 11 {HUB}"], [(HUB, EVENT_1, EVENT_GUEST)]))
        self.assertEqual(self.details(), [f"while Event 1 is linked to {EVENT_GUEST}"])
        self.drop(EVENT_1, HUB)
        await self.watch()
        self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([f"{BRIDGE} ilink 13 {HUB}"], {HUB}))
        self.assertEqual(self.details()[-1], f"Hub no longer links out; it left while Event 1 was linked to {EVENT_GUEST}")

    async def test_joined_through_another_hub_or_by_a_join_still_connecting_counts_too(self):
        self.dial(HUB, EVENT_2)
        self.dial(EVENT_1, EVENT_2, made=self.now, connecting=60)
        await self.watch()
        self.assertEqual(self.linked(BRIDGE), {})

    async def test_a_hub_that_cant_be_read_holds_the_return(self):
        self.dial(EVENT_1, HUB)
        await self.watch()
        self.drop(EVENT_1, HUB)
        self.dial(HUB, EVENT_1)
        self.silence(EVENT_1)  # still joined, as the hub shows, but whether it is linked out can't be told
        await self.watch()
        self.assertEqual((self.sent, self.linked(BRIDGE)), ([], {}))
        self.silence()
        self.drop(HUB, EVENT_1)
        await self.watch()
        self.assertEqual(set(self.linked(BRIDGE)), {HUB})


class LeftAloneTests(BridgeCase):
    """What doesn't drop it (links into the hub, our repeaters moving in, our own hubs joining), and what people did."""

    async def test_incoming_links_repeaters_moving_in_and_our_hubs_joining_leave_it_in(self):
        # Outside nodes and an app user already dial into the hub in the demo.
        self.dial(VISITOR, HUB)
        self.drop(CANYON, HUB)
        self.dial(HUB, CANYON)  # one of our repeaters back in
        self.dial(HUB, EVENT_2)  # our hubs join, both ways round
        self.dial(PARTNER_HUB, HUB)
        await self.watch()
        self.assertEqual((self.sent, self.entries(), self.out()), ([], [], []))
        self.assertEqual(set(self.linked(BRIDGE)), {HUB})

    async def test_a_bridge_the_dashboard_didnt_drop_is_never_put_back(self):
        self.drop(BRIDGE, HUB)
        self.dial(HUB, STATEWIDE)
        await self.watch()
        self.drop(HUB, STATEWIDE)
        await self.watch()
        self.assertEqual((self.sent, self.linked(BRIDGE), self.entries()), ([], {}, []))

    async def test_a_bridge_linked_elsewhere_by_hand_is_left_there(self):
        self.dial(HUB, STATEWIDE)
        await self.watch()
        self.dial(BRIDGE, EVENT_2)  # an admin, by hand
        await self.watch()
        self.drop(HUB, STATEWIDE)
        await self.watch()
        self.assertEqual((self.sent, set(self.linked(BRIDGE)), self.out()), ([], {EVENT_2}, []))

    async def test_a_bridge_moved_by_hand_to_a_hub_that_links_out_too_goes_back_only_there(self):
        self.dial(HUB, STATEWIDE)
        await self.watch()
        self.dial(BRIDGE, EVENT_2)  # an admin, by hand
        self.dial(EVENT_2, NET)
        await self.watch()
        self.assertEqual((self.sent, self.out()), ([f"{BRIDGE} ilink 11 {EVENT_2}"], [(EVENT_2, EVENT_2, NET)]))
        self.drop(HUB, STATEWIDE)
        self.drop(EVENT_2, NET)
        await self.watch()
        self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([f"{BRIDGE} ilink 13 {EVENT_2}"], {EVENT_2}))

    async def test_a_bridge_linked_back_by_hand_while_the_hub_is_still_out_is_dropped_again(self):
        self.dial(HUB, STATEWIDE)
        await self.watch()
        await self.watch()  # seen out
        self.dial(BRIDGE, HUB, mode="Monitor")
        await self.watch()
        self.assertEqual((self.sent, self.linked(BRIDGE)), ([f"{BRIDGE} ilink 11 {HUB}"], {}))
        self.drop(HUB, STATEWIDE)
        await self.watch()
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 12 {HUB}"])  # as it was when last dropped

    async def test_a_bridge_still_dialing_back_in_when_the_hub_links_out_again_keeps_its_old_mode(self):
        self.drop(BRIDGE, HUB)
        self.dial(BRIDGE, HUB, mode="Monitor", permanent=False)
        self.dial(HUB, STATEWIDE)
        await self.watch()
        poll = self.engine._poll_node

        async def as_app_rpt(node):
            # app_rpt lists a link that is still connecting as mode C, which the parser calls Connecting.
            snapshot = await poll(node)
            for conn in snapshot["conns"]:
                if conn["state"] != "ESTABLISHED":
                    conn["mode"] = "Connecting"
            return snapshot

        self.engine._poll_node = as_app_rpt
        self.drop(HUB, STATEWIDE)
        self.links.connect_seconds = 60
        await self.watch()  # dialing back in
        self.dial(HUB, STATEWIDE)
        await self.watch()
        self.assertEqual((self.sent, self.linked(BRIDGE)), ([f"{BRIDGE} ilink 11 {HUB}"], {}))
        self.drop(HUB, STATEWIDE)
        self.links.connect_seconds = 0
        await self.watch()
        self.assertEqual(self.linked(BRIDGE), {HUB: ("OUT", "Monitor", False)})

    async def test_a_hub_that_dialed_the_bridge_itself_still_has_it_dropped_and_put_back(self):
        self.drop(BRIDGE, HUB)
        self.dial(HUB, BRIDGE)
        self.dial(HUB, STATEWIDE)
        await self.watch()
        self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([f"{BRIDGE} ilink 11 {HUB}"], set()))
        self.drop(HUB, STATEWIDE)
        await self.watch()
        self.assertEqual(self.linked(BRIDGE), {HUB: ("OUT", "Transceive", True)})


class ScheduledAndRestartTests(BridgeCase):
    async def both(self, clock, day=17):
        """The runner's tick and then the watcher's: what both sent naming the bridge."""
        await self.tick(clock, day)
        sent = list(self.sent)
        await self.watch()
        return [command for command in [*sent, *self.sent] if BRIDGE in command.split()]

    async def test_a_scheduled_link_to_an_outside_node_drops_it_at_the_start_and_puts_it_back_at_the_end(self):
        self.schedule(HUB, STATEWIDE)
        self.assertEqual(await self.both("19:45"), [f"{BRIDGE} ilink 11 {HUB}"])  # sent to the bridge, never the hub
        self.assertEqual((set(self.linked(HUB)) & {STATEWIDE, BRIDGE}, self.linked(BRIDGE)), ({STATEWIDE}, {}))
        self.assertEqual(await self.both("21:00"), [f"{BRIDGE} ilink 13 {HUB}"])
        self.assertEqual(set(self.linked(HUB)) & {STATEWIDE, BRIDGE}, {BRIDGE})

    async def test_a_scheduled_link_on_the_hub_never_replaces_or_restores_the_bridge(self):
        self.schedule(HUB, EVENT_2)
        for day, dialer, callee in ((17, BRIDGE, HUB), (24, HUB, BRIDGE)):  # the bridge dialed in, or the hub dialed it
            with self.subTest(dialed_by=dialer):
                self.drop(BRIDGE, HUB)
                self.dial(dialer, callee)
                self.assertEqual(await self.both("19:45", day), [])
                self.assertIn(EVENT_2, self.linked(HUB))
                self.assertEqual(await self.both("21:00", day), [])
                self.assertEqual(set(self.linked(HUB)) & {EVENT_2, BRIDGE}, {BRIDGE})

    async def test_a_restart_while_it_is_out_still_brings_it_back(self):
        self.drop(BRIDGE, HUB)
        self.dial(BRIDGE, HUB, permanent=False)
        self.dial(HUB, STATEWIDE)
        await self.watch()
        await self.restart()
        self.drop(HUB, STATEWIDE)
        await self.watch()
        self.assertEqual((self.sent, self.linked(BRIDGE)), ([f"{BRIDGE} ilink 3 {HUB}"], {HUB: ("OUT", "Transceive", False)}))


class RunningEngineTests(BridgeCase):
    async def test_the_running_engine_drops_it_with_no_page_open(self):
        with mock.patch("asl_rm.bridge_watch.EVERY", 0.01):
            await self.engine.start()
            self.dial(HUB, STATEWIDE)
            for _ in range(500):
                if not self.linked(BRIDGE):
                    break
                await asyncio.sleep(0.01)
        self.assertEqual(self.linked(BRIDGE), {})
        self.assertEqual(self.entries()[-1], ("bridge leave", BRIDGE, HUB, "done"))


class BridgeBackupTests(BackupTests):
    def site_nodes(self):
        return [*super().site_nodes(), bridge()]

    async def test_a_drop_outlives_a_settings_restore(self):
        blob = await self.backup()
        self.dial(BRIDGE, HUB)
        self.dial(HUB, STATEWIDE)
        await self.engine.bridge_watch.tick(self.now)
        await self.restore(blob)
        self.drop(HUB, STATEWIDE)
        await self.engine.bridge_watch.tick(self.now)
        self.assertEqual(set(self.linked(BRIDGE)), {HUB})

    async def test_a_choice_to_keep_it_in_outlives_a_restore_from_before_there_were_any(self):
        self.store._db.execute("DROP TABLE bridge_keeps")
        blob = await self.backup()
        self.store._init()
        self.dial(BRIDGE, HUB)
        self.dial(HUB, STATEWIDE)
        self.store.keep_bridges([BridgeKeep(BRIDGE, HUB, STATEWIDE)])
        await self.restore(blob)
        await self.engine.bridge_watch.tick(self.now)
        self.assertEqual(set(self.linked(BRIDGE)), {HUB})


class HubVerbsTests(VerbCase):
    """Link to, Add and Undo on the hub never take the bridge for one of the hub's own links (user story 28)."""

    nodes = [*network(), bridge()]

    async def test_link_to_add_and_undo_leave_a_bridge_that_dialed_in(self):
        self.links.links.append(DemoLink(BRIDGE, HUB))
        await self.until(lambda: self.linked(HUB).get(BRIDGE) == "ESTABLISHED")
        await self.link_out_and_undo()

    async def test_link_to_add_and_undo_leave_a_bridge_the_hub_dialed(self):
        self.links.links.append(DemoLink(HUB, BRIDGE))
        await self.until(lambda: self.linked(HUB).get(BRIDGE) == "ESTABLISHED")
        await self.link_out_and_undo()

    async def link_out_and_undo(self):
        for verb in ("link", "add"):
            status, data = await self.post(verb, node=HUB, target=EVENT_2, confirm=True)
            self.assertEqual(status, 200, data)
            await self.until(lambda: self.linked(HUB).get(EVENT_2) == "ESTABLISHED")
            status, data = await self.post("undo", confirm=True)
            self.assertEqual(status, 200, data)
            await self.until(lambda: EVENT_2 not in self.linked(HUB))
        # Only the bridge's own node is ever told to drop or dial it.
        self.assertEqual([command for local, command in self.sent if local != BRIDGE and BRIDGE in command.split()], [])
        self.assertEqual(self.linked(HUB).get(BRIDGE), "ESTABLISHED")


class SitesWithoutABridgeTests(unittest.IsolatedAsyncioTestCase):
    async def engine(self, nodes):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data = Path(tmp.name)
        settings = Settings(demo=True, data_dir=data)
        settings.nodes = nodes
        auth = AuthStore(data / "asl-rm.db")
        self.addCleanup(auth.close)
        engine = Engine(settings, auth, NodeDirectory(data / "a.txt", data / "b.txt", "", 15),
                        scheduled_links=ScheduledLinkStore(data / "scheduled_links.db"))
        self.addAsyncCleanup(engine.close)
        return engine

    async def test_no_bridge_or_no_roles_means_no_watcher(self):
        for nodes in (network(), [NodeConfig(node="1998", host="demo", port=0, user="demo", password="")]):
            engine = await self.engine(nodes)
            self.assertIsNone(engine.bridge_watch)

    async def test_a_bridge_alone_makes_no_watcher(self):
        engine = await self.engine([bridge()])
        self.assertIsNone(engine.bridge_watch)


if __name__ == "__main__":
    unittest.main()
