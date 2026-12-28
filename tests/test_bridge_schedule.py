"""A bridge's own scheduled link into one of our hubs (#320, spec #315).

The scheduled link runner and the bridge watcher on one fake network and the test's clock, with the bridge 1988 dialed
into the hub and Event 1 on its guest's net: ``tick`` is the runner's round and ``watch`` the watcher's. Windows run
Sunday 19:45 to 21:00 unless a test says otherwise.
"""

import asyncio
import json
import unittest
from dataclasses import replace

from test_bridge_dial_first import Http
from test_bridge_kept import KeptCase
from test_bridge_watch import BRIDGE, NET, BridgeCase
from test_hub_schedule import HubScheduleCase
from test_scheduled_link_end import EndCase
from test_scheduled_links import (
    CANYON, EVENT_1, EVENT_2, EVENT_GUEST, HUB, PARTNER_HUB, STATEWIDE, SUNDAY, SiteCase, at,
)

from asl_rm.config import NodeConfig
from asl_rm.scheduled_links import ScheduledLink


class ScheduleCase(Http, BridgeCase):
    async def again(self):
        """The network as a test finds it, for the next subtest."""
        await self.engine.close()
        self.__dict__.pop("client", None)
        await self.asyncSetUp()

    def outcome(self, link):
        """Where the bridge is, what the list says of its scheduled link, and the ⚠s."""
        return set(self.linked(BRIDGE)), self.result(link), self.flags()


class WindowTests(ScheduleCase):
    async def test_it_moves_from_its_own_node_and_goes_home_in_the_mode_it_had(self):
        self.drop(BRIDGE, HUB)
        self.dial(BRIDGE, HUB, mode="Monitor", permanent=False)
        link = self.schedule(BRIDGE, EVENT_2)
        await self.tick("19:45")
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 12 {EVENT_2}", f"{BRIDGE} ilink 11 {HUB}"])
        self.assertEqual(self.linked(BRIDGE), {EVENT_2: ("OUT", "Monitor", True)})
        await self.tick("20:59:50")
        self.assertEqual(self.sent, [])
        await self.tick("21:00")
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {EVENT_2}", f"{BRIDGE} ilink 2 {HUB}"])
        self.assertEqual(self.linked(BRIDGE), {HUB: ("OUT", "Monitor", False)})
        self.assertEqual(self.outcome(link), ({HUB}, "ended, back on Hub", {}))
        await self.watch()
        self.assertEqual((self.sent, self.out()), ([], []))

    async def test_a_hub_that_dialed_it_drops_it_itself_and_the_bridge_dials_home(self):
        self.drop(BRIDGE, HUB)
        self.dial(HUB, BRIDGE)
        self.on_send = lambda command, local: "Error: busy" if local == HUB else None
        self.schedule(BRIDGE, EVENT_2)
        await self.tick("19:45")
        self.assertEqual(set(self.linked(BRIDGE)), {HUB, EVENT_2})
        self.on_send = None
        await self.tick("19:45:10")  # only the end that dialed a permanent link stops redialing it
        self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([f"{HUB} ilink 11 {BRIDGE}"], {EVENT_2}))
        await self.tick("21:00")
        self.assertEqual(self.linked(BRIDGE), {HUB: ("OUT", "Transceive", True)})

    async def test_one_someone_moved_by_hand_stays_where_they_put_it(self):
        for verb, body, where, told in (
                ("add", {"node": PARTNER_HUB, "target": BRIDGE}, {PARTNER_HUB}, "so it was left on Valley Hub"),
                ("disconnect", {"node": BRIDGE}, set(), "so it was left with no link it dialed")):
            with self.subTest(verb=verb):
                await self.again()
                link = self.schedule(BRIDGE, EVENT_2)
                await self.tick("19:45")
                await self.verb(verb, **body)
                await self.tick("21:00")
                self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([], where))
                self.assertIn(told, self.result(link))

    async def test_a_bridge_in_no_hub_is_in_none_again(self):
        self.drop(BRIDGE, HUB)
        link = self.schedule(BRIDGE, EVENT_2)
        await self.tick("19:45")
        self.assertEqual(set(self.linked(BRIDGE)), {EVENT_2})
        await self.tick("21:00")
        self.assertEqual(self.outcome(link), (set(), "ended, with no link to put back", {}))

    async def test_an_asterisk_restart_leaves_it_on_its_startup_link(self):
        link = self.schedule(BRIDGE, EVENT_2)
        await self.tick("19:45")
        self.drop(BRIDGE, EVENT_2)
        self.dial(BRIDGE, HUB)
        await self.watch()
        await self.tick("21:00")
        self.assertEqual(self.sent, [])
        self.assertEqual(self.outcome(link), ({HUB}, "DMR Bridge had already left Event 2, so it was left on Hub", {}))


