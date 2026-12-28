"""Bridges (spec #315, #318): moving one into a hub that links out warns and asks, and Yes keeps it in (ADR 0007's amendment).

The server's Add as a hub's Link to and the bridge's own send it, on the demo engine and the test's clock with the
bridge 1988 dialed into the hub and Event 1 on its guest's net; ``watch()`` is one round of the bridge watcher.
"""

import asyncio
import unittest

from test_bridge_dial_first import Http
from test_bridge_kept import KeptCase
from test_bridge_watch import BRIDGE, NET
from test_scheduled_links import CANYON, EVENT_1, EVENT_2, EVENT_GUEST, HUB, OTHER, STATEWIDE, RunnerCase

from asl_rm.config import NodeConfig

MOVED = "DMR Bridge is linked to Hub. It will call into Event 1 instead."
WARNED = f"{MOVED} Event 1 is linked out to {EVENT_GUEST}. DMR Bridge will be heard there. Go ahead?"
BACK = f"DMR Bridge will call into Hub. Hub is linked out to {STATEWIDE}. DMR Bridge will be heard there. Go ahead?"


class WarnedCase(KeptCase):
    def into(self, hub):
        return {"verb": "add", "node": hub, "target": BRIDGE, "say_who_calls": True}

    async def moves(self, hub, user="ada"):
        """The bridge moved into a hub with a Yes to whatever it asks, as the page sends it."""
        data = await self.answered(user=user, keep=False, **self.into(hub))
        self.assertTrue(data["ok"], data)
        return data

    async def stays_in(self, hub, clock=None):
        await self.watch(clock)
        self.assertEqual((self.sent, self.in_hub(), self.out()), ([], {hub}, []))


class QuestionTests(WarnedCase):
    async def test_it_names_the_hub_it_leaves_and_who_would_hear_it_and_has_no_box(self):
        self.assertEqual(await self.asked(**self.into(EVENT_1)), (WARNED, ""))

    async def test_without_asking_who_calls_the_warning_follows_add_s_own_question(self):
        self.assertEqual((await self.asked("add", node=EVENT_1, target=BRIDGE))[0],
                         f"DMR Bridge is linked to Hub. Link it to Event 1 instead? Event 1 is linked out to {EVENT_GUEST}. "
                         "DMR Bridge will be heard there.")

    async def test_every_outside_node_that_would_hear_it_with_the_hub_that_dialed_it(self):
        self.dial(EVENT_2, NET)
        self.dial(EVENT_2, EVENT_1)
        self.dial(EVENT_1, OTHER)
        self.assertEqual((await self.asked(**self.into(EVENT_2)))[0],
                         f"DMR Bridge is linked to Hub. It will call into Event 2 instead. Event 2 is linked out to {NET}. It is "
                         f"joined to Event 1, which is linked out to {EVENT_GUEST} and {OTHER}. DMR Bridge will be heard on {NET}, "
                         f"{EVENT_GUEST} and {OTHER}. Go ahead?")

    async def test_another_outside_link_that_came_up_meanwhile_brings_a_new_question(self):
        self.dial(EVENT_1, NET)
        status, data = await self.call("/api/network/add", node=EVENT_1, target=BRIDGE, say_who_calls=True, confirm=WARNED)
        self.assertEqual((status, data, self.sent),
                         (200, {"ok": False, "confirm": f"{MOVED} Event 1 is linked out to {EVENT_GUEST} and {NET}. DMR Bridge "
                                                        f"will be heard on {EVENT_GUEST} and {NET}. Go ahead?"}, []))


