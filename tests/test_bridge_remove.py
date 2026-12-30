"""Bridges (#355): Remove keeps a bridge out of the hub its saved drop is for, and Undo has it wait to go back.

The hub links out, so a round saves the bridge's drop and sends it, but the bridge is still in the hub: the drop was
refused, had no effect, or its link still shows. Someone then takes the bridge out with Remove (the ✕) or Disconnect.
"""

import asyncio
import unittest

from test_bridge_change import LEAVES, OUT_FOR_STATEWIDE, RETURNS, ChangeCase
from test_bridge_watch import BRIDGE, NET
from test_scheduled_links import CANYON, EVENT_2, HUB, PARTNER_HUB, STATEWIDE

from asl_rm.ami import AmiError, AmiNotSent
from asl_rm.bridge_watch import RETRY
from asl_rm.schedule import Job
from asl_rm.verbs import VerbError

REMOVES = f"{HUB} ilink 11 {BRIDGE}"
REMOVE, DISCONNECT = ("remove", HUB, BRIDGE), ("disconnect", BRIDGE)


class StillInCase(ChangeCase):
    async def still_in(self, how="refused", restart=False):
        """The hub links out and the bridge's drop is saved, but not carried out."""
        await self.again()
        self.dial(HUB, STATEWIDE)
        self.on_send = lambda command, local: "Error: try later" if how == "refused" else "OK"
        await self.round([LEAVES])
        self.on_send = None
        if restart:
            await self.restart()
        self.is_left({HUB}, OUT_FOR_STATEWIDE)

    async def stays_out(self):
        """Out for good: also once the outside link has ended and a return would have been sent again."""
        await self.round([])
        self.is_left(())
        self.drop(HUB, STATEWIDE)
        for later in (0, RETRY + 1, RETRY + 1):
            self.now += later
            await self.round([])
        self.is_left(())

    async def comes_back(self):
        await self.watch()
        await self.watch()
        self.is_left({HUB})


class StaysOutTests(StillInCase):
    async def test_removed_or_disconnected_it_stays_out_once_the_outside_link_ends(self):
        for how in ("refused", "no effect"):
            for restart in (False, True):
                for verb, sent in ((REMOVE, REMOVES), (DISCONNECT, LEAVES)):
                    with self.subTest(verb[0], how=how, restart=restart):
                        await self.still_in(how, restart)
                        outcome = await self.change(*verb)
                        self.assertEqual((outcome.ok, outcome.undo, self.sent), (True, True, [sent]), outcome)
                        await self.stays_out()

    async def test_after_a_restart_with_the_hub_free_and_the_dropped_link_still_showing(self):
        self.dial(HUB, STATEWIDE)
        self.drop_shows_late(HUB)
        await self.round([LEAVES])
        await self.restart()
        self.drop(HUB, STATEWIDE)
        await self.round([])
        self.is_left({HUB}, OUT_FOR_STATEWIDE)
        self.assertTrue((await self.change(*REMOVE)).ok)
        await self.stays_out()

    async def test_while_the_link_that_was_dropped_still_shows_no_round_saves_a_drop_for_it_again(self):
        for verb in (REMOVE, DISCONNECT):
            for saved in (True, False):  # also when the hub linked out by hand just then, before any round saw it
                with self.subTest(verb[0], saved=saved):
                    if saved:
                        await self.still_in()
                        self.now += RETRY + 1
                    else:
                        await self.again()
                        self.dial(HUB, STATEWIDE)
                    self.on_send = lambda command, local: "OK" if " ilink 11 " in command else None
                    self.assertTrue((await self.change(*verb)).ok)
                    await self.watch()
                    self.is_left({HUB})
                    self.on_send = None
                    self.drop(BRIDGE, HUB)
                    await self.stays_out()

    async def test_one_that_never_goes_counts_as_in_its_hub_again(self):
        await self.still_in()
        self.on_send = lambda command, local: "OK"
        self.assertTrue((await self.change(*REMOVE)).ok)
        self.on_send = None
        self.now += RETRY + 1
        await self.round([LEAVES])
        self.is_left((), OUT_FOR_STATEWIDE)

    async def test_a_scheduled_remove_keeps_it_out_too(self):
        for how in ("refused", "no effect"):
            with self.subTest(how):
                await self.still_in(how)
                self.sent.clear()
                job = Job(node=BRIDGE, action="remove", target=HUB, at="20:00", days=[1], owner="ada")
                said = await self.engine.run_scheduled(self.engine.schedule.add(job))
                self.assertTrue(said.startswith("Removed DMR Bridge from Hub"), said)
                await self.stays_out()

    async def test_a_drop_saved_for_another_hub_is_kept(self):
        await self.still_in()
        self.dial(BRIDGE, EVENT_2)
        self.assertTrue((await self.change("remove", EVENT_2, BRIDGE)).ok)
        self.is_left({HUB}, OUT_FOR_STATEWIDE)
        self.now += RETRY + 1
        await self.round([LEAVES])
        self.drop(HUB, STATEWIDE)
        await self.round([RETURNS])

    async def test_no_round_brings_it_back_while_the_remove_is_sent(self):
        await self.still_in()
        send, rounds = self.scripted.send, []

        async def sends(command, local):
            if command.endswith(REMOVES):
                self.drop(HUB, STATEWIDE)
                rounds.append(asyncio.create_task(self.engine.bridge_watch.tick(self.now)))
                for _ in range(200):
                    await asyncio.sleep(0)
            return await send(command, local)

        self.scripted.send = sends
        self.assertTrue((await self.change(*REMOVE)).ok)
        await asyncio.gather(*rounds)
        self.assertEqual((len(rounds), self.sent), (1, [REMOVES]))
        await self.stays_out()


