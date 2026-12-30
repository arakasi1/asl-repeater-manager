"""Change end in a hub's agenda (#367, spec #364): it moves the end of every run on the hub with the name the On now row
shows, all to one new end or none.

The route the agenda uses, on the fake network and clock of test_agenda_end_now.py, which has what the row shows and End
now there. test_scheduled_link_change_end.py has which times are refused. A net is Mesa Peak and Canyon Point in Event 1,
until 21:00.
"""

import asyncio
import json
import unittest
from contextlib import asynccontextmanager
from unittest import mock

from asl_rm import scheduled_links_runner
from asl_rm.schedule import Job
from test_agenda_end_now import AgendaCase
from test_link_ends import LinkEndCase
from test_scheduled_link_change_end import TOO_FAR, ChangeEndCase, on_sunday
from test_scheduled_link_faults import FaultCase
from test_scheduled_links import CANYON, EVENT_1, EVENT_2, EVENT_GUEST, HUB, MESA, OUTSIDE, RIDGE, SUNDAY, at


class AgendaChangeCase(AgendaCase, ChangeEndCase):
    async def change(self, user="ada", hub=EVENT_1, **body):
        return await self.call("POST", f"/on-now/{hub}/change-end", user=user, **body)

    async def form(self, user="ada", hub=EVENT_1):
        """What the form is to say, as someone opens it."""
        status, answer = await self.change(user, hub)
        self.assertEqual((status, answer.get("ok")), (200, False), answer)
        return answer["now"]

    async def pick(self, user="ada", hub=EVENT_1, **body):
        """Open the form and pick this."""
        return await self.change(user, hub, shown=(await self.form(user, hub))["shown"], **body)

    async def ends(self):
        return {node: ends for node, (ends,) in (await self.running("ends")).items()}

    def disconnect_at(self, node, clock):
        """Something scheduled that the node has to be free for."""
        self.engine.schedule.add(Job(node=node, action="disconnect", at=clock, days=[SUNDAY], owner="ada", target=HUB))


class MovedTests(AgendaChangeCase):
    async def test_every_run_of_the_net_ends_at_the_new_time(self):
        await self.net(MESA, CANYON)
        form = await self.form()
        self.assertEqual((form["name"], form["ends_label"], form["waiting"]), ("Sunday Net", on_sunday("21:00"), False))
        self.assertEqual(await self.change(shown=form["shown"], minutes=30),
                         (200, {"ok": True, "message": f"Sunday Net now ends {on_sunday('21:30')}"}))
        await self.tick("21:29:50")
        self.assertEqual((self.sent, self.where(MESA, CANYON)), ([], [{EVENT_1}, {EVENT_1}]))
        await self.tick("21:30")
        self.assertEqual((self.where(MESA, CANYON), self.store.runs()), ([{HUB}, {HUB}], []))

    async def test_minutes_count_from_the_latest_end_among_them_and_all_get_one(self):
        self.schedule(MESA, EVENT_1, end="20:45")
        await self.begin()
        self.assertEqual((await self.form())["ends_label"], on_sunday("21:00"))
        self.assertEqual((await self.pick(minutes=15))[0], 200)
        self.assertEqual(await self.ends(), {MESA: at("21:15"), CANYON: at("21:15")})

    async def test_a_time_sooner_or_later_and_again(self):
        await self.net(MESA, CANYON)
        for clock in ("21:45", "20:30"):
            self.assertEqual((await self.pick(time=clock))[1].get("message"), f"Sunday Net now ends {on_sunday(clock)}")
            self.assertEqual(await self.ends(), {MESA: at(clock), CANYON: at(clock)})
        await self.tick("20:30")
        self.assertEqual(self.where(MESA, CANYON), [{HUB}, {HUB}])

    async def test_only_the_name_the_row_shows_and_only_on_that_hub(self):
        self.schedule(RIDGE, EVENT_1, name="Late Net", end="20:45")  # the row shows the one that ends last
        self.schedule(MESA, EVENT_2)
        await self.begin()
        self.assertEqual((await self.pick(minutes=30))[0], 200)
        self.assertEqual(await self.ends(), {RIDGE: at("20:45"), MESA: at("21:00"), CANYON: at("21:30")})

    async def test_a_hub_that_dials_out(self):
        await self.begin(EVENT_1, OUTSIDE)
        self.assertEqual((await self.pick(minutes=30))[0], 200)
        self.assertEqual(await self.ends(), {EVENT_1: at("21:30")})

    async def test_the_log_has_an_entry_for_each_that_changed(self):
        self.schedule(MESA, EVENT_1, end="20:45")
        await self.begin()
        await self.pick(minutes=30)
        self.assertEqual(self.changes(), [("ada", node, EVENT_1, f"Sunday Net · was to end {on_sunday(was)}; now {on_sunday('21:30')}")
                                          for node, was in ((MESA, "20:45"), (CANYON, "21:00"))])

    async def test_an_open_agenda_follows_at_once_and_visitors_are_told_nothing_new(self):
        await self.net(MESA, CANYON)
        page, opened = await self.open()
        before = opened[-1]["data"][EVENT_1]["now"]
        await self.pick(minutes=30)
        told = await self.so_far(page)
        self.assertEqual(told[-1]["data"][EVENT_1]["now"], before | {"ends": at("21:30"), "ends_label": "21:30"})
        self.assertNotIn("21:00", json.dumps([message["data"][EVENT_1]["now"] for message in told]))
        self.assertEqual(await self.offer(), {"name": "Sunday Net", "may_end": True, "ending": []})


