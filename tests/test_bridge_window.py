"""A bridge's own scheduled link that keeps it in for the whole window (#321, spec #315; ADR 0007's amendment).

The scheduled link runner and the bridge watcher on one fake network and the test's clock, with the bridge 1988 dialed
into the hub and Event 1 on its guest's net: ``tick`` is the runner's round and ``watch`` the watcher's. Windows run
Sunday 19:45 to 21:00.
"""

import asyncio
import unittest
from dataclasses import replace

from test_bridge_kept import KeptCase
from test_bridge_out import OutCase
from test_bridge_schedule import BridgeSiteCase, ScheduleCase
from test_bridge_watch import BRIDGE, NET, BridgeCase, bridge
from test_hub_schedule import HubScheduleCase
from test_scheduled_link_end import EndCase
from test_scheduled_links import (
    CANYON, EVENT_1, EVENT_2, EVENT_GUEST, HUB, PARTNER_HUB, STATEWIDE, SUNDAY, SiteCase,
)

from asl_rm.config import NodeConfig
from asl_rm.scheduled_links import ScheduledLink

HEARD = f"DMR Bridge kept in while Event 1 is linked to {EVENT_GUEST}"
WINDOW = "DMR Bridge kept in for the whole window"


class WindowCase(ScheduleCase):
    def window(self, target=EVENT_1, **more):
        return self.schedule(BRIDGE, target, **{"keep_in": True, **more})

    async def stays_in(self, hub, clock):
        await self.watch(clock)
        self.assertEqual((self.sent, set(self.linked(BRIDGE)), self.out()), ([], {hub}, []))

    async def leaves(self, hub, clock):
        await self.watch(clock)
        self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([f"{BRIDGE} ilink 11 {hub}"], set()))


class RunTests(WindowCase):
    async def test_it_joins_a_hub_that_links_out_on_time_stays_and_goes_home(self):
        link = self.window()
        await self.tick("19:45")
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 13 {EVENT_1}", f"{BRIDGE} ilink 11 {HUB}"])
        await self.stays_in(EVENT_1, "19:45:02")
        await self.stays_in(EVENT_1, "20:59")
        await self.tick("21:00")
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {EVENT_1}", f"{BRIDGE} ilink 13 {HUB}"])
        self.assertEqual(self.outcome(link), ({HUB}, "ended, back on Hub", {}))
        await self.stays_in(HUB, "21:00:02")
        self.assertNotIn("bridge leave", [action for action, *_ in self.entries()])

    async def test_the_action_log_names_what_it_is_heard_on_at_the_start(self):
        self.window()
        await self.tick("19:45")
        [start] = [row["detail"] for row in self.log.recent() if row["action"] == "scheduled link start"]
        self.assertIn(f" · {HEARD} · {WINDOW} · until Sun Jan 17, 21:00", start)

    async def test_left_off_it_waits_and_leaves_as_before(self):
        self.window(keep_in=False)
        await self.tick("19:45")
        self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([], {HUB}))
        self.drop(EVENT_1, EVENT_GUEST)
        await self.tick("20:00")
        self.dial(EVENT_1, EVENT_GUEST)
        await self.leaves(EVENT_1, "20:00:02")

    async def test_an_edit_during_a_run_is_for_the_next_one(self):
        link = self.window()
        await self.tick("19:45")
        self.store.update(replace(self.store.get(link.id), keep_in=False), self.now)
        await self.stays_in(EVENT_1, "20:00")
        await self.tick("21:00")
        await self.tick("19:45", day=24)
        self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([], {HUB}))

    async def test_a_restart_carries_on(self):
        self.window()
        await self.tick("19:45")
        await self.restart()
        await self.stays_in(EVENT_1, "19:50")
        self.dial(EVENT_1, NET)
        await self.stays_in(EVENT_1, "19:51")
        await self.tick("21:00")
        self.assertEqual(set(self.linked(BRIDGE)), {HUB})

    async def test_a_start_that_is_refused_leaves_nothing_behind(self):
        self.window(EVENT_2)
        self.on_send = lambda command, local: "Error: no" if command.endswith(f"13 {EVENT_2}") else None
        await self.tick("19:45")
        self.on_send = None
        self.assertEqual((set(self.linked(BRIDGE)), self.store.runs()), ({HUB}, []))
        self.drop(BRIDGE, HUB)
        self.dial(BRIDGE, EVENT_2)
        self.dial(EVENT_2, NET)
        await self.leaves(EVENT_2, "19:46")

    async def test_the_owner_must_be_allowed_on_a_joined_hub_that_links_out(self):
        self.auth.create_user("sue", "long-password", "operator", [BRIDGE, HUB, EVENT_2])
        self.dial(EVENT_2, EVENT_1)
        link = self.window(EVENT_2, owner="sue")
        await self.tick("19:45")
        self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([], {HUB}))
        self.assertIn(f"skipped: sue may not control {EVENT_1}", self.result(link))