class NotRemovedTests(StillInCase):
    async def test_refused_or_never_sent_the_saved_drop_is_as_it_was(self):
        for how in ("refused", "never sent"):
            for restart in (False, True):
                for hub_free in (False, True):
                    with self.subTest(how, restart=restart, hub_free=hub_free):
                        await self.again()
                        self.dial(HUB, STATEWIDE)
                        self.drop_shows_late(HUB)
                        await self.round([LEAVES])
                        self.on_send = None
                        if restart:
                            await self.restart()
                        if hub_free:
                            self.drop(HUB, STATEWIDE)
                        saved = self.store.bridge_drops(), self.store.told_to_go()
                        if how == "refused":
                            self.on_send = lambda command, local: "Error: try later" if local == HUB else None
                        else:
                            self.fails_to_send(HUB)
                        outcome = await self.change(*REMOVE)
                        self.assertEqual((outcome.ok, outcome.undo, REMOVES in self.sent), (False, False, how == "refused"))
                        if hub_free or not restart:  # else a round has sent it again by now
                            self.assertEqual((self.store.bridge_drops(), self.store.told_to_go()), saved)
                        self.is_left({HUB} if hub_free or not restart else (), OUT_FOR_STATEWIDE)
                        self.on_send = None
                        self.drop(HUB, STATEWIDE)
                        self.drop(BRIDGE, HUB)  # the round's own drop shows at last
                        await self.comes_back()

    def fails_to_send(self, node):
        """This node's reads work, but no command reaches it."""
        send = self.scripted.send

        async def sends(command, local):
            if local == node and not command.startswith("rpt lstats "):
                raise AmiNotSent("Asterisk manager is not answering")
            return await send(command, local)

        self.scripted.send = sends

    async def test_with_its_answer_lost_the_drop_stays_forgotten(self):
        for carried_out in (True, False):
            with self.subTest(carried_out=carried_out):
                await self.still_in()
                self.scripted.stop_after(0, carried_out=carried_out)
                outcome = await self.change(*REMOVE)
                self.scripted.answer_again()
                self.assertEqual((outcome.ok, outcome.unsure, self.out()), (False, True, []))
                if carried_out:
                    await self.stays_out()
                else:  # still in, so it is as any bridge in a hub that links out
                    self.now += RETRY + 1
                    await self.round([LEAVES])
                    self.is_left((), OUT_FOR_STATEWIDE)

    async def test_with_its_answer_lost_and_still_in_it_leaves_and_comes_back_whenever_a_round_looks(self):
        """Also when the round's own drop is long ago, so that the next round sends it again at once."""
        for verb, command in ((REMOVE, REMOVES), (DISCONNECT, LEAVES)):
            with self.subTest(verb[0]):
                await self.still_in()
                self.now += RETRY + 1
                self.lose_the_answer_once(command)
                outcome = await self.change(*verb)
                self.assertEqual((outcome.ok, outcome.unsure), (False, True))
                self.is_left((), OUT_FOR_STATEWIDE)
                self.drop(HUB, STATEWIDE)
                await self.comes_back()

    def lose_the_answer_once(self, lost):
        """The next such command isn't carried out, and gets no answer."""
        def answers(command, _local):
            if command.endswith(lost):
                self.on_send = None
                raise AmiError("AMI connection dropped")

        self.on_send = answers

    async def test_a_drop_that_cant_be_forgotten_is_told_and_nothing_is_sent(self):
        await self.still_in()
        self.failing("bridge_back")
        with self.assertRaisesRegex(VerbError, "^it couldn't be saved that DMR Bridge is to stay out, so nothing was sent: disk full$"):
            await self.change(*REMOVE)
        self.mend()
        self.assertEqual(self.sent, [])
        self.is_left({HUB}, OUT_FOR_STATEWIDE)

    async def test_a_drop_that_cant_be_put_back_leaves_the_outcome_as_it_is(self):
        await self.still_in()
        self.on_send = lambda command, local: "Error: try later"
        self.failing("bridge_dropped")
        with self.assertLogs("asl_rm", "ERROR"):
            outcome = await self.change(*REMOVE)
        self.mend()
        self.assertEqual(outcome.error, "Hub could not drop DMR Bridge: try later.")


