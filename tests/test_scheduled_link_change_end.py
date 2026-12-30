"""Change end for one running scheduled link (#366, spec #364): its end is moved, sooner or later, for this window only.

The route of the Scheduled links dialog and the runner on one fake network and the test's clock. Windows run Sunday
19:45 to 21:00 unless a test says otherwise.
"""

import asyncio
import contextlib
import json
import sqlite3
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from asl_rm.link_ends import link_ends
from asl_rm.schedule import Job
from asl_rm.scheduled_links import LEAVING
from asl_rm.scheduled_links_runner import EndRefused
from test_bridge_kept_schedule import KeepCase
from test_bridge_watch import BRIDGE
from test_hub_schedule import HubScheduleCase
from test_link_alerts import LEAVES, LEFT, AlertCase
from test_link_ends import LinkEndCase, zone
from test_run_summaries import RunCase
from test_scheduled_link_end_now import QUESTION, EndNowCase
from test_scheduled_link_faults import FaultCase
from test_scheduled_links import (
    CANYON, EVENT_1, EVENT_2, EVENT_GUEST, HUB, MESA, OUTSIDE, RIDGE, STATEWIDE, SUNDAY, at,
)

EVERY_DAY = list(range(7))
NOT_AHEAD = "{} has passed, or is more than 12 hours ahead. Pick a time within the next 12 hours"
TOO_FAR = "that is more than 12 hours ahead. Pick a time within the next 12 hours"


def on_sunday(clock):
    """A time as the log and the page say it: "Sun Jan 17, 21:30 MST"."""
    return f"Sun Jan 17, {clock} {zone()}"


class ChangeEndCase(EndNowCase):
    async def change_end(self, user="ada", run=None, **body):
        """Ask for another end, by ``minutes`` or a ``time``."""
        run = self.store.runs()[0].id if run is None else run
        return await self.call("POST", f"/running/{run}/change-end", user=user, **body)

    async def running(self, *what):
        """These of each run in progress, as the dialog gets them, by node."""
        _, listed = await self.call("GET")
        return {run["node"]: tuple(run[key] for key in what) for run in listed["running"]}

    async def moved(self, clock, day=17, node=CANYON, user="ada", **body):
        """The change is made, and the node's run ends at this time and waits for nothing."""
        [run] = [run.id for run in self.store.runs() if run.node == node]
        status, answer = await self.change_end(user, run, **body)
        self.assertEqual((status, answer.get("ok")), (200, True), answer)
        self.assertEqual((await self.running("ends", "waiting", "ending"))[node], (at(clock, day), False, False))
        return answer["message"]

    async def not_moved(self, why, status=400, user="ada", run=None, **body):
        """Refused with this reason, and nothing is sent, saved or logged as a change."""
        saved, sent, changes = self.store.runs(), list(self.sent), self.changes()
        self.assertEqual(await self.change_end(user, run, **(body or {"minutes": 30})), (status, {"error": why}))
        self.assertEqual((self.store.runs(), self.sent, self.changes()), (saved, sent, changes))

    def changes(self):
        """What the log says of the changes that were made: who, the nodes and from when to when."""
        return [(row["user"], row["node"], row["target"], row["detail"]) for row in reversed(self.log.recent())
                if (row["action"], row["result"]) == ("change scheduled link end", "done")]

    async def stays_until(self, clock, day=17, node=CANYON, target=EVENT_1):
        """Nobody keys up, and the node is on its target up to 10 s before this and not after it."""
        before = datetime.fromtimestamp(at(clock, day) - 10)
        await self.tick(before.strftime("%H:%M:%S"), before.day)
        self.assertEqual((self.sent, target in self.linked(node)), ([], True), "it ended too soon")
        await self.tick(clock, day)
        self.assertNotIn(target, self.linked(node), "it did not end")


