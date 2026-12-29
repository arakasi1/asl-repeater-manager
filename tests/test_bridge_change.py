"""Bridges (#332): the steps around a change to links, when one of them fails or is cut short.

A change goes to the bridge watch in one call (``BridgeWatch.make``), which has their order. These tests carry changes out
as the routes and the runner do, on the demo engine and the test's clock with the bridge 1988 dialed into the hub, and go
by what is sent, where the bridge is, and what the watcher's next rounds do; ``watch()`` is one of those.
"""

import asyncio
import itertools
import sqlite3
import unittest

from test_bridge_schedule import ScheduleCase
from test_bridge_watch import BRIDGE, NET, BridgeCase
from test_scheduled_links import EVENT_1, EVENT_2, EVENT_GUEST, HUB, STATEWIDE, RunnerCase, at

from asl_rm.bridge_watch import RETRY
from asl_rm.verbs import VerbError

LEAVES, RETURNS = f"{BRIDGE} ilink 11 {HUB}", f"{BRIDGE} ilink 13 {HUB}"
LEAVES_EVENT_2 = f"{BRIDGE} ilink 11 {EVENT_2}"
OUT_FOR_STATEWIDE = [(HUB, HUB, STATEWIDE)]


def code(command):
    """An ``ilink`` command's code: 11 drops a link, the others make one."""
    return command.split()[4] if " ilink " in command else ""


class ChangeCase(BridgeCase):
    async def again(self):
        """The network as a test finds it, for the next subtest."""
        await self.engine.close()
        await self.asyncSetUp()

    async def change(self, verb, *args, keep=False):
        """A verb carried out as its route does; ``keep`` is a tick in the box that keeps bridges in."""
        async def plan():
            change = await getattr(self.engine.verbs, verb)(*args)
            if keep:
                change.keeps = [choice for taken in change.takes_out for choice in taken.keeps]
            return change

        self.sent.clear()
        return await self.engine.verbs.carry_out(plan, "ada")

    def dials_fail(self, how):
        """Every link to be made is ``refused``, or ``never up``: taken by Asterisk and then not there."""
        reply = {"refused": "Error: no route", "never up": "OK"}[how]
        self.on_send = lambda command, local: reply if code(command) not in ("", "11", "6") else None

    def failing(self, *writes):
        """These writes of the store fail, until ``mend()``."""
        def broken(*_args):
            raise sqlite3.OperationalError("disk full")

        for name in writes:
            setattr(self.store, name, broken)
        self.mend = lambda: [delattr(self.store, name) for name in writes]

    async def canceled(self, verb, *args, after=0, carried_out=False, keep=False):
        """The change is cut short, as by a stop, at the command after ``after`` more: just before or once it was carried out."""
        self.scripted.stop_after(after, carried_out=carried_out, error=asyncio.CancelledError)
        with self.assertRaises(asyncio.CancelledError):
            await self.change(verb, *args, keep=keep)

    def is_left(self, hubs, out=(), keeps=()):
        """Where the bridge is, its saved drop, and what it is kept in for, as (the hub that dialed, the outside node)."""
        self.assertEqual((set(self.linked(BRIDGE)), self.out(), [(keep.source, keep.remote) for keep in self.store.bridge_keeps()]),
                         (set(hubs), list(out), list(keeps)))

    def drop_shows_late(self, hub):
        """Asterisk takes the bridge's drop from this hub, and the link shows until the test drops it."""
        self.on_send = lambda command, local: "OK" if command.endswith(f"{BRIDGE} ilink 11 {hub}") else None

    async def round(self, sent, clock=None):
        await self.watch(clock)
        self.assertEqual(self.sent, sent)


class LinkOutTests(ChangeCase):
    """A hub's Link to an outside node that isn't made."""

    async def test_the_bridge_that_left_for_it_is_back_at_once(self):
        for how, sent in (("refused", []), ("never up", [f"{HUB} ilink 11 {STATEWIDE}"])):
            with self.subTest(how):
                self.dials_fail(how)
                answer = self.on_send
                self.on_send = lambda command, local: None if local == BRIDGE else answer(command, local)
                outcome = await self.change("link", HUB, STATEWIDE)
                self.assertFalse(outcome.ok or outcome.undo, outcome)
                self.assertEqual(self.sent, [LEAVES, f"{HUB} ilink 13 {STATEWIDE}", *sent, RETURNS])
                await self.round([])
                self.is_left({HUB})

    async def test_kept_in_it_stays_and_the_choice_isnt_left_for_a_later_link(self):
        for how, sent in (("refused", []), ("never up", [f"{HUB} ilink 11 {STATEWIDE}"])):
            with self.subTest(how):
                self.dials_fail(how)
                self.assertFalse((await self.change("link", HUB, STATEWIDE, keep=True)).ok)
                self.assertEqual(self.sent, [f"{HUB} ilink 13 {STATEWIDE}", *sent])
                self.is_left({HUB})
        self.on_send = None
        self.dial(HUB, STATEWIDE)  # by hand
        await self.round([LEAVES])

    async def test_a_choice_that_cant_be_saved_sends_nothing_and_leaves_nothing(self):
        self.failing("keep_bridges")
        with self.assertRaisesRegex(VerbError, "^it couldn't be saved which bridge to keep in, so nothing was sent: disk full$"):
            await self.change("link", HUB, STATEWIDE, keep=True)
        self.mend()
        self.assertEqual(self.sent, [])
        self.is_left({HUB})
        self.dial(HUB, STATEWIDE)  # by hand
        await self.round([LEAVES])

    async def test_canceled_before_it_is_sent_the_bridge_is_back_and_no_choice_is_left(self):
        await self.canceled("link", HUB, STATEWIDE, after=1)
        self.assertEqual(self.sent, [LEAVES, f"{HUB} ilink 13 {STATEWIDE}", RETURNS])
        await self.round([])
        self.is_left({HUB})
        await self.canceled("link", HUB, STATEWIDE, keep=True)
        self.is_left({HUB})

    async def test_kept_in_and_canceled_once_it_is_up_the_choice_stands_with_the_link(self):
        await self.canceled("link", HUB, STATEWIDE, carried_out=True, keep=True)
        await self.round([])
        self.is_left({HUB}, keeps=[(HUB, STATEWIDE)])

    async def test_canceled_once_it_is_up_the_bridge_stays_out_until_it_ends(self):
        await self.canceled("link", HUB, STATEWIDE, after=1, carried_out=True)
        await self.round([])
        self.is_left((), OUT_FOR_STATEWIDE)
        self.drop(HUB, STATEWIDE)
        await self.round([RETURNS])

    async def test_canceled_before_the_old_link_is_dropped_both_choices_stand_while_both_links_do(self):
        await self.change("link", HUB, STATEWIDE, keep=True)
        await self.round([])
        await self.canceled("link", HUB, NET, after=1, keep=True)
        self.assertEqual(self.sent, [f"{HUB} ilink 13 {NET}", f"{HUB} ilink 11 {STATEWIDE}"])
        await self.round([])
        self.is_left({HUB}, keeps=[(HUB, STATEWIDE), (HUB, NET)])


