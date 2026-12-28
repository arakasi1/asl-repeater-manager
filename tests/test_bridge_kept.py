"""Bridges (spec #315, #317): a bridge kept in its hub for one outside link, by choice (ADR 0007's amendment).

A hub's Link to, asked and answered over the verb routes as the page does, on the demo engine and the test's clock with
the bridge 1988 dialed into the hub; ``watch()`` is one round of the bridge watcher.
"""

import sqlite3
import unittest

from live_page import ANYONE
from test_bridge_dial_first import Http, HttpCase
from test_bridge_out import Page
from test_bridge_watch import BRIDGE, NET, bridge
from test_scheduled_links import (
    CANYON, EVENT_1, EVENT_2, EVENT_GUEST, HUB, PARTNER_HUB, STATEWIDE, SUNDAY, RunnerCase,
)

from asl_rm.config import NodeConfig
from asl_rm.schedule import Job
from asl_rm.scheduled_links import ScheduledLinkStore

BOX = f"Keep DMR Bridge in Hub. It will be heard on {STATEWIDE}."


class KeptCase(HttpCase):
    async def asked(self, verb="link", user="ada", **body):
        """The question a verb asks, and what it says of the bridges ("" for nothing); nothing is sent."""
        self.sent.clear()
        status, data = await self.call(f"/api/network/{verb}", user, **body)
        self.assertEqual((status, self.sent), (200, []), data)
        return data["confirm"], data.get("keep", "")

    async def answered(self, verb="link", user="ada", *, keep=True, **body):
        """A verb asked, then confirmed with the box ticked or left alone, as the page sends it."""
        confirm, box = await self.asked(verb, user, **body)
        status, data = await self.call(f"/api/network/{verb}", user, confirm=confirm, keep=keep, keep_asked=box, **body)
        self.assertEqual(status, 200, data)
        self.assertNotIn("confirm", data)
        return data

    async def kept(self, **body):
        """The hub links out with the box ticked, and the bridge stays."""
        self.assertTrue((await self.answered(**{"node": HUB, "target": STATEWIDE, **body}))["ok"])
        self.assertNotIn(f"{BRIDGE} ilink 11 {HUB}", self.sent)

    async def stays(self, clock=None):
        await self.watch(clock)
        self.assertEqual((self.sent, self.in_hub()), ([], {HUB}))

    async def leaves(self, clock=None):
        await self.watch(clock)
        self.assertEqual((self.sent, self.in_hub()), ([f"{BRIDGE} ilink 11 {HUB}"], set()))

    def in_hub(self):
        return set(self.linked(BRIDGE))


