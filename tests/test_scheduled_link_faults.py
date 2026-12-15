"""Scheduled links when things go wrong (fork feature, arakasi1/sm-elite#148).

A link drops for a moment, a node refuses or doesn't answer, the dashboard stops halfway, a person changes the links
meanwhile. Whatever happens, the link a run made goes, the links it dropped come back, what a person did stands, and
what couldn't be done is told with a ⚠.
"""

import asyncio
import unittest
from dataclasses import replace
from datetime import datetime
from unittest import mock

from test_scheduled_links import (
    CANYON, EVENT_1, EVENT_2, EVENT_GUEST, HUB, MESA, OTHER, OUTSIDE, PARTNER_HUB, RIDGE, STATEWIDE, SUNDAY, RunnerCase, at,
)

from smelite.ami import AmiNotSent
from smelite.schedule import Job
from smelite.verbs import VerbError


class FaultCase(RunnerCase):
    """``redialing`` holds the links that are down just now, as {node, node}: the end that dialed one shows it as
    connecting and the other end shows nothing, as app_rpt has it."""

    def start_service(self):
        super().start_service()
        self.redialing = set()
        self.empty_reads = {}  # how many more reads of a node come back with no links
        self.engine.verbs.left_seconds = 0.05  # several reads
        poll, send = self.engine._poll_node, self.engine.run_command

        async def seen(node):
            snapshot = await poll(node)
            conns = []
            for conn in snapshot["conns"]:
                if {node, conn["node"]} in self.redialing:
                    if conn["direction"] != "OUT":
                        continue
                    conn["state"] = "CONNECTING"
                conns.append(conn)
            if self.empty_reads.get(node):
                self.empty_reads[node] -= 1
                conns = []
            return {**snapshot, "conns": conns}

        async def sent(command, local):
            words = command.split()
            if words[2:3] and words[-2:-1] == ["11"] and {local, words[-1]} in self.redialing:
                if self.linked(local).get(words[-1], ("",))[0] != "OUT":
                    self.sent.append(command.removeprefix("rpt cmd "))
                    return "OK"  # there is no such link at this end, so nothing happens
                self.redialing.discard(frozenset({local, words[-1]}))
            return await send(command, local)

        self.engine._poll_node, self.engine.run_command = seen, sent

    def blip(self, a, b):
        self.redialing.add(frozenset({a, b}))

    def refuse(self, *endings, reply="Error: try later"):
        """Answer ``reply`` to each command that ends like this, and don't carry it out."""
        self.on_send = lambda command, local: reply if command.endswith(endings) else None

    async def stop_before_sending(self, clock="19:45"):
        """The dashboard stops once the start is saved."""
        async def stop(*_args, **_kwargs):
            raise asyncio.CancelledError

        self.engine.verbs._send_change = stop
        with self.assertRaises(asyncio.CancelledError):
            await self.tick(clock)
        self.assertEqual(len(self.store.runs()), 1)
        await self.restart()

    def failures(self):
        return [entry for entry in self.entries() if entry[-1] == "failed"]


class BlipTests(FaultCase):
    async def test_a_link_that_is_being_redialed_at_the_end_has_not_left(self):
        self.schedule(CANYON, EVENT_1)
        await self.tick("19:45")
        self.blip(EVENT_1, CANYON)
        await self.tick("21:00")
        self.assertEqual((set(self.linked(CANYON)), self.store.runs(), self.flags()), ({HUB}, [], {}))

    async def test_an_old_link_that_is_being_redialed_at_the_start_is_dropped_and_put_back(self):
        for more in ((), (OTHER,)):  # with another link, the repeater's own list isn't empty
            with self.subTest(more):
                self.links.links = []
                self.dial(HUB, CANYON)
                for other in more:
                    self.dial(other, CANYON)
                self.now = at("19:00")
                link = self.schedule(CANYON, EVENT_1)
                self.blip(HUB, CANYON)
                await self.tick("19:45")
                self.assertEqual(set(self.linked(CANYON)), {EVENT_1, *more})
                self.redialing.clear()
                await self.tick("21:00")
                self.assertEqual((set(self.linked(CANYON)), self.flags()), ({HUB, *more}, {}))
                self.store.delete(link.id)

    async def test_a_few_reads_without_the_link_are_not_enough(self):
        self.schedule(CANYON, EVENT_1)
        await self.tick("19:45")
        self.empty_reads = {CANYON: 3, EVENT_1: 3}
        await self.tick("21:00")
        self.assertEqual((set(self.linked(CANYON)), self.flags()), ({HUB}, {}))

    async def test_a_target_hub_that_is_silent_has_not_lost_the_repeater(self):
        self.schedule(CANYON, EVENT_1)
        await self.tick("19:45")
        self.blip(EVENT_1, CANYON)
        poll = self.engine._poll_node

        async def silent(node):
            return {"node": node, "online": False, "conns": []} if node == EVENT_1 else await poll(node)

        self.engine._poll_node = silent
        await self.tick("21:00")
        self.assertEqual(len(self.store.runs()), 1)
        self.assertIn("Event 1 isn't answering, so it can't be told whether Canyon Point is linked to it", self.flags()[CANYON])
        self.engine._poll_node = poll
        await self.tick("21:10")
        self.assertEqual((set(self.linked(CANYON)), self.store.runs()), ({HUB}, []))


