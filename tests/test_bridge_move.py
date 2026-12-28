"""Moving a bridge between hubs (#277): a hub's Link to… → Our nodes, through the server's Add.

The bridge's own node leaves the hub it dials and dials the new one; for a hub that links out, or is joined to one that
does, the question warns of it (ADR 0007; what a Yes then does is in test_bridge_warned.py). The demo engine on the test's clock with the bridge 1988 dialed into the hub, and Event 1
on its guest's net, through the verb routes as the page calls them.
"""

import sqlite3
import unittest

from test_bridge_dial_first import Http, HttpCase
from test_bridge_watch import BRIDGE, NET, bridge
from test_manager_verbs import VerbCase, network
from test_scheduled_links import EVENT_1, EVENT_2, EVENT_GUEST, HUB, PARTNER_HUB, STATEWIDE, RunnerCase

from asl_rm.config import NodeConfig

CALLS = "DMR Bridge is linked to Hub. It will call into Event 2 instead. Go ahead?"


class MoveTests(HttpCase):
    def hide(self, node, other):
        """``node``'s own reads stop showing its link to ``other``; the other end still does."""
        poll = self.engine._poll_node

        async def hidden(polled):
            snapshot = await poll(polled)
            if polled == node:
                snapshot = {**snapshot, "conns": [conn for conn in snapshot["conns"] if conn["node"] != other]}
            return snapshot

        self.engine._poll_node = hidden

    async def test_add_moves_it_from_its_own_node_after_asking_and_undo_puts_it_back(self):
        status, data = await self.call("/api/network/add", node=EVENT_2, target=BRIDGE, say_who_calls=True)
        self.assertEqual((status, data), (200, {"ok": False, "confirm": CALLS}))
        self.assertEqual(self.sent, [])
        data = await self.verb("add", node=EVENT_2, target=BRIDGE, say_who_calls=True)
        self.assertEqual((data["ok"], data["message"]), (True, "Added DMR Bridge to Event 2"), data)
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 13 {EVENT_2}", f"{BRIDGE} ilink 11 {HUB}"])
        self.assertEqual(self.linked(BRIDGE), {EVENT_2: ("OUT", "Transceive", True)})
        await self.verb("undo")
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 13 {HUB}", f"{BRIDGE} ilink 11 {EVENT_2}"])
        self.assertEqual(self.linked(BRIDGE), {HUB: ("OUT", "Transceive", True)})

    async def test_without_asking_who_calls_add_keeps_its_own_question(self):
        status, data = await self.call("/api/network/add", node=EVENT_2, target=BRIDGE)
        self.assertEqual(data["confirm"], "DMR Bridge is linked to Hub. Link it to Event 2 instead?")

    async def test_a_hub_that_dialed_the_bridge_drops_it_itself_and_its_mode_is_kept(self):
        # Only the end that dialed a permanent link stops redialing it when it drops it.
        self.drop(BRIDGE, HUB)
        self.dial(HUB, BRIDGE, mode="Monitor", permanent=False)
        status, data = await self.call("/api/network/add", node=EVENT_2, target=BRIDGE, say_who_calls=True)
        self.assertEqual(data["confirm"], CALLS)
        await self.verb("add", node=EVENT_2, target=BRIDGE, say_who_calls=True)
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 12 {EVENT_2}", f"{HUB} ilink 11 {BRIDGE}"])
        self.assertEqual(self.linked(BRIDGE), {EVENT_2: ("OUT", "Monitor", True)})
        await self.verb("undo")
        self.assertEqual(self.sent, [f"{HUB} ilink 2 {BRIDGE}", f"{BRIDGE} ilink 11 {EVENT_2}"])
        self.assertEqual(self.linked(BRIDGE), {HUB: ("IN", "Monitor", False)})

    async def test_when_that_hub_cant_drop_it_undo_takes_back_the_new_link(self):
        self.drop(BRIDGE, HUB)
        self.dial(HUB, BRIDGE)
        self.on_send = lambda command, local: "Error: busy" if local == HUB else None
        status, data = await self.call("/api/network/add", node=EVENT_2, target=BRIDGE, say_who_calls=True, confirm=CALLS)
        self.assertEqual((data["ok"], set(self.linked(BRIDGE)), data["undo"] > 0), (False, {HUB, EVENT_2}, True), data)
        self.on_send = None
        await self.verb("undo")
        self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([f"{BRIDGE} ilink 11 {EVENT_2}"], {HUB}))

    async def test_without_asking_who_calls_a_hub_that_dialed_it_is_named_too(self):
        self.drop(BRIDGE, HUB)
        self.dial(HUB, BRIDGE)
        status, data = await self.call("/api/network/add", node=EVENT_2, target=BRIDGE)
        self.assertEqual(data["confirm"], "DMR Bridge is linked to Hub. Link it to Event 2 instead?")

    async def test_a_partner_hub_takes_it(self):
        await self.verb("add", node=PARTNER_HUB, target=BRIDGE, say_who_calls=True)
        self.assertEqual(set(self.linked(BRIDGE)), {PARTNER_HUB})

    async def test_once_moved_it_leaves_and_returns_with_its_new_hub(self):
        await self.verb("add", node=EVENT_2, target=BRIDGE, say_who_calls=True)
        self.dial(EVENT_2, NET)
        await self.watch()
        self.assertEqual((self.sent, self.out()), ([f"{BRIDGE} ilink 11 {EVENT_2}"], [(EVENT_2, EVENT_2, NET)]))
        self.drop(EVENT_2, NET)
        await self.watch()
        self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([f"{BRIDGE} ilink 13 {EVENT_2}"], {EVENT_2}))

    async def test_undo_into_a_hub_that_has_linked_out_since_is_refused(self):
        await self.verb("add", node=EVENT_2, target=BRIDGE, say_who_calls=True)
        self.dial(HUB, STATEWIDE)
        self.sent.clear()
        status, data = await self.call("/api/network/undo")
        self.assertEqual((status, data["error"]), (400, f"Hub is linked out to {STATEWIDE}, so DMR Bridge can't join it "
                                                        "until that link ends"))
        self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([], {EVENT_2}))


    async def test_undo_of_removing_it_is_refused_once_its_hub_has_linked_out(self):
        await self.verb("remove", node=HUB, target=BRIDGE)
        self.assertEqual(self.linked(BRIDGE), {})
        self.dial(HUB, STATEWIDE)
        self.sent.clear()
        status, data = await self.call("/api/network/undo")
        self.assertEqual((status, data.get("error")), (400, f"Hub is linked out to {STATEWIDE}, so DMR Bridge can't "
                                                             "join it until that link ends"))
        self.assertEqual((self.sent, self.linked(BRIDGE)), ([], {}))

    async def test_undo_is_refused_once_another_hub_is_redialing_it(self):
        await self.verb("add", node=EVENT_2, target=BRIDGE, say_who_calls=True)
        self.dial(EVENT_1, BRIDGE, made=self.now, connecting=60)
        self.hide(BRIDGE, EVENT_1)  # while a link is redialed, only the end that dialed it shows it
        self.sent.clear()
        status, data = await self.call("/api/network/undo")
        self.assertEqual((status, data.get("error")),
                         (400, "DMR Bridge has changed since (now in Event 2, Event 1), so it was not undone"))
        self.assertEqual(self.sent, [])