class MoveTests(ChangeCase):
    """A bridge's own move that isn't made. Event 1 is on its guest's net, Event 2 links out to nothing."""

    async def test_into_a_hub_that_links_out_no_choice_is_left(self):
        async def fails(how):
            if how == "canceled":
                return await self.canceled("add", EVENT_1, BRIDGE)
            self.dials_fail(how)
            self.assertFalse((await self.change("add", EVENT_1, BRIDGE)).ok)
            self.on_send = None

        for how in ("refused", "never up", "canceled"):
            with self.subTest(how):
                await fails(how)
                self.is_left({HUB})
                await self.round([])

    async def test_out_of_its_hub_it_goes_on_waiting_to_go_back_and_isnt_held_out(self):
        self.dial(HUB, STATEWIDE)
        await self.round([LEAVES])
        for hub in (EVENT_2, HUB, EVENT_1):  # one that links out to nothing, its own, and one with a link of its own
            for how in ("refused", "never up"):
                with self.subTest(hub=hub, how=how):
                    self.dials_fail(how)
                    self.assertFalse((await self.change("add", hub, BRIDGE)).ok)
                    self.on_send = None
                    self.is_left((), OUT_FOR_STATEWIDE)
            with self.subTest(hub=hub, how="canceled"):
                await self.canceled("add", hub, BRIDGE)
                self.is_left((), OUT_FOR_STATEWIDE)
        self.drop(HUB, STATEWIDE)
        await self.round([RETURNS])
        await self.round([])
        self.is_left({HUB})

    async def test_refused_back_in_a_choice_from_before_the_move_stands_and_only_the_new_one_goes(self):
        await self.change("link", HUB, STATEWIDE, keep=True)
        await self.round([])
        self.dial(HUB, NET)
        await self.round([LEAVES])
        self.dials_fail("refused")
        self.assertFalse((await self.change("add", HUB, BRIDGE)).ok)
        self.on_send = None
        self.is_left((), [(HUB, HUB, NET)], [(HUB, STATEWIDE)])
        self.drop(HUB, NET)
        await self.round([RETURNS])
        self.is_left({HUB}, [(HUB, HUB, NET)], [(HUB, STATEWIDE)])

    async def test_a_choice_that_cant_be_saved_sends_nothing_and_the_bridge_still_goes_back(self):
        self.dial(HUB, STATEWIDE)
        await self.round([LEAVES])
        self.failing("keep_bridges")
        with self.assertRaisesRegex(VerbError, "so nothing was sent: disk full$"):
            await self.change("add", HUB, BRIDGE)
        self.mend()
        self.assertEqual(self.sent, [])
        self.is_left((), OUT_FOR_STATEWIDE)
        self.drop(HUB, STATEWIDE)
        await self.round([RETURNS])

    async def test_a_drop_that_cant_be_forgotten_once_it_moved_doesnt_bring_it_back(self):
        self.dial(HUB, STATEWIDE)
        await self.round([LEAVES])
        self.failing("bridge_back")
        with self.assertLogs("asl_rm", "ERROR"):
            outcome = await self.change("add", EVENT_2, BRIDGE)
        self.mend()
        self.assertEqual((outcome.ok, outcome.undo, self.sent), (True, True, [f"{BRIDGE} ilink 13 {EVENT_2}"]))
        self.drop(HUB, STATEWIDE)
        await self.round([])
        self.is_left({EVENT_2})

    async def test_canceled_between_the_new_link_and_the_old_ones_drop_it_isnt_held_and_ends_in_one_hub_only(self):
        await self.canceled("add", EVENT_1, BRIDGE, after=1)
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 13 {EVENT_1}", LEAVES, f"{BRIDGE} ilink 11 {EVENT_1}"])
        self.is_left({HUB}, [(EVENT_1, EVENT_1, EVENT_GUEST)])
        self.drop(EVENT_1, EVENT_GUEST)
        await self.round([])  # it is in another hub, so it isn't dialed there too
        self.is_left({HUB})


class DisconnectTests(ChangeCase):
    async def test_refused_or_canceled_it_stays_kept_in_and_the_rounds_go_on(self):
        await self.change("link", HUB, STATEWIDE, keep=True)
        await self.round([])
        self.on_send = lambda command, local: "Error: try later" if local == BRIDGE else None
        self.assertFalse((await self.change("disconnect", BRIDGE)).ok)
        self.on_send = None
        await self.round([])
        self.is_left({HUB}, keeps=[(HUB, STATEWIDE)])
        await self.canceled("disconnect", BRIDGE)
        await self.round([])
        self.is_left({HUB}, keeps=[(HUB, STATEWIDE)])

    async def test_canceled_once_it_left_it_stays_out(self):
        self.dial(HUB, STATEWIDE)
        await self.round([LEAVES])
        self.dial(BRIDGE, HUB)  # by hand, so there is a drop to forget and a link to drop
        await self.canceled("disconnect", BRIDGE, carried_out=True)
        self.drop(HUB, STATEWIDE)
        await self.round([])
        self.is_left(())

    async def test_a_choice_that_cant_be_forgotten_after_it_goes_with_the_next_round(self):
        await self.change("link", HUB, STATEWIDE, keep=True)
        await self.round([])
        self.failing("forget_keeps")
        with self.assertLogs("asl_rm", "ERROR"):
            outcome = await self.change("disconnect", BRIDGE)
        self.mend()
        self.assertEqual((outcome.ok, outcome.undo, self.sent), (True, True, [LEAVES]))
        await self.round([])
        self.is_left(())