class DirectBlipTests(FaultCase):
    control = "direct"

    async def test_a_few_reads_without_the_link_are_not_enough(self):
        self.schedule(CANYON, STATEWIDE)
        await self.tick("19:45")
        self.empty_reads = {CANYON: 3}
        await self.tick("21:00")
        self.assertEqual((set(self.linked(CANYON)), self.flags()), ({HUB}, {}))

    async def test_an_old_link_its_hub_is_redialing_is_dropped_once_it_is_up(self):
        self.drop(CANYON, HUB)
        self.dial(HUB, CANYON)
        self.schedule(CANYON, EVENT_1)
        self.blip(HUB, CANYON)
        await self.tick("19:45")
        self.assertIn("still to Hub too", self.flags()[CANYON])
        self.redialing.clear()
        await self.tick("19:45:10")
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})
        await self.tick("21:00")
        self.assertEqual(self.linked(CANYON), {HUB: ("OUT", "Transceive", True)})


class UnreadableNodeTests(FaultCase):
    """A start whose nodes can't all be read."""

    def start_service(self):
        super().start_service()
        self.silent = getattr(self, "silent", set())
        self.reads, self.misses = 0, set()
        poll, send = self.engine._poll_node, self.engine.run_command

        async def seen(node):
            self.reads += 1
            if node in self.silent or self.reads in self.misses:
                return {"node": node, "online": False, "conns": []}
            return await poll(node)

        async def sent(command, local):
            if local in self.silent:
                raise AmiNotSent("no connection")
            return await send(command, local)

        self.engine._poll_node, self.engine.run_command = seen, sent

    def up_but_unseen(self, *, hub=HUB, node=CANYON):
        """The hub dialed the node, and both its login and the link go away."""
        self.drop(node, HUB)
        self.dial(hub, node)
        self.silent.add(hub)
        self.blip(hub, node)

    def back(self):
        self.silent.clear()
        self.redialing.clear()

    async def test_one_failed_read_anywhere_costs_no_start(self):
        for number in range(1, 45, 5):  # test_scheduled_link_chance.py tries them all
            with self.subTest(read=number):
                self.links.links = []
                self.dial(HUB, CANYON)
                self.now = at("19:00")
                link = self.schedule(CANYON, EVENT_1)
                self.reads, self.misses = 0, {number}
                await self.tick("19:45")
                await self.tick("19:45:10")
                self.assertEqual((set(self.linked(CANYON)), self.flags()), ({EVENT_1}, {}))
                await self.tick("21:00")
                await self.tick("21:00:10")
                self.assertEqual(set(self.linked(CANYON)), {HUB})
                self.store.delete(link.id)
                self.engine.schedule.flags.see("ada", [CANYON], 10**6)

    async def test_an_outage_until_too_late_is_a_skipped_start_with_its_reason(self):
        link = self.schedule(CANYON, EVENT_1)
        self.silent = {EVENT_1}
        for clock in ("19:45", "19:46", "19:46:50"):
            await self.tick(clock)
        self.assertEqual((self.entries(), self.store.runs()), ([], []))
        await self.tick("19:47")
        self.assertIn("skipped: Event 1 isn't answering", self.result(link))
        self.silent = set()
        await self.tick("19:47:10")
        self.assertEqual(set(self.linked(CANYON)), {HUB})

    async def test_a_command_that_never_reached_the_node_is_sent_again(self):
        self.schedule(CANYON, EVENT_1, date="2027-01-17", days=[])
        self.on_send = self.unreachable
        await self.tick("19:45")
        self.assertEqual((self.store.runs(), self.flags(), self.store.links()[0].enabled), ([], {}, True))
        self.on_send = None
        await self.tick("19:45:10")
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})

    @staticmethod
    def unreachable(command, local):
        raise AmiNotSent("no connection")

    async def test_a_refusal_still_ends_it(self):
        self.schedule(EVENT_1, EVENT_2)
        self.drop(EVENT_1, EVENT_GUEST)
        self.dial(EVENT_1, HUB)
        self.dial(EVENT_2, HUB)
        self.dial(HUB, EVENT_1)
        await self.tick("19:45")
        self.assertIn("would make a loop", self.flags()[EVENT_1])
        self.links.links = []
        await self.tick("19:45:10")
        self.assertEqual(self.sent, [])

    async def bridges(self, node):
        link = self.schedule(node, EVENT_1)
        self.up_but_unseen(node=node)
        await self.tick("19:45")
        self.assertEqual(self.sent, [])  # it may be in the hub that isn't answering
        await self.tick("19:46:30")
        self.assertIn(EVENT_1, self.linked(node))
        self.assertIn("couldn't be told whether", " ".join(self.details()))
        await self.restart()
        self.back()
        await self.tick("19:50")
        await self.tick("19:50:10")
        self.assertNotIn(HUB, self.linked(node))
        self.assertIn("turns out to be linked to Hub too", " ".join(self.details()))
        await self.tick("21:00")
        self.assertIn(HUB, self.linked(node))
        self.assertNotIn(EVENT_1, self.linked(node))
        self.assertEqual((self.flags(), self.result(link)), ({}, "ended, back on Hub"))

    async def test_a_hub_its_owner_may_not_control_keeps_the_node(self):
        link = self.schedule(CANYON, EVENT_1, owner="op")
        self.auth.update_user("op", "operator", [CANYON, EVENT_1])
        self.up_but_unseen()
        await self.tick("19:46:30")
        self.assertEqual(set(self.linked(CANYON)), {HUB, EVENT_1})
        self.back()
        await self.tick("19:50")
        self.assertNotIn(f"{HUB} ilink 11 {CANYON}", self.sent)
        self.assertNotIn(f"{CANYON} ilink 11 {HUB}", self.sent)
        self.assertEqual((set(self.linked(CANYON)), self.store.runs()), ({HUB}, []))
        self.assertIn(f"linked to Hub too, and op may not control {HUB}. So it leaves Event 1 again", self.flags()[CANYON])
        self.assertIn("may not control", self.result(link))
        self.assertIn(("scheduled link start", CANYON, EVENT_1, "failed"), self.entries())

    async def deferred(self, link, meanwhile):
        """A start whose command never reached the node, while someone does ``meanwhile``."""
        def out(command, local):
            self.now += 1
            meanwhile()
            raise AmiNotSent("no connection")

        self.on_send = out
        await self.tick("19:45")
        self.on_send = None
        self.assertEqual(self.store.runs(), [])
        await self.tick("19:45:10")
        return self.store.get(link.id)

    async def test_what_a_person_did_to_the_link_meanwhile_is_not_undone(self):
        for more in ({}, {"date": "2027-01-17", "days": []}):
            with self.subTest("paused", **more):
                link = self.schedule(CANYON, EVENT_1, **more)
                found = await self.deferred(link, lambda: self.store.set_enabled(link.id, False, self.now))
                self.assertEqual((found.enabled, self.sent), (False, []))
                self.now = at("19:00")
            with self.subTest("edited", **more):
                link = self.schedule(CANYON, EVENT_1, **more)
                later = replace(link, start="20:30")
                found = await self.deferred(link, lambda: self.store.update(later, self.now))
                self.assertEqual((found.start, found.enabled, found.checked > at("19:45"), self.sent), ("20:30", True, True, []))
                self.now = at("19:00")
                self.store.delete(link.id)
            with self.subTest("removed", **more):
                link = self.schedule(CANYON, EVENT_1, **more)
                self.assertIsNone(await self.deferred(link, lambda: self.store.delete(link.id)))
                self.assertEqual(self.sent, [])
                self.now = at("19:00")

    async def test_a_one_time_link_moved_to_another_day_as_its_start_is_refused_stays_on(self):
        link = self.schedule(EVENT_1, EVENT_2, date="2027-01-17", days=[])
        take = self.engine.verbs.take

        async def refused(node, target):
            self.store.update(replace(link, date="2027-01-24"), self.now + 1)
            await take(node, target)
            raise VerbError("it would make a loop")

        self.engine.verbs.take = refused
        await self.tick("19:45")
        found = self.store.get(link.id)
        self.assertEqual((found.date, found.enabled), ("2027-01-24", True))

    async def test_a_hub_that_comes_back_still_holding_the_node_is_left_and_gets_it_back(self):
        await self.bridges(CANYON)

    async def test_the_same_for_a_partner_hub(self):
        await self.bridges(PARTNER_HUB)

    async def test_a_silent_hub_that_did_not_have_the_node_is_not_waited_for(self):
        self.drop(CANYON, HUB)
        self.schedule(CANYON, EVENT_1)
        await self.tick("19:44:50")
        for hub in (HUB, EVENT_2, PARTNER_HUB):
            self.engine.verbs.note({"node": hub, "online": True, "conns": []})
        self.silent = {EVENT_2}
        await self.tick("19:45")
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})
        await self.tick("21:00")
        self.assertEqual((self.linked(CANYON), self.store.runs(), self.flags()), ({}, [], {}))

    async def test_an_unrelated_silent_hub_neither_delays_the_start_nor_the_end(self):
        self.schedule(CANYON, EVENT_1)
        self.silent = {EVENT_2, PARTNER_HUB, CANYON}
        await self.tick("19:45")
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})
        await self.tick("21:00")
        self.assertEqual((set(self.linked(CANYON)), self.store.under_way(), self.flags()), ({HUB}, [], {}))

    async def test_a_link_someone_makes_to_that_hub_meanwhile_stays(self):
        self.schedule(CANYON, EVENT_1)
        self.up_but_unseen()
        await self.tick("19:46:30")
        self.assertEqual(set(self.store.runs()[0].unread), {HUB})
        self.links.links = [link for link in self.links.links if {link.caller, link.callee} != {HUB, CANYON}]
        self.back()
        self.assertEqual(await self.engine.run_command(f"rpt cmd {HUB} ilink 3 {CANYON}", HUB), f"OK: demo accepted `rpt cmd {HUB} ilink 3 {CANYON}`")
        for clock in ("19:50", "19:50:10"):
            await self.tick(clock)
            self.assertEqual((self.sent, set(self.linked(CANYON))), ([], {HUB, EVENT_1}))
        await self.tick("21:00")
        self.assertEqual(set(self.linked(CANYON)), {HUB})


