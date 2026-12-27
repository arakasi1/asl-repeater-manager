"""The bridge's own Link to… and Disconnect (#316), through the verb routes as its card's menu calls them.

Its Link to is the server's Add asked from the bridge's side, whose moves test_bridge_move.py has; here is what the
menu adds: no target but our hubs, and Disconnect, on a bridge in its hub and on one that is out for an outside link.
"""

import asyncio
import sqlite3
import unittest

from test_bridge_dial_first import Http, HttpCase
from test_bridge_watch import BRIDGE, NET, bridge
from test_manager_verbs import VerbCase, network
from test_scheduled_links import CANYON, EVENT_1, EVENT_2, HUB, STATEWIDE, RunnerCase

from asl_rm.config import NodeConfig
from asl_rm.demo_network import Link as DemoLink

LEAVES = "Disconnect DMR Bridge? It will be in no hub."
STAYS_OUT = "Disconnect DMR Bridge? It won't go back to Hub."


class DisconnectTests(HttpCase):
    async def test_it_asks_then_leaves_its_hub_and_undo_puts_it_back(self):
        status, data = await self.call("/api/network/disconnect", node=BRIDGE)
        self.assertEqual((status, data, self.sent), (200, {"ok": False, "confirm": LEAVES}, []))
        data = await self.verb("disconnect", node=BRIDGE)
        self.assertEqual((data["ok"], data["message"]), (True, "Disconnected DMR Bridge"), data)
        self.assertEqual((self.sent, self.linked(BRIDGE)), ([f"{BRIDGE} ilink 11 {HUB}"], {}))
        await self.verb("undo")
        self.assertEqual((self.sent, self.linked(BRIDGE)), ([f"{BRIDGE} ilink 13 {HUB}"], {HUB: ("OUT", "Transceive", True)}))

    async def test_it_isnt_put_back_by_itself(self):
        await self.verb("disconnect", node=BRIDGE)
        await self.watch()
        self.dial(HUB, STATEWIDE)
        await self.watch()
        self.drop(HUB, STATEWIDE)
        await self.watch()
        self.assertEqual((self.sent, self.linked(BRIDGE), self.out()), ([], {}, []))

    async def test_a_hub_that_dialed_it_drops_it_itself_and_undo_dials_it_from_there_as_it_was(self):
        self.drop(BRIDGE, HUB)
        self.dial(HUB, BRIDGE, mode="Monitor", permanent=False)
        await self.verb("disconnect", node=BRIDGE)
        self.assertEqual((self.sent, self.linked(BRIDGE)), ([f"{HUB} ilink 11 {BRIDGE}"], {}))
        await self.verb("undo")
        self.assertEqual((self.sent, self.linked(BRIDGE)), ([f"{HUB} ilink 2 {BRIDGE}"], {HUB: ("IN", "Monitor", False)}))

    async def test_links_someone_made_past_the_menu_go_too(self):
        # By DTMF or in Advanced controls: Disconnect on a repeater takes it off every link, and so it does here.
        self.dial(BRIDGE, NET)
        self.dial(BRIDGE, CANYON)
        await self.verb("disconnect", node=BRIDGE)
        self.assertEqual((sorted(self.sent), self.linked(BRIDGE)),
                         (sorted(f"{BRIDGE} ilink 11 {far}" for far in (HUB, NET, CANYON)), {}))

    async def test_with_no_link_and_nothing_to_go_back_to_there_is_nothing_to_drop(self):
        self.drop(BRIDGE, HUB)
        status, data = await self.call("/api/network/disconnect", node=BRIDGE)
        self.assertEqual((status, data["error"], self.sent), (400, "DMR Bridge has no links to drop", []))

    async def test_undo_into_a_hub_that_has_linked_out_since_is_refused(self):
        await self.verb("disconnect", node=BRIDGE)
        self.dial(HUB, STATEWIDE)
        self.sent.clear()
        status, data = await self.call("/api/network/undo")
        self.assertEqual((status, data["error"]), (400, f"Hub is linked out to {STATEWIDE}, so DMR Bridge can't join it "
                                                        "until that link ends"))
        self.assertEqual((self.sent, self.linked(BRIDGE), self.out()), ([], {}, []))

    async def test_undo_is_refused_once_someone_has_linked_it_again(self):
        await self.verb("disconnect", node=BRIDGE)
        self.dial(BRIDGE, EVENT_2)
        status, data = await self.call("/api/network/undo")
        self.assertEqual((status, data["error"]), (400, "DMR Bridge has changed since (now in Event 2), so it was not undone"))

    async def test_a_silent_hub_stops_it_only_when_that_hub_would_have_to_drop_it_or_may_have_it(self):
        self.silence(EVENT_2)
        await self.verb("disconnect", node=BRIDGE)
        self.assertEqual(self.linked(BRIDGE), {})
        self.sent.clear()
        status, data = await self.call("/api/network/disconnect", node=BRIDGE)
        self.assertEqual((status, data["error"]), (400, "Event 2 isn't answering, so it can't be told whether DMR Bridge "
                                                        "is linked to it"))
        self.dial(HUB, BRIDGE)
        self.silence(HUB)
        status, data = await self.call("/api/network/disconnect", node=BRIDGE)
        self.assertEqual((status, data["error"]), (400, "Hub isn't answering, so it can't drop DMR Bridge"))
        self.assertEqual(self.sent, [])