class WaitTests(ScheduleCase):
    """The target links out at the start: Event 1 is on its guest's net."""

    WAITS = f"Event 1 is linked out to {EVENT_GUEST}, so DMR Bridge can't join it until that link ends"

    async def test_it_stays_where_it_is_past_the_usual_two_minutes_and_moves_once_that_link_ends(self):
        link = self.schedule(BRIDGE, EVENT_1)
        for clock in ("19:45", "19:46", "20:10"):
            await self.tick(clock)
            self.assertEqual((self.sent, set(self.linked(BRIDGE)), self.flags()), ([], {HUB}, {}))
        self.assertIn(self.WAITS, self.engine.link_runner.waits_for(self.store.get(link.id)))
        self.assertEqual(self.entries(), [("scheduled link start wait", BRIDGE, EVENT_1, "done")])  # told once
        self.drop(EVENT_1, EVENT_GUEST)
        await self.tick("20:10:10")
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 13 {EVENT_1}", f"{BRIDGE} ilink 11 {HUB}"])
        self.assertEqual(self.engine.link_runner.waits_for(self.store.get(link.id)), "")
        await self.tick("21:00")
        self.assertEqual(self.outcome(link), ({HUB}, "ended, back on Hub", {}))

    async def test_nobody_was_asked_so_no_choice_is_saved_and_nothing_sent(self):
        # Its Link to would warn, and a Yes would keep it in there (#318).
        link = self.schedule(BRIDGE, EVENT_1)
        for clock in ("19:45", "19:50"):
            await self.tick(clock)
            self.assertEqual((self.sent, self.engine.bridge_watch.keeps(), set(self.linked(BRIDGE))), ([], [], {HUB}))
        self.assertTrue(self.store.get(link.id).waiting)

    async def test_a_hub_elsewhere_that_is_not_answering_is_no_reason_not_to_wait(self):
        self.schedule(BRIDGE, EVENT_1)
        self.silence(PARTNER_HUB)  # it may have the bridge, which on its own would have the start skipped in two minutes
        await self.tick("19:45")
        await self.tick("19:50")
        self.silence()
        self.drop(EVENT_1, EVENT_GUEST)
        await self.tick("19:50:10")
        self.assertEqual((set(self.linked(BRIDGE)), self.flags()), ({EVENT_1}, {}))

    async def test_a_link_out_made_as_the_start_is_planned_makes_it_wait(self):
        self.drop(EVENT_1, EVENT_GUEST)
        self.schedule(BRIDGE, EVENT_1)
        watch, keeps_out = self.engine.bridge_watch, self.engine.bridge_watch.keeps_out

        async def then_dialed(*args):
            found = await keeps_out(*args)
            if EVENT_GUEST not in self.linked(EVENT_1):
                self.dial(EVENT_1, EVENT_GUEST)
            return found

        watch.keeps_out = then_dialed
        await self.tick("19:45")
        self.assertEqual((self.sent, watch.keeps(), set(self.linked(BRIDGE)), self.flags()), ([], [], {HUB}, {}))

    async def test_a_target_joined_to_a_hub_that_links_out_makes_it_wait_too(self):
        self.dial(EVENT_2, EVENT_1)
        link = self.schedule(BRIDGE, EVENT_2)
        await self.tick("19:45")
        await self.tick("19:55")
        self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([], {HUB}))
        self.assertIn(f"Event 2 is joined to Event 1, which is linked out to {EVENT_GUEST}",
                      self.engine.link_runner.waits_for(self.store.get(link.id)))

    async def test_a_window_that_closes_first_is_skipped_with_the_reason_and_the_flag(self):
        link = self.schedule(BRIDGE, EVENT_1)
        await self.tick("19:45")
        await self.tick("20:59:50")
        self.assertEqual(self.flags(), {})
        await self.tick("21:00")
        self.assertEqual((self.sent, set(self.linked(BRIDGE)), self.store.runs()), ([], {HUB}, []))
        why = f"skipped: {self.WAITS}. Its window closed first (Sun Jan 17, 19:45"
        self.assertIn(why, self.result(link))
        self.assertIn(why, self.flags()[BRIDGE])
        self.assertEqual(self.entries()[-1], ("scheduled link start", BRIDGE, EVENT_1, "refused"))
        await self.tick("21:00:10")
        self.assertEqual(len(self.entries()), 2)

    async def test_a_restart_goes_on_waiting(self):
        link = self.schedule(BRIDGE, EVENT_1)
        await self.tick("19:45")
        await self.restart()
        await self.tick("20:10")
        self.assertEqual((self.sent, self.flags()), ([], {}))
        self.drop(EVENT_1, EVENT_GUEST)
        await self.restart()
        await self.tick("20:20")
        self.assertEqual((set(self.linked(BRIDGE)), self.flags()), ({EVENT_1}, {}))
        await self.tick("21:00")
        self.assertEqual(self.outcome(link), ({HUB}, "ended, back on Hub", {}))

    async def test_a_restart_past_the_window_says_why_it_was_skipped(self):
        link = self.schedule(BRIDGE, EVENT_1)
        await self.tick("19:45")
        await self.restart()
        await self.tick("21:30")
        self.assertIn("skipped: an outside link kept DMR Bridge out of Event 1. Its window closed first", self.result(link))

    async def test_a_hub_that_stops_answering_while_it_waits_costs_nothing(self):
        self.schedule(BRIDGE, EVENT_1)
        await self.tick("19:45")
        self.silence(EVENT_1)
        await self.tick("20:00")
        self.silence()
        self.drop(EVENT_1, EVENT_GUEST)
        await self.tick("20:00:10")
        self.assertEqual((set(self.linked(BRIDGE)), self.flags()), ({EVENT_1}, {}))

    async def test_a_start_missed_while_the_dashboard_was_stopped_is_as_for_a_repeater(self):
        self.drop(EVENT_1, EVENT_GUEST)
        link = self.schedule(BRIDGE, EVENT_1)
        await self.tick("19:50")
        self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([], {HUB}))
        self.assertIn("the dashboard wasn't running at its start time", self.result(link))

    async def test_a_database_from_before_opens_with_nothing_waiting(self):
        link = self.schedule(BRIDGE, EVENT_1)
        with self.store._db:
            self.store._db.execute("ALTER TABLE links DROP COLUMN waits")
        await self.restart()
        self.assertFalse(self.store.get(link.id).waiting)
        await self.tick("19:45")
        self.assertTrue(self.store.get(link.id).waiting)

    async def test_pausing_it_ends_the_wait(self):
        link = self.schedule(BRIDGE, EVENT_1)
        await self.tick("19:45")
        self.store.set_enabled(link.id, False, self.now)
        self.assertEqual(self.engine.link_runner.waits_for(self.store.get(link.id)), "")
        self.store.set_enabled(link.id, True, self.now)
        self.drop(EVENT_1, EVENT_GUEST)
        await self.tick("20:00")
        self.assertEqual((self.sent, self.flags()), ([], {}))

    async def test_an_edit_that_leaves_that_start_in_place_keeps_it_waiting(self):
        for changes in ({"name": "Renamed"}, {"end": "22:00"}, {"days": [SUNDAY, 2]}, {"owner": "op"}):
            with self.subTest(**changes):
                await self.again()
                self.auth.update_user("op", "operator", [BRIDGE, HUB, EVENT_1])
                link = self.schedule(BRIDGE, EVENT_1)
                await self.tick("19:45")
                self.store.update(replace(self.store.get(link.id), **changes), at("20:00"))
                await self.tick("20:00:10")
                self.assertIn(self.WAITS, self.engine.link_runner.waits_for(self.store.get(link.id)))
                self.assertEqual((self.sent, len(self.entries()), self.flags()), ([], 1, {}))  # no new wait to tell of
                self.drop(EVENT_1, EVENT_GUEST)
                await self.tick("20:10")
                self.assertEqual(set(self.linked(BRIDGE)), {EVENT_1})
                [run] = self.store.runs()
                self.assertEqual((run.name, run.owner, run.ends), (changes.get("name", "Sunday Net"), changes.get("owner", "ada"),
                                                                   at(changes.get("end", "21:00"))))
                await self.tick(changes.get("end", "21:00"))
                self.assertEqual(self.outcome(link), ({HUB}, "ended, back on Hub", {}))

    async def test_one_that_takes_that_start_away_ends_the_wait(self):
        for changes in ({"start": "19:50"}, {"days": [2]}, {"target": EVENT_2}, {"node": CANYON}, {"end": "19:55"}):
            with self.subTest(**changes):
                await self.again()
                link = self.schedule(BRIDGE, EVENT_1)
                await self.tick("19:45")
                self.store.update(replace(self.store.get(link.id), **changes), at("20:00"))
                self.assertEqual(self.engine.link_runner.waits_for(self.store.get(link.id)), "")
                self.drop(EVENT_1, EVENT_GUEST)
                await self.tick("20:00:10")
                await self.tick("21:00")
                self.assertEqual((self.sent, self.outcome(link)), ([], ({HUB}, "", {})))

    async def test_brought_there_by_hand_meanwhile_it_is_left_and_nothing_says_it_was_there_before(self):
        link = self.schedule(BRIDGE, EVENT_1)
        await self.tick("19:45")
        await self.verb("add", node=EVENT_1, target=BRIDGE, say_who_calls=True)
        await self.tick("20:00")
        self.assertEqual(self.outcome(link), ({EVENT_1}, "already in place, nothing sent", {}))
        await self.tick("21:00")
        self.assertEqual((self.sent, self.outcome(link)),
                         ([], ({EVENT_1}, "DMR Bridge was on Event 1 without this scheduled link, so it was left there", {})))

    async def test_a_bridge_out_of_the_target_itself_goes_back_there_and_is_left(self):
        self.dial(HUB, STATEWIDE)
        await self.watch()
        link = self.schedule(BRIDGE, HUB)
        await self.tick("19:45")
        self.drop(HUB, STATEWIDE)
        await self.tick("20:00")
        self.assertIn("DMR Bridge is on its way back to Hub", self.engine.link_runner.waits_for(self.store.get(link.id)))
        await self.watch()
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 13 {HUB}"])
        await self.tick("20:00:10")
        self.assertEqual(self.outcome(link), ({HUB}, "already in place, nothing sent", {}))
        await self.tick("21:00")
        self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([], {HUB}))

    async def test_it_does_not_cut_short_another_end_on_the_target(self):
        # A start on a hub forces the ends there, so that it finds the links put back. One that waits must not.
        self.schedule(EVENT_1, STATEWIDE, "19:30", "20:30", name="Event Net")
        self.schedule(BRIDGE, EVENT_1)
        await self.tick("19:30")
        await self.tick("19:45")
        self.assertIn(f"Event 1 is linked out to {STATEWIDE}", self.details()[-1])
        self.now = at("20:30")  # nobody has listened, so it isn't known to be quiet
        self.engine.ear._since.clear()
        await self.engine.link_runner.tick(self.now)
        self.assertIn(STATEWIDE, self.linked(EVENT_1))


