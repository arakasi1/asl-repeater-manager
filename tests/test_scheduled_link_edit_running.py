"""Saving another end time for a scheduled link that is running (#368, spec #364): whether the running one ends then too.

The route of the Scheduled links dialog and the runner on one fake network and the test's clock. Windows run Sunday
19:45 to 21:00, and it is 20:15, unless a test says otherwise.
"""

import asyncio
import contextlib
import sqlite3
import unittest

from asl_rm.scheduled_links import ScheduledLink
from test_bridge_kept_schedule import KeepCase
from test_bridge_watch import BRIDGE
from test_link_ends import LinkEndCase
from test_scheduled_link_change_end import EVERY_DAY, NOT_AHEAD, ChangeEndCase, on_sunday
from test_scheduled_link_end_now import QUESTION
from test_scheduled_links import CANYON, EVENT_1, EVENT_2, EVENT_GUEST, HUB, MESA, SUNDAY, SiteCase, at

OVER = "that scheduled link is over already"


class EditCase(ChangeEndCase):
    async def edit(self, user="ada", link=1, **changes):
        """Save the link with these changes, as the page does. ``running`` is what it says of the running one."""
        return await self.call("PUT", f"/{link}", user=user, **self.net(**changes))

    @staticmethod
    def net(**changes):
        """Everything the form sends."""
        return {"name": "Sunday Net", "node": CANYON, "target": EVENT_1, "start": "19:45", "end": "21:00", "days": [SUNDAY]} | changes

    def saved(self, link=1):
        return self.store.get(link).when()

    def as_it_is(self):
        """What is saved, sent and logged as done."""
        return self.store.links(), self.store.runs(), list(self.sent), [row for row in self.entries() if row[3] == "done"]

    async def asked(self, question, user="ada", **changes):
        """The question comes, and nothing is saved, sent or logged. Returns the run it is about."""
        before = self.as_it_is()
        status, answer = await self.edit(user, running="ask", **changes)
        self.assertEqual((status, answer.get("ok"), answer.get("confirm")), (200, False, question), answer)
        self.assertEqual(self.as_it_is(), before)
        return answer["run"]

    async def not_asked(self, user="ada", **changes):
        """The edit is saved with no question, and the running one ends when it was to."""
        runs = self.store.runs()
        status, answer = await self.edit(user, running="ask", **changes)
        self.assertEqual((status, list(answer)), (200, ["link"]), answer)
        self.assertEqual((self.store.runs(), self.changes()), (runs, []))

    async def neither(self, why, status=400, user="ada", **changes):
        """This one too is refused with this reason, and nothing is saved, sent or logged as done."""
        before = self.as_it_is()
        self.assertEqual(await self.edit(user, **changes), (status, {"error": why}))
        self.assertEqual(self.as_it_is(), before)


