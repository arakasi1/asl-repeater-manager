"""Run summaries (fork feature, #152): what was heard during each run of a scheduled link.

The scheduled link runner's tests give the clock and the simulated links; key-ups arrive as the key event listener
and the polls bring them, and the figures are read as the Stats page gets them.
"""

import asyncio
import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from aiohttp import FormData, web
from aiohttp.test_utils import TestClient, TestServer

from asl_rm import demo, server
from asl_rm.astdb import NodeDirectory
from asl_rm.auth import AuthStore
from asl_rm.config import NodeConfig, Settings
from asl_rm.history import HistoryStore, Keyup
from asl_rm.monitor import Engine
from asl_rm.run_summaries import SETTLED, Summary
from asl_rm.scheduled_links import ScheduledLinkStore
from asl_rm.totals import TotalsStore

from test_scheduled_links import (
    CANYON, EVENT_1, EVENT_2, EVENT_GUEST, HUB, MESA, OUTSIDE, PARTNER, PARTNER_HUB, RIDGE, RunnerCase, at,
)

LOCAL = "local"
APP, CALLER = "N0APP", "1985"


class RunCase(RunnerCase):
    """The runner with Last heard and the daily totals, and the Stats page around it."""

    def more_stores(self):
        self.history = HistoryStore(self.data / "history.db")
        self.totals = TotalsStore(self.data / "totals.db")
        return {"history": self.history, "totals": self.totals}

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.auth.create_user("vic", "long-password", "viewer")
        await self.serve()

    async def serve(self):
        app = web.Application(middlewares=[server.guard])
        app["engine"] = self.engine
        app.router.add_get("/api/stats", server.stats_page)
        app.router.add_post("/backup", server.settings_backup)
        app.router.add_post("/restore", server.settings_restore)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def restart(self):
        await super().restart()
        await self.serve()

    def login(self, user):
        return {"Cookie": f"asl-rm={self.auth.create_session(self.auth.get_user(user))}"} if user else {}

    async def stats(self, query="period=week", user="vic"):
        """The Stats page's answer, asked for now."""
        with mock.patch("time.time", return_value=self.now):
            response = await self.client.get(f"/api/stats?{query}", headers=self.login(user))
            self.assertEqual(response.status, 200, await response.text())
            return await response.json()

    async def runs(self, query="period=week"):
        return (await self.stats(query))["runs"]

    async def run_shown(self):
        found = await self.runs()
        self.assertEqual(len(found), 1, found)
        return found[0]

    async def loop(self, clock, day=17):
        """The engine's loop comes round, and all it started is done."""
        self.now = at(clock, day)
        self.sent.clear()
        self.hear_silence()
        self.engine.tick_scheduled_links()
        while self.engine._link_ticks:
            await asyncio.wait(self.engine._link_ticks)
            await asyncio.sleep(0)  # for the engine to let go of what is done

    async def polled(self, *nodes):
        """The nodes' links are read, as every second or so."""
        for node in nodes:
            self.engine.network.observe(demo.snapshot(node, self.now, links=self.links), time.time())

    async def said(self, node, clock, seconds=10.0, source=LOCAL, on=(), day=17):
        """A key-up on a node's receiver, or of an outside ``source`` on it, passed on to the nodes ``on`` in turn."""
        started = at(clock, day)
        keyups, came_from = [Keyup(node, source, "", started, started + seconds)], node
        for other in on:
            keyups.append(Keyup(other, came_from, "", started, started + seconds))
            came_from = other
        await self.engine._keyups_done(keyups, True, started + seconds)

    async def one_run(self, day=17):
        """Event 1's run that evening, with a key-up on Ridge Hill and an answer from outside."""
        await self.loop("19:45", day)
        await self.said(RIDGE, "20:00", on=[EVENT_1], day=day)
        await self.said(EVENT_1, "20:01", source=APP, day=day)
        await self.loop("21:00", day)
        await self.loop("21:06", day)

    def by_repeater(self, run):
        return {row["node"]: (row["keyups"], row["kerchunks"], row["talk_seconds"]) for row in run["repeaters"]}

    def clock(self, stamp):
        """The wall-clock time in an answer's time stamp."""
        return stamp and stamp[11:19]


