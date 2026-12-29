"""Bridges (#344): a move whose old link wasn't dropped is finished by the watcher's rounds, and only that.

The new hub is linked before the old link is dropped, so the bridge is in both hubs when that drop fails or the dashboard
stops in between. Carried out as in test_bridge_change.py, with the bridge 1988 dialed into the hub; Event 2 links out to
nothing. ``later`` is a round once a drop that was sent has had its time to show.
"""

import asyncio
import unittest

from test_bridge_change import LEAVES, LEAVES_EVENT_2, OUT_FOR_STATEWIDE, RETURNS, ChangeCase, code
from test_bridge_schedule import ScheduleCase
from test_bridge_watch import BRIDGE, NET, BackupTests, bridge
from test_scheduled_links import EVENT_1, EVENT_2, EVENT_GUEST, HUB, STATEWIDE, at

from asl_rm.ami import AmiError
from asl_rm.bridge_watch import RETRY
from asl_rm.scheduled_links import BridgeDrop, BridgeMove, LateLink
from asl_rm.verbs import VerbError

HUB_LETS_GO = f"{HUB} ilink 11 {BRIDGE}"


class UnfinishedCase(ScheduleCase, ChangeCase):
    def moves(self):
        """The bridge's saved moves, as (the hub it leaves, the one it goes to)."""
        return [(move.hub, move.target) for move in self.store.bridge_moves(node=BRIDGE)]

    def drops_fail(self, how):
        """Every drop is ``refused``, taken with ``no effect``, or gets ``no answer``, until ``mend_drops``."""
        send = self.scripted.send
        fault = {"refused": lambda: "Error: try later", "no effect": lambda: "OK", "no answer": self.unanswered}[how]

        async def sends(command, local):
            if " ilink 11 " in command:
                self.sent.append(command.removeprefix("rpt cmd "))
                return fault()
            return await send(command, local)

        self.scripted.send = sends
        self.mend_drops = lambda: setattr(self.scripted, "send", send)

    @staticmethod
    def unanswered():
        raise AmiError("AMI connection dropped")

    async def later(self, sent, seconds=RETRY + 1):
        self.now += seconds
        await self.round(sent)

    async def moved_halfway(self, how="refused"):
        """The bridge was moved to Event 2, and is still in the hub too."""
        self.drops_fail(how)
        outcome = await self.change("add", EVENT_2, BRIDGE)
        self.mend_drops()
        self.assertEqual((outcome.ok, set(self.linked(BRIDGE))), (how == "no effect", {HUB, EVENT_2}))
        return outcome


class FailedDropTests(UnfinishedCase):
    async def test_later_rounds_take_it_out_of_the_old_hub(self):
        for how in ("refused", "no effect", "no answer"):
            for restart in (False, True):
                with self.subTest(how, restart=restart):
                    await self.again()
                    await self.moved_halfway(how)
                    if restart:
                        await self.restart()
                        await self.round([LEAVES])
                    else:
                        await self.round([])  # the move's own drop has its time to show first
                        await self.later([LEAVES])
                    await self.round([])
                    self.is_left({EVENT_2})
                    self.assertEqual(self.moves(), [])

    async def test_it_is_sent_again_for_as_long_as_the_old_link_shows(self):
        await self.moved_halfway()
        self.drops_fail("no effect")
        for _ in range(3):
            await self.later([LEAVES])
            await self.later([], 2)
        self.mend_drops()
        await self.later([LEAVES])
        self.is_left({EVENT_2})

    async def test_the_end_that_dialed_the_old_link_drops_it(self):
        self.drop(BRIDGE, HUB)
        self.dial(HUB, BRIDGE)
        await self.moved_halfway()
        await self.later([HUB_LETS_GO])
        self.is_left({EVENT_2})

    async def test_the_page_says_that_it_is_on_both_and_will_be_taken_out(self):
        outcome = await self.moved_halfway()
        self.assertEqual(outcome.error, "DMR Bridge could not drop Hub: try later. The new link is up, so it is now on both. "
                                        "DMR Bridge will be taken out of Hub.")
        self.drops_fail("refused")
        outcome = await self.change("undo", "ada")
        self.assertEqual(outcome.error, "DMR Bridge could not drop Event 2: try later. DMR Bridge is still in Hub too, and will "
                                        "be taken out of Event 2.")

    async def test_the_action_log_says_why_it_was_dropped_later(self):
        await self.moved_halfway()
        self.drops_fail("refused")
        await self.later([LEAVES])
        self.mend_drops()
        await self.later([LEAVES])
        self.assertEqual(self.entries(), [("bridge move finish", BRIDGE, HUB, result) for result in ("failed", "done")])
        why = "it was moved to Event 2 but was still in Hub too"
        self.assertEqual(self.details(), [f"{why}: try later", why])

    async def test_a_move_that_cant_be_saved_sends_nothing(self):
        self.failing("save_moves")
        with self.assertRaisesRegex(VerbError, "^it couldn't be saved that DMR Bridge is to leave Hub, so nothing was sent: "
                                               "disk full$"):
            await self.change("add", EVENT_2, BRIDGE)
        self.mend()
        self.assertEqual(self.sent, [])
        self.is_left({HUB})


class StopTests(UnfinishedCase):
    async def test_a_stop_at_any_step_after_the_dial_ends_in_the_new_hub(self):
        for after, carried_out in ((0, True), (1, False), (1, True)):
            for restart in (False, True):
                with self.subTest(after=after, carried_out=carried_out, restart=restart):
                    await self.again()
                    await self.canceled("add", EVENT_2, BRIDGE, after=after, carried_out=carried_out)
                    if restart:
                        await self.restart()
                    await self.watch()
                    await self.round([])
                    self.is_left({EVENT_2})
                    self.assertEqual(self.moves(), [])

    async def test_a_stop_before_the_dial_leaves_it_in_the_old_hub(self):
        await self.canceled("add", EVENT_2, BRIDGE)
        await self.restart()
        await self.round([])
        self.is_left({HUB})
        self.dial(BRIDGE, EVENT_2)  # by hand
        await self.later([])
        self.is_left({HUB, EVENT_2})

    async def test_a_new_link_that_isnt_up_yet_is_waited_for(self):
        await self.canceled("add", EVENT_2, BRIDGE)
        self.store.save_moves([BridgeMove(BRIDGE, HUB, EVENT_2)])
        self.dial(BRIDGE, EVENT_2, made=self.now, connecting=60)
        await self.restart()
        await self.round([])
        self.now += 61
        await self.round([LEAVES])
        self.is_left({EVENT_2})

    async def test_a_dial_that_fails_leaves_nothing_to_finish(self):
        for how in ("refused", "never up"):
            with self.subTest(how):
                self.dials_fail(how)
                self.assertFalse((await self.change("add", EVENT_2, BRIDGE)).ok)
                self.on_send = None
                self.assertEqual(self.moves(), [])
                self.is_left({HUB})

    async def test_a_dial_that_fails_leaves_an_earlier_move_to_be_finished(self):
        await self.moved_halfway()
        self.dials_fail("refused")
        self.assertFalse((await self.change("add", EVENT_1, BRIDGE)).ok)
        self.on_send = None
        await self.later([LEAVES])
        self.is_left({EVENT_2})