class BoxTests(KeptCase):
    async def test_ticked_it_stays_with_no_drop_before_the_dial_or_after(self):
        self.assertEqual(await self.asked(node=HUB, target=STATEWIDE), (f"Link Hub to {STATEWIDE}?", BOX))
        data = await self.answered(node=HUB, target=STATEWIDE)
        self.assertTrue(data["ok"], data)
        self.assertEqual(self.sent, [f"{HUB} ilink 13 {STATEWIDE}"])
        await self.watch("19:00:02")
        await self.watch("19:30")
        self.assertEqual((self.sent, self.in_hub(), self.out()), ([], {HUB}, []))

    async def test_left_alone_it_leaves_as_before(self):
        await self.answered(node=HUB, target=STATEWIDE, keep=False)
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{HUB} ilink 13 {STATEWIDE}"])
        self.assertEqual(self.out(), [(HUB, HUB, STATEWIDE)])

    async def test_a_confirmed_request_that_says_nothing_of_bridges_takes_it_out(self):
        await self.verb("link", node=HUB, target=STATEWIDE)
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{HUB} ilink 13 {STATEWIDE}"])

    async def test_from_a_hub_joined_to_its_hub(self):
        self.dial(HUB, EVENT_2)
        self.assertEqual((await self.asked(node=EVENT_2, target=NET))[1], f"Keep DMR Bridge in Hub. It will be heard on {NET}.")
        await self.answered(node=EVENT_2, target=NET)
        self.assertEqual(self.sent, [f"{EVENT_2} ilink 13 {NET}"])
        await self.stays()

    async def test_not_from_a_joined_hub_whose_new_link_replaces_the_join(self):
        self.dial(EVENT_2, HUB)
        self.assertEqual((await self.asked(node=EVENT_2, target=NET))[1], "")

    async def test_joining_its_hub_to_one_that_links_out(self):
        body = {"node": EVENT_1, "target": HUB}  # Hub calls into Event 1, which is on its guest's net
        self.assertEqual((await self.asked("add", **body))[1], f"Keep DMR Bridge in Hub. It will be heard on {EVENT_GUEST}.")
        await self.answered("add", **body)
        self.assertEqual(self.sent, [f"{HUB} ilink 13 {EVENT_1}"])
        await self.stays("19:05")

    async def test_replacing_the_link_it_was_kept_for_asks_again(self):
        await self.kept()
        self.assertEqual((await self.asked(node=HUB, target=NET))[1], f"Keep DMR Bridge in Hub. It will be heard on {NET}.")
        await self.answered(node=HUB, target=NET)
        self.assertEqual(self.sent, [f"{HUB} ilink 13 {NET}", f"{HUB} ilink 11 {STATEWIDE}"])
        await self.stays("19:05")
        await self.answered(node=HUB, target=STATEWIDE, keep=False)
        self.assertIn(f"{BRIDGE} ilink 11 {HUB}", self.sent)

    async def test_the_same_node_again_right_after_is_a_new_link_with_its_own_answer(self):
        await self.kept()
        await self.watch()
        await self.verb("remove", node=HUB, target=STATEWIDE)
        self.assertEqual((await self.asked(node=HUB, target=STATEWIDE))[1], BOX)
        await self.answered(node=HUB, target=STATEWIDE, keep=False)
        self.assertEqual((self.in_hub(), self.out()), (set(), [(HUB, HUB, STATEWIDE)]))

    async def test_no_box_when_no_bridge_would_leave(self):
        self.dial(PARTNER_HUB, HUB)
        for verb, body in (("link", {"node": HUB, "target": EVENT_2}),  # one of our hubs, with no link out
                           ("link", {"node": EVENT_2, "target": NET}),  # a hub not joined to the bridge's
                           ("add", {"node": HUB, "target": EVENT_1}),  # it leaves its guest's net for Hub
                           ("move", {"node": CANYON, "target": EVENT_1}),  # a repeater takes no hub with it
                           ("remove", {"node": HUB, "target": BRIDGE})):
            with self.subTest(verb=verb, **body):
                self.assertEqual((await self.asked(verb, **body))[1], "")
        self.dial(HUB, NET)
        await self.watch()  # the bridge is out for a link made by hand
        self.assertEqual((await self.asked(node=HUB, target=STATEWIDE))[1], "")

    async def test_when_what_was_said_of_the_bridge_is_no_longer_so_it_asks_again(self):
        confirm, box = await self.asked(node=HUB, target=STATEWIDE)
        self.drop(BRIDGE, HUB)
        for keep in (True, False):
            status, data = await self.call("/api/network/link", node=HUB, target=STATEWIDE, confirm=confirm, keep=keep,
                                            keep_asked=box)
            self.assertEqual((data, self.sent), ({"ok": False, "confirm": confirm}, []))
        self.dial(BRIDGE, HUB)
        for keep in (True, False):  # asked with no bridge there: the page was shown no box
            status, data = await self.call("/api/network/link", node=HUB, target=STATEWIDE, confirm=confirm, keep=keep,
                                            keep_asked="")
            self.assertEqual((data, self.sent), ({"ok": False, "confirm": confirm, "keep": BOX}, []))
        status, data = await self.call("/api/network/link", node=HUB, target=STATEWIDE, confirm=confirm, keep=True)
        self.assertEqual((data, self.sent), ({"ok": False, "confirm": confirm, "keep": BOX}, []))

    async def test_a_partner_hub_linking_out_has_the_box_too(self):
        self.drop(BRIDGE, HUB)
        self.dial(BRIDGE, PARTNER_HUB)
        await self.answered("move", node=PARTNER_HUB, target=STATEWIDE)
        self.assertEqual(self.sent, [f"{PARTNER_HUB} ilink 13 {STATEWIDE}"])
        await self.watch()
        self.assertEqual(self.in_hub(), {PARTNER_HUB})