class MovedTests(ChangeEndCase):
    async def test_minutes_count_from_the_end_time_and_the_run_ends_at_the_new_one(self):
        link = await self.begin()
        self.assertEqual(await self.moved("21:30", minutes=30), f"Sunday Net now ends {on_sunday('21:30')}")
        self.assertEqual(self.result(link), f"linked until {on_sunday('21:30')}")
        await self.tick("21:00")
        self.assertEqual((self.sent, set(self.linked(CANYON))), ([], {EVENT_1}))
        await self.stays_until("21:30")
        self.assertEqual((set(self.linked(CANYON)), self.store.runs(), self.flags()), ({HUB}, [], {}))
        self.assertEqual(self.result(link), "ended, back on Hub")

    async def test_a_time_is_the_next_time_the_clock_shows_it_sooner_or_later(self):
        for clock in ("20:16", "20:30", "20:59", "21:01", "23:15"):
            with self.subTest(clock):
                await self.engine.close()
                await self.asyncSetUp()
                await self.begin()
                await self.moved(clock, time=clock)
                await self.stays_until(clock)
                self.assertEqual(set(self.linked(CANYON)), {HUB})

    async def test_a_time_past_midnight(self):
        await self.begin()
        await self.moved("00:20", 18, time="00:20")
        await self.stays_until("00:20", 18)

    async def test_the_furthest_ahead_is_twelve_hours(self):
        await self.begin()
        await self.not_moved(NOT_AHEAD.format("08:16"), time="08:16")
        await self.moved("08:15", 18, time="08:15")
        await self.not_moved(TOO_FAR, minutes=1)

    async def test_several_times_in_a_row(self):
        await self.begin()
        await self.moved("21:15", minutes=15)
        await self.moved("22:15", minutes=60)
        await self.moved("20:40", time="20:40")
        await self.moved("20:55", minutes=15)
        await self.stays_until("20:55")

    async def test_the_scheduled_link_and_its_next_window_do_not_change(self):
        link = await self.begin()
        await self.moved("20:30", time="20:30")
        self.assertEqual(self.store.get(link.id).when(), "Sun 19:45 to 21:00")
        await self.stays_until("20:30")
        for clock in ("20:31", "21:00"):  # its window is still open, and doesn't begin again
            await self.tick(clock)
            self.assertEqual(self.sent, [])
        await self.tick("19:45", day=24)
        await self.stays_until("21:00", 24)

    async def test_only_that_run_of_a_net_of_several(self):
        self.schedule(MESA, EVENT_1)
        await self.begin()
        await self.moved("21:15", minutes=15)
        await self.tick("21:00")
        self.assertEqual((set(self.linked(CANYON)), set(self.linked(MESA))), ({EVENT_1}, {HUB}))

    async def test_it_survives_a_restart(self):
        await self.begin()
        await self.moved("21:30", minutes=30)
        await self.restart()
        await self.tick("21:00")
        self.assertEqual((self.sent, set(self.linked(CANYON))), ([], {EVENT_1}))
        await self.stays_until("21:30")

    async def test_two_people_at_once_both_get_theirs(self):
        await self.begin()
        run = self.store.runs()[0].id
        answers = await asyncio.gather(self.change_end("ada", run, minutes=15), self.change_end("op", run, minutes=30))
        self.assertEqual([status for status, _ in answers], [200, 200])
        self.assertEqual(await self.running("ends"), {CANYON: (at("21:45"),)})

    async def test_the_log_says_who_changed_it_from_when_to_when(self):
        await self.begin()
        await self.moved("21:30", user="op", minutes=30)
        self.assertEqual(self.changes(), [("op", CANYON, EVENT_1, f"Sunday Net · was to end {on_sunday('21:00')}; now {on_sunday('21:30')}")])

    async def test_end_now_still_ends_one_that_was_moved(self):
        await self.begin()
        await self.moved("22:00", minutes=60)
        await self.ended()
        self.assertEqual((set(self.linked(CANYON)), self.store.runs()), ({HUB}, []))

    async def test_an_old_link_that_is_still_to_be_dropped_goes_on_being_told(self):
        link = self.schedule(CANYON, EVENT_1)
        self.on_send = lambda command, local: "Error: busy" if command.endswith(f"{HUB} ilink 11 {CANYON}") else None
        await self.tick("19:45")
        told = self.result(link)
        self.assertIn("Dropping that is tried again", told)
        await self.moved("21:30", minutes=30)
        self.assertEqual(self.result(link), told)
        self.on_send = None
        await self.tick("19:45:10")
        self.assertEqual((set(self.linked(CANYON)), self.result(link)), ({EVENT_1}, f"linked until {on_sunday('21:30')}"))


class RequestTests(ChangeEndCase):
    async def test_it_takes_minutes_or_a_time_and_nothing_else(self):
        await self.begin()
        for body, why in (({"minutes": None}, "say how many minutes to add, or a time"),
                          ({"minutes": 15, "time": "21:30"}, "say how many minutes to add, or a time"),
                          ({"ends": at("21:30")}, "say how many minutes to add, or a time"),
                          *(({"minutes": minutes}, "add 1 to 720 minutes") for minutes in (0, -15, 721, 10 ** 400, 1.5, True, "15")),
                          *(({"time": clock}, "pick a time") for clock in ("", "9:30", "24:00", "21:30:00", at("21:30"), ["21:30"]))):
            with self.subTest(body):
                await self.not_moved(why, **body)

    async def test_a_number_that_is_no_run(self):
        for run in ("x", 2 ** 63, 7):
            self.assertEqual((await self.change_end(run=run, minutes=15))[0], 404)