class UndoTests(UnfinishedCase):
    async def test_an_undo_that_is_cut_short_or_whose_drop_fails_ends_in_the_hub_it_goes_back_to(self):
        for how in ("refused", "no effect", "no answer", "canceled"):
            with self.subTest(how):
                await self.again()
                self.assertTrue((await self.change("add", EVENT_2, BRIDGE)).ok)
                if how == "canceled":
                    await self.canceled("undo", "ada", after=1)
                else:
                    self.drops_fail(how)
                    await self.change("undo", "ada")
                    self.mend_drops()
                self.assertEqual(set(self.linked(BRIDGE)), {HUB, EVENT_2})
                await self.later([LEAVES_EVENT_2])
                await self.round([])
                self.is_left({HUB})

    async def test_of_a_move_whose_drop_failed_it_stays_in_the_old_hub(self):
        for fails in (False, True):
            with self.subTest(fails=fails):
                await self.again()
                await self.moved_halfway()
                if fails:
                    self.drops_fail("refused")
                await self.change("undo", "ada")
                if fails:
                    self.mend_drops()
                await self.later([LEAVES_EVENT_2] if fails else [])
                await self.later([])
                self.is_left({HUB})


class LateLinkTests(UnfinishedCase):
    """A move's new link didn't come up in time, and the command that takes the dial back wasn't taken either (#350). The page
    said that nothing was dropped, so the bridge stays in the old hub, and the late link is the one to go."""

    def isnt_taken_back(self, how, hub):
        """A dial to ``hub`` is taken and doesn't show, and taking it back is ``refused`` or gets ``no answer``."""
        def answers(command, _local):
            if not command.endswith(f" {hub}"):
                return None
            return "OK" if code(command) != "11" else "Error: try later" if how == "refused" else self.unanswered()

        self.on_send = answers

    async def not_taken_back(self, how="refused", verb="add", args=(EVENT_2, BRIDGE), hub=EVENT_2):
        """A change whose dial to ``hub`` fails so."""
        self.isnt_taken_back(how, hub)
        outcome = await self.change(verb, *args)
        self.on_send = None
        self.assertFalse(outcome.ok or outcome.undo, outcome)
        return outcome

    async def ends_in(self, *hubs):
        for _ in range(3):
            await self.watch()
            self.now += RETRY + 1
        await self.watch()
        self.is_left(hubs)
        self.assertEqual((self.moves(), self.store.late_links()), ([], []))

    async def test_a_link_that_comes_up_after_all_is_dropped(self):
        for how in ("refused", "no answer"):
            for rounds in (0, 1, 5):  # that see nothing of it yet
                for restart in (False, True):
                    with self.subTest(how, rounds=rounds, restart=restart):
                        await self.again()
                        await self.not_taken_back(how)
                        for _ in range(rounds):
                            self.now += 2
                            await self.round([])
                        self.dial(BRIDGE, EVENT_2)
                        if restart:
                            await self.restart()
                        await self.ends_in(HUB)

    async def test_one_that_shows_as_connecting_is_dropped_however_long_that_takes(self):
        await self.not_taken_back()
        self.dial(BRIDGE, EVENT_2, made=self.now, connecting=600)
        self.drops_fail("refused")
        for _ in range(10):
            await self.later([LEAVES_EVENT_2])
        self.mend_drops()
        self.now = at("19:20")
        self.assertEqual(set(self.linked(BRIDGE)), {HUB, EVENT_2})
        await self.ends_in(HUB)

    async def test_the_action_log_says_why_it_was_dropped(self):
        await self.not_taken_back()
        self.dial(BRIDGE, EVENT_2)
        await self.later([LEAVES_EVENT_2])
        self.assertEqual(self.entries()[-1], ("bridge move finish", BRIDGE, EVENT_2, "done"))
        self.assertEqual(self.details()[-1], "its move to Event 2 was canceled, but it was linked there all the same")

    async def test_the_page_says_that_it_couldnt_be_canceled(self):
        for how, why in (("refused", "try later"), ("no answer", "AMI connection dropped")):
            with self.subTest(how):
                await self.again()
                outcome = await self.not_taken_back(how)
                self.assertEqual(outcome.error, "The link from DMR Bridge to Event 2 did not come up within 0 s. Canceling it failed: "
                                                f"{why}. Nothing was dropped. If it comes up after all, DMR Bridge will be taken out "
                                                "of Event 2.")

    async def test_a_link_made_by_hand_later_stays(self):
        await self.not_taken_back()
        await self.later([])
        self.dial(BRIDGE, EVENT_2)
        await self.ends_in(HUB, EVENT_2)

    async def test_one_made_by_hand_after_a_dial_that_was_taken_back_stays(self):
        self.dials_fail("never up")
        self.assertFalse((await self.change("add", EVENT_2, BRIDGE)).ok)
        self.on_send = None
        self.dial(BRIDGE, EVENT_2)
        await self.ends_in(HUB, EVENT_2)

    async def test_with_the_old_link_gone_the_late_one_is_all_there_is_and_stays(self):
        await self.not_taken_back()
        self.drop(BRIDGE, HUB)
        self.dial(BRIDGE, EVENT_2)
        await self.ends_in(EVENT_2)

    async def test_moved_there_again_it_stays_there(self):
        await self.not_taken_back()
        self.assertTrue((await self.change("add", EVENT_2, BRIDGE)).ok)
        await self.ends_in(EVENT_2)

    async def test_an_earlier_move_is_still_finished(self):
        self.drop(EVENT_1, EVENT_GUEST)
        await self.moved_halfway()
        await self.not_taken_back(args=(EVENT_1, BRIDGE), hub=EVENT_1)
        self.dial(BRIDGE, EVENT_1)
        await self.ends_in(EVENT_2)

    async def test_an_undo_whose_link_comes_up_late_leaves_it_where_it_was_moved(self):
        self.assertTrue((await self.change("add", EVENT_2, BRIDGE)).ok)
        await self.not_taken_back(verb="undo", args=("ada",), hub=HUB)
        self.dial(BRIDGE, HUB)
        await self.ends_in(EVENT_2)

    async def test_moved_while_it_was_out_it_goes_back_to_its_own_hub_alone(self):
        for late in ("while out", "once back"):
            for restart in (False, True):
                with self.subTest(late, restart=restart):
                    await self.again()
                    self.dial(HUB, STATEWIDE)
                    await self.round([LEAVES])
                    await self.not_taken_back()
                    if late == "while out":
                        self.dial(BRIDGE, EVENT_2)
                        await self.watch()
                    self.drop(HUB, STATEWIDE)
                    await self.watch()
                    if late == "once back":
                        self.dial(BRIDGE, EVENT_2)
                    if restart:
                        await self.restart()
                    await self.ends_in(HUB)

    async def test_a_late_link_to_a_hub_that_links_out_is_left_and_not_gone_back_to(self):
        """Event 1 is on its guest's net. The bridge is in its own hub, or out of it and to go back there."""
        for out in (False, True):
            with self.subTest(out=out):
                await self.again()
                if out:
                    self.dial(HUB, STATEWIDE)
                    await self.round([LEAVES])
                await self.not_taken_back(args=(EVENT_1, BRIDGE), hub=EVENT_1)
                self.dial(BRIDGE, EVENT_1)
                await self.round([f"{BRIDGE} ilink 11 {EVENT_1}"])
                self.is_left(() if out else {HUB}, OUT_FOR_STATEWIDE if out else ())
                self.drop(HUB, STATEWIDE)
                self.drop(EVENT_1, EVENT_GUEST)
                await self.ends_in(HUB)

    async def test_the_same_when_the_dashboard_restarts_as_it_leaves_that_hub(self):
        """No drop is saved for a hub that it isn't to come back to (#353)."""
        await self.not_taken_back(args=(EVENT_1, BRIDGE), hub=EVENT_1)
        self.dial(BRIDGE, EVENT_1)
        self.drop_shows_late(EVENT_1)
        await self.round([f"{BRIDGE} ilink 11 {EVENT_1}"])
        await self.restart()
        self.is_left({HUB, EVENT_1})
        self.drop(EVENT_1, EVENT_GUEST)
        await self.watch()
        self.drop(BRIDGE, EVENT_1)
        await self.ends_in(HUB)

    async def test_a_scheduled_start_whose_link_comes_up_late_leaves_it_in_its_hub(self):
        link = self.schedule(BRIDGE, EVENT_2)
        self.isnt_taken_back("refused", EVENT_2)
        await self.tick("19:45")
        self.assertRegex(self.result(link), "Nothing was dropped. If it comes up after all, DMR Bridge will be taken out of "
                                            "Event 2.$")
        self.on_send = None
        self.dial(BRIDGE, EVENT_2)
        await self.ends_in(HUB)

    async def test_what_a_scheduled_link_with_a_long_name_and_a_long_reason_says_isnt_cut_off(self):
        """In the list, and in the flag, which has the name in front (#354)."""
        name = "Second and fourth Sunday evening DMR net"
        why = "this node's gate doesn't take that command from the login it came with"
        link = self.schedule(BRIDGE, EVENT_2, name=name)
        self.on_send = lambda command, _local: None if not command.endswith(f" {EVENT_2}") else \
            "OK" if code(command) != "11" else f"Error: {why}"
        await self.tick("19:45")
        said = (f"failed: The link from DMR Bridge to Event 2 did not come up within 0 s. Canceling it failed: {why}. Nothing was "
                "dropped. If it comes up after all, DMR Bridge will be taken out of Event 2.")
        self.assertEqual((self.result(link), self.flags()[BRIDGE]), (said, f'Scheduled link "{name}": {said}'))

    async def test_moved_to_a_third_hub_or_linked_there_by_hand_the_late_link_goes_all_the_same(self):
        for how in ("moved", "by hand", "by hand while out"):
            for restart in (False, True):
                with self.subTest(how, restart=restart):
                    await self.again()
                    self.drop(EVENT_1, EVENT_GUEST)
                    if how == "by hand while out":
                        self.dial(HUB, STATEWIDE)
                        await self.round([LEAVES])
                    await self.not_taken_back()
                    self.now += 5
                    if how == "moved":
                        self.assertTrue((await self.change("add", EVENT_1, BRIDGE)).ok)
                    else:
                        self.drop(BRIDGE, HUB)
                        self.drop(HUB, STATEWIDE)
                        self.dial(BRIDGE, EVENT_1)
                    if restart:
                        await self.restart()
                    self.dial(BRIDGE, EVENT_2)
                    await self.ends_in(EVENT_1)

    async def test_disconnected_since_it_stays_out(self):
        for out in (False, True):
            with self.subTest(out=out):
                await self.again()
                if out:
                    self.dial(HUB, STATEWIDE)
                    await self.round([LEAVES])
                await self.not_taken_back()
                self.assertTrue((await self.change("disconnect", BRIDGE)).ok)
                self.dial(BRIDGE, EVENT_2)
                await self.ends_in()

    async def test_seen_and_then_gone_a_link_made_by_hand_stays(self):
        await self.not_taken_back()
        self.dial(BRIDGE, EVENT_2)
        await self.round([])
        self.drop(BRIDGE, EVENT_2)
        await self.round([])
        self.dial(BRIDGE, EVENT_2)
        await self.ends_in(HUB, EVENT_2)

    async def test_an_undos_first_link_that_couldnt_be_canceled_is_the_one_that_is_named(self):
        """The bridge was in two hubs and was moved to a third. Its Undo links it to the first again, but not to the other."""
        self.drop(EVENT_1, EVENT_GUEST)
        self.dial(BRIDGE, EVENT_1)
        self.assertTrue((await self.change("add", EVENT_2, BRIDGE)).ok)
        first, other = [command.split()[-1] for command in self.sent if " ilink 11 " in command]
        self.on_send = lambda command, _local: (
            "Error: try later" if command.endswith(f" ilink 11 {first}") else
            "Error: no route" if command.endswith(f" ilink 13 {other}") else None)
        outcome = await self.change("undo", "ada")
        self.on_send = None
        name = self.engine.verbs.name
        self.assertEqual(outcome.error, f"DMR Bridge refused the link: no route. Nothing was dropped. Canceling the link from DMR "
                                        f"Bridge to {name(first)} failed: try later. If it is still up, DMR Bridge will be taken "
                                        f"out of {name(first)}.")
        await self.ends_in(EVENT_2)

    async def test_nothing_is_promised_of_a_bridge_that_is_in_no_hub(self):
        """The Undo of a Disconnect fails, so it is to stay out; the link that comes up late is then the only one."""
        self.assertTrue((await self.change("disconnect", BRIDGE)).ok)
        outcome = await self.not_taken_back(verb="undo", args=("ada",), hub=HUB)
        self.assertEqual(outcome.error, "The link from DMR Bridge to Hub did not come up within 0 s. Canceling it failed: try "
                                        "later. Nothing was dropped. It may still come up, so check its links.")
        self.assertEqual(self.store.late_links(), [])

    async def test_disconnected_and_not_taken_back_there_again_it_stays_out_as_the_page_says(self):
        """Also when the first dial's time to show has run out by then: the second has its own (#354)."""
        for how in ("refused", "no answer"):
            for seconds in (5, RETRY - 5, RETRY + 5):
                with self.subTest(how, seconds=seconds):
                    await self.again()
                    await self.not_taken_back()
                    self.assertTrue((await self.change("disconnect", BRIDGE)).ok)
                    self.now += RETRY - 10
                    outcome = await self.not_taken_back(how)
                    self.assertRegex(outcome.error, "If it comes up after all, DMR Bridge will be taken out of Event 2.$")
                    self.now += seconds
                    if seconds > RETRY:
                        await self.round([])
                    self.dial(BRIDGE, EVENT_2)
                    await self.ends_in(*([EVENT_2] if seconds > RETRY else []))  # by hand, so long after it

    async def test_in_no_hub_by_hand_and_not_taken_back_there_again_the_late_link_stays(self):
        await self.not_taken_back()
        self.drop(BRIDGE, HUB)
        outcome = await self.not_taken_back()
        self.assertRegex(outcome.error, "Nothing was dropped. It may still come up, so check its links.$")
        self.dial(BRIDGE, EVENT_2)
        await self.ends_in(EVENT_2)

    async def test_a_stop_while_it_is_moved_there_again_leaves_it_in_a_hub(self):
        for after, carried_out in ((0, False), (0, True), (1, False), (1, True)):
            with self.subTest(after=after, carried_out=carried_out):
                await self.again()
                await self.not_taken_back()
                await self.canceled("add", EVENT_2, BRIDGE, after=after, carried_out=carried_out)
                await self.restart()
                await self.ends_in(HUB if (after, carried_out) == (0, False) else EVENT_2)

    async def test_refused_there_the_second_time_the_first_dial_may_still_come_up(self):
        await self.not_taken_back()
        self.dials_fail("refused")
        self.assertFalse((await self.change("add", EVENT_2, BRIDGE)).ok)
        self.on_send = None
        self.dial(BRIDGE, EVENT_2)
        await self.ends_in(HUB)

    async def test_moved_on_while_it_was_out_and_the_late_link_was_there_it_still_goes_back_to_its_own_hub(self):
        """By the Undo of that move, or at the end of its scheduled link."""
        for how in ("undo", "scheduled"):
            with self.subTest(how):
                await self.again()
                self.drop(EVENT_1, EVENT_GUEST)
                self.dial(HUB, STATEWIDE)
                await self.round([LEAVES])
                await self.not_taken_back()
                self.dial(BRIDGE, EVENT_2)
                await self.round([])
                if how == "undo":
                    self.assertTrue((await self.change("add", EVENT_1, BRIDGE)).ok)
                    self.assertTrue((await self.change("undo", "ada")).ok)
                    self.is_left((), OUT_FOR_STATEWIDE)
                    self.drop(HUB, STATEWIDE)
                else:
                    self.schedule(BRIDGE, EVENT_1)
                    await self.tick("19:45")
                    self.is_left({EVENT_1})
                    self.drop(HUB, STATEWIDE)
                    await self.tick("21:00")
                await self.ends_in(HUB)

    async def test_canceled_for_good_the_second_time_a_link_made_by_hand_stays(self):
        await self.not_taken_back()
        self.dials_fail("never up")
        self.assertFalse((await self.change("add", EVENT_2, BRIDGE)).ok)
        self.on_send = None
        self.dial(BRIDGE, EVENT_2)
        await self.ends_in(HUB, EVENT_2)

    async def test_disconnected_and_linked_again_it_isnt_to_stay_out_any_more(self):
        await self.not_taken_back()
        self.assertTrue((await self.change("disconnect", BRIDGE)).ok)
        self.assertTrue((await self.change("undo", "ada")).ok)
        self.drop(BRIDGE, HUB)
        self.dial(BRIDGE, EVENT_2)
        await self.ends_in(EVENT_2)

    async def test_the_undo_of_what_was_done_while_the_late_link_was_there_doesnt_make_it_again(self):
        self.drop(EVENT_1, EVENT_GUEST)
        await self.not_taken_back()
        self.dial(BRIDGE, EVENT_2)
        self.now += RETRY + 1
        self.assertTrue((await self.change("add", EVENT_1, BRIDGE)).ok)
        self.assertTrue((await self.change("undo", "ada")).ok)
        await self.ends_in(HUB)