class TwoBridgesTests(KeptCase):
    def site_nodes(self):
        return [*super().site_nodes(), bridge("1980", "YSF Bridge")]

    def ysf_in(self):
        return {link.callee for link in self.links.links if link.caller == "1980"}

    async def test_one_box_names_them_all(self):
        self.dial("1980", HUB)
        self.assertEqual((await self.asked(node=HUB, target=STATEWIDE))[1],
                         f"Keep DMR Bridge and YSF Bridge in Hub. They will be heard on {STATEWIDE}.")
        self.drop("1980", HUB)
        self.dial("1980", EVENT_2)
        self.dial(HUB, EVENT_2, permanent=False)
        self.dial(EVENT_2, HUB)
        self.assertEqual((await self.asked(node=PARTNER_HUB, target=STATEWIDE))[1], "")
        self.links.links = [link for link in self.links.links if (link.caller, link.callee) != (HUB, EVENT_2)]
        self.assertEqual((await self.asked(node=HUB, target=STATEWIDE))[1],
                         f"Keep DMR Bridge in Hub and YSF Bridge in Event 2. They will be heard on {STATEWIDE}.")
        await self.answered(node=HUB, target=STATEWIDE)
        await self.watch()
        self.assertEqual((self.in_hub(), self.ysf_in()), ({HUB}, {EVENT_2}))

    async def test_only_the_one_the_person_may_control(self):
        self.dial("1980", HUB)
        self.auth.create_user("bo", "long-password", "operator", [HUB, "1980"])
        self.assertEqual((await self.asked(user="bo", node=HUB, target=STATEWIDE))[1],
                         f"Keep YSF Bridge in Hub. It will be heard on {STATEWIDE}.")
        await self.answered(user="bo", node=HUB, target=STATEWIDE)
        await self.watch()
        self.assertEqual((self.in_hub(), self.ysf_in()), (set(), {HUB}))


class WhoMayKeepItTests(KeptCase):
    async def test_not_someone_who_may_not_control_the_bridge(self):
        self.assertEqual((await self.asked(user="op", node=HUB, target=STATEWIDE))[1], "")
        await self.answered(user="op", node=HUB, target=STATEWIDE)  # ticked all the same
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{HUB} ilink 13 {STATEWIDE}"])

    async def test_nor_the_hub_the_bridge_is_in_or_the_one_that_links_out(self):
        self.auth.create_user("bo", "long-password", "operator", [BRIDGE, EVENT_2])
        self.auth.create_user("cy", "long-password", "operator", [BRIDGE, HUB, EVENT_2])
        self.dial(HUB, EVENT_2)
        self.assertEqual((await self.asked(user="bo", node=EVENT_2, target=NET))[1], "")
        self.drop(HUB, EVENT_2)
        self.dial(EVENT_1, EVENT_2)  # Event 1 is on its guest's net
        self.assertEqual((await self.asked("add", "cy", node=EVENT_2, target=HUB))[1], "")
        self.assertIn(EVENT_GUEST, (await self.asked("add", node=EVENT_2, target=HUB))[1])


