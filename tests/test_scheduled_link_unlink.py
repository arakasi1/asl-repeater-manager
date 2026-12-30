"""Dropping the link that a running scheduled link made, by hand (#362, spec #358): the question offers to end that one,
to only unlink, or to cancel.

The verbs' routes and the runner on one fake network and the test's clock. Windows run Sunday 19:45 to 21:00 unless a
test says otherwise.
"""

import asyncio
import unittest

from test_bridge_kept_schedule import KeepCase
from test_bridge_watch import BRIDGE
from test_link_alerts import AlertCase
from test_run_summaries import RunCase
from test_scheduled_link_end_now import EndNowCase
from test_scheduled_link_faults import FaultCase
from test_scheduled_links import CANYON, EVENT_1, EVENT_2, EVENT_GUEST, HUB, MESA, OUTSIDE, STATEWIDE, at

from asl_rm.ami import AmiError
from asl_rm.schedule import Job, run_label


GUEST = "1957"  # dials into the bridge


def until(clock="21:00"):
    return run_label(at(clock))


class UnlinkCase(EndNowCase):
    async def verb(self, verb, user="ada", **body):
        response = await self.client.post(f"/api/network/{verb}", headers=self.cookie(user), json=body)
        return response.status, await response.json()

    def asked(self, first="Remove Canyon Point from Event 1?", node="Canyon Point", target="Event 1", name="Sunday Net"):
        return (f"{first} {name} has {node} on {target} until {until()}. Ending it also puts {node} back where it was.")

    async def asks(self, verb, question, offers="Sunday Net", **body):
        """The verb asks this, offers to end that scheduled link, or with None none, and nothing has happened."""
        sent = list(self.sent)
        status, answer = await self.verb(verb, **body)
        self.assertEqual((status, answer), (200, {"ok": False, "confirm": question, **({"end": offers} if offers else {})}))
        self.assertEqual(self.sent, sent)
        return answer["confirm"]

    async def only_unlink(self, verb="remove", **body):
        """Ask, and answer Only unlink."""
        body = body or {"node": EVENT_1, "target": CANYON}
        _, asked = await self.verb(verb, **body)
        self.assertIn("end", asked)
        status, answer = await self.verb(verb, **body, confirm=asked["confirm"], end=False)
        self.assertEqual((status, answer["ok"]), (200, True), answer)
        return answer

    async def nothing_more(self, node=CANYON, on=(), clocks=("20:15:10", "20:30", "21:00", "21:20", "22:00")):
        """The run is over and stays so: nothing is sent, no ⚠, and the node is only where it was left."""
        self.assertEqual((self.store.runs(), self.engine.link_runner.link_names()), ([], {}))
        for clock in clocks:
            await self.tick(clock)
            self.assertEqual((self.sent, set(self.linked(node)), self.flags()), ([], set(on), {}), clock)


class QuestionTests(UnlinkCase):
    async def test_remove_names_the_scheduled_link_and_its_end_time(self):
        await self.begin()
        await self.asks("remove", self.asked(), node=EVENT_1, target=CANYON)

    async def test_disconnect_does_too(self):
        await self.begin()
        await self.asks("disconnect", self.asked("Disconnect Canyon Point? It will be in no hub."), node=CANYON)

    async def test_from_either_hub_whichever_was_linked(self):
        await self.begin(EVENT_1, HUB)
        for hub, other, first in ((EVENT_1, HUB, "Remove Hub from Event 1?"), (HUB, EVENT_1, "Remove Event 1 from Hub?")):
            await self.asks("remove", self.asked(first, "Event 1", "Hub"), node=hub, target=other)

    async def test_while_it_waits_for_a_pause(self):
        await self.begin(clock="20:59")
        self.now = at("21:01")
        self.engine.ear._since.clear()
        await self.engine.link_runner.tick(self.now)
        await self.asks("remove", f"Remove Canyon Point from Event 1? Sunday Net has Canyon Point on Event 1. It was to end at "
                                  f"{until()} and waits for a pause. Ending it also puts Canyon Point back where it was.",
                        node=EVENT_1, target=CANYON)
        await self.only_unlink()
        await self.nothing_more(clocks=("21:01:10", "21:20", "22:00"))

    async def test_any_other_link_has_the_question_it_has_today(self):
        await self.begin()
        await self.asks("remove", "Remove Mesa Peak from Hub?", None, node=HUB, target=MESA)
        await self.asks("disconnect", "Disconnect Mesa Peak? It will be in no hub.", None, node=MESA)
        await self.asks("remove", f"Remove {EVENT_GUEST} from Event 1?", None, node=EVENT_1, target=EVENT_GUEST)

    async def test_one_that_was_there_before_the_start_too(self):
        await self.begin(CANYON, HUB)
        question = await self.asks("remove", "Remove Canyon Point from Hub?", None, node=HUB, target=CANYON)
        await self.verb("remove", node=HUB, target=CANYON, confirm=question)
        self.assertEqual(len(self.store.runs()), 1)  # as before