class ByHandTests(UnfinishedCase):
    """What the dashboard didn't do, and what someone did since, stands."""

    async def in_both(self, *others):
        for hub in others:
            self.dial(BRIDGE, hub)
        for _ in range(3):
            await self.later([])
        self.is_left({HUB, EVENT_2})

    async def test_a_second_link_stays(self):
        await self.in_both(EVENT_2)

    async def test_also_after_a_move_that_was_finished_at_once_or_later_or_undone(self):
        await self.change("add", EVENT_2, BRIDGE)
        await self.in_both(HUB)
        await self.again()
        await self.moved_halfway()
        await self.later([LEAVES])
        await self.round([])
        await self.in_both(HUB)
        await self.again()
        await self.change("add", EVENT_2, BRIDGE)
        await self.change("undo", "ada")
        await self.in_both(EVENT_2)

    async def test_disconnected_or_removed_it_isnt_moved_any_more(self):
        for verb, args in (("disconnect", (BRIDGE,)), ("remove", (EVENT_2, BRIDGE))):
            with self.subTest(verb):
                await self.again()
                await self.moved_halfway()
                self.assertTrue((await self.change(verb, *args)).ok)
                await self.round([])
                self.assertEqual(self.moves(), [])
                self.dial(BRIDGE, EVENT_2)
                await self.in_both(*({HUB} - set(self.linked(BRIDGE))))

    async def test_removed_from_the_new_hub_while_that_link_still_shows_it_stays_in_the_old_one(self):
        await self.moved_halfway()
        self.now += RETRY + 1
        self.drops_fail("no effect")  # taken, but its link shows for another round
        self.assertTrue((await self.change("remove", EVENT_2, BRIDGE)).ok)
        self.mend_drops()
        await self.round([])
        self.drop(BRIDGE, EVENT_2)
        await self.round([])
        self.is_left({HUB})
        self.assertEqual(self.moves(), [])

    async def test_no_round_finishes_it_while_something_else_is_done_with_the_bridge(self):
        """Removed from the new hub, it would be in none if a round took it out of the old one meanwhile."""
        await self.moved_halfway()
        self.now += RETRY + 1
        send, before, rounds = self.scripted.send, [], []

        async def sends(command, local):
            if command.endswith(f"{EVENT_2} ilink 11 {BRIDGE}"):
                self.scripted.send = send
                rounds.append(asyncio.create_task(self.engine.bridge_watch.tick(self.now)))
                for _ in range(200):
                    await asyncio.sleep(0)
                before.append(list(self.sent))
            return await send(command, local)

        self.scripted.send = sends
        self.assertTrue((await self.change("remove", EVENT_2, BRIDGE)).ok)
        await asyncio.gather(*rounds)
        self.assertEqual((before, self.sent), ([[]], [f"{EVENT_2} ilink 11 {BRIDGE}"]))
        await self.round([])
        self.is_left({HUB})