class ClockTests(ChangeEndCase):
    """The clock that a time is on is the dashboard's, as it runs when daylight saving begins and ends."""

    async def asyncSetUp(self):
        try:
            self.zone = ZoneInfo("America/Denver")
        except ZoneInfoNotFoundError:
            self.skipTest("no time zone data")
        await super().asyncSetUp()
        self.engine.link_runner.zone = self.zone

    async def running_at(self, month, day, *clock, later=0):
        """A run from midnight to 11:00 that day, and the time is now this, or ``later`` than that by so many seconds."""
        self.now = datetime(2027, month, day, tzinfo=self.zone).timestamp() - 60
        self.schedule(CANYON, EVENT_1, "00:00", "11:00", days=EVERY_DAY)
        self.now += 60
        self.hear_silence()
        await self.engine.link_runner.tick(self.now)
        self.assertEqual(len(self.store.runs()), 1)
        self.now = datetime(2027, month, day, *clock, tzinfo=self.zone).timestamp() + later

    async def ends_after(self, hours, clock):
        """Asked for this time, it ends this long after now."""
        self.assertEqual((await self.change_end(time=clock))[0], 200)
        self.assertEqual((self.store.runs()[0].ends - self.now) / 3600, hours, clock)

    async def test_an_hour_the_clocks_skip(self):
        await self.running_at(3, 14, 1, 30)  # and 02:00 is 03:00
        await self.ends_after(1, "03:30")
        await self.ends_after(0.25, "01:45")
        await self.not_moved(NOT_AHEAD.format("02:30"), time="02:30")  # not shown that night

    async def test_an_hour_the_clocks_repeat(self):
        await self.running_at(11, 7, 1, 30)  # for the first time
        await self.ends_after(0.25, "01:45")
        await self.ends_after(2, "02:30")
        await self.ends_after(0.5, "01:00")  # the second one
        await self.ends_after(1, "01:30")

    async def test_the_second_time_in_an_hour_the_clocks_repeat(self):
        await self.running_at(11, 7, 1, 30, later=3600)
        await self.ends_after(0.25, "01:45")
        await self.not_moved(NOT_AHEAD.format("01:15"), time="01:15")


class WaitTests(LinkEndCase, ChangeEndCase):
    """The new end waits for a pause as the old one would."""

    async def test_one_that_waits_is_linked_again_until_its_new_end_and_nothing_of_the_wait_is_left(self):
        link = await self.begin(CANYON, EVENT_1)
        self.talks("20:50", "21:10", EVENT_1, EVENT_GUEST)
        await self.until("21:09:40")
        self.assertIn("waiting", self.result(link))
        await self.moved("21:30", time="21:30")
        self.assertEqual(self.result(link), f"linked until {on_sunday('21:30')}")
        told = link_ends(self.engine.link_runner, self.now)[CANYON][EVENT_1]
        self.assertEqual((told["phase"], told["ends"], told["latest"]), ("linked", at("21:30"), at("00:30", 18)))
        await self.ends_at(CANYON, EVENT_1, "21:30")  # quiet since 21:10, which would have ended it at 21:13
        self.assertEqual([action for action, _ in self.told()], ["wait", "end", "end"])

    async def test_minutes_count_from_now_once_the_end_time_has_passed(self):
        await self.begin(CANYON, EVENT_1)
        self.talks("20:50", "21:30", EVENT_1, EVENT_GUEST)
        await self.until("21:10:20")
        await self.moved("21:25:20", minutes=15)
        self.talks("21:30", "21:40", EVENT_1, EVENT_GUEST)
        await self.ends_at(CANYON, EVENT_1, "21:43")
        self.assertEqual([action for action, _ in self.told()], ["wait", "wait", "end", "end"])

    async def test_in_the_seconds_before_the_loop_sees_that_the_end_time_has_passed_they_count_from_now_too(self):
        await self.begin(CANYON, EVENT_1)
        await self.until("20:59:50")
        self.now = at("21:00:05")
        await self.moved("21:15:05", minutes=15)

    async def test_a_sooner_end_waits_for_a_pause_too(self):
        await self.begin(CANYON, EVENT_1)
        self.talks("20:50", "20:58", EVENT_1, EVENT_GUEST)  # to 20:57:55
        await self.until("20:52:30")
        await self.moved("20:54", time="20:54")
        await self.ends_at(CANYON, EVENT_1, "21:01")

    async def test_the_limit_counts_from_the_new_end(self):
        await self.begin(CANYON, EVENT_1)
        self.talks("20:50", "23:59:59", CANYON)
        self.says("23:59", 7200, CANYON)
        await self.moved("21:30", minutes=30)
        await self.ends_at(CANYON, EVENT_1, "00:30", day=18)
        self.assertIn(("end", "forced: no pause came within 180 minutes"), self.told())

    async def test_an_open_page_is_told_of_the_new_end_without_waiting_for_the_loop(self):
        await self.begin(CANYON, EVENT_1)
        page, _ = await self.open()
        await self.moved("21:30", minutes=30)
        [message] = await self.so_far(page)
        told = message["data"][CANYON][EVENT_1]
        self.assertEqual((told["phase"], told["ends"], told["ends_label"], told["latest_label"]), ("linked", at("21:30"), f"21:30 {zone()}", "00:30"))