class OutTests(ScheduleCase):
    """The bridge is out of a hub for an outside link as the window starts or ends."""

    async def test_out_of_the_target_during_the_window_it_goes_back_there_and_home_at_the_end(self):
        link = self.schedule(BRIDGE, EVENT_2)
        await self.tick("19:45")
        self.dial(EVENT_2, NET)
        await self.watch("20:00")
        self.assertEqual(self.linked(BRIDGE), {})
        self.drop(EVENT_2, NET)
        await self.watch("20:10")
        self.assertEqual(set(self.linked(BRIDGE)), {EVENT_2})
        await self.tick("21:00")
        self.assertEqual(self.outcome(link), ({HUB}, "ended, back on Hub", {}))

    async def test_still_out_of_the_target_at_the_end_it_goes_home_and_its_drop_is_forgotten(self):
        for restarts in (False, True):
            with self.subTest(restarts=restarts):
                await self.again()
                link = self.schedule(BRIDGE, EVENT_2)
                await self.tick("19:45")
                self.dial(EVENT_2, NET)
                await self.watch("20:00")
                if restarts:
                    await self.restart()
                await self.tick("21:00")
                self.assertEqual((self.sent, self.out()), ([f"{BRIDGE} ilink 13 {HUB}"], []))
                self.assertEqual(self.outcome(link), ({HUB}, "ended, back on Hub", {}))
                self.drop(EVENT_2, NET)
                await self.watch("21:01")
                self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([], {HUB}))

    async def test_out_of_the_target_with_no_hub_before_it_stays_in_none(self):
        self.drop(BRIDGE, HUB)
        link = self.schedule(BRIDGE, EVENT_2)
        await self.tick("19:45")
        self.dial(EVENT_2, NET)
        await self.watch("20:00")
        await self.tick("21:00")
        self.assertEqual((self.outcome(link), self.out()), ((set(), "ended, with no link to put back", {}), []))
        self.drop(EVENT_2, NET)
        await self.watch("21:01")
        self.assertEqual((self.sent, self.linked(BRIDGE)), ([], {}))

    async def test_moved_by_hand_while_it_was_out_it_stays_there(self):
        link = self.schedule(BRIDGE, EVENT_2)
        await self.tick("19:45")
        self.dial(EVENT_2, NET)
        await self.watch("20:00")
        self.dial(BRIDGE, PARTNER_HUB)  # at the console, so the watcher keeps its drop until the net ends
        await self.tick("21:00")
        self.assertEqual((self.sent, self.outcome(link)), ([], (
            {PARTNER_HUB}, "DMR Bridge had already left Event 2, so it was left on Valley Hub", {})))

    async def test_moved_by_hand_and_out_of_that_hub_at_the_end_it_is_left_to_go_back_there(self):
        link = self.schedule(BRIDGE, EVENT_2)
        await self.tick("19:45")
        await self.verb("add", node=PARTNER_HUB, target=BRIDGE)
        self.dial(PARTNER_HUB, NET)
        await self.watch("20:00")
        await self.tick("21:00")
        self.assertEqual((self.sent, self.outcome(link)), ([], (
            set(), "DMR Bridge had already left Event 2, so it was left on Valley Hub", {})))
        self.assertEqual(self.out(), [(PARTNER_HUB, PARTNER_HUB, NET)])

    async def test_out_at_the_start_it_goes_back_to_the_hub_it_was_to_return_to_in_the_mode_it_had(self):
        for still_out in (False, True):
            with self.subTest(still_out=still_out):
                await self.again()
                self.drop(BRIDGE, HUB)
                self.dial(BRIDGE, HUB, mode="Monitor", permanent=False)
                self.dial(HUB, STATEWIDE)
                await self.watch()
                link = self.schedule(BRIDGE, EVENT_2)
                await self.tick("19:45")
                self.assertEqual((set(self.linked(BRIDGE)), self.out()), ({EVENT_2}, []))
                if not still_out:
                    self.drop(HUB, STATEWIDE)
                await self.watch("20:00")
                await self.tick("21:00")
                if still_out:
                    self.assertEqual((self.sent, self.out()), ([f"{BRIDGE} ilink 11 {EVENT_2}"], [(HUB, HUB, STATEWIDE)]))
                    self.drop(HUB, STATEWIDE)
                    await self.watch("21:10")
                self.assertEqual(self.linked(BRIDGE), {HUB: ("OUT", "Monitor", False)})
                self.assertEqual(self.flags(), {})
                self.assertIn("Hub", self.result(link))

    async def test_a_hub_it_goes_home_to_that_links_out_gets_it_back_when_that_link_ends(self):
        link = self.schedule(BRIDGE, EVENT_2)
        await self.tick("19:45")
        self.dial(HUB, STATEWIDE)
        await self.watch("20:00")
        await self.tick("21:00")
        self.assertEqual((self.sent, self.out()), ([f"{BRIDGE} ilink 11 {EVENT_2}"], [(HUB, HUB, STATEWIDE)]))
        self.assertEqual(self.outcome(link), (set(), f"ended, and DMR Bridge goes back to Hub once Hub is no longer "
                                                     f"linked to {STATEWIDE}", {}))
        self.assertEqual(self.store.runs(), [])
        await self.watch("21:05")
        self.assertEqual(self.sent, [])
        self.drop(HUB, STATEWIDE)
        await self.restart()
        await self.watch("21:10")
        self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([f"{BRIDGE} ilink 13 {HUB}"], {HUB}))

    async def test_a_home_hub_that_is_not_answering_at_the_end_is_waited_for(self):
        self.schedule(BRIDGE, EVENT_2)
        await self.tick("19:45")
        self.silence(HUB)
        await self.tick("21:00")
        self.assertEqual(self.linked(BRIDGE), {})
        self.silence()
        await self.tick("21:00:10")
        self.assertEqual(set(self.linked(BRIDGE)), {HUB})

    async def test_a_start_that_fails_while_it_is_out_leaves_it_to_go_back(self):
        self.dial(HUB, STATEWIDE)
        await self.watch()
        self.schedule(BRIDGE, EVENT_2)
        self.on_send = lambda command, local: "Error: no" if command.endswith(f"13 {EVENT_2}") else None
        await self.tick("19:45")
        self.assertEqual((self.linked(BRIDGE), self.out()), ({}, [(HUB, HUB, STATEWIDE)]))
        self.on_send = None
        self.drop(HUB, STATEWIDE)
        await self.watch("19:50")
        self.assertEqual(set(self.linked(BRIDGE)), {HUB})


