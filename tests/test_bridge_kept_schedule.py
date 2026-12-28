"""Bridges (spec #315, #319): a hub's scheduled link that keeps the bridge in (ADR 0007's amendment).

The scheduled-links harness with the bridge 1988 dialed into the hub: ``tick()`` is the runner's, ``watch()`` one round of
the bridge watcher, both on the test's clock. The dialog's routes are around the same engine.
"""

import asyncio
import sqlite3
import unittest
from dataclasses import replace

from test_bridge_dial_first import Http
from test_bridge_watch import BRIDGE, NET, BridgeCase, bridge
from test_scheduled_links import (
    CANYON, EVENT_1, EVENT_2, EVENT_GUEST, HUB, PARTNER_HUB, STATEWIDE, SiteCase, at,
)

from asl_rm.config import NodeConfig
from asl_rm.scheduled_links import Run

KEPT = f"DMR Bridge kept in while Hub is linked to {STATEWIDE}"


class KeepCase(BridgeCase):
    def keep(self, node=HUB, target=STATEWIDE, **more):
        return self.schedule(node, target, **{"keep_in": True, **more})

    async def stays(self, clock=None):
        await self.watch(clock)
        self.assertEqual((self.sent, self.in_hub()), ([], {HUB}))

    async def leaves(self, clock=None):
        await self.watch(clock)
        self.assertEqual((self.sent, self.in_hub()), ([f"{BRIDGE} ilink 11 {HUB}"], set()))

    def in_hub(self):
        return set(self.linked(BRIDGE))

    def started(self):
        """The detail of the start's entry in the action log."""
        [detail] = [row["detail"] for row in self.log.recent() if row["action"] == "scheduled link start"]
        return detail


class RunTests(KeepCase):
    async def test_it_stays_for_the_whole_window_with_no_drop_before_the_dial_or_after(self):
        self.keep()
        await self.tick("19:45")
        self.assertEqual(self.sent, [f"{HUB} ilink 13 {STATEWIDE}"])
        await self.stays("19:45:02")
        await self.stays("20:30")
        await self.tick("21:00")
        self.assertEqual((self.sent, self.in_hub()), ([f"{HUB} ilink 11 {STATEWIDE}"], {HUB}))

    async def test_the_choice_ends_with_the_link(self):
        self.keep()
        await self.tick("19:45")
        await self.stays("19:45:02")
        await self.tick("21:00")
        await self.stays("21:00:02")
        await self.stays("21:00:32")
        self.dial(HUB, STATEWIDE)  # by hand
        await self.leaves("21:00:34")

    async def test_also_when_the_link_ends_before_the_window(self):
        self.keep()
        await self.tick("19:45")
        await self.stays("19:45:02")
        self.drop(HUB, STATEWIDE)
        await self.stays("20:00")
        await self.stays("20:00:30")
        self.dial(HUB, STATEWIDE)
        await self.leaves("20:00:32")

    async def test_another_outside_link_in_the_window_takes_it_out_until_it_ends(self):
        self.keep()
        await self.tick("19:45")
        self.dial(HUB, NET)
        await self.leaves("19:50")
        self.drop(HUB, NET)
        await self.watch("20:00")
        self.assertEqual((self.sent, self.in_hub()), ([f"{BRIDGE} ilink 13 {HUB}"], {HUB}))

    async def test_the_old_link_put_back_at_the_end_takes_it_out(self):
        self.dial(HUB, NET)
        await self.leaves()
        self.keep()
        await self.tick("19:45")
        await self.watch("19:45:02")
        self.assertEqual(self.in_hub(), {HUB})
        await self.tick("21:00")
        self.assertEqual(self.sent, [f"{HUB} ilink 11 {STATEWIDE}", f"{BRIDGE} ilink 11 {HUB}", f"{HUB} ilink 13 {NET}"])

    async def test_left_off_it_leaves_and_comes_back_as_before(self):
        self.keep(keep_in=False)
        await self.tick("19:45")
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{HUB} ilink 13 {STATEWIDE}"])
        self.assertNotIn("kept in", self.started())
        await self.tick("21:00")
        await self.watch()
        self.assertEqual(self.in_hub(), {HUB})

    async def test_the_action_log_says_so(self):
        self.keep()
        await self.tick("19:45")
        self.assertEqual(self.started(), f"Sunday Net · rpt cmd {HUB} ilink 13 {STATEWIDE} · {KEPT} · until Sun Jan 17, 21:00 "
                                         + self.started().rsplit(" ", 1)[1])


