"""Scheduled links (fork feature, #148): the runner against the hub demo's simulated links.

The clock is the test's own: ``tick(now)`` gets it, and the demo network reads the same one.
"""

import asyncio
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from aiohttp import FormData, web
from aiohttp.test_utils import TestClient, TestServer
from scripted_nodes import ScriptedNodes

from asl_rm import backup, demo, demo_network, server
from asl_rm.actions import ActionLog
from asl_rm.ami import AmiError
from asl_rm.astdb import NodeDirectory
from asl_rm.auth import AuthStore
from asl_rm.config import NodeConfig, NodeInfo, Settings
from asl_rm.demo_network import Link as DemoLink, LiveLinks
from asl_rm.link_alerts import ALERTS, OFF, Say
from asl_rm.monitor import Engine
from asl_rm.node_io import DemoNodes
from asl_rm.schedule import ScheduleStore
from asl_rm.scheduled_links import ScheduledLink, ScheduledLinkStore
from asl_rm.scheduled_links_api import ROUTES

HUB, EVENT_1, EVENT_2 = "1993", "1994", "1995"
RIDGE, MESA, CANYON, PARTNER = "1990", "1991", "1992", "1996"
PARTNER_HUB = "1997"
OUTSIDE, OTHER, EVENT_GUEST, STATEWIDE = "1981", "1982", "1983", "1986"
SUNDAY = 6
SILENT = {which: Say(OFF) for which in ALERTS}


def at(clock, day=17):
    """Epoch seconds of a time in January 2027 on this host's clock; the 17th is a Sunday."""
    hour, minute, *second = map(int, clock.split(":"))
    return datetime(2027, 1, day, hour, minute, *second).timestamp()


def nodes(control="hub"):
    def node(number, role, label, operator="", control="hub"):
        return NodeConfig(node=number, host="demo", port=0, user="demo", password="", label=label,
                          network=NodeInfo(role=role, label=label, control=control, operator=operator))

    return [
        node(HUB, "hub", "Hub"), node(EVENT_1, "hub", "Event 1"), node(EVENT_2, "hub", "Event 2"),
        node(PARTNER_HUB, "hub", "Valley Hub", "VRA"),
        node(RIDGE, "repeater", "Ridge Hill", control=control), node(MESA, "repeater", "Mesa Peak", control=control),
        node(CANYON, "repeater", "Canyon Point", control=control), node(PARTNER, "repeater", "Valley", "VRA"),
    ]


class RunnerCase(unittest.IsolatedAsyncioTestCase):
    """A demo engine on the test's clock, with steady links: the three repeaters in the hub, Event 1 on its guest net.

    ``scripted`` stands between the engine and the demo's nodes, for a test that needs one to fail; ``sent`` is its.
    """

    control = "hub"

    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name)
        self.auth = AuthStore(self.data / "asl-rm.db")
        self.addCleanup(self.auth.close)
        self.auth.create_user("ada", "long-password", "admin")
        self.auth.create_user("op", "long-password", "operator", [CANYON, EVENT_1, HUB])
        read_only = demo_network.READ_ONLY if self.control == "hub" else frozenset({PARTNER})
        self.links = LiveLinks(connect_seconds=0, read_only=read_only)
        self.links.links = [link for link in self.links.links if link.window is None]
        self.scripted = ScriptedNodes(DemoNodes(lambda: self.links, lambda: self.now))
        self.scripted.on_send = lambda command, local: self.answer(command, local)
        self.sent = self.scripted.sent
        self.now = at("19:00")
        self.start_service()

    def answer(self, command, local):
        """What a node answers to a command it doesn't carry out, None for one that it does: ``on_send``, when set."""
        return self.on_send(command, local) if self.on_send else None

    def more_stores(self):
        """The other stores the engine gets, opened again with every start."""
        return {}

    def site_nodes(self):
        """The site's nodes.ini, as NodeConfigs."""
        return nodes(self.control)

    def start_service(self):
        settings = Settings(demo=True, data_dir=self.data)
        settings.nodes = self.site_nodes()
        self.log = ActionLog(self.data / "actions.db")
        self.store = ScheduledLinkStore(self.data / "scheduled_links.db")
        self.engine = Engine(settings, self.auth, NodeDirectory(self.data / "astdb.txt", self.data / "asdb.txt", "", 15),
                             actions=self.log, schedule=ScheduleStore(self.data / "schedule.db"), scheduled_links=self.store,
                             **self.more_stores())
        # The network itself doesn't restart with the dashboard.
        self.engine.demo_links, self.engine.node_io = self.links, self.scripted
        self.engine.clock = lambda: self.now
        self.engine.verbs.confirm_poll = self.engine.verbs.left_seconds = 0.01
        self.engine.verbs.confirm_seconds = 0.05
        if self.engine.bridge_watch:
            self.engine.bridge_watch.settle_seconds = 0.05
        self.sent.clear()
        self.on_send = None

    async def restart(self):
        await self.engine.close()
        self.start_service()

    async def asyncTearDown(self):
        await self.engine.close()

    def schedule(self, node, target, start="19:45", end="21:00", name="Sunday Net", owner="ada", **more):
        more.setdefault("days", [SUNDAY])
        more.setdefault("alerts", dict(SILENT))  # what they say on the air is test_link_alerts.py's
        return self.store.add(ScheduledLink(name, node, target, start, end, more.pop("days"), owner, **more), self.now)

    def hear_silence(self):
        """Every node was polled for the last minutes, and nobody keyed: an end that is due goes ahead."""
        for ago in range(210, -1, -10):
            for node in self.engine.network.nodes():
                self.engine.ear.polled({"node": node, "online": True}, self.now - ago)

    async def tick(self, clock, day=17):
        """The time is now this, and the engine's loop comes round."""
        self.now = at(clock, day)
        self.sent.clear()
        self.hear_silence()
        await self.engine.link_runner.tick(self.now)

    def linked(self, node):
        """The node's links now, by far end: who dialed, the mode, and whether it is permanent."""
        marks = demo_network.lstats(f"rpt lstats {node}", node, self.now, self.links)
        permanent = {line.split()[0] for line in marks.splitlines() if line.endswith("(permanent)")}
        return {conn["node"]: (conn["direction"], conn["mode"], conn["node"] in permanent)
                for conn in demo.snapshot(node, self.now, links=self.links)["conns"]}

    def dial(self, caller, callee, **more):
        self.links.links.append(DemoLink(caller, callee, **more))

    def drop(self, a, b):
        self.links.links = [link for link in self.links.links if {link.caller, link.callee} != {a, b}]

    def entries(self):
        """The action log, oldest first, as (action, node, target, result)."""
        return [(row["action"], row["node"], row["target"], row["result"]) for row in reversed(self.log.recent())]

    def details(self):
        return [row["detail"] for row in reversed(self.log.recent())]

    def flags(self):
        return {node: flag["reason"] for node, flag in self.engine.schedule.flags.unseen("ada", self.engine.settings.monitored_ids()).items()}

    def result(self, link):
        return self.store.get(link.id).last_result


