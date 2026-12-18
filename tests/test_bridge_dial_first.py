"""Bridges (spec #222, arakasi1/sm-elite#229): the dashboard drops the bridge before it dials out (ADR 0007).

Link to, Add and Advanced controls over HTTP, and a scheduled link's start, against the demo engine on the test's
clock with the bridge 1988 dialed into the hub. Unlike #224's tests, these pin the order of the commands sent: the
bridge's drop goes before the outside dial.
"""

import asyncio
import unittest

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from test_bridge_watch import BRIDGE, NET, BridgeCase
from test_scheduled_links import (
    CANYON, EVENT_1, EVENT_2, EVENT_GUEST, HUB, PARTNER_HUB, STATEWIDE, SUNDAY, RunnerCase,
)

from smelite.config import CommandTemplate, NodeConfig
from smelite.schedule import Job
from smelite.server import VERB_ROUTES, command, guard


class Http:
    """The verb routes and /api/command around the engine, as the page calls them."""

    async def call(self, path, user="ada", **body):
        if not hasattr(self, "client"):
            app = web.Application(middlewares=[guard])
            app["engine"] = self.engine
            for route, handler in VERB_ROUTES.items():
                app.router.add_post(route, handler)
            app.router.add_post("/api/command", command)
            self.client = TestClient(TestServer(app))
            await self.client.start_server()
            self.addAsyncCleanup(self.client.close)
        token = self.auth.create_session(self.auth.get_user(user))
        response = await self.client.post(path, json=body, headers={"Cookie": f"smelite={token}"})
        return response.status, await response.json()

    async def verb(self, verb, user="ada", **body):
        """A verb, its question answered yes as the page does."""
        self.sent.clear()
        status, data = await self.call(f"/api/network/{verb}", user, **body)
        if "confirm" in data:
            status, data = await self.call(f"/api/network/{verb}", user, confirm=data["confirm"], **body)
        self.assertEqual(status, 200, data)
        return data

    async def command(self, user="ada", **body):
        self.sent.clear()
        status, data = await self.call("/api/command", user, **body)
        self.assertEqual(status, 200, data)
        return data


class HttpCase(Http, BridgeCase):
    pass


class DropFirstTests(HttpCase):
    async def test_link_to_an_outside_node_drops_the_bridge_before_it_dials(self):
        data = await self.verb("link", "op", node=HUB, target=STATEWIDE)
        self.assertTrue(data["ok"], data)
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{HUB} ilink 13 {STATEWIDE}"])
        self.assertEqual((set(self.linked(HUB)) & {BRIDGE, STATEWIDE}, self.linked(BRIDGE)), ({STATEWIDE}, {}))
        self.assertEqual(self.out(), [(HUB, HUB, STATEWIDE)])

    async def test_the_watcher_then_neither_drops_nor_logs_it_again_and_brings_it_back_once(self):
        await self.verb("link", node=HUB, target=STATEWIDE)
        await self.watch()
        await self.watch()
        self.assertEqual(self.sent, [])
        self.drop(HUB, STATEWIDE)
        await self.watch()
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 13 {HUB}"])
        await self.watch()
        self.assertEqual([entry for entry in self.entries() if entry[0].startswith("bridge")],
                         [("bridge leave", BRIDGE, HUB, "done"), ("bridge return", BRIDGE, HUB, "done")])
        self.assertEqual(self.details()[0], f"while Hub is linked to {STATEWIDE}")

    async def test_adding_a_hub_to_one_that_is_linked_out_drops_the_bridge_before_the_join(self):
        await self.verb("add", "op", node=EVENT_1, target=HUB)  # Hub joins Event 1, which is on its guest's net
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{HUB} ilink 13 {EVENT_1}"])
        self.assertEqual(self.out(), [(HUB, EVENT_1, EVENT_GUEST)])
        await self.watch()
        self.assertEqual(self.sent, [])

    async def test_adding_a_hub_that_is_linked_out_drops_the_bridge_until_the_join_replaces_that_link(self):
        await self.verb("add", "op", node=HUB, target=EVENT_1)  # Event 1 joins Hub, leaving its guest's net
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{EVENT_1} ilink 13 {HUB}", f"{EVENT_1} ilink 11 {EVENT_GUEST}"])
        await self.watch()
        self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([f"{BRIDGE} ilink 13 {HUB}"], {HUB}))

    async def test_a_scheduled_link_to_an_outside_node_drops_the_bridge_before_it_dials(self):
        self.schedule(HUB, STATEWIDE)
        await self.tick("19:45")
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{HUB} ilink 13 {STATEWIDE}"])
        await self.watch()
        self.assertEqual((self.sent, self.out()), ([], [(HUB, HUB, STATEWIDE)]))
        self.assertEqual([entry[0] for entry in self.entries()], ["bridge leave", "scheduled link start"])

    async def test_advanced_controls_drop_the_bridge_before_a_link_from_the_hub(self):
        for action, permanent, code in (("connect", True, 13), ("monitor", False, 2), ("local_monitor", False, 8)):
            with self.subTest(action=action):
                await self.command(node=HUB, action=action, target=STATEWIDE, permanent=permanent)
                self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{HUB} ilink {code} {STATEWIDE}"])
                await self.watch()
                self.assertEqual((self.sent, self.linked(BRIDGE)), ([], {}))
                self.drop(HUB, STATEWIDE)
                await self.watch()
                self.assertEqual(set(self.linked(BRIDGE)), {HUB})

    async def test_an_operator_s_plain_connect_does_too(self):
        await self.command("op", node=HUB, action="connect", target=STATEWIDE)
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{HUB} ilink 3 {STATEWIDE}"])

    async def test_a_link_from_a_hub_joined_to_its_hub_drops_it_first(self):
        self.dial(EVENT_2, HUB)
        await self.command(node=EVENT_2, action="connect", target=NET)
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{EVENT_2} ilink 3 {NET}"])
        self.assertEqual(self.out(), [(HUB, EVENT_2, NET)])


