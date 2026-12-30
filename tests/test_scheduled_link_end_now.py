"""End now for one running scheduled link (#360, spec #358): its normal end, begun early by hand.

The routes of the Scheduled links dialog and the runner on one fake network and the test's clock. Windows run Sunday
19:45 to 21:00 unless a test says otherwise. ``done`` waits for what an End now started, which its answer doesn't.
"""

import asyncio
import unittest

from asl_rm.link_ends import link_ends
from test_bridge_kept_schedule import KeepCase
from test_bridge_watch import BRIDGE
from test_hub_schedule import HubScheduleCase
from test_link_alerts import LEAVES, LEFT, AlertCase
from test_run_summaries import RunCase
from test_scheduled_link_faults import FaultCase
from test_scheduled_links import (
    CANYON, EVENT_1, EVENT_2, EVENT_GUEST, HUB, MESA, OUTSIDE, RIDGE, STATEWIDE, SiteCase, at,
)

QUESTION = "End Sunday Net now? Canyon Point goes back to where it was."


class EndNowCase(SiteCase):
    async def begin(self, node=CANYON, target=EVENT_1, clock="20:15", **more):
        """Run a start, and go on to ``clock``."""
        link = self.schedule(node, target, **more)
        await self.tick(link.start)
        self.assertIn(target, self.linked(node))
        await self.tick(clock)
        self.sent.clear()
        return link

    async def end_now(self, user="ada", run=None, **body):
        run = self.store.runs()[0].id if run is None else run
        return await self.call("POST", f"/running/{run}/end", user=user, **body)

    def commands_wait(self, node):
        """What is sent to this node waits for the event returned; reads don't."""
        self.scripted.read = self.scripted.nodes.read
        gate = self.scripted.slow[node] = asyncio.Event()
        return gate

    async def done(self):
        """All the engine started is done."""
        while self.engine._link_ticks:
            await asyncio.wait(self.engine._link_ticks)
            await asyncio.sleep(0)  # for the engine to let go of what is done

    async def ended(self, **more):
        """Say yes to the question, and let the end finish."""
        status, answer = await self.end_now(confirm=QUESTION, **more)
        self.assertEqual((status, answer.get("ok")), (200, True), answer)
        await self.done()


class EndTests(EndNowCase):
    async def test_it_asks_then_drops_the_link_and_puts_the_old_one_back(self):
        link = await self.begin()
        self.assertEqual(await self.end_now(), (200, {"ok": False, "confirm": QUESTION}))
        self.assertEqual((self.sent, set(self.linked(CANYON))), ([], {EVENT_1}))
        await self.ended()
        self.assertEqual(self.sent, [f"{EVENT_1} ilink 11 {CANYON}", f"{HUB} ilink 13 {CANYON}"])
        self.assertEqual((set(self.linked(CANYON)), self.store.runs(), self.flags()), ({HUB}, [], {}))
        self.assertEqual(self.result(link), "ended, back on Hub")


    async def test_it_ends_the_wait_for_a_pause(self):
        for local in (False, True):
            with self.subTest(local=local):
                self.now = at("19:00")
                link = await self.begin(clock="20:59")
                for clock in ("21:00", *(["21:10"] if local else [])):
                    self.now = at(clock)
                    self.engine.ear._since.clear()  # nobody has been listening for long enough to call it quiet
                    await self.engine.link_runner.tick(self.now)
                self.assertIn("waiting", self.result(link))
                self.assertEqual(set(self.linked(CANYON)), {EVENT_1})
                await self.ended()
                self.assertEqual((set(self.linked(CANYON)), self.result(link)), ({HUB}, "ended, back on Hub"))
                self.store.delete(link.id)

    async def test_a_node_that_had_no_link_has_none_again(self):
        self.drop(CANYON, HUB)
        await self.begin()
        await self.ended()
        self.assertEqual((self.linked(CANYON), self.flags()), ({}, {}))

    async def test_an_outside_link_of_a_hub_that_is_on_no_hubs_agenda(self):
        await self.begin(EVENT_1, OUTSIDE)
        status, answer = await self.end_now(confirm="End Sunday Net now? Event 1 goes back to where it was.")
        self.assertEqual((status, answer), (200, {"ok": True, "message": "Ending Sunday Net now"}))
        await self.done()
        self.assertEqual(set(self.linked(EVENT_1)), {EVENT_GUEST})

    async def test_only_that_run_of_a_net_of_several(self):
        self.schedule(MESA, EVENT_1)
        await self.begin()
        [canyon] = [run.id for run in self.store.runs() if run.node == CANYON]
        await self.ended(run=canyon)
        self.assertEqual((set(self.linked(CANYON)), set(self.linked(MESA))), ({HUB}, {EVENT_1}))
        await self.tick("21:00")
        self.assertEqual(set(self.linked(MESA)), {HUB})

    async def test_the_log_says_who_ended_it_and_that_it_was_by_hand(self):
        await self.begin()
        await self.ended(user="op")
        rows = [(row["user"], row["action"], row["detail"]) for row in reversed(self.log.recent())
                if row["action"] != "scheduled link start"]
        # The person's own entry is on this machine's clock, so it comes first here.
        self.assertEqual(rows, [
            ("op", "end scheduled link", "Sunday Net"),
            ("ada", "scheduled link end", "Sunday Net · ended early by hand"),
            ("ada", "scheduled link end", f"Sunday Net · rpt cmd {EVENT_1} ilink 11 {CANYON}"),
            ("ada", "scheduled link restore", f"Sunday Net · rpt cmd {HUB} ilink 13 {CANYON}"),
            ("ada", "scheduled link end", "Sunday Net · ended, back on Hub"),
        ])