class DisconnectWhileOutTests(HttpCase):
    """Disconnect on a bridge that is already out for its hub's outside link: it stays out when that link ends."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.drop(BRIDGE, HUB)
        self.dial(BRIDGE, HUB, mode="Monitor", permanent=False)
        self.dial(HUB, STATEWIDE)
        await self.watch()
        self.assertEqual(self.out(), [(HUB, HUB, STATEWIDE)])
        self.sent.clear()

    async def test_its_saved_drop_is_forgotten_and_the_pages_are_told(self):
        status, data = await self.call("/api/network/disconnect", node=BRIDGE)
        self.assertEqual((status, data), (200, {"ok": False, "confirm": STAYS_OUT}))
        self.assertEqual(self.out(), [(HUB, HUB, STATEWIDE)])
        data = await self.verb("disconnect", node=BRIDGE)
        self.assertEqual((data["ok"], data["undo"] > 0, self.sent, self.out()), (True, True, [], []), data)
        self.assertNotIn("out", self.engine.network.payload()["bridges"][BRIDGE])
        self.drop(HUB, STATEWIDE)
        await self.watch()
        self.assertEqual((self.sent, self.linked(BRIDGE)), ([], {}))

    async def test_undo_saves_the_drop_again_so_it_goes_back_as_it_was(self):
        await self.verb("disconnect", node=BRIDGE)
        await self.verb("undo")
        self.assertEqual((self.sent, self.linked(BRIDGE), self.out()), ([], {}, [(HUB, HUB, STATEWIDE)]))
        self.drop(HUB, STATEWIDE)
        await self.watch()
        self.assertEqual((self.sent, self.linked(BRIDGE)), ([f"{BRIDGE} ilink 2 {HUB}"], {HUB: ("OUT", "Monitor", False)}))

    async def test_undo_once_that_link_has_ended_brings_it_back(self):
        await self.verb("disconnect", node=BRIDGE)
        self.drop(HUB, STATEWIDE)
        await self.verb("undo")
        self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([f"{BRIDGE} ilink 2 {HUB}"], {HUB}))

    async def test_while_it_is_still_dialing_its_way_back(self):
        self.drop(HUB, STATEWIDE)
        self.dial(BRIDGE, HUB, made=self.now, connecting=60)
        await self.verb("disconnect", node=BRIDGE)
        self.assertEqual((self.sent, self.linked(BRIDGE), self.out()), ([f"{BRIDGE} ilink 11 {HUB}"], {}, []))
        await self.watch()
        self.assertEqual(self.sent, [])

    async def test_a_round_that_comes_while_the_drop_is_sent_doesnt_bring_it_back_or_save_it_again(self):
        await self.watch()  # it has seen the bridge gone
        self.dial(BRIDGE, HUB)  # by hand, into the hub that is still linked out: the watcher would drop it, to return it
        rounds = []
        send = self.engine._run_command

        async def slow(command, local):
            if command == f"rpt cmd {BRIDGE} ilink 11 {HUB}" and not rounds:
                rounds.append(asyncio.create_task(self.engine.bridge_watch.tick(self.now)))
                for _ in range(100):  # turns enough for a whole round, if one may run now
                    await asyncio.sleep(0)
            return await send(command, local)

        self.engine._run_command = slow
        await self.verb("disconnect", node=BRIDGE)
        await asyncio.gather(*rounds)
        self.assertEqual((len(rounds), self.linked(BRIDGE), self.out()), (1, {}, []))

    async def test_a_drop_that_cant_be_forgotten_is_an_error_and_nothing_is_sent(self):
        def broken(*_args):
            raise sqlite3.OperationalError("database is locked")

        self.engine.scheduled_links.bridge_back = broken
        status, data = await self.call("/api/network/disconnect", node=BRIDGE, confirm=STAYS_OUT)
        self.assertEqual((status, data["error"]), (400, "it couldn't be saved that DMR Bridge is to stay out, so nothing was "
                                                        "sent: database is locked"))
        self.assertEqual((self.sent, self.out()), ([], [(HUB, HUB, STATEWIDE)]))

    async def test_only_someone_who_may_command_the_hub_it_was_to_go_back_to(self):
        self.auth.create_user("bo", "long-password", "operator", [BRIDGE, HUB])
        self.auth.create_user("cy", "long-password", "operator", [BRIDGE])
        status, data = await self.call("/api/network/disconnect", "cy", node=BRIDGE, confirm=STAYS_OUT)
        self.assertEqual((status, self.out()), (403, [(HUB, HUB, STATEWIDE)]), data)
        await self.verb("disconnect", "bo", node=BRIDGE)
        self.assertEqual(self.out(), [])


class WhoAndWhatTests(HttpCase):
    async def test_disconnect_needs_the_bridge_and_its_hub(self):
        for name, nodes in (("bo", [BRIDGE, HUB]), ("cy", [BRIDGE]), ("di", [HUB])):
            self.auth.create_user(name, "long-password", "operator", nodes)
        self.auth.create_user("vi", "long-password", "viewer")
        for name, refusal in (("cy", 403), ("di", 403), ("vi", 401)):
            with self.subTest(name):
                status, data = await self.call("/api/network/disconnect", name, node=BRIDGE, confirm=LEAVES)
                self.assertEqual((status, self.sent), (refusal, []), data)
        await self.verb("disconnect", "bo", node=BRIDGE)
        self.assertEqual(self.linked(BRIDGE), {})

    async def test_its_link_to_takes_our_hubs_only(self):
        for target, refusal in ((NET, (403, "not allowed on this node")), (CANYON, (400, f"{CANYON} is not one of the hubs")),
                                (BRIDGE, (400, f"{BRIDGE} is not one of the hubs"))):
            with self.subTest(target):
                status, data = await self.call("/api/network/add", node=target, target=BRIDGE, say_who_calls=True)
                self.assertEqual(((status, data["error"]), self.sent), (refusal, []))

    async def test_a_move_and_a_disconnect_are_logged_as_from_a_hub_and_on_a_repeater(self):
        await self.verb("add", node=EVENT_2, target=BRIDGE, say_who_calls=True)
        await self.verb("disconnect", node=BRIDGE)
        self.assertEqual(self.entries(), [("add to hub", BRIDGE, EVENT_2, "done"), ("disconnect repeater", BRIDGE, "", "done")])


class WithoutAWatcherTests(VerbCase):
    """No store for its drops, so nothing would bring it back: Disconnect still takes the bridge out."""

    nodes = [*network(), bridge()]

    async def test_disconnect(self):
        self.links.links.append(DemoLink(BRIDGE, HUB))
        status, data = await self.post("disconnect", node=BRIDGE, confirm=True)
        self.assertEqual((status, data["ok"], self.linked(BRIDGE)), (200, True, {}), data)


class WithoutABridgeTests(Http, RunnerCase):
    """A site without a bridge: Disconnect is for its repeaters, as before."""

    async def test_disconnect_takes_repeaters_only(self):
        for node in (HUB, EVENT_1):
            with self.subTest(node):
                status, data = await self.call("/api/network/disconnect", node=node)
                self.assertEqual((status, data, self.sent), (400, {"error": f"{node} is not one of the repeaters"}, []))
        status, data = await self.call("/api/network/disconnect", node=CANYON)
        self.assertEqual(data, {"ok": False, "confirm": "Disconnect Canyon Point? It will be in no hub."})


class WithoutRolesTests(Http, RunnerCase):
    """A site whose only role is a bridge has no hub network: no Disconnect, as before."""

    def site_nodes(self):
        return [bridge(), NodeConfig(node="1998", host="demo", port=0, user="demo", password="")]

    async def test_disconnect_is_not_there(self):
        status, _data = await self.call("/api/network/disconnect", node=BRIDGE)
        self.assertEqual((status, self.sent), (404, []))


if __name__ == "__main__":
    unittest.main()