class YesTests(WarnedCase):
    async def test_it_moves_and_is_never_dropped_for_that_link(self):
        data = await self.moves(EVENT_1)
        self.assertEqual((data["message"], data["undo"] > 0), ("Added DMR Bridge to Event 1", True))
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 13 {EVENT_1}", f"{BRIDGE} ilink 11 {HUB}"])
        await self.stays_in(EVENT_1, "19:00:02")
        await self.stays_in(EVENT_1, "19:30")

    async def test_nor_by_a_round_that_comes_while_its_new_link_is_coming_up(self):
        poll, rounds = self.engine._poll_node, []

        async def busy(node):
            if f"{BRIDGE} ilink 13 {EVENT_1}" in self.sent and not rounds:
                rounds.append(None)
                await self.engine.bridge_watch.tick(self.now)
            return await poll(node)

        self.engine._poll_node = busy
        await self.moves(EVENT_1)
        self.assertEqual((len(rounds), self.sent), (1, [f"{BRIDGE} ilink 13 {EVENT_1}", f"{BRIDGE} ilink 11 {HUB}"]))
        await self.stays_in(EVENT_1)

    async def test_for_every_link_it_named_and_no_other(self):
        self.dial(EVENT_2, NET)
        self.dial(EVENT_2, EVENT_1)
        await self.moves(EVENT_2)
        await self.stays_in(EVENT_2, "19:05")
        self.dial(EVENT_1, OTHER)
        await self.watch("19:10")
        self.assertEqual((self.sent, self.out()), ([f"{BRIDGE} ilink 11 {EVENT_2}"], [(EVENT_2, EVENT_1, OTHER)]))
        await self.watch("19:20")
        self.drop(EVENT_1, OTHER)
        await self.watch("19:30")
        self.assertEqual((self.sent, self.in_hub()), ([f"{BRIDGE} ilink 13 {EVENT_2}"], {EVENT_2}))

    async def test_the_choice_ends_with_that_link(self):
        await self.moves(EVENT_1)
        self.drop(EVENT_1, EVENT_GUEST)
        await self.stays_in(EVENT_1, "19:10")
        await self.stays_in(EVENT_1, "19:10:30")
        self.dial(EVENT_1, EVENT_GUEST)
        await self.watch("19:10:32")
        self.assertEqual((self.sent, self.in_hub()), ([f"{BRIDGE} ilink 11 {EVENT_1}"], set()))

    async def test_a_dial_refused_leaves_it_where_it_was_with_no_choice(self):
        self.on_send = lambda command, local: "Error: no route" if local == BRIDGE else None
        confirm, _box = await self.asked(**self.into(EVENT_1))
        status, data = await self.call("/api/network/add", node=EVENT_1, target=BRIDGE, say_who_calls=True, confirm=confirm)
        self.assertEqual((status, data["ok"], self.in_hub()), (200, False, {HUB}), data)
        self.on_send = None
        self.drop(BRIDGE, HUB)
        self.dial(BRIDGE, EVENT_1)  # by hand
        await self.watch()
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {EVENT_1}"])

    async def test_the_pages_and_the_action_log_say_so(self):
        await self.moves(EVENT_1)
        self.assertEqual(self.engine.network.payload()["bridges"][BRIDGE]["kept"], [{"source": EVENT_1, "remote": EVENT_GUEST}])
        self.assertEqual(self.entries(), [("add to hub", BRIDGE, EVENT_1, "done")])
        self.assertEqual(self.details(), [f"rpt cmd {BRIDGE} ilink 13 {EVENT_1} · rpt cmd {BRIDGE} ilink 11 {HUB} · DMR Bridge "
                                          f"kept in while Event 1 is linked to {EVENT_GUEST}"])