class SoonerTests(LinkEndCase, ChangeEndCase):
    async def test_an_end_right_after_something_that_started_waits_for_a_pause_as_the_present_one_would(self):
        self.schedule(MESA, EVENT_1, "20:56", "22:00", name="Joins Later")
        await self.begin(CANYON, EVENT_1)
        self.talks("20:50", "21:10", EVENT_1, EVENT_GUEST)
        await self.moved("20:57", time="20:57")
        await self.ends_at(CANYON, EVENT_1, "21:13")


class MakeWayTests(ChangeEndCase):
    """It can't be moved to where something else that is set up would force it."""

    async def test_the_next_start_on_the_hub_with_the_latest_time_that_works(self):
        self.schedule(MESA, EVENT_1, "21:31", "22:00", name="Late Net")
        await self.begin()
        why = "Late Net starts at 21:31, so this can run until 21:30 at the latest"
        for body in ({"minutes": 60}, {"time": "21:31"}, {"time": "22:30"}):
            await self.not_moved(why, **body)
        await self.moved("21:30", minutes=30)
        await self.not_moved(why, minutes=15)
        await self.moved("20:45", time="20:45")
        await self.stays_until("20:45")

    async def test_the_next_action_that_changes_links_there(self):
        self.engine.schedule.add(Job(node=CANYON, action="disconnect", at="21:08", days=[SUNDAY], owner="ada", target=HUB))
        self.engine.schedule.add(Job(node=EVENT_1, action="play", at="21:02", days=[SUNDAY], owner="ada", sound="id"))
        await self.begin()
        await self.not_moved("The scheduled Disconnect Hub on Canyon Point runs at 21:08, so this can run until 21:07 at the latest",
                             time="21:08")
        await self.moved("21:07", time="21:07")

    async def test_its_own_next_window(self):
        await self.begin(start="19:45", end="08:30", days=EVERY_DAY)
        self.now = at("08:00", 18)
        await self.not_moved("Sunday Net starts at 19:45, so this can run until 19:44 at the latest", time="19:45")
        await self.moved("19:44", 18, time="19:44")
        await self.tick("19:44", 18)
        self.assertEqual(set(self.linked(CANYON)), {HUB})
        await self.tick("19:45", 18)
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})

    async def test_nothing_that_starts_before_its_end_counts(self):
        self.schedule(MESA, EVENT_1, "20:30", "22:00", name="Joins Later")
        await self.begin()
        await self.moved("22:00", minutes=60)
        await self.moved("20:31", time="20:31")

    async def test_a_sooner_end_does_not_land_on_something_that_starts_before_the_present_one(self):
        self.schedule(MESA, EVENT_1, "20:56", "22:00", name="Joins Later")
        await self.begin()
        await self.not_moved("Joins Later starts at 20:56, so this can end by 20:55, or from 20:57 on", time="20:56")
        await self.moved("20:55", time="20:55")
        await self.stays_until("20:55")

    async def test_nor_on_an_action_that_changes_links_there(self):
        self.engine.schedule.add(Job(node=CANYON, action="disconnect", at="20:50", days=[SUNDAY], owner="ada", target=HUB))
        await self.begin()
        await self.not_moved("The scheduled Disconnect Hub on Canyon Point runs at 20:50, so this can end by 20:49, or from 20:51 on",
                             time="20:50")
        await self.moved("20:51", time="20:51")

    async def test_the_times_it_names_are_clear_of_everything_else_too(self):
        for node, clock, name in ((MESA, "20:55", "First"), (RIDGE, "20:56", "Second"), (CANYON, "20:57", "Third")):
            self.schedule(node, EVENT_1 if node != CANYON else EVENT_2, clock, "22:00", name=name)
        self.schedule(MESA, EVENT_1, "21:00", "22:00", name="Late Net")
        await self.begin()
        await self.not_moved("Second starts at 20:56, so this can end by 20:54, or from 20:58 on", time="20:56")
        for clock in ("20:58", "20:59"):
            await self.moved(clock, time=clock)

    async def test_with_no_time_left_after_it_only_the_one_before_is_named(self):
        self.schedule(MESA, EVENT_1, "20:59", "22:00", name="Joins Later")
        self.schedule(RIDGE, EVENT_1, "21:00", "22:00", name="Late Net")
        await self.begin()
        await self.not_moved("Joins Later starts at 20:59, so this can run until 20:58 at the latest", time="20:59")

    async def test_with_no_time_left_before_it_only_the_one_after_is_named(self):
        self.schedule(MESA, EVENT_1, "20:56", "22:00", name="Joins Later")
        await self.begin()
        for clock in ("20:55", "20:55:40"):
            self.now = at(clock)
            await self.not_moved("Joins Later starts at 20:56, so this can end from 20:57 on", time="20:56")

    async def test_the_present_end_may_have_seconds(self):
        await self.begin()
        self.engine.ear._since.clear()  # nobody has been listening for long enough to call it quiet
        self.now = at("21:00:20")
        await self.moved("21:15:20", minutes=15)
        self.engine.schedule.add(Job(node=CANYON, action="disconnect", at="21:15", days=[SUNDAY], owner="ada", target=HUB))
        await self.not_moved("The scheduled Disconnect Hub on Canyon Point runs at 21:15, so this can end by 21:14, or from 21:16 on",
                             time="21:15")
        await self.moved("21:16", time="21:16")

    async def test_nor_does_a_paused_or_an_unrelated_one(self):
        paused = self.schedule(CANYON, EVENT_2, "21:05", "22:00", name="Paused")
        self.store.set_enabled(paused.id, False, self.now)
        self.schedule(MESA, EVENT_2, "21:05", "22:00", name="Elsewhere")
        await self.begin()
        await self.moved("22:00", minutes=60)

    async def test_one_that_is_about_to_start_or_due_already_leaves_no_time_to_name(self):
        self.schedule(MESA, EVENT_1, "21:06", "22:00", name="Late Net")
        await self.begin()
        self.now = at("21:00")
        self.engine.ear._since.clear()  # nobody has been listening for long enough to call it quiet
        await self.engine.link_runner.tick(self.now)
        self.assertEqual(await self.running("waiting"), {CANYON: (True,)})
        self.now = at("21:04:30")
        await self.not_moved("Late Net starts at 21:06, so this can run until 21:05 at the latest", minutes=15)
        for clock in ("21:05", "21:05:40", "21:06:20"):  # the loop comes round late
            self.now = at(clock)
            await self.not_moved("Late Net starts at 21:06, so it is too late to change when this ends", minutes=15)

    async def test_what_is_added_meanwhile_counts_and_what_is_added_later_goes_by_the_new_end(self):
        await self.begin()
        await self.moved("21:30", minutes=30)
        await self.refused('It would start while "Sunday Net" is still running, until ' + on_sunday("21:30"), target=EVENT_2, name="Late Net",
                           start="21:15", end="22:00")
        await self.moved("20:45", time="20:45")
        self.assertEqual((await self.save(target=EVENT_2, name="Late Net", start="21:15", end="22:00"))[0], 200)
        await self.not_moved("Late Net starts at 21:15, so this can run until 21:14 at the latest", minutes=30)