class SecondLinkTests(KeptCase):
    """Another outside link that nobody chose it for takes the bridge out, until that one ends."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.kept()

    async def test_made_by_hand_it_comes_back_with_the_kept_link_still_up(self):
        self.dial(HUB, NET)
        await self.leaves("19:05")
        self.assertEqual(self.out(), [(HUB, HUB, NET)])
        await self.watch("19:50")
        self.drop(HUB, NET)
        await self.watch("20:00")
        self.assertEqual((self.sent, self.in_hub()), ([f"{BRIDGE} ilink 13 {HUB}"], {HUB}))
        self.assertEqual(self.details()[-1], f"it is kept in while Hub is linked to {STATEWIDE}; it left while Hub was linked to {NET}")
        await self.stays("20:00:02")

    async def test_made_in_advanced_controls_or_by_a_scheduled_command(self):
        await self.command(node=HUB, action="connect", target=NET)
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{HUB} ilink 3 {NET}"])
        await self.watch()
        self.drop(HUB, NET)
        await self.watch()
        self.assertEqual(self.in_hub(), {HUB})
        self.sent.clear()
        await self.engine.run_scheduled(self.engine.schedule.add(
            Job(node=HUB, action="connect", target=NET, at="20:00", days=[SUNDAY], owner="ada")))
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{HUB} ilink 3 {NET}"])

    async def test_from_a_hub_joined_to_its_hub(self):
        self.dial(EVENT_1, HUB)
        await self.leaves()
        self.assertEqual(self.out(), [(HUB, EVENT_1, EVENT_GUEST)])


class EndTests(KeptCase):
    """When the choice ends: from then on a link to the same node takes the bridge out."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.kept()
        await self.stays("19:00:02")

    async def test_once_its_link_has_been_gone_for_the_hold(self):
        self.drop(HUB, STATEWIDE)
        await self.stays("19:10")
        await self.stays("19:10:30")
        self.dial(HUB, STATEWIDE)
        await self.leaves("19:10:32")

    async def test_a_short_drop_and_reconnect_is_the_same_link(self):
        self.drop(HUB, STATEWIDE)
        await self.stays("19:10")
        await self.stays("19:10:28")
        self.dial(HUB, STATEWIDE)
        await self.stays("19:10:30")
        self.drop(HUB, STATEWIDE)  # and the count starts again
        await self.stays("19:10:32")
        await self.stays("19:11")
        self.dial(HUB, STATEWIDE)
        await self.stays("19:11:01")

    async def test_a_link_that_is_redialing_is_there(self):
        self.drop(HUB, STATEWIDE)
        self.dial(HUB, STATEWIDE, made=self.now, connecting=3600)
        await self.stays("19:10")
        await self.stays("19:20")
        self.drop(HUB, STATEWIDE)
        self.dial(HUB, STATEWIDE)
        await self.stays("19:21")

    async def test_a_hub_that_cant_be_read_ends_nothing(self):
        self.drop(HUB, STATEWIDE)
        await self.stays("19:10")
        self.silence(HUB)
        await self.stays("19:10:20")
        await self.stays("19:20")
        self.silence()
        await self.stays("19:20:02")  # gone, but not for long that anyone saw
        self.dial(HUB, STATEWIDE)
        await self.stays("19:20:04")

    async def test_a_command_to_the_same_node_right_after_is_a_link_nobody_chose_it_for(self):
        self.drop(HUB, STATEWIDE)
        await self.stays("19:10")
        await self.command(node=HUB, action="connect", target=STATEWIDE)
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{HUB} ilink 3 {STATEWIDE}"])

    async def test_a_command_on_the_link_that_is_up_leaves_the_choice(self):
        await self.command(node=HUB, action="connect", target=STATEWIDE)
        self.assertEqual(self.sent, [f"{HUB} ilink 3 {STATEWIDE}"])
        await self.stays()

    async def test_when_the_bridge_is_removed_from_the_hub(self):
        await self.verb("remove", node=HUB, target=BRIDGE)
        self.assertEqual((self.in_hub(), self.out()), (set(), []))
        await self.watch()
        self.assertEqual((self.sent, self.in_hub()), ([], set()))  # and it isn't put back
        self.dial(BRIDGE, HUB)
        await self.leaves()

    async def test_when_it_is_disconnected(self):
        await self.verb("disconnect", node=BRIDGE)
        self.assertEqual((self.in_hub(), self.out()), (set(), []))
        await self.watch()
        self.assertEqual((self.sent, self.in_hub()), ([], set()))
        self.dial(BRIDGE, HUB)
        await self.leaves()

    async def test_when_it_is_disconnected_while_out_for_another_link(self):
        self.dial(HUB, NET)
        await self.leaves()
        await self.verb("disconnect", node=BRIDGE)
        self.drop(HUB, NET)
        await self.watch()
        self.assertEqual((self.sent, self.in_hub()), ([], set()))
        self.dial(BRIDGE, HUB)
        await self.leaves()

    async def test_when_it_is_moved_to_a_hub_that_link_doesnt_reach(self):
        await self.verb("add", node=EVENT_2, target=BRIDGE)
        self.assertEqual(self.in_hub(), {EVENT_2})
        self.drop(BRIDGE, EVENT_2)
        self.dial(BRIDGE, HUB)
        await self.leaves()

    async def test_but_not_when_that_link_reaches_the_hub_it_moves_to(self):
        self.dial(EVENT_2, HUB)
        await self.verb("add", node=EVENT_2, target=BRIDGE)
        await self.watch("19:30")
        self.assertEqual((self.sent, self.in_hub()), ([], {EVENT_2}))

    async def test_when_it_is_moved_while_out_for_another_link(self):
        self.dial(HUB, NET)
        await self.leaves()
        await self.verb("add", node=EVENT_2, target=BRIDGE)
        self.drop(HUB, NET)
        self.drop(BRIDGE, EVENT_2)
        self.dial(BRIDGE, HUB)
        await self.leaves()