class EndTests(UnlinkCase):
    async def test_end_ends_that_one_as_end_now_does_and_removes_nothing(self):
        for verb, body in (("remove", {"node": EVENT_1, "target": CANYON}), ("disconnect", {"node": CANYON})):
            with self.subTest(verb):
                self.now = at("19:00")
                link = await self.begin()
                _, asked = await self.verb(verb, user="op", **body)
                answer = await self.verb(verb, user="op", **body, confirm=asked["confirm"], end=True)
                self.assertEqual(answer, (200, {"ok": True, "message": "Ending Sunday Net now"}))
                await self.done()
                self.assertEqual(self.sent, [f"{EVENT_1} ilink 11 {CANYON}", f"{HUB} ilink 13 {CANYON}"])
                self.assertEqual((set(self.linked(CANYON)), self.store.runs(), self.flags()), ({HUB}, [], {}))
                self.assertEqual(self.result(link), "ended, back on Hub")
                mine = [(row["action"], row["node"], row["target"], row["detail"]) for row in self.log.recent() if row["user"] == "op"]
                self.assertEqual(mine[0], ("end scheduled link", CANYON, EVENT_1, "Sunday Net"))
                self.assertNotIn(verb, " ".join(action for action, *_ in mine))
                self.store.delete(link.id)

    async def test_only_that_run_of_a_net_of_several(self):
        self.schedule(MESA, EVENT_1)
        await self.begin()
        _, asked = await self.verb("disconnect", node=CANYON)
        await self.verb("disconnect", node=CANYON, confirm=asked["confirm"], end=True)
        await self.done()
        self.assertEqual((set(self.linked(CANYON)), set(self.linked(MESA))), ({HUB}, {EVENT_1}))

    async def test_a_link_that_no_scheduled_link_made_is_never_removed_by_it(self):
        await self.asks("remove", "Remove Canyon Point from Hub?", None, node=HUB, target=CANYON,
                        confirm="Remove Canyon Point from Hub?", end=True)