class UndoTests(StillInCase):
    async def test_with_the_hub_still_linked_out_it_waits_to_go_back(self):
        for verb in (REMOVE, DISCONNECT):
            for restart in (False, True):
                for elsewhere in (False, True):  # the hub is linked to another outside node by then
                    with self.subTest(verb[0], restart=restart, elsewhere=elsewhere):
                        await self.still_in()
                        await self.change(*verb)
                        out_for = STATEWIDE
                        if elsewhere:
                            out_for = NET
                            self.drop(HUB, STATEWIDE)
                            self.dial(HUB, NET)
                        outcome = await self.change("undo", "ada")
                        self.assertEqual((outcome.ok, self.sent), (True, []), outcome)
                        self.is_left((), [(HUB, HUB, out_for)])
                        if restart:
                            await self.restart()
                        await self.round([])
                        self.drop(HUB, out_for)
                        await self.round([RETURNS])
                        await self.comes_back()

    async def test_with_the_hub_free_it_is_linked_again_and_no_drop_is_left(self):
        for verb, dials in ((REMOVE, f"{HUB} ilink 13 {BRIDGE}"), (DISCONNECT, RETURNS)):
            with self.subTest(verb[0]):
                await self.still_in()
                await self.change(*verb)
                self.drop(HUB, STATEWIDE)
                self.assertTrue((await self.change("undo", "ada")).ok)
                self.assertEqual(self.sent, [dials])
                await self.round([])
                self.is_left({HUB})

    async def test_without_a_saved_drop_it_is_refused_once_the_hub_has_linked_out(self):
        for verb in (REMOVE, DISCONNECT):
            with self.subTest(verb[0]):
                await self.again()
                self.assertTrue((await self.change(*verb)).undo)
                self.dial(HUB, STATEWIDE)
                with self.assertRaisesRegex(VerbError, f"^Hub is linked out to {STATEWIDE}, so DMR Bridge can't join it until"):
                    await self.change("undo", "ada")
                self.assertEqual(self.sent, [])
                await self.stays_out()

    async def test_a_drop_that_a_round_saved_once_the_change_was_planned_is_saved_again_too(self):
        """The hub links out once the plan that is sent has been made."""
        for verb in (REMOVE, DISCONNECT):
            with self.subTest(verb[0]):
                await self.again()
                making = self.engine.bridge_watch.make

                async def make(change, send, making=making):
                    self.dial(HUB, STATEWIDE)
                    self.on_send = lambda command, local: "Error: try later"
                    await self.engine.bridge_watch.tick(self.now)
                    self.on_send = None
                    return await making(change, send)

                self.engine.bridge_watch.make = make
                self.assertTrue((await self.change(*verb)).ok)
                self.engine.bridge_watch.make = making
                self.is_left(())
                self.assertTrue((await self.change("undo", "ada")).ok)
                self.is_left((), OUT_FOR_STATEWIDE)

    async def test_of_a_remove_is_refused_while_the_bridge_has_another_link(self):
        """It wouldn't wait: the saved drop would be forgotten as soon as the hub is free."""
        await self.still_in()
        await self.change(*REMOVE)
        self.dial(BRIDGE, EVENT_2)
        with self.assertRaisesRegex(VerbError, f"^Hub is linked out to {STATEWIDE}, so DMR Bridge can't join it until"):
            await self.change("undo", "ada")
        self.is_left({EVENT_2})

    async def test_of_a_remove_beside_an_unfinished_move_leaves_it_in_the_old_hub(self):
        """Moved to Event 2, which then links out, with the link to the hub not dropped yet (#344)."""
        self.on_send = lambda command, local: "Error: try later" if command.endswith(LEAVES) else None
        self.assertFalse((await self.change("add", EVENT_2, BRIDGE)).ok)
        self.dial(EVENT_2, NET)
        self.on_send = lambda command, local: "Error: try later"
        await self.watch()
        self.assertEqual(self.out(), [(EVENT_2, EVENT_2, NET)])
        self.on_send = None
        self.assertTrue((await self.change("remove", EVENT_2, BRIDGE)).ok)
        with self.assertRaisesRegex(VerbError, f"^Event 2 is linked out to {NET}, so DMR Bridge can't join it until"):
            await self.change("undo", "ada")
        await self.round([])
        self.is_left({HUB})

    async def test_a_drop_that_cant_be_saved_again_is_told_and_its_undo_stands(self):
        await self.still_in()
        await self.change(*REMOVE)
        self.failing("bridge_dropped")
        with self.assertRaisesRegex(VerbError, "^it couldn't be saved that DMR Bridge is to go back to Hub, so nothing was sent"):
            await self.change("undo", "ada")
        self.mend()
        self.assertTrue((await self.change("undo", "ada")).ok)
        self.is_left((), OUT_FOR_STATEWIDE)

    async def test_disconnected_from_another_hub_too_it_goes_back_there_and_waits_for_its_own(self):
        await self.still_in()
        self.dial(BRIDGE, EVENT_2)
        self.assertTrue((await self.change(*DISCONNECT)).ok)
        self.assertTrue((await self.change("undo", "ada")).ok)
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 13 {EVENT_2}"])
        self.is_left({EVENT_2}, OUT_FOR_STATEWIDE)