class JoinEndTests(KeptCase):
    async def test_when_its_hub_is_no_longer_joined_to_the_one_that_links_out(self):
        await self.kept(verb="add", node=EVENT_1, target=HUB)
        await self.stays("19:00:02")
        self.drop(HUB, EVENT_1)
        await self.stays("19:10")
        await self.stays("19:10:28")
        self.dial(HUB, EVENT_1)  # a join that comes back soon is the same one
        await self.stays("19:10:30")
        self.drop(HUB, EVENT_1)
        await self.stays("19:20")
        await self.stays("19:20:30")
        self.dial(HUB, EVENT_1)
        await self.leaves("19:20:32")


class FailedDialTests(KeptCase):
    async def failed(self, reply):
        self.on_send = lambda command, local: reply if command.endswith(f"ilink 13 {STATEWIDE}") else None
        self.assertFalse((await self.answered(node=HUB, target=STATEWIDE))["ok"])
        self.assertNotIn(f"{BRIDGE} ilink 11 {HUB}", self.sent)
        self.on_send = None
        self.dial(HUB, STATEWIDE)  # by hand
        await self.leaves()

    async def test_a_dial_refused_ends_the_choice(self):
        await self.failed("Error: no route")

    async def test_when_the_choice_cant_be_saved_nothing_is_sent(self):
        def broken(*_args):
            raise sqlite3.OperationalError("database is locked")

        confirm, box = await self.asked(node=HUB, target=STATEWIDE)
        self.engine.scheduled_links.keep_bridges = broken
        status, data = await self.call("/api/network/link", node=HUB, target=STATEWIDE, confirm=confirm, keep=True, keep_asked=box)
        self.assertEqual((status, data["error"]), (400, "it couldn't be saved which bridge to keep in, so nothing was sent: "
                                                        "database is locked"))
        self.assertEqual((self.sent, self.in_hub()), ([], {HUB}))

    async def test_a_link_that_never_comes_up_ends_the_choice(self):
        await self.failed("OK")


class UndoTests(KeptCase):
    async def test_of_the_link_it_was_kept_for_ends_the_choice(self):
        await self.kept()
        await self.verb("undo")
        self.assertEqual(self.sent, [f"{HUB} ilink 11 {STATEWIDE}"])
        self.dial(HUB, STATEWIDE)
        await self.leaves()

    async def test_of_a_link_that_replaced_it_puts_the_choice_back(self):
        await self.kept()
        await self.answered(node=HUB, target=NET, keep=False)
        self.assertEqual(self.in_hub(), set())
        await self.verb("undo")
        await self.watch()
        await self.stays("19:05")
        self.assertIn(STATEWIDE, self.linked(HUB))

    async def test_of_removing_disconnecting_or_moving_the_bridge_puts_it_back_in_with_its_choice(self):
        await self.kept()
        for verb, body in (("remove", {"node": HUB, "target": BRIDGE}), ("disconnect", {"node": BRIDGE}),
                           ("add", {"node": EVENT_2, "target": BRIDGE})):
            with self.subTest(verb):
                await self.verb(verb, **body)
                self.assertNotIn(HUB, self.in_hub())
                await self.verb("undo")
                self.assertEqual(self.in_hub(), {HUB})
                await self.stays()

    async def test_of_disconnecting_it_while_out_for_another_link_has_it_wait_to_go_back_with_its_choice(self):
        await self.kept()
        self.dial(HUB, NET)
        await self.leaves()
        await self.verb("disconnect", node=BRIDGE)
        await self.verb("undo")
        self.assertEqual(self.out(), [(HUB, HUB, NET)])
        self.drop(HUB, NET)
        await self.watch()
        self.assertEqual((self.sent, self.in_hub()), ([f"{BRIDGE} ilink 13 {HUB}"], {HUB}))
        await self.stays("19:05")

    async def test_of_a_change_that_ended_the_join_puts_the_choice_back_with_it(self):
        await self.kept(verb="add", node=EVENT_1, target=HUB)
        await self.watch()
        await self.verb("link", node=HUB, target=EVENT_2)  # in place of Event 1, which is on its guest's net
        await self.watch()
        await self.verb("undo")
        self.assertEqual(self.sent, [f"{HUB} ilink 13 {EVENT_1}", f"{HUB} ilink 11 {EVENT_2}"])
        await self.stays("19:05")

    async def test_into_a_hub_that_has_linked_out_elsewhere_since_is_still_refused(self):
        await self.kept()
        await self.verb("remove", node=HUB, target=BRIDGE)
        self.dial(HUB, NET)
        status, data = await self.call("/api/network/undo")
        self.assertEqual((status, data["error"]), (400, f"Hub is linked out to {NET}, so DMR Bridge can't join it until "
                                                        "that link ends"))

    async def test_a_question_of_undo_has_no_box(self):
        await self.answered(node=HUB, target=STATEWIDE, keep=False)
        await self.watch()
        await self.verb("remove", node=HUB, target=STATEWIDE)
        await self.watch()
        self.assertEqual(self.in_hub(), {HUB})
        await self.verb("undo")  # the link out is back, and the bridge leaves for it as before
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{HUB} ilink 13 {STATEWIDE}"])