class WaitTests(LinkEndCase, AgendaChangeCase):
    async def test_minutes_count_from_now_once_the_latest_end_has_passed(self):
        self.schedule(MESA, EVENT_1, end="20:45")
        await self.begin(CANYON, EVENT_1)
        self.talks("20:40", "21:30", EVENT_1, EVENT_GUEST)
        await self.until("20:50")
        form = await self.form()
        self.assertEqual((form["ends_label"], form["waiting"]), (on_sunday("21:00"), False))  # Mesa Peak waits already
        await self.until("21:10:20")
        form = await self.form()
        self.assertEqual((form["ends_label"], form["waiting"]), (on_sunday("21:00"), True))
        self.assertEqual((await self.change(shown=form["shown"], minutes=15))[0], 200)
        self.assertEqual(await self.running("ends", "waiting"), {node: (at("21:25:20"), False) for node in (MESA, CANYON)})


class RefusedTests(FaultCase, AgendaChangeCase):
    async def refused(self, why, **body):
        """Refused with this reason, and nothing is changed for any of them."""
        saved = self.store.runs()
        self.assertEqual(await self.pick(**body), (400, {"error": why}))
        self.assertEqual((self.store.runs(), self.sent, self.changes()), (saved, [], []))

    async def test_when_one_cannot_take_it_none_changes_and_it_says_which_one_and_why(self):
        self.disconnect_at(CANYON, "21:20")
        await self.net(MESA, CANYON)
        await self.refused("Canyon Point: The scheduled Disconnect Hub on Canyon Point runs at 21:20, so this can run until 21:19 "
                           "at the latest", minutes=30)
        self.assertEqual((await self.pick(time="21:19"))[0], 200)
        self.assertEqual(await self.ends(), {MESA: at("21:19"), CANYON: at("21:19")})

    async def test_of_several_that_cannot_the_one_with_the_least_time_is_named(self):
        self.disconnect_at(MESA, "21:25")
        self.disconnect_at(CANYON, "21:20")
        await self.net(MESA, CANYON)
        await self.refused("Canyon Point: The scheduled Disconnect Hub on Canyon Point runs at 21:20, so this can run until 21:19 "
                           "at the latest", minutes=30)  # so 21:19 works for all, where 21:24 would be refused again

    async def test_a_sooner_end_that_something_would_force_for_one_of_them(self):
        self.schedule(CANYON, EVENT_1, end="20:50")
        self.disconnect_at(CANYON, "20:55")  # after its present end, and before Mesa Peak's
        self.disconnect_at(MESA, "20:45")
        await self.begin(MESA, EVENT_1)
        await self.refused("Mesa Peak: The scheduled Disconnect Hub on Mesa Peak runs at 20:45, so this can end by 20:44, or from "
                           "20:46 on", time="20:45")
        await self.refused("Canyon Point: The scheduled Disconnect Hub on Canyon Point runs at 20:55, so this can run until 20:54 "
                           "at the latest", time="20:56")
        self.assertEqual((await self.pick(time="20:46"))[0], 200)
        self.assertEqual(await self.ends(), {MESA: at("20:46"), CANYON: at("20:46")})

    async def test_each_goes_back_to_the_end_of_its_own_window(self):
        self.schedule(MESA, EVENT_1, end="20:45")
        self.disconnect_at(CANYON, "20:55")
        await self.begin()
        self.assertEqual((await self.pick(time="20:40"))[0], 200)
        self.assertEqual((await self.pick(time="21:00"))[0], 200)
        self.assertEqual((await self.pick(time="20:40"))[0], 200)
        self.disconnect_at(MESA, "20:50")  # after the end of its window
        self.assertEqual(await self.pick(time="21:00"),
                         (400, {"error": "Mesa Peak: The scheduled Disconnect Hub on Mesa Peak runs at 20:50, so this can run until "
                                         "20:49 at the latest"}))
        self.assertEqual(await self.ends(), {MESA: at("20:40"), CANYON: at("20:40")})

    async def test_a_time_that_suits_none_of_them_is_about_no_node(self):
        await self.net(MESA, CANYON)
        await self.refused("20:10 has passed, or is more than 12 hours ahead. Pick a time within the next 12 hours", time="20:10")
        await self.refused(TOO_FAR, minutes=720)

    async def test_it_takes_minutes_or_a_time_and_nothing_else(self):
        await self.net(MESA, CANYON)
        for body, why in (({}, "say how many minutes to add, or a time"), ({"minutes": 0}, "add 1 to 720 minutes"),
                          ({"time": "x"}, "pick a time")):
            await self.refused(why, **body)

    async def test_one_that_is_being_worked_on_is_named(self):
        self.schedule(MESA, EVENT_1)
        self.schedule(CANYON, EVENT_1)
        self.refuse(f"{HUB} ilink 11 {CANYON}")
        await self.tick("19:45")
        self.sent.clear()
        gate = self.commands_wait(HUB)
        tick = asyncio.create_task(self.engine.link_runner.tick(self.now))  # it tries again to drop Canyon Point's old link
        while HUB not in self.engine.verbs._busy:
            await asyncio.sleep(0.01)
        with mock.patch.object(scheduled_links_runner, "END_NOW_WAIT", 0.05):
            await self.refused("Canyon Point: Sunday Net is being worked on just now. Try again in a moment", minutes=30)
        gate.set()
        await tick
        self.assertEqual((await self.pick(minutes=30))[0], 200)