class OnlyUnlinkTests(UnlinkCase):
    async def test_it_drops_the_link_and_the_run_is_over(self):
        for verb, body in (("remove", {"node": EVENT_1, "target": CANYON}), ("disconnect", {"node": CANYON})):
            with self.subTest(verb):
                self.now = at("19:00")
                link = await self.begin()
                answer = await self.only_unlink(verb, **body)
                self.assertEqual((answer["undo"], self.sent), (10.0, [f"{EVENT_1} ilink 11 {CANYON}"]))
                self.assertEqual(self.result(link), "Canyon Point was unlinked from Event 1 by hand, so nothing was put back")
                self.assertIn(("remove from hub", EVENT_1, CANYON, "done") if verb == "remove"
                              else ("disconnect repeater", CANYON, "", "done"), self.entries())
                await self.nothing_more()
                self.links.links = [each for each in self.links.links if CANYON not in (each.caller, each.callee)]
                self.dial(HUB, CANYON)
                self.store.delete(link.id)

    async def test_a_confirmed_request_that_does_not_say_which_means_it(self):
        await self.begin()
        _, asked = await self.verb("disconnect", node=CANYON)
        status, answer = await self.verb("disconnect", node=CANYON, confirm=asked["confirm"])
        self.assertEqual((status, answer["ok"]), (200, True))
        await self.nothing_more()

    async def test_the_window_does_not_start_again_but_the_next_one_does(self):
        await self.save()
        await self.tick("19:45")
        await self.only_unlink()  # within the minute it started
        await self.nothing_more(clocks=("19:45:10",))
        await self.call("PUT", "/1", **{**self.NET, "name": "Evening Net", "end": "22:00"})
        await self.restart()
        await self.nothing_more(clocks=("19:45:20", "20:30", "21:00", "22:00"))
        await self.tick("19:45", day=24)
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})

    async def test_undo_makes_an_ordinary_link(self):
        for verb, body in (("remove", {"node": EVENT_1, "target": CANYON}), ("disconnect", {"node": CANYON})):
            with self.subTest(verb):
                self.now = at("19:00")
                link = await self.begin()
                await self.only_unlink(verb, **body)
                status, answer = await self.verb("undo")
                self.assertEqual((status, answer["ok"]), (200, True), answer)
                await self.nothing_more(on=[EVENT_1])
                await self.asks("remove", "Remove Canyon Point from Event 1?", None, node=EVENT_1, target=CANYON)
                self.drop(CANYON, EVENT_1)
                self.dial(HUB, CANYON)
                self.store.delete(link.id)

    async def test_a_hubs_link_to_an_outside_node(self):
        await self.begin(EVENT_1, OUTSIDE)
        await self.only_unlink(node=EVENT_1, target=OUTSIDE)
        self.assertEqual(self.sent, [f"{EVENT_1} ilink 11 {OUTSIDE}"])
        await self.nothing_more(EVENT_1)

    async def test_a_link_that_someone_put_back_is_the_scheduled_links_still(self):
        await self.begin()
        self.drop(CANYON, EVENT_1)
        await self.engine.link_runner.look_for_moved()
        self.dial(EVENT_1, CANYON)
        await self.only_unlink()
        await self.nothing_more()


class StaleTests(UnlinkCase):
    async def test_it_asks_again_when_one_started_meanwhile(self):
        self.drop(CANYON, HUB)
        self.dial(EVENT_1, CANYON)
        question = await self.asks("remove", "Remove Canyon Point from Event 1?", None, node=EVENT_1, target=CANYON)
        self.drop(CANYON, EVENT_1)
        await self.begin()
        await self.asks("remove", self.asked(), node=EVENT_1, target=CANYON, confirm=question)

    async def test_it_asks_again_when_that_one_ended_meanwhile(self):
        for end in (True, False):
            with self.subTest(end=end):
                self.now = at("19:00")
                link = await self.begin()
                question = await self.asks("remove", self.asked(), node=EVENT_1, target=CANYON)
                await self.tick("21:00")
                self.drop(CANYON, HUB)
                self.dial(EVENT_1, CANYON)  # linked again since, by someone
                self.sent.clear()
                await self.asks("remove", "Remove Canyon Point from Event 1?", None, node=EVENT_1, target=CANYON,
                                confirm=question, end=end)
                self.drop(CANYON, EVENT_1)
                self.dial(HUB, CANYON)
                self.store.delete(link.id)

    async def test_it_waits_for_a_tick_that_is_working_on_it(self):
        self.on_send = lambda command, local: "Error: try later" if command.endswith(f"{HUB} ilink 11 {CANYON}") else None
        self.schedule(CANYON, EVENT_1)
        await self.tick("19:45")
        self.on_send = None
        question = await self.asks("remove", self.asked(), node=EVENT_1, target=CANYON)
        gate = self.commands_wait(HUB)
        tick = asyncio.create_task(self.engine.link_runner.tick(self.now))  # drops the old link that was refused
        while not self.engine.verbs._busy:
            await asyncio.sleep(0.01)
        answer = asyncio.create_task(self.verb("remove", node=EVENT_1, target=CANYON, confirm=question))
        await asyncio.sleep(0.1)
        self.assertFalse(answer.done())
        gate.set()
        await tick
        status, data = await answer
        self.assertEqual((status, data["ok"], self.linked(CANYON), self.store.runs()), (200, True, {}, []), data)

    async def test_two_people_at_once(self):
        await self.begin()
        question = await self.asks("remove", self.asked(), node=EVENT_1, target=CANYON)
        answers = await asyncio.gather(*(self.verb("remove", user, node=EVENT_1, target=CANYON, confirm=question)
                                         for user in ("ada", "op")))
        self.assertEqual(sorted(status for status, _ in answers), [200, 400])
        self.assertEqual(self.sent, [f"{EVENT_1} ilink 11 {CANYON}"])
        await self.nothing_more()