class AnswerTests(EditCase):
    async def test_this_one_too_saves_the_edit_and_moves_the_end_of_the_running_one(self):
        await self.begin()
        run = await self.asked("Sunday Net is running now. End this one at 20:30 too?", end="20:30")
        status, answer = await self.edit(end="20:30", running=run)
        self.assertEqual((status, answer.get("ends_label")), (200, on_sunday("20:30")), answer)
        self.assertEqual((answer["link"]["when"], self.saved()), ("Sun 19:45 to 20:30",) * 2)
        self.assertEqual(self.result(self.store.get(1)), f"linked until {on_sunday('20:30')}")
        await self.stays_until("20:30")
        self.assertEqual(set(self.linked(CANYON)), {HUB})
        await self.tick("19:45", 24)
        await self.stays_until("20:30", 24)

    async def test_only_future_ones_and_a_page_from_before_the_question_save_the_edit_alone(self):
        await self.begin()
        await self.asked("Sunday Net is running now. End this one at 22:00 too?", end="22:00")
        status, answer = await self.edit(end="22:00")
        self.assertEqual((status, list(answer), self.saved()), (200, ["link"], "Sun 19:45 to 22:00"), answer)
        self.assertEqual(self.changes(), [])
        await self.stays_until("21:00")

    async def test_the_log_has_the_edit_and_the_changed_end(self):
        await self.begin()
        run = await self.asked("Sunday Net is running now. End this one at 21:30 too?", "op", end="21:30")
        self.assertEqual((await self.edit("op", end="21:30", running=run))[0], 200)
        by_hand = [(row["user"], row["action"], row["detail"]) for row in reversed(self.log.recent()) if row["user"] == "op"]
        self.assertEqual(by_hand, [
            ("op", "edit scheduled link", "was Sunday Net · 1992 to 1994 · Sun 19:45 to 21:00; now Sunday Net · Sun 19:45 to 21:30"),
            ("op", "change scheduled link end", f"Sunday Net · was to end {on_sunday('21:00')}; now {on_sunday('21:30')}")])

    async def test_nothing_else_of_the_edit_touches_the_running_one(self):
        await self.begin()
        changes = {"name": "Late Net", "node": MESA, "target": EVENT_2, "start": "19:00", "end": "21:30", "days": [2],
                   "alerts": SiteCase.NET["alerts"]}
        run = await self.asked("Sunday Net is running now. End this one at 21:30 too?", **changes)
        [before] = self.store.runs()
        self.assertEqual((await self.edit(running=run, **changes))[0], 200)
        before.ends, before.window_ends = at("21:30"), at("21:00")
        self.assertEqual((self.store.runs(), self.saved()), ([before], "Wed 19:00 to 21:30"))
        await self.stays_until("21:30")
        self.assertEqual(set(self.linked(CANYON)), {HUB})

    async def test_a_time_past_midnight(self):
        await self.begin()
        run = await self.asked("Sunday Net is running now. End this one at 00:20 too?", end="00:20")
        self.assertEqual((await self.edit(end="00:20", running=run))[0], 200)
        await self.stays_until("00:20", 18)

    async def test_it_survives_a_restart(self):
        await self.begin()
        self.assertEqual((await self.edit(end="21:30", running=self.store.runs()[0].id))[0], 200)
        await self.restart()
        await self.stays_until("21:30")


class QuestionTests(EditCase):
    async def test_only_another_end_time_asks(self):
        await self.begin()
        for changes in ({}, {"name": "Late Net"}, {"start": "19:30"}, {"days": [SUNDAY, 2]}, {"node": MESA},
                        {"alerts": SiteCase.NET["alerts"]}):
            with self.subTest(changes):
                await self.not_asked(**changes)

    async def test_nothing_is_asked_when_it_is_not_running(self):
        self.schedule(CANYON, EVENT_1)
        await self.not_asked(end="20:30")
        await self.not_asked(end="21:00")
        self.schedule(MESA, EVENT_1, name="Another")
        await self.tick("19:45")
        self.store.delete(1)
        self.sent.clear()
        await self.asked("Another is running now. End this one at 20:30 too?", link=2, node=MESA, name="Another", end="20:30")
        link = self.schedule(CANYON, EVENT_2, "22:00", "23:00")
        await self.not_asked(link=link.id, target=EVENT_2, start="22:00", end="23:30")

    async def test_nor_when_its_end_cannot_be_changed(self):
        await self.begin(CANYON, HUB)  # there before the start
        await self.not_asked(target=HUB, end="20:30")

    async def test_nor_once_its_node_was_moved_by_hand(self):
        await self.begin()
        self.drop(CANYON, EVENT_1)
        await self.engine.link_runner.look_for_moved()
        run = self.store.runs()[0].id
        await self.not_asked(end="20:30")
        await self.neither("Canyon Point has left Event 1, so there is nothing to end. Nothing was saved", end="21:30", running=run)

    async def test_nor_someone_who_may_not_change_it(self):
        await self.begin(MESA, EVENT_2)
        run = self.store.runs()[0].id
        self.store.update(ScheduledLink("Sunday Net", CANYON, EVENT_1, "19:45", "21:00", [SUNDAY], "ada", id=1), self.now)
        await self.neither("not allowed on this node", 403, "op", end="20:30", running=run)
        await self.not_asked("op", end="20:30")
        await self.asked("Sunday Net is running now. End this one at 21:30 too?", end="21:30")

    async def test_viewers_and_visitors_save_nothing(self):
        await self.begin()
        for user in ("vic", None):
            for running in ("ask", self.store.runs()[0].id):
                self.assertEqual((await self.edit(user, end="20:30", running=running))[0], 401)
        self.assertEqual((self.saved(), self.changes()), ("Sun 19:45 to 21:00", []))