class BackTests(ChangeEndCase):
    """An end that was moved sooner can go back to the one its window had, and past it, as if it had never been sooner."""

    async def change(self, clock):
        """What the route does, after a restart that it doesn't take part in here. Returns when each run ends then."""
        runner = self.engine.link_runner
        async with runner.reserved(self.store.runs()) as runs:
            runner.change_end(runs, runner.new_end(runs, clock=clock))
        return {run.node: run.ends for run in self.store.runs()}

    async def test_what_starts_between_the_two_is_not_in_the_way(self):
        self.schedule(MESA, EVENT_1, "20:56", "22:00", name="Joins Later")
        self.engine.schedule.add(Job(node=CANYON, action="disconnect", at="20:58", days=[SUNDAY], owner="ada", target=HUB))
        await self.begin()
        for clock in ("21:00", "20:57", "21:30"):
            await self.moved("20:54", time="20:54")
            await self.moved(clock, time=clock)
        await self.moved("20:40", time="20:40")  # in two steps, which count from the first
        await self.moved("20:20", time="20:20")
        await self.moved("21:20", minutes=60)

    async def test_an_end_that_lands_on_a_start_is_still_refused(self):
        self.schedule(MESA, EVENT_1, "20:56", "22:00", name="Joins Later")
        await self.begin()
        await self.moved("20:54", time="20:54")
        await self.not_moved("Joins Later starts at 20:56, so this can end by 20:55, or from 20:57 on", time="20:56")

    async def test_what_starts_from_the_windows_own_end_on_is_in_the_way_as_before(self):
        self.schedule(MESA, EVENT_1, "20:56", "22:00", name="Joins Later")
        self.schedule(RIDGE, EVENT_1, "21:20", "22:00", name="Late Net")
        await self.begin()
        await self.moved("20:54", time="20:54")
        await self.not_moved("Late Net starts at 21:20, so this can run until 21:19 at the latest", time="21:30")
        await self.moved("21:19", time="21:19")

    async def test_a_later_end_does_not_move_what_it_goes_back_to(self):
        await self.begin()
        await self.moved("22:00", minutes=60)
        self.engine.schedule.add(Job(node=CANYON, action="disconnect", at="21:30", days=[SUNDAY], owner="ada", target=HUB))
        for clock in ("21:15", "20:54"):
            await self.moved(clock, time=clock)
            await self.not_moved("The scheduled Disconnect Hub on Canyon Point runs at 21:30, so this can run until 21:29 at the latest",
                                 time="22:00")

    async def test_a_scheduled_link_that_was_saved_since_as_the_end_was_sooner_is_in_the_way(self):
        link = await self.begin()
        self.store.delete(link.id)  # it would be in the way of saving one within its window
        late = {"target": EVENT_2, "name": "Late Net", "start": "20:50", "end": "22:00"}
        await self.refused('It would start while "Sunday Net" is still running, until ' + on_sunday("21:00"), **late)
        await self.moved("20:45", time="20:45")
        self.assertEqual((await self.save(**late))[0], 200)
        for clock in ("20:50", "21:00", "21:30"):
            await self.not_moved("Late Net starts at 20:50, so this can run until 20:49 at the latest", time=clock)
        await self.moved("20:49", time="20:49")

    async def test_nothing_else_that_was_set_up_since_is(self):
        await self.begin()
        await self.moved("20:45", time="20:45")
        self.assertEqual((await self.save(node=MESA, name="Joins Later", start="20:50", end="22:00"))[0], 200)
        self.engine.schedule.add(Job(node=CANYON, action="disconnect", at="20:52", days=[SUNDAY], owner="ada", target=HUB))
        await self.moved("21:00", time="21:00")

    async def test_also_after_a_restart(self):
        self.schedule(MESA, EVENT_1, "20:56", "22:00", name="Joins Later")
        await self.begin()
        await self.moved("20:54", time="20:54")
        await self.restart()
        self.assertEqual(await self.change("21:00"), {CANYON: at("21:00")})

    async def test_a_run_saved_by_an_older_version_goes_by_its_present_end(self):
        self.schedule(MESA, EVENT_1, "20:56", "22:00", name="Joins Later")
        await self.begin()
        await self.moved("20:54", time="20:54")
        await self.engine.close()
        with contextlib.closing(sqlite3.connect(self.data / "scheduled_links.db")) as old:
            old.execute("ALTER TABLE runs DROP COLUMN window_ends")
        self.start_service()
        self.assertEqual([run.ends for run in self.store.runs()], [at("20:54")])
        with self.assertRaisesRegex(EndRefused, "^Joins Later starts at 20:56, so this can run until 20:55 at the latest$"):
            await self.change("21:00")
        for clock in ("20:40", "20:54"):
            self.assertEqual(await self.change(clock), {CANYON: at(clock)})


