"""End now in a hub's agenda (#361, spec #358): it ends every run on the hub with the name the On now row shows.

The routes the agenda uses, on the fake network and clock of test_scheduled_link_end_now.py, which has what one run's end
does. A net is Mesa Peak and Canyon Point, both put into Event 1.
"""

import asyncio
import unittest
from unittest import mock

from asl_rm import scheduled_links_runner
from test_hub_schedule import HubScheduleCase
from test_scheduled_link_end_now import EndNowCase
from test_scheduled_link_faults import FaultCase
from test_scheduled_links import CANYON, EVENT_1, EVENT_2, HUB, MESA, OUTSIDE, RIDGE, at

BOTH = "End Sunday Net now? Mesa Peak and Canyon Point go back to where they were."
CANYON_ONLY = "End Sunday Net now? Canyon Point goes back to where it was."


class AgendaCase(HubScheduleCase, EndNowCase):
    async def net(self, *nodes, **more):
        """A net of these nodes in Event 1, on now."""
        for node in nodes[:-1]:
            self.schedule(node, EVENT_1, **more)
        await self.begin(nodes[-1], **more)

    async def offer(self, user="ada", hub=EVENT_1):
        """What the agenda is told about the button as it opens."""
        status, answer = await self.call("GET", f"/on-now/{hub}", user=user)
        self.assertEqual(status, 200, answer)
        return answer

    async def end(self, user="ada", hub=EVENT_1, **body):
        return await self.call("POST", f"/on-now/{hub}/end", user=user, **body)

    def where(self, *nodes):
        return [set(self.linked(node)) for node in nodes]


class EndTests(AgendaCase):
    async def test_one_yes_ends_every_run_of_the_net(self):
        await self.net(MESA, CANYON)
        self.assertEqual(await self.offer(), {"name": "Sunday Net", "may_end": True, "ending": []})
        self.assertEqual(await self.end(), (200, {"ok": False, "confirm": BOTH}))
        self.assertEqual((self.sent, self.where(MESA, CANYON)), ([], [{EVENT_1}, {EVENT_1}]))
        self.assertEqual(await self.end(confirm=BOTH), (200, {"ok": True, "message": "Ending Sunday Net now"}))
        await self.done()
        self.assertEqual((self.where(MESA, CANYON), self.store.runs(), self.flags()), ([{HUB}, {HUB}], [], {}))

    async def test_only_the_name_the_row_shows_and_only_on_that_hub(self):
        self.schedule(RIDGE, EVENT_1, name="Late Net", end="20:45")  # the row shows the one that ends last
        self.schedule(MESA, EVENT_2)
        await self.begin()
        self.assertEqual(await self.end(confirm=CANYON_ONLY), (200, {"ok": True, "message": "Ending Sunday Net now"}))
        await self.done()
        self.assertEqual(self.where(RIDGE, MESA, CANYON), [{EVENT_1}, {EVENT_2}, {HUB}])
        self.assertEqual((await self.offer())["name"], "Late Net")

    async def test_a_link_of_two_hubs_from_the_agenda_of_either(self):
        await self.begin(EVENT_2, EVENT_1)
        for hub in (EVENT_1, EVENT_2):
            self.assertTrue((await self.offer(hub=hub))["may_end"])
        self.assertEqual((await self.offer(hub=HUB)), {"name": "", "may_end": False, "ending": []})
        await self.end(hub=EVENT_1, confirm="End Sunday Net now? Event 2 goes back to where it was.")
        await self.done()
        self.assertNotIn(EVENT_1, self.linked(EVENT_2))

    async def test_a_hub_that_dials_out(self):
        await self.begin(EVENT_1, OUTSIDE)
        self.assertTrue((await self.offer())["may_end"])
        await self.end(confirm="End Sunday Net now? Event 1 goes back to where it was.")
        await self.done()
        self.assertNotIn(OUTSIDE, self.linked(EVENT_1))

    async def test_the_log_has_an_entry_for_each(self):
        await self.net(MESA, CANYON)
        await self.end(confirm=BOTH)
        await self.done()
        self.assertEqual([(row["user"], row["node"], row["target"], row["detail"]) for row in reversed(self.log.recent())
                          if row["action"] == "end scheduled link"],
                         [("ada", MESA, EVENT_1, "Sunday Net"), ("ada", CANYON, EVENT_1, "Sunday Net")])

    async def test_pages_say_that_it_is_ending_with_nothing_new_in_what_they_are_sent(self):
        await self.net(MESA, CANYON)
        page, _ = await self.open()
        gate = self.commands_wait(EVENT_1)
        await self.end(confirm=BOTH)
        await self.engine.publish_link_ends()
        now = (await self.received(page))[-1]["data"][EVENT_1]["now"]
        self.assertEqual(now, {"name": "Sunday Net", "ends": at("20:15"), "ends_label": "20:15", "waiting": False})
        self.assertEqual(await self.offer(), {"name": "Sunday Net", "may_end": False, "ending": ["Sunday Net"]})
        gate.set()
        await self.done()
        self.assertEqual(await self.offer(), {"name": "", "may_end": False, "ending": []})