class KeptInTests(KeptCase):
    """Someone kept the bridge in for one outside link (#317)."""

    async def test_kept_in_at_home_it_moves_and_the_choice_ends_with_that(self):
        await self.kept()
        await self.stays()
        self.schedule(BRIDGE, EVENT_2)
        await self.tick("19:45")
        self.assertEqual(self.in_hub(), {EVENT_2})
        await self.watch("19:46")
        await self.tick("21:00")
        self.assertEqual((self.sent, self.out()), ([f"{BRIDGE} ilink 11 {EVENT_2}"], [(HUB, HUB, STATEWIDE)]))
        self.drop(HUB, STATEWIDE)
        await self.watch("21:10")
        self.assertEqual(self.in_hub(), {HUB})

    async def test_kept_in_at_home_it_stays_when_the_start_fails(self):
        await self.kept()
        await self.stays()
        self.schedule(BRIDGE, EVENT_2)
        self.on_send = lambda command, local: "Error: no" if command.endswith(f"13 {EVENT_2}") else None
        await self.tick("19:45")
        await self.stays("19:50")

    async def test_kept_in_the_target_during_the_window_it_goes_home_all_the_same(self):
        self.schedule(BRIDGE, EVENT_2)
        await self.tick("19:45")
        await self.kept(node=EVENT_2, target=NET)
        await self.watch("20:00")
        self.assertEqual((self.sent, self.in_hub()), ([], {EVENT_2}))
        await self.tick("21:00")
        self.assertEqual(self.in_hub(), {HUB})
        self.assertEqual(self.engine.bridge_watch.keeps(), [])