class LastingTests(KeptCase):
    async def test_a_restart_of_the_dashboard(self):
        await self.kept()
        await self.restart()
        await self.stays("19:05")
        self.dial(HUB, NET)
        await self.leaves()

    async def test_a_database_from_before_opens(self):
        await self.engine.close()
        with sqlite3.connect(self.data / "scheduled_links.db") as old:
            old.execute("DROP TABLE bridge_keeps")
        old.close()
        self.start_service()
        self.assertIsInstance(self.store, ScheduledLinkStore)
        await self.kept()
        await self.stays()


class ToldTests(KeptCase):
    """What every page is told, and what the action log says."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.page = Page()
        self.engine.hub.add(self.page, request=ANYONE)

    def told(self):
        networks = [message["data"] for message in self.page.messages if message["type"] == "network"]
        return {key: value for key, value in networks[-1]["bridges"][BRIDGE].items() if key != "hubs"}

    async def test_what_keeps_it_in_beside_what_keeps_it_out(self):
        await self.kept()
        kept = {"kept": [{"source": HUB, "remote": STATEWIDE}]}
        self.assertEqual(self.told(), kept)  # at once
        self.dial(HUB, NET)
        await self.watch()
        self.assertEqual(self.told(), {"out": {"hub": HUB, "source": HUB, "remote": NET}})
        self.drop(HUB, NET)
        await self.watch()
        await self.watch()
        self.assertEqual(self.told(), kept)
        self.silence(HUB)
        await self.watch()
        self.assertEqual(self.told(), kept)
        self.silence()
        self.drop(HUB, STATEWIDE)
        await self.watch()
        self.assertEqual(self.told(), {})

    async def test_two_links_it_is_kept_in_for(self):
        await self.kept()
        self.dial(HUB, EVENT_2)
        await self.kept(node=EVENT_2, target=NET)
        self.assertEqual(self.told(), {"kept": [{"source": HUB, "remote": STATEWIDE}, {"source": EVENT_2, "remote": NET}]})

    async def test_the_action_log_says_who_kept_it_in_and_for_which_node(self):
        self.auth.create_user("bo", "long-password", "operator", [HUB, BRIDGE])
        await self.kept(user="bo")
        [row] = self.log.recent()
        self.assertEqual((row["user"], row["action"], row["node"], row["target"]), ("bo", "link to", HUB, STATEWIDE))
        self.assertEqual(row["detail"], f"rpt cmd {HUB} ilink 13 {STATEWIDE} · DMR Bridge kept in while Hub is linked to {STATEWIDE}")

    async def test_a_link_that_took_it_out_says_nothing_of_keeping(self):
        await self.answered(node=HUB, target=STATEWIDE, keep=False)
        self.assertNotIn("kept", " ".join(self.details()))


class WithoutABridgeTests(Http, RunnerCase):
    async def test_the_question_and_the_link_are_as_before(self):
        status, data = await self.call("/api/network/link", node=HUB, target=STATEWIDE)
        self.assertEqual(data, {"ok": False, "confirm": f"Link Hub to {STATEWIDE}?"})
        self.sent.clear()
        status, data = await self.call("/api/network/link", node=HUB, target=STATEWIDE, confirm=data["confirm"], keep=True,
                                        keep_asked="")
        self.assertEqual((data["ok"], self.sent), (True, [f"{HUB} ilink 13 {STATEWIDE}"]))
        self.assertNotIn("kept in", " ".join(self.details()))
        self.assertNotIn("bridges", self.engine.network.payload())


class WithoutRolesTests(Http, RunnerCase):
    def site_nodes(self):
        return [NodeConfig(node="1998", host="demo", port=0, user="demo", password="")]

    async def test_there_is_no_link_to_and_nothing_to_keep(self):
        status, _data = await self.call("/api/network/link", node="1998", target="2000", keep=True)
        self.assertEqual((status, self.sent, self.engine.bridge_watch), (404, [], None))


if __name__ == "__main__":
    unittest.main()