class SilentHubTests(HttpCase):
    """A hub that isn't answering may hold the bridge, or couldn't drop it: the bridge is never left in two hubs."""

    async def refused(self):
        self.sent.clear()
        status, data = await self.call("/api/network/add", node=EVENT_2, target=BRIDGE, say_who_calls=True, confirm=CALLS)
        self.assertEqual((status, self.sent), (400, []), data)
        return data["error"]

    async def test_one_that_may_be_redialing_it(self):
        self.silence(EVENT_1)
        self.assertEqual(await self.refused(), "Event 1 isn't answering, so it can't be told whether DMR Bridge is "
                                               "linked to it")

    async def test_one_that_dialed_it(self):
        self.drop(BRIDGE, HUB)
        self.dial(HUB, BRIDGE)
        self.silence(HUB)
        self.assertEqual(await self.refused(), "Hub isn't answering, so it can't drop DMR Bridge")

    async def test_one_last_read_without_it_is_still_a_reason(self):
        # #279: it may have dialed the bridge since, and only the end that dialed shows a redial.
        await self.watch()
        self.silence(EVENT_1)
        self.assertEqual(await self.refused(), "Event 1 isn't answering, so it can't be told whether DMR Bridge is "
                                               "linked to it")

    async def test_one_the_bridge_dialed_is_no_reason(self):
        self.silence(HUB)
        await self.verb("add", node=EVENT_2, target=BRIDGE, say_who_calls=True)
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 13 {EVENT_2}", f"{BRIDGE} ilink 11 {HUB}"])