class LinkedOutTests(RunCase):
    """A hub linked out to an outside node."""

    async def test_a_run_shows_what_each_repeaters_users_keyed_and_who_else_was_heard(self):
        self.schedule(EVENT_1, OUTSIDE)
        await self.said(RIDGE, "19:30", on=[EVENT_1])  # before it
        await self.loop("19:45")
        await self.said(EVENT_1, "19:46", 30, source=OUTSIDE)
        await self.said(RIDGE, "19:47", 12, on=[EVENT_1])
        await self.said(RIDGE, "19:48", 1, on=[EVENT_1])
        await self.said(MESA, "19:49", 20, on=[EVENT_1])
        await self.said(RIDGE, "19:50", 8, on=[EVENT_1])
        await self.said(EVENT_1, "19:51", source=APP)
        await self.said(EVENT_1, "19:52", source=APP)
        await self.said(CANYON, "19:53", on=[HUB])  # in another hub
        await self.loop("21:00")
        await self.said(RIDGE, "21:01", on=[EVENT_1])  # after it
        await self.loop("21:10")
        run = await self.run_shown()
        self.assertEqual((run["name"], run["node"], run["target"]), ("Sunday Net", EVENT_1, OUTSIDE))
        self.assertEqual(self.by_repeater(run), {RIDGE: (2, 1, 21.0), MESA: (1, 0, 20.0)})
        self.assertEqual(run["outside_talkers"], 2)
        self.assertEqual([self.clock(run[key]) for key in ("planned_start", "planned_end", "linked", "dropped")],
                         ["19:45:00", "21:00:00", "19:45:00", "21:00:00"])
        self.assertEqual([self.clock(run[key]) for key in ("first_keyup", "last_keyup")], ["19:46:00", "19:52:10"])
        self.assertEqual(run["unanswered"], 0)

    async def test_a_restart_during_the_run_loses_nothing_that_was_heard(self):
        self.schedule(EVENT_1, OUTSIDE)
        await self.loop("19:45")
        await self.said(RIDGE, "20:00", on=[EVENT_1])
        await self.restart()
        await self.loop("20:05")
        await self.said(RIDGE, "20:06", on=[EVENT_1])
        await self.said(EVENT_1, "20:07", source=APP)
        await self.loop("21:00")
        await self.restart()
        await self.loop("21:06")
        run = await self.run_shown()
        self.assertEqual((self.by_repeater(run), run["outside_talkers"], run["settled"]), ({RIDGE: (2, 0, 20.0)}, 1, True))
        self.assertEqual([self.clock(run[key]) for key in ("linked", "dropped")], ["19:45:00", "21:00:00"])

    async def test_a_run_that_is_held_past_its_end_is_counted_until_it_is_dropped(self):
        self.schedule(EVENT_1, OUTSIDE)
        await self.loop("19:45")
        self.on_send = lambda command, local: "Error: try later"
        await self.loop("21:00")
        self.assertEqual(await self.runs(), [])  # not over yet
        await self.said(RIDGE, "21:20", on=[EVENT_1])
        self.on_send = None
        await self.loop("21:30")
        run = await self.run_shown()
        self.assertEqual(self.by_repeater(run), {RIDGE: (1, 0, 10.0)})
        self.assertEqual([self.clock(run[key]) for key in ("planned_end", "dropped")], ["21:00:00", "21:30:00"])

    async def test_key_ups_the_end_waited_for_are_in_it(self):
        self.schedule(EVENT_1, OUTSIDE)
        await self.loop("19:45")
        await self.said(RIDGE, "20:59", on=[EVENT_1])
        await self.loop("21:00")
        self.assertIn(OUTSIDE, self.linked(EVENT_1))
        await self.said(MESA, "21:00:40", on=[EVENT_1])
        await self.loop("21:03")
        self.assertIn(OUTSIDE, self.linked(EVENT_1))
        await self.loop("21:04")
        await self.loop("21:10")
        run = await self.run_shown()
        self.assertEqual((self.by_repeater(run), run["unanswered"]), ({RIDGE: (1, 0, 10.0), MESA: (1, 0, 10.0)}, 0))
        self.assertEqual((self.clock(run["last_keyup"]), self.clock(run["dropped"])), ("21:00:50", "21:04:00"))

    async def test_what_is_heard_while_the_old_links_are_made_again_is_not_in_it(self):
        self.schedule(EVENT_1, OUTSIDE)
        await self.loop("19:45")
        self.on_send = lambda command, local: "Error: try later" if " ilink 13 " in command else None
        await self.loop("21:00")
        await self.said(RIDGE, "21:05", on=[EVENT_1])
        self.on_send = None
        await self.loop("21:10")
        run = await self.run_shown()
        self.assertEqual((run["repeaters"], self.clock(run["dropped"])), ([], "21:00:00"))
        self.assertEqual((run["first_keyup"], run["last_keyup"]), (None, None))

    async def test_a_key_up_still_going_as_the_link_drops_is_counted_whole_once_it_ends(self):
        self.schedule(EVENT_1, OUTSIDE)
        await self.loop("19:45")
        talking = Keyup(RIDGE, LOCAL, "", at("20:59:30"), seen=at("20:59:59"), events=True)
        self.engine.keys.open[(RIDGE, LOCAL)] = talking
        await self.loop("21:00")
        self.assertFalse((await self.run_shown())["settled"])
        await self.loop("21:06")  # past the time to answer, but it is still going
        self.assertFalse((await self.run_shown())["settled"])
        del self.engine.keys.open[(RIDGE, LOCAL)]
        await self.said(RIDGE, "20:59:30", 480, on=[EVENT_1])
        await self.loop("21:07:40")
        run = await self.run_shown()
        self.assertEqual((self.by_repeater(run), run["settled"]), ({RIDGE: (1, 0, 480.0)}, True))

    async def test_a_stuck_receiver_does_not_hold_up_the_count_for_good(self):
        self.schedule(EVENT_1, OUTSIDE)
        await self.loop("19:45")
        self.engine.keys.open[(CANYON, LOCAL)] = Keyup(CANYON, LOCAL, "", at("20:30"), seen=at("20:30"), events=True)
        for clock in ("21:00", "21:30"):
            await self.loop(clock)
            self.assertFalse((await self.run_shown())["settled"])
        await self.loop("22:10")
        self.assertTrue((await self.run_shown())["settled"])