class LaterLinkTests(WindowCase, KeptCase):
    """An outside link that reaches the target once the bridge is there."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.window(EVENT_2)
        await self.tick("19:45")
        self.assertEqual(set(self.linked(BRIDGE)), {EVENT_2})

    async def test_made_outside_the_dashboard_or_by_a_hub_joined_to_the_target(self):
        self.dial(EVENT_2, NET)
        await self.stays_in(EVENT_2, "20:00")
        self.drop(EVENT_2, NET)
        self.dial(EVENT_2, EVENT_1)  # which is on its guest's net
        await self.stays_in(EVENT_2, "20:05")
        self.dial(EVENT_1, STATEWIDE)
        await self.stays_in(EVENT_2, "20:10")

    async def test_made_on_the_dashboard_it_asks_nothing_of_the_bridge_and_never_drops_it(self):
        self.assertEqual((await self.asked(node=EVENT_2, target=NET))[1], "")
        await self.answered(node=EVENT_2, target=NET, keep=False)
        self.assertEqual(self.sent, [f"{EVENT_2} ilink 13 {NET}"])
        await self.stays_in(EVENT_2, "20:00")

    async def test_made_by_a_scheduled_link_of_the_target(self):
        for keep_in, begins, ends in ((False, "20:00", "20:10"), (True, "20:20", "20:30")):
            self.schedule(EVENT_2, NET, begins, ends, name=f"Net {keep_in}", keep_in=keep_in)
            await self.tick(begins)
            self.assertEqual(self.sent, [f"{EVENT_2} ilink 13 {NET}"])
            await self.stays_in(EVENT_2, f"{begins}:02")
            await self.tick(ends)
            self.assertNotIn(NET, self.linked(EVENT_2))
            await self.stays_in(EVENT_2, f"{ends}:02")

    async def test_still_up_at_the_end_it_goes_home_and_the_usual_rule_holds_there(self):
        self.dial(EVENT_2, NET)
        await self.stays_in(EVENT_2, "20:59")
        await self.tick("21:00")
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {EVENT_2}", f"{BRIDGE} ilink 13 {HUB}"])
        await self.stays_in(HUB, "21:00:02")
        self.dial(HUB, STATEWIDE)
        await self.leaves(HUB, "21:01")

    async def test_a_home_joined_to_the_target_is_not_covered_by_it(self):
        self.dial(HUB, EVENT_2)
        self.dial(EVENT_2, NET)
        await self.stays_in(EVENT_2, "20:59")
        await self.tick("21:00")
        self.assertEqual((self.linked(BRIDGE), self.out()), ({}, [(HUB, EVENT_2, NET)]))
        self.drop(EVENT_2, NET)
        await self.watch("21:05")
        self.assertEqual(set(self.linked(BRIDGE)), {HUB})

    async def test_someone_takes_it_elsewhere_and_the_cover_stays_behind(self):
        await self.answered("add", node=PARTNER_HUB, target=BRIDGE)
        self.dial(EVENT_2, NET)
        await self.stays_in(PARTNER_HUB, "20:00")
        self.dial(PARTNER_HUB, EVENT_2)  # the target's outside link reaches it there
        await self.leaves(PARTNER_HUB, "20:05")
        self.drop(PARTNER_HUB, EVENT_2)
        await self.watch("20:10")
        self.dial(PARTNER_HUB, STATEWIDE)
        await self.watch("20:15")
        self.assertEqual((self.linked(BRIDGE), self.out()), ({}, [(PARTNER_HUB, PARTNER_HUB, STATEWIDE)]))
        await self.tick("21:00")
        self.assertEqual((self.sent, self.out()), ([], [(PARTNER_HUB, PARTNER_HUB, STATEWIDE)]))

    async def test_disconnected_by_hand_it_stays_out(self):
        self.dial(EVENT_2, NET)
        await self.verb("disconnect", node=BRIDGE)
        await self.watch("20:00")
        self.assertEqual((self.sent, self.linked(BRIDGE), self.out()), ([], {}, []))

    async def test_the_undo_of_a_move_brings_it_back_although_the_target_links_out(self):
        await self.answered("add", node=PARTNER_HUB, target=BRIDGE)
        self.dial(EVENT_2, NET)
        self.sent.clear()
        status, data = await self.call("/api/network/undo")
        self.assertEqual((status, data.get("ok")), (200, True), data)
        await self.stays_in(EVENT_2, "20:00")


class OnTheTargetAlreadyTests(WindowCase):
    """The window is for the hub the bridge is in, or is to go back to: the end leaves it there."""

    async def test_it_is_kept_in_there_until_the_end(self):
        link = self.window(HUB)
        await self.tick("19:45")
        self.assertEqual((self.sent, self.result(link)), ([], "already in place, nothing sent"))
        self.dial(HUB, STATEWIDE)
        await self.stays_in(HUB, "20:00")
        await self.tick("21:00")
        self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([], {HUB}))
        await self.leaves(HUB, "21:00:02")

    async def test_out_of_it_at_the_start_it_comes_back_for_the_window(self):
        for ended in (False, True):
            with self.subTest(ended=ended):
                await self.again()
                self.drop(BRIDGE, HUB)
                self.dial(BRIDGE, HUB, mode="Monitor", permanent=False)
                self.dial(HUB, STATEWIDE)
                await self.watch()
                link = self.window(HUB)
                if ended:
                    self.drop(HUB, STATEWIDE)
                await self.tick("19:45")
                self.assertEqual((self.sent, self.result(link)), ([], "DMR Bridge goes back to Hub"))
                await self.watch("19:45:02")
                self.assertEqual(self.linked(BRIDGE), {HUB: ("OUT", "Monitor", False)})
                await self.stays_in(HUB, "20:00")
                await self.tick("21:00")
                await self.watch("21:00:02")
                self.assertEqual((set(self.linked(BRIDGE)), self.out()),
                                 ({HUB}, []) if ended else (set(), [(HUB, HUB, STATEWIDE)]))
                self.assertEqual(self.flags(), {})

    async def test_out_of_another_hub_at_the_start_it_joins_and_goes_back_to_wait_for_that_one(self):
        self.dial(HUB, STATEWIDE)
        await self.watch()
        self.window()
        await self.tick("19:45")
        self.assertEqual((set(self.linked(BRIDGE)), self.out()), ({EVENT_1}, []))
        await self.stays_in(EVENT_1, "20:00")
        await self.tick("21:00")
        self.assertEqual((self.linked(BRIDGE), self.out()), ({}, [(HUB, HUB, STATEWIDE)]))


class OwnersRightTests(WindowCase):
    """The hub is joined to Event 1, which links out: the owner has to be allowed on that one too, however the bridge
    comes to be in the hub for the window."""

    async def begun(self, *nodes, out, silent=False):
        """A window in the hub, begun by an owner with a right to the bridge, the hub and ``nodes``: the bridge in the hub
        already, or ``out`` of it with its drop saved."""
        self.__dict__.pop("_poll", None)  # ``silence`` keeps the engine's own
        await self.again()
        self.auth.create_user("sue", "long-password", "operator", [BRIDGE, HUB, *nodes])
        self.dial(HUB, EVENT_1)
        if out:
            await self.watch()
        self.assertEqual(self.out(), [(HUB, EVENT_1, EVENT_GUEST)] if out else [])
        if silent:
            self.silence(EVENT_1)
        link = self.window(HUB, owner="sue")
        await self.tick("19:45")
        return link

    async def test_without_it_the_start_is_skipped_wherever_the_bridge_is(self):
        for out in (False, True):
            with self.subTest(out=out):
                link = await self.begun(out=out)
                self.assertEqual((self.sent, self.store.runs()), ([], []))
                self.assertIn(f"skipped: sue may not control {EVENT_1}", self.result(link))
                self.assertIn(f"sue may not control {EVENT_1}", self.flags()[BRIDGE])
                await self.watch("19:45:02")
                self.assertEqual((self.linked(BRIDGE), self.out()), ({}, [(HUB, EVENT_1, EVENT_GUEST)]))

    async def test_with_it_the_bridge_is_kept_in_and_the_log_names_what_it_is_heard_on(self):
        for out, told in ((False, "already in place, nothing sent"), (True, "DMR Bridge goes back to Hub")):
            with self.subTest(out=out):
                link = await self.begun(EVENT_1, out=out)
                self.assertEqual((self.result(link), self.flags()), (told, {}))
                self.assertEqual(self.details()[-1], f"Sunday Net · {told} · {HEARD} · {WINDOW}")
                await self.watch("19:45:02")
                await self.stays_in(HUB, "20:00")

    async def test_while_that_hub_does_not_answer_the_start_is_tried_again(self):
        for out in (False, True):
            with self.subTest(out=out):
                await self.begun(EVENT_1, out=out, silent=True)
                self.assertEqual((self.sent, self.store.runs(), self.flags()), ([], [], {}))
                self.silence()
                await self.tick("19:45:10")
                await self.watch("19:45:12")
                await self.stays_in(HUB, "20:00")

    async def test_a_start_that_was_cut_short_is_not_judged_by_it_again(self):
        self.auth.create_user("sue", "long-password", "operator", [BRIDGE, HUB, EVENT_2])
        self.window(EVENT_2, owner="sue")

        async def stop(*_args):
            raise asyncio.CancelledError

        self.engine.verbs._send_change = stop
        with self.assertRaises(asyncio.CancelledError):
            await self.tick("19:45")
        await self.restart()
        self.dial(EVENT_2, EVENT_1)
        await self.tick("19:46")
        self.assertEqual((set(self.linked(BRIDGE)), self.flags()), ({EVENT_2}, {}))


class CardTests(OutCase, WindowCase):
    """What every page is told, as for any kept bridge."""

    def kept(self):
        networks = [message["data"] for message in self.page.messages if message["type"] == "network"]
        return networks[-1]["bridges"][BRIDGE].get("kept") if networks else None

    async def test_it_is_told_while_an_outside_link_reaches_it(self):
        self.window(EVENT_2)
        await self.tick("19:45")
        await self.watch("19:45:02")
        self.assertIsNone(self.kept())
        self.dial(EVENT_2, NET)
        await self.watch("20:00")
        self.assertEqual((self.kept(), self.told()), ([{"source": EVENT_2, "remote": NET}], None))
        self.drop(EVENT_2, NET)
        await self.watch("20:10")
        self.assertIsNone(self.kept())


class StopTests(WindowCase):
    async def test_a_stop_before_or_after_any_command_loses_nothing(self):
        for sent_first in (True, False):
            for stop_at in range(4):
                with self.subTest(sent_first=sent_first, stop_at=stop_at):
                    await self.again()
                    link, count = self.window(), 0

                    def stopping():
                        send = self.engine._run_command

                        async def stop(command, local):
                            nonlocal count
                            count += " ilink " in command
                            if " ilink " in command and count == stop_at + 1:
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
                            await self.engine.bridge_watch.tick(self.now)  # it may be the first to look
                            await self.tick(clock)
                        await self.engine.bridge_watch.tick(self.now)
                        self.assertEqual(set(self.linked(BRIDGE)), {EVENT_1 if clock < "21" else HUB})
                    self.assertEqual((self.result(link), self.flags(), self.out()), ("ended, back on Hub", {}, []))
                    self.assertNotIn("bridge leave", [action for action, *_ in self.entries()])


class PauseTests(EndCase, BridgeCase):
    async def test_it_is_kept_in_while_the_end_waits_for_a_pause(self):
        self.store.add(ScheduledLink("Sunday Net", BRIDGE, EVENT_1, "19:45", "21:00", [SUNDAY], "ada", keep_in=True), self.now)
        await self.tick("19:45")
        self.talks("20:50", "21:03", EVENT_1, EVENT_GUEST)
        await self.until("21:02")
        await self.watch()
        self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([], {EVENT_1}))
        await self.until("21:06")
        self.assertEqual(set(self.linked(BRIDGE)), {HUB})

    async def test_so_it_is_by_a_run_saved_while_it_listened_only_locally(self):
        self.store.add(ScheduledLink("Sunday Net", BRIDGE, EVENT_1, "19:45", "21:00", [SUNDAY], "ada", keep_in=True), self.now)
        await self.tick("19:45")
        self.talks("20:50", "21:20", EVENT_1, EVENT_GUEST)
        await self.until("21:12")
        run, = self.store.runs()
        run.phase = "waiting locally"  # as 1.2.0 and before saved it
        self.store.save(run)
        await self.restart()
        await self.watch()
        self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([], {EVENT_1}))
        await self.until("21:23")
        self.assertEqual(set(self.linked(BRIDGE)), {HUB})


class SetupTests(BridgeSiteCase):
    async def test_it_is_saved_listed_and_run(self):
        status, data = await self.save(target=EVENT_1, keep_in=True)
        self.assertEqual((status, data["link"]["keep_in"]), (200, True))
        self.assertTrue(self.details()[-1].endswith(" · keeps the bridge in"))
        _, listed = await self.call("GET")
        self.assertEqual([link["keep_in"] for link in listed["links"]], [True])
        await self.tick("19:45")
        self.assertEqual(set(self.linked(BRIDGE)), {EVENT_1})

    async def test_a_new_one_and_one_edited_by_a_request_that_does_not_name_it(self):
        _, data = await self.save()
        self.assertFalse(data["link"]["keep_in"])
        body = {**self.NET, "node": BRIDGE, "target": EVENT_2, "alerts": {}}
        for asked, kept in (({"keep_in": True}, True), ({}, True), ({"keep_in": False}, False), ({}, False)):
            with self.subTest(asked):
                status, data = await self.call("PUT", "/1", **body, **asked)
                self.assertEqual((status, data["link"]["keep_in"]), (200, kept))

    async def test_a_hubs_box_is_another_one(self):
        await self.save(node=EVENT_2, target=HUB, keep_in=True)
        for node, target in ((BRIDGE, EVENT_2), (EVENT_2, HUB)):
            status, data = await self.call("PUT", "/1", **{**self.NET, "node": node, "target": target, "alerts": {}})
            self.assertEqual((status, data["link"]["keep_in"]), (200, False))
            await self.call("PUT", "/1", **{**self.NET, "node": node, "target": target, "alerts": {}, "keep_in": True})

    async def test_it_takes_the_right_to_control_that_bridge_only(self):
        self.assertEqual((await self.save("sue", keep_in=True))[0], 200)
        self.assertEqual((await self.save("op", target=HUB, start="22:00", end="23:00", keep_in=True))[0], 403)


class MoreBridgesTests(BridgeSiteCase):
    def site_nodes(self):
        return [*super().site_nodes(), bridge("1980", "YSF Bridge")]

    async def test_another_bridge_there_is_not_kept_in_nor_its_owner_asked_to_control_it(self):
        self.auth.update_user("sue", "operator", [BRIDGE, HUB, EVENT_1])
        self.assertEqual((await self.save("sue", target=EVENT_1, keep_in=True))[0], 200)
        self.drop(EVENT_1, EVENT_GUEST)
        self.dial("1980", EVENT_1)
        await self.tick("19:45")
        self.dial(EVENT_1, EVENT_GUEST)
        await self.watch("19:50")
        self.assertEqual(self.sent, [f"1980 ilink 11 {EVENT_1}"])
        self.assertEqual(set(self.linked(BRIDGE)), {EVENT_1})


class NoBridgeTests(HubScheduleCase):
    async def test_a_site_without_a_bridge_has_no_box(self):
        status, _data = await self.save(node=CANYON, target=EVENT_1, keep_in=True)
        self.assertEqual(status, 400)
        self.assertEqual((await self.save(node=CANYON, target=EVENT_1))[0], 200)
        _, listed = await self.call("GET")
        self.assertNotIn("bridges", listed)
        await self.tick("19:45")
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})


class NoRolesTests(SiteCase):
    def site_nodes(self):
        return [NodeConfig(node="1998", host="demo", port=0, user="demo", password="")]

    async def test_a_site_without_roles_has_no_scheduled_links(self):
        self.assertEqual((await self.save(node="1998", target="1999", keep_in=True))[0], 404)
        self.assertEqual((await self.call("GET"))[0], 404)


if __name__ == "__main__":
    unittest.main()