class HubControlTests(RunnerCase):
    """The repeaters' links are made from the hubs."""

    async def test_a_repeater_is_moved_at_the_start_and_put_back_at_the_end(self):
        link = self.schedule(CANYON, EVENT_1)
        await self.tick("19:44:50")
        self.assertEqual(self.sent, [])
        await self.tick("19:45")
        self.assertEqual(self.sent, [f"{EVENT_1} ilink 13 {CANYON}", f"{HUB} ilink 11 {CANYON}"])
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})
        await self.tick("20:59:50")
        self.assertEqual(self.sent, [])
        await self.tick("21:00")
        self.assertEqual(self.sent, [f"{EVENT_1} ilink 11 {CANYON}", f"{HUB} ilink 13 {CANYON}"])
        self.assertEqual(set(self.linked(CANYON)), {HUB})
        self.assertEqual(self.entries(), [
            ("scheduled link start", CANYON, EVENT_1, "done"),
            ("scheduled link end", CANYON, EVENT_1, "done"),  # why it goes now
            ("scheduled link end", CANYON, EVENT_1, "done"),
            ("scheduled link restore", CANYON, HUB, "done"),
            ("scheduled link end", CANYON, EVENT_1, "done"),
        ])
        self.assertEqual((self.result(link), self.flags()), ("ended, back on Hub", {}))
        await self.tick("19:45", day=24)
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})  # and again the next week

    async def test_a_hub_links_out_and_gets_its_old_link_back_as_it_was(self):
        self.drop(EVENT_1, EVENT_GUEST)
        self.dial(EVENT_1, STATEWIDE, mode="Monitor", permanent=False)
        self.dial(OTHER, EVENT_1)
        self.schedule(EVENT_1, OUTSIDE)
        await self.tick("19:45")
        self.assertEqual(self.linked(EVENT_1), {OUTSIDE: ("OUT", "Transceive", True), OTHER: ("IN", "Transceive", False)})
        await self.tick("21:00")
        self.assertEqual(self.linked(EVENT_1), {STATEWIDE: ("OUT", "Monitor", False), OTHER: ("IN", "Transceive", False)})

    async def test_a_standalone_repeater_is_standalone_again(self):
        self.drop(CANYON, HUB)
        link = self.schedule(CANYON, EVENT_1)
        await self.tick("19:45")
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})
        await self.tick("21:00")
        self.assertEqual((self.linked(CANYON), self.flags()), ({}, {}))
        self.assertEqual(self.result(link), "ended, with no link to put back")

    async def test_a_node_already_on_the_target_is_sent_nothing_and_left_there(self):
        link = self.schedule(CANYON, HUB)
        await self.tick("19:45")
        self.assertEqual((self.sent, self.result(link)), ([], "already in place, nothing sent"))
        await self.tick("21:00")
        self.assertEqual((self.sent, set(self.linked(CANYON)), self.flags()), ([], {HUB}, {}))
        self.assertEqual(self.entries(), [("scheduled link start", CANYON, HUB, "done"),
                                          ("scheduled link end", CANYON, HUB, "done")])

    async def test_a_node_linked_to_the_target_in_another_way_is_left_and_told(self):
        self.dial(EVENT_1, CANYON)  # in two hubs at once
        link = self.schedule(CANYON, EVENT_1)
        await self.tick("19:45")
        self.assertEqual((self.sent, self.entries()), ([], []))  # it may only be on its way
        await self.tick("19:47")
        self.assertEqual((self.sent, set(self.linked(CANYON)), self.store.runs()), ([], {HUB, EVENT_1}, []))
        self.assertIn("skipped: Canyon Point is linked to Event 1, but also to Hub", self.result(link))
        self.assertIn(CANYON, self.flags())

    async def test_a_move_by_hand_during_the_window_stands(self):
        link = self.schedule(CANYON, EVENT_1)
        await self.tick("19:45")
        self.drop(CANYON, EVENT_1)
        self.dial(EVENT_2, CANYON)
        await self.tick("21:00")
        self.assertEqual((self.sent, set(self.linked(CANYON)), self.flags()), ([], {EVENT_2}, {}))
        self.assertEqual(self.result(link), "Canyon Point had already left Event 1, so it was left on Event 2")

    async def test_a_node_found_with_no_link_at_the_end_is_left_and_flagged(self):
        self.schedule(CANYON, EVENT_1)
        await self.tick("19:45")
        self.drop(CANYON, EVENT_1)
        await self.tick("21:00")
        self.assertEqual((self.sent, self.linked(CANYON)), ([], {}))
        self.assertIn("left with no link it dialed", self.flags()[CANYON])

    async def test_a_hand_made_second_link_stops_the_old_one_from_coming_back(self):
        self.drop(EVENT_1, EVENT_GUEST)
        self.dial(EVENT_1, STATEWIDE)
        self.schedule(EVENT_1, OUTSIDE)
        await self.tick("19:45")
        self.dial(EVENT_1, OTHER)
        await self.tick("21:00")
        self.assertEqual(set(self.linked(EVENT_1)), {OTHER})
        self.assertIn(f"{STATEWIDE} was not linked again: Event 1 has been linked to {OTHER} since",
                      self.flags()[EVENT_1])

    async def test_its_flag_leads_to_the_dialog_of_scheduled_links(self):
        self.schedule(CANYON, EVENT_1)
        self.on_send = lambda command, local: "Error: no"
        await self.tick("19:45")
        await self.engine.flag_failure(MESA, "an action failed")
        flags = self.engine.schedule.flags.unseen("ada", self.engine.settings.monitored_ids())
        self.assertEqual({node: flag["kind"] for node, flag in flags.items()}, {CANYON: "link", MESA: "action"})

    async def test_a_refused_start_keeps_the_old_link_and_is_flagged(self):
        link = self.schedule(CANYON, EVENT_1)
        self.on_send = lambda command, local: "Error: not in connect targets" if " ilink 13 " in command else None
        await self.tick("19:45")
        self.assertEqual(set(self.linked(CANYON)), {HUB})
        self.assertIn("not in connect targets", self.result(link))
        self.assertIn('Scheduled link "Sunday Net": failed: ', self.flags()[CANYON])
        self.assertEqual(self.entries(), [("scheduled link start", CANYON, EVENT_1, "failed")])
        self.on_send = None
        for clock in ("19:45:10", "21:00"):
            await self.tick(clock)
            self.assertEqual(self.sent, [])

    async def test_a_start_that_never_comes_up_is_canceled(self):
        self.schedule(CANYON, EVENT_1)
        self.links.connect_seconds = 1e6
        await self.tick("19:45")
        self.assertEqual(self.sent, [f"{EVENT_1} ilink 13 {CANYON}", f"{EVENT_1} ilink 11 {CANYON}"])
        self.assertEqual(set(self.linked(CANYON)), {HUB})
        self.assertIn("did not come up", self.flags()[CANYON])

    async def says_that_it_may_still_come_up(self, cancel, why):
        """The start's new link doesn't come up, and ``cancel`` is what comes of taking it back."""
        name = "The longest name a link can have: 40 let"
        link = self.schedule(CANYON, EVENT_1, name=name)
        self.on_send = lambda command, _local: "OK" if " ilink 13 " in command else cancel()
        await self.tick("19:45")
        said = (f"failed: The link from Event 1 to Canyon Point did not come up within 0 s. Canceling it failed: {why}. Nothing "
                "was dropped. It may still come up, so check its links.")
        self.assertEqual((self.result(link), self.flags()[CANYON]), (said, f'Scheduled link "{name}": {said}'))
        self.assertEqual(self.log.recent(1)[0]["detail"], f"{name} · {said} · rpt cmd {EVENT_1} ilink 13 {CANYON} · "
                                                          f"rpt cmd {EVENT_1} ilink 11 {CANYON}")
        self.assertEqual(set(self.linked(CANYON)), {HUB})

    async def test_a_start_whose_new_link_cannot_be_canceled_says_so(self):
        await self.says_that_it_may_still_come_up(lambda: "Error: try later", "try later")

    async def test_a_start_whose_cancel_gets_no_answer_says_so(self):
        def unanswered():
            raise AmiError("AMI connection dropped")

        await self.says_that_it_may_still_come_up(unanswered, "AMI connection dropped")

    async def test_a_start_that_cannot_drop_the_old_link_still_ends(self):
        self.schedule(CANYON, EVENT_1)
        self.on_send = lambda command, local: "Error: busy" if command.endswith(f"{HUB} ilink 11 {CANYON}") else None
        await self.tick("19:45")
        self.assertEqual(set(self.linked(CANYON)), {HUB, EVENT_1})
        self.assertIn("now on both", self.flags()[CANYON])
        self.on_send = None
        await self.tick("21:00")
        self.assertEqual((self.sent, set(self.linked(CANYON))), ([f"{EVENT_1} ilink 11 {CANYON}"], {HUB}))

    async def test_an_old_link_that_does_not_come_up_does_not_keep_the_node_on_the_target(self):
        link = self.schedule(EVENT_1, OUTSIDE)
        await self.tick("19:45")
        self.links.connect_seconds = 1e6
        await self.tick("21:00")
        # Made anyway: a permanent link keeps trying.
        self.assertEqual(self.sent, [f"{EVENT_1} ilink 11 {OUTSIDE}", f"{EVENT_1} ilink 13 {EVENT_GUEST}"])
        self.assertEqual(set(self.linked(EVENT_1)), {EVENT_GUEST})
        self.assertIn(f"{EVENT_GUEST} did not come up. It is permanent, so it keeps trying", self.flags()[EVENT_1])
        self.assertIn("ended, but 1983 did not come up", self.result(link))
        await self.tick("21:00:10")
        self.assertEqual(self.sent, [])

    async def test_a_refused_end_is_tried_again_and_told_once(self):
        self.schedule(CANYON, EVENT_1)
        await self.tick("19:45")
        self.on_send = lambda command, local: "Error: try later"
        await self.tick("21:00")
        await self.tick("21:00:10")
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})
        self.assertEqual([entry for entry in self.entries() if entry[-1] == "failed"],
                         [("scheduled link end", CANYON, EVENT_1, "failed")])
        self.assertIn("try later. It is tried again until it works", self.flags()[CANYON])
        self.on_send = None
        await self.tick("21:00:20")
        self.assertEqual(set(self.linked(CANYON)), {HUB})

    async def test_an_old_link_refused_once_is_made_on_a_later_tick(self):
        self.schedule(CANYON, EVENT_1)
        await self.tick("19:45")
        self.on_send = lambda command, local: "Error: try later" if " ilink 13 " in command else None
        await self.tick("21:00")
        self.assertEqual(self.linked(CANYON), {})
        self.on_send = None
        await self.tick("21:00:10")
        self.assertEqual((self.sent, set(self.linked(CANYON))), ([f"{HUB} ilink 13 {CANYON}"], {HUB}))

    async def test_a_hub_that_is_not_answering_at_the_end_is_put_back_once_it_does(self):
        self.schedule(EVENT_1, OUTSIDE)
        await self.tick("19:45")
        poll = self.engine._poll_node

        async def silent(node):
            return {"node": node, "online": False, "conns": []} if node == EVENT_1 else await poll(node)

        self.engine._poll_node = silent
        await self.tick("21:00")
        self.assertIn("Event 1 isn't answering", self.flags()[EVENT_1])
        self.engine._poll_node = poll
        await self.tick("21:10")
        self.assertEqual(set(self.linked(EVENT_1)), {EVENT_GUEST})

    async def test_an_end_that_never_works_is_given_up_at_last(self):
        self.schedule(CANYON, EVENT_1)
        await self.tick("19:45")
        self.on_send = lambda command, local: "Error: no"
        await self.tick("21:00")
        await self.tick("09:00", day=18)
        self.assertIn("put Canyon Point back by hand", self.flags()[CANYON])
        await self.tick("09:00:10", day=18)
        self.assertEqual(self.sent, [])

    async def test_several_repeaters_join_one_hub_at_the_same_minute_and_all_go_home(self):
        for repeater in (RIDGE, MESA, CANYON):
            self.schedule(repeater, EVENT_1)
        await self.tick("19:45")
        self.assertLessEqual({RIDGE, MESA, CANYON}, set(self.linked(EVENT_1)))
        self.assertFalse({RIDGE, MESA, CANYON} & set(self.linked(HUB)))
        await self.tick("21:00")
        self.assertLessEqual({RIDGE, MESA, CANYON}, set(self.linked(HUB)))
        self.assertEqual((set(self.linked(EVENT_1)), self.flags()), ({EVENT_GUEST}, {}))

    async def test_a_slow_start_holds_up_neither_the_others_nor_the_next_tick(self):
        self.schedule(EVENT_1, OUTSIDE, name="Slow")
        self.schedule(EVENT_2, OTHER, name="Quick")
        release = asyncio.Event()
        answer = self.engine._run_command

        async def slow(command, local):
            if command.endswith(f"ilink 13 {OUTSIDE}"):
                await release.wait()
            return await answer(command, local)

        self.engine._run_command = slow
        self.now = at("19:45")
        first = asyncio.create_task(self.engine.link_runner.tick(self.now))
        while OTHER not in self.linked(EVENT_2):
            await asyncio.sleep(0.01)
        self.assertFalse(first.done())
        # The next tick returns at once, and doesn't start either of them again.
        self.now = at("19:45:10")
        await asyncio.wait_for(self.engine.link_runner.tick(self.now), 5)
        release.set()
        await first
        self.assertEqual(sorted(self.sent), [f"{EVENT_1} ilink 11 {EVENT_GUEST}", f"{EVENT_1} ilink 13 {OUTSIDE}",
                                             f"{EVENT_2} ilink 13 {OTHER}"])

    async def test_back_to_back_windows_on_one_node_both_run(self):
        self.schedule(CANYON, EVENT_1, "19:00", "20:00", name="First")
        self.now = at("18:00")
        self.store.set_enabled(1, True, self.now)
        self.schedule(CANYON, EVENT_2, "20:00", "21:00", name="Second")
        await self.tick("19:00")
        await self.tick("20:00")
        self.assertEqual(set(self.linked(CANYON)), {EVENT_2})
        await self.tick("21:00")
        self.assertEqual((set(self.linked(CANYON)), self.flags()), ({HUB}, {}))

    async def test_a_one_time_link_runs_once_and_turns_itself_off(self):
        link = self.schedule(CANYON, EVENT_1, "23:00", "01:00", date="2027-01-17", days=[])
        await self.tick("23:00")
        self.assertFalse(self.store.get(link.id).enabled)
        await self.tick("00:59", day=18)
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})
        await self.tick("01:00", day=18)
        self.assertEqual(set(self.linked(CANYON)), {HUB})

    async def test_one_that_replaces_nothing_starts_without_a_question(self):
        self.links.links = []
        self.schedule(CANYON, EVENT_1)
        await self.tick("19:45")
        self.assertEqual((set(self.linked(CANYON)), self.flags()), ({EVENT_1}, {}))

    async def test_the_owners_undo_is_left_alone(self):
        verbs = self.engine.verbs
        await verbs.carry_out(lambda: verbs.move(MESA, EVENT_2), "ada")
        self.schedule(CANYON, EVENT_1)
        await self.tick("19:45")
        self.assertEqual((await verbs.undo("ada")).node, MESA)