class RightsTests(AgendaChangeCase):
    async def not_for(self, user, status):
        saved = self.store.runs()
        shown = (await self.form())["shown"]
        for body in ({}, {"minutes": 30}, {"minutes": 30, "shown": shown}):
            self.assertEqual((await self.change(user, **body))[0], status)
        self.assertEqual((self.store.runs(), self.changes()), (saved, []))

    async def test_who_may_change_only_some_of_them_is_refused(self):
        await self.net(MESA, CANYON)  # op may not control Mesa Peak
        await self.not_for("op", 403)

    async def test_who_may_change_them_all_may(self):
        await self.begin()
        self.assertEqual((await self.pick("op", minutes=30))[0], 200)
        self.assertEqual([user for user, *_ in self.changes()], ["op"])

    async def test_viewers_and_visitors_may_not(self):
        await self.net(MESA, CANYON)
        for user in ("vic", None):
            await self.not_for(user, 401)


class ChangedTests(FaultCase, AgendaChangeCase):
    """What is on now isn't what the form showed any more: nothing changes, and the answer is what a form is to say now."""

    async def asks_again(self, form, ends_label, *nodes, **body):
        saved, changes = self.store.runs(), self.changes()
        status, answer = await self.change(shown=form["shown"], **(body or {"minutes": 30}))
        self.assertEqual((status, answer["ok"], answer["now"]["ends_label"]), (200, False, ends_label))
        self.assertEqual((self.store.runs(), self.changes(), self.sent), (saved, changes, []))
        [before] = {run.ends for run in saved if run.node in nodes}
        self.assertEqual((await self.change(shown=answer["now"]["shown"], minutes=15))[0], 200)
        self.assertEqual({run.node: run.ends for run in self.store.runs() if run.node in nodes}, dict.fromkeys(nodes, before + 900))

    async def test_someone_else_changed_the_end(self):
        await self.net(MESA, CANYON)
        form = await self.form()
        await self.pick(minutes=30)
        await self.asks_again(form, on_sunday("21:30"), MESA, CANYON)

    async def test_someone_else_changed_the_end_of_one(self):
        await self.net(MESA, CANYON)
        form = await self.form()
        await self.moved("20:40", node=MESA, time="20:40")
        self.assertEqual((await self.change(shown=form["shown"], minutes=30))[1]["now"]["ends_label"], on_sunday("21:00"))
        self.assertEqual(await self.ends(), {MESA: at("20:40"), CANYON: at("21:00")})

    async def test_one_ended(self):
        await self.net(MESA, CANYON)
        form = await self.form()
        mesa = next(run.id for run in self.store.runs() if run.node == MESA)
        await self.end_now(run=mesa, confirm="End Sunday Net now? Mesa Peak goes back to where it was.")
        await self.done()
        self.sent.clear()
        await self.asks_again(form, on_sunday("21:00"), CANYON)

    async def test_one_joined(self):
        await self.begin()
        form = await self.form()
        self.schedule(MESA, EVENT_1, "20:20", "21:10")
        await self.tick("20:20")
        self.sent.clear()
        self.assertEqual((await self.change(shown=form["shown"], minutes=30))[1]["now"]["ends_label"], on_sunday("21:10"))
        self.assertEqual(await self.ends(), {MESA: at("21:10"), CANYON: at("21:00")})

    async def test_another_net_is_on_now(self):
        await self.net(MESA, CANYON)
        form = await self.form()
        self.schedule(RIDGE, EVENT_1, "20:20", "22:00", name="Late Net")
        await self.tick("20:20")
        self.assertEqual((await self.change(shown=form["shown"], minutes=30))[1]["now"]["name"], "Late Net")
        self.assertEqual(await self.ends(), {MESA: at("21:00"), CANYON: at("21:00"), RIDGE: at("22:00")})

    async def test_all_of_it_is_over(self):
        await self.begin()
        form = await self.form()
        await self.ended()
        self.assertEqual(await self.change(shown=form["shown"], minutes=30), (404, {"error": "that scheduled link is over already"}))

    async def test_a_pick_without_what_the_form_showed_changes_nothing(self):
        await self.net(MESA, CANYON)
        for shown in ({}, {"shown": None}, {"shown": []}, {"shown": [[1, "x"]]}, {"shown": "all"}):
            self.assertFalse((await self.change(minutes=30, **shown))[1]["ok"])
        self.assertEqual(await self.ends(), {MESA: at("21:00"), CANYON: at("21:00")})

    async def test_of_two_people_at_once_one_is_asked_again(self):
        await self.net(MESA, CANYON)
        self.auth.update_user("op", "operator", [MESA, CANYON, EVENT_1])
        shown = (await self.form())["shown"]
        answers = await asyncio.gather(*(self.change(user, shown=shown, minutes=30) for user in ("ada", "op")))
        self.assertEqual(sorted((status, answer["ok"]) for status, answer in answers), [(200, False), (200, True)])
        self.assertEqual((await self.ends(), len(self.changes())), ({MESA: at("21:30"), CANYON: at("21:30")}, 2))

    async def test_one_joined_while_it_waited_for_what_is_being_worked_on(self):
        await self.begin()
        form, reserved = await self.form(), self.engine.link_runner.reserved

        @asynccontextmanager
        async def after_a_start(runs):
            self.schedule(MESA, EVENT_1, "20:20", "21:10")
            await self.tick("20:20")
            async with reserved(runs) as held:
                yield held

        with mock.patch.object(self.engine.link_runner, "reserved", after_a_start):
            status, answer = await self.change(shown=form["shown"], minutes=30)
        self.assertEqual((status, answer["ok"], len(answer["now"]["shown"])), (200, False, 2))
        self.assertEqual(await self.ends(), {MESA: at("21:10"), CANYON: at("21:00")})