class BackInTests(WarnedCase):
    """The bridge is out for its hub's outside link, and is brought back in while that is up."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.drop(BRIDGE, HUB)
        self.dial(BRIDGE, HUB, mode="Monitor", permanent=False)
        self.dial(HUB, STATEWIDE)
        await self.watch()
        self.assertEqual(self.out(), [(HUB, HUB, STATEWIDE)])

    async def test_it_comes_back_in_the_mode_it_had_and_its_drop_is_forgotten(self):
        self.assertEqual(await self.asked(**self.into(HUB)), (BACK, ""))
        await self.moves(HUB)
        self.assertEqual((self.sent, self.linked(BRIDGE), self.out()),
                         ([f"{BRIDGE} ilink 12 {HUB}"], {HUB: ("OUT", "Monitor", True)}, []))
        await self.stays_in(HUB, "19:00:02")
        self.drop(HUB, STATEWIDE)
        await self.stays_in(HUB, "19:10")

    async def test_the_watcher_doesnt_dial_it_too(self):
        await self.watch()  # it has seen the bridge gone
        send = self.engine._run_command

        async def before(command, local):  # a round that ran just before the link is there
            if command == f"rpt cmd {BRIDGE} ilink 12 {HUB}":
                self.engine._run_command = send
                await self.engine.bridge_watch.tick(self.now)
            return await send(command, local)

        self.engine._run_command = before
        await self.moves(HUB)
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 12 {HUB}"])

    async def test_a_second_link_right_after_takes_it_out_again(self):
        await self.moves(HUB)
        self.dial(HUB, NET)
        await self.watch()
        self.assertEqual((self.sent, self.out()), ([f"{BRIDGE} ilink 11 {HUB}"], [(HUB, HUB, NET)]))
        await self.watch()
        self.assertEqual((await self.asked(**self.into(HUB)))[0],
                         f"DMR Bridge will call into Hub. Hub is linked out to {STATEWIDE} and {NET}. DMR Bridge will be heard on "
                         f"{STATEWIDE} and {NET}. Go ahead?")
        await self.moves(HUB)
        await self.stays_in(HUB, "19:05")

    async def test_when_the_dial_is_refused_it_waits_for_that_link_to_end_as_before(self):
        await self.watch()
        self.on_send = lambda command, local: "Error: no route" if local == BRIDGE else None
        status, data = await self.call("/api/network/add", node=HUB, target=BRIDGE, say_who_calls=True, confirm=BACK)
        self.assertEqual((status, data["ok"]), (200, False), data)
        self.on_send = None
        await self.watch("19:05")
        self.assertEqual((self.sent, self.out()), ([], [(HUB, HUB, STATEWIDE)]))
        self.drop(HUB, STATEWIDE)
        await self.watch("19:10")
        self.assertEqual((self.sent, self.in_hub()), ([f"{BRIDGE} ilink 2 {HUB}"], {HUB}))

    async def test_undo_takes_it_out_again_to_wait_as_it_did(self):
        await self.moves(HUB)
        await self.verb("undo")
        self.assertEqual((self.sent, self.in_hub(), self.out()), ([f"{BRIDGE} ilink 11 {HUB}"], set(), [(HUB, HUB, STATEWIDE)]))
        await self.watch("19:05")
        self.assertEqual((self.sent, self.in_hub()), ([], set()))
        self.drop(HUB, STATEWIDE)
        await self.watch("19:10")
        self.assertEqual((self.sent, self.linked(BRIDGE)), ([f"{BRIDGE} ilink 2 {HUB}"], {HUB: ("OUT", "Monitor", False)}))

    async def test_undo_once_a_second_link_took_it_out_has_it_wait_for_the_first_too(self):
        await self.moves(HUB)
        self.dial(HUB, NET)
        await self.watch()
        await self.watch()
        await self.verb("undo")
        self.drop(HUB, NET)
        await self.watch("19:05")
        self.assertEqual((self.sent, self.in_hub()), ([], set()))

    async def test_moved_elsewhere_it_is_asked_only_about_that_hub_s_links(self):
        self.assertEqual((await self.asked(**self.into(EVENT_1)))[0],
                         f"DMR Bridge will call into Event 1. Event 1 is linked out to {EVENT_GUEST}. DMR Bridge will be heard there. "
                         "Go ahead?")
        await self.moves(EVENT_1)
        await self.verb("undo")
        self.assertEqual((self.in_hub(), self.out()), (set(), [(HUB, HUB, STATEWIDE)]))


class MovedElsewhereTests(WarnedCase):
    """The bridge is out for its hub's outside link and is moved to a hub that doesn't link out, so there is no choice to
    save, and that outside link ends as the bridge is dialed there."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.dial(HUB, STATEWIDE)
        await self.watch()
        await self.watch()  # it has seen the bridge gone
        self.assertEqual(self.out(), [(HUB, HUB, STATEWIDE)])

    def as_it_is_dialed(self, then):
        """``then`` is awaited as the bridge is about to dial Event 2."""
        send = self.engine._run_command

        async def before(command, local):
            if command == f"rpt cmd {BRIDGE} ilink 13 {EVENT_2}":
                self.engine._run_command = send
                await then()
            return await send(command, local)

        self.engine._run_command = before

    async def link_ends(self):
        self.drop(HUB, STATEWIDE)
        await self.engine.bridge_watch.tick(self.now)

    async def test_a_round_that_comes_then_leaves_it_to_the_move(self):
        self.as_it_is_dialed(self.link_ends)
        await self.moves(EVENT_2)
        self.assertEqual((self.sent, self.in_hub(), self.out()), ([f"{BRIDGE} ilink 13 {EVENT_2}"], {EVENT_2}, []))
        await self.watch("19:05")
        self.assertEqual((self.sent, self.in_hub()), ([], {EVENT_2}))

    async def test_nor_does_one_that_read_the_links_before_it_was_in(self):
        watch, going, read = self.engine.bridge_watch, asyncio.Event(), asyncio.Event()
        links, moved = watch._links, watch._moved

        async def slow(node):
            found = await links(node)
            read.set()
            await going.wait()
            return found

        async def round_begins():
            self.drop(HUB, STATEWIDE)
            watch._links = slow
            self.round = asyncio.create_task(watch.tick(self.now))
            await read.wait()

        async def then_moved(*args):
            going.set()
            await moved(*args)

        watch._moved = then_moved
        self.as_it_is_dialed(round_begins)
        await self.moves(EVENT_2)
        await self.round
        self.assertEqual((self.sent, self.in_hub(), self.out()), ([f"{BRIDGE} ilink 13 {EVENT_2}"], {EVENT_2}, []))

    async def test_when_the_dial_is_refused_it_goes_back_as_before(self):
        self.as_it_is_dialed(self.link_ends)
        self.on_send = lambda command, local: "Error: no route" if command.endswith(EVENT_2) else None
        self.assertFalse((await self.answered(keep=False, **self.into(EVENT_2)))["ok"])
        await self.watch("19:05")
        self.assertEqual((self.sent, self.in_hub(), self.out()), ([f"{BRIDGE} ilink 13 {HUB}"], {HUB}, [(HUB, HUB, STATEWIDE)]))
        await self.watch("19:05:02")
        self.assertEqual((self.sent, self.out()), ([], []))