class DirectUnreadableNodeTests(UnreadableNodeTests):
    control = "direct"

    async def test_a_move_to_a_hub_that_was_silent_made_while_stopped_stands(self):
        self.drop(CANYON, HUB)
        self.dial(CANYON, STATEWIDE)
        self.schedule(CANYON, EVENT_1)
        self.silent = {HUB}
        for clock in ("19:45", "19:46:20"):
            await self.tick(clock)
        await self.stop_before_sending("19:46:30")
        self.back()
        self.drop(CANYON, STATEWIDE)
        self.dial(CANYON, HUB)
        await self.tick("19:50")
        self.assertEqual((self.sent, set(self.linked(CANYON)), self.store.runs()), ([], {HUB}, []))
        self.assertIn("so it was left on Hub", self.flags()[CANYON])

    async def test_an_unrelated_silent_hub_neither_delays_the_start_nor_the_end(self):
        self.schedule(CANYON, EVENT_1)
        self.silent = {EVENT_2, PARTNER_HUB}
        await self.tick("19:45")
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})
        await self.tick("21:00")
        self.assertEqual((set(self.linked(CANYON)), self.flags()), ({HUB}, {}))

    async def test_an_outage_until_too_late_is_a_skipped_start_with_its_reason(self):
        link = self.schedule(CANYON, EVENT_1)
        self.silent = {CANYON}
        await self.tick("19:45")
        await self.tick("19:47")
        self.assertIn("skipped: Canyon Point isn't answering", self.result(link))


