"""Disconnect all on a bridge's hub (#324), in Advanced controls and on the schedule.

"All" means all: its ``ilink 6`` cuts the bridge too, and no drop is saved, so the bridge watch doesn't bring it back.
Disconnect first does (test_bridge_dial_first.py), as does a Disconnect all that finds the bridge out already.
"""

import unittest

from test_bridge_dial_first import HttpCase
from test_bridge_watch import BRIDGE
from test_scheduled_links import HUB, STATEWIDE, SUNDAY

from asl_rm.schedule import Job


class DisconnectAllTests(HttpCase):
    async def by_hand(self):
        await self.command(node=HUB, action="disconnect_all")

    async def scheduled(self):
        self.sent.clear()
        job = self.engine.schedule.add(Job(node=HUB, action="disconnect_all", at="20:00", days=[SUNDAY], owner="ada"))
        result = await self.engine.run_scheduled(job)
        self.assertFalse(result.startswith(("failed", "skipped")), result)

    async def test_a_bridge_in_the_hub_goes_too_and_isnt_brought_back(self):
        for disconnect_all in (self.by_hand, self.scheduled):
            with self.subTest(disconnect_all.__name__):
                self.dial(BRIDGE, HUB)  # someone has linked it again
                await disconnect_all()
                self.assertEqual((self.sent, self.linked(BRIDGE), self.out()), ([f"{HUB} ilink 6"], {}, []))
                for clock in ("19:00:10", "19:01", "19:30"):
                    await self.watch(clock)
                    self.assertEqual((self.sent, self.linked(BRIDGE)), ([], {}))
                # Nor when a later outside link, which would have taken it out, ends.
                self.dial(HUB, STATEWIDE)
                await self.watch()
                self.drop(HUB, STATEWIDE)
                await self.watch()
                self.assertEqual((self.sent, self.linked(BRIDGE), self.out()), ([], {}, []))

    async def test_a_bridge_already_out_for_an_outside_link_comes_back_when_it_ends_that_link(self):
        for disconnect_all in (self.by_hand, self.scheduled):
            with self.subTest(disconnect_all.__name__):
                self.dial(HUB, STATEWIDE)
                await self.watch()
                self.assertEqual((self.linked(BRIDGE), self.out()), ({}, [(HUB, HUB, STATEWIDE)]))
                await disconnect_all()
                self.assertEqual(self.sent, [f"{HUB} ilink 6"])
                await self.watch()
                self.assertEqual((self.sent, self.linked(BRIDGE)),
                                 ([f"{BRIDGE} ilink 13 {HUB}"], {HUB: ("OUT", "Transceive", True)}))
                await self.watch()  # sees it back
                self.assertEqual((self.sent, self.out()), ([], []))


if __name__ == "__main__":
    unittest.main()