class OutAlreadyTests(KeepCase):
    """The bridge is out of a hub that the scheduled link reaches: it comes back once nothing else keeps it out."""

    async def test_for_a_link_the_start_replaces(self):
        self.dial(HUB, NET)
        await self.leaves()
        self.keep()
        await self.tick("19:45")
        self.assertEqual(self.sent, [f"{HUB} ilink 13 {STATEWIDE}", f"{HUB} ilink 11 {NET}"])
        self.assertIn(KEPT, self.started())
        await self.watch("19:45:02")
        self.assertEqual((self.sent, self.in_hub()), ([f"{BRIDGE} ilink 13 {HUB}"], {HUB}))
        await self.stays("20:30")

    async def test_for_another_link_that_ends_in_the_window(self):
        self.dial(EVENT_2, HUB)
        self.dial(EVENT_2, NET)
        await self.leaves()
        self.keep()
        await self.tick("19:45")
        await self.watch("19:45:02")
        self.assertEqual((self.sent, self.in_hub()), ([], set()))
        await self.watch("20:00")
        self.drop(EVENT_2, NET)
        await self.watch("20:10")
        self.assertEqual((self.sent, self.in_hub()), ([f"{BRIDGE} ilink 13 {HUB}"], {HUB}))
        await self.stays("20:10:02")

    async def test_for_the_target_that_the_hub_is_on_already(self):
        self.dial(HUB, STATEWIDE)
        await self.leaves()
        self.keep()
        await self.tick("19:45")
        self.assertEqual(self.sent, [])
        self.assertEqual(self.started(), f"Sunday Net · already in place, nothing sent · {KEPT}")
        await self.watch("19:45:02")
        self.assertEqual(self.in_hub(), {HUB})
        await self.tick("21:00")  # that link was there before, so it stays, and the choice with it
        await self.stays("21:01")

    async def test_not_one_that_someone_disconnected(self):
        self.drop(BRIDGE, HUB)
        self.keep()
        await self.tick("19:45")
        self.assertNotIn("kept in", self.started())
        await self.watch("19:45:02")
        self.assertEqual((self.sent, self.in_hub()), ([], set()))