class LeftOutTests(FaultCase, AgendaChangeCase):
    """A node that End now leaves out is left out here too."""

    async def test_one_whose_node_has_just_left(self):
        await self.net(MESA, CANYON)
        self.drop(MESA, EVENT_1)
        self.dial(EVENT_2, MESA)
        self.assertEqual((await self.pick(minutes=30))[0], 200)
        self.assertEqual(await self.ends(), {MESA: at("21:00"), CANYON: at("21:30")})

    async def test_one_moved_by_hand(self):
        await self.net(MESA, CANYON)
        self.drop(MESA, EVENT_1)
        await self.engine.link_runner.look_for_moved()
        self.assertEqual((await self.pick("op", minutes=30))[0], 200)  # what is left is all op's
        self.assertEqual(await self.ends(), {MESA: at("21:00"), CANYON: at("21:30")})

    async def test_one_whose_node_was_there_before_the_start(self):
        await self.begin(CANYON, HUB)
        self.assertEqual(await self.change(hub=HUB),
                         (400, {"error": "Canyon Point was on Hub without Sunday Net, so there is nothing to put back"}))
        self.drop(MESA, HUB)
        self.dial(EVENT_1, MESA)
        self.schedule(MESA, HUB, "20:20")
        await self.tick("20:20")
        self.assertEqual((await self.pick(hub=HUB, minutes=30))[0], 200)
        self.assertEqual(await self.ends(), {MESA: at("21:30"), CANYON: at("21:00")})


if __name__ == "__main__":
    unittest.main()