class RefusedTests(EditCase):
    async def test_a_time_it_cannot_take_saves_nothing_and_only_future_ones_still_works(self):
        self.schedule(MESA, EVENT_1, "21:31", "22:00", name="Late Net")
        await self.begin()  # the second one
        for clock, why in (("22:00", "Late Net starts at 21:31, so this can run until 21:30 at the latest"),
                           ("20:15", NOT_AHEAD.format("20:15"))):
            run = await self.asked(f"Sunday Net is running now. End this one at {clock} too?", link=2, end=clock)
            await self.neither(f"{why}. Nothing was saved", link=2, end=clock, running=run)
            await self.not_asked(link=2, end="21:00")
        self.assertEqual((await self.edit(link=2, end="22:00"))[0], 200)
        self.assertEqual(self.saved(2), "Sun 19:45 to 22:00")
        await self.stays_until("21:00")

    async def test_a_sooner_time_that_something_would_force(self):
        self.schedule(MESA, EVENT_1, "20:30", "22:00", name="Joins Later")
        await self.begin()  # the second one
        run = await self.asked("Sunday Net is running now. End this one at 20:30 too?", link=2, end="20:30")
        await self.neither("Joins Later starts at 20:30, so this can end by 20:29, or from 20:31 on. Nothing was saved",
                           link=2, end="20:30", running=run)
        self.assertEqual((await self.edit(link=2, end="20:31", running=run))[0], 200)
        self.assertEqual(await self.running("ends"), {CANYON: (at("20:31"),)})

    async def test_one_whose_end_was_moved_sooner_takes_what_it_could_before(self):
        self.schedule(MESA, EVENT_1, "20:56", "22:00", name="Joins Later")
        await self.begin()  # the second one
        await self.moved("20:54", time="20:54")
        run = await self.asked("Sunday Net is running now. End this one at 21:30 too?", link=2, end="21:30")
        self.assertEqual((await self.edit(link=2, end="21:30", running=run))[0], 200)
        self.assertEqual(await self.running("ends"), {CANYON: (at("21:30"),)})

    async def test_when_it_cannot_be_saved_that_the_running_one_changed_the_edit_is_not_saved_either(self):
        await self.begin()
        run, before = self.store.runs()[0].id, self.as_it_is()
        with contextlib.closing(sqlite3.connect(self.store.path)) as file:
            file.execute("CREATE TRIGGER full BEFORE INSERT ON runs BEGIN SELECT RAISE(ABORT, 'disk full'); END")
            with self.assertLogs("aiohttp.server", "ERROR"):
                # Not ``edit``: this answer has no JSON.
                failed = await self.client.put("/api/scheduled-links/1", headers=self.cookie("ada"),
                                               json=self.net(end="21:30", name="Late Net", running=run))
            self.assertEqual((failed.status, self.as_it_is()), (500, before))
            file.execute("DROP TRIGGER full")
        self.assertEqual((await self.edit(end="21:30", running=run))[0], 200)  # and it was let go
        await self.stays_until("21:30")

    async def test_what_an_ordinary_save_is_refused_for_comes_first(self):
        await self.begin()
        run = self.store.runs()[0].id
        self.store.add(ScheduledLink("Late Net", CANYON, EVENT_2, "21:15", "22:00", [SUNDAY], "ada"), self.now)
        for changes, why in (({"name": " "}, "give it a name"),
                             ({"end": "19:45"}, "the end has to be at another time than the start"),
                             ({"end": "21:30"}, 'It overlaps "Late Net" (Sun 21:15 to 22:00), which also links Canyon Point')):
            for running in ("ask", run, 99, None):
                with self.subTest(changes, running=running):
                    await self.neither(why, running=running, **changes)
        await self.ended()
        await self.neither("give it a name", running=run, name=" ", end="20:30")

    async def test_one_that_is_over_or_ending_by_then(self):
        await self.begin()
        run = await self.asked("Sunday Net is running now. End this one at 20:30 too?", end="20:30")
        gate = self.commands_wait(EVENT_1)
        await self.end_now(confirm=QUESTION)
        while not self.engine.verbs._busy:
            await asyncio.sleep(0.01)
        await self.neither("Sunday Net is already ending. Nothing was saved", end="20:30", running=run)
        gate.set()
        await self.done()
        await self.neither(f"{OVER}. Nothing was saved", end="20:30", running=run)
        self.assertEqual((await self.edit(end="20:30"))[0], 200)

    async def test_an_answer_about_another_run_does_not_count_for_this_one(self):
        self.schedule(MESA, EVENT_1, name="Another")
        await self.begin()
        [another] = [run.id for run in self.store.runs() if run.node == MESA]
        for running in (another, 99, "yes", True, [another]):
            with self.subTest(running):
                await self.neither(f"{OVER}. Nothing was saved", link=2, end="20:30", running=running)