class ScheduleTests(HttpCase):
    """The Schedule page's jobs dial through the same gate as Advanced controls (CODING_STANDARDS.md, Gate parity)."""

    def job(self, action, **fields):
        return self.engine.schedule.add(Job(node=HUB, action=action, at="20:00", days=[SUNDAY], owner="ada", **fields))

    async def ran(self, job):
        self.sent.clear()
        result = await self.engine.run_scheduled(job)
        self.assertFalse(result.startswith("failed"), result)

    async def test_a_scheduled_connect_drops_the_bridge_before_it_dials(self):
        await self.ran(self.job("connect", target=STATEWIDE, permanent=True))
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{HUB} ilink 13 {STATEWIDE}"])
        await self.watch()
        self.assertEqual((self.sent, self.out()), ([], [(HUB, HUB, STATEWIDE)]))
        self.assertEqual([entry[0] for entry in self.entries()], ["bridge leave", "scheduled connect"])

    async def test_a_scheduled_commands_ini_command_that_connects_does_too(self):
        template = "rpt cmd @ ilink 3 %"
        self.engine.settings.commands = [CommandTemplate(template, "Connect")]
        await self.ran(self.job("command", template=template, target=STATEWIDE))
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{HUB} ilink 3 {STATEWIDE}"])
        await self.watch()
        self.assertEqual((self.sent, self.out()), ([], [(HUB, HUB, STATEWIDE)]))
        self.assertEqual([entry[0] for entry in self.entries()], ["bridge leave", "scheduled command"])