class ToldToGoTests(UnfinishedCase):
    """A link that was told to go isn't counted on: a change that would leave the bridge there waits until it is seen gone,
    was refused, or has had its time and is there still."""

    def goes_after(self, reads):
        """The drop of the old link is taken, and the link shows for as many more reads of the bridge."""
        read, send = self.scripted.read, self.scripted.send
        self.engine.bridge_watch.settle_seconds = 60  # never reached: the reads come first
        left = None

        async def sends(command, local):
            nonlocal left
            if command.endswith(LEAVES):
                self.sent.append(LEAVES)
                left = reads
                return "OK"
            return await send(command, local)

        async def reading(node):
            nonlocal left
            if left is not None and node == BRIDGE:
                left -= 1
                if left < 0:
                    self.drop(BRIDGE, HUB)
                    left = None
            return await read(node)

        self.scripted.send, self.scripted.read = sends, reading

    def meanwhile(self, change, how):
        """``change`` starts while the drop of the old link is unanswered, which then is ``taken``, has its answer ``lost``, or
        is ``refused``. What came of the change is in ``came_of_it`` once a round has sent that drop."""
        send = self.scripted.send

        async def sends(command, local):
            if not command.endswith(LEAVES):
                return await send(command, local)
            self.scripted.send = send
            running = asyncio.create_task(self.tried(change))
            for _ in range(200):
                await asyncio.sleep(0)
            self.came_of_it = running
            if how == "refused":
                return "Error: try later"
            await send(command, local)
            return "OK" if how == "taken" else self.unanswered()

        self.scripted.send = sends

    async def tried(self, change):
        """The outcome of a verb, or why it was refused."""
        try:
            return await self.change(*change)
        except VerbError as exc:
            return str(exc)

    async def ends_in(self, *hubs):
        for _ in range(3):
            await self.watch()
            self.now += RETRY + 1
        self.is_left(hubs)

    async def test_an_undo_as_a_round_takes_it_out_of_the_old_hub_brings_it_back_there(self):
        for how in ("taken", "lost", "refused"):
            with self.subTest(how):
                await self.again()
                await self.moved_halfway()
                self.meanwhile(("undo", "ada"), how)
                self.now += RETRY + 1
                await self.engine.bridge_watch.tick(self.now)
                self.assertTrue((await self.came_of_it).ok)
                await self.ends_in(HUB)

    async def test_an_undo_while_the_old_link_still_shows_brings_it_back_too(self):
        for reads in range(12):
            with self.subTest(reads=reads):
                await self.again()
                await self.moved_halfway()
                self.goes_after(reads)
                await self.later([LEAVES])
                self.assertTrue((await self.change("undo", "ada")).ok)
                await self.ends_in(HUB)

    async def test_nor_does_an_undo_count_on_a_link_that_the_move_itself_told_to_go(self):
        for reads in range(3, 12):  # with fewer, no change has begun since
            for answer in ("taken", "lost"):
                with self.subTest(reads=reads, answer=answer):
                    await self.again()
                    self.goes_after(reads)
                    if answer == "lost":
                        send = self.scripted.send

                        async def sends(command, local, send=send):
                            reply = await send(command, local)
                            return self.unanswered() if command.endswith(LEAVES) else reply

                        self.scripted.send = sends
                    self.assertEqual((await self.change("add", EVENT_2, BRIDGE)).ok, answer == "taken")
                    self.assertTrue((await self.change("undo", "ada")).ok)
                    await self.ends_in(HUB)

    async def test_removed_from_the_new_hub_just_then_it_is_left_there(self):
        for how, left_in in (("taken", EVENT_2), ("lost", EVENT_2), ("refused", HUB)):
            with self.subTest(how):
                await self.again()
                await self.moved_halfway()
                self.meanwhile(("remove", EVENT_2, BRIDGE), how)
                self.now += RETRY + 1
                await self.engine.bridge_watch.tick(self.now)
                said = await self.came_of_it
                if left_in == EVENT_2:
                    self.assertEqual(said, "DMR Bridge has just been taken out of Hub, so Event 2 is the only hub it is in. It was "
                                           "left there; remove it again if it is to be in no hub")
                await self.ends_in(left_in)
        self.assertTrue((await self.change("remove", HUB, BRIDGE)).ok)  # asked for, with nothing on its way
        await self.ends_in()

    async def test_added_to_the_old_hub_just_then_it_is_linked_anew(self):
        for reads in range(8):
            with self.subTest(reads=reads):
                await self.again()
                await self.moved_halfway()
                self.goes_after(reads)
                await self.later([LEAVES])
                self.assertTrue((await self.change("add", HUB, BRIDGE)).ok)
                await self.ends_in(HUB)

    async def test_a_scheduled_link_that_ends_just_then_takes_it_home(self):
        for reads in range(0, 24, 3):
            with self.subTest(reads=reads):
                await self.again()
                self.schedule(BRIDGE, EVENT_2)
                self.drops_fail("refused")
                await self.tick("19:45")
                self.mend_drops()
                self.now = at("20:59:59")
                self.goes_after(reads)
                await self.round([LEAVES])
                await self.tick("21:00")
                await self.tick("21:01")
                await self.ends_in(HUB)

    async def test_an_old_link_that_never_goes_holds_nothing_up_for_good(self):
        for verb, *args in (("undo", "ada"), ("remove", EVENT_2, BRIDGE)):
            with self.subTest(verb):
                await self.again()
                await self.moved_halfway()
                self.drops_fail("no effect")
                await self.later([LEAVES])
                self.mend_drops()
                self.assertTrue((await self.change(verb, *args)).ok)
                self.assertEqual(self.sent[-1].split()[1:3], ["ilink", "11"])
                await self.ends_in(HUB)

    async def test_the_undo_of_a_move_whose_old_link_never_went_leaves_it_in_the_old_hub(self):
        """The move said that it worked, and the bridge is in both all the same."""
        await self.moved_halfway("no effect")
        self.assertTrue((await self.change("undo", "ada")).ok)
        self.assertEqual(self.sent, [LEAVES_EVENT_2])
        await self.ends_in(HUB)

    async def test_a_round_that_reads_neither_end_hasnt_seen_it_go(self):
        self.goes_after(8)
        self.assertTrue((await self.change("add", EVENT_2, BRIDGE)).ok)
        self.silence(BRIDGE, HUB)
        await self.round([])
        self.silence()
        self.assertTrue((await self.change("undo", "ada")).ok)
        await self.ends_in(HUB)

    async def out_and_restarted(self, reads, free=True, clock="19:00"):
        """A round takes the bridge out of the hub, and the dashboard restarts while that link still shows (#353). It goes
        after so many reads of the bridge. The hub is ``free`` by then, or links out still."""
        await self.again()
        self.now = at(clock)
        self.dial(HUB, STATEWIDE)
        self.goes_after(reads)
        await self.round([LEAVES])
        await self.restart()
        self.engine.bridge_watch.settle_seconds = 60
        if free:
            self.drop(HUB, STATEWIDE)

    async def test_after_a_restart_nor_does_a_move_count_on_a_link_that_a_round_told_to_go(self):
        for reads in range(12):
            with self.subTest(reads=reads):
                await self.out_and_restarted(reads)
                self.assertTrue((await self.change("add", EVENT_2, BRIDGE)).ok)
                await self.round([])
                self.is_left({EVENT_2})
                self.assertTrue((await self.change("undo", "ada")).ok)
                await self.ends_in(HUB)

    async def test_the_same_while_that_hub_still_links_out(self):
        for reads in range(1, 12, 2):
            with self.subTest(reads=reads):
                await self.out_and_restarted(reads, free=False)
                self.assertTrue((await self.change("add", EVENT_2, BRIDGE)).ok)
                await self.round([])
                self.is_left({EVENT_2})
                self.drop(HUB, STATEWIDE)
                await self.ends_in(EVENT_2)

    async def test_after_a_restart_added_to_that_hub_it_is_on_its_way_back(self):
        for reads in range(4):
            with self.subTest(reads=reads):
                await self.out_and_restarted(reads)
                self.assertEqual(await self.tried(("add", HUB, BRIDGE)), "DMR Bridge is on its way back to Hub")
                await self.ends_in(HUB)

    async def test_after_a_restart_its_scheduled_link_starts_and_ends_as_from_its_hub(self):
        for reads in range(0, 16, 3):
            with self.subTest(reads=reads):
                await self.out_and_restarted(reads, clock="19:44:59")
                self.schedule(BRIDGE, EVENT_2)
                await self.tick("19:45")
                await self.round([])
                self.is_left({EVENT_2})
                await self.tick("21:00")
                await self.tick("21:01")
                await self.ends_in(HUB)

    async def test_the_clock_that_a_change_waits_by_is_that_of_the_rounds(self):
        """The time that a drop has to show is over: the change goes at once."""
        await self.moved_halfway()
        self.drops_fail("no effect")
        await self.later([LEAVES])
        self.mend_drops()
        self.engine.bridge_watch.settle_seconds = 60
        self.now += RETRY
        self.assertTrue((await self.change("undo", "ada")).ok)
        await self.ends_in(HUB)