class OwnerTests(RunnerCase):
    """It runs with its owner's rights as they are then."""

    async def test_an_owner_who_may_do_it_has_it_done_in_their_name(self):
        self.schedule(CANYON, EVENT_1, owner="op")
        await self.tick("19:45")
        self.assertEqual([(row["user"], row["peer"]) for row in self.log.recent()], [("op", "schedule")])
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})

    async def skipped(self, why):
        await self.tick("19:45")
        self.assertEqual((self.sent, set(self.linked(CANYON))), ([], {HUB}))
        self.assertEqual(self.entries(), [("scheduled link start", CANYON, EVENT_1, "refused")])
        self.assertEqual(self.flags(), {CANYON: f'Scheduled link "Sunday Net": skipped: {why}'})
        await self.tick("19:45:10")
        self.assertEqual(len(self.entries()), 1)

    async def test_an_owner_who_lost_a_node_has_the_start_skipped(self):
        self.schedule(CANYON, EVENT_1, owner="op")
        self.auth.update_user("op", "operator", [CANYON, HUB])
        await self.skipped(f"op may not control {EVENT_1}")

    async def test_the_hub_it_leaves_counts_too_as_for_move(self):
        self.schedule(CANYON, EVENT_1, owner="op")
        self.auth.update_user("op", "operator", [CANYON, EVENT_1])
        await self.skipped(f"op may not control {HUB}")

    async def test_an_owner_now_a_viewer_or_removed_has_the_start_skipped(self):
        self.auth.create_user("gone", "long-password", "operator")
        self.schedule(CANYON, EVENT_1, owner="gone")
        self.auth.delete_user("gone")
        await self.skipped("the account gone was removed")

    async def start_behind(self, meanwhile):
        """Run the start while a person's change to Canyon Point is still going, and ``meanwhile`` before that is done."""
        verbs = self.engine.verbs
        verbs._busy.add(CANYON)
        self.now = at("19:45")
        tick = asyncio.create_task(self.engine.link_runner.tick(self.now))
        await asyncio.sleep(0.05)
        self.assertFalse(tick.done())
        meanwhile()
        verbs._busy.clear()
        await tick

    def moved_by_hand(self, hub):
        self.drop(CANYON, HUB)
        self.dial(hub, CANYON)

    async def test_a_start_planned_again_after_waiting_checks_the_owner_for_the_new_nodes(self):
        self.schedule(CANYON, EVENT_1, owner="op")
        await self.start_behind(lambda: self.moved_by_hand(EVENT_2))  # op may not control Event 2
        self.assertEqual((self.sent, set(self.linked(CANYON)), self.store.runs()), ([], {EVENT_2}, []))
        self.assertEqual(self.entries(), [("scheduled link start", CANYON, EVENT_1, "refused")])
        self.assertIn(f"op may not control {EVENT_2}", self.flags()[CANYON])

    async def test_a_start_that_fails_while_waiting_leaves_what_a_person_made(self):
        self.schedule(CANYON, EVENT_1, owner="op")

        def by_hand():
            self.moved_by_hand(EVENT_1)
            self.auth.delete_user("op")

        await self.start_behind(by_hand)
        self.assertEqual((self.sent, set(self.linked(CANYON)), self.store.runs()), ([], {EVENT_1}, []))
        self.assertIn("the account op was removed", self.flags()[CANYON])

    async def test_a_start_taken_up_after_a_restart_checks_the_owner(self):
        def stop(command, local):
            raise asyncio.CancelledError

        for cut, left in ((" ilink 13 ", {HUB}), (" ilink 11 ", {HUB})):
            with self.subTest(cut):
                self.auth.update_user("op", "operator", [CANYON, EVENT_1, HUB])
                self.now = at("19:00")
                self.schedule(CANYON, EVENT_1, owner="op")
                self.on_send = lambda command, local, cut=cut: stop(command, local) if cut in command else None
                with self.assertRaises(asyncio.CancelledError):
                    await self.tick("19:45")
                self.auth.update_user("op", "operator", [CANYON, EVENT_1])
                await self.restart()
                await self.tick("19:45:10")
                # The old link is kept, and a new one that was made already is taken back.
                self.assertEqual((set(self.linked(CANYON)), self.store.runs()), (left, []))
                self.assertIn(f"op may not control {HUB}", self.flags()[CANYON])
                self.store.delete(self.store.links()[0].id)

    async def test_what_a_person_did_while_the_start_waited_is_what_the_end_restores(self):
        self.schedule(CANYON, EVENT_1)
        await self.start_behind(lambda: self.moved_by_hand(EVENT_2))
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})
        await self.tick("21:00")
        self.assertEqual(set(self.linked(CANYON)), {EVENT_2})

    async def test_a_node_put_on_the_target_by_hand_while_the_start_waited_is_left_there(self):
        self.schedule(CANYON, EVENT_1)
        await self.start_behind(lambda: self.moved_by_hand(EVENT_1))
        self.assertEqual((self.sent, self.details()), ([], ["Sunday Net · already in place, nothing sent"]))
        await self.tick("21:00")
        self.assertEqual((self.sent, set(self.linked(CANYON))), ([], {EVENT_1}))

    async def test_rights_lost_during_the_window_do_not_strand_the_node(self):
        self.schedule(CANYON, EVENT_1, owner="op")
        await self.tick("19:45")
        self.auth.delete_user("op")
        await self.tick("21:00")
        self.assertEqual(set(self.linked(CANYON)), {HUB})