class StopTests(ScheduleCase):
    async def test_a_stop_before_or_after_any_command_loses_nothing(self):
        for sent_first in (True, False):
            for stop_at in range(4):
                with self.subTest(sent_first=sent_first, stop_at=stop_at):
                    await self.again()
                    link = self.schedule(BRIDGE, EVENT_2)
                    count = 0

                    def stopping():
                        send = self.engine._run_command

                        async def stop(command, local):
                            nonlocal count
                            if " ilink " not in command:
                                return await send(command, local)
                            count += 1
                            if count == stop_at + 1:
                                if sent_first:
                                    await send(command, local)
                                raise asyncio.CancelledError
                            return await send(command, local)

                        self.engine._run_command = stop

                    stopping()
                    for clock in ("19:45", "19:45:10", "21:00", "21:00:10"):
                        try:
                            await self.tick(clock)
                        except asyncio.CancelledError:
                            await self.restart()
                            stopping()
                            await self.tick(clock)
                        await self.engine.bridge_watch.tick(self.now)
                        self.assertEqual(set(self.linked(BRIDGE)), {EVENT_2 if clock < "21" else HUB})
                    self.assertEqual((self.result(link), self.flags(), self.out()), ("ended, back on Hub", {}, []))

    async def test_a_start_cut_short_before_the_hub_that_dialed_it_dropped_it_goes_on(self):
        self.drop(BRIDGE, HUB)
        self.dial(HUB, BRIDGE)
        self.schedule(BRIDGE, EVENT_2)
        send = self.engine._run_command

        async def stop(command, local):
            if local == HUB and " ilink 11 " in command:
                raise asyncio.CancelledError
            return await send(command, local)

        self.engine._run_command = stop
        with self.assertRaises(asyncio.CancelledError):
            await self.tick("19:45")
        await self.restart()
        await self.tick("19:45:10")
        self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([f"{HUB} ilink 11 {BRIDGE}"], {EVENT_2}))
        await self.tick("21:00")
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {EVENT_2}", f"{BRIDGE} ilink 13 {HUB}"])

    async def test_a_start_cut_short_waits_when_the_target_has_linked_out_since(self):
        self.schedule(BRIDGE, EVENT_2)

        async def stop(*_args):
            raise asyncio.CancelledError

        self.engine.verbs._send_change = stop
        with self.assertRaises(asyncio.CancelledError):
            await self.tick("19:45")
        await self.restart()
        self.dial(EVENT_2, NET)
        await self.tick("19:50")
        self.assertEqual((self.sent, set(self.linked(BRIDGE)), self.flags()), ([], {HUB}, {}))
        self.drop(EVENT_2, NET)
        await self.tick("20:00")
        self.assertEqual(set(self.linked(BRIDGE)), {EVENT_2})
        await self.tick("21:00")
        self.assertEqual((set(self.linked(BRIDGE)), self.flags()), ({HUB}, {}))