class WhileOutTests(HttpCase):
    """Moved while it is out of its hub for that hub's outside link: the watcher never brings it back there."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.drop(BRIDGE, HUB)
        self.dial(BRIDGE, HUB, mode="Monitor", permanent=False)
        self.dial(HUB, STATEWIDE)
        await self.watch()
        self.assertEqual(self.out(), [(HUB, HUB, STATEWIDE)])

    async def test_its_saved_drop_is_forgotten_and_it_dials_in_the_mode_it_had(self):
        status, data = await self.call("/api/network/add", node=EVENT_2, target=BRIDGE, say_who_calls=True)
        self.assertEqual(data["confirm"], "DMR Bridge will call into Event 2. Go ahead?")
        await self.verb("add", node=EVENT_2, target=BRIDGE, say_who_calls=True)
        self.assertEqual((self.sent, self.out()), ([f"{BRIDGE} ilink 12 {EVENT_2}"], []))
        # Hub's link ends while the bridge's own is being redialed: it isn't pulled back to Hub.
        self.drop(HUB, STATEWIDE)
        self.drop(BRIDGE, EVENT_2)
        await self.watch()
        self.assertEqual(self.sent, [])

    async def test_undo_leaves_it_out_of_its_hub_as_it_was_until_that_link_ends(self):
        await self.verb("add", node=EVENT_2, target=BRIDGE, say_who_calls=True)
        await self.verb("undo")
        self.assertEqual((self.sent, self.linked(BRIDGE), self.out()), ([f"{BRIDGE} ilink 11 {EVENT_2}"], {}, [(HUB, HUB, STATEWIDE)]))
        await self.watch()
        self.assertEqual(self.sent, [])
        self.drop(HUB, STATEWIDE)
        await self.watch()
        self.assertEqual((self.sent, self.linked(BRIDGE)), ([f"{BRIDGE} ilink 2 {HUB}"], {HUB: ("OUT", "Monitor", False)}))

    async def test_undo_once_its_new_link_is_gone_still_leaves_it_waiting_to_go_back(self):
        await self.verb("add", node=EVENT_2, target=BRIDGE, say_who_calls=True)
        self.drop(BRIDGE, EVENT_2)
        self.sent.clear()
        data = await self.verb("undo")
        self.assertEqual((data["ok"], self.sent, self.out()), (True, [], [(HUB, HUB, STATEWIDE)]))
        self.drop(HUB, STATEWIDE)
        await self.watch()
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 2 {HUB}"])

    async def test_a_drop_that_cant_be_forgotten_doesnt_undo_the_move_or_its_undo(self):
        def broken(*_args):
            raise sqlite3.OperationalError("database is locked")

        self.engine.scheduled_links.bridge_back = broken
        with self.assertLogs("asl_rm", "ERROR"):
            data = await self.verb("add", node=EVENT_2, target=BRIDGE, say_who_calls=True)
        self.assertEqual((data["ok"], data["error"], data["undo"] > 0), (True, "", True), data)
        self.assertEqual(set(self.linked(BRIDGE)), {EVENT_2})

    async def test_not_into_the_hub_it_is_on_its_way_back_to(self):
        self.drop(HUB, STATEWIDE)  # the watcher hasn't brought it back yet
        self.sent.clear()
        status, data = await self.call("/api/network/add", node=HUB, target=BRIDGE, say_who_calls=True,
                                        confirm="DMR Bridge will call into Hub. Go ahead?")
        self.assertEqual((status, data.get("error")), (400, "DMR Bridge is on its way back to Hub"))
        self.assertEqual((self.sent, self.out()), ([], [(HUB, HUB, STATEWIDE)]))

    async def test_while_that_hub_still_links_out_it_asks_naming_the_link(self):
        status, data = await self.call("/api/network/add", node=HUB, target=BRIDGE, say_who_calls=True)
        self.assertEqual((status, data), (200, {"ok": False, "confirm": f"DMR Bridge will call into Hub. Hub is linked out to "
                                                f"{STATEWIDE}. DMR Bridge will be heard there. Go ahead?"}))

    async def test_only_someone_who_may_command_the_hub_it_was_to_go_back_to(self):
        self.auth.create_user("bo", "long-password", "operator", [BRIDGE, HUB, EVENT_2])
        self.auth.create_user("cy", "long-password", "operator", [BRIDGE, EVENT_2])
        self.sent.clear()
        status, data = await self.call("/api/network/add", "cy", node=EVENT_2, target=BRIDGE, say_who_calls=True,
                                        confirm="DMR Bridge will call into Event 2. Go ahead?")
        self.assertEqual((status, self.sent, self.out()), (403, [], [(HUB, HUB, STATEWIDE)]), data)
        await self.verb("add", "bo", node=EVENT_2, target=BRIDGE, say_who_calls=True)
        self.assertEqual(self.out(), [])


class WhoMayMoveItTests(HttpCase):
    """Only someone who may command the bridge, the hub it leaves and the hub it joins."""

    async def test_every_node_it_touches(self):
        for name, nodes in (("bo", [BRIDGE, HUB, EVENT_2]), ("cy", [BRIDGE, EVENT_2]), ("di", [HUB, EVENT_2])):
            self.auth.create_user(name, "long-password", "operator", nodes)
        for name in ("cy", "di", "op"):
            with self.subTest(name):
                status, data = await self.call("/api/network/add", name, node=EVENT_2, target=BRIDGE, confirm=CALLS,
                                                say_who_calls=True)
                self.assertEqual(status, 403, data)
        self.assertEqual(self.sent, [])
        await self.verb("add", "bo", node=EVENT_2, target=BRIDGE, say_who_calls=True)
        self.assertEqual(set(self.linked(BRIDGE)), {EVENT_2})


class WithoutAWatcherTests(VerbCase):
    """With nothing to keep it out of a hub that links out (no store for its drops), a bridge isn't moved."""

    nodes = [*network(), bridge()]

    async def test_add_refuses_it_as_before(self):
        status, data = await self.post("add", node=EVENT_2, target=BRIDGE, say_who_calls=True, confirm=True)
        self.assertEqual((status, data["error"]), (400, "DMR Bridge is a bridge. It links itself into its hub"))
        self.assertEqual(self.sent, [])