class SilentHubTests(UnfinishedCase):
    """A move is over as soon as what can be read shows it, so what is linked by hand later isn't part of it (#344)."""

    async def by_hand(self, restart, *dials):
        """Linked in the way of someone at the console while a hub is silent, which then answers."""
        for dial in dials:
            self.dial(*dial)
        if restart:
            await self.restart()
        self.silence()
        for _ in range(3):
            await self.later([])
        self.is_left({HUB, EVENT_2})

    async def test_the_old_hub_silent_since_a_move_that_worked(self):
        for restart in (False, True):
            with self.subTest(restart=restart):
                await self.again()
                self.assertTrue((await self.change("add", EVENT_2, BRIDGE)).ok)
                self.silence(HUB)
                await self.round([])
                await self.by_hand(restart, (BRIDGE, HUB))

    async def test_the_new_hub_silent_as_it_is_disconnected_or_removed(self):
        for verb, args, again in (("disconnect", (BRIDGE,), [(BRIDGE, EVENT_2), (BRIDGE, HUB)]),
                                  ("remove", (HUB, BRIDGE), [(BRIDGE, HUB)])):
            for restart in (False, True):
                with self.subTest(verb, restart=restart):
                    await self.again()
                    await self.moved_halfway()
                    self.now += RETRY + 1
                    self.silence(EVENT_2)
                    self.assertTrue((await self.change(verb, *args)).ok)
                    await self.by_hand(restart, *again)  # before any round has looked

    async def test_the_new_hub_silent_as_its_link_is_dropped_on_the_network(self):
        await self.moved_halfway()
        self.silence(EVENT_2)
        self.drop(BRIDGE, EVENT_2)
        await self.round([])
        await self.by_hand(False, (BRIDGE, EVENT_2))

    async def test_an_old_hub_that_dialed_it_may_be_redialing_unseen(self):
        """So the move isn't over while that hub is silent; a link that the bridge dials there meanwhile is someone's."""
        for by_hand in (False, True):
            for restart in (False, True):
                with self.subTest(by_hand=by_hand, restart=restart):
                    await self.again()
                    self.drop(BRIDGE, HUB)
                    self.dial(HUB, BRIDGE)
                    await self.moved_halfway()
                    self.silence(HUB)
                    self.drop(BRIDGE, HUB)
                    await self.later([])
                    if by_hand:
                        await self.by_hand(restart, (BRIDGE, HUB))
                        continue
                    self.dial(HUB, BRIDGE)
                    if restart:
                        await self.restart()
                    self.silence()
                    await self.later([HUB_LETS_GO])
                    self.is_left({EVENT_2})

    async def test_nor_is_it_over_while_the_hub_it_goes_back_to_may_be(self):
        """The Undo of a half-done move out of a hub that dialed the bridge, with a drop that fails as well."""
        self.drop(BRIDGE, HUB)
        self.dial(HUB, BRIDGE)
        await self.moved_halfway()
        self.drops_fail("refused")
        await self.change("undo", "ada")
        self.mend_drops()
        self.silence(HUB)
        self.drop(BRIDGE, HUB)
        await self.later([])
        self.dial(HUB, BRIDGE)
        self.silence()
        await self.later([LEAVES_EVENT_2])
        self.is_left({HUB})