class NextLinkTests(FaultCase):
    """A scheduled link on a node whose earlier one hasn't put back everything yet."""

    async def two(self, node, first, second):
        self.schedule(node, first, name="First")
        link = self.schedule(node, second, "22:00", "23:00", name="Second")
        await self.tick("19:45")
        return link

    async def test_it_starts_and_the_old_link_comes_back_after_it(self):
        self.drop(EVENT_1, EVENT_GUEST)
        self.dial(EVENT_1, STATEWIDE)
        await self.two(EVENT_1, OUTSIDE, OTHER)
        self.refuse(f"ilink 13 {STATEWIDE}")
        await self.tick("21:00")
        await self.tick("22:00")
        self.assertEqual((set(self.linked(EVENT_1)), [run.name for run in self.store.runs()]), ({OTHER}, ["Second"]))
        self.assertIn(f"First · ended as Second starts, which puts {STATEWIDE} back at its end", self.details())
        self.on_send = None
        await self.restart()
        await self.tick("23:00")
        self.assertEqual((self.linked(EVENT_1), self.store.runs()), ({STATEWIDE: ("OUT", "Transceive", True)}, []))

    async def test_a_second_start_that_is_refused_leaves_the_old_link_to_be_made(self):
        link = await self.two(EVENT_1, OUTSIDE, OTHER)
        self.refuse(f"ilink 13 {EVENT_GUEST}", f"ilink 13 {OTHER}")
        await self.tick("21:00")
        await self.tick("22:00")
        self.assertIn("failed", self.result(link))
        self.on_send = None
        await self.tick("22:00:10")
        self.assertEqual((set(self.linked(EVENT_1)), self.store.runs()), ({EVENT_GUEST}, []))

    async def cut_off(self):
        """Event 1 goes away with Canyon Point's link to it, until after the next net, to Event 2, has ended too."""
        link = await self.two(CANYON, EVENT_1, EVENT_2)
        poll = self.engine._poll_node
        self.silent = {EVENT_1}

        async def seen(node):
            return {"node": node, "online": False, "conns": []} if node in self.silent else await poll(node)

        self.engine._poll_node = seen
        self.blip(EVENT_1, CANYON)
        for clock in ("21:00", "22:00", "22:01:40"):
            await self.tick(clock)
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1, EVENT_2})
        await self.tick("23:00")
        self.assertEqual((set(self.linked(CANYON)), self.result(link)), ({EVENT_1, HUB}, "ended, back on Hub"))

    def event_1_is_back(self):
        self.silent = set()
        self.redialing.clear()

    async def test_a_target_hub_that_was_away_until_after_the_next_net_lets_go_of_the_node(self):
        await self.cut_off()
        self.assertEqual((self.store.under_way(), self.engine.link_runner.link_names()), ([], {}))
        self.event_1_is_back()
        await self.tick("23:30")
        self.assertEqual((self.sent, set(self.linked(CANYON)), self.store.runs()), ([f"{EVENT_1} ilink 11 {CANYON}"], {HUB}, []))
        self.assertIn("Event 1 still had Canyon Point", self.details()[-1])

    async def test_the_next_net_after_that_starts_and_goes_on_watching_it(self):
        await self.cut_off()
        self.schedule(CANYON, PARTNER_HUB, "23:10", "23:40", name="Third")
        await self.tick("23:10")
        self.assertIn(PARTNER_HUB, self.linked(CANYON))
        await self.tick("23:40")
        self.event_1_is_back()
        await self.tick("23:50")
        self.assertEqual((set(self.linked(CANYON)), self.store.runs()), ({HUB}, []))

    async def test_a_link_to_it_that_someone_makes_after_that_stays(self):
        await self.cut_off()
        self.links.links = [link for link in self.links.links if {link.caller, link.callee} != {EVENT_1, CANYON}]
        self.event_1_is_back()
        verbs = self.engine.verbs
        self.assertTrue((await verbs.carry_out(lambda: verbs.move(CANYON, EVENT_1), "ada")).ok)
        for clock in ("23:30", "23:31:30"):
            await self.tick(clock)
            self.assertEqual((self.sent, set(self.linked(CANYON))), ([], {EVENT_1}))
        self.assertEqual(self.store.runs(), [])

    async def test_it_is_given_up_with_a_flag_when_it_never_comes_back(self):
        await self.cut_off()
        await self.tick("11:00", day=18)
        self.assertEqual(self.store.runs(), [])
        self.assertIn("Event 1 never answered", self.flags()[CANYON])

    async def test_its_return_while_the_old_link_is_still_owed_strands_nobody(self):
        await self.two(CANYON, EVENT_1, EVENT_2)
        poll = self.engine._poll_node
        self.silent = {EVENT_1}

        async def seen(node):
            return {"node": node, "online": False, "conns": []} if node in self.silent else await poll(node)

        self.engine._poll_node = seen
        self.blip(EVENT_1, CANYON)
        for clock in ("21:00", "22:00", "22:01:40"):
            await self.tick(clock)
        self.silent = {HUB, EVENT_1}
        await self.tick("23:00")
        self.assertEqual(len(self.store.under_way()), 1)
        self.event_1_is_back()
        await self.tick("23:10")
        await self.tick("23:10:10")
        self.assertEqual((set(self.linked(CANYON)), self.store.under_way()), ({HUB}, []))

    async def test_a_hub_unseen_at_the_start_does_not_keep_a_node_that_was_put_back_into_another(self):
        self.schedule(CANYON, EVENT_1, name="First")
        self.dial(PARTNER_HUB, CANYON)  # where someone put it while Hub was away, as below
        poll = self.engine._poll_node
        self.silent = {HUB}

        async def seen(node):
            return {"node": node, "online": False, "conns": []} if node in self.silent else await poll(node)

        self.engine._poll_node = seen
        self.drop(CANYON, HUB)
        self.dial(HUB, CANYON)
        self.blip(HUB, CANYON)
        await self.tick("19:45")
        await self.tick("21:00")
        self.assertEqual(set(self.linked(CANYON)), {HUB, PARTNER_HUB})
        self.event_1_is_back()
        await self.tick("21:30")
        self.assertEqual((set(self.linked(CANYON)), self.store.runs()), ({PARTNER_HUB}, []))

    def silence(self):
        """Nodes in ``self.silent`` don't answer from here on."""
        poll = self.engine._poll_node
        self.silent = set()

        async def seen(node):
            return {"node": node, "online": False, "conns": []} if node in self.silent else await poll(node)

        self.engine._poll_node = seen

    async def test_the_hub_it_goes_back_to_was_silent_too_and_keeps_it(self):
        self.silence()
        await self.two(CANYON, EVENT_1, EVENT_2)
        self.refuse(f"{HUB} ilink 13 {CANYON}")
        await self.tick("21:00")
        self.on_send = None
        self.dial(HUB, CANYON)  # someone put it back, and then Hub went away
        self.blip(HUB, CANYON)
        self.silent = {HUB}
        runner, go_on = self.engine.link_runner, self.engine.link_runner._continue
        runner._continue = lambda run, now: go_on(run, now) if run.name != "First" else asyncio.sleep(0)
        for clock in ("22:00", "22:01:40", "23:00"):
            await self.tick(clock)
        self.assertNotIn(EVENT_2, self.linked(CANYON))
        self.event_1_is_back()
        for clock in ("23:10", "23:20", "23:30"):
            await self.tick(clock)
            self.assertEqual(set(self.linked(CANYON)), {HUB}, clock)
        self.assertEqual(self.store.runs(), [])

    async def test_a_third_net_that_finds_the_first_ones_link_still_puts_the_node_back(self):
        self.silence()
        await self.two(CANYON, EVENT_1, EVENT_2)
        link = self.schedule(CANYON, EVENT_1, "23:10", "23:40", name="Third")
        self.silent = {EVENT_1}
        self.blip(EVENT_1, CANYON)
        for clock in ("21:00", "22:00", "22:01:40"):
            await self.tick(clock)
        self.silent = {EVENT_2, HUB}
        self.redialing.clear()
        self.blip(EVENT_2, CANYON)
        runner, go_on = self.engine.link_runner, self.engine.link_runner._continue
        runner._continue = lambda run, now: go_on(run, now) if run.name == "Third" else asyncio.sleep(0)
        for clock in ("23:10", "23:11:40"):
            await self.tick(clock)
        self.assertEqual([run.name for run in self.store.runs()], ["Third"])
        self.assertIn("linked until", self.result(link))
        self.event_1_is_back()
        for clock in ("23:20", "23:40", "23:41"):
            await self.tick(clock)
        self.assertEqual((set(self.linked(CANYON)), self.store.runs()), ({HUB}, []))

    async def test_a_hub_that_had_it_from_someone_and_went_silent_is_waited_for(self):
        self.silence()
        self.schedule(CANYON, EVENT_1)
        await self.tick("19:45")
        self.silent = {EVENT_1}
        await self.tick("21:00")
        verbs = self.engine.verbs
        self.drop(CANYON, EVENT_1)
        self.assertTrue((await verbs.carry_out(lambda: verbs.move(CANYON, EVENT_2), "ada")).ok)
        self.engine.verbs.note(await self.engine._poll_node(EVENT_2))
        self.silent = {EVENT_2}
        self.blip(EVENT_2, CANYON)
        await self.tick("21:05")
        self.assertEqual(set(self.linked(CANYON)), {EVENT_2})
        self.event_1_is_back()
        await self.tick("21:10")
        self.assertEqual((set(self.linked(CANYON)), self.store.runs()), ({EVENT_2}, []))

    async def test_one_that_turns_up_before_the_node_is_put_back_keeps_it(self):
        self.schedule(CANYON, EVENT_1, name="First")
        self.dial(PARTNER_HUB, CANYON)
        poll = self.engine._poll_node
        self.silent = {HUB}

        async def seen(node):
            return {"node": node, "online": False, "conns": []} if node in self.silent else await poll(node)

        self.engine._poll_node = seen
        self.drop(CANYON, HUB)
        self.dial(HUB, CANYON)
        self.blip(HUB, CANYON)
        await self.tick("19:45")
        self.refuse(f"{EVENT_1} ilink 11 {CANYON}")
        await self.tick("21:00")
        self.on_send = None
        self.event_1_is_back()
        for clock in ("21:30", "21:31", "21:32:10"):
            await self.tick(clock)
        self.assertEqual((set(self.linked(CANYON)), self.store.runs()), ({HUB}, []))
        self.assertIn("Valley Hub was not linked again", self.flags()[CANYON])

    async def test_a_node_someone_moved_while_its_old_link_was_owed_goes_back_to_where_they_put_it(self):
        await self.two(CANYON, EVENT_1, EVENT_2)
        self.refuse(f"{HUB} ilink 13 {CANYON}")
        await self.tick("21:00")
        self.assertEqual(self.linked(CANYON), {})
        self.on_send = None
        verbs = self.engine.verbs
        self.assertTrue((await verbs.carry_out(lambda: verbs.move(CANYON, PARTNER_HUB), "ada")).ok)
        runner, take = self.engine.link_runner, self.engine.link_runner._continue

        async def not_yet(run, now):
            # What keeps the first one's end from noticing: Hub isn't answering.
            if run.name != "First":
                await take(run, now)

        runner._continue = not_yet
        await self.tick("22:00")
        self.assertEqual((set(self.linked(CANYON)), [run.name for run in self.store.runs()]), ({EVENT_2}, ["Second"]))
        await self.tick("23:00")
        self.assertEqual((set(self.linked(CANYON)), self.store.runs()), ({PARTNER_HUB}, []))

    async def test_whoever_may_not_take_it_from_its_old_hub_may_not_while_it_is_owed_to_it(self):
        self.schedule(CANYON, EVENT_1, name="First")
        link = self.schedule(CANYON, EVENT_2, "22:00", "23:00", name="Second", owner="op")
        self.auth.update_user("op", "operator", [CANYON, EVENT_2])
        await self.tick("19:45")
        self.refuse(f"{HUB} ilink 13 {CANYON}")
        await self.tick("21:00")
        await self.tick("22:00")
        self.assertEqual(self.result(link), f"skipped: op may not control {HUB}")
        self.on_send = None
        await self.tick("22:00:10")
        self.assertEqual((set(self.linked(CANYON)), self.store.runs()), ({HUB}, []))

    async def test_a_node_that_cannot_leave_its_target_keeps_the_next_one_waiting(self):
        link = await self.two(CANYON, EVENT_1, EVENT_2)
        self.refuse(f"{EVENT_1} ilink 11 {CANYON}")
        await self.tick("21:00")
        await self.tick("22:00")
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})
        self.on_send = None
        await self.tick("22:00:10")
        self.assertEqual(set(self.linked(CANYON)), {EVENT_2})
        await self.tick("23:00")
        self.assertEqual((set(self.linked(CANYON)), self.result(link)), ({HUB}, "ended, back on Hub"))

    async def test_an_old_link_that_is_not_even_dialed_is_given_up_after_minutes(self):
        self.schedule(CANYON, EVENT_1)
        await self.tick("19:45")
        self.refuse(f"{HUB} ilink 13 {CANYON}", reply="OK")
        for clock in ("21:00", "21:01", "21:02", "21:03", "21:04"):
            await self.tick(clock)
        self.assertEqual(len(self.store.runs()), 1)
        await self.tick("21:05:10")
        self.assertEqual(self.store.runs(), [])
        self.assertIn("doesn't even keep dialing it, so link it by hand", self.flags()[CANYON])