class UnansweredTests(RunCase):
    """A key-up nobody answered within five minutes, as the hub's daily figure has it."""

    async def unanswered(self, *said, ends="21:20"):
        """The run's figure as it ends and once it is final, after these key-ups: (node, when), all on Event 1."""
        self.schedule(EVENT_1, OUTSIDE)
        early = [item for item in said if item[1] < "19:45"]
        late = [item for item in said if item[1] >= "21:00"]
        for node, clock in early:
            await self.said(node, clock, on=[EVENT_1])
        await self.loop("19:45")
        for node, clock in said:
            if (node, clock) not in early + late:
                await self.said(node, clock, on=[EVENT_1])
        await self.loop("21:00")
        first = (await self.run_shown())["unanswered"]
        for node, clock in late:
            await self.said(node, clock, on=[EVENT_1])
        await self.loop(ends)
        return first, (await self.run_shown())["unanswered"]

    async def test_a_call_nobody_answered_counts_and_an_answered_one_does_not(self):
        self.assertEqual(await self.unanswered((RIDGE, "20:00"), (RIDGE, "20:20"), (MESA, "20:21")), (1, 1))

    async def test_one_still_waiting_as_the_run_ends_counts_once_nobody_answers(self):
        self.assertEqual(await self.unanswered((RIDGE, "20:56")), (0, 1))

    async def test_one_answered_after_the_run_ended_does_not_count(self):
        self.assertEqual(await self.unanswered((RIDGE, "20:56"), (MESA, "21:01")), (0, 0))

    async def test_an_answer_to_a_call_from_before_the_run_does_not_count_nor_does_that_call(self):
        self.assertEqual(await self.unanswered((RIDGE, "19:44"), (MESA, "19:46")), (0, 0))

    async def test_a_call_made_after_the_run_is_not_its_own(self):
        self.assertEqual(await self.unanswered((RIDGE, "21:08")), (0, 0))

    async def test_a_restart_while_it_waits_changes_nothing(self):
        self.schedule(EVENT_1, OUTSIDE)
        await self.loop("19:45")
        await self.said(RIDGE, "20:56", on=[EVENT_1])
        await self.loop("21:00")
        await self.restart()
        await self.loop("21:06")
        run = await self.run_shown()
        self.assertEqual((run["unanswered"], run["settled"]), (1, True))