class QuestionTests(EndNowCase):
    async def test_a_yes_to_another_question_is_asked_again(self):
        await self.begin()
        status, answer = await self.end_now(confirm="End Monday Net now? Mesa Peak goes back to where it was.")
        self.assertEqual((status, answer), (200, {"ok": False, "confirm": QUESTION}))
        self.assertEqual((self.sent, set(self.linked(CANYON))), ([], {EVENT_1}))


class RightsTests(EndNowCase):
    async def test_an_operator_allowed_on_both_nodes_may_end_one_someone_else_set_up(self):
        await self.begin(owner="ada")
        await self.ended(user="op")
        self.assertEqual(set(self.linked(CANYON)), {HUB})

    async def test_the_links_put_back_are_not_checked(self):
        self.auth.update_user("op", "operator", [CANYON, EVENT_1])
        await self.begin()
        await self.ended(user="op")
        self.assertEqual(set(self.linked(CANYON)), {HUB})

    async def refused(self, *nodes, role="operator"):
        self.auth.update_user("op", role, list(nodes))
        _, listed = await self.call("GET", user="op")
        self.assertEqual([run["may_end"] for run in listed["running"]], [False])
        for body in ({}, {"confirm": QUESTION}):
            self.assertEqual((await self.end_now("op", **body))[0], 403)
        await self.done()
        self.assertEqual((self.sent, set(self.linked(CANYON))), ([], {EVENT_1}))

    async def test_without_the_right_to_its_node_or_its_target_it_is_not_offered_and_refused(self):
        await self.begin()
        await self.refused(CANYON, HUB)
        await self.refused(EVENT_1, HUB)
        self.auth.create_user("part", "long-password", "admin", [CANYON])  # an admin kept to some nodes
        self.tokens["part"] = self.auth.create_session(self.auth.get_user("part"))
        if self.auth.get_user("part").nodes is not None:
            self.assertEqual((await self.end_now("part"))[0], 403)

    async def test_viewers_and_visitors_may_not(self):
        await self.begin()
        for user in ("vic", None):
            self.assertEqual((await self.end_now(user, confirm=QUESTION))[0], 401)
        self.assertEqual(self.sent, [])

    async def test_an_outside_target_takes_the_right_to_the_node_alone(self):
        self.auth.update_user("op", "operator", [EVENT_1])
        await self.begin(EVENT_1, OUTSIDE)
        self.assertEqual((await self.end_now("op"))[0], 200)