class RestoreTests(FaultCase):
    async def test_an_old_link_that_was_taken_but_is_not_even_dialed_is_tried_again(self):
        self.schedule(CANYON, EVENT_1)
        await self.tick("19:45")
        self.refuse(f"{HUB} ilink 13 {CANYON}", reply="OK")
        await self.tick("21:00")
        self.assertEqual((self.linked(CANYON), len(self.store.runs())), ({}, 1))
        self.assertIn("Hub did not come up. It is tried again until it works", self.flags()[CANYON])
        self.on_send = None
        await self.tick("21:00:10")
        self.assertEqual((set(self.linked(CANYON)), self.store.runs()), ({HUB}, []))


class UndroppedTests(FaultCase):
    """The start could not drop an old link, which bridges two hubs."""

    async def test_it_is_tried_again_each_tick_and_told_once(self):
        link = self.schedule(CANYON, EVENT_1)
        # Refused, and taken without anything happening.
        for reply, day in (("Error: try later", 17), ("OK", 24)):
            with self.subTest(reply):
                self.refuse(f"{HUB} ilink 11 {CANYON}", reply=reply)
                before = len(self.failures())
                for clock in ("19:45", "19:45:10", "19:45:20"):
                    await self.tick(clock, day)
                    self.assertIn(f"{HUB} ilink 11 {CANYON}", self.sent, clock)
                self.assertEqual(len(self.failures()) - before, 1)
                self.assertIn("Dropping that is tried again until it works", self.flags()[CANYON])
                self.on_send = None
                await self.tick("19:45:30", day)
                self.assertEqual((self.sent, set(self.linked(CANYON))), ([f"{HUB} ilink 11 {CANYON}"], {EVENT_1}))
                self.assertIn("Canyon Point left Hub after all", self.details()[-1])
                self.assertIn("linked until", self.result(link))
                await self.tick("19:45:40", day)
                self.assertEqual(self.sent, [])
                await self.tick("21:00", day)
                self.assertEqual(set(self.linked(CANYON)), {HUB})

    async def test_the_drops_after_a_refused_one_are_made_too(self):
        self.drop(EVENT_1, EVENT_GUEST)
        self.dial(EVENT_1, STATEWIDE)
        self.dial(EVENT_1, OTHER)
        self.schedule(EVENT_1, OUTSIDE)
        self.refuse(f"ilink 11 {OTHER}")
        await self.tick("19:45")
        self.on_send = None
        await self.tick("19:45:10")
        self.assertEqual(set(self.linked(EVENT_1)), {OUTSIDE})
        await self.tick("21:00")
        self.assertEqual(set(self.linked(EVENT_1)), {STATEWIDE, OTHER})

    async def test_it_goes_on_after_a_restart_and_while_the_end_waits(self):
        self.schedule(CANYON, EVENT_1)
        self.refuse(f"{HUB} ilink 11 {CANYON}")
        await self.tick("19:45")
        await self.restart()
        self.refuse(f"{HUB} ilink 11 {CANYON}")
        for clock, linked in (("21:00", {HUB, EVENT_1}), ("21:00:10", {EVENT_1})):
            self.now = at(clock)
            await self.engine.link_runner.tick(self.now)  # nothing was heard yet, so it waits
            self.assertEqual((self.store.runs()[0].phase, set(self.linked(CANYON))), ("waiting", linked))
            self.on_send = None

    async def test_an_old_link_made_again_by_hand_stays(self):
        self.schedule(CANYON, EVENT_1)
        await self.tick("19:45")
        self.dial(HUB, CANYON)  # bridged on purpose
        for clock in ("19:46", "20:30"):
            await self.tick(clock)
            self.assertEqual((self.sent, set(self.linked(CANYON))), ([], {HUB, EVENT_1}))
        await self.restart()
        await self.tick("20:40")
        self.assertEqual(self.sent, [])
        await self.tick("21:00")
        self.assertEqual((set(self.linked(CANYON)), self.flags()), ({HUB}, {}))

    async def test_it_is_not_dropped_once_it_is_the_only_link(self):
        self.schedule(CANYON, EVENT_1)
        self.refuse(f"{HUB} ilink 11 {CANYON}")
        await self.tick("19:45")
        self.on_send = None
        self.drop(CANYON, EVENT_1)  # someone took it off Event 1, seeing the ⚠
        await self.tick("19:46")
        self.assertEqual((self.sent, set(self.linked(CANYON))), ([], {HUB}))
        await self.tick("21:00")
        self.assertEqual((self.sent, set(self.linked(CANYON)), self.store.runs()), ([], {HUB}, []))


