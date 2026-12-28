"""Bridges (spec #222, #230): why a bridge is out, on its card, and the hub's ⚠ when it should be back.

The bridge watcher's harness (tests/test_bridge_watch.py): the demo engine on the test's clock, ``watch()`` one round of
the watcher. A page on the engine's socket hub keeps the ``network`` messages it is sent.
"""

import tempfile
import unittest
from pathlib import Path

from live_page import ANYONE
from test_bridge_watch import BRIDGE, BridgeCase
from test_scheduled_links import EVENT_1, EVENT_2, EVENT_GUEST, HUB, STATEWIDE, RunnerCase

from asl_rm import limited_view, socket_messages
from asl_rm.astdb import NodeDirectory
from asl_rm.auth import AuthStore
from asl_rm.config import NodeConfig, Settings
from asl_rm.monitor import Engine
from asl_rm.schedule import ScheduleStore
from asl_rm.scheduled_links import ScheduledLinkStore


class Page:
    """A page on the live connection: the messages it was sent."""

    def __init__(self):
        self.messages = []

    async def send_json(self, payload):
        self.messages.append(payload)


class OutCase(BridgeCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.page = Page()
        self.engine.hub.add(self.page, request=ANYONE)

    def told(self):
        """What the last network message said of the bridge's being out, None for nothing."""
        networks = [message["data"] for message in self.page.messages if message["type"] == "network"]
        return networks[-1]["bridges"][BRIDGE].get("out") if networks else None

    def warned(self, user="op"):
        """The hub's ⚠ as this user's page gets it (the operator may control the hub): its reason, None for none."""
        flag = limited_view.flags_for(self.engine, self.auth.get_user(user)).get(HUB)
        return flag and (flag["kind"], flag["reason"])

    async def out_and_back_unanswered(self):
        """The hub links out and back; the bridge's return is refused from then on."""
        self.dial(HUB, STATEWIDE)
        await self.watch("19:00")
        await self.watch("19:00:02")
        self.on_send = lambda command, local: "Error: no route" if local == BRIDGE else None
        self.drop(HUB, STATEWIDE)
        await self.watch("19:01")  # the return is sent, and refused


class CardReasonTests(OutCase):
    async def test_while_the_hub_holds_it_out_every_page_is_told_why_until_it_is_back(self):
        await self.watch()
        self.assertIsNone(self.told())
        self.dial(HUB, STATEWIDE)
        await self.watch()  # the drop is sent
        await self.watch()  # and shows
        self.assertEqual(self.told(), {"hub": HUB, "source": HUB, "remote": STATEWIDE})
        self.drop(HUB, STATEWIDE)
        await self.watch()  # the return is sent
        self.assertEqual(self.told(), {"hub": HUB})  # on its way back
        await self.watch()
        self.assertIsNone(self.told())

    async def test_a_hub_joined_to_its_hub_is_named_as_the_one_linked_out(self):
        self.dial(EVENT_1, HUB)  # Event 1 is on its guest's net
        await self.watch()
        await self.watch()
        self.assertEqual(self.told(), {"hub": HUB, "source": EVENT_1, "remote": EVENT_GUEST})

    async def test_the_round_that_drops_it_already_says_it_is_out(self):
        # The map's next poll can show the bridge gone before the watcher's next round: it is told out at once, or the
        # map has it in no hub for that while (Fork fix, #242).
        await self.watch()
        self.dial(HUB, STATEWIDE)
        await self.watch()  # the drop is sent
        self.assertEqual(self.told(), {"hub": HUB, "source": HUB, "remote": STATEWIDE})

    async def test_a_drop_the_bridge_refused_says_nothing(self):
        self.on_send = lambda command, local: "Error: try later" if local == BRIDGE else None
        self.dial(HUB, STATEWIDE)
        await self.watch()
        self.assertIsNone(self.told())

    async def test_a_drop_taken_that_never_shows_is_told_for_one_round_only(self):
        self.on_send = lambda command, local: "OK" if local == BRIDGE else None  # taken, but the bridge stays in
        self.dial(HUB, STATEWIDE)
        await self.watch()
        await self.watch("19:00:02")
        self.assertIsNone(self.told())

    async def test_a_restart_while_it_is_out_tells_the_pages_at_once_and_after(self):
        # Until the first round the network message would have it in no hub, so the map put it below (#242).
        self.dial(HUB, STATEWIDE)
        await self.watch()
        await self.restart()
        told = {"hub": HUB, "source": HUB, "remote": STATEWIDE}
        self.assertEqual(self.engine.network.payload()["bridges"][BRIDGE].get("out"), told)
        await self.watch()
        self.assertEqual(self.engine.network.payload()["bridges"][BRIDGE].get("out"), told)


class OverdueTests(OutCase):
    async def test_a_refused_return_warns_on_the_hub_at_once_until_the_bridge_is_back(self):
        await self.out_and_back_unanswered()
        self.assertEqual(self.told(), {"hub": HUB})
        self.assertEqual(self.warned(), ("bridge", f"DMR Bridge should be back in Hub but isn't; it left while Hub was "
                                                  f"linked to {STATEWIDE}. Dialing it back failed: no route"))
        self.assertEqual(self.warned("ada")[0], "bridge")  # admins too
        self.on_send = None
        await self.watch("19:01:30")  # sent again, and it takes
        self.assertEqual(self.warned(), ("bridge", f"DMR Bridge should be back in Hub but isn't; it left while Hub was "
                                                  f"linked to {STATEWIDE}"))
        await self.watch("19:01:32")
        self.assertEqual((self.warned(), self.told()), (None, None))

    async def test_a_return_stuck_connecting_warns_once_it_has_had_its_minute(self):
        self.dial(HUB, STATEWIDE)
        await self.watch("19:00")
        await self.watch("19:00:02")
        self.links.connect_seconds = 600
        self.drop(HUB, STATEWIDE)
        await self.watch("19:01")
        await self.watch("19:01:58")
        self.assertIsNone(self.warned())
        await self.watch("19:02")
        self.assertEqual(self.warned()[0], "bridge")
        self.assertIn("but isn't; it left while Hub was linked", self.warned()[1])

    async def test_the_hub_linking_out_again_or_the_bridge_moved_elsewhere_takes_the_warning_away(self):
        await self.out_and_back_unanswered()
        await self.watch("19:02")
        self.assertIsNotNone(self.warned())
        self.dial(HUB, STATEWIDE)
        await self.watch("19:03")
        self.assertEqual((self.warned(), self.told()), (None, {"hub": HUB, "source": HUB, "remote": STATEWIDE}))
        self.drop(HUB, STATEWIDE)
        await self.watch("19:04")
        await self.watch("19:05")
        self.assertIsNotNone(self.warned())
        self.dial(BRIDGE, EVENT_2)  # an admin, by hand
        await self.watch("19:05:02")
        self.assertEqual((self.warned(), self.told()), (None, None))

    async def test_a_hub_that_cant_be_read_keeps_things_as_they_were(self):
        self.dial(HUB, STATEWIDE)
        await self.watch("19:00")
        await self.watch("19:00:02")
        self.on_send = lambda command, local: "OK" if local == BRIDGE else None  # the return is taken, but never shows
        self.drop(HUB, STATEWIDE)
        await self.watch("19:01")
        self.silence(HUB)
        await self.watch("19:03")
        self.assertEqual((self.warned(), self.told()), (None, {"hub": HUB}))
        self.silence()
        await self.watch("19:03:02")
        self.assertIsNotNone(self.warned())

    async def test_pages_are_sent_it_only_as_it_changes(self):
        sent = []

        async def cut_again(message):
            if message is socket_messages.SCHEDULE_FLAGS:
                sent.append(dict(self.engine.bridge_watch.overdue))

        self.engine.hub.cut_again = cut_again
        await self.out_and_back_unanswered()
        await self.watch("19:01:02")
        await self.watch("19:01:04")
        self.on_send = None
        await self.watch("19:01:30")
        await self.watch("19:01:32")
        # Once when it came, and again as the return was taken (no "failed" now) and when it went.
        self.assertEqual([("failed" in overdue[HUB]["reason"]) if overdue else None for overdue in sent], [True, False, None])


class DialingTests(OutCase):
    """A link the dashboard is still dialing (#229) keeps the bridge out for it: no wait starts."""

    async def test_while_a_dial_is_held_the_card_names_it_and_the_wait_starts_only_once_the_hold_runs_out(self):
        await self.engine.bridge_watch.dialing([(HUB, STATEWIDE)])  # its link never shows
        await self.watch("19:00:02")
        self.assertEqual(self.told(), {"hub": HUB, "source": HUB, "remote": STATEWIDE})
        self.on_send = lambda command, local: "OK" if local == BRIDGE else None  # taken, but its link never shows
        await self.watch("19:00:29")
        self.assertEqual(self.told(), {"hub": HUB, "source": HUB, "remote": STATEWIDE})
        await self.watch("19:00:30")  # the hold ran out: the return is sent
        self.assertEqual(self.told(), {"hub": HUB})
        await self.watch("19:01:29")
        self.assertIsNone(self.warned())
        await self.watch("19:01:30")
        self.assertEqual(self.warned()[0], "bridge")


    async def test_a_drop_that_never_showed_for_a_dial_that_failed_leaves_nothing_to_say(self):
        # The bridge's node accepts the drop but stays in, and the dial isn't made: the bridge never left.
        self.on_send = lambda command, local: "OK" if local == BRIDGE and command.endswith(f"ilink 11 {HUB}") else None
        await self.engine.bridge_watch.dialing([(HUB, STATEWIDE)])
        await self.engine.bridge_watch.not_dialed([(HUB, STATEWIDE)])
        for clock in ("19:00:02", "19:00:40", "19:01:10"):
            await self.watch(clock)
            self.assertEqual((self.told(), self.warned()), (None, None), clock)


class NoBridgeTests(RunnerCase):
    """The hub demo's site without its bridge: no reason in the network message, and the hubs' flags as before."""

    async def test_the_network_message_and_the_flags_are_as_before(self):
        await self.engine.flag_failure(HUB, "Sunday Net: failed", 1.0, kind="link")
        self.dial(HUB, STATEWIDE)
        await self.engine._poll_group([HUB], {HUB})
        self.assertNotIn("bridges", self.engine.network.payload())
        self.assertEqual(limited_view.flags_for(self.engine, self.auth.get_user("op")),
                         {HUB: {"at": 1.0, "reason": "Sunday Net: failed", "kind": "link"}})



class NoRolesTests(unittest.IsolatedAsyncioTestCase):
    """A site with no role keys: no watcher, no reason in any network message, and no ⚠ beyond its stored flags."""

    async def test_nothing_changes(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data = Path(tmp.name)
        settings = Settings(demo=True, data_dir=data)
        settings.nodes = [NodeConfig(node="1998", host="demo", port=0, user="demo", password="")]
        auth = AuthStore(data / "asl-rm.db")
        self.addCleanup(auth.close)
        auth.create_user("ada", "long-password", "admin")
        engine = Engine(settings, auth, NodeDirectory(data / "a.txt", data / "b.txt", "", 15),
                        schedule=ScheduleStore(data / "schedule.db"), scheduled_links=ScheduledLinkStore(data / "links.db"))
        self.addAsyncCleanup(engine.close)
        await engine._poll_group(["1998"], {"1998"})
        self.assertIsNone(engine.bridge_watch)
        self.assertIsNone(engine.hub.network)
        self.assertEqual(limited_view.flags_for(engine, auth.get_user("ada")), {})


if __name__ == "__main__":
    unittest.main()