class RestartTests(RunnerCase):
    async def test_a_restart_during_the_window_still_ends_it(self):
        self.schedule(CANYON, EVENT_1)
        await self.tick("19:45")
        await self.restart()
        await self.tick("20:00")
        self.assertEqual((self.sent, set(self.linked(CANYON))), ([], {EVENT_1}))
        await self.tick("21:00")
        self.assertEqual(set(self.linked(CANYON)), {HUB})

    async def test_a_restart_after_the_end_still_does_it(self):
        self.schedule(CANYON, EVENT_1)
        await self.tick("19:45")
        await self.restart()
        await self.tick("07:00", day=18)
        self.assertEqual((set(self.linked(CANYON)), self.flags()), ({HUB}, {}))

    async def test_a_stop_before_or_after_any_command_resumes_with_nothing_lost(self):
        """Cut the run short at each command in turn, before it and after it took effect, and start again."""
        self.drop(EVENT_1, EVENT_GUEST)
        self.dial(EVENT_1, STATEWIDE, mode="Monitor", permanent=False)
        self.dial(EVENT_1, OTHER)
        before = self.linked(EVENT_1)
        commands = 6  # link, drop two; drop, link two
        for cut in range(commands):
            for took_effect in (False, True):
                with self.subTest(command=cut, took_effect=took_effect):
                    self.now = at("19:00")
                    link = self.schedule(EVENT_1, OUTSIDE)
                    sent = 0

                    async def stop(command, local):
                        nonlocal sent
                        if not command.startswith("rpt lstats "):
                            sent += 1
                            if sent == cut + 1:
                                if took_effect:
                                    self.links.apply(command, local, self.now)
                                raise asyncio.CancelledError
                        return demo.command_result(command, local, self.links, self.now)

                    self.engine._run_command = stop
                    for clock in ("19:45", "21:00"):
                        self.now = at(clock)
                        self.hear_silence()
                        try:
                            await self.engine.link_runner.tick(self.now)
                        except asyncio.CancelledError:
                            await self.restart()
                            await self.tick(f"{clock}:10")
                        self.assertEqual(set(self.linked(EVENT_1)),
                                         {OUTSIDE} if clock == "19:45" else {STATEWIDE, OTHER})
                    self.assertEqual(self.linked(EVENT_1), before)
                    self.assertGreater(sent, cut)
                    self.assertEqual((self.store.runs(), self.flags()), ([], {}))
                    self.store.delete(link.id)

    async def test_a_start_cut_short_until_after_the_end_is_put_back(self):
        self.schedule(CANYON, EVENT_1)

        def stop_at_drop(command, local):
            if " ilink 11 " in command:
                raise asyncio.CancelledError

        self.on_send = stop_at_drop
        with self.assertRaises(asyncio.CancelledError):
            await self.tick("19:45")
        self.assertEqual(set(self.linked(CANYON)), {HUB, EVENT_1})
        await self.restart()
        await self.tick("22:00")
        self.assertEqual(set(self.linked(CANYON)), {HUB})

    async def test_a_missed_start_is_skipped_and_told(self):
        link = self.schedule(CANYON, EVENT_1)
        await self.engine.close()
        self.now = at("19:50")
        self.start_service()
        await self.tick("19:50")
        self.assertEqual((self.sent, set(self.linked(CANYON))), ([], {HUB}))
        self.assertEqual(self.entries(), [("scheduled link start", CANYON, EVENT_1, "refused")])
        self.assertIn("skipped: the dashboard wasn't running at its start time (Sun Jan 17, 19:45", self.flags()[CANYON])
        self.assertIn("Sun Jan 17, 19:45", self.result(link))
        await self.tick("21:00")
        self.assertEqual((self.sent, len(self.entries())), ([], 1))
        await self.tick("19:45", day=24)
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})

    async def test_a_restart_over_the_start_still_starts(self):
        self.schedule(CANYON, EVENT_1)
        await self.restart()
        await self.tick("19:46")
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})

    async def test_starts_passed_while_paused_were_not_missed(self):
        link = self.schedule(CANYON, EVENT_1)
        self.store.set_enabled(link.id, False, self.now)
        await self.tick("19:45")
        self.now = at("20:00")
        self.store.set_enabled(link.id, True, self.now)
        await self.tick("20:00:10")
        self.assertEqual((self.sent, self.entries(), self.flags()), ([], [], {}))