class RightsAndOthersTests(StillInCase):
    async def test_an_operator_of_the_hub_and_the_bridge_may_remove_it_and_undo_that(self):
        await self.still_in()
        change = await self.engine.verbs.remove(HUB, BRIDGE)
        self.assertEqual(change.touches, {HUB, BRIDGE})
        await self.change(*REMOVE)
        self.assertEqual((await self.engine.verbs.undo("ada")).touches, {HUB, BRIDGE})

    async def test_any_other_node_is_removed_as_before(self):
        self.dial(PARTNER_HUB, HUB)
        self.dial(HUB, STATEWIDE)
        self.drop(BRIDGE, HUB)
        for node, name, sent in ((CANYON, "Canyon Point", f"{HUB} ilink 11 {CANYON}"),
                                 (PARTNER_HUB, "Valley Hub", f"{PARTNER_HUB} ilink 11 {HUB}"),  # it dialed the hub (#359)
                                 (STATEWIDE, STATEWIDE, f"{HUB} ilink 11 {STATEWIDE}")):
            with self.subTest(name):
                outcome = await self.change("remove", HUB, node)
                self.assertEqual((outcome.ok, outcome.message, self.sent), (True, f"Removed {name} from Hub", [sent]))
                await self.round([])


if __name__ == "__main__":
    unittest.main()