class ChangedMeanwhileTests(UnfinishedCase):
    """What is done with the bridge while a move of it is unfinished drops the old link too, and its Undo or the end of its
    scheduled link brings the bridge back to one hub: the one that the unfinished move was to."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.drop(EVENT_1, EVENT_GUEST)  # so that Event 1 is a hub to go to like any other

    async def ends_in(self, *hubs):
        for _ in range(3):
            await self.later([])
        self.is_left(hubs)
        self.assertEqual(self.moves(), [])

    async def test_moved_to_a_third_hub_and_undone(self):
        await self.moved_halfway()
        self.assertTrue((await self.change("add", EVENT_1, BRIDGE)).ok)
        self.is_left({EVENT_1})
        self.assertTrue((await self.change("undo", "ada")).ok)
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 13 {EVENT_2}", f"{BRIDGE} ilink 11 {EVENT_1}"])
        await self.ends_in(EVENT_2)

    async def test_undone_while_neither_old_link_could_be_dropped(self):
        for how in ("refused", "no effect", "no answer"):
            with self.subTest(how):
                await self.again()
                await self.moved_halfway()
                self.drops_fail(how)
                await self.change("add", EVENT_1, BRIDGE)
                self.mend_drops()
                self.assertEqual(set(self.linked(BRIDGE)), {HUB, EVENT_1, EVENT_2})
                self.assertTrue((await self.change("undo", "ada")).ok)
                await self.ends_in(EVENT_2)

    async def test_disconnected_or_removed_from_the_new_hub_and_undone(self):
        for verb, args in (("disconnect", (BRIDGE,)), ("remove", (EVENT_2, BRIDGE))):
            with self.subTest(verb):
                await self.again()
                await self.moved_halfway()
                self.assertTrue((await self.change(verb, *args)).ok)
                self.assertTrue((await self.change("undo", "ada")).ok)
                await self.ends_in(EVENT_2)

    async def test_removed_from_the_old_hub_there_is_nothing_to_undo(self):
        """That is what the move was to do."""
        await self.moved_halfway()
        outcome = await self.change("remove", HUB, BRIDGE)
        self.assertEqual((outcome.ok, outcome.undo), (True, False))
        await self.ends_in(EVENT_2)

    async def test_a_scheduled_link_of_its_own_takes_it_back_there(self):
        for how in ("", "refused", "no effect"):  # how the drops fail for as long as the window is open
            for restart in (False, True):
                with self.subTest(how, restart=restart):
                    await self.again()
                    await self.moved_halfway()
                    self.schedule(BRIDGE, EVENT_1)
                    if how:
                        self.drops_fail(how)
                    await self.tick("19:45")
                    self.assertEqual(set(self.linked(BRIDGE)), {HUB, EVENT_1, EVENT_2} if how else {EVENT_1})
                    if restart:
                        await self.restart()
                    if how:
                        self.mend_drops()
                    await self.tick("21:00")
                    await self.tick("21:01")
                    await self.ends_in(EVENT_2)

    async def test_a_second_link_made_by_hand_is_put_back(self):
        for schedule in (False, True):
            with self.subTest(schedule=schedule):
                await self.again()
                self.dial(BRIDGE, EVENT_2)
                if schedule:
                    self.schedule(BRIDGE, EVENT_1)
                    await self.tick("19:45")
                    self.is_left({EVENT_1})
                    await self.tick("21:00")
                else:
                    await self.change("add", EVENT_1, BRIDGE)
                    await self.change("undo", "ada")
                await self.ends_in(HUB, EVENT_2)

    async def test_with_the_new_link_gone_it_goes_back_to_the_old_hub(self):
        await self.moved_halfway()
        self.drop(BRIDGE, EVENT_2)
        self.assertTrue((await self.change("add", EVENT_1, BRIDGE)).ok)
        self.assertTrue((await self.change("undo", "ada")).ok)
        await self.ends_in(HUB)

    async def test_the_same_move_made_again_is_finished_too(self):
        await self.moved_halfway()
        self.drop(BRIDGE, EVENT_2)
        await self.moved_halfway()
        await self.later([LEAVES])
        await self.ends_in(EVENT_2)

    async def test_when_the_hub_it_would_go_back_to_doesnt_take_it_it_stays_where_it_is(self):
        await self.moved_halfway()
        await self.change("add", EVENT_1, BRIDGE)
        self.dials_fail("never up")
        self.assertFalse((await self.change("undo", "ada")).ok)
        self.on_send = None
        await self.ends_in(EVENT_1)
        await self.again()
        await self.moved_halfway()
        await self.change("add", EVENT_1, BRIDGE)
        self.dial(EVENT_2, NET)
        with self.assertRaisesRegex(VerbError, "is linked out to"):
            await self.change("undo", "ada")
        await self.ends_in(EVENT_1)

    async def test_a_stop_before_the_next_change_has_dialed_leaves_the_move_to_be_finished(self):
        for restart in (False, True):
            with self.subTest(restart=restart):
                await self.again()
                await self.moved_halfway()
                await self.canceled("add", EVENT_1, BRIDGE)
                if restart:
                    await self.restart()
                await self.later([LEAVES])
                await self.ends_in(EVENT_2)


class OtherRulesTests(UnfinishedCase):
    async def test_a_node_that_cant_be_read_leaves_it_for_a_later_round(self):
        for node in (BRIDGE, HUB, EVENT_2):
            with self.subTest(node):
                await self.again()
                await self.moved_halfway()
                self.silence(node)
                await self.later([])
                self.silence()
                await self.round([LEAVES])
                self.is_left({EVENT_2})

    async def test_a_new_hub_that_links_out_is_left_and_it_stays_in_the_old_one(self):
        await self.moved_halfway()
        self.dial(EVENT_2, NET)
        await self.later([LEAVES_EVENT_2])
        await self.later([])
        self.drop(EVENT_2, NET)
        await self.round([])
        await self.later([])
        self.is_left({HUB})
        self.assertEqual(self.moves(), [])

    async def test_a_new_hub_it_has_been_told_to_leave_is_no_place_to_stay(self):
        """The link out has ended while the bridge's own link there still shows: it may be gone the next moment."""
        await self.moved_halfway()
        self.now += RETRY + 1
        self.dial(EVENT_2, NET)
        self.drops_fail("no effect")
        await self.round([LEAVES_EVENT_2])
        self.mend_drops()
        self.drop(EVENT_2, NET)
        await self.round([])
        self.drop(BRIDGE, EVENT_2)
        await self.round([])
        self.is_left({HUB})

    async def test_an_old_hub_that_links_out_is_left_at_once_and_it_stays_in_the_new_one(self):
        await self.moved_halfway()
        self.dial(HUB, STATEWIDE)
        await self.round([LEAVES])
        await self.round([])
        self.is_left({EVENT_2})
        self.assertEqual(self.engine.bridge_watch.out, {})
        self.drop(HUB, STATEWIDE)
        await self.later([])
        self.is_left({EVENT_2})

    async def test_after_a_restart_as_it_leaves_one_of_the_two_it_ends_in_the_other(self):
        """That hub links out no more, and the dropped link still shows in the first rounds (#353)."""
        for leaves, stays in ((HUB, EVENT_2), (EVENT_2, HUB)):
            with self.subTest(leaves=leaves):
                await self.again()
                await self.moved_halfway()
                self.dial(leaves, STATEWIDE)
                self.drop_shows_late(leaves)
                await self.round([f"{BRIDGE} ilink 11 {leaves}"])
                await self.restart()
                self.drop(leaves, STATEWIDE)
                await self.round([])
                self.drop(BRIDGE, leaves)
                await self.round([])
                await self.later([])
                self.is_left({stays})

    async def test_a_move_to_a_hub_that_is_no_longer_on_the_site_holds_up_nothing(self):
        self.store.save_moves([BridgeMove(BRIDGE, HUB, "1974")])
        self.dial(HUB, STATEWIDE)
        await self.round([LEAVES])
        self.drop(HUB, STATEWIDE)
        await self.round([RETURNS])
        await self.round([])
        self.is_left({HUB})

    async def test_a_move_made_while_it_was_out_has_nothing_to_finish(self):
        self.dial(HUB, STATEWIDE)
        await self.round([LEAVES])
        self.assertTrue((await self.change("add", EVENT_2, BRIDGE)).ok)
        self.assertEqual(self.moves(), [])
        self.assertTrue((await self.change("undo", "ada")).ok)
        self.assertEqual((self.moves(), self.out()), ([], OUT_FOR_STATEWIDE))
        self.drop(HUB, STATEWIDE)
        await self.round([RETURNS])