class WhereTests(RunCase):
    """What counts depends on what was linked where."""

    async def test_a_repeater_in_a_hub_gets_all_that_hub_heard(self):
        self.schedule(CANYON, EVENT_1)
        await self.loop("19:45")
        await self.said(CANYON, "20:00", on=[EVENT_1, EVENT_GUEST])
        await self.said(RIDGE, "20:01", on=[HUB, MESA])
        await self.said(EVENT_1, "20:02", source=EVENT_GUEST, on=[CANYON])
        await self.loop("21:00")
        await self.loop("21:06")
        run = await self.run_shown()
        self.assertEqual((self.by_repeater(run), run["outside_talkers"], run["unanswered"]), ({CANYON: (1, 0, 10.0)}, 1, 0))

    async def test_a_partner_hub_brings_its_repeater(self):
        self.drop(PARTNER_HUB, HUB)
        self.schedule(PARTNER_HUB, EVENT_1)
        await self.loop("19:45")
        await self.said(PARTNER, "20:00", on=[PARTNER_HUB, EVENT_1])
        await self.said(CANYON, "20:01", on=[EVENT_1, PARTNER_HUB, PARTNER])
        await self.loop("21:00")
        await self.loop("21:06")
        run = await self.run_shown()
        self.assertEqual((self.by_repeater(run), run["unanswered"]), ({CANYON: (1, 0, 10.0), PARTNER: (1, 0, 10.0)}, 0))

    async def test_on_two_joined_hubs_a_reply_on_the_other_answers_and_a_lone_call_counts_once(self):
        self.schedule(EVENT_1, EVENT_2)
        await self.loop("19:45")
        await self.said(RIDGE, "20:00", on=[EVENT_1, EVENT_2, MESA])
        await self.said(MESA, "20:01", on=[EVENT_2, EVENT_1, RIDGE])
        await self.said(RIDGE, "20:30", on=[EVENT_1, EVENT_2, MESA])
        await self.loop("21:00")
        await self.loop("21:06")
        run = await self.run_shown()
        self.assertEqual((self.by_repeater(run), run["unanswered"]), ({RIDGE: (2, 0, 20.0), MESA: (1, 0, 10.0)}, 1))


class RepeaterOutTests(RunCase):
    control = "direct"

    async def test_a_repeater_on_an_outside_node_counts_its_own_receiver_only(self):
        self.schedule(CANYON, OUTSIDE)
        await self.loop("19:45")
        await self.said(CANYON, "20:00")
        await self.said(CANYON, "20:20", source=OUTSIDE)  # a call on the far net is not this repeater's
        await self.said(CANYON, "20:40")
        await self.said(CANYON, "20:41", source=OUTSIDE)
        await self.said(RIDGE, "20:42", on=[HUB])
        await self.loop("21:00")
        await self.loop("21:06")
        run = await self.run_shown()
        self.assertEqual((self.by_repeater(run), run["outside_talkers"], run["unanswered"]), ({CANYON: (2, 0, 20.0)}, 1, 1))


class EndingTests(RunCase):
    """Which runs get a summary, and until when."""

    async def test_a_failed_or_skipped_start_has_none(self):
        self.schedule(CANYON, EVENT_1)
        self.on_send = lambda command, local: "Error: refused" if " ilink 13 " in command else None
        await self.loop("19:45")
        self.schedule(EVENT_1, OUTSIDE, "19:50", "20:30", owner="gone")
        await self.loop("19:50")
        await self.loop("21:00")
        await self.loop("21:06")
        self.assertEqual(await self.runs(), [])

    async def test_a_node_moved_by_hand_is_counted_until_its_link_was_last_seen(self):
        self.schedule(EVENT_1, OUTSIDE)
        await self.loop("19:45")
        await self.polled(EVENT_1)
        await self.loop("20:10")
        self.drop(EVENT_1, OUTSIDE)
        await self.polled(EVENT_1)
        await self.loop("20:10:10")
        await self.said(RIDGE, "20:05", on=[EVENT_1])
        await self.said(MESA, "20:30", on=[EVENT_1])
        await self.loop("21:00")
        run = await self.run_shown()
        self.assertEqual((self.by_repeater(run), self.clock(run["dropped"])), ({RIDGE: (1, 0, 10.0)}, "20:10:00"))

    async def test_a_node_that_was_on_the_target_already_is_counted_to_the_end(self):
        self.schedule(EVENT_1, EVENT_GUEST)
        await self.loop("19:45")
        await self.said(RIDGE, "20:05", on=[EVENT_1])
        await self.loop("20:59:50")
        await self.polled(EVENT_1)
        await self.loop("20:59:50")
        await self.loop("21:00")
        run = await self.run_shown()
        self.assertEqual((self.by_repeater(run), self.clock(run["dropped"])), ({RIDGE: (1, 0, 10.0)}, "21:00:00"))

    async def test_an_end_that_is_given_up_is_counted_until_then(self):
        self.schedule(CANYON, EVENT_1)
        await self.loop("19:45")
        self.on_send = lambda command, local: "Error: no"
        await self.loop("21:00")
        await self.said(CANYON, "06:00", on=[EVENT_1], day=18)
        await self.loop("08:59:50", day=18)
        await self.polled(CANYON, EVENT_1)
        await self.loop("08:59:50", day=18)
        await self.loop("09:00", day=18)
        run = (await self.runs("period=week&day=2027-01-17"))[0]
        self.assertEqual((self.by_repeater(run), run["dropped"][:19]), ({CANYON: (1, 0, 10.0)}, "2027-01-18T09:00:00"))