class PauseTests(EndCase, BridgeCase):
    """The end waits for a pause, as for a repeater (test_scheduled_link_end.py)."""

    async def test_it_waits_for_two_minutes_without_a_key_up_on_the_target(self):
        await self.begin(BRIDGE, EVENT_2)
        self.talks("20:50", "21:03", EVENT_2, STATEWIDE)
        self.dial(STATEWIDE, EVENT_2)
        await self.ends_at(BRIDGE, EVENT_2, "21:05")
        self.assertEqual(set(self.linked(BRIDGE)), {HUB})

    async def test_after_ten_minutes_only_its_digital_side_holds_it(self):
        await self.begin(BRIDGE, EVENT_2)
        self.dial(STATEWIDE, EVENT_2)
        self.talks("20:50", "21:30", EVENT_2, STATEWIDE)
        self.talks("20:50", "21:12", BRIDGE)
        await self.ends_at(BRIDGE, EVENT_2, "21:14")
        self.assertIn(("wait", "no pause came within 10 minutes, so now waiting for 2 minutes with no key-ups on "
                               "DMR Bridge's digital side"), self.told())

    async def test_out_of_the_target_there_is_nobody_to_wait_for(self):
        await self.begin(BRIDGE, EVENT_2)
        self.dial(EVENT_2, NET)
        await self.watch()
        self.talks("20:50", "21:30", EVENT_2, NET)
        await self.until("21:00")
        self.assertEqual(set(self.linked(BRIDGE)), {HUB})