class RefusedTests(EndNowCase):
    async def refused(self, why, run=None):
        """Refused with this reason, asked or confirmed, and nothing sent."""
        run = self.store.runs()[0].id if run is None else run
        sent = list(self.sent)
        for body in ({}, {"confirm": QUESTION}):
            status, answer = await self.end_now(run=run, **body)
            self.assertEqual((status, answer["error"]), (404 if "over" in why else 400, why))
        self.assertEqual(self.sent, sent)

    async def offered(self):
        _, listed = await self.call("GET")
        return [run["may_end"] for run in listed["running"]]

    async def test_one_still_starting(self):
        self.schedule(CANYON, EVENT_1)
        gate = self.commands_wait(EVENT_1)
        self.now = at("19:45")
        start = asyncio.create_task(self.engine.link_runner.tick(self.now))
        while not self.store.runs():
            await asyncio.sleep(0.01)
        await self.refused("Sunday Net is still starting. Try again in a moment")
        self.assertEqual(await self.offered(), [False])
        gate.set()
        await start
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})

    async def test_one_that_is_ending_or_over(self):
        await self.begin()
        run = self.store.runs()[0].id
        gate = self.commands_wait(EVENT_1)
        await self.end_now(confirm=QUESTION)
        while not self.engine.verbs._busy:
            await asyncio.sleep(0.01)
        await self.refused("Sunday Net is already ending")
        self.assertEqual(await self.offered(), [False])
        gate.set()
        await self.done()
        self.assertEqual(self.sent, [f"{EVENT_1} ilink 11 {CANYON}", f"{HUB} ilink 13 {CANYON}"])
        await self.refused("that scheduled link is over already", run)

    async def test_two_people_at_once_send_it_once(self):
        await self.begin()
        run = self.store.runs()[0].id
        answers = await asyncio.gather(*(self.end_now(user, run, confirm=QUESTION) for user in ("ada", "op")))
        self.assertEqual(sorted(status for status, _ in answers), [200, 400])
        await self.done()
        self.assertEqual(self.sent, [f"{EVENT_1} ilink 11 {CANYON}", f"{HUB} ilink 13 {CANYON}"])

    async def test_one_whose_node_has_left_its_target(self):
        await self.begin()
        self.drop(CANYON, EVENT_1)
        self.dial(EVENT_2, CANYON)
        self.assertEqual(await self.offered(), [True])  # nobody has looked yet
        await self.refused("Canyon Point has left Event 1, so there is nothing to end")
        await self.engine.link_runner.look_for_moved()
        self.assertEqual(await self.offered(), [False])
        await self.tick("21:00")
        self.assertEqual(set(self.linked(CANYON)), {EVENT_2})

    async def test_not_one_that_someone_put_back_on_its_target(self):
        await self.begin()
        self.drop(CANYON, EVENT_1)
        await self.engine.link_runner.look_for_moved()
        self.dial(EVENT_1, CANYON)
        gate = self.commands_wait(EVENT_1)
        await self.end_now(confirm=QUESTION)
        [run] = self.store.runs()
        self.assertFalse(self.engine.link_runner.has_moved(run))  # so its hub says "ending now"
        gate.set()
        await self.done()
        self.assertEqual(set(self.linked(CANYON)), {HUB})

    async def test_one_whose_node_was_on_its_target_before_the_start(self):
        await self.begin(CANYON, HUB)
        await self.refused("Canyon Point was on Hub without Sunday Net, so there is nothing to put back")
        self.assertEqual(await self.offered(), [False])

    async def test_a_number_that_is_no_run(self):
        for run in ("x", 2 ** 63, 7):
            self.assertEqual((await self.end_now(run=run))[0], 404)