class ArrivalTests(KeepCase):
    """The bridge comes into a hub that the link reaches while the run is in progress, by its own scheduled link or as one
    ends."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.drop(EVENT_1, EVENT_GUEST)

    def visit(self, target=EVENT_1, start="19:45", end="21:00", **more):
        return self.schedule(BRIDGE, target, start, end, **{"name": "Visit", **more})

    async def both(self, clock):
        await self.tick(clock)
        await self.watch()

    async def test_home_from_a_visit_that_began_before_or_after_the_start(self):
        for start in ("19:30", "20:00"):
            with self.subTest(start=start):
                await self.again()
                self.keep(start=start, end="22:00")
                visit = self.visit()
                for clock in sorted((start, "19:45")):
                    await self.both(clock)
                self.assertEqual(self.in_hub(), {EVENT_1})
                await self.tick("21:00")
                self.assertEqual((self.sent, self.result(visit)),
                                 ([f"{BRIDGE} ilink 11 {EVENT_1}", f"{BRIDGE} ilink 13 {HUB}"], "ended, back on Hub"))
                self.assertIn(KEPT, self.details()[-2])
                await self.stays("21:00:02")
                await self.stays("21:45")
                self.assertEqual(self.flags(), {})
                await self.tick("22:00")
                await self.stays("22:00:02")

    async def test_into_that_hub_at_the_same_time_or_later_whichever_starts_first(self):
        for order, start in (("hub first", "19:45"), ("bridge first", "19:45"), ("later", "20:00")):
            with self.subTest(order):
                await self.again()
                self.drop(BRIDGE, HUB)
                self.dial(BRIDGE, EVENT_2)
                self.keep()
                self.visit(HUB, start, name="A Visit" if order == "bridge first" else "Visit")  # they start by name
                for clock in dict.fromkeys(["19:45", start]):
                    await self.both(clock)
                self.assertEqual((self.in_hub(), self.flags()), ({HUB}, {}))
                [detail] = [row["detail"] for row in self.log.recent() if row["action"] == "scheduled link start" and KEPT in row["detail"]]
                if order == "later":
                    self.assertTrue(detail.startswith("Visit · "), detail)
                await self.stays("20:00:02")
                await self.tick("21:00")
                await self.both("21:00:10")
                self.assertEqual((self.in_hub(), self.flags()), ({EVENT_2}, {}))

    async def away(self, hub=HUB, target=STATEWIDE, **more):
        """The hub's run is in progress, until 22:00, and the bridge is on its visit to Event 2 until 21:00."""
        link = self.keep(hub, target, start="19:30", end="22:00", **more)
        self.visit(EVENT_2)
        await self.both("19:30")
        await self.both("19:45")
        self.assertEqual(self.in_hub(), {EVENT_2})
        return link

    async def comes_home(self):
        await self.tick("21:00")
        self.assertEqual(self.in_hub(), {HUB})
        await self.stays("21:00:02")

    async def waits_out(self, source=HUB, remote=STATEWIDE):
        await self.both("21:00")
        self.assertEqual((self.in_hub(), self.out()), (set(), [(HUB, source, remote)]))

    async def test_a_restart_in_between_loses_nothing(self):
        await self.away()
        await self.restart()
        await self.comes_home()
        await self.restart()
        await self.stays("21:30")

    async def test_another_outside_link_keeps_it_out_until_that_one_ends(self):
        await self.away()
        self.dial(HUB, NET)
        await self.waits_out(remote=NET)
        self.drop(HUB, NET)
        await self.watch("21:30")
        self.assertEqual((self.sent, self.in_hub()), ([f"{BRIDGE} ilink 13 {HUB}"], {HUB}))
        await self.stays("21:30:02")

    async def test_one_that_comes_later_takes_it_out(self):
        await self.away()
        await self.comes_home()
        self.dial(HUB, NET)
        await self.leaves("21:10")

    async def test_not_once_that_link_has_ended_and_someone_made_it_again(self):
        await self.away()
        self.drop(HUB, STATEWIDE)
        await self.watch("20:00")
        await self.watch("20:00:30")
        self.dial(HUB, STATEWIDE)
        await self.waits_out()

    async def test_a_link_down_for_a_moment_is_the_same_one(self):
        await self.away()
        self.drop(HUB, STATEWIDE)
        await self.watch("20:00")
        self.dial(HUB, STATEWIDE)
        await self.watch("20:00:20")
        await self.comes_home()

    async def test_not_once_the_run_is_over(self):
        self.dial(HUB, STATEWIDE)  # there before the run, so its end leaves it
        await self.leaves()
        self.keep(start="19:30", end="20:30")
        await self.both("19:30")
        self.assertEqual(self.in_hub(), {HUB})
        self.visit(EVENT_2)
        await self.both("19:45")
        await self.both("20:30")
        await self.waits_out()

    async def test_by_joining_a_hub_that_links_out_for_what_that_one_was_linked_to_then(self):
        self.dial(EVENT_1, EVENT_GUEST)
        await self.away(target=EVENT_1)
        await self.comes_home()
        self.dial(EVENT_1, NET)
        await self.leaves("21:10")

    async def test_not_for_a_link_that_joined_hub_makes_later(self):
        self.dial(EVENT_1, EVENT_GUEST)
        await self.away(target=EVENT_1)
        self.dial(EVENT_1, NET)
        await self.waits_out(EVENT_1, NET)

    async def test_not_for_one_that_reaches_the_hub_without_the_run(self):
        self.visit(PARTNER_HUB)
        await self.both("19:45")
        self.dial(EVENT_2, HUB)
        self.dial(EVENT_2, NET)
        self.keep(target=EVENT_1, start="20:00", end="22:00")  # which brings that link to Event 1, not to the hub
        await self.both("20:00")
        await self.waits_out(EVENT_2, NET)

    async def test_out_of_the_hub_it_is_to_visit_for_that_link_it_goes_back_there_and_is_left(self):
        self.drop(BRIDGE, HUB)
        self.keep(end="22:00")
        await self.both("19:45")
        self.dial(BRIDGE, HUB)  # on the console, so nobody chose it for that link
        await self.leaves("19:50")
        visit = self.visit(HUB, "20:00")
        await self.tick("20:00")
        self.assertEqual((self.sent, self.result(visit)), ([], "DMR Bridge goes back to Hub"))
        await self.watch("20:00:02")
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 13 {HUB}"])
        await self.stays("20:30")
        await self.tick("21:00")
        await self.stays("21:00:02")

    async def test_it_waits_there_for_another_outside_link(self):
        self.drop(BRIDGE, HUB)
        self.keep(end="22:00")
        await self.both("19:45")
        self.dial(BRIDGE, HUB)
        self.dial(HUB, NET)
        await self.leaves("19:50")
        visit = self.visit(HUB, "20:00")
        await self.both("20:00")
        self.assertTrue(self.store.get(visit.id).waiting)
        self.drop(HUB, NET)
        await self.both("20:10")
        await self.stays("20:10:02")

    async def test_a_stop_as_the_bridge_dials_leaves_its_home_what_it_was(self):
        for stopped, home in (("start", set()), ("start", {HUB}), ("end", {HUB})):
            with self.subTest(stopped, home=home):
                await self.again()
                if not home:
                    self.drop(BRIDGE, HUB)
                self.keep(EVENT_1 if stopped == "start" else HUB, start="19:30", end="22:00")
                self.visit()
                await self.both("19:30")
                clock = "19:45"
                if stopped == "end":
                    await self.both(clock)
                    clock = "21:00"
                send = self.engine._run_command

                async def stop(command, local, send=send):
                    reply = await send(command, local)
                    if command.startswith(f"rpt cmd {BRIDGE} ilink 13 "):
                        raise asyncio.CancelledError
                    return reply

                self.engine._run_command = stop
                with self.assertRaises(asyncio.CancelledError):
                    await self.tick(clock)
                await self.restart()
                for later in (clock, f"{clock}:10", f"{clock}:20"):
                    await self.both(later)
                self.assertEqual(self.in_hub(), {EVENT_1 if stopped == "start" else HUB})
                await self.both("21:00:30")
                await self.both("21:00:40")
                self.assertEqual((self.in_hub(), self.out(), self.flags()), (home, [], {}))

    async def test_an_owner_who_may_not_control_the_bridge_keeps_none_in(self):
        self.auth.create_user("bo", "long-password", "operator", [HUB, BRIDGE])
        await self.away(owner="bo")
        self.auth.update_user("bo", "operator", [HUB])
        await self.waits_out()

    async def again(self):
        await self.engine.close()
        await self.asyncSetUp()