class FailedStartTests(FaultCase):
    async def test_a_new_link_that_could_not_be_taken_back_is_dropped_on_a_later_tick(self):
        self.schedule(CANYON, EVENT_1)
        self.links.connect_seconds = 1e6
        self.refuse(f"{EVENT_1} ilink 11 {CANYON}")
        await self.tick("19:45")
        self.assertEqual(set(self.linked(CANYON)), {HUB, EVENT_1})  # still being dialed
        self.on_send = None
        await self.tick("19:45:10")
        self.assertEqual((set(self.linked(CANYON)), self.store.runs()), ({HUB}, []))
        self.assertEqual(len(self.failures()), 1)

    async def test_a_start_cut_short_until_after_the_end_is_told(self):
        link = self.schedule(CANYON, EVENT_1)
        await self.stop_before_sending()
        await self.tick("21:30")
        self.assertEqual((self.sent, set(self.linked(CANYON)), self.store.runs()), ([], {HUB}, []))
        self.assertIn("failed: the dashboard was stopped as it started, and it was not linked before its end", self.flags()[CANYON])
        self.assertIn("not linked before its end", self.result(link))

    async def test_a_repeater_in_no_hub_is_not_taken_while_it_may_be_in_one_that_is_silent(self):
        self.drop(CANYON, HUB)
        self.dial(HUB, CANYON)
        self.blip(HUB, CANYON)
        poll = self.engine._poll_node

        async def silent(node):
            return {"node": node, "online": False, "conns": []} if node == HUB else await poll(node)

        self.schedule(CANYON, EVENT_1)
        self.engine._poll_node = silent
        await self.tick("19:45")
        self.assertEqual(self.sent, [])
        self.engine._poll_node = poll
        await self.tick("19:45:30")
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})
        await self.tick("21:00")
        self.assertEqual(set(self.linked(CANYON)), {HUB})