class BackWaitTests(LinkEndCase, ChangeEndCase):
    async def test_while_its_end_is_sooner_it_makes_way_as_any_other_and_can_still_go_back_as_it_waits(self):
        self.schedule(MESA, EVENT_1, "20:56", "22:00", name="Joins Later")
        await self.begin(CANYON, EVENT_1)
        self.talks("20:40", "21:10", EVENT_1, EVENT_GUEST)
        await self.moved("20:53", time="20:53")
        self.assertEqual(link_ends(self.engine.link_runner, self.now)[CANYON][EVENT_1]["latest"], at("20:55"))
        await self.until("20:53:40")
        self.assertEqual(await self.running("waiting"), {CANYON: (True,)})
        await self.moved("21:00", time="21:00")
        await self.moved("20:54", time="20:54")
        await self.ends_at(CANYON, EVENT_1, "20:55")


class RefusedTests(ChangeEndCase):
    async def test_a_time_that_has_passed_or_is_this_minute(self):
        await self.begin()
        self.now += 30
        for clock in ("20:15", "20:14", "19:45", "08:30"):
            await self.not_moved(NOT_AHEAD.format(clock), time=clock)

    async def test_one_still_starting(self):
        self.schedule(CANYON, EVENT_1)
        gate = self.commands_wait(EVENT_1)
        self.now = at("19:45")
        start = asyncio.create_task(self.engine.link_runner.tick(self.now))
        while not self.store.runs():
            await asyncio.sleep(0.01)
        await self.not_moved("Sunday Net is still starting. Try again in a moment")
        gate.set()
        await start
        await self.moved("21:30", minutes=30)

    async def test_one_that_is_ending_or_over(self):
        await self.begin()
        run = self.store.runs()[0].id
        gate = self.commands_wait(EVENT_1)
        await self.end_now(confirm=QUESTION)
        while not self.engine.verbs._busy:
            await asyncio.sleep(0.01)
        await self.not_moved("Sunday Net is already ending")
        gate.set()
        await self.done()
        await self.not_moved("that scheduled link is over already", 404, run=run)

    async def test_one_whose_node_has_left_its_target(self):
        await self.begin()
        self.drop(CANYON, EVENT_1)
        await self.not_moved("Canyon Point has left Event 1, so there is nothing to end")
        self.dial(EVENT_1, CANYON)
        await self.moved("21:30", minutes=30)

    async def test_one_whose_node_was_on_its_target_before_the_start(self):
        await self.begin(CANYON, HUB)
        await self.not_moved("Canyon Point was on Hub without Sunday Net, so there is nothing to put back")