class BridgeSiteCase(BridgeCase, HubScheduleCase):
    """The dialog's routes and the pages' live connection, with the bridge on the site."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.auth.create_user("sue", "long-password", "operator", [BRIDGE, EVENT_2])
        self.tokens["sue"] = self.auth.create_session(self.auth.get_user("sue"))

    async def save(self, user="ada", **changes):
        return await super().save(user, **{"node": BRIDGE, "target": EVENT_2, "alerts": {}, **changes})


class SetupTests(BridgeSiteCase):
    async def test_the_form_offers_it_and_a_saved_one_runs_without_alerts(self):
        _, listed = await self.call("GET")
        self.assertIn(BRIDGE, listed["nodes"])
        for changes in ({}, {"alerts": {"before": {"play": "off"}}, "start": "22:00", "end": "23:00"}):
            status, data = await self.save(**changes)
            self.assertEqual(status, 200, data)
            self.assertEqual({say["play"] for say in data["link"]["alerts"].values()}, {"off"})
            self.assertEqual(data["link"]["waiting"], "")
        response = await self.client.get("/api/scheduled-links/alerts", params={"node": BRIDGE, "target": EVENT_2},
                                         headers=self.cookie("ada"))
        self.assertEqual((await response.json())["alerts"], [])
        await self.tick("19:45")
        self.assertEqual(set(self.linked(BRIDGE)), {EVENT_2})

    async def test_any_target_but_one_of_our_hubs_is_refused(self):
        for target in (STATEWIDE, CANYON, BRIDGE):
            await self.refused("DMR Bridge is a bridge, so it can only be linked to one of our hubs", target=target)
        self.assertEqual((await self.save(target=PARTNER_HUB))[0], 200)
        await self.refused("DMR Bridge is a bridge", node=HUB, target=BRIDGE)

    async def test_an_alert_for_it_is_refused(self):
        for say in ({"play": "standard"}, {"play": "text", "text": "Hello"}, {}):
            await self.refused("DMR Bridge is a bridge, so its scheduled links have no alerts", alerts={"before": say})

    async def test_it_does_not_take_a_hubs_box_to_keep_bridges_in(self):
        await self.refused("only a scheduled link of a hub can keep a bridge in", keep_in=True)
        _, data = await self.save(node=EVENT_2, target=HUB, keep_in=True)
        status, data = await self.call("PUT", f"/{data['link']['id']}", **{**self.NET, "node": BRIDGE, "target": EVENT_2,
                                                                          "alerts": {}})
        self.assertEqual((status, data["link"]["keep_in"]), (200, False))

    async def test_a_repeaters_link_edited_into_a_bridges_loses_its_alerts(self):
        _, data = await self.save(node=CANYON, alerts={"before": {"play": "off"}})
        body = {**self.NET, "node": BRIDGE, "target": EVENT_2}
        del body["alerts"]
        status, data = await self.call("PUT", f"/{data['link']['id']}", **body)
        self.assertEqual((status, {say["play"] for say in data["link"]["alerts"].values()}), (200, {"off"}))

    async def test_two_that_would_move_it_at_once_are_refused(self):
        await self.save(name="First")
        await self.refused('It overlaps "First" (Sun 19:45 to 21:00), which also links DMR Bridge', target=HUB, start="20:30",
                           end="22:00")
        self.assertEqual((await self.save(node=CANYON))[0], 200)  # beside it in one hub is fine
        self.assertEqual((await self.save(target=HUB, start="21:00", end="22:00"))[0], 200)

    async def test_the_list_says_what_a_start_waits_for(self):
        await self.save(target=EVENT_1)
        await self.tick("19:45")
        await self.tick("19:55")
        _, listed = await self.call("GET")
        waiting = listed["links"][0]["waiting"]
        self.assertRegex(waiting, f"^Waiting since Sun Jan 17, 19:45.*: Event 1 is linked out to {EVENT_GUEST}, so DMR "
                                  "Bridge can't join it until that link ends$")


class EditTests(BridgeSiteCase):
    """The link is edited while its start waits for Event 1's outside link to end."""

    async def waiting(self, **changes):
        _, data = await self.save(**{"target": EVENT_1, **changes})
        await self.tick("19:45")
        await self.tick("20:00")
        self.link = data["link"]
        self.body = {**self.NET, "node": BRIDGE, "target": EVENT_1, "alerts": {}, **changes}

    async def edit(self, **changes):
        status, data = await self.call("PUT", f"/{self.link['id']}", **{**self.body, **changes})
        self.assertEqual(status, 200, data)
        logged = [row["detail"] for row in self.log.recent() if row["action"] == "edit scheduled link"]
        return data["link"]["waiting"], logged[0]

    async def test_the_answer_says_it_still_waits_and_the_log_that_it_was_changed(self):
        await self.waiting()
        waiting, logged = await self.edit(name="Renamed")
        self.assertIn("Waiting since Sun Jan 17, 19:45", waiting)
        self.assertEqual(logged, "was Sunday Net · 1988 to 1994 · Sun 19:45 to 21:00; now Renamed · Sun 19:45 to 21:00")

    async def test_the_log_says_that_the_waiting_start_was_dropped_once(self):
        await self.waiting()
        waiting, logged = await self.edit(start="19:30")
        self.assertEqual(waiting, "")
        self.assertTrue(logged.endswith("now Sunday Net · Sun 19:30 to 21:00 · its waiting start was dropped"), logged)
        self.assertNotIn("waiting start", (await self.edit())[1])

    async def test_a_one_time_link_isnt_over_while_its_start_waits(self):
        await self.waiting(date="2027-01-17", days=[])
        self.assertIn("Waiting since", (await self.edit(name="Renamed"))[0])
        status, data = await self.call("PUT", f"/{self.link['id']}", **{**self.body, "start": "19:30"})
        self.assertEqual((status, data["error"]), (400, "that date and time has already passed"))
        self.drop(EVENT_1, EVENT_GUEST)
        await self.tick("20:10")
        self.assertEqual(set(self.linked(BRIDGE)), {EVENT_1})
        self.assertFalse(self.store.get(self.link["id"]).enabled)