class KeptTests(RunCase):
    """Summaries stand by themselves: neither Last heard nor the scheduled link has to be there any more."""

    async def test_a_summary_outlives_last_heard_and_the_scheduled_link(self):
        link = self.schedule(EVENT_1, OUTSIDE)
        await self.one_run()
        before = await self.runs()
        self.store.delete(link.id)
        self.history.prune(self.now + 200 * 86400)
        self.assertEqual(self.history.recent([RIDGE]), [])
        await self.restart()
        await self.loop("21:10")
        self.assertEqual(await self.runs(), before)

    async def test_last_heard_is_kept_until_a_long_run_is_counted(self):
        self.history.keep_days = 1
        self.schedule(EVENT_1, OUTSIDE)
        await self.loop("19:45")
        await self.said(RIDGE, "20:00", on=[EVENT_1])
        self.on_send = lambda command, local: "Error: no"
        await self.loop("21:00")
        self.now = at("22:00", day=18)
        with mock.patch("time.time", return_value=self.now):
            self.engine._prune()
        self.on_send = None
        await self.loop("22:00", day=18)
        run = (await self.runs("period=week&day=2027-01-17"))[0]
        self.assertEqual(self.by_repeater(run), {RIDGE: (1, 0, 10.0)})

    async def test_last_weeks_run_is_there_beside_this_weeks(self):
        self.schedule(EVENT_1, OUTSIDE)
        await self.one_run()
        await self.one_run(day=24)
        self.assertEqual([run["linked"][:10] for run in await self.runs()], ["2027-01-24", "2027-01-17"])
        # Monday, with nothing run yet this week, and a week later, when it ran in neither week shown.
        await self.loop("08:00", day=25)
        self.assertEqual(len(await self.runs()), 2)
        self.assertEqual(await self.runs("period=week&day=2027-01-10"), [])
        self.assertEqual(await self.runs("period=day&day=2027-01-20"), [])

    async def test_a_period_lists_its_own_runs_and_at_least_ten_back(self):
        for week in range(14):
            linked = at("19:45") - week * 7 * 86400
            self.totals.run_summaries.save(Summary(week, 1, "Sunday Net", EVENT_1, OUTSIDE, linked, linked + 60, linked,
                                                   linked + 60, linked + 60, SETTLED))
        self.now = at("22:00")
        self.assertEqual(len(await self.runs("period=week")), 10)
        # October to December 2026 has eleven of them, January 2027 the other three.
        self.assertEqual(len(await self.runs("period=year&day=2026-12-31")), 11)
        self.assertEqual(len(await self.runs("period=year")), 10)

    async def test_nothing_of_who_talked_is_stored_or_sent(self):
        self.schedule(EVENT_1, OUTSIDE)
        await self.loop("19:45")
        await self.said(EVENT_1, "20:01", source=APP)
        await self.said(EVENT_1, "20:02", source=CALLER)
        await self.loop("21:00")
        await self.loop("21:06")
        run = await self.run_shown()
        self.assertEqual(run["outside_talkers"], 2)
        with sqlite3.connect(self.data / "totals.db") as db:
            stored = "\n".join(db.iterdump())
        for text in (stored, json.dumps(await self.stats())):
            self.assertIn("Sunday Net", text)
            self.assertNotIn(APP, text)
            self.assertNotIn(CALLER, text)

    async def test_the_daily_totals_are_the_same_with_a_run(self):
        self.schedule(EVENT_1, OUTSIDE)
        await self.one_run()
        day = (await self.stats("period=day"))["current"]["total"]
        self.assertEqual((day[RIDGE]["keyups"], day[EVENT_1]["keyups"], day[EVENT_1]["outside_talkers_peak"]), (1, 2, 1))