class RightsTests(AgendaCase):
    async def refused(self, user, status):
        for body in ({}, {"confirm": BOTH}, {"confirm": CANYON_ONLY}):
            self.assertEqual((await self.end(user, **body))[0], status)
        await self.done()
        self.assertEqual((self.sent, self.where(CANYON)), ([], [{EVENT_1}]))

    async def test_who_may_end_only_some_of_them_is_not_offered_it_and_refused(self):
        await self.net(MESA, CANYON)  # op may not control Mesa Peak
        self.assertFalse((await self.offer("op"))["may_end"])
        await self.refused("op", 403)

    async def test_who_may_end_them_all_may(self):
        await self.begin()
        self.assertTrue((await self.offer("op"))["may_end"])
        self.assertTrue((await self.end("op", confirm=CANYON_ONLY))[1]["ok"])
        await self.done()
        self.assertEqual(self.where(CANYON), [{HUB}])

    async def test_viewers_and_visitors_may_neither_ask_nor_end(self):
        await self.begin()
        for user in ("vic", None):
            self.assertEqual((await self.call("GET", f"/on-now/{EVENT_1}", user=user))[0], 401)
            await self.refused(user, 401)


class ChangedTests(FaultCase, AgendaCase):
    async def test_it_asks_again_when_the_runs_changed_meanwhile(self):
        await self.net(MESA, CANYON)
        self.assertEqual((await self.end())[1]["confirm"], BOTH)
        mesa = next(run.id for run in self.store.runs() if run.node == MESA)
        await self.end_now(run=mesa, confirm="End Sunday Net now? Mesa Peak goes back to where it was.")
        await self.done()
        self.sent.clear()
        self.assertEqual(await self.end(confirm=BOTH), (200, {"ok": False, "confirm": CANYON_ONLY}))
        self.assertEqual((self.sent, self.where(CANYON)), ([], [{EVENT_1}]))

    async def test_one_whose_node_has_just_left_is_left_out(self):
        await self.net(MESA, CANYON)
        self.drop(MESA, EVENT_1)
        self.dial(EVENT_2, MESA)
        self.assertEqual((await self.end())[1]["confirm"], CANYON_ONLY)
        self.assertTrue((await self.end(confirm=CANYON_ONLY))[1]["ok"])
        await self.done()
        self.assertEqual(self.where(MESA, CANYON), [{EVENT_2}, {HUB}])

    async def test_one_moved_by_hand_no_longer_counts(self):
        await self.net(MESA, CANYON)
        self.drop(MESA, EVENT_1)
        await self.engine.link_runner.look_for_moved()
        self.assertTrue((await self.offer("op"))["may_end"])  # what is left is all op's
        self.drop(CANYON, EVENT_1)
        await self.engine.link_runner.look_for_moved()
        self.assertEqual((await self.offer())["name"], "")

    async def test_one_that_was_just_linked_back_counts_again(self):
        await self.net(MESA, CANYON)
        self.drop(MESA, EVENT_1)
        await self.engine.link_runner.look_for_moved()
        self.dial(EVENT_1, MESA)
        self.assertEqual((await self.end("op"))[0], 403)  # who may not control it can't end only the rest
        self.assertEqual(await self.end(), (200, {"ok": False, "confirm": BOTH}))
        self.assertTrue((await self.end(confirm=BOTH))[1]["ok"])
        await self.done()
        self.assertEqual((self.where(MESA, CANYON), self.store.runs()), ([{HUB}, {HUB}], []))

    async def test_one_that_was_moved_stays_left_out_while_nobody_can_tell(self):
        await self.net(MESA, CANYON)
        self.drop(MESA, EVENT_1)
        await self.engine.link_runner.look_for_moved()
        self.silent = {EVENT_1}
        self.assertEqual((await self.end())[1]["confirm"], CANYON_ONLY)

    async def test_none_whose_node_was_there_before_the_start(self):
        await self.begin(CANYON, HUB)
        self.assertEqual(await self.offer(hub=HUB), {"name": "Sunday Net", "may_end": False, "ending": []})
        for body in ({}, {"confirm": CANYON_ONLY}):
            status, answer = await self.end(hub=HUB, **body)
            self.assertEqual((status, answer["error"]),
                             (400, "Canyon Point was on Hub without Sunday Net, so there is nothing to put back"))
        self.drop(MESA, HUB)
        self.dial(EVENT_1, MESA)
        self.schedule(MESA, HUB, "20:20")
        await self.tick("20:20")
        self.assertEqual((await self.end(hub=HUB))[1]["confirm"], "End Sunday Net now? Mesa Peak goes back to where it was.")

    async def test_not_while_one_of_them_is_still_starting(self):
        self.schedule(CANYON, EVENT_2)
        self.schedule(EVENT_2, OUTSIDE)
        gate = self.commands_wait(HUB)  # which lets go of Canyon Point
        self.now = at("19:45")
        start = asyncio.create_task(self.engine.link_runner.tick(self.now))
        while sorted(run.phase for run in self.store.runs()) != ["linked", "starting"]:
            await asyncio.sleep(0.01)
        self.assertEqual(await self.offer(hub=EVENT_2), {"name": "Sunday Net", "may_end": False, "ending": []})
        for body in ({}, {"confirm": "End Sunday Net now? Event 2 goes back to where it was."}):
            self.assertEqual(await self.end(hub=EVENT_2, **body), (400, {"error": "Sunday Net is still starting. Try again in a moment"}))
        gate.set()
        await start
        self.assertTrue((await self.offer(hub=EVENT_2))["may_end"])

    async def test_one_that_is_ending_or_over_is_not_ended_twice(self):
        await self.net(MESA, CANYON)
        gate = self.commands_wait(EVENT_1)
        await self.end(confirm=BOTH)
        self.assertEqual(await self.end(confirm=BOTH), (400, {"error": "Sunday Net is already ending"}))
        gate.set()
        await self.done()
        self.assertEqual(len(self.sent), 4)
        self.assertEqual(await self.end(confirm=BOTH), (404, {"error": "that scheduled link is over already"}))

    async def test_two_people_at_once_send_it_once(self):
        await self.net(MESA, CANYON)
        self.auth.update_user("op", "operator", [MESA, CANYON, EVENT_1])
        answers = await asyncio.gather(*(self.end(user, confirm=BOTH) for user in ("ada", "op")))
        self.assertIn(200, [status for status, _ in answers])
        await self.done()
        self.assertEqual((len(self.sent), self.where(MESA, CANYON), self.flags()), (4, [{HUB}, {HUB}], {}))

    async def test_it_says_which_one_it_could_not_end_yet(self):
        self.schedule(MESA, EVENT_1)
        self.schedule(CANYON, EVENT_1)
        self.refuse(f"{HUB} ilink 11 {CANYON}")
        await self.tick("19:45")
        gate = self.commands_wait(HUB)
        tick = asyncio.create_task(self.engine.link_runner.tick(self.now))  # it tries again to drop Canyon Point's old link
        while HUB not in self.engine.verbs._busy:
            await asyncio.sleep(0.01)
        with mock.patch.object(scheduled_links_runner, "END_NOW_WAIT", 0.05):
            self.assertEqual(await self.end(confirm=BOTH),
                             (400, {"error": "Ending Sunday Net now, but not yet for Canyon Point. Try again in a moment"}))
        gate.set()
        await tick
        await self.done()
        self.assertEqual((self.where(MESA), EVENT_1 in self.linked(CANYON)), ([{HUB}], True))


if __name__ == "__main__":
    unittest.main()