class ScheduledTests(UnfinishedCase):
    async def test_a_start_whose_drop_fails_or_that_is_cut_short_is_finished_and_the_end_takes_it_home(self):
        for how in ("refused", "no effect", "canceled"):
            with self.subTest(how):
                await self.again()
                self.schedule(BRIDGE, EVENT_2)
                if how == "canceled":
                    self.scripted.stop_after(1, error=asyncio.CancelledError)
                    with self.assertRaises(BaseException):
                        await self.tick("19:45")
                    await self.restart()
                else:
                    self.drops_fail(how)
                    await self.tick("19:45")
                    self.mend_drops()
                self.assertEqual(set(self.linked(BRIDGE)), {HUB, EVENT_2})
                await self.watch("19:46")
                self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([LEAVES], {EVENT_2}))
                await self.tick("19:46:10")
                self.assertEqual(self.sent, [])
                await self.watch("19:47")
                await self.tick("21:00")
                self.assertEqual(self.sent, [LEAVES_EVENT_2, RETURNS])
                await self.watch("21:01")
                self.is_left({HUB})
                self.assertEqual(self.moves(), [])

    async def test_a_start_whose_drop_fails_says_once_that_it_is_tried_again(self):
        link = self.schedule(BRIDGE, EVENT_2)
        self.drops_fail("refused")
        await self.tick("19:45")
        self.assertEqual(self.result(link), "failed: DMR Bridge could not drop Hub: try later. The new link is up, so it is now "
                                            "on both. DMR Bridge will be taken out of Hub")

    async def test_a_start_whose_drop_has_no_effect_says_that_too(self):
        """Nothing of the change failed, so only the scheduled link has it to say."""
        link = self.schedule(BRIDGE, EVENT_2)
        self.drops_fail("no effect")
        await self.tick("19:45")
        self.assertEqual(self.result(link), "failed: DMR Bridge is linked to Event 2, but still to Hub too. Dropping that is "
                                            "tried again until it works")

    async def test_an_end_whose_drop_fails_ends_in_its_own_hub(self):
        self.schedule(BRIDGE, EVENT_2)
        await self.tick("19:45")
        self.drops_fail("refused")
        await self.tick("21:00")
        await self.watch("21:01")
        self.is_left({EVENT_2})
        self.mend_drops()
        await self.tick("21:02")
        await self.watch("21:03")
        self.is_left({HUB})