class SavedTests(UnlinkCase):
    async def test_a_stop_as_the_drop_is_sent_does_not_bring_the_run_back(self):
        for carried_out in (False, True):
            with self.subTest(carried_out=carried_out):
                await self.engine.close()
                await self.asyncSetUp()
                await self.begin()
                _, asked = await self.verb("remove", node=EVENT_1, target=CANYON)
                self.scripted.stop_after(0, carried_out=carried_out, error=asyncio.CancelledError)
                try:
                    await self.verb("remove", node=EVENT_1, target=CANYON, confirm=asked["confirm"])
                except Exception:
                    pass  # it was stopped before it answered
                await self.restart()
                await self.tick("20:15:10")
                self.assertEqual((self.linked(CANYON), self.flags()), ({}, {}))
                await self.nothing_more(clocks=("20:15:20", "21:00", "22:00"))


class SilentTests(AlertCase, UnlinkCase):
    async def test_a_stop_as_the_drop_is_sent_plays_nothing_either(self):
        for node, target, hub, far in ((CANYON, EVENT_1, EVENT_1, CANYON), (EVENT_1, OUTSIDE, EVENT_1, OUTSIDE)):
            for carried_out in (False, True):
                with self.subTest(node=node, carried_out=carried_out):
                    await self.engine.close()
                    await self.asyncSetUp()
                    await self.linked_for_a_while(node, target)
                    self.now = at("20:15")
                    _, asked = await self.verb("remove", node=hub, target=far)
                    self.scripted.stop_after(0, carried_out=carried_out, error=asyncio.CancelledError)
                    try:
                        await self.verb("remove", node=hub, target=far, confirm=asked["confirm"])
                    except Exception:
                        pass  # it was stopped before it answered
                    self.assertEqual(len(self.store.runs()), 1)
                    await self.restart()
                    await self.tick("20:15:10")
                    self.assertEqual((self.store.runs(), target in self.linked(node)), ([], False))
                    self.assertEqual((self.alerts(), self.heard()), ([], []))


class RefusedTests(FaultCase, UnlinkCase):
    async def test_a_drop_that_is_refused_leaves_the_run_as_it_was(self):
        link = await self.begin()
        self.refuse(f"{EVENT_1} ilink 11 {CANYON}")
        _, asked = await self.verb("remove", node=EVENT_1, target=CANYON)
        _, answer = await self.verb("remove", node=EVENT_1, target=CANYON, confirm=asked["confirm"])
        self.assertFalse(answer["ok"])
        self.on_send = None
        await self.tick("20:30")
        self.assertEqual((self.sent, set(self.linked(CANYON))), ([], {EVENT_1}))
        await self.asks("remove", self.asked(), node=EVENT_1, target=CANYON)
        await self.tick("21:00")
        self.assertEqual((set(self.linked(CANYON)), self.result(link), self.flags()), ({HUB}, "ended, back on Hub", {}))

    async def test_a_drop_that_was_taken_and_did_nothing_leaves_it_too(self):
        await self.begin()
        self.refuse(f"{EVENT_1} ilink 11 {CANYON}", reply="OK")
        await self.only_unlink()
        self.on_send = None
        await self.tick("21:00")
        self.assertEqual((set(self.linked(CANYON)), self.flags()), ({HUB}, {}))

    async def test_a_drop_whose_answer_was_lost_goes_by_the_links(self):
        for gone in (True, False):
            with self.subTest(gone=gone):
                await self.engine.close()
                await self.asyncSetUp()
                await self.begin()
                _, asked = await self.verb("remove", node=EVENT_1, target=CANYON)

                def lost(_command, _local, gone=gone):
                    if gone:
                        self.drop(CANYON, EVENT_1)
                    raise AmiError("AMI connection dropped")

                self.on_send = lost
                _, answer = await self.verb("remove", node=EVENT_1, target=CANYON, confirm=asked["confirm"])
                self.assertFalse(answer["ok"])
                self.on_send = None
                if gone:
                    await self.nothing_more()
                else:
                    await self.tick("21:00")
                    self.assertEqual((set(self.linked(CANYON)), self.flags()), ({HUB}, {}))