class StillDialingTests(WarnedCase):
    async def test_undo_while_the_link_out_is_still_being_dialed_leaves_it_out_for_that(self):
        await self.engine.bridge_watch.dialing([(HUB, STATEWIDE)])  # sent, not showing yet
        self.assertEqual(self.in_hub(), set())
        await self.moves(HUB)
        await self.verb("undo")
        self.assertEqual((self.sent, self.in_hub(), self.out()), ([f"{BRIDGE} ilink 11 {HUB}"], set(), [(HUB, HUB, STATEWIDE)]))


class KeptAlreadyTests(WarnedCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.kept()

    async def test_once_nothing_keeps_it_out_it_is_on_its_way_back(self):
        self.dial(HUB, NET)
        await self.leaves()
        self.drop(HUB, NET)
        self.sent.clear()
        status, data = await self.call("/api/network/add", node=HUB, target=BRIDGE, say_who_calls=True)
        self.assertEqual((status, data, self.sent), (400, {"error": "DMR Bridge is on its way back to Hub"}, []))

    async def test_undo_of_bringing_it_back_keeps_the_choice_from_before(self):
        self.dial(HUB, NET)
        await self.leaves()
        await self.watch()
        await self.moves(HUB)
        await self.verb("undo")
        self.assertEqual(self.out(), [(HUB, HUB, NET)])
        await self.watch("19:05")
        self.assertEqual((self.sent, self.in_hub()), ([], set()))
        self.drop(HUB, NET)
        await self.watch("19:10")
        self.assertEqual(self.in_hub(), {HUB})
        await self.stays_in(HUB, "19:10:02")

    async def test_a_move_between_two_hubs_that_link_out_and_its_undo_swap_the_choices(self):
        await self.moves(EVENT_1)
        await self.stays_in(EVENT_1)
        await self.verb("undo")
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 13 {HUB}", f"{BRIDGE} ilink 11 {EVENT_1}"])
        await self.stays_in(HUB, "19:05")
        self.drop(BRIDGE, HUB)
        self.dial(BRIDGE, EVENT_1)
        await self.watch()
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {EVENT_1}"])


class WhoMayTests(WarnedCase):
    async def test_every_hub_that_dialed_a_link_it_would_be_heard_on(self):
        self.auth.create_user("bo", "long-password", "operator", [BRIDGE, HUB, EVENT_1, EVENT_2])
        self.auth.create_user("cy", "long-password", "operator", [BRIDGE, HUB, EVENT_2])
        self.dial(EVENT_2, EVENT_1)
        status, data = await self.call("/api/network/add", "cy", node=EVENT_2, target=BRIDGE, say_who_calls=True)
        self.assertEqual((status, data, self.sent), (403, {"error": "not allowed on this node"}, []))
        await self.moves(EVENT_2, "bo")
        await self.stays_in(EVENT_2)


class WithoutABridgeTests(Http, RunnerCase):
    async def test_a_repeater_into_a_hub_that_links_out_is_asked_as_before(self):
        status, data = await self.call("/api/network/add", node=EVENT_1, target=CANYON, say_who_calls=True)
        self.assertEqual(data, {"ok": False, "confirm": "Canyon Point is linked to Hub. It will call into Event 1 instead. Go ahead?"})
        await self.verb("add", node=EVENT_1, target=CANYON, say_who_calls=True)
        self.assertEqual(self.sent, [f"{EVENT_1} ilink 13 {CANYON}", f"{HUB} ilink 11 {CANYON}"])  # control = hub


class WithoutRolesTests(Http, RunnerCase):
    def site_nodes(self):
        return [NodeConfig(node="1998", host="demo", port=0, user="demo", password="")]

    async def test_there_is_no_add(self):
        status, _data = await self.call("/api/network/add", node="1998", target=BRIDGE)
        self.assertEqual((status, self.sent), (404, []))


if __name__ == "__main__":
    unittest.main()