class StoreTests(BackupTests):
    def site_nodes(self):
        return [*super().site_nodes(), bridge()]

    async def test_a_move_outlives_a_restore_from_before_there_were_any(self):
        self.store._db.execute("DROP TABLE bridge_moves")
        blob = await self.backup()
        self.store._init()
        self.dial(BRIDGE, HUB)
        self.dial(BRIDGE, EVENT_2)
        self.store.save_moves([BridgeMove(BRIDGE, HUB, EVENT_2)])
        await self.restore(blob)
        await self.engine.bridge_watch.tick(self.now)
        self.assertEqual(set(self.linked(BRIDGE)), {EVENT_2})

    async def test_so_does_what_an_undo_told_to_go(self):
        blob = await self.backup()
        self.store.bridge_dropped(BridgeDrop(BRIDGE, HUB, "Transceive", True, HUB, STATEWIDE, self.now),
                                  {(BRIDGE, EVENT_2): self.now})
        late = LateLink(BRIDGE, EVENT_1, False, self.now)  # and what a canceled dial may still bring (#350)
        self.store.save_late([late])
        await self.restore(blob)
        self.assertEqual(self.store.late_links(), [late])
        self.assertEqual(self.store.told_to_go(), {(BRIDGE, EVENT_2): self.now})
        self.store.bridge_back(BRIDGE, HUB)
        self.assertEqual(self.store.told_to_go(), {})


if __name__ == "__main__":
    unittest.main()