class WithoutRolesTests(Http, RunnerCase):
    """A site whose only role is a bridge has no hub network: no verbs, as before."""

    def site_nodes(self):
        return [bridge(), NodeConfig(node="1998", host="demo", port=0, user="demo", password="")]

    async def test_add_is_not_there(self):
        status, _data = await self.call("/api/network/add", node="1998", target=BRIDGE)
        self.assertEqual((status, self.sent), (404, []))


class LinkedOutTests(HttpCase):
    """A hub that links out, or is joined to one that does: it asks, naming who would hear the bridge (#318)."""

    async def asked(self, hub):
        status, data = await self.call("/api/network/add", node=hub, target=BRIDGE, say_who_calls=True)
        self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([], {HUB}))
        self.assertEqual((status, set(data)), (200, {"ok", "confirm"}), data)
        return data["confirm"]

    async def test_a_hub_linked_out(self):
        self.assertEqual(await self.asked(EVENT_1),
                         f"DMR Bridge is linked to Hub. It will call into Event 1 instead. Event 1 is linked out to {EVENT_GUEST}. "
                         "DMR Bridge will be heard there. Go ahead?")

    async def test_a_hub_joined_to_one_linked_out(self):
        self.dial(EVENT_2, EVENT_1)
        self.assertEqual(await self.asked(EVENT_2),
                         "DMR Bridge is linked to Hub. It will call into Event 2 instead. Event 2 is joined to Event 1, which is "
                         f"linked out to {EVENT_GUEST}. DMR Bridge will be heard there. Go ahead?")

    async def test_a_hub_in_the_group_that_isnt_answering_is_still_a_refusal(self):
        self.dial(EVENT_2, EVENT_1)
        self.silence(EVENT_1)
        status, data = await self.call("/api/network/add", node=EVENT_2, target=BRIDGE, say_who_calls=True)
        self.assertEqual((status, data), (400, {"error": "Event 1 isn't answering, so whether it links out can't be told"}))
        self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([], {HUB}))

    async def test_a_link_out_the_dashboard_is_still_dialing(self):
        await self.engine.bridge_watch.dialing([(EVENT_2, STATEWIDE)])  # sent, not showing yet
        self.assertIn(f"linked out to {STATEWIDE}", await self.asked(EVENT_2))

    async def test_a_link_out_still_being_dialed(self):
        self.dial(EVENT_2, STATEWIDE, made=self.now, connecting=60)
        self.assertIn(f"linked out to {STATEWIDE}", await self.asked(EVENT_2))


if __name__ == "__main__":
    unittest.main()
