"""When a running scheduled link ends, and why it doesn't yet (fork feature, arakasi1/sm-elite#172), as the page is told.

On the engine, clock and demo network of test_scheduled_link_end.py: the link runs Sunday 19:45 to 21:00, and the hub's
pause, local wait and limit are the defaults, 2, 10 and 60 minutes.
"""

import asyncio
import unittest
from datetime import datetime
from functools import partial
from unittest import mock

from test_scheduled_link_end import EndCase
from test_scheduled_links import CANYON, EVENT_1, EVENT_2, EVENT_GUEST, HUB, MESA, OUTSIDE, PARTNER_HUB, SUNDAY, SiteCase, at

from smelite.config import Settings
from smelite.schedule import Job


def zone():
    return datetime.fromtimestamp(at("21:00")).astimezone().tzname()


class LinkEndCase(EndCase, SiteCase):
    async def open(self, user="vic"):
        """A page of someone who is logged in, with everything it gets as it opens read."""
        socket = await self.client.ws_connect("/ws", headers=self.cookie(user))
        self.addAsyncCleanup(socket.close)
        await socket.send_json({"action": "subscribe", "nodes": [EVENT_1]})
        return socket, await self.so_far(socket)

    async def so_far(self, socket):
        """The ``link_ends`` messages up to now, with whatever the engine is still sending."""
        await asyncio.gather(*self.engine._link_ticks)
        await socket.send_json({"action": "ping"})
        found = []
        while (message := await socket.receive_json(timeout=5))["type"] != "pong":
            if message["type"] == "link_ends":
                found.append(message)
        return found

    async def run_now(self, node=CANYON, target=EVENT_1):
        """What a page that opens now is told of the one run."""
        [message] = (await self.open())[1]
        return message["data"][node][target]


class PhaseTests(LinkEndCase):
    async def test_before_the_end_time_it_has_the_end_and_the_latest_one(self):
        await self.begin(CANYON, EVENT_1)
        told = await self.run_now()
        self.assertEqual((told["phase"], told["ends"], told["latest"]), ("linked", at("21:00"), at("22:00")))
        self.assertEqual((told["ends_label"], told["latest_label"]), (f"21:00 {zone()}", "22:00"))

    async def test_links_between_our_own_nodes_have_one_under_the_one_that_was_linked(self):
        for node, target in ((PARTNER_HUB, EVENT_2), (HUB, EVENT_2)):
            self.schedule(node, target)
        await self.begin(CANYON, EVENT_1)
        [message] = (await self.open())[1]
        self.assertEqual({node: {far: end["ends"] for far, end in ends.items()} for node, ends in message["data"].items()},
                         {CANYON: {EVENT_1: at("21:00")}, PARTNER_HUB: {EVENT_2: at("21:00")}, HUB: {EVENT_2: at("21:00")}})

    async def test_an_open_page_is_told_of_each_phase_as_it_comes_and_that_it_is_over(self):
        await self.begin(CANYON, EVENT_1)
        self.talks("20:50", "21:40", EVENT_1, EVENT_GUEST)
        self.talks("20:50", "21:14", CANYON)  # its own users, to 21:13:55
        socket, _ = await self.open()
        for clock, phase in (("20:59:50", None), ("21:00", "waiting"), ("21:09:50", None), ("21:10", "waiting locally"),
                             ("21:15:50", None)):
            await self.until(clock)
            self.assertEqual([message["data"][CANYON][EVENT_1]["phase"] for message in await self.so_far(socket)],
                             [phase] if phase else [], clock)
        await self.until("21:16")
        self.assertEqual([message["data"] and message["data"][CANYON][EVENT_1]["phase"]
                          for message in await self.so_far(socket)], ["leaving", {}])

    async def test_an_end_that_is_refused_is_still_leaving(self):
        await self.begin(CANYON, EVENT_1)
        self.on_send = lambda command, local: "Error: try later"
        await self.until("21:00:20")
        self.assertEqual((await self.run_now())["phase"], "leaving")

    async def test_a_link_that_was_there_before_has_no_end(self):
        self.schedule(CANYON, HUB)
        await self.tick("19:45")
        self.assertEqual([message["data"] for message in (await self.open())[1]], [{}])