class DisconnectFirstTests(HttpCase):
    """Advanced controls' Disconnect first sends ilink 6 on the hub, which would cut its bridge too."""

    async def connect(self, target):
        self.engine.hub.snapshots[HUB] = {"conns": [{"node": BRIDGE}]}
        await self.command(node=HUB, action="connect", target=target, disconnect_first=True)

    async def test_to_one_of_our_hubs_the_bridge_leaves_first_and_comes_back(self):
        await self.connect(EVENT_2)
        # Back as soon as the hub's links are gone, since a join to our own hub doesn't keep it out.
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{HUB} ilink 6", f"{BRIDGE} ilink 13 {HUB}",
                                     f"{HUB} ilink 3 {EVENT_2}"])
        await self.watch()
        self.assertEqual((self.sent, set(self.linked(BRIDGE)), self.out()), ([], {HUB}, []))
        self.assertEqual(self.details()[0], "before Hub drops all its links")
        self.assertEqual(self.details()[2], "Hub no longer links out; it left before Hub dropped all its links")

    async def test_to_an_outside_node_it_stays_out_until_that_link_ends(self):
        await self.connect(STATEWIDE)
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{HUB} ilink 6", f"{HUB} ilink 3 {STATEWIDE}"])
        await self.watch()
        self.assertEqual((self.sent, self.linked(BRIDGE), self.out()), ([], {}, [(HUB, HUB, STATEWIDE)]))
        self.drop(HUB, STATEWIDE)
        await self.watch()
        self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([f"{BRIDGE} ilink 13 {HUB}"], {HUB}))

    async def test_refused_the_bridge_comes_back(self):
        self.on_send = lambda command, local: "Error: busy" if command.endswith(" ilink 6") else None
        await self.connect(STATEWIDE)
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{HUB} ilink 6", f"{BRIDGE} ilink 13 {HUB}"])
        self.assertEqual(set(self.linked(BRIDGE)), {HUB})


class HoldTests(HttpCase):
    """Between the drop and the outside link showing, the watcher doesn't bring the bridge back."""

    async def test_the_watcher_waits_for_a_link_to_that_is_still_being_dialed(self):
        self.engine.verbs.confirm_seconds = 30
        self.on_send = lambda command, local: "OK" if command.endswith(f"ilink 13 {STATEWIDE}") else None  # not up yet
        going = asyncio.create_task(self.verb("link", node=HUB, target=STATEWIDE))
        while f"{HUB} ilink 13 {STATEWIDE}" not in self.sent:
            await asyncio.sleep(0.01)
        await self.engine.bridge_watch.tick(self.now)
        self.assertEqual(self.linked(BRIDGE), {})
        self.dial(HUB, STATEWIDE)
        self.assertTrue((await going)["ok"])
        await self.watch()
        self.assertEqual((self.sent, self.linked(BRIDGE)), ([], {}))

    async def test_a_command_accepted_holds_it_out_until_its_link_shows_or_long_after(self):
        self.on_send = lambda command, local: "OK" if command.endswith(f"ilink 3 {STATEWIDE}") else None  # not up yet
        await self.command(node=HUB, action="connect", target=STATEWIDE)
        await self.watch()
        self.assertEqual((self.sent, self.linked(BRIDGE)), ([], {}))
        await self.watch("19:01")  # it never showed
        self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([f"{BRIDGE} ilink 13 {HUB}"], {HUB}))


class FailedDialTests(HttpCase):
    """A link that isn't made brings the bridge back right away, not on the watcher's next round."""

    async def test_a_link_to_refused(self):
        self.on_send = lambda command, local: "Error: no route" if command.endswith(f"ilink 13 {STATEWIDE}") else None
        data = await self.verb("link", node=HUB, target=STATEWIDE)
        self.assertFalse(data["ok"])
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{HUB} ilink 13 {STATEWIDE}", f"{BRIDGE} ilink 13 {HUB}"])
        self.assertEqual(self.linked(BRIDGE), {HUB: ("OUT", "Transceive", True)})
        await self.watch()
        self.assertEqual((self.sent, self.out()), ([], []))

    async def test_a_link_to_refused_before_the_bridge_has_left(self):
        # Asterisk takes a moment to drop a link, and refuses one at once: the bridge is still in when the dial fails.
        self.on_send = lambda command, local: ("OK" if local == BRIDGE and " ilink 11 " in command else
                                               "Error: no route" if command.endswith(f"ilink 13 {STATEWIDE}") else None)
        await self.verb("link", node=HUB, target=STATEWIDE)
        self.on_send = None
        self.drop(BRIDGE, HUB)  # now it has left
        await self.watch()
        self.assertEqual((self.sent, set(self.linked(BRIDGE))), ([f"{BRIDGE} ilink 13 {HUB}"], {HUB}))

    async def test_a_link_to_that_never_comes_up(self):
        self.on_send = lambda command, local: "OK" if command.endswith(f"ilink 13 {STATEWIDE}") else None
        data = await self.verb("link", node=HUB, target=STATEWIDE)
        self.assertFalse(data["ok"])
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{HUB} ilink 13 {STATEWIDE}",
                                     f"{HUB} ilink 11 {STATEWIDE}", f"{BRIDGE} ilink 13 {HUB}"])
        self.assertEqual(set(self.linked(BRIDGE)), {HUB})

    async def test_a_command_refused(self):
        self.on_send = lambda command, local: "Error: no route" if command.endswith(f"ilink 3 {STATEWIDE}") else None
        await self.command(node=HUB, action="connect", target=STATEWIDE)
        self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{HUB} ilink 3 {STATEWIDE}",
                                     f"{BRIDGE} ilink 13 {HUB}"])
        self.assertEqual(set(self.linked(BRIDGE)), {HUB})