class NextWindowTests(EditCase):
    """The run makes way for the link's own next window as it is once the edit is saved."""

    async def test_an_edit_that_moves_the_next_start_to_before_the_new_end(self):
        await self.begin()
        later = {"start": "22:00", "end": "23:30"}
        run = await self.asked("Sunday Net is running now. End this one at 23:30 too?", **later)
        await self.neither("Sunday Net starts at 22:00, so this can run until 21:59 at the latest. Nothing was saved", running=run, **later)
        self.assertEqual((await self.edit(**later))[0], 200)
        await self.stays_until("21:00")
        await self.tick("22:00")
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})

    async def test_an_edit_that_moves_the_next_start_out_of_the_way(self):
        await self.begin(end="08:30", days=EVERY_DAY)
        self.now = at("08:00", 18)
        await self.neither("Sunday Net starts at 19:45, so this can run until 19:44 at the latest. Nothing was saved",
                           days=EVERY_DAY, end="19:50", running=self.store.runs()[0].id)
        changes = {"days": EVERY_DAY, "start": "21:00", "end": "19:50"}
        self.assertEqual((await self.edit(running=self.store.runs()[0].id, **changes))[0], 200)
        await self.stays_until("19:50", 18)
        await self.tick("21:00", 18)
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})


class MeanwhileTests(EditCase):
    async def test_what_someone_sets_up_while_the_run_is_reserved_counts(self):
        await self.begin()
        run = self.store.runs()[0].id
        self.scripted.slow[EVENT_1] = gate = asyncio.Event()  # its links are read first, which takes a while
        edit = asyncio.create_task(self.edit(end="21:30", running=run))
        while ("run", run) not in self.engine.link_runner._working:
            await asyncio.sleep(0.01)
        self.assertEqual((await self.save(target=EVENT_2, name="Late Net", start="21:15", end="22:00"))[0], 200)
        gate.set()
        self.assertEqual(await edit, (400, {"error": 'It overlaps "Late Net" (Sun 21:15 to 22:00), which also links Canyon Point'}))
        self.assertEqual((self.saved(), self.changes()), ("Sun 19:45 to 21:00", []))
        await self.stays_until("21:00")  # and it was let go


class WaitTests(LinkEndCase, EditCase):
    async def test_one_that_waits_for_a_pause_is_linked_again_until_the_new_end(self):
        await self.begin(CANYON, EVENT_1)
        self.talks("20:50", "21:10", EVENT_1, EVENT_GUEST)
        await self.until("21:09:40")
        run = await self.asked("Sunday Net is running now. End this one at 21:30 too?", end="21:30")
        await self.neither(f"{NOT_AHEAD.format('21:05')}. Nothing was saved", end="21:05", running=run)
        self.assertEqual((await self.edit(end="21:30", running=run))[0], 200)
        self.assertEqual(await self.running("ends", "waiting"), {CANYON: (at("21:30"), False)})
        await self.ends_at(CANYON, EVENT_1, "21:30")


class BridgeTests(KeepCase, EditCase):
    async def test_a_bridges_own(self):
        await self.begin(BRIDGE, EVENT_2)
        changes = {"node": BRIDGE, "target": EVENT_2, "end": "21:30"}
        run = await self.asked("Sunday Net is running now. End this one at 21:30 too?", **changes)
        self.assertEqual((await self.edit(running=run, **changes))[0], 200)
        await self.stays_until("21:30", node=BRIDGE, target=EVENT_2)
        self.assertEqual(self.in_hub(), {HUB})


if __name__ == "__main__":
    unittest.main()