class LatestEndTests(LinkEndCase):
    """The limit after the end time, or a minute before something else starts on the same nodes."""

    async def latest(self, node=CANYON, target=EVENT_1):
        told = await self.run_now(node, target)
        return told["latest_label"], told["latest"]

    async def goes_whatever_is_on_the_air_at(self, clock):
        """Its users never stop talking, and it goes when the page said it would at the latest."""
        self.talks("20:50", "22:30", CANYON)
        for before in ("20:50", "21:00:30"):
            await self.until(before)
            self.assertEqual(await self.latest(), (clock, at(clock)), before)
        await self.ends_at(CANYON, EVENT_1, clock)

    async def test_with_nothing_else_it_is_the_limit(self):
        await self.begin(CANYON, EVENT_1)
        await self.goes_whatever_is_on_the_air_at("22:00")

    async def test_another_scheduled_link_on_the_hub_brings_it_forward(self):
        self.schedule(MESA, EVENT_1, "21:31", "22:00", name="Late Net")
        await self.begin(CANYON, EVENT_1)
        await self.goes_whatever_is_on_the_air_at("21:30")

    async def test_so_does_a_scheduled_action_that_changes_links(self):
        self.engine.schedule.add(Job(node=CANYON, action="disconnect", at="21:08", days=[SUNDAY], owner="ada", target=HUB))
        await self.begin(CANYON, EVENT_1)
        await self.goes_whatever_is_on_the_air_at("21:07")

    async def test_one_that_starts_as_this_one_ends_leaves_no_time_to_wait(self):
        self.schedule(CANYON, EVENT_2, "21:00", "22:00", name="Second")
        await self.begin(CANYON, EVENT_1)
        told = await self.run_now()
        self.assertEqual((told["latest"], told["rule"]), (at("21:00"), f"Ends at 21:00 {zone()} whatever is on the air."))

    async def test_one_that_starts_while_this_one_runs_does_not_count(self):
        for start in ("20:55", "20:59"):
            self.schedule(MESA, EVENT_1, start, "22:00", name=start)
        await self.begin(CANYON, EVENT_1)
        self.assertEqual(await self.latest(), ("22:00", at("22:00")))

    async def test_an_open_page_learns_of_one_that_is_added_changed_and_removed(self):
        await self.begin(CANYON, EVENT_1)
        self.talks("20:50", "21:30", CANYON)
        await self.until("21:02")
        socket, _ = await self.open()
        late = {"name": "Late Net", "node": MESA}
        for method, path, body, expected in (("POST", "", {"start": "21:31", "end": "22:00"}, "21:30"),
                                             ("PUT", "/2", {"start": "21:21", "end": "22:00"}, "21:20"),
                                             ("POST", "/2", {"enabled": False}, "22:00"),
                                             ("POST", "/2", {"enabled": True}, "21:20"),
                                             ("DELETE", "/2", {}, "22:00")):
            with self.subTest(method, **body):
                status, data = await self.call(method, path, **({**self.NET, **late, **body} if "start" in body else body))
                self.assertEqual(status, 200, data)
                self.engine.tick_scheduled_links()
                self.assertEqual([message["data"][CANYON][EVENT_1]["latest_label"] for message in await self.so_far(socket)],
                                 [expected])


class MessageTests(LinkEndCase):
    async def test_it_goes_out_on_a_change_only_with_the_dashboards_time_beside_it(self):
        await self.begin(CANYON, EVENT_1)
        socket, [opened] = await self.open()
        self.assertEqual((opened["now"], set(opened)), (at("20:50"), {"type", "data", "now"}))
        for self.now in (at("20:50:10"), at("20:50:20")):
            self.engine.tick_scheduled_links()
            self.assertEqual(await self.so_far(socket), [])
        _, [later] = await self.open()
        self.assertEqual((later["now"], later["data"]), (at("20:50:20"), opened["data"]))

    async def test_an_end_that_cannot_be_worked_out_holds_up_no_link(self):
        with mock.patch("smelite.monitor.link_ends", side_effect=ValueError), self.assertLogs("smelite", "ERROR"):
            await self.begin(CANYON, EVENT_1)
            await self.ends_at(CANYON, EVENT_1, "21:00")
            await self.so_far((await self.open())[0])
        self.assertEqual((set(self.linked(CANYON)), self.flags()), ({HUB}, {}))


class RuleTests(LinkEndCase):
    async def test_it_says_what_the_end_waits_for(self):
        await self.begin(CANYON, EVENT_1)
        self.assertEqual((await self.run_now())["rule"], "Ends after 2 minutes with nobody keyed up; after 10 minutes only "
                                                         f"local key-ups count; at 22:00 {zone()} whatever is on the air.")

    async def test_without_a_local_wait_when_something_else_comes_first(self):
        self.schedule(CANYON, EVENT_2, "21:08", "22:00", name="Late Net")
        await self.begin(CANYON, EVENT_1)
        self.assertEqual((await self.run_now())["rule"],
                         f"Ends after 2 minutes with nobody keyed up; at 21:07 {zone()} whatever is on the air.")

    async def test_nor_between_two_hubs_with_our_own_people_on_both(self):
        await self.begin(HUB, EVENT_2)
        self.assertNotIn("local", (await self.run_now(HUB, EVENT_2))["rule"])


class ShortTimesTests(LinkEndCase):
    def start_service(self):
        short = partial(Settings, end_pause_minutes=0.5, end_local_minutes=3.0, end_limit_minutes=4.5)
        with mock.patch("test_scheduled_links.Settings", short):
            super().start_service()

    async def test_the_sites_own_settings_decide_and_a_part_of_a_minute_is_rounded_up(self):
        await self.begin(EVENT_1, OUTSIDE)
        told = await self.run_now(EVENT_1, OUTSIDE)
        self.assertEqual((told["latest"], told["latest_label"]), (at("21:04:30"), "21:05"))
        self.assertEqual(told["rule"], "Ends after 30 seconds with nobody keyed up; after 3 minutes only local key-ups count; "
                                       f"at 21:05 {zone()} whatever is on the air.")


if __name__ == "__main__":
    unittest.main()