class LeftInTests(HttpCase):
    """Links to our own hubs and repeaters don't drop it: the commands are what they were before bridges."""

    async def test_link_to_and_add_of_our_own_nodes(self):
        await self.verb("link", node=HUB, target=EVENT_2)
        self.assertEqual(self.sent, [f"{HUB} ilink 13 {EVENT_2}"])
        self.drop(CANYON, HUB)
        await self.verb("add", node=HUB, target=CANYON)
        self.assertEqual(self.sent, [f"{HUB} ilink 13 {CANYON}"])
        await self.command(node=HUB, action="connect", target=PARTNER_HUB, permanent=True)
        self.assertEqual(self.sent, [f"{HUB} ilink 13 {PARTNER_HUB}"])
        self.assertEqual(set(self.linked(BRIDGE)), {HUB})

    async def test_a_link_from_a_hub_not_joined_to_its_hub(self):
        await self.command(node=EVENT_2, action="connect", target=NET)
        self.assertEqual(self.sent, [f"{EVENT_2} ilink 3 {NET}"])
        self.assertEqual(set(self.linked(BRIDGE)), {HUB})


class WithoutABridgeTests(Http, RunnerCase):
    """A site with roles and no bridge sends what it sent before: the same commands, in the same order."""

    async def test_link_to_add_advanced_controls_and_a_scheduled_start(self):
        self.assertIsNone(self.engine.bridge_watch)
        await self.verb("link", node=HUB, target=STATEWIDE)
        self.assertEqual(self.sent, [f"{HUB} ilink 13 {STATEWIDE}"])
        await self.verb("add", node=EVENT_1, target=HUB)
        self.assertEqual(self.sent, [f"{HUB} ilink 13 {EVENT_1}", f"{HUB} ilink 11 {STATEWIDE}"])
        await self.command(node=EVENT_2, action="connect", target=NET)
        self.assertEqual(self.sent, [f"{EVENT_2} ilink 3 {NET}"])
        self.schedule(EVENT_2, STATEWIDE)
        await self.tick("19:45")
        self.assertEqual(self.sent, [f"{EVENT_2} ilink 13 {STATEWIDE}", f"{EVENT_2} ilink 11 {NET}"])


class WithoutRolesTests(Http, RunnerCase):
    def site_nodes(self):
        return [NodeConfig(node="1998", host="demo", port=0, user="demo", password="")]

    async def test_advanced_controls_send_what_they_did(self):
        self.assertIsNone(self.engine.bridge_watch)
        await self.command(node="1998", action="connect", target="2000", permanent=True)
        self.assertEqual(self.sent, ["1998 ilink 13 2000"])


class OtherCommandTests(HttpCase):
    async def test_commands_that_dial_nothing_leave_the_bridge_in(self):
        for action, target in (("disconnect", STATEWIDE), ("dtmf", None)):
            with self.subTest(action=action):
                await self.command(node=HUB, action=action, target=target, digits="*3" + STATEWIDE)
                self.assertNotIn(f"{BRIDGE} ilink 11 {HUB}", self.sent)
        self.assertEqual(set(self.linked(BRIDGE)), {HUB})


if __name__ == "__main__":
    unittest.main()