class UndoTests(ChangeCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.change("link", HUB, STATEWIDE, keep=True)
        await self.round([])

    async def test_of_a_link_it_was_kept_in_for_refused_keeps_the_choice(self):
        self.on_send = lambda command, local: "Error: try later"
        self.assertFalse((await self.change("undo", "ada")).ok)
        self.on_send = None
        await self.round([])
        self.is_left({HUB}, keeps=[(HUB, STATEWIDE)])

    async def test_canceled_once_the_link_is_gone_the_choice_goes_with_it(self):
        await self.canceled("undo", "ada", carried_out=True)
        await self.round([])
        self.is_left({HUB}, keeps=[(HUB, STATEWIDE)])
        await self.round([], "19:01")
        self.is_left({HUB})

    async def test_of_a_replaced_link_whose_choice_cant_be_saved_sends_nothing(self):
        await self.change("link", HUB, NET, keep=True)
        await self.round([])
        self.failing("keep_bridges")
        with self.assertRaisesRegex(VerbError, "so nothing was sent: disk full$"):
            await self.change("undo", "ada")
        self.mend()
        self.assertEqual(self.sent, [])
        await self.round([])
        self.assertTrue((await self.change("undo", "ada")).ok)
        self.assertEqual(self.sent, [f"{HUB} ilink 13 {STATEWIDE}", f"{HUB} ilink 11 {NET}"])
        self.is_left({HUB}, keeps=[(HUB, STATEWIDE)])


class UndoOfAMoveWhileOutTests(ChangeCase):
    """The Undo of a move to Event 2 that was made while the bridge was out of its hub for an outside link (#342): its drop
    for the hub is saved again, or nothing would bring it back once it has left Event 2."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.moved()

    async def moved(self, hub=EVENT_2):
        self.dial(HUB, STATEWIDE)
        await self.round([LEAVES])
        self.assertTrue((await self.change("add", hub, BRIDGE)).undo)
        self.assertEqual((set(self.linked(BRIDGE)), self.out()), ({hub}, []))

    def at_the_drop(self, act):
        """``act`` happens as the command that drops the new link is about to be carried out."""
        send = self.scripted.send

        async def sends(command, local):
            if command.endswith(LEAVES_EVENT_2):
                self.scripted.send = send
                await act()
            return await send(command, local)

        self.scripted.send = sends

    async def goes_back_to_its_hub(self):
        """Out for as long as the hub links out, and then back in that one hub."""
        await self.round([])
        self.is_left((), OUT_FOR_STATEWIDE)
        self.drop(HUB, STATEWIDE)
        await self.round([RETURNS])
        await self.round([])
        self.is_left({HUB})

    async def stays_where_it_was_moved(self, after=0):
        """Left in Event 2, whatever becomes of the hub's outside link; its drop is gone ``after`` that many seconds."""
        await self.round([])
        self.assertEqual(set(self.linked(BRIDGE)), {EVENT_2})
        self.drop(HUB, STATEWIDE)
        await self.round([])
        self.now += after
        await self.round([])
        self.is_left({EVENT_2})

    async def test_the_drop_is_saved_before_the_new_link_is_dropped(self):
        seen = []

        async def look():
            seen.append((set(self.linked(BRIDGE)), self.out()))

        self.at_the_drop(look)
        outcome = await self.change("undo", "ada")
        self.assertEqual((outcome.ok, self.sent, seen), (True, [LEAVES_EVENT_2], [({EVENT_2}, OUT_FOR_STATEWIDE)]))
        await self.goes_back_to_its_hub()

    async def test_a_drop_that_cant_be_saved_is_told_and_leaves_it_there_with_its_undo(self):
        self.failing("bridge_dropped")
        with self.assertRaisesRegex(VerbError, "^it couldn't be saved that DMR Bridge is to go back to Hub, so nothing was "
                                               "sent: disk full$"):
            await self.change("undo", "ada")
        self.mend()
        self.assertEqual(self.sent, [])
        self.is_left({EVENT_2})
        self.assertTrue((await self.change("undo", "ada")).ok)
        await self.goes_back_to_its_hub()

    async def test_the_same_once_its_new_link_is_gone(self):
        self.drop(BRIDGE, EVENT_2)
        self.failing("bridge_dropped")
        with self.assertRaisesRegex(VerbError, "so nothing was sent: disk full$"):
            await self.change("undo", "ada")
        self.mend()
        self.assertTrue((await self.change("undo", "ada")).ok)
        self.assertEqual(self.sent, [])
        await self.goes_back_to_its_hub()

    async def test_refused_it_stays_there_with_nothing_to_go_back_to(self):
        self.on_send = lambda command, local: "Error: try later"
        self.assertFalse((await self.change("undo", "ada")).ok)
        self.on_send = None
        self.is_left({EVENT_2})
        await self.stays_where_it_was_moved()

    async def test_refused_and_the_drop_cant_be_forgotten_either_it_stays_there(self):
        self.on_send = lambda command, local: "Error: try later"
        self.failing("bridge_back")
        with self.assertLogs("asl_rm", "ERROR"):
            outcome = await self.change("undo", "ada")
        self.mend()
        self.on_send = None
        self.assertEqual((outcome.ok, outcome.error), (False, "DMR Bridge could not drop Event 2: try later."))
        await self.stays_where_it_was_moved()

    async def test_cut_short_or_with_its_answer_lost_it_is_there_or_goes_back_also_after_a_restart(self):
        for how in ("canceled", "no answer"):
            for carried_out in (False, True):
                for restart in (False, True):
                    with self.subTest(how, carried_out=carried_out, restart=restart):
                        await self.again()
                        if how == "canceled":
                            await self.canceled("undo", "ada", carried_out=carried_out)
                        else:
                            self.scripted.stop_after(0, carried_out=carried_out)
                            self.assertFalse((await self.change("undo", "ada")).ok)
                            self.scripted.answer_again()
                        self.assertEqual(self.sent, [LEAVES_EVENT_2])
                        if restart:
                            await self.restart()
                        if carried_out:
                            await self.goes_back_to_its_hub()
                        else:  # with the answer lost, that link could still go for as long as a drop has to show (#345)
                            # Nor does a restart know whether it was sent (#351).
                            await self.stays_where_it_was_moved(RETRY if how == "no answer" or restart else 0)

    async def test_no_round_acts_between_the_steps(self):
        """Not one that finds the hub free again, which would have it in two, nor one that finds Event 2 linked out, whose
        drop would bring it back there."""
        for name, change, sent, back in (("a round", lambda: None, [], False),
                                         ("the hub is free again", lambda: self.drop(HUB, STATEWIDE), [RETURNS], True),
                                         ("Event 2 links out", lambda: self.dial(EVENT_2, NET), [], False)):
            with self.subTest(name):
                await self.again()
                rounds = []

                async def meanwhile():
                    change()
                    rounds.append(asyncio.create_task(self.engine.bridge_watch.tick(self.now)))
                    for _ in range(100):
                        await asyncio.sleep(0)

                self.at_the_drop(meanwhile)
                self.assertTrue((await self.change("undo", "ada")).ok)
                await asyncio.gather(*rounds)
                self.assertEqual(self.sent, [LEAVES_EVENT_2, *sent])
                if back:
                    await self.round([])
                    self.is_left({HUB})
                else:
                    await self.goes_back_to_its_hub()

    async def test_a_drop_from_event_2_saved_as_it_is_undone_stands_when_the_undo_is_refused(self):
        """The watcher takes it out of Event 2 just before: then that is where it goes back to."""
        watch = self.engine.bridge_watch
        make = watch.make

        async def left_first(change, send):
            self.dial(EVENT_2, NET)
            await watch.tick(self.now)
            return await make(change, send)

        watch.make = left_first
        self.on_send = lambda command, local: "Error: not linked" if not self.linked(BRIDGE) else None
        self.assertFalse((await self.change("undo", "ada")).ok)
        self.on_send = None
        self.is_left((), [(EVENT_2, EVENT_2, NET)])

    async def test_a_choice_made_with_the_move_doesnt_bring_it_back_while_its_hub_links_out(self):
        """Event 2 is joined to the hub, so the choice to keep it in there is for the hub's own outside link."""
        for fails in (False, True):
            with self.subTest(fails=fails):
                await self.engine.close()
                await super().asyncSetUp()
                self.dial(EVENT_2, HUB)
                await self.moved()
                self.assertEqual([(keep.source, keep.remote) for keep in self.store.bridge_keeps()], [(HUB, STATEWIDE)])
                if fails:
                    self.failing("bridge_dropped")
                    with self.assertRaises(VerbError):
                        await self.change("undo", "ada")
                    self.mend()
                    await self.round([])
                    self.is_left({EVENT_2}, keeps=[(HUB, STATEWIDE)])
                self.assertTrue((await self.change("undo", "ada")).ok)
                self.assertEqual(self.sent, [LEAVES_EVENT_2])
                await self.goes_back_to_its_hub()

    async def undone_with_its_hub_free(self):
        """The Undo's drop was taken, and the new link still shows in the rounds after it (#345)."""
        self.drop(HUB, STATEWIDE)
        self.drop_shows_late(EVENT_2)
        self.assertTrue((await self.change("undo", "ada")).ok)
        self.on_send = None
        self.assertEqual(self.sent, [LEAVES_EVENT_2])
        await self.round([])
        self.is_left({EVENT_2}, OUT_FOR_STATEWIDE)

    async def test_with_its_hub_free_and_the_dropped_link_still_showing_it_goes_back_once_that_is_gone(self):
        await self.undone_with_its_hub_free()
        self.drop(BRIDGE, EVENT_2)
        await self.round([RETURNS])
        await self.round([])
        self.is_left({HUB})

    async def test_the_same_when_the_dashboard_restarts_before_that_link_is_gone(self):
        """Stopped as the drop was sent, or after, and its first rounds still see the link (#351)."""
        for how in ("as it is sent", "after it", "after a round"):
            with self.subTest(how):
                await self.again()
                if how == "as it is sent":
                    self.drop(HUB, STATEWIDE)
                    await self.canceled("undo", "ada")
                else:
                    self.drop(HUB, STATEWIDE)
                    self.drop_shows_late(EVENT_2)
                    self.assertTrue((await self.change("undo", "ada")).ok)
                if how == "after a round":
                    self.dial(HUB, NET)  # so the drop is saved again, for another outside link
                    await self.watch()
                    self.drop(HUB, NET)
                await self.restart()
                for _ in range(2):
                    await self.round([])
                self.drop(BRIDGE, EVENT_2)
                await self.round([RETURNS])
                await self.round([])
                self.is_left({HUB})

    async def test_with_the_dropped_link_still_there_much_later_it_stays_in_that_one_hub(self):
        for restart in (False, True):
            with self.subTest(restart=restart):
                await self.again()
                await self.undone_with_its_hub_free()
                if restart:
                    await self.restart()
                self.now += RETRY + 1
                await self.round([])
                self.is_left({EVENT_2})

    async def test_linked_to_another_hub_by_hand_while_the_dropped_link_still_shows_it_stays_there(self):
        await self.undone_with_its_hub_free()
        self.dial(BRIDGE, EVENT_1)
        self.drop(EVENT_1, EVENT_GUEST)
        await self.round([])
        self.drop(BRIDGE, EVENT_2)
        await self.round([])
        self.is_left({EVENT_1})


class UndoOfAMoveBackInWhileOutTests(ChangeCase):
    """The Undo of a Link to that brought the bridge back into its own hub while that links out (#345): it waits outside
    again, with its drop saved, or stays in."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.dial(HUB, STATEWIDE)
        await self.round([LEAVES])
        self.assertTrue((await self.change("add", HUB, BRIDGE)).undo)
        self.is_left({HUB}, keeps=[(HUB, STATEWIDE)])

    async def is_in_or_comes_back(self):
        """In its hub, or out with a drop that brings it back; and in there once the hub links out no more."""
        for _ in range(2):
            await self.watch()
            self.assertTrue(self.linked(BRIDGE) or self.out())
        self.drop(HUB, STATEWIDE)
        await self.watch()
        self.now += RETRY + 1
        await self.watch()
        self.is_left({HUB}, keeps=[(HUB, STATEWIDE)] if self.store.bridge_keeps() else [])

    async def test_it_waits_outside_until_the_hub_is_free(self):
        self.assertTrue((await self.change("undo", "ada")).ok)
        self.assertEqual(self.sent, [LEAVES])
        await self.round([])
        self.is_left((), OUT_FOR_STATEWIDE)
        self.drop(HUB, STATEWIDE)
        await self.round([RETURNS])

    async def test_cut_short_or_with_its_answer_lost_it_is_in_or_comes_back_also_after_a_restart(self):
        for how in ("canceled", "no answer"):
            for carried_out in (False, True):
                for restart in (False, True):
                    with self.subTest(how, carried_out=carried_out, restart=restart):
                        await self.again()
                        if how == "canceled":
                            await self.canceled("undo", "ada", carried_out=carried_out)
                        else:
                            self.scripted.stop_after(0, carried_out=carried_out)
                            self.assertFalse((await self.change("undo", "ada")).ok)
                            self.scripted.answer_again()
                        self.assertEqual(self.sent, [LEAVES])
                        if restart:
                            await self.restart()
                        await self.is_in_or_comes_back()

    async def test_a_drop_that_cant_be_saved_is_told_and_leaves_it_in_with_its_undo(self):
        self.failing("bridge_dropped")
        with self.assertRaisesRegex(VerbError, "^it couldn't be saved that DMR Bridge is to go back to Hub, so nothing was "
                                               "sent: disk full$"):
            await self.change("undo", "ada")
        self.mend()
        self.assertEqual(self.sent, [])
        await self.round([])
        self.is_left({HUB}, keeps=[(HUB, STATEWIDE)])
        self.assertTrue((await self.change("undo", "ada")).ok)
        self.is_left((), OUT_FOR_STATEWIDE)

    async def test_refused_it_stays_in_and_kept_in(self):
        self.on_send = lambda command, local: "Error: try later"
        self.assertFalse((await self.change("undo", "ada")).ok)
        self.on_send = None
        await self.round([])
        self.is_left({HUB}, keeps=[(HUB, STATEWIDE)])

    async def test_no_round_takes_the_drop_as_over_before_the_link_is_dropped(self):
        send, rounds = self.scripted.send, []

        async def sends(command, local):
            if command.endswith(LEAVES):
                rounds.append(asyncio.create_task(self.engine.bridge_watch.tick(self.now)))
                for _ in range(100):
                    await asyncio.sleep(0)
            return await send(command, local)

        self.scripted.send = sends
        self.assertTrue((await self.change("undo", "ada")).ok)
        await asyncio.gather(*rounds)
        self.assertEqual((len(rounds), self.sent), (1, [LEAVES]))
        self.is_left((), OUT_FOR_STATEWIDE)

    async def test_with_its_hub_free_and_the_dropped_link_still_showing_it_goes_back_once_that_is_gone(self):
        self.drop(HUB, STATEWIDE)
        self.drop_shows_late(HUB)
        self.assertTrue((await self.change("undo", "ada")).ok)
        self.on_send = None
        await self.round([])
        self.is_left({HUB}, OUT_FOR_STATEWIDE)
        self.drop(BRIDGE, HUB)
        await self.round([RETURNS])
        await self.round([])
        self.is_left({HUB})

    async def test_the_same_when_the_dashboard_restarts_before_that_link_is_gone(self):
        self.drop(HUB, STATEWIDE)
        self.drop_shows_late(HUB)
        self.assertTrue((await self.change("undo", "ada")).ok)
        await self.restart()
        await self.round([])
        self.drop(BRIDGE, HUB)
        await self.round([RETURNS])
        await self.round([])
        self.is_left({HUB})


class RestartAsARoundTakesItOutTests(ChangeCase):
    """The dashboard restarts just after a round dropped the bridge, or as it did, and the dropped link still shows (#353)."""

    async def left_and_restarted(self, stopped=False):
        """A round took the bridge out as the hub linked out. The link still shows after the restart."""
        self.dial(HUB, STATEWIDE)
        if stopped:
            self.scripted.stop_after(0, error=asyncio.CancelledError)
            with self.assertRaises(asyncio.CancelledError):
                await self.watch()
        else:
            self.drop_shows_late(HUB)
            await self.watch()
        self.assertEqual(self.sent, [LEAVES])
        await self.restart()
        self.is_left({HUB}, OUT_FOR_STATEWIDE)

    async def test_with_its_hub_free_it_comes_back_once_that_link_is_gone(self):
        for stopped in (False, True):
            with self.subTest(stopped=stopped):
                await self.again()
                await self.left_and_restarted(stopped)
                self.drop(HUB, STATEWIDE)
                for _ in range(2):
                    await self.round([])
                self.drop(BRIDGE, HUB)
                await self.round([RETURNS])
                await self.round([])
                self.is_left({HUB})

    async def test_with_its_hub_still_linked_out_it_is_dropped_again_and_comes_back_after(self):
        for hub_free_first in (False, True):
            with self.subTest(hub_free_first=hub_free_first):
                await self.again()
                await self.left_and_restarted()
                self.drop_shows_late(HUB)
                await self.round([LEAVES])
                await self.round([])
                if hub_free_first:
                    self.drop(HUB, STATEWIDE)
                    await self.round([])
                    self.drop(BRIDGE, HUB)
                else:
                    self.drop(BRIDGE, HUB)
                    await self.round([])
                    self.is_left((), OUT_FOR_STATEWIDE)
                    self.drop(HUB, STATEWIDE)
                await self.round([RETURNS])
                await self.round([])
                self.is_left({HUB})

    async def test_with_that_link_still_there_much_later_it_counts_as_in_its_hub(self):
        """The drop was refused, had no effect or was never sent."""
        for how in ("refused", "no effect", "never sent"):
            with self.subTest(how):
                await self.again()
                if how == "refused":
                    self.dial(HUB, STATEWIDE)
                    self.on_send = lambda command, local: "Error: try later"
                    await self.round([LEAVES])
                    await self.restart()
                else:
                    await self.left_and_restarted(stopped=how == "never sent")
                self.drop(HUB, STATEWIDE)
                await self.round([])
                self.assertEqual(self.engine.bridge_watch.out, {})
                self.now += RETRY
                await self.round([])
                self.is_left({HUB})
                self.drop(BRIDGE, HUB)  # by hand, so it stays out
                await self.round([])
                self.is_left(())

    async def test_linked_to_another_hub_by_hand_meanwhile_it_stays_there(self):
        await self.left_and_restarted()
        self.drop(HUB, STATEWIDE)
        self.dial(BRIDGE, EVENT_2)
        await self.round([])
        self.drop(BRIDGE, HUB)
        await self.round([])
        self.is_left({EVENT_2})

    async def test_dropped_before_disconnect_first_it_comes_back_too(self):
        self.drop_shows_late(HUB)
        await self.engine.bridge_watch.cutting(HUB, EVENT_2)
        self.assertEqual(self.sent, [LEAVES])
        await self.restart()
        await self.round([])
        self.drop(BRIDGE, HUB)
        await self.round([RETURNS])
        await self.round([])
        self.is_left({HUB})

    async def test_what_an_undo_told_to_go_is_still_known_after_a_rounds_own_drop(self):
        """The Undo's link to Event 2 still shows, and so does the one to the hub, made by hand and dropped by a round, unless
        a round has ``seen`` that gone."""
        for seen in (False, True):
            with self.subTest(seen=seen):
                await self.again()
                self.dial(HUB, STATEWIDE)
                await self.round([LEAVES])
                self.assertTrue((await self.change("add", EVENT_2, BRIDGE)).ok)
                self.on_send = lambda command, local: "OK" if " ilink 11 " in command else None
                self.assertTrue((await self.change("undo", "ada")).ok)
                self.dial(BRIDGE, HUB)
                self.now += 1
                await self.round([LEAVES])
                if seen:
                    self.drop(BRIDGE, HUB)
                    await self.round([])
                await self.restart()
                self.drop(HUB, STATEWIDE)
                await self.round([])
                self.drop(BRIDGE, HUB)
                await self.round([])
                self.is_left({EVENT_2}, OUT_FOR_STATEWIDE)
                self.drop(BRIDGE, EVENT_2)
                await self.round([RETURNS])
                await self.round([])
                self.is_left({HUB})

    async def test_back_before_the_restart_its_new_link_isnt_the_one_that_was_dropped(self):
        """It is back in its hub at once, so that it stays out when someone drops it by hand."""
        self.dial(HUB, STATEWIDE)
        await self.round([LEAVES])
        await self.round([])
        self.drop(HUB, STATEWIDE)
        await self.round([RETURNS])
        await self.restart()
        await self.round([])
        self.is_left({HUB})
        self.drop(BRIDGE, HUB)
        await self.round([])
        self.is_left(())

    async def test_nor_when_the_old_link_never_showed_as_gone(self):
        """It was still connecting as its hub was free again, so the return was sent for it."""
        self.dial(HUB, STATEWIDE)
        self.drop_shows_late(HUB)
        await self.round([LEAVES])
        self.on_send = None
        self.drop(BRIDGE, HUB)
        self.dial(BRIDGE, HUB, made=self.now, connecting=5)
        self.drop(HUB, STATEWIDE)
        await self.round([RETURNS])
        await self.restart()
        self.now += 6
        await self.round([])
        self.is_left({HUB})

    async def test_back_before_the_restart_a_move_doesnt_wait_for_it(self):
        self.dials_fail("refused")
        self.on_send = lambda command, local, fails=self.on_send: None if local == BRIDGE else fails(command, local)
        self.assertFalse((await self.change("link", HUB, STATEWIDE)).ok)
        self.assertEqual(self.sent, [LEAVES, f"{HUB} ilink 13 {STATEWIDE}", RETURNS])
        await self.restart()
        self.engine.bridge_watch.settle_seconds = 60
        async with asyncio.timeout(20):
            self.assertTrue((await self.change("add", EVENT_2, BRIDGE)).ok)
        await self.round([])
        self.is_left({EVENT_2})

    async def test_it_comes_back_also_when_that_link_cant_be_forgotten(self):
        self.dial(HUB, STATEWIDE)
        await self.round([LEAVES])
        self.drop(HUB, STATEWIDE)
        self.failing("forget_told")
        with self.assertLogs("asl_rm", "ERROR"):
            await self.round([RETURNS])
        self.mend()
        await self.round([])
        self.is_left({HUB})


class HubFreeMeanwhile:
    """The bridge is out of its hub for an outside link that ends just as something else is done with it (#343, #347)."""

    async def begins_out(self):
        await self.again()
        self.dial(HUB, STATEWIDE)
        await self.watch()
        self.assertEqual((self.linked(BRIDGE), self.out()), ({}, OUT_FOR_STATEWIDE))

    def frees_the_hub_at(self, step):
        """At the read or command after ``step`` more, the outside link ends and a round of the watcher comes, as far as one
        may run then. Returns the rounds that came: empty when there weren't that many steps."""
        read, send, left, rounds = self.scripted.read, self.scripted.send, [step], []

        async def look():
            left[0] -= 1
            if left[0] == -1:
                self.drop(HUB, STATEWIDE)
                rounds.append(asyncio.create_task(self.engine.bridge_watch.tick(self.now)))
                for _ in range(200):
                    await asyncio.sleep(0)

        async def reads(node):
            await look()
            return await read(node)

        async def sends(command, local):
            await look()
            return await send(command, local)

        self.scripted.read, self.scripted.send = reads, sends
        return rounds

    async def return_is_on_its_way(self, *, answered=True):
        """The hub is free and a round has sent the return, whose link no read shows until the bridge gets another command."""
        self.drop(HUB, STATEWIDE)
        if not answered:
            self.scripted.stop_after(0, carried_out=True)
        await self.watch()
        self.scripted.answer_again()
        self.assertEqual(self.sent, [RETURNS])
        self.sent.clear()

        def hides(node, snapshot):
            gone = {BRIDGE: HUB, HUB: BRIDGE}.get(node) if not self.sent else None
            return {**snapshot, "conns": [conn for conn in snapshot["conns"] if str(conn["node"]) != gone]}

        self.scripted.on_read = hides

    async def a_return_is_being_sent(self, refused_before=False):
        """The hub is free and a round is sending the return, which is carried out once ``answered`` is set; with
        ``refused_before`` one before it was refused. Returns that round and ``answered``."""
        self.drop(HUB, STATEWIDE)
        if refused_before:
            self.dials_fail("refused")
            await self.round([RETURNS])
            self.on_send = None
            self.now += RETRY + 1
        send, answered, asked = self.scripted.send, asyncio.Event(), asyncio.Event()

        async def slowly(command, local):
            if command.endswith(RETURNS):
                asked.set()
                await answered.wait()
            return await send(command, local)

        self.scripted.send = slowly
        sending = asyncio.create_task(self.engine.bridge_watch.tick(self.now))
        await asked.wait()
        return sending, answered


class MoveAsItsHubIsFreeTests(HubFreeMeanwhile, ScheduleCase, ChangeCase):
    async def test_at_every_step_it_ends_in_the_one_hub_it_was_moved_to_and_undo_takes_it_home(self):
        for step in itertools.count():
            with self.subTest(step=step):
                await self.begins_out()
                rounds = self.frees_the_hub_at(step)
                outcome = await self.change("add", EVENT_2, BRIDGE)
                if not rounds:
                    break
                await asyncio.gather(*rounds)
                self.assertEqual((outcome.ok, outcome.undo), (True, True), outcome)
                self.is_left({EVENT_2})
                await self.round([])
                self.is_left({EVENT_2})
                self.assertTrue((await self.change("undo", "ada")).ok)
                await self.watch()
                await self.watch()
                self.is_left({HUB})
        self.assertGreater(step, 15)

    async def test_with_the_return_sent_and_its_link_not_showing_yet_that_link_is_dropped_too(self):
        for answered in (True, False):
            with self.subTest(answered=answered):
                await self.begins_out()
                await self.return_is_on_its_way(answered=answered)
                outcome = await self.change("add", EVENT_2, BRIDGE)
                self.assertEqual((outcome.ok, outcome.undo, self.sent), (True, True, [f"{BRIDGE} ilink 13 {EVENT_2}", LEAVES]))
                await self.round([])
                self.is_left({EVENT_2})
                self.assertTrue((await self.change("undo", "ada")).ok)
                self.assertEqual(self.sent, [RETURNS, LEAVES_EVENT_2])
                await self.round([])
                self.is_left({HUB})

    async def test_the_question_names_only_a_link_that_shows(self):
        """So a Yes to it from before the return holds."""
        await self.begins_out()
        asked = (await self.engine.verbs.add(EVENT_2, BRIDGE)).confirm
        await self.return_is_on_its_way()
        self.assertEqual((await self.engine.verbs.add(EVENT_2, BRIDGE)).confirm, asked)

    async def test_over_the_page_it_is_moved_or_asked_about_again_and_never_in_two_hubs(self):
        """Home before the plan that is sent was begun, the question is another one, as whenever the links changed."""
        ask = {"node": EVENT_2, "target": BRIDGE, "say_who_calls": True}
        moved = []
        for step in itertools.count():
            with self.subTest(step=step):
                await self.begins_out()
                _status, asked = await self.call("/api/network/add", **ask)
                rounds = self.frees_the_hub_at(step)
                _status, data = await self.call("/api/network/add", confirm=asked["confirm"], **ask)
                if not rounds:
                    break
                await asyncio.gather(*rounds)
                await self.round([])
                moved.append(data["ok"])
                self.is_left({EVENT_2} if data["ok"] else {HUB})
                if not data["ok"]:
                    self.assertIn("DMR Bridge is linked to Hub.", data["confirm"])
        self.assertEqual(moved, sorted(moved))  # once the last plan has begun, always moved
        self.assertIn(True, moved)

    async def test_a_round_that_is_sending_the_return_as_the_move_is_planned(self):
        await self.begins_out()
        sending, answered = await self.a_return_is_being_sent()
        moving = asyncio.create_task(self.change("add", EVENT_2, BRIDGE))
        for _ in range(200):
            await asyncio.sleep(0)
        answered.set()
        self.assertTrue((await moving).ok)
        await sending
        await self.round([])
        self.is_left({EVENT_2})

    async def test_a_return_that_was_refused_leaves_nothing_to_drop(self):
        await self.begins_out()
        self.drop(HUB, STATEWIDE)
        self.dials_fail("refused")
        await self.round([RETURNS])
        self.on_send = None
        self.assertTrue((await self.change("add", EVENT_2, BRIDGE)).ok)
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 13 {EVENT_2}"])
        self.assertTrue((await self.change("undo", "ada")).ok)
        self.assertEqual(self.sent, [LEAVES_EVENT_2])  # its next return is due RETRY seconds after the one refused
        self.is_left((), OUT_FOR_STATEWIDE)

    async def test_a_plan_that_sends_nothing_leaves_it_to_the_next_round(self):
        """A plan that is refused, or whose question isn't answered, leaves the bridge to the next round."""
        await self.begins_out()

        async def plan():
            change = await self.engine.verbs.add(EVENT_2, BRIDGE)
            if changes:
                self.drop(HUB, STATEWIDE)
                await self.engine.bridge_watch.tick(self.now)
                raise VerbError("asks again")
            changes.append(change)
            return change

        changes = []
        self.sent.clear()
        with self.assertRaisesRegex(VerbError, "asks again"):
            await self.engine.verbs.carry_out(plan, "ada")
        self.assertEqual(self.sent, [])
        await self.round([RETURNS])
        self.is_left({HUB}, OUT_FOR_STATEWIDE)


class DisconnectAsItsHubIsFreeTests(HubFreeMeanwhile, ScheduleCase, ChangeCase):
    """Disconnect of the bridge while it is out, so that it stays out (#347)."""

    async def stays_out_until_undone(self):
        for later in (0, RETRY + 1):
            self.now += later
            await self.round([])
            self.is_left(())
        self.assertTrue((await self.change("undo", "ada")).ok)
        await self.watch()
        await self.watch()
        self.is_left({HUB})

    async def test_at_every_step_it_stays_out_and_undo_takes_it_home(self):
        for step in itertools.count():
            with self.subTest(step=step):
                await self.begins_out()
                rounds = self.frees_the_hub_at(step)
                outcome = await self.change("disconnect", BRIDGE)
                if not rounds:
                    break
                await asyncio.gather(*rounds)
                self.assertEqual((outcome.ok, outcome.undo), (True, True), outcome)
                await self.stays_out_until_undone()
        self.assertGreater(step, 9)

    async def test_with_the_return_sent_and_its_link_not_showing_yet_that_link_is_dropped(self):
        for answered in (True, False):
            with self.subTest(answered=answered):
                await self.begins_out()
                asked = (await self.engine.verbs.disconnect(BRIDGE)).confirm
                await self.return_is_on_its_way(answered=answered)
                self.assertEqual((await self.engine.verbs.disconnect(BRIDGE)).confirm, asked)
                outcome = await self.change("disconnect", BRIDGE)
                self.assertEqual((outcome.ok, outcome.undo, self.sent), (True, True, [LEAVES]))
                await self.stays_out_until_undone()

    async def test_over_the_page_it_stays_out_or_is_asked_about_again(self):
        done = []
        for step in itertools.count():
            with self.subTest(step=step):
                await self.begins_out()
                _status, asked = await self.call("/api/network/disconnect", node=BRIDGE)
                rounds = self.frees_the_hub_at(step)
                _status, data = await self.call("/api/network/disconnect", node=BRIDGE, confirm=asked["confirm"])
                if not rounds:
                    break
                await asyncio.gather(*rounds)
                await self.round([])
                done.append(data["ok"])
                self.is_left(() if data["ok"] else {HUB})
        self.assertEqual(done, sorted(done))  # once the last plan has begun, always out
        self.assertIn(True, done)

    async def test_a_round_that_is_sending_the_return_as_it_is_planned(self):
        for refused_before in (False, True):
            with self.subTest(refused_before=refused_before):
                await self.begins_out()
                sending, answered = await self.a_return_is_being_sent(refused_before)
                leaving = asyncio.create_task(self.change("disconnect", BRIDGE))
                for _ in range(200):
                    await asyncio.sleep(0)
                answered.set()
                self.assertTrue((await leaving).ok)
                await sending
                await self.stays_out_until_undone()

    async def test_a_round_that_is_still_reading_when_the_plan_is_made(self):
        await self.begins_out()
        self.drop(HUB, STATEWIDE)
        read, answered, asked = self.scripted.read, asyncio.Event(), asyncio.Event()

        async def slowly(node):
            if not asked.is_set():
                asked.set()
                await answered.wait()
            return await read(node)

        self.scripted.read = slowly
        reading = asyncio.create_task(self.engine.bridge_watch.tick(self.now))
        await asked.wait()
        leaving = asyncio.create_task(self.change("disconnect", BRIDGE))
        for _ in range(200):
            await asyncio.sleep(0)
        self.assertFalse(leaving.done())  # it waits for that round
        answered.set()
        self.assertTrue((await leaving).ok)
        await reading
        self.assertEqual(self.sent, [])
        await self.stays_out_until_undone()

    async def test_a_plan_that_sends_nothing_leaves_it_to_the_next_round(self):
        await self.begins_out()
        self.drop(HUB, STATEWIDE)
        self.failing("bridge_back")
        with self.assertRaisesRegex(VerbError, "so nothing was sent: disk full$"):
            await self.change("disconnect", BRIDGE)
        self.mend()
        self.assertEqual(self.sent, [])
        await self.round([RETURNS])
        await self.round([])
        self.is_left({HUB})


class UndoOfADisconnectWhileOutTests(HubFreeMeanwhile, ScheduleCase, ChangeCase):
    """A bridge out of its hub was disconnected; the Undo saves its drop again (#345)."""

    async def disconnected(self, beside="", returning=False):
        """Disconnected while out, also from a node ``beside`` it that it was linked to by hand, or while it is ``returning``."""
        await self.begins_out()
        if beside:
            self.dial(BRIDGE, beside)
        if returning:
            await self.return_is_on_its_way()
        self.assertTrue((await self.change("disconnect", BRIDGE)).undo)
        self.scripted.on_read = None
        await self.round([])
        self.is_left(())

    async def test_a_drop_that_cant_be_saved_is_told_and_sends_nothing_and_its_undo_stands(self):
        for more, dials in (({}, []), ({"beside": EVENT_2}, [f"{BRIDGE} ilink 13 {EVENT_2}"]), ({"returning": True}, [RETURNS])):
            with self.subTest(**more):
                await self.disconnected(**more)
                self.failing("bridge_dropped")
                with self.assertRaisesRegex(VerbError, "^it couldn't be saved that DMR Bridge is to go back to Hub, so nothing "
                                                       "was sent: disk full$"):
                    await self.change("undo", "ada")
                self.mend()
                self.assertEqual(self.sent, [])
                self.is_left(())
                self.assertTrue((await self.change("undo", "ada")).ok)
                self.assertEqual(self.sent, dials)

    async def test_it_waits_outside_again_or_is_dialed_home(self):
        await self.disconnected()
        self.assertTrue((await self.change("undo", "ada")).ok)
        self.is_left((), OUT_FOR_STATEWIDE)
        self.drop(HUB, STATEWIDE)
        await self.round([RETURNS])
        await self.disconnected(returning=True)
        self.assertTrue((await self.change("undo", "ada")).ok)
        await self.round([])
        self.is_left({HUB})

    async def test_dialed_home_right_after_its_dropped_link_was_seen_there_it_is_back_at_once(self):
        """So its drop is over: someone who takes it out of there after this isn't undone."""
        await self.begins_out()
        await self.return_is_on_its_way()
        self.drop_shows_late(HUB)
        self.assertTrue((await self.change("disconnect", BRIDGE)).undo)
        self.on_send = None
        self.drop(BRIDGE, HUB)
        self.assertTrue((await self.change("undo", "ada")).ok)
        self.assertEqual(self.sent, [RETURNS])
        self.is_left({HUB})

    async def test_with_a_hub_beside_it_goes_back_there_and_waits_for_its_own(self):
        await self.disconnected(beside=EVENT_2)
        self.assertTrue((await self.change("undo", "ada")).ok)
        await self.round([])
        self.is_left({EVENT_2}, OUT_FOR_STATEWIDE)

    async def test_no_round_brings_it_home_while_its_other_link_is_dialed(self):
        """Once the hub is free the saved drop would, and it would be linked to both."""
        for beside in (EVENT_2, NET):
            with self.subTest(beside=beside):
                await self.disconnected(beside=beside)
                dials, send, rounds = f"{BRIDGE} ilink 13 {beside}", self.scripted.send, []

                async def sends(command, local):
                    if command.endswith(dials):
                        self.drop(HUB, STATEWIDE)
                        rounds.append(asyncio.create_task(self.engine.bridge_watch.tick(self.now)))
                        for _ in range(200):
                            await asyncio.sleep(0)
                    return await send(command, local)

                self.scripted.send = sends
                self.assertTrue((await self.change("undo", "ada")).ok)
                await asyncio.gather(*rounds)
                self.assertEqual((len(rounds), self.sent), (1, [dials]))
                await self.round([])
                self.is_left({beside})

    async def test_a_dial_that_fails_leaves_it_disconnected(self):
        for how in ("refused", "never up"):
            with self.subTest(how):
                await self.disconnected(returning=True)
                self.dials_fail(how)
                self.assertFalse((await self.change("undo", "ada")).ok)
                self.on_send = None
                self.is_left(())
                await self.round([])

    async def test_a_stop_while_it_is_dialed_home_leaves_a_drop_that_brings_it_there(self):
        for carried_out in (False, True):
            with self.subTest(carried_out=carried_out):
                await self.disconnected(returning=True)
                await self.canceled("undo", "ada", carried_out=carried_out)
                await self.restart()
                await self.watch()
                await self.watch()
                self.is_left({HUB})


class ScheduledStartAsItsHubIsFreeTests(HubFreeMeanwhile, ScheduleCase):
    async def goes_home_at_the_end(self, link):
        await self.watch("19:46")
        await self.tick("19:46")
        self.assertEqual((self.sent, set(self.linked(BRIDGE)), self.out()), ([], {EVENT_2}, []))
        await self.tick("21:00")
        await self.watch("21:01")
        self.assertEqual((self.outcome(link), self.out(), self.store.runs()), (({HUB}, "ended, back on Hub", {}), [], []))

    async def test_at_every_step_it_ends_in_the_target_only_and_goes_home_at_the_end(self):
        for keep_in in (False, True):
            for step in itertools.count():
                with self.subTest(step=step, keep_in=keep_in):
                    await self.begins_out()
                    link = self.schedule(BRIDGE, EVENT_2, keep_in=keep_in)
                    rounds = self.frees_the_hub_at(step)
                    await self.tick("19:45")
                    if not rounds:
                        break
                    await asyncio.gather(*rounds)
                    await self.goes_home_at_the_end(link)
            self.assertGreater(step, 30)

    async def test_with_the_return_sent_and_its_link_not_showing_yet(self):
        for keep_in in (False, True):
            with self.subTest(keep_in=keep_in):
                await self.begins_out()
                link = self.schedule(BRIDGE, EVENT_2, keep_in=keep_in)
                self.now = at("19:44:59")
                await self.return_is_on_its_way()
                await self.tick("19:45")
                self.assertEqual(self.sent, [f"{BRIDGE} ilink 13 {EVENT_2}", LEAVES])
                await self.goes_home_at_the_end(link)


class ScheduledEndTests(ScheduleCase):
    """The end of a bridge's own scheduled link into Event 2, whose drops the watcher has to forget and to save."""

    async def begun(self):
        self.schedule(BRIDGE, EVENT_2)
        await self.tick("19:45")
        self.assertEqual(set(self.linked(BRIDGE)), {EVENT_2})
        self.good = {name: getattr(self.store, name) for name in ("bridge_back", "bridge_dropped")}

    def fails_at(self, name, count):
        """The write of that name fails the ``count``th time from now, and only then."""
        left, write = [count], self.good[name]

        def once(*args):
            left[0] -= 1
            if not left[0]:
                raise sqlite3.OperationalError("disk full")
            return write(*args)

        setattr(self.store, name, once)

    async def test_a_drop_for_the_target_that_cant_be_forgotten_before_or_after_is_tried_again(self):
        await self.begun()
        self.dial(EVENT_2, NET)
        await self.watch("19:50")
        await self.watch("19:51")
        self.assertEqual(self.out(), [(EVENT_2, EVENT_2, NET)])
        for count in (1, 2):
            self.fails_at("bridge_back", count)
            with self.assertLogs("asl_rm", "ERROR"):
                await self.tick("21:00")
            self.assertEqual((self.sent, self.linked(BRIDGE), len(self.store.runs())), ([], {}, 1))
        await self.tick("21:00:10")
        self.assertEqual((self.sent, self.store.runs(), self.out()), ([RETURNS], [], []))
        self.drop(EVENT_2, NET)
        await self.watch("21:01")
        self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([], {HUB}))

    async def test_a_drop_for_home_that_cant_be_saved_is_tried_again_before_the_run_is_over(self):
        await self.begun()
        self.dial(HUB, STATEWIDE)
        self.fails_at("bridge_dropped", 1)
        with self.assertLogs("asl_rm", "ERROR"):
            await self.tick("21:00")
        self.assertEqual((self.sent, self.out(), len(self.store.runs())), ([f"{BRIDGE} ilink 11 {EVENT_2}"], [], 1))
        await self.tick("21:00:10")
        self.assertEqual((self.sent, self.out(), self.store.runs()), ([], OUT_FOR_STATEWIDE, []))
        self.drop(HUB, STATEWIDE)
        await self.watch("21:01")
        self.assertEqual(self.sent, [RETURNS])


class WithoutABridgeTests(RunnerCase):
    async def test_a_change_goes_the_same_way_with_nothing_kept_or_saved(self):
        self.assertIsNone(self.engine.bridge_watch)
        for verb, args, sent in (("link", (HUB, STATEWIDE), [f"{HUB} ilink 13 {STATEWIDE}"]),
                                 ("undo", ("ada",), [f"{HUB} ilink 11 {STATEWIDE}"])):
            self.sent.clear()
            outcome = await self.engine.verbs.carry_out(lambda: getattr(self.engine.verbs, verb)(*args), "ada")
            self.assertEqual((outcome.ok, self.sent, outcome.change.keeps, outcome.change.takes_out), (True, sent, [], []))
        self.assertEqual((self.store.bridge_drops(), self.store.bridge_keeps()), ([], []))


if __name__ == "__main__":
    unittest.main()