class RightsTests(BridgeSiteCase):
    async def test_saving_takes_the_rights_of_its_link_to(self):
        self.assertEqual((await self.save("sue"))[0], 200)
        self.assertEqual((await self.save("sue", target=EVENT_1, start="22:00", end="23:00"))[0], 403)  # not that hub
        self.assertEqual((await self.save("op", target=HUB, start="22:00", end="23:00"))[0], 403)  # nor "op" the bridge
        _, listed = await self.call("GET", user="sue")
        self.assertEqual(listed["nodes"], [EVENT_2, BRIDGE])

    async def test_the_owner_must_be_allowed_on_the_hub_it_leaves_or_was_to_go_back_to(self):
        for out in (False, True):
            with self.subTest(out=out):
                self.now = at("19:00")
                self.store.add(ScheduledLink("Net", BRIDGE, EVENT_2, "19:45", "21:00", [SUNDAY], "sue"), self.now)
                if out:
                    self.dial(HUB, STATEWIDE)
                    await self.watch()
                await self.tick("19:45")
                self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([], set() if out else {HUB}))
                self.assertIn(f"skipped: sue may not control {HUB}", self.store.links()[-1].last_result)

    async def test_rights_lost_while_it_waits_have_it_skipped(self):
        self.auth.create_user("bea", "long-password", "operator", [BRIDGE, HUB, EVENT_1])
        link = self.schedule(BRIDGE, EVENT_1, owner="bea")
        await self.tick("19:45")
        self.auth.delete_user("bea")
        await self.tick("20:00")
        self.assertIn("skipped: the account bea was removed", self.result(link))


class PublicTests(BridgeSiteCase):
    async def test_the_hubs_line_says_it_is_to_start_while_it_waits_and_nobody_is_told_of_the_bridge(self):
        await self.save(target=EVENT_1)
        await self.clock_at("19:45")
        await self.clock_at("20:15")
        _socket, told = await self.open()
        message = told[-1]
        self.assertEqual(message["data"][EVENT_1]["upcoming"][0]["start"], at("19:45"))
        self.assertEqual(message["nodes"], {})
        self.assertNotIn(BRIDGE, json.dumps(message))
        self.drop(EVENT_1, EVENT_GUEST)
        await self.clock_at("20:15:10")
        message = (await self.so_far(_socket))[-1]
        self.assertEqual((message["data"][EVENT_1]["now"]["name"], message["nodes"]), ("Sunday Net", {}))


class NoBridgeTests(HubScheduleCase):
    async def test_a_site_without_a_bridge_is_offered_what_it_was(self):
        _, listed = await self.call("GET")
        self.assertEqual(listed["nodes"], [HUB, EVENT_1, EVENT_2, PARTNER_HUB, "1990", "1991", CANYON, "1996"])
        # A repeater goes into a hub that links out as before, at once.
        self.assertEqual((await self.save())[0], 200)
        await self.tick("19:45")
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})


class NoRolesTests(SiteCase):
    def site_nodes(self):
        return [NodeConfig(node="1998", host="demo", port=0, user="demo", password="")]

    async def test_a_site_without_roles_has_none_and_a_saved_one_sends_nothing(self):
        self.assertEqual((await self.save(node="1998", target="1999"))[0], 404)
        self.assertEqual((await self.call("GET"))[0], 404)
        self.schedule("1998", "1999")
        await self.tick("19:45")
        await self.tick("21:00")
        self.assertEqual((self.engine.bridge_watch, self.sent, self.store.runs()), (None, [], []))


if __name__ == "__main__":
    unittest.main()