class RightsTests(ChangeEndCase):
    async def test_an_operator_allowed_on_both_nodes_may_whoever_set_it_up(self):
        self.auth.update_user("op", "operator", [CANYON, EVENT_1])
        await self.begin(owner="ada")
        await self.moved("21:30", user="op", minutes=30)

    async def test_without_the_right_to_its_node_or_its_target_it_is_refused(self):
        await self.begin()
        for nodes in ([CANYON, HUB], [EVENT_1, HUB]):
            self.auth.update_user("op", "operator", nodes)
            await self.not_moved("not allowed on this node", 403, "op")

    async def test_viewers_and_visitors_may_not(self):
        await self.begin()
        for user in ("vic", None):
            self.assertEqual((await self.change_end(user, minutes=30))[0], 401)
        self.assertEqual(await self.running("ends"), {CANYON: (at("21:00"),)})


class TickTests(ChangeEndCase):
    async def test_no_tick_ends_it_while_its_end_is_being_changed(self):
        await self.begin(clock="20:59:50")
        self.scripted.slow[EVENT_1] = gate = asyncio.Event()  # its links are read first, which takes a while
        change = asyncio.create_task(self.change_end(minutes=30))
        while ("run", self.store.runs()[0].id) not in self.engine.link_runner._working:
            await asyncio.sleep(0.01)
        self.now = at("21:00")
        self.hear_silence()
        await asyncio.wait_for(self.engine.link_runner.tick(self.now), 5)
        self.assertEqual((self.sent, change.done()), ([], False))
        gate.set()
        self.assertEqual((await change)[0], 200)
        await self.stays_until("21:30")

    async def test_one_that_a_tick_is_ending_just_then_is_refused(self):
        await self.begin(clock="20:59:50")
        gate = self.commands_wait(EVENT_1)
        self.now = at("21:00")
        self.hear_silence()
        tick = asyncio.create_task(self.engine.link_runner.tick(self.now))
        while self.store.runs()[0].phase != "ending":  # as far as it gets until its command is answered
            await asyncio.sleep(0.01)
        await self.not_moved("Sunday Net is already ending")
        gate.set()
        await tick
        self.assertEqual(set(self.linked(CANYON)), {HUB})


class VisitorTests(HubScheduleCase, ChangeEndCase):
    async def test_pages_follow_at_once_and_visitors_are_told_nothing_new(self):
        await self.begin()
        page, opened = await self.open()
        before = opened[-1]["data"][EVENT_1]["now"]
        await self.moved("21:30", minutes=30)
        now = (await self.so_far(page))[-1]["data"][EVENT_1]["now"]
        self.assertEqual(now, before | {"ends": at("21:30"), "ends_label": "21:30"})
        self.assertNotIn("21:00", json.dumps(now))

    async def test_a_node_that_was_put_back_on_its_target_is_on_now_with_the_new_end(self):
        await self.begin()
        self.drop(CANYON, EVENT_1)
        await self.engine.link_runner.look_for_moved()
        self.dial(EVENT_1, CANYON)
        page, _ = await self.open()
        await self.moved("21:30", minutes=30)
        self.assertEqual((await self.so_far(page))[-1]["data"][EVENT_1]["now"]["ends_label"], "21:30")


class AlertTests(AlertCase, ChangeEndCase):
    async def test_nothing_is_said_of_the_change_and_the_alerts_play_at_the_new_end(self):
        await self.linked_for_a_while(CANYON, EVENT_1)
        await self.tick("20:59:30")  # those of the old end are ready
        await self.moved("21:15", minutes=15)
        await self.tick("21:00")
        await self.tick("21:14")
        self.assertEqual((self.heard(), self.alerts()), ([], []))
        await self.tick("21:15")
        self.assertEqual(self.alerts(), [(CANYON, "done", f"warning before it goes back: played {LEAVES}"),
                                         (CANYON, "done", f"confirmation that it has left: played {LEFT}")])
        self.assertEqual({play[0][:5] for play in self.heard()}, {"21:15"})