class SavedTests(EndNowCase):
    async def test_a_stop_at_any_step_carries_on_with_it(self):
        for carried_out in (False, True):
            for stop_at in (None, 0, 1):
                with self.subTest(carried_out=carried_out, stop_at=stop_at):
                    await self.engine.close()
                    await self.asyncSetUp()
                    link = await self.begin()
                    if stop_at is None:
                        self.commands_wait(EVENT_1)  # stopped before anything is sent
                    else:
                        self.scripted.stop_after(stop_at, carried_out=carried_out, error=asyncio.CancelledError)
                    await self.end_now(confirm=QUESTION)
                    if stop_at is not None:
                        await self.done()
                    self.assertEqual((len(self.sent), len(self.store.runs())), (0 if stop_at is None else stop_at + 1, 1))
                    await self.restart()
                    self.scripted.slow.clear()
                    await self.tick("20:15:10")
                    self.assertEqual((set(self.linked(CANYON)), self.store.runs(), self.flags()), ({HUB}, [], {}))
                    self.assertEqual(self.result(link), "ended, back on Hub")

    async def test_the_window_does_not_start_again_but_the_next_one_does(self):
        await self.save()
        await self.tick("19:45")
        await self.ended()  # within the minute it started
        self.assertEqual(set(self.linked(CANYON)), {HUB})
        await self.call("PUT", "/1", **{**self.NET, "name": "Evening Net", "end": "22:00"})
        await self.quiet("19:45:20", "19:46:10")
        await self.call("POST", "/1", enabled=False)
        await self.call("POST", "/1", enabled=True)
        await self.quiet("19:46:20")
        await self.restart()
        await self.quiet("19:46:30", "20:30", "21:00", "22:00")
        await self.tick("19:45", day=24)
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})

    async def quiet(self, *clocks):
        for clock in clocks:
            await self.tick(clock)
            self.assertEqual((self.sent, set(self.linked(CANYON))), ([], {HUB}), clock)

    async def test_a_later_start_on_the_same_nodes_goes_ahead_and_may_be_set_up_at_once(self):
        await self.save()
        await self.tick("19:45")
        await self.tick("20:00")
        await self.ended()
        status, answer = await self.save(name="Late Net", start="21:00", end="22:00")
        self.assertEqual(status, 200, answer)
        await self.tick("21:00")
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})

    async def test_a_start_that_meets_it_waits_until_it_is_done(self):
        # Event 1 is joined to Hub, so the two links together would close a loop of the three hubs.
        self.dial(EVENT_1, HUB)
        await self.begin(EVENT_2, EVENT_1, clock="20:59:50")
        self.schedule(HUB, EVENT_2, "21:00", "22:00", name="Late Net")
        gate = self.commands_wait(EVENT_2)
        await self.end_now(confirm="End Sunday Net now? Event 2 goes back to where it was.")
        self.now = at("21:00")
        tick = asyncio.create_task(self.engine.link_runner.tick(self.now))
        await asyncio.sleep(0.05)
        self.assertFalse(tick.done())
        gate.set()
        await tick
        await self.done()
        self.assertEqual((set(self.linked(EVENT_2)), self.flags()), ({HUB}, {}))


class TellTests(HubScheduleCase, EndNowCase):
    async def test_the_answer_does_not_wait_and_pages_say_that_it_is_ending(self):
        await self.begin()
        page, _ = await self.open("vic")
        gate = self.commands_wait(EVENT_1)
        await self.end_now(confirm=QUESTION)
        await self.engine.publish_link_ends()
        self.assertEqual(self.sent, [])
        told = await self.received(page)
        now = told[-1]["data"][EVENT_1]["now"]
        self.assertEqual(set(now), {"name", "ends", "ends_label", "waiting"})  # nothing new in it
        self.assertEqual((now["ends"], now["waiting"]), (at("20:15"), False))  # the page then says "ending now"
        _, listed = await self.call("GET")
        self.assertEqual([(run["ending"], run["may_end"]) for run in listed["running"]], [(True, False)])
        self.assertEqual(link_ends(self.engine.link_runner, self.now)[CANYON][EVENT_1]["rule"], "Ending now, whatever is on the air.")
        gate.set()
        await self.done()
        self.assertIsNone((await self.received(page))[-1]["data"][EVENT_1]["now"])


class FailedTests(FaultCase, EndNowCase):
    async def test_a_drop_that_is_refused_is_tried_again_and_flagged_once(self):
        await self.begin()
        self.on_send = lambda command, local: "Error: try later"
        await self.ended()
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})
        self.assertIn("try later. It is tried again until it works", self.flags()[CANYON])
        await self.tick("20:15:10")
        self.assertEqual(self.failures(), [("scheduled link end", CANYON, EVENT_1, "failed")])
        self.on_send = None
        await self.tick("20:15:20")
        self.assertEqual((set(self.linked(CANYON)), self.store.runs()), ({HUB}, []))

    async def test_a_node_that_does_not_answer_is_let_go_once_it_does(self):
        await self.begin(EVENT_1, OUTSIDE)
        self.silent = {EVENT_1}
        await self.end_now(confirm="End Sunday Net now? Event 1 goes back to where it was.")
        await self.done()
        self.assertIn("Event 1 isn't answering", self.flags()[EVENT_1])
        self.silent = set()
        await self.tick("20:25")
        self.assertEqual((set(self.linked(EVENT_1)), self.store.runs()), ({EVENT_GUEST}, []))

    async def test_an_old_link_the_start_could_not_drop(self):
        self.schedule(CANYON, EVENT_1)
        self.refuse(f"{HUB} ilink 11 {CANYON}")
        await self.tick("19:45")
        self.assertEqual(set(self.linked(CANYON)), {HUB, EVENT_1})
        await self.ended()
        self.assertEqual((set(self.linked(CANYON)), self.store.runs()), ({HUB}, []))


