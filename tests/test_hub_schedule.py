"""The schedule line in each hub box (fork feature, #268): what is on now and what is up next, as the
page is told.

Through the same site as test_scheduled_links.py, with the map on: its routes, its live connection and its clock. The
link runs Sunday 19:45 to 21:00; the 17th of January 2027 is a Sunday. The week's agenda behind the line
(#269) is the same message's ``upcoming``.
"""

import asyncio
import tempfile
import unittest
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from asl_rm import server
from asl_rm.astdb import NodeDirectory
from asl_rm.auth import AuthStore
from asl_rm.config import NodeConfig, Settings
from asl_rm.monitor import Engine
from asl_rm.scheduled_links import LINKED, STARTING, ScheduledLink, ScheduledLinkStore
from test_scheduled_link_end import EndCase
from test_scheduled_link_faults import FaultCase
from test_scheduled_links import (
    CANYON, EVENT_1, EVENT_2, EVENT_GUEST, HUB, MESA, OUTSIDE, PARTNER_HUB, RIDGE, SUNDAY, SiteCase, at,
)


class HubScheduleCase(SiteCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.engine.settings.public = "limited"
        self.engine.settings.network_map = "local"

    async def open(self, user=None):
        """A page's live connection, and the ``hub_schedule`` messages it is told as it opens."""
        socket = await self.client.ws_connect("/ws", headers=self.cookie(user))
        self.addAsyncCleanup(socket.close)
        await socket.send_json({"action": "subscribe", "nodes": [EVENT_1]})
        return socket, await self.so_far(socket)

    async def so_far(self, socket):
        """The ``hub_schedule`` messages since last asked, with whatever the engine is still sending."""
        await asyncio.gather(*self.engine._link_ticks)
        return await self.received(socket)

    async def received(self, socket):
        """The ``hub_schedule`` messages since last asked, without waiting for the engine's work."""
        await socket.send_json({"action": "ping"})
        found = []
        while (message := await socket.receive_json(timeout=5))["type"] != "pong":
            if message["type"] == "hub_schedule":
                found.append(message)
        return found

    async def clock_at(self, clock, day=17):
        """The time is now this, and the engine's own loop comes round."""
        self.now = at(clock, day)
        self.engine.tick_scheduled_links()
        await asyncio.gather(*self.engine._link_ticks)

    async def lines(self, told):
        """What the last of these messages said, as {hub: (what is on now, the names up next)}; None for none."""
        return None if not told else {hub: (item["now"] and item["now"]["name"], [entry["name"] for entry in item["upcoming"]])
                                      for hub, item in told[-1]["data"].items()}


class NextTests(HubScheduleCase):
    """Up next: the run that starts next on each hub."""

    async def test_a_saved_link_is_up_next_on_its_hub_with_its_times_in_words(self):
        await self.save()
        _, told = await self.open()
        [message] = told
        self.assertEqual(message["data"], {EVENT_1: {"now": None, "upcoming": [{
            "name": "Sunday Net", "start": at("19:45"), "start_label": "Sun 19:45", "day": "Today", "start_clock": "19:45",
            "ends": at("21:00"), "ends_label": "21:00", "once": False}]}})

    async def test_adding_editing_pausing_resuming_and_removing(self):
        page, told = await self.open()
        self.assertEqual([message["data"] for message in told], [{}])
        await self.save()
        self.assertEqual(await self.lines(await self.so_far(page)), {EVENT_1: (None, ["Sunday Net"])})
        await self.call("PUT", "/1", **{**self.NET, "name": "Evening Net", "target": EVENT_2, "start": "20:15"})
        self.assertEqual(await self.lines(await self.so_far(page)), {EVENT_2: (None, ["Evening Net"])})
        await self.call("POST", "/1", enabled=False)
        self.assertEqual(await self.lines(await self.so_far(page)), {})
        await self.call("POST", "/1", enabled=True)
        self.assertEqual(await self.lines(await self.so_far(page)), {EVENT_2: (None, ["Evening Net"])})
        await self.call("DELETE", "/1")
        self.assertEqual(await self.lines(await self.so_far(page)), {})

    async def test_nothing_new_is_told_while_nothing_changes(self):
        await self.save()
        page, _ = await self.open()
        await self.clock_at("19:30")
        self.assertEqual(await self.so_far(page), [])

    async def test_a_one_time_link_says_so(self):
        await self.save(days=[], date="2027-01-20", start="18:00", end="19:00")
        _, [message] = await self.open()
        self.assertEqual({key: message["data"][EVENT_1]["upcoming"][0][key] for key in ("start_label", "ends_label", "once")},
                         {"start_label": "Wed 18:00", "ends_label": "19:00", "once": True})

    async def test_a_start_more_than_a_week_away_is_not_up_next_until_it_is_within_one(self):
        await self.save(days=[], date="2027-01-24", start="19:00", end="19:30")
        page, told = await self.open()
        self.assertEqual([message["data"] for message in told], [{}])
        await self.clock_at("19:01")
        self.assertEqual(await self.lines(await self.so_far(page)), {EVENT_1: (None, ["Sunday Net"])})


class WeekTests(HubScheduleCase):
    """The week's agenda (#269): every start in the next 7 days, soonest first, by day."""

    async def week(self, told, hub=EVENT_1):
        """The last message's starts on the hub, as (name, day, time, one-off)."""
        return [(entry["name"], entry["day"], entry["start_clock"], entry["once"]) for entry in told[-1]["data"][hub]["upcoming"]]

    async def test_a_weekly_link_is_on_each_of_its_days_and_a_one_time_link_on_its_date_only(self):
        await self.save(days=[SUNDAY, 0, 2])  # Sun, Mon and Wed
        await self.save(name="Special", node=MESA, days=[], date="2027-01-22", start="18:00", end="19:00")
        await self.save(name="Paused Net", node=RIDGE, days=[1], start="20:00")
        await self.call("POST", "/3", enabled=False)
        _, told = await self.open()
        self.assertEqual(await self.week(told), [
            ("Sunday Net", "Today", "19:45", False), ("Sunday Net", "Tomorrow", "19:45", False),
            ("Sunday Net", "Wed Jan 20", "19:45", False), ("Special", "Fri Jan 22", "18:00", True)])  # not the 24th's

    async def test_an_event_of_several_links_is_listed_once_on_each_of_its_days(self):
        for node in (RIDGE, MESA, CANYON):
            await self.save(node=node, days=[SUNDAY, 2])
        await self.save(name="Mesa Net", node=MESA, days=[3], start="19:45")
        _, told = await self.open()
        self.assertEqual([entry[:2] for entry in await self.week(told)],
                         [("Sunday Net", "Today"), ("Sunday Net", "Wed Jan 20"), ("Mesa Net", "Thu Jan 21")])

    async def test_a_hub_to_hub_link_is_in_both_hubs_weeks(self):
        await self.save(node=PARTNER_HUB, target=HUB, days=[SUNDAY, 4])
        _, told = await self.open()
        for hub in (HUB, PARTNER_HUB):
            self.assertEqual([entry[:2] for entry in await self.week(told, hub)], [("Sunday Net", "Today"), ("Sunday Net", "Fri Jan 22")])

    async def test_a_hubs_week_is_cut_at_its_first_fifty_starts(self):
        for hour in range(8):  # every day: 56 starts in the week
            self.schedule(CANYON, EVENT_1, f"{10 + hour}:00", f"{10 + hour}:30", name=f"Net {hour}", days=list(range(7)))
        await self.engine.publish_next_links()
        week = await self.week((await self.open())[1])
        self.assertEqual((len(week), week[0][:2], week[-1][:2]), (50, ("Net 0", "Tomorrow"), ("Net 1", "Sun Jan 24")))

    async def test_it_is_told_again_as_the_day_turns(self):
        await self.save(days=[0])  # Monday's
        await self.clock_at("23:59")
        page, told = await self.open()
        self.assertEqual([entry[1] for entry in await self.week(told)], ["Tomorrow"])
        await self.clock_at("23:59:50")
        self.assertEqual(await self.so_far(page), [])
        await self.clock_at("00:00:05", day=18)
        self.assertEqual([entry[1] for entry in await self.week(await self.so_far(page))], ["Today"])

    async def test_the_run_under_way_is_on_now_and_next_weeks_start_up_next(self):
        await self.save(days=[SUNDAY, 2])
        page, _ = await self.open()
        await self.tick("19:45")
        [message] = await self.so_far(page)
        self.assertEqual(message["data"][EVENT_1]["now"]["name"], "Sunday Net")
        self.assertEqual([entry[1] for entry in await self.week([message])], ["Wed Jan 20"])
        await self.tick("21:00")
        self.assertEqual([entry[1] for entry in await self.week(await self.so_far(page))], ["Wed Jan 20", "Sun Jan 24"])


class HubTests(HubScheduleCase):
    """Which hubs' boxes a scheduled link is on: the Next line's rule."""

    async def test_it_is_on_the_hub_it_brings_a_node_into_and_the_hub_that_dials_out(self):
        await self.save(target=EVENT_1)
        await self.save(name="State Net", node=EVENT_2, target=OUTSIDE, start="20:00")
        _, told = await self.open()
        self.assertEqual(await self.lines(told), {EVENT_1: (None, ["Sunday Net"]), EVENT_2: (None, ["State Net"])})

    async def test_a_hub_to_hub_link_is_on_both_boxes_a_partners_hub_included(self):
        await self.save(node=PARTNER_HUB, target=HUB)
        _, told = await self.open()
        self.assertEqual(await self.lines(told), dict.fromkeys((HUB, PARTNER_HUB), (None, ["Sunday Net"])))

    async def test_a_repeater_out_on_an_outside_node_is_on_no_hubs_box(self):
        self.schedule(RIDGE, OUTSIDE)  # with control = hub only the store takes it
        await self.engine.publish_next_links()
        self.assertEqual(await self.lines((await self.open())[1]), {})

    async def test_an_event_of_several_links_is_told_once_before_and_while_it_runs(self):
        for node in (RIDGE, MESA, CANYON):
            await self.save(node=node)
        page, told = await self.open()
        self.assertEqual(await self.lines(told), {EVENT_1: (None, ["Sunday Net"])})
        await self.tick("19:45")
        message = (await self.so_far(page))[-1]  # each repeater's own line changes as it links (#284)
        self.assertEqual(list(message["data"]), [EVENT_1])
        self.assertEqual(message["data"][EVENT_1]["now"]["name"], "Sunday Net")

    async def test_the_soonest_one_that_is_not_paused_is_up_next(self):
        await self.save(name="Late Net", node=MESA, start="20:00")
        await self.save()
        await self.save(name="Early Net", node=RIDGE, start="19:30")
        await self.call("POST", "/3", enabled=False)
        self.assertEqual(await self.lines((await self.open())[1]), {EVENT_1: (None, ["Sunday Net", "Late Net"])})

    async def test_characters_that_hide_or_turn_text_are_taken_out_of_a_restored_name_and_it_is_cut(self):
        self.schedule(EVENT_1, OUTSIDE, name="\u202eNet\n" + "x" * 500)
        await self.engine.publish_next_links()
        self.assertEqual(await self.lines((await self.open())[1]), {EVENT_1: (None, ["Net " + "x" * 36])})
        await self.tick("19:45")
        self.assertEqual(await self.lines((await self.open())[1]), {EVENT_1: ("Net " + "x" * 36, [])})


class OnNowTests(HubScheduleCase):
    """On now: from the runs, as a run starts, moves on and ends."""

    async def test_a_run_is_on_now_from_its_start_to_its_end_and_not_up_next(self):
        await self.save()
        await self.save(name="Late Net", node=MESA, start="21:30", end="22:00")
        page, _ = await self.open()
        await self.tick("19:45")
        [message] = await self.so_far(page)
        self.assertEqual(message["data"][EVENT_1]["now"],
                         {"name": "Sunday Net", "ends": at("21:00"), "ends_label": "21:00", "waiting": False})
        self.assertEqual([entry["name"] for entry in message["data"][EVENT_1]["upcoming"]], ["Late Net"])
        await self.tick("21:00")
        self.assertEqual(await self.lines(await self.so_far(page)), {EVENT_1: (None, ["Late Net", "Sunday Net"])})  # next week's

    async def test_a_node_that_was_on_the_target_already_is_on_now_too(self):
        self.schedule(CANYON, HUB)
        await self.tick("19:45")
        self.assertEqual(await self.lines((await self.open())[1]), {HUB: ("Sunday Net", [])})

    async def test_a_start_that_fails_is_not_on_now(self):
        self.on_send = lambda command, local: "Error: refused"
        await self.save(target=EVENT_2)
        await self.tick("19:45:20")
        _, told = await self.open()
        self.assertEqual(await self.lines(told), {EVENT_2: (None, ["Sunday Net"])})
        self.assertEqual(told[-1]["data"][EVENT_2]["upcoming"][0]["start"], at("19:45", 24))  # next week's

    def hold(self, *nodes):
        """Each of these nodes' start waits, once sent, until the returned event is set."""
        release = asyncio.Event()
        answer = self.engine._run_command

        async def held(command, local):
            if any(command.endswith(f"{EVENT_1} ilink 13 {node}") for node in nodes):
                await release.wait()
            return await answer(command, local)

        self.engine._run_command = held
        self.addCleanup(release.set)  # before the engine closes, whatever the test found
        return release

    async def until_phases(self, *phases):
        """Until the runs are in these phases."""
        async def phases_reached():
            while sorted(run.phase for run in self.store.runs()) != sorted(phases):
                await asyncio.sleep(0.01)

        await asyncio.wait_for(phases_reached(), 5)

    async def test_a_start_being_made_stays_up_next_until_its_run_is_on(self):
        await self.save()
        page, _ = await self.open()
        release = self.hold(CANYON)
        told = []
        self.now = at("19:45")
        await self.engine.publish_next_links()  # the engine's tick, before its runner has made the run
        told += await self.received(page)
        self.engine.tick_scheduled_links()
        await self.until_phases(STARTING)
        await self.engine.publish_next_links()
        self.now = at("19:46:30")  # a hub that the node may be in can keep a start waiting
        await self.engine.publish_next_links()
        told += await self.received(page)
        for message in told:
            self.assertEqual(message["data"][EVENT_1], {**message["data"][EVENT_1], "now": None})
            self.assertEqual(message["data"][EVENT_1]["upcoming"][0]["start"], at("19:45"))
        release.set()
        told = await self.so_far(page)
        self.assertEqual(told[-1]["data"][EVENT_1]["now"]["name"], "Sunday Net")
        self.assertEqual(told[-1]["data"][EVENT_1]["upcoming"][0]["start"], at("19:45", 24))

    async def test_a_start_the_dashboard_missed_is_not_up_next(self):
        await self.save()
        self.now = at("19:47:01")  # too late to make, and the runner hasn't looked yet
        await self.engine.publish_next_links()
        _, told = await self.open()
        self.assertEqual(told[-1]["data"][EVENT_1]["upcoming"][0]["start"], at("19:45", 24))

    async def test_an_event_whose_other_link_is_still_starting_is_on_now_and_not_up_next_too(self):
        await self.save(node=RIDGE)
        await self.save(node=MESA)
        page, _ = await self.open()
        release = self.hold(MESA)
        self.now = at("19:45")
        self.engine.tick_scheduled_links()
        await self.until_phases(LINKED, STARTING)
        await self.engine.publish_next_links()
        message = (await self.received(page))[-1]
        self.assertEqual(message["data"][EVENT_1]["now"]["name"], "Sunday Net")
        self.assertNotIn(at("19:45"), [entry["start"] for entry in message["data"][EVENT_1]["upcoming"]])
        release.set()


class OffTargetTests(FaultCase, HubScheduleCase):
    """On now goes while the node of the run is off its target, and comes back when someone links it there again (#363)."""

    async def shown(self, page, node=CANYON, hub=EVENT_1):
        """What the page was told last: on now in the hub's box and on the node's card, by name; None when nothing new was."""
        if not (told := await self.so_far(page)):
            return None
        return tuple(item and item["now"] and item["now"]["name"] for item in (told[-1]["data"].get(hub), told[-1]["nodes"].get(node)))

    async def begin(self, **changes):
        """The scheduled link at its start, with a page open that says it is on."""
        await self.save(**changes)
        await self.clock_at("19:45")
        await self.clock_at("19:46")  # next week's start is within the week from here on
        page, _ = await self.open()
        return page

    async def test_on_now_goes_when_the_node_is_moved_and_comes_back_when_it_is_linked_there_again(self):
        page = await self.begin()
        self.drop(CANYON, EVENT_1)
        self.dial(EVENT_2, CANYON)
        await self.clock_at("19:50")
        [message] = await self.so_far(page)
        for line, start in ((message["data"][EVENT_1], message["data"][EVENT_1]["upcoming"][0]),
                            (message["nodes"][CANYON], message["nodes"][CANYON]["next"])):
            self.assertEqual((line["now"], start["start"]), (None, at("19:45", 24)))  # next week's is up next
        self.drop(CANYON, EVENT_2)
        self.dial(EVENT_1, CANYON)
        await self.clock_at("20:00")
        self.assertEqual(await self.shown(page), ("Sunday Net", "Sunday Net"))
        self.sent.clear()
        await self.clock_at("20:00:10")
        self.assertEqual((await self.shown(page), self.sent), (None, []))  # nothing changed, so nothing is told or sent

    async def test_it_stays_through_a_redial_a_short_dropout_and_a_hub_that_cannot_be_read(self):
        page = await self.begin()
        self.blip(EVENT_1, CANYON)  # only the hub shows that it is redialing
        await self.clock_at("19:50")
        self.redialing.clear()
        self.empty_reads = {CANYON: 1, EVENT_1: 1}
        await self.clock_at("19:51")
        self.assertEqual(self.empty_reads, {CANYON: 0, EVENT_1: 0})
        self.drop(CANYON, EVENT_1)
        self.silent = {EVENT_1}
        await self.clock_at("19:52")
        self.assertIsNone(await self.shown(page))
        self.silent = set()  # it is back, and doesn't have the node
        await self.clock_at("19:53")
        self.assertEqual(await self.shown(page), (None, None))
        self.silent = {EVENT_1}
        await self.clock_at("19:54")
        self.assertIsNone(await self.shown(page))  # gone when last seen, and nobody knows better

    async def test_a_hub_on_an_outside_node_stays_on_now_while_it_cannot_be_read_itself(self):
        page = await self.begin(node=EVENT_1, target=OUTSIDE)
        self.drop(EVENT_1, OUTSIDE)
        self.silent = {EVENT_1}
        await self.clock_at("19:50")
        self.assertIsNone(await self.shown(page))
        self.silent = set()
        await self.clock_at("19:51")
        self.assertEqual(await self.shown(page), (None, None))

    async def test_a_node_that_was_on_the_target_before_the_start_stays_on_now_wherever_it_goes(self):
        page = await self.begin(target=HUB)
        self.drop(CANYON, HUB)
        await self.clock_at("19:50")
        self.assertIsNone(await self.shown(page, hub=HUB))

    async def test_a_restart_does_not_bring_it_back(self):
        await self.save(node=MESA, target=EVENT_2, name="Late Net")
        await self.begin()
        self.drop(CANYON, EVENT_1)
        await self.restart()
        self.engine.settings.network_map = "local"
        told = []
        tell = self.engine.hub.tell

        async def noted(message, data, **beside):
            if message.name == "hub_schedule":
                told.append({hub: line["now"] and line["now"]["name"] for hub, line in data.items()})
            await tell(message, data, **beside)

        self.engine.hub.tell = noted
        await self.engine.start()
        self.assertEqual({(line[EVENT_1], line[EVENT_2]) for line in told}, {(None, "Late Net")})

    async def test_an_event_of_several_links_stays_on_now_while_one_of_its_nodes_is_there(self):
        await self.save(node=MESA)
        page = await self.begin()
        self.drop(CANYON, EVENT_1)
        await self.clock_at("19:50")
        self.assertEqual(await self.shown(page), ("Sunday Net", None))
        self.drop(MESA, EVENT_1)
        await self.clock_at("19:51")
        self.assertEqual(await self.shown(page, MESA), (None, None))

    async def test_the_run_goes_on_and_the_dialog_says_that_its_node_was_moved(self):
        async def running():
            _, listed = await self.call("GET", user="op")
            return [(run["name"], run["moved"]) for run in listed["running"]]

        await self.begin()
        self.assertEqual(await running(), [("Sunday Net", False)])
        self.drop(CANYON, EVENT_1)
        await self.clock_at("19:50")
        self.assertEqual(await running(), [("Sunday Net", True)])
        self.dial(EVENT_1, CANYON)
        await self.clock_at("20:00")
        self.assertEqual(await running(), [("Sunday Net", False)])
        await self.tick("21:00")
        self.assertEqual(set(self.linked(CANYON)), {HUB})  # ended, and put back, as if nothing had happened


class WaitTests(EndCase, HubScheduleCase):
    """A run whose end waits for a pause is on until it has ended (the engine and traffic of test_scheduled_link_end.py)."""

    async def test_it_is_on_now_and_waiting_until_the_pause_comes(self):
        await self.begin(CANYON, EVENT_1)
        self.talks("20:50", "21:05", EVENT_1, EVENT_GUEST)
        page, told = await self.open()
        self.assertEqual(told[-1]["data"][EVENT_1]["now"]["waiting"], False)
        await self.until("21:00")
        [message] = await self.so_far(page)
        self.assertEqual(message["data"][EVENT_1]["now"],
                         {"name": "Sunday Net", "ends": at("21:00"), "ends_label": "21:00", "waiting": True})
        await self.until("21:06:50")
        self.assertEqual(await self.so_far(page), [])  # still on, past its end time
        self.assertIn(EVENT_1, self.linked(CANYON))
        await self.until("21:08")
        self.assertEqual(await self.lines(await self.so_far(page)), {EVENT_1: (None, ["Sunday Net"])})


class NodeTests(HubScheduleCase):
    """A repeater's own line on its card (#284): the message's ``nodes``, by the node a scheduled link
    moves, with the hub it goes into, on now from its run and else its next start."""

    async def node_lines(self, told):
        """What the last of these messages said of the moving nodes, as {node: (on now, next), each (name, into)}."""
        def said(entry):
            return entry and (entry["name"], entry["into"])
        return {node: (said(item["now"]), said(item["next"])) for node, item in told[-1]["nodes"].items()}

    async def test_a_repeaters_next_start_is_on_its_line_with_the_hub_it_goes_into(self):
        await self.save()
        _, [message] = await self.open()
        self.assertEqual(message["nodes"], {CANYON: {"now": None, "next": {
            "name": "Sunday Net", "into": EVENT_1, "start": at("19:45"), "start_label": "Sun 19:45"}}})

    async def test_while_its_run_is_on_the_line_says_so_until_it_ends_then_its_next_start(self):
        await self.save(days=[SUNDAY, 2])
        page, _ = await self.open()
        await self.tick("19:45")
        [message] = await self.so_far(page)
        self.assertEqual(message["nodes"][CANYON], {
            "now": {"name": "Sunday Net", "into": EVENT_1, "ends": at("21:00"), "ends_label": "21:00", "waiting": False},
            "next": {"name": "Sunday Net", "into": EVENT_1, "start": at("19:45", 20), "start_label": "Wed 19:45"}})
        await self.tick("21:00")
        self.assertEqual(await self.node_lines(await self.so_far(page)), {CANYON: (None, ("Sunday Net", EVENT_1))})

    async def test_of_two_the_soonest_is_next_and_a_paused_one_is_not(self):
        await self.save(name="Late Net", start="21:00", end="21:30", target=EVENT_2)
        await self.save(start="20:00", end="20:30")
        await self.save(name="Early Net", start="19:30", end="19:45")
        await self.call("POST", "/3", enabled=False)
        self.assertEqual(await self.node_lines((await self.open())[1]), {CANYON: (None, ("Sunday Net", EVENT_1))})

    async def test_a_hub_has_its_box_so_neither_end_of_a_hubs_link_is_in_nodes(self):
        await self.save(node=PARTNER_HUB, target=HUB)  # a partner's hub moves, but its box has the hub's line
        await self.save(name="State Net", node=EVENT_2, target=OUTSIDE, start="20:00")
        _, told = await self.open()
        self.assertEqual(told[-1]["nodes"], {})

    async def test_an_outside_node_is_not_named(self):
        self.schedule(RIDGE, OUTSIDE)  # with control = hub only the store takes it
        await self.engine.publish_next_links()
        self.assertEqual(await self.node_lines((await self.open())[1]), {RIDGE: (None, ("Sunday Net", None))})

    async def test_a_start_being_made_stays_next_and_one_that_fails_is_neither(self):
        self.on_send = lambda command, local: "Error: refused"
        await self.save(target=EVENT_2)
        self.now = at("19:45")
        await self.engine.publish_next_links()  # the engine's tick, before its runner has made the run
        _, told = await self.open()
        self.assertEqual(told[-1]["nodes"][CANYON]["next"]["start"], at("19:45"))
        await self.tick("19:45:20")
        _, told = await self.open()
        self.assertEqual(told[-1]["nodes"][CANYON], {"now": None, "next": {
            "name": "Sunday Net", "into": EVENT_2, "start": at("19:45", 24), "start_label": "Sun 19:45"}})

    async def test_a_change_to_a_repeaters_line_alone_is_told(self):
        await self.save(target=EVENT_1)
        await self.save(node=RIDGE, target=EVENT_1)
        page, _ = await self.open()
        await self.call("PUT", "/2", **{**self.NET, "node": MESA, "target": EVENT_1})  # the hub's line stays the same
        self.assertEqual(sorted((await self.so_far(page))[-1]["nodes"]), sorted([CANYON, MESA]))


class TroubleTests(HubScheduleCase):
    async def test_a_schedule_that_cannot_be_read_is_logged_once_until_it_can(self):
        await self.save()
        links = self.store.links

        def unreadable():
            raise OSError("disk gone")

        with self.assertLogs("asl_rm", "ERROR") as logged:
            self.store.links = unreadable
            for _ in range(3):
                await self.engine.publish_hub_schedule()
            self.store.links = links
            await self.engine.publish_hub_schedule()
            self.store.links = unreadable
            await self.engine.publish_hub_schedule()
        self.assertEqual(len(logged.records), 2)


class NoRolesTests(unittest.IsolatedAsyncioTestCase):
    async def test_no_page_is_told_anything_with_the_map_on(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            settings = Settings(demo=True, data_dir=data, network_map="local")
            settings.nodes = [NodeConfig(node="1998", host="demo", port=0, user="demo", password="")]
            auth = AuthStore(data / "asl-rm.db")
            auth.create_user("ada", "long-password", "admin")
            cookie = {"Cookie": f"asl-rm={auth.create_session(auth.get_user('ada'))}"}
            store = ScheduledLinkStore(data / "scheduled_links.db")
            store.add(ScheduledLink("Sunday Net", "1998", "1999", "19:45", "21:00", [SUNDAY], "ada"), at("19:00"))
            engine = Engine(settings, auth, NodeDirectory(data / "a.txt", data / "b.txt", "", 15), scheduled_links=store)
            app = web.Application(middlewares=[server.guard])
            app["engine"] = engine
            app.router.add_get("/ws", server.websocket)
            async with TestClient(TestServer(app)) as client:
                for headers in ({}, cookie):
                    socket = await client.ws_connect("/ws", headers=headers)
                    await socket.send_json({"action": "subscribe", "nodes": ["1998"]})
                    await engine.publish_hub_schedule()
                    await socket.send_json({"action": "ping"})
                    found = []
                    while (message := await socket.receive_json(timeout=5))["type"] != "pong":
                        found.append(message["type"])
                    self.assertNotIn("hub_schedule", found)
                    await socket.close()
            await engine.close()
            auth.close()