class RestoreTests(RunCase):
    """The history part of a settings backup has the summaries, the accounts part the scheduled links."""

    async def backup(self):
        response = await self.client.post("/backup", json={"password": "long-password"}, headers=self.login("ada"))
        self.assertEqual(response.status, 200)
        return await response.read()

    async def restore(self, blob, parts):
        form = FormData()
        form.add_field("password", "long-password")
        form.add_field("parts", parts)
        form.add_field("file", blob, filename="backup.tar.gz")
        with mock.patch("time.time", return_value=self.now):
            response = await self.client.post("/restore", data=form, headers=self.login("ada"))
        self.assertEqual(response.status, 200, await response.text())

    async def test_each_part_comes_back_without_the_other(self):
        link = self.schedule(EVENT_1, OUTSIDE)
        await self.one_run()
        before, blob = await self.runs(), await self.backup()
        await self.one_run(day=24)
        self.store.delete(link.id)
        await self.restore(blob, "accounts")
        self.assertEqual((len(self.store.links()), len(await self.runs())), (1, 2))
        self.store.delete(link.id)
        await self.restore(blob, "history")
        self.assertEqual((self.store.links(), await self.runs()), ([], before))

    async def test_a_run_in_progress_is_still_summarized_after_a_restore(self):
        blob = await self.backup()
        self.schedule(EVENT_1, OUTSIDE)
        await self.loop("19:45")
        await self.restore(blob, "history,accounts")
        await self.said(RIDGE, "20:30", on=[EVENT_1])
        await self.loop("21:00")
        run = await self.run_shown()
        self.assertEqual((self.by_repeater(run), self.clock(run["linked"])), ({RIDGE: (1, 0, 10.0)}, "19:45:00"))

    async def test_a_backup_made_during_a_run_ends_it_where_the_backup_was_made(self):
        self.schedule(EVENT_1, OUTSIDE)
        await self.loop("19:45")
        await self.said(RIDGE, "20:00", on=[EVENT_1])
        await self.loop("20:30")
        await self.polled(EVENT_1)
        await self.loop("20:30")
        blob = await self.backup()
        await self.said(RIDGE, "20:40", on=[EVENT_1])
        await self.loop("21:00")
        await self.loop("21:06")
        await self.restore(blob, "history")
        await self.loop("21:10")
        run = await self.run_shown()
        self.assertEqual((self.by_repeater(run), self.clock(run["dropped"])), ({RIDGE: (1, 0, 10.0)}, "20:30:00"))


class NoRolesTests(unittest.IsolatedAsyncioTestCase):
    """A site with no roles keeps no summaries, and its Stats page's answer is today's."""

    async def test_the_stats_page_says_nothing_of_runs_to_anyone(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            settings = Settings(demo=True, data_dir=data, stats_page="yes")
            settings.nodes = [NodeConfig(node="1998", host="demo", port=0, user="demo", password="")]
            auth = AuthStore(data / "asl-rm.db")
            self.addCleanup(auth.close)
            auth.create_user("ada", "long-password", "admin")
            engine = Engine(settings, auth, NodeDirectory(data / "a.txt", data / "b.txt", "", 15),
                            HistoryStore(data / "history.db"), totals=TotalsStore(data / "totals.db"),
                            scheduled_links=ScheduledLinkStore(data / "scheduled_links.db"))
            app = web.Application(middlewares=[server.guard])
            app["engine"] = engine
            app.router.add_get("/api/stats", server.stats_page)
            async with TestClient(TestServer(app)) as client:
                for cookie in ({}, {"Cookie": f"asl-rm={auth.create_session(auth.get_user('ada'))}"}):
                    engine.tick_scheduled_links()
                    response = await client.get("/api/stats", headers=cookie)
                    self.assertEqual(set(await response.json()), {
                        "enabled", "timezone", "today", "period", "by", "start", "end", "current", "previous", "talkers",
                        "summary"})  # Fork feature (stats redesign, #238)
            await engine.close()


if __name__ == "__main__":
    unittest.main()