class InProgressTests(RunnerCase):
    """Pausing, editing or removing a scheduled link leaves its run in progress alone."""

    async def ends_as_it_started(self):
        await self.tick("20:30")
        self.assertEqual((self.sent, set(self.linked(CANYON))), ([], {EVENT_1}))
        await self.tick("21:00")
        self.assertEqual((set(self.linked(CANYON)), self.store.runs()), ({HUB}, []))

    async def test_paused(self):
        link = self.schedule(CANYON, EVENT_1)
        await self.tick("19:45")
        self.store.set_enabled(link.id, False, self.now)
        await self.ends_as_it_started()

    async def test_removed(self):
        link = self.schedule(CANYON, EVENT_1)
        await self.tick("19:45")
        self.store.delete(link.id)
        # A new link doesn't take over the old one's run.
        self.assertNotEqual(self.schedule(MESA, EVENT_2, "22:00", "23:00").id, link.id)
        await self.ends_as_it_started()

    async def test_edited(self):
        link = self.schedule(CANYON, EVENT_1)
        await self.tick("19:45")
        link.node, link.target, link.end = MESA, EVENT_2, "20:30"
        self.store.update(link, self.now)
        await self.ends_as_it_started()


class PartnerHubTests(RunnerCase):
    async def test_a_partner_hub_joins_a_hub_keeps_its_repeater_and_leaves_again(self):
        self.schedule(PARTNER_HUB, HUB)
        before = self.linked(PARTNER_HUB)
        await self.tick("19:45")
        self.assertEqual(set(self.linked(PARTNER_HUB)), {*before, HUB})
        await self.tick("21:00")
        self.assertEqual(self.linked(PARTNER_HUB), before)

    async def test_two_hubs_are_joined_and_a_live_loop_is_refused(self):
        self.schedule(HUB, EVENT_2, name="Joined")
        await self.tick("19:45")
        self.assertIn(EVENT_2, self.linked(HUB))
        self.schedule(EVENT_2, HUB, "20:00", "20:30", name="Round")
        self.schedule(EVENT_2, EVENT_1, "20:00", "20:30", name="Onward")
        self.drop(EVENT_1, EVENT_GUEST)
        self.dial(EVENT_1, HUB)
        self.store.delete(2)
        await self.tick("20:00")
        self.assertNotIn(EVENT_1, self.linked(EVENT_2))
        self.assertIn("would make a loop", self.flags()[EVENT_2])

    async def test_an_old_link_that_would_now_close_a_loop_is_not_made(self):
        self.drop(EVENT_1, EVENT_GUEST)
        self.dial(EVENT_1, HUB)
        self.schedule(EVENT_1, OUTSIDE)
        await self.tick("19:45")
        self.dial(HUB, EVENT_2)
        self.dial(EVENT_2, EVENT_1)
        await self.tick("21:00")
        self.assertNotIn(HUB, self.linked(EVENT_1))
        self.assertIn("would make a loop", self.flags()[EVENT_1])