class BridgeTests(KeepCase, UnlinkCase):
    def asked_bridge(self, first):
        return self.asked(first, "DMR Bridge", "Event 2")

    async def test_the_two_ways_for_its_own(self):
        for verb, body, first in (("remove", {"node": EVENT_2, "target": BRIDGE}, "Remove DMR Bridge from Event 2?"),
                                  ("disconnect", {"node": BRIDGE}, "Disconnect DMR Bridge? It will be in no hub.")):
            for end in (True, False):
                with self.subTest(verb, end=end):
                    self.now = at("19:00")
                    link = await self.begin(BRIDGE, EVENT_2)
                    question = await self.asks(verb, self.asked_bridge(first), **body)
                    await self.verb(verb, **body, confirm=question, end=end)
                    await self.done()
                    self.assertEqual((self.in_hub(), self.store.runs(), self.out()), ({HUB} if end else set(), [], []))
                    if not end:
                        for clock in ("20:16", "21:00", "21:30"):
                            await self.watch(clock)
                            await self.tick(clock)
                        self.assertEqual((self.in_hub(), self.flags()), (set(), {}))
                        self.dial(BRIDGE, HUB)
                    self.store.delete(link.id)

    async def test_out_of_the_target_for_an_outside_link_disconnect_asks_too(self):
        await self.begin(BRIDGE, EVENT_2)
        self.dial(EVENT_2, STATEWIDE)
        await self.watch()
        self.assertEqual(self.in_hub(), set())
        self.sent.clear()
        question = await self.asks("disconnect", self.asked_bridge("Disconnect DMR Bridge? It won't go back to Event 2."), node=BRIDGE)
        await self.verb("disconnect", node=BRIDGE, confirm=question, end=False)
        self.drop(EVENT_2, STATEWIDE)
        await self.watch("20:20")
        await self.nothing_more(BRIDGE)

    async def out_with_a_guest(self):
        """The bridge is out of its target for an outside link, and someone has dialed into it meanwhile."""
        link = await self.begin(BRIDGE, EVENT_2)
        self.dial(EVENT_2, STATEWIDE)
        await self.watch()
        self.dial(GUEST, BRIDGE)
        self.assertEqual(self.in_hub(), {GUEST})
        self.sent.clear()
        question = await self.asks("disconnect", self.asked_bridge("Disconnect DMR Bridge? It won't go back to Event 2."), node=BRIDGE)
        return link, question

    async def test_and_so_when_someone_has_dialed_into_it(self):
        _, question = await self.out_with_a_guest()
        await self.verb("disconnect", node=BRIDGE, confirm=question, end=False)
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {GUEST}"])
        self.drop(EVENT_2, STATEWIDE)
        await self.watch("20:20")
        await self.nothing_more(BRIDGE)

    async def test_end_then_takes_it_home_and_leaves_the_guest(self):
        link, question = await self.out_with_a_guest()
        await self.verb("disconnect", node=BRIDGE, confirm=question, end=True)
        await self.done()
        self.assertEqual((self.in_hub(), self.store.runs(), self.out(), self.flags()), ({HUB, GUEST}, [], [], {}))
        self.assertEqual(self.result(link), "ended, back on Hub")

    async def test_a_guest_that_could_not_be_dropped_does_not_keep_the_run(self):
        _, question = await self.out_with_a_guest()
        self.on_send = lambda command, local: "Error: try later"
        _, answer = await self.verb("disconnect", node=BRIDGE, confirm=question, end=False)
        self.assertFalse(answer["ok"])
        self.on_send = None
        self.drop(EVENT_2, STATEWIDE)
        await self.watch("20:20")  # it won't go back to Event 2 all the same
        self.sent.clear()
        await self.nothing_more(BRIDGE, on=[GUEST])

    async def test_undo_of_one_that_was_kept_in_is_refused_while_its_hub_links_out(self):
        for verb, body in (("remove", {"node": EVENT_2, "target": BRIDGE}), ("disconnect", {"node": BRIDGE})):
            with self.subTest(verb):
                await self.engine.close()
                await self.asyncSetUp()
                self.dial(EVENT_2, STATEWIDE)
                await self.begin(BRIDGE, EVENT_2, keep_in=True)
                await self.watch()
                self.assertEqual(self.in_hub(), {EVENT_2})
                await self.only_unlink(verb, **body)
                self.sent.clear()
                status, answer = await self.verb("undo")
                self.assertEqual((status, answer["error"]), (
                    400, f"Event 2 is linked out to {STATEWIDE}, so DMR Bridge can't join it until that link ends"))
                self.assertEqual((self.sent, self.in_hub(), self.out()), ([], set(), []))
                await self.watch("20:16")
                await self.nothing_more(BRIDGE)

    async def test_undo_of_one_that_was_kept_in_works_once_its_hub_no_longer_links_out(self):
        self.dial(EVENT_2, STATEWIDE)
        await self.begin(BRIDGE, EVENT_2, keep_in=True)
        await self.only_unlink("disconnect", node=BRIDGE)
        self.drop(EVENT_2, STATEWIDE)
        self.assertTrue((await self.verb("undo"))[1]["ok"])
        await self.watch("20:16")
        await self.nothing_more(BRIDGE, on=[EVENT_2])

    async def test_one_that_a_hubs_run_kept_in_stays_as_its_link_is_removed(self):
        self.keep()
        await self.tick("19:45")
        self.now = at("20:15")
        await self.watch()
        await self.only_unlink(node=HUB, target=STATEWIDE)
        self.assertEqual((self.sent, self.in_hub()), ([f"{HUB} ilink 11 {STATEWIDE}"], {HUB}))
        await self.stays("20:15:02")
        await self.stays("20:15:32")
        self.dial(HUB, STATEWIDE)  # by hand, which nobody chose to keep it in for
        await self.leaves("20:15:34")