class FaultTests(FaultCase, ChangeEndCase):
    async def test_an_error_during_the_wait_leaves_nothing_behind(self):
        await self.begin()
        [run] = self.store.runs()
        run.phase, run.tried = "waiting", at("20:14")  # as an unexpected error during a wait saves it
        self.store.save(run)
        await self.moved("21:30", minutes=30)
        self.assertIsNone(self.store.runs()[0].tried)

    async def test_a_node_that_does_not_answer_may_have_its_end_changed(self):
        await self.begin(EVENT_1, OUTSIDE)
        self.silent = {EVENT_1}
        await self.moved("21:30", node=EVENT_1, minutes=30)
        self.silent = set()
        await self.stays_until("21:30", node=EVENT_1, target=OUTSIDE)
        self.assertEqual(set(self.linked(EVENT_1)), {EVENT_GUEST})


class BridgeTests(KeepCase, ChangeEndCase):
    async def test_a_bridges_own_goes_home_at_the_new_end(self):
        await self.begin(BRIDGE, EVENT_2)
        await self.moved("21:30", node=BRIDGE, minutes=30)
        await self.stays_until("21:30", node=BRIDGE, target=EVENT_2)
        self.assertEqual(self.in_hub(), {HUB})

    async def test_one_out_of_its_target_for_an_outside_link_comes_back_within_the_longer_window(self):
        await self.begin(BRIDGE, EVENT_2)
        self.dial(EVENT_2, STATEWIDE)
        await self.watch()
        self.assertEqual(self.in_hub(), set())
        await self.moved("21:30", node=BRIDGE, minutes=30)
        await self.tick("21:00")
        self.drop(EVENT_2, STATEWIDE)
        await self.watch()
        self.assertEqual(self.in_hub(), {EVENT_2})
        await self.stays_until("21:30", node=BRIDGE, target=EVENT_2)
        self.assertEqual(self.in_hub(), {HUB})

    async def test_one_that_a_hubs_run_keeps_in_stays_in_for_the_longer_window(self):
        self.keep()
        await self.tick("19:45")
        self.now = at("20:15")
        self.sent.clear()
        await self.moved("21:30", node=HUB, minutes=30)
        await self.tick("21:00")
        await self.watch()
        self.assertEqual((self.sent, self.in_hub()), ([], {HUB}))
        await self.tick("21:30")
        self.assertEqual((self.sent, self.in_hub()), ([f"{HUB} ilink 11 {STATEWIDE}"], {HUB}))


class FiguresTests(RunCase):
    async def change(self, **end):
        runner = self.engine.link_runner
        async with runner.reserved(self.store.runs()) as runs:
            runner.change_end(runs, runner.new_end(runs, **end))

    async def planned(self):
        run = await self.run_shown()
        return [self.clock(run[key]) for key in ("planned_end", "dropped")]

    async def test_the_planned_end_is_the_changed_one(self):
        self.schedule(EVENT_1, OUTSIDE)
        await self.loop("19:45")
        await self.loop("20:15")
        await self.change(minutes=30)
        await self.loop("21:30")
        await self.loop("22:30")
        self.assertEqual(await self.planned(), ["21:30:00", "21:30:00"])

    async def test_also_when_someone_ends_it_right_after(self):
        self.schedule(EVENT_1, OUTSIDE)
        await self.loop("19:45")
        self.now = at("20:15")
        await self.change(clock="20:45")
        await self.engine.link_runner.end_now(self.store.runs()[0].id)
        await self.loop("20:15")
        await self.loop("22:30")
        self.assertEqual(await self.planned(), ["20:45:00", "20:15:00"])


class SeveralTests(ChangeEndCase):
    """The parts that change several runs to one end (#367) or go with another change (#368)."""

    async def net(self):
        self.schedule(MESA, EVENT_1, end="20:45")
        await self.begin()

    async def change(self, **end):
        runner = self.engine.link_runner
        async with runner.reserved(self.store.runs()) as runs:
            runner.change_end(runs, runner.new_end(runs, **end))

    async def test_minutes_count_from_the_latest_end_and_all_get_one(self):
        await self.net()
        await self.change(minutes=15)
        self.assertEqual(await self.running("ends"), {MESA: (at("21:15"),), CANYON: (at("21:15"),)})

    async def test_when_one_cannot_take_it_none_changes_and_which_one_is_known(self):
        self.engine.schedule.add(Job(node=MESA, action="disconnect", at="21:08", days=[SUNDAY], owner="ada", target=HUB))
        await self.net()
        saved = self.store.runs()
        with self.assertRaisesRegex(EndRefused, "^The scheduled Disconnect Hub on Mesa Peak runs at 21:08, so this can") as refused:
            await self.change(minutes=15)
        self.assertEqual((refused.exception.run.node, self.store.runs()), (MESA, saved))
        saved[0].phase = LEAVING
        self.store.save(saved[0])
        with self.assertRaisesRegex(EndRefused, "already ending") as refused:
            await self.change(minutes=5)
        self.assertEqual((refused.exception.run.id, self.engine.link_runner._working), (saved[0].id, set()))


if __name__ == "__main__":
    unittest.main()