class ByHandTests(FaultCase):
    async def test_a_start_cut_short_lets_a_move_by_hand_stand(self):
        link = self.schedule(CANYON, EVENT_1)
        await self.stop_before_sending()
        self.drop(CANYON, HUB)
        self.dial(EVENT_2, CANYON)
        await self.tick("19:50")
        self.assertEqual((self.sent, set(self.linked(CANYON)), self.store.runs()), ([], {EVENT_2}, []))
        self.assertEqual(self.result(link), "skipped: Canyon Point was moved while the dashboard was stopped, so it was left on Event 2")
        self.assertIn("so it was left on Event 2", self.flags()[CANYON])
        await self.tick("21:00")
        self.assertEqual(set(self.linked(CANYON)), {EVENT_2})

    async def test_a_start_cut_short_goes_on_from_the_old_link(self):
        self.schedule(CANYON, EVENT_1)
        await self.stop_before_sending()
        await self.tick("19:46")
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})
        await self.tick("21:00")
        self.assertEqual((set(self.linked(CANYON)), self.flags()), ({HUB}, {}))

    async def end_is_retried(self):
        """Past the end, off the target, and the old link is refused."""
        link = self.schedule(CANYON, EVENT_1)
        await self.tick("19:45")
        self.refuse(f"ilink 13 {CANYON}")
        await self.tick("21:00")
        self.assertEqual((self.linked(CANYON), len(self.store.runs())), ({}, 1))
        self.on_send = None
        return link

    async def test_a_node_put_back_on_the_target_while_the_end_is_retried_stays(self):
        for restart in (False, True):
            with self.subTest(restart=restart):
                self.now = at("19:00")
                link = await self.end_is_retried()
                self.dial(EVENT_1, CANYON)
                if restart:
                    await self.restart()
                await self.tick("22:30")
                self.assertEqual((self.sent, set(self.linked(CANYON)), self.store.runs()), ([], {EVENT_1}, []))
                self.assertEqual(self.result(link), "Canyon Point has been linked to Event 1 again since, so it was left there")
                self.store.delete(link.id)
                self.links.links = []
                self.dial(HUB, CANYON)

    async def test_a_node_put_elsewhere_while_the_end_is_retried_stays(self):
        await self.end_is_retried()
        self.dial(EVENT_2, CANYON)
        await self.tick("21:10")
        self.assertEqual((self.sent, set(self.linked(CANYON)), self.store.runs()), ([], {EVENT_2}, []))
        self.assertIn("Hub was not linked again: Canyon Point has been linked to Event 2 since", self.flags()[CANYON])

    async def test_a_move_by_hand_just_before_the_old_link_is_made_again_stands(self):
        self.schedule(CANYON, EVENT_1)
        await self.tick("19:45")
        verbs, carry_out = self.engine.verbs, self.engine.verbs.carry_out

        async def meanwhile(plan, user, **more):
            if EVENT_1 not in self.linked(CANYON) and not self.linked(CANYON):
                self.dial(EVENT_2, CANYON)
            return await carry_out(plan, user, **more)

        verbs.carry_out = meanwhile
        await self.tick("21:00")
        self.assertEqual(set(self.linked(CANYON)), {EVENT_2})