class OtherWaysTests(UnlinkCase):
    async def test_they_still_count_as_moved_by_hand(self):
        async def link_to():
            _, asked = await self.verb("move", node=CANYON, target=EVENT_2)
            self.assertNotIn("Sunday Net", asked["confirm"])
            self.assertNotIn("end", asked)
            await self.verb("move", node=CANYON, target=EVENT_2, confirm=asked["confirm"])

        async def scheduled():
            await self.engine.run_scheduled(Job(EVENT_1, "remove", "20:15", [6], "ada", target=CANYON))

        async def advanced_controls():
            response = await self.client.post("/api/command", headers=self.cookie("ada"),
                                              json={"node": EVENT_1, "action": "disconnect", "target": CANYON})
            self.assertEqual((response.status, (await response.json())["ok"]), (200, True))

        async def outside_the_dashboard():
            self.drop(CANYON, EVENT_1)

        for way in (link_to, scheduled, advanced_controls, outside_the_dashboard):
            with self.subTest(way.__name__):
                await self.engine.close()
                await self.asyncSetUp()
                link = await self.begin()
                await way()
                self.assertNotIn(EVENT_1, self.linked(CANYON))
                await self.tick("20:30")
                self.assertEqual(len(self.store.runs()), 1)
                await self.tick("21:00")
                self.assertIn("had already left Event 1", self.result(link))


class FiguresTests(RunCase):
    async def test_they_stop_as_it_is_unlinked(self):
        self.schedule(EVENT_1, OUTSIDE)
        await self.loop("19:45")
        await self.said(MESA, "20:00", on=[EVENT_1])
        self.now = at("20:15")
        await self.engine.link_runner.unlink(lambda: self.engine.verbs.remove(EVENT_1, OUTSIDE), "ada")
        await self.said(MESA, "20:20", on=[EVENT_1])
        await self.loop("20:30")
        run = await self.run_shown()
        self.assertEqual([self.clock(run[key]) for key in ("planned_end", "dropped")], ["21:00:00", "20:15:00"])
        self.assertEqual(self.by_repeater(run), {MESA: (1, 0, 10.0)})


if __name__ == "__main__":
    unittest.main()