class ByHandTests(Http, KeepCase):
    """The same while someone changes the links on the dashboard."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.keep(start="19:30", end="22:00")
        await self.tick("19:30")
        await self.stays("19:30:02")

    async def test_disconnected_it_isnt_brought_back(self):
        await self.verb("disconnect", node=BRIDGE)
        for clock in ("19:40", "20:30"):
            await self.tick(clock)
            await self.watch()
            self.assertEqual((self.sent, self.in_hub()), ([], set()))

    async def test_moving_it_in_still_asks(self):
        await self.verb("disconnect", node=BRIDGE)
        self.now = at("19:40")
        _, data = await self.call("/api/network/add", node=HUB, target=BRIDGE, say_who_calls=True)
        self.assertEqual(data["confirm"], f"DMR Bridge will call into Hub. Hub is linked out to {STATEWIDE}. DMR Bridge will be "
                                          "heard there. Go ahead?")

    async def test_a_link_to_the_same_node_made_by_hand_is_another_one(self):
        self.schedule(BRIDGE, EVENT_2, name="Visit")
        await self.tick("19:45")
        await self.watch()
        await self.verb("remove", node=HUB, target=STATEWIDE)
        await self.watch("20:00")
        await self.verb("link", node=HUB, target=STATEWIDE)
        await self.watch("20:00:05")
        await self.tick("21:00")
        self.assertEqual((self.in_hub(), self.out()), (set(), [(HUB, HUB, STATEWIDE)]))


class ReachTests(KeepCase):
    """Every hub the link reaches, and every hub that can dial it."""

    async def test_from_a_hub_joined_to_the_bridges(self):
        self.dial(HUB, EVENT_2)
        self.keep(EVENT_2)
        await self.tick("19:45")
        self.assertEqual(self.sent, [f"{EVENT_2} ilink 13 {STATEWIDE}"])
        await self.stays("20:00")

    async def test_joining_a_hub_that_links_out(self):
        self.keep(target=EVENT_1)  # which is on its guest's net
        await self.tick("19:45")
        self.assertEqual(self.sent, [f"{HUB} ilink 13 {EVENT_1}"])
        self.assertIn(f"DMR Bridge kept in while Event 1 is linked to {EVENT_GUEST}", self.started())
        await self.stays("20:00")

    async def test_joining_one_that_doesnt_chooses_nothing(self):
        self.keep(target=EVENT_2)
        await self.tick("19:45")
        self.assertNotIn("kept in", self.started())
        self.dial(EVENT_2, NET)
        await self.leaves("20:00")

    async def test_a_partner_hub(self):
        self.drop(BRIDGE, HUB)
        self.dial(BRIDGE, PARTNER_HUB)
        self.keep(PARTNER_HUB)
        await self.tick("19:45")
        self.assertEqual(self.sent, [f"{PARTNER_HUB} ilink 13 {STATEWIDE}"])
        await self.watch("20:00")
        self.assertEqual((self.sent, self.in_hub()), ([], {PARTNER_HUB}))


class RunsCopyTests(KeepCase):
    async def test_an_edit_during_a_run_is_for_the_next_one(self):
        link = self.keep()
        await self.tick("19:45")
        await self.stays("19:45:02")
        self.store.update(replace(self.store.get(link.id), keep_in=False), self.now)
        await self.stays("20:00")
        await self.tick("21:00")
        await self.watch("21:01")
        await self.tick("19:45", day=24)
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{HUB} ilink 13 {STATEWIDE}"])

    async def test_a_restart_carries_on(self):
        self.keep()
        await self.tick("19:45")
        await self.restart()
        await self.stays("19:50")
        await self.tick("21:00")
        self.assertEqual((self.sent, self.in_hub()), ([f"{HUB} ilink 11 {STATEWIDE}"], {HUB}))

    async def test_a_restart_before_the_dial_keeps_it_by_the_runs_copy(self):
        link = self.keep()
        self.store.begin(link, Run(link.id, link.name, HUB, STATEWIDE, "ada", at("19:45"), at("21:00"), keep_in=True))
        self.store.update(replace(self.store.get(link.id), keep_in=False), at("19:45"))
        await self.restart()
        await self.tick("19:46")
        self.assertEqual(self.sent, [f"{HUB} ilink 13 {STATEWIDE}"])
        await self.stays("20:00")

    async def test_a_start_that_is_refused_ends_the_choice(self):
        self.keep()
        self.on_send = lambda command, local: "Error: no route" if local == HUB else None
        await self.tick("19:45")
        self.assertEqual(self.in_hub(), {HUB})
        self.on_send = None
        self.dial(HUB, STATEWIDE)
        await self.leaves("19:46")

    async def test_when_the_choice_cant_be_saved_nothing_is_sent_and_it_is_tried_again(self):
        link = self.keep()
        save = self.store.keep_bridges

        def broken(*_args):
            raise sqlite3.OperationalError("database is locked")

        self.store.keep_bridges = broken
        await self.tick("19:45")
        self.assertEqual((self.sent, self.store.runs(), self.entries(), self.in_hub()), ([], [], [], {HUB}))
        self.store.keep_bridges = save
        await self.tick("19:45:10")
        self.assertEqual(self.sent, [f"{HUB} ilink 13 {STATEWIDE}"])
        await self.stays("20:00")
        self.assertIn("linked until", self.result(link))


class OwnersRightTests(KeepCase):
    """The owner's right to keep each bridge in is looked at again at the start."""

    def site_nodes(self):
        return [*super().site_nodes(), bridge("1980", "YSF Bridge")]

    async def test_without_it_the_hub_is_linked_and_the_bridge_leaves(self):
        self.auth.create_user("bo", "long-password", "operator", [HUB, BRIDGE, "1980"])
        self.dial("1980", HUB)
        self.keep(owner="bo")
        self.auth.update_user("bo", "operator", [HUB, "1980"])
        await self.tick("19:45")
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{HUB} ilink 13 {STATEWIDE}"])
        self.assertIn(f"YSF Bridge kept in while Hub is linked to {STATEWIDE} · DMR Bridge not kept in: bo may not control {BRIDGE}",
                      self.started())
        self.assertIn(("1980", HUB), {(link.caller, link.callee) for link in self.links.links})
        self.assertEqual(self.flags(), {})

    async def test_nor_the_hub_that_it_is_in(self):
        self.auth.create_user("bo", "long-password", "operator", [EVENT_2, BRIDGE, "1980"])
        self.dial(HUB, EVENT_2)
        self.keep(EVENT_2, owner="bo")
        await self.tick("19:45")
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{EVENT_2} ilink 13 {STATEWIDE}"])
        self.assertIn(f"DMR Bridge not kept in: bo may not control {HUB}", self.started())