class UnreadableTests(FaultCase):
    """One saved row that can't be read is no reason to hold up the others."""

    def spoil(self, table, **columns):
        with self.store._db:
            for column, value in columns.items():
                self.store._db.execute(f"UPDATE {table} SET {column} = ? WHERE name = 'Bad'", (value,))

    async def test_a_link_is_paused_and_told_and_the_rest_goes_on(self):
        for spoiled in ({"start": ""}, {"days": "x"}, {"date": "never"}, {"alerts": "{"}, {"checked": "then"}):
            with self.subTest(spoiled):
                self.now = at("19:00")
                good = self.schedule(CANYON, EVENT_1)
                bad = self.schedule(RIDGE, EVENT_2, start="22:00", end="23:00", name="Bad")
                self.spoil("links", **spoiled)
                with self.assertLogs("smelite", "ERROR") as logs:
                    await self.tick("19:45")
                    await self.tick("21:00")
                self.assertEqual(len(logs.output), 1)
                self.assertEqual((set(self.linked(CANYON)), self.store.runs()), ({HUB}, []))
                self.assertIn('Scheduled link "Bad": skipped: its saved settings can\'t be read', self.flags()[RIDGE])
                kept = self.store.get(bad.id)
                self.assertEqual((kept.enabled, kept.as_dict(self.now)["next_run"]), (False, None))
                await self.engine.publish_next_links()
                self.store.delete(good.id)
                self.store.delete(bad.id)

    async def test_a_run_with_unreadable_times_is_ended_and_told(self):
        self.schedule(MESA, EVENT_1, name="Good")
        self.schedule(CANYON, EVENT_1, name="Bad")
        await self.tick("19:45")
        self.spoil("runs", ends="later")
        with self.assertLogs("smelite", "ERROR"):
            await self.tick("20:00")
        self.assertEqual((set(self.linked(CANYON)), set(self.linked(MESA))), ({HUB}, {EVENT_1}))
        self.assertIn("its times can't be read, so it ends now", self.flags()[CANYON])
        await self.tick("21:00")
        self.assertEqual(set(self.linked(MESA)), {HUB})

    async def test_a_run_with_unreadable_alerts_goes_on_to_its_end(self):
        self.schedule(CANYON, EVENT_1, name="Bad")
        await self.tick("19:45")
        self.spoil("runs", alerts="{")
        with self.assertLogs("smelite", "ERROR") as logs:
            await self.tick("20:00")
            await self.tick("20:01")
            self.assertEqual((len(logs.output), set(self.linked(CANYON))), (1, {EVENT_1}))
            await self.tick("21:00")
        self.assertEqual(set(self.linked(CANYON)), {HUB})

    async def test_an_unreadable_scheduled_action_holds_up_no_end(self):
        schedule = self.engine.schedule
        self.schedule(CANYON, EVENT_1)
        schedule.add(Job(node=CANYON, action="move", at="", days=[SUNDAY], owner="ada", target=EVENT_2))
        await self.tick("19:45")
        await self.tick("21:00")
        self.assertEqual(set(self.linked(CANYON)), {HUB})
        with schedule._db:
            schedule._db.execute("UPDATE jobs SET days = 'x'")
        with self.assertLogs("smelite", "ERROR"):
            await self.tick("19:45", day=24)
            await self.tick("21:00", day=24)
        self.assertEqual(set(self.linked(CANYON)), {HUB})


class TogetherTests(FaultCase):
    """Scheduled links and scheduled actions in the same minute."""

    async def test_a_scheduled_move_waits_for_a_start_on_the_same_hub(self):
        self.schedule(CANYON, EVENT_1)
        job = self.engine.schedule.add(Job(node=MESA, action="move", at="19:45", days=[SUNDAY], owner="ada", target=EVENT_1))
        answer, going = self.engine.run_command, asyncio.Event()

        async def slow(command, local):
            if command.endswith(f"ilink 13 {CANYON}"):
                going.set()
                await asyncio.sleep(0.1)
            return await answer(command, local)

        self.engine.run_command = slow
        self.now = at("19:45")
        tick = asyncio.create_task(self.engine.link_runner.tick(self.now))
        await going.wait()
        await self.engine.run_due(datetime(2027, 1, 17, 19, 45))
        await tick
        self.assertIn("Linked Mesa Peak to Event 1", self.engine.schedule.get(job.id).last_result)
        self.assertEqual((set(self.linked(MESA)), set(self.linked(CANYON)), self.flags()), ({EVENT_1}, {EVENT_1}, {}))

    async def test_a_slow_scheduled_action_holds_up_no_scheduled_link(self):
        ticks, stuck = asyncio.Event(), asyncio.Event()
        real = asyncio.sleep

        async def run_due(_moment):
            stuck.set()
            await asyncio.Event().wait()

        self.engine.run_due = run_due
        self.engine.tick_scheduled_links = lambda: ticks.set() if stuck.is_set() else None
        with mock.patch("smelite.monitor.asyncio.sleep", lambda seconds: real(0.001)), \
                mock.patch("smelite.monitor.due_minutes", lambda last, now: [datetime(2027, 1, 17, 19, 45)]):
            loops = [asyncio.create_task(loop) for loop in (self.engine._schedule_loop(), self.engine._scheduled_links_loop())]
            await asyncio.wait_for(ticks.wait(), 5)
        for loop in loops:
            loop.cancel()
        await asyncio.gather(*loops, return_exceptions=True)

    async def test_the_service_runs_the_loop(self):
        await self.engine.start()
        self.assertIn("scheduled links", [task.get_name() for task in self.engine._tasks])


if __name__ == "__main__":
    unittest.main()