class AlertTests(AlertCase, EndNowCase):
    async def test_a_repeater_is_warned_before_the_drop_and_told_after_it(self):
        await self.linked_for_a_while(CANYON, EVENT_1)
        dropped = []
        self.on_send = lambda command, local: dropped.append(self.now) if "ilink 11" in command else None
        self.now = at("20:15")
        await self.ended()
        self.assertEqual(self.alerts(), [
            (CANYON, "done", f"warning before it goes back: played {LEAVES}"),
            (CANYON, "done", f"confirmation that it has left: played {LEFT}"),
        ])
        warned, told = (play.at for play in self.links.plays)
        self.assertLess(warned, dropped[0])
        self.assertGreater(told, dropped[0])
        self.assertLess(dropped[0], at("20:15:45"))
        self.assertEqual(set(self.linked(CANYON)), {HUB})

    async def test_a_hub_is_told_after_the_drop_only(self):
        await self.linked_for_a_while(EVENT_1, OUTSIDE)
        self.now = at("20:15")
        await self.end_now(confirm="End Sunday Net now? Event 1 goes back to where it was.")
        await self.done()
        self.assertEqual([(node, result) for node, result, _ in self.alerts()], [(EVENT_1, "done")])
        self.assertIn("confirmation that it has left", self.alerts()[0][2])


class BridgeTests(KeepCase, EndNowCase):
    ASKED = "End Sunday Net now? DMR Bridge goes back to where it was."

    async def end_bridge(self):
        status, answer = await self.end_now(confirm=self.ASKED)
        self.assertEqual((status, answer.get("ok")), (200, True), answer)
        await self.done()

    async def test_its_own_goes_home(self):
        link = await self.begin(BRIDGE, EVENT_2)
        await self.end_bridge()
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {EVENT_2}", f"{BRIDGE} ilink 13 {HUB}"])
        self.assertEqual((self.in_hub(), self.result(link), self.flags()), ({HUB}, "ended, back on Hub", {}))

    async def test_its_own_waits_to_go_home_while_home_links_out(self):
        await self.begin(BRIDGE, EVENT_2)
        self.dial(HUB, STATEWIDE)
        await self.watch()
        await self.end_bridge()
        self.assertEqual((self.in_hub(), self.out(), self.store.runs()), (set(), [(HUB, HUB, STATEWIDE)], []))
        self.drop(HUB, STATEWIDE)
        await self.watch()
        self.assertEqual(self.in_hub(), {HUB})

    async def test_out_of_the_target_for_an_outside_link_it_is_still_on_it(self):
        await self.begin(BRIDGE, EVENT_2)
        self.dial(EVENT_2, STATEWIDE)
        await self.watch()
        self.assertEqual(self.in_hub(), set())
        await self.end_bridge()
        self.assertEqual((self.in_hub(), self.out()), ({HUB}, []))

    async def test_one_that_a_hubs_run_kept_in_stays_as_at_its_normal_end(self):
        self.keep()
        await self.tick("19:45")
        self.now = at("20:15")
        self.sent.clear()
        await self.end_now(confirm="End Sunday Net now? Hub goes back to where it was.")
        await self.done()
        self.assertEqual((self.sent, self.in_hub()), ([f"{HUB} ilink 11 {STATEWIDE}"], {HUB}))
        await self.stays("20:15:02")
        await self.stays("20:15:32")
        self.dial(HUB, STATEWIDE)  # by hand, which nobody chose to keep it in for
        await self.leaves("20:15:34")


class FiguresTests(RunCase):
    async def test_they_stop_at_the_real_end(self):
        self.schedule(EVENT_1, OUTSIDE)
        await self.loop("19:45")
        await self.said(RIDGE, "20:00", on=[EVENT_1])
        self.now = at("20:15")
        await self.engine.link_runner.end_now(self.store.runs()[0].id)
        await self.loop("20:15")
        await self.said(MESA, "20:20", on=[EVENT_1])
        await self.loop("20:30")
        run = await self.run_shown()
        self.assertEqual(self.by_repeater(run), {RIDGE: (1, 0, 10.0)})
        self.assertEqual([self.clock(run[key]) for key in ("planned_end", "dropped")], ["21:00:00", "20:15:00"])


if __name__ == "__main__":
    unittest.main()