class DialogCase(KeepCase, SiteCase):
    """The dialog's routes; ``op`` may control Hub, but not the bridge."""

    NET = {**SiteCase.NET, "node": HUB, "target": STATEWIDE}

    async def kept(self, number=1):
        """Whether the listed scheduled link keeps the bridge in."""
        _, listed = await self.call("GET")
        return {link["id"]: link["keep_in"] for link in listed["links"]}[number]


class DialogTests(DialogCase):
    async def test_a_site_with_a_bridge_offers_it(self):
        _, listed = await self.call("GET", user="op")
        self.assertEqual(listed["bridges"], [BRIDGE])

    async def test_it_is_saved_listed_and_run(self):
        status, data = await self.save(keep_in=True)
        self.assertEqual((status, data["link"]["keep_in"], await self.kept()), (200, True, True))
        await self.tick("19:45")
        self.assertEqual(self.sent, [f"{HUB} ilink 13 {STATEWIDE}"])

    async def test_a_request_that_doesnt_name_it(self):
        _, data = await self.save()
        self.assertEqual(data["link"]["keep_in"], False)
        for asked, kept in (({"keep_in": True}, True), ({}, True), ({"keep_in": False}, False), ({}, False)):
            with self.subTest(asked):
                status, data = await self.call("PUT", "/1", **{**self.NET, **asked})
                self.assertEqual((status, data["link"]["keep_in"]), (200, kept))

    async def test_the_action_log_says_what_was_chosen(self):
        await self.save(keep_in=True)
        await self.call("PUT", "/1", **self.NET, keep_in=True)
        await self.call("PUT", "/1", **self.NET, keep_in=False)
        await self.call("PUT", "/1", **self.NET, keep_in=True)
        added, same, off, on = self.details()
        self.assertEqual(added, "Sunday Net · Sun 19:45 to 21:00 · keeps the bridge in")
        self.assertNotIn("bridge", same)
        self.assertTrue(off.endswith(" · no longer keeps the bridge in"), off)
        self.assertTrue(on.endswith(" · keeps the bridge in"), on)

    async def test_only_for_a_hub(self):
        for node, target in ((CANYON, EVENT_1), (BRIDGE, EVENT_1)):
            status, _data = await self.save(node=node, target=target, keep_in=True)
            self.assertEqual((status, self.store.links()), (400, []))
        await self.save(keep_in=True)
        # Made a repeater's by someone whose request says nothing of it.
        status, data = await self.call("PUT", "/1", **{**self.NET, "node": CANYON, "target": EVENT_1})
        self.assertEqual((status, data["link"]["keep_in"]), (200, False))