class DirectControlTests(RunnerCase):
    """The repeaters dial for themselves, so one whose only link is dropped is still reached."""

    control = "direct"

    async def test_a_repeater_visits_an_outside_node_and_dials_home(self):
        self.schedule(CANYON, STATEWIDE)
        await self.tick("19:45")
        self.assertEqual(self.sent, [f"{CANYON} ilink 13 {STATEWIDE}", f"{CANYON} ilink 11 {HUB}"])
        await self.tick("21:00")
        self.assertEqual(self.sent, [f"{CANYON} ilink 11 {STATEWIDE}", f"{CANYON} ilink 13 {HUB}"])
        self.assertEqual(self.linked(CANYON), {HUB: ("OUT", "Transceive", True)})


class SiteCase(RunnerCase):
    """The routes of the Scheduled links dialog around the same engine, on the same clock."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.auth.create_user("vic", "long-password", "viewer")
        self.auth.create_user("vra", "long-password", "operator", [PARTNER_HUB])
        self.tokens = {name: self.auth.create_session(self.auth.get_user(name)) for name in ("ada", "op", "vic", "vra")}
        app = web.Application(middlewares=[server.guard])
        app["engine"] = self.engine
        for method, path, handler in ROUTES:
            app.router.add_route(method, path, handler)
        for path, handler in server.VERB_ROUTES.items():
            app.router.add_post(path, handler)
        app.router.add_post("/api/command", server.command)
        app.router.add_post("/backup", server.settings_backup)
        app.router.add_post("/restore", server.settings_restore)
        app.router.add_get("/ws", server.websocket)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    def cookie(self, user):
        return {"Cookie": f"asl-rm={self.tokens[user]}"} if user else {}

    async def call(self, method, path="", user="ada", **body):
        response = await self.client.request(method, f"/api/scheduled-links{path}", headers=self.cookie(user),
                                             json=body if method in ("POST", "PUT") else None)
        return response.status, await response.json()

    NET = {"name": "Sunday Net", "node": CANYON, "target": EVENT_1, "start": "19:45", "end": "21:00", "days": [SUNDAY],
           "alerts": {which: {"play": OFF} for which in ALERTS}}

    async def save(self, user="ada", **changes):
        return await self.call("POST", user=user, **{**self.NET, **changes})

    async def refused(self, text, **changes):
        status, data = await self.save(**changes)
        self.assertEqual(status, 400, data)
        self.assertIn(text, data["error"])


class SetupTests(SiteCase):
    async def test_a_saved_link_is_listed_with_its_times_and_next_run_and_runs(self):
        status, data = await self.save()
        self.assertEqual(status, 200, data)
        link = data["link"]
        self.assertEqual((link["when"], link["owner"], link["enabled"], link["editable"]), ("Sun 19:45 to 21:00", "ada", True, True))
        _, listed = await self.call("GET")
        self.assertEqual([item["name"] for item in listed["links"]], ["Sunday Net"])
        self.assertEqual(listed["nodes"], [node.node for node in self.engine.settings.nodes])
        await self.tick("19:45")
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})
        _, listed = await self.call("GET")
        self.assertEqual([(run["name"], run["node"], run["target"], run["ends"]) for run in listed["running"]],
                         [("Sunday Net", CANYON, EVENT_1, at("21:00"))])
        self.assertIn("linked until Sun Jan 17, 21:00", listed["links"][0]["last_result"])

    async def test_editing_pausing_resuming_and_removing(self):
        await self.save()
        status, data = await self.call("PUT", "/1", **{**self.NET, "target": EVENT_2, "end": "20:15"})
        self.assertEqual((status, data["link"]["when"], data["link"]["target"]), (200, "Sun 19:45 to 20:15", EVENT_2))
        _, data = await self.call("POST", "/1", enabled=False)
        self.assertEqual((data["link"]["enabled"], data["link"]["next_run"]), (False, None))
        _, data = await self.call("POST", "/1", enabled=True)
        self.assertEqual(data["link"]["enabled"], True)
        self.assertEqual((await self.call("DELETE", "/1"))[0], 200)
        self.assertEqual((await self.call("DELETE", "/1"))[0], 404)
        self.assertEqual([entry[0] for entry in self.entries()][:5], [
            "add scheduled link", "edit scheduled link", "pause scheduled link", "resume scheduled link", "remove scheduled link"])

    async def test_an_id_too_big_to_store_is_a_link_that_is_gone(self):
        path = f"/{2 ** 63}"  # one past what SQLite holds (#341)
        for method, sent in (("PUT", self.NET), ("POST", {"enabled": True}), ("DELETE", {})):
            with self.subTest(method=method):
                self.assertEqual(await self.call(method, path, **sent), (404, {"error": "that scheduled link is gone"}))

    async def test_what_is_missing_or_wrong_is_named(self):
        for text, changes in (
            ("give it a name", {"name": "  "}),
            ("40 characters", {"name": "x" * 41}),
            ("pick a start time", {"start": "25:00"}),
            ("pick an end time", {"end": ""}),
            ("another time than the start", {"end": "19:45"}),
            ("pick at least one day", {"days": [7, True, "1"]}),
            ("pick a date", {"date": "2027-02-30"}),
            ("already passed", {"date": "2027-01-16"}),
            ("already passed", {"date": "2027-01-17", "start": "18:59"}),
            ("must be a node number", {"target": "N0APP"}),
            ("pick a hub or a node outside the network", {"target": MESA}),
            ("can only join or leave a hub", {"target": OUTSIDE}),  # control = hub
            ("a hub can't be linked to itself", {"node": HUB, "target": HUB}),
        ):
            with self.subTest(text):
                await self.refused(text, **changes)
        self.assertEqual(self.store.links(), [])

    async def test_an_overlap_on_the_same_node_is_refused_by_name(self):
        await self.save(name="First", start="19:00", end="20:00")
        named = 'It overlaps "First" (Sun 19:00 to 20:00), which also links Canyon Point'
        await self.refused(named, target=EVENT_2, start="19:30")
        await self.refused(named, target=EVENT_2, start="19:30", date="2027-01-24")
        await self.refused(named, target=EVENT_2, start="23:00", end="19:01", days=[5])
        for fine in ({"start": "20:00"}, {"start": "18:00", "end": "19:00"}, {"days": [0]}, {"node": MESA},
                     {"date": "2027-01-26", "start": "19:30"}):
            with self.subTest(fine):
                status, data = await self.save(target=EVENT_2, **fine)
                self.assertEqual(status, 200, data)

    async def test_a_window_over_midnight_and_over_the_week_overlaps_the_next_day(self):
        await self.save(name="Late", start="23:00", end="01:00", days=[SUNDAY])
        await self.refused('"Late"', start="00:30", end="02:00", days=[0])
        self.assertEqual((await self.save(start="01:00", end="02:00", days=[0]))[0], 200)

    async def test_two_one_time_links_overlap_only_on_their_dates(self):
        await self.save(name="Once", date="2027-01-24")
        self.assertEqual((await self.save(target=EVENT_2, date="2027-01-31"))[0], 200)
        await self.refused('"Once" (Once, Sun Jan 24, 2027 19:45 to 21:00)', target=EVENT_2, date="2027-01-24")

    async def test_several_nodes_may_join_one_hub_at_once_but_a_hub_has_one_link_out(self):
        for repeater in (RIDGE, MESA, CANYON):
            self.assertEqual((await self.save(node=repeater))[0], 200)
        self.assertEqual((await self.save(name="Out", node=EVENT_1, target=OUTSIDE))[0], 200)
        await self.refused('"Out"', node=EVENT_1, target=OTHER)

    async def test_a_partner_hub_sits_in_one_hub_at_a_time(self):
        await self.save(name="Partner", node=PARTNER_HUB, target=HUB)
        await self.refused('"Partner" (Sun 19:45 to 21:00), which also links Valley Hub', node=EVENT_1, target=PARTNER_HUB)

    async def test_a_loop_with_links_at_the_same_time_is_refused_by_name(self):
        await self.save(name="A", node=HUB, target=EVENT_1)
        await self.refused("would make a loop: Event 1 – Hub – Event 1, with \"A\" at the same time", node=EVENT_1, target=HUB)
        await self.save(name="B", node=EVENT_1, target=EVENT_2)
        await self.refused('with "A" and "B" at the same time', node=EVENT_2, target=HUB, start="20:30", end="22:00")
        self.assertEqual((await self.save(node=EVENT_2, target=HUB, start="21:00", end="22:00"))[0], 200)

    async def test_links_never_up_together_make_no_loop(self):
        await self.save(name="Early", node=HUB, target=EVENT_1, start="18:00", end="19:00", days=[0])
        await self.save(name="Late", node=EVENT_1, target=EVENT_2, start="20:00", end="21:00", days=[0])
        status, data = await self.save(node=EVENT_2, target=HUB, start="18:30", end="20:30", days=[0])
        self.assertEqual(status, 200, data)

    async def test_a_paused_link_is_checked_as_it_is_resumed(self):
        await self.save(name="First")
        await self.call("POST", "/1", enabled=False)
        self.assertEqual((await self.save(name="Second", target=EVENT_2))[0], 200)
        status, data = await self.call("POST", "/1", enabled=True)
        self.assertEqual(status, 400)
        self.assertIn('"Second"', data["error"])
        self.assertFalse(self.store.get(1).enabled)

    async def test_an_edit_that_would_start_during_the_run_in_progress_is_refused(self):
        await self.save()
        await self.tick("19:45")
        status, data = await self.call("PUT", "/1", **{**self.NET, "start": "20:00", "end": "22:00"})
        self.assertEqual(status, 400)
        self.assertIn('It would start while "Sunday Net" is still running, until Sun Jan 17, 21:00', data["error"])
        # A longer window holds from next week.
        self.assertEqual((await self.call("PUT", "/1", **{**self.NET, "end": "22:00"}))[0], 200)
        await self.tick("21:00")
        self.assertEqual(set(self.linked(CANYON)), {HUB})


class SetupRightsTests(SiteCase):
    """A scheduled link may only be what the same person could do with Link to."""

    async def test_who_may_not_see_or_save_any(self):
        for user, status in (("vic", 401), (None, 401)):
            self.assertEqual((await self.call("GET", user=user))[0], status)
            self.assertEqual((await self.save(user=user))[0], status)
        self.assertEqual((await self.save(node="1234"))[0], 403)  # not one of ours
        self.assertEqual((await self.save(user="vra"))[0], 403)
        self.assertEqual((await self.save(user="op", node=MESA))[0], 403)
        self.assertEqual((await self.save(user="op", target=EVENT_2))[0], 403)
        self.assertEqual((await self.save(user="op"))[0], 200)
        self.assertEqual([(link.owner, link.target) for link in self.store.links()], [("op", EVENT_1)])

    async def test_only_who_could_have_made_one_may_change_it(self):
        await self.save(target=EVENT_2)  # op controls the repeater, but not Event 2
        for method, path, body in (("PUT", "/1", self.NET), ("POST", "/1", {"enabled": False}), ("DELETE", "/1", {})):
            self.assertEqual((await self.call(method, path, user="op", **body))[0], 403, method)
        _, listed = await self.call("GET", user="op")
        self.assertEqual([(link["name"], link["editable"]) for link in listed["links"]], [("Sunday Net", False)])
        self.assertEqual(listed["nodes"], [HUB, EVENT_1, CANYON])
        _, listed = await self.call("GET", user="vra")
        self.assertEqual(listed["links"], [])

    async def test_an_edit_makes_the_editor_the_owner(self):
        await self.save()
        _, data = await self.call("PUT", "/1", user="op", **self.NET)
        self.assertEqual(data["link"]["owner"], "op")

    async def test_resuming_takes_the_same_rights_as_saving_it(self):
        self.auth.create_user("part", "long-password", "admin", [CANYON])  # an admin kept to some nodes
        self.tokens["part"] = self.auth.create_session(self.auth.get_user("part"))
        limited = self.auth.get_user("part").nodes is not None
        await self.save(target=EVENT_2)
        await self.call("POST", "/1", enabled=False)
        for user in ("op", *(["part"] if limited else [])):
            saved, _ = await self.save(user=user, target=EVENT_2, start="10:00", end="11:00")
            resumed, _ = await self.call("POST", "/1", user=user, enabled=True)
            self.assertEqual((saved, resumed), (403, 403), user)
        self.assertFalse(self.store.get(1).enabled)
        # Someone who may resumes it, and it stays its owner's.
        self.auth.update_user("op", "operator", [CANYON, EVENT_2])
        status, data = await self.call("POST", "/1", user="op", enabled=True)
        self.assertEqual((status, data["link"]["owner"], data["link"]["enabled"]), (200, "ada", True))

    async def test_resuming_checks_the_owner_it_will_run_as(self):
        await self.save(user="op")
        await self.call("POST", "/1", enabled=False)
        self.auth.update_user("op", "operator", [HUB])
        status, data = await self.call("POST", "/1", enabled=True)
        self.assertEqual((status, data["error"]), (400, "op may no longer link these nodes. Edit it to make it yours"))


class BackupTests(SiteCase):
    async def restore(self, blob):
        form = FormData()
        form.add_field("password", "long-password")
        form.add_field("parts", "accounts")
        form.add_field("file", blob, filename="backup.tar.gz")
        response = await self.client.post("/restore", data=form, headers=self.cookie("ada"))
        self.assertEqual(response.status, 200, await response.text())
        return await response.json()

    async def backup(self):
        return backup.create(self.data, {"asl-rm.db": self.auth, "scheduled_links.db": self.store}, "0", "host")

    async def test_the_links_come_back_with_the_accounts_but_not_a_run(self):
        self.schedule(CANYON, EVENT_1)
        await self.tick("19:45")
        blob = await self.backup()
        await self.tick("21:00")
        self.store.delete(1)
        self.now = at("19:00", day=24)
        reply = await self.restore(blob)
        self.assertIn("and 1 scheduled links", reply["restored"][0])
        self.assertEqual([link.name for link in self.store.links()], ["Sunday Net"])
        # Neither last week's end nor a missed start.
        await self.tick("19:00", day=24)
        self.assertEqual((self.sent, self.flags()), ([], {}))
        await self.tick("19:45", day=24)
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})

    async def test_a_run_in_progress_outlives_a_restore(self):
        blob = await self.backup()
        self.schedule(CANYON, EVENT_1)
        await self.tick("19:45")
        await self.restore(blob)
        self.assertEqual(self.store.links(), [])
        await self.tick("21:00")
        self.assertEqual(set(self.linked(CANYON)), {HUB})


class LinkNameTests(SiteCase):
    """Which links a scheduled link made: for people who are logged in, under every public value."""

    async def open(self, user):
        socket = await self.client.ws_connect("/ws", headers=self.cookie(user))
        self.addAsyncCleanup(socket.close)
        await socket.send_json({"action": "subscribe", "nodes": [EVENT_1]})
        return socket, await self.names(socket)

    async def names(self, socket):
        await socket.send_json({"action": "ping"})
        found = []
        while (message := await socket.receive_json(timeout=5))["type"] != "pong":
            if message["type"] == "link_names":
                found.append(message["data"])
        return found

    async def test_a_page_learns_the_name_as_it_links_and_that_it_is_gone(self):
        socket, replayed = await self.open("vic")
        self.assertEqual(replayed, [{}])
        self.schedule(EVENT_1, OUTSIDE)
        await self.tick("19:45")
        self.assertEqual(await self.names(socket), [{EVENT_1: {OUTSIDE: "Sunday Net"}}])
        self.assertEqual((await self.open("vic"))[1], [{EVENT_1: {OUTSIDE: "Sunday Net"}}])
        await self.tick("21:00")
        self.assertEqual(await self.names(socket), [{}])

    async def test_links_between_our_own_nodes_are_named_under_the_one_that_was_linked(self):
        # A repeater and a partner hub into a hub, and two hubs: the page finds each from either end.
        socket, _ = await self.open("vic")
        for node, target in ((CANYON, EVENT_1), (PARTNER_HUB, EVENT_2), (HUB, EVENT_2)):
            self.schedule(node, target, name=f"Net {node}")
        await self.tick("19:45")
        expected = {CANYON: {EVENT_1: "Net 1992"}, PARTNER_HUB: {EVENT_2: "Net 1997"}, HUB: {EVENT_2: "Net 1993"}}
        self.assertEqual((await self.names(socket))[-1], expected)
        self.assertEqual((await self.open("vic"))[1], [expected])

    async def test_a_link_that_was_there_before_keeps_its_own_label(self):
        self.schedule(EVENT_1, EVENT_GUEST)
        await self.tick("19:45")
        self.assertEqual((await self.open("vic"))[1], [{}])

    async def test_a_login_that_ended_gets_no_more(self):
        socket, _ = await self.open("vic")
        self.auth.delete_user("vic")
        self.schedule(EVENT_1, OUTSIDE)
        await self.tick("19:45")
        self.assertEqual(await self.names(socket), [])


class NoRolesTests(unittest.IsolatedAsyncioTestCase):
    """A site with no roles has no scheduled links, and its pages hear nothing of them."""

    async def test_the_routes_answer_404_and_the_socket_says_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            settings = Settings(demo=True, data_dir=data)
            settings.nodes = [NodeConfig(node="1998", host="demo", port=0, user="demo", password="")]
            auth = AuthStore(data / "asl-rm.db")
            auth.create_user("ada", "long-password", "admin")
            cookie = {"Cookie": f"asl-rm={auth.create_session(auth.get_user('ada'))}"}
            store = ScheduledLinkStore(data / "scheduled_links.db")
            engine = Engine(settings, auth, NodeDirectory(data / "a.txt", data / "b.txt", "", 15), scheduled_links=store)
            app = web.Application(middlewares=[server.guard])
            app["engine"] = engine
            for method, path, handler in ROUTES:
                app.router.add_route(method, path, handler)
            app.router.add_get("/ws", server.websocket)
            async with TestClient(TestServer(app)) as client:
                for method, path, _handler in ROUTES:
                    response = await client.request(method, path.replace("{id}", "1"), json={}, headers=cookie)
                    self.assertEqual(response.status, 404, path)
                socket = await client.ws_connect("/ws", headers=cookie)
                await engine.link_runner.tick(at("19:45"))
                engine.tick_scheduled_links()
                await asyncio.gather(*engine._link_ticks)
                await socket.send_json({"action": "subscribe", "nodes": ["1998"]})
                await socket.send_json({"action": "ping"})
                self.assertEqual((await socket.receive_json(timeout=5))["type"], "pong")
                await socket.close()
            await engine.close()
            auth.close()


class WindowTests(unittest.TestCase):
    """When a window starts and ends, on a clock with daylight saving."""

    ZONE = ZoneInfo("America/Denver")

    def window(self, start, end, after, **more):
        link = ScheduledLink("Net", CANYON, EVENT_1, start, end, more.get("days", list(range(7))), "ada")
        begins = link.next_start(datetime(*after, tzinfo=self.ZONE).timestamp(), self.ZONE)
        return tuple(datetime.fromtimestamp(when, self.ZONE).strftime("%b %d %H:%M %Z")
                     for when in (begins, link.ends_after(begins, self.ZONE)))

    def test_over_midnight_the_day_is_the_starts(self):
        self.assertEqual(self.window("23:00", "01:00", (2027, 1, 16, 12), days=[SUNDAY]),
                         ("Jan 17 23:00 MST", "Jan 18 01:00 MST"))

    def test_the_hour_the_clocks_skip(self):
        self.assertEqual(self.window("01:30", "02:30", (2027, 3, 14, 0)), ("Mar 14 01:30 MST", "Mar 14 03:00 MDT"))
        self.assertEqual(self.window("02:30", "04:00", (2027, 3, 14, 0)), ("Mar 14 03:00 MDT", "Mar 14 04:00 MDT"))
        # Wholly inside it there is no window that day.
        self.assertEqual(self.window("02:10", "02:50", (2027, 3, 14, 0)), ("Mar 15 02:10 MDT", "Mar 15 02:50 MDT"))

    def test_the_hour_the_clocks_repeat(self):
        self.assertEqual(self.window("00:30", "01:30", (2027, 11, 7, 0)), ("Nov 07 00:30 MDT", "Nov 07 01:30 MDT"))
        self.assertEqual(self.window("01:30", "02:30", (2027, 11, 7, 0)), ("Nov 07 01:30 MDT", "Nov 07 02:30 MST"))


if __name__ == "__main__":
    unittest.main()