class DialogRightsTests(DialogCase):
    REFUSED = {"error": "you may not control DMR Bridge, so you can't have it kept in"}

    async def test_ticking_it_takes_the_right_to_control_the_bridge(self):
        self.assertEqual(await self.save(user="op", keep_in=True), (403, self.REFUSED))
        self.assertEqual((await self.save(user="op", keep_in=False))[0], 200)
        self.assertEqual(await self.call("PUT", "/1", user="op", **self.NET, keep_in=True), (403, self.REFUSED))
        self.auth.update_user("op", "operator", [HUB, BRIDGE])
        self.assertEqual((await self.call("PUT", "/1", user="op", **self.NET, keep_in=True))[0], 200)

    async def test_nor_may_anyone_without_it_take_over_or_resume_one_that_has_it(self):
        await self.save(keep_in=True)
        self.assertEqual(await self.call("PUT", "/1", user="op", **self.NET), (403, self.REFUSED))
        self.assertEqual((await self.call("POST", "/1", user="op", enabled=False))[0], 200)
        self.assertEqual(await self.call("POST", "/1", user="op", enabled=True), (403, self.REFUSED))
        self.assertEqual((await self.call("PUT", "/1", user="op", **self.NET, keep_in=False))[0], 200)

    async def test_an_owner_who_lost_it_still_has_the_link_resumed(self):
        self.auth.create_user("bo", "long-password", "operator", [HUB, BRIDGE])
        self.tokens["bo"] = self.auth.create_session(self.auth.get_user("bo"))
        await self.save(user="bo", keep_in=True)
        await self.call("POST", "/1", enabled=False)
        self.auth.update_user("bo", "operator", [HUB])
        self.assertEqual((await self.call("POST", "/1", enabled=True))[0], 200)
        await self.tick("19:45")
        self.assertIn(f"{BRIDGE} ilink 11 {HUB}", self.sent)


class BeforeTests(DialogCase):
    async def test_a_database_from_before_opens_with_it_off(self):
        await self.save(keep_in=True)
        await self.tick("19:45")
        await self.engine.close()
        with sqlite3.connect(self.data / "scheduled_links.db") as old:
            for table in ("links", "runs"):
                old.execute(f"ALTER TABLE {table} DROP COLUMN keep_in")
        old.close()
        self.start_service()
        self.assertEqual([link.keep_in for link in self.store.links()], [False])
        await self.stays("19:50")  # the choice is saved apart from the run
        await self.tick("21:00")
        await self.watch("21:01")
        await self.tick("19:45", day=24)
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{HUB} ilink 13 {STATEWIDE}"])


class WithoutABridgeTests(SiteCase):
    async def test_the_dialog_and_a_run_are_as_before(self):
        body = {**self.NET, "node": HUB, "target": STATEWIDE}
        self.assertEqual((await self.call("POST", **body, keep_in=True))[0], 400)
        self.assertEqual((await self.call("POST", **body))[0], 200)
        _, listed = await self.call("GET")
        self.assertNotIn("bridges", listed)
        await self.tick("19:45")
        self.assertEqual(self.sent, [f"{HUB} ilink 13 {STATEWIDE}"])

    async def test_a_link_that_kept_a_bridge_no_longer_on_the_site_runs(self):
        self.schedule(HUB, STATEWIDE, keep_in=True)
        await self.tick("19:45")
        self.assertEqual(self.sent, [f"{HUB} ilink 13 {STATEWIDE}"])


class WithoutRolesTests(SiteCase):
    def site_nodes(self):
        return [NodeConfig(node="1998", host="demo", port=0, user="demo", password="")]

    async def test_there_are_no_scheduled_links_to_keep_one_in_with(self):
        self.assertEqual((await self.save(node="1998", target="2000", keep_in=True))[0], 404)
        self.assertEqual((await self.call("GET"))[0], 404)


if __name__ == "__main__":
    unittest.main()
