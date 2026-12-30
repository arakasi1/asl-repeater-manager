"""Scheduled links (fork feature, #149): the end waits for a pause.

The demo network plays these tests' own key-ups, and the engine polls what it would with no page open, so an end
hears what it would hear on the air. Windows run Sunday 19:45 to 21:00 unless a test says otherwise.
"""

import asyncio
import tempfile
import unittest
from datetime import datetime
from functools import partial
from pathlib import Path
from unittest import mock

from test_scheduled_links import (
    CANYON, EVENT_1, EVENT_2, EVENT_GUEST, HUB, MESA, OTHER, OUTSIDE, PARTNER, PARTNER_HUB, STATEWIDE, SUNDAY,
    RunnerCase, SiteCase, at,
)

from asl_rm import demo_network
from asl_rm.astdb import NodeDirectory
from asl_rm.auth import AuthStore
from asl_rm.config import NodeConfig, Settings, load_settings
from asl_rm.demo_network import Burst
from asl_rm.history import HistoryStore
from asl_rm.monitor import Engine
from asl_rm.schedule import Job, ScheduleStore
from asl_rm.scheduled_links import ScheduledLinkStore

# One turn of the demo's traffic script, so long that nothing in these tests repeats.
CYCLE = 1e9


class EndCase(RunnerCase):
    async def asyncSetUp(self):
        self.bursts, self.on_air = [], []
        for name, value in (("TRAFFIC", self.on_air), ("TRAFFIC_CYCLE", CYCLE)):
            patch = mock.patch.object(demo_network, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        await super().asyncSetUp()

    def says(self, clock, seconds, node, source="", day=17):
        """A key-up on a repeater's receiver, or from ``source`` on its link to ``node``."""
        self.bursts.append(Burst(at(clock, day) % CYCLE, seconds, "link" if source else "rf", node, source))

    def talks(self, start, end, node, source=""):
        """Key-ups of 15 s with 5 s between them; the last one ends 5 s before ``end``."""
        for moment in range(int(at(start)), int(at(end)), 20):
            self.bursts.append(Burst(moment % CYCLE, 15, "link" if source else "rf", node, source))

    async def begin(self, node, target, **more):
        """Link the node at its start, and go on to 20:50 with nobody listening yet."""
        link = self.schedule(node, target, **more)
        self.now = at(link.start)
        await self.engine.link_runner.tick(self.now)
        self.assertIn(target, self.linked(node))
        self.now = at("20:50")
        return link

    async def poll(self):
        # The demo works out the whole script for every poll, so it gets the part that still matters.
        self.on_air[:] = [burst for burst in self.bursts if -60 < self.now % CYCLE - burst.start < burst.seconds + 60]
        for node in sorted(self.engine._polled(set())):
            await self.engine._record(await self.engine._poll_node(node))

    async def until(self, clock, step=5.0, day=17):
        """Time passes: the nodes are polled every ``step`` seconds and the loop comes round every 10."""
        end = at(clock, day)
        while self.now < end:
            before, self.now = self.now, min(end, self.now + step)
            await self.poll()
            if self.now // 10 > before // 10:
                await self.engine.link_runner.tick(self.now)

    async def ends_at(self, node, target, clock, day=17):
        """The node is on the target up to 10 s before ``clock``, and not after it."""
        before = datetime.fromtimestamp(at(clock, day) - 10)
        await self.until(before.strftime("%H:%M:%S"), day=before.day)
        self.assertIn(target, self.linked(node), "it ended too soon")
        await self.until(clock, day=day)
        self.assertNotIn(target, self.linked(node), "it did not end")

    def told(self, action="scheduled link"):
        """What the log says of the waits and ends, without the commands."""
        return [(row["action"].removeprefix("scheduled link "), row["detail"].removeprefix("Sunday Net · "))
                for row in reversed(self.log.recent()) if row["action"].startswith(action) and "rpt cmd" not in row["detail"]]


class PauseTests(EndCase):
    async def test_a_hub_that_is_quiet_already_lets_go_at_the_end_time(self):
        await self.begin(CANYON, EVENT_1)
        self.talks("20:50", "20:57", EVENT_1, EVENT_GUEST)
        await self.ends_at(CANYON, EVENT_1, "21:00")
        self.assertEqual(self.told(), [("end", "no key-ups on Event 1 for 3 minutes"), ("end", "ended, back on Hub")])

    async def test_the_end_waits_for_three_minutes_without_a_key_up_on_the_hub(self):
        link = await self.begin(CANYON, EVENT_1)
        self.talks("20:50", "21:03", EVENT_1, EVENT_GUEST)
        await self.until("21:02")
        self.assertEqual(self.result(link), "waiting for 3 minutes with no key-ups on Event 1")
        await self.ends_at(CANYON, EVENT_1, "21:06")  # the last key-up ended at 21:02:55
        self.assertEqual(self.told(), [
            ("wait", "waiting for 3 minutes with no key-ups on Event 1"),
            ("end", "no key-ups on Event 1 for 3 minutes"),
            ("end", "ended, back on Hub"),
        ])
        self.assertEqual((set(self.linked(CANYON)), self.flags()), ({HUB}, {}))

    async def test_a_key_up_still_going_on_is_no_pause(self):
        await self.begin(CANYON, EVENT_1)
        self.says("20:57", 400, EVENT_1, EVENT_GUEST)  # to 21:03:40
        await self.ends_at(CANYON, EVENT_1, "21:06:40")

    async def test_a_gap_shorter_than_the_pause_does_not_end_it(self):
        await self.begin(CANYON, EVENT_1)
        self.talks("20:50", "21:05", EVENT_1, EVENT_GUEST)
        self.talks("21:07:40", "21:12", EVENT_1, EVENT_GUEST)  # 2:45 later: whoever held the net is back
        await self.ends_at(CANYON, EVENT_1, "21:15")

    async def test_a_kerchunk_holds_the_end_only_while_it_is_keyed(self):
        await self.begin(CANYON, EVENT_1)
        self.talks("20:50", "20:58", EVENT_1, EVENT_GUEST)  # the last key-up ends at 20:57:55
        self.says("21:00:30", 0.9, CANYON)
        self.says("21:00:59", 1.2, CANYON)  # keyed as the loop comes round at 21:01
        await self.until("21:00:20")
        await self.until("21:01", step=0.4)
        self.assertIn(EVENT_1, self.linked(CANYON))
        await self.until("21:01:10", step=0.4)
        self.assertNotIn(EVENT_1, self.linked(CANYON))

    async def test_traffic_elsewhere_on_the_network_does_not_hold_it(self):
        await self.begin(CANYON, EVENT_1)
        self.talks("20:50", "21:30", HUB, OUTSIDE)
        self.talks("20:50", "21:30", MESA)
        await self.ends_at(CANYON, EVENT_1, "21:00")

    async def test_several_repeaters_leave_in_the_same_pause(self):
        self.schedule(MESA, EVENT_1)
        await self.begin(CANYON, EVENT_1)
        self.talks("20:50", "21:03", MESA)
        await self.ends_at(CANYON, EVENT_1, "21:06")
        self.assertNotIn(EVENT_1, self.linked(MESA))

    async def test_a_node_moved_by_hand_while_it_waits_is_let_go_at_once(self):
        link = await self.begin(CANYON, EVENT_1)
        self.talks("20:50", "21:30", EVENT_1, EVENT_GUEST)
        await self.until("21:03")
        self.drop(CANYON, EVENT_1)
        self.dial(EVENT_2, CANYON)
        self.sent.clear()
        await self.until("21:03:10")
        self.assertEqual((self.sent, self.store.runs()), ([], []))
        self.assertEqual(self.result(link), "Canyon Point had already left Event 1, so it was left on Event 2")

    async def test_a_link_that_was_there_before_is_left_without_a_wait(self):
        self.talks("20:50", "21:30", HUB, OUTSIDE)
        await self.begin(CANYON, HUB)
        await self.until("21:00")
        self.assertEqual(self.store.runs(), [])

    async def test_the_repeater_tile_keeps_the_name_while_it_waits(self):
        await self.begin(EVENT_1, OUTSIDE)
        self.talks("20:50", "21:30", EVENT_1, OUTSIDE)
        await self.until("21:05")
        self.assertEqual(self.engine.link_runner.link_names(), {EVENT_1: {OUTSIDE: "Sunday Net"}})

    async def test_an_end_refused_after_the_pause_does_not_wait_for_another_one(self):
        await self.begin(CANYON, EVENT_1)
        self.on_send = lambda command, local: "Error: try later"
        self.talks("21:00:10", "21:30", CANYON)
        await self.until("21:00:30")
        self.assertIn(EVENT_1, self.linked(CANYON))
        self.on_send = None
        await self.until("21:00:40")
        self.assertNotIn(EVENT_1, self.linked(CANYON))


class EitherSideTests(EndCase):
    """Key-ups from either side of the link hold it for as long as they go on, whatever is linked to what."""

    async def test_a_net_on_the_hub_holds_a_repeater_whose_own_receiver_is_quiet(self):
        await self.begin(CANYON, EVENT_1)
        self.talks("20:50", "21:40", EVENT_1, EVENT_GUEST)  # the last key-up ends at 21:39:55
        await self.ends_at(CANYON, EVENT_1, "21:43")
        self.assertEqual(self.told(), [
            ("wait", "waiting for 3 minutes with no key-ups on Event 1"),
            ("end", "no key-ups on Event 1 for 3 minutes"),
            ("end", "ended, back on Hub"),
        ])

    async def test_so_do_the_repeaters_own_users_after_the_net(self):
        await self.begin(CANYON, EVENT_1)
        self.talks("20:50", "21:05", EVENT_1, EVENT_GUEST)
        self.talks("21:05", "21:20", CANYON)
        await self.ends_at(CANYON, EVENT_1, "21:23")

    async def test_the_outside_node_holds_a_hub(self):
        await self.begin(EVENT_1, OUTSIDE)
        self.talks("20:50", "21:40", EVENT_1, OUTSIDE)
        await self.ends_at(EVENT_1, OUTSIDE, "21:43")
        self.assertIn(("end", "no key-ups on Event 1 for 3 minutes"), self.told())

    async def test_so_do_those_on_the_hub(self):
        self.dial(OTHER, EVENT_1)
        await self.begin(EVENT_1, OUTSIDE)
        self.talks("20:50", "21:20", EVENT_1, OTHER)
        await self.ends_at(EVENT_1, OUTSIDE, "21:23")

    async def test_either_of_two_hubs_of_our_own_holds_the_other(self):
        self.dial(OTHER, EVENT_2)
        await self.begin(HUB, EVENT_2)
        self.talks("20:50", "21:20", EVENT_2, OTHER)
        self.talks("21:20", "21:40", MESA)
        await self.ends_at(HUB, EVENT_2, "21:43")
        self.assertEqual(self.told()[:2], [("wait", "waiting for 3 minutes with no key-ups on Hub and Event 2"),
                                           ("end", "no key-ups on Hub and Event 2 for 3 minutes")])

    async def test_the_hub_a_partner_hub_visits_holds_it(self):
        await self.begin(PARTNER_HUB, HUB)
        self.talks("20:50", "21:40", HUB, OUTSIDE)
        await self.ends_at(PARTNER_HUB, HUB, "21:43")

    async def test_a_partner_hub_holds_the_hub_linked_to_it(self):
        await self.begin(HUB, PARTNER_HUB)
        self.talks("20:50", "21:40", PARTNER)
        await self.ends_at(HUB, PARTNER_HUB, "21:43")

    async def test_a_repeater_that_is_not_answering_is_heard_on_the_hub(self):
        await self.begin(CANYON, EVENT_1)
        self.talks("20:50", "21:14", CANYON)
        poll = self.engine._poll_node

        async def silent(node):
            return {"node": node, "online": False, "conns": []} if node == CANYON else await poll(node)

        self.engine._poll_node = silent
        await self.ends_at(CANYON, EVENT_1, "21:17")


class OutsideRepeaterTests(EndCase):
    control = "direct"

    async def test_the_outside_node_holds_a_repeater(self):
        await self.begin(CANYON, STATEWIDE)
        self.talks("20:50", "21:40", CANYON, STATEWIDE)
        await self.ends_at(CANYON, STATEWIDE, "21:43")
        self.assertEqual(self.told()[0], ("wait", "waiting for 3 minutes with no key-ups on Canyon Point"))
        self.assertEqual(set(self.linked(CANYON)), {HUB})

    async def test_so_do_its_own_users(self):
        await self.begin(CANYON, STATEWIDE)
        self.talks("20:50", "21:10", CANYON)
        await self.ends_at(CANYON, STATEWIDE, "21:13")


class ForcedTests(EndCase):
    async def held(self, node=CANYON, target=EVENT_1, **more):
        """A window whose own users never stop talking."""
        link = await self.begin(node, target, **more)
        self.talks("20:50", "23:59", CANYON)
        return link

    async def test_three_hours_after_the_end_time_it_goes_whoever_is_talking(self):
        await self.held()
        await self.ends_at(CANYON, EVENT_1, "00:00", day=18)
        self.assertEqual([action for action, _ in self.told()], ["wait", "end", "end"])
        self.assertIn(("end", "forced: no pause came within 180 minutes"), self.told())

    async def test_a_minute_before_another_scheduled_link_on_the_hub_starts(self):
        self.schedule(MESA, EVENT_1, "21:07", "22:00", name="Late Net")
        await self.held()
        await self.ends_at(CANYON, EVENT_1, "21:06")
        [(_, why)] = [told for told in self.told() if "forced" in told[1]]
        self.assertRegex(why, r'^forced: "Late Net" starts Sun Jan 17, 21:07')
        await self.until("21:07")
        self.assertIn(EVENT_1, self.linked(MESA))

    async def test_a_minute_before_another_one_of_the_same_repeater(self):
        self.schedule(CANYON, EVENT_2, "21:30", "22:00", name="Late Net")
        await self.held()
        await self.ends_at(CANYON, EVENT_1, "21:29")

    async def test_next_weeks_a_paused_and_an_unrelated_one_do_not_force_it(self):
        paused = self.schedule(CANYON, EVENT_2, "21:05", "22:00", name="Paused")
        self.store.set_enabled(paused.id, False, self.now)
        self.schedule(CANYON, EVENT_2, "21:05", "22:00", name="Monday", days=[0])
        self.schedule(MESA, EVENT_2, "21:05", "22:00", name="Elsewhere")
        await self.held()
        await self.until("21:08")
        self.assertIn(EVENT_1, self.linked(CANYON))

    def action(self, action, node, clock, target="", **more):
        return self.engine.schedule.add(Job(node=node, action=action, at=clock, days=[SUNDAY], owner="ada", target=target, **more))

    async def test_a_minute_before_a_scheduled_action_that_changes_links_there(self):
        for action, node, target, named in (
            ("move", MESA, EVENT_1, "Link to Event 1 on Mesa Peak"),
            ("remove", EVENT_1, MESA, "Remove from hub Mesa Peak on Event 1"),
            ("connect", EVENT_1, OTHER, f"Connect {OTHER} on Event 1"),
            ("disconnect", CANYON, HUB, "Disconnect Hub on Canyon Point"),
            ("disconnect_all", EVENT_1, "", "Disconnect all on Event 1"),
        ):
            with self.subTest(action):
                self.now = at("19:00")
                job = self.action(action, node, "21:07", target)
                link = await self.held(name=action)
                await self.ends_at(CANYON, EVENT_1, "21:06")
                self.assertIn(f"forced: the scheduled {named} runs Sun Jan 17, 21:07", " ".join(self.details()))
                self.engine.schedule.delete(job.id)
                self.store.delete(link.id)
                self.bursts.clear()

    async def test_an_announcement_a_paused_action_and_one_elsewhere_do_not_force_it(self):
        self.action("play", EVENT_1, "21:05", sound="id")
        self.action("command", EVENT_1, "21:05", template="rpt cmd @ status 12")
        self.action("move", MESA, "21:05", EVENT_2)
        paused = self.action("move", MESA, "21:05", EVENT_1)
        self.engine.schedule.set_enabled(paused.id, False)
        await self.held()
        await self.until("21:08")
        self.assertIn(EVENT_1, self.linked(CANYON))

    async def test_back_to_back_the_end_does_not_wait_and_the_next_one_starts_on_time(self):
        self.schedule(CANYON, EVENT_2, "21:00", "22:00", name="Second")
        await self.held()
        await self.until("20:59:50")
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})
        await self.until("21:00")
        self.assertEqual((set(self.linked(CANYON)), self.flags()), ({EVENT_2}, {}))
        self.assertTrue(any('forced: "Second" starts' in detail for detail in self.details()))

    async def test_back_to_back_holds_when_the_loop_comes_round_late(self):
        self.schedule(CANYON, EVENT_2, "21:00", "22:00", name="Second")
        await self.held()
        await self.until("20:59:50")
        self.now = at("21:01:30")
        await self.poll()
        await self.engine.link_runner.tick(self.now)
        self.assertEqual((set(self.linked(CANYON)), self.flags()), ({EVENT_2}, {}))

    async def test_an_action_at_the_end_time_runs_after_the_end(self):
        job = self.action("move", CANYON, "21:00", EVENT_2)
        await self.held()
        await self.until("20:59:50")
        self.now = at("21:00")
        await self.poll()
        self.engine.tick_scheduled_links()
        await self.engine.run_due(datetime.fromtimestamp(self.now))
        self.assertIn("Linked Canyon Point to Event 2", self.engine.schedule.get(job.id).last_result)
        self.assertEqual((set(self.linked(CANYON)), self.store.runs(), self.flags()), ({EVENT_2}, [], {}))


class RestartTests(EndCase):
    async def test_silence_from_before_the_dashboard_listened_is_no_pause(self):
        await self.begin(CANYON, EVENT_1)
        await self.until("20:59:50")
        await self.restart()
        # Three minutes from when its polls began, at the first loop after the restart.
        await self.ends_at(CANYON, EVENT_1, "21:03:10")

    async def test_the_wait_goes_on_and_nothing_is_told_twice(self):
        await self.begin(CANYON, EVENT_1)
        self.talks("20:50", "21:20", EVENT_1, EVENT_GUEST)
        await self.until("21:05")
        await self.restart()
        await self.until("21:11")
        self.assertEqual([action for action, _ in self.told()], ["wait"])
        self.now = at("21:30")
        await self.restart()
        await self.ends_at(CANYON, EVENT_1, "21:33:20")  # silence, heard anew

    async def test_a_run_saved_while_it_listened_only_locally_waits_for_a_pause_like_any_other(self):
        link = await self.begin(CANYON, EVENT_1)
        self.talks("20:50", "21:40", EVENT_1, EVENT_GUEST)
        await self.until("21:15")
        run, = self.store.runs()
        run.phase = "waiting locally"  # as 1.2.0 and before saved it
        self.store.save(run)
        await self.restart()
        self.assertEqual([run.as_dict()["waiting"] for run in self.store.runs()], [True])
        await self.ends_at(CANYON, EVENT_1, "21:43")
        self.assertEqual([action for action, _ in self.told()], ["wait", "end", "end"])
        self.assertEqual((self.result(link), self.flags()), ("ended, back on Hub", {}))

    async def test_back_after_the_limit_it_goes_at_once(self):
        await self.begin(CANYON, EVENT_1)
        self.talks("20:50", "21:30", CANYON)
        await self.until("21:05")
        self.now = at("00:10", 18)
        self.says("00:09", 120, CANYON, day=18)
        await self.restart()
        await self.until("00:10:10", day=18)
        self.assertEqual(set(self.linked(CANYON)), {HUB})

    async def test_a_node_that_stops_answering_is_not_taken_for_quiet(self):
        await self.begin(CANYON, EVENT_1)
        await self.until("20:59")
        poll = self.engine._poll_node

        async def silent(node):
            return {"node": node, "online": False, "conns": []} if node == EVENT_1 else await poll(node)

        self.engine._poll_node = silent
        await self.until("21:03")
        self.assertIn(EVENT_1, self.linked(CANYON))
        self.engine._poll_node = poll
        await self.ends_at(CANYON, EVENT_1, "21:06:10")


class PollingTests(EndCase):
    async def test_polls_that_land_while_the_loop_reads_the_links_do_not_look_like_a_break(self):
        await self.begin(CANYON, EVENT_1)
        await self.until("20:59:50")
        read = self.engine.verbs.links_now

        async def slow(node, *sure_of):
            # Reading the links of a real node takes a moment, and its polls go on meanwhile.
            for polled in self.engine.network.nodes():
                self.engine.ear.polled({"node": polled, "online": True}, at("21:00") + 0.2)
            return await read(node, *sure_of)

        self.engine.verbs.links_now = slow
        await self.until("21:00")
        self.assertNotIn(EVENT_1, self.linked(CANYON))

    async def test_with_last_heard_off_and_no_page_open_the_nodes_are_polled_only_around_an_end(self):
        everyone = set(self.engine.network.nodes())
        await self.begin(CANYON, EVENT_1)
        self.talks("20:50", "21:03", EVENT_1, EVENT_GUEST)
        await self.until("20:56")
        self.assertEqual(self.engine._polled(set()), set())
        await self.until("20:57")
        self.assertEqual(self.engine._polled(set()), everyone)
        await self.until("21:04")
        self.assertEqual(self.engine._polled(set()), everyone)
        await self.until("21:06:10")
        self.assertEqual(self.engine._polled(set()), set())


class RecordingTests(PauseTests):
    """The same with Last heard on: its own polls and key-ups are used."""

    def start_service(self):
        super().start_service()
        self.engine.history = HistoryStore(self.data / "history.db")
        patch = mock.patch("asl_rm.monitor.time.time", lambda: self.now)
        patch.start()
        self.addCleanup(patch.stop)


class DialogTests(EndCase, SiteCase):
    async def test_the_dialog_is_told_that_a_run_waits(self):
        await self.begin(CANYON, EVENT_1)
        self.talks("20:50", "21:30", EVENT_1, EVENT_GUEST)
        for clock, waiting in (("20:59", False), ("21:02", True)):
            await self.until(clock)
            _, listed = await self.call("GET")
            self.assertEqual([run["waiting"] for run in listed["running"]], [waiting], clock)


class SettingTests(unittest.TestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "asl-rm.ini"
            path.write_text(text)
            settings = load_settings(path)
            return settings.end_pause_minutes, settings.end_limit_minutes

    def test_the_defaults_and_the_settings(self):
        with self.assertNoLogs("asl_rm", "WARNING"):
            self.assertEqual(self.load("[server]\n"), (3, 180))
            self.assertEqual(self.load("[scheduled_links]\nend_pause_minutes = 1.5\nend_limit_minutes = 30\n"), (1.5, 30))

    def test_the_old_local_setting_is_ignored_with_one_line_in_the_log(self):
        for value in ("20", "soon"):
            with self.subTest(value), self.assertLogs("asl_rm", "WARNING") as logs:
                self.assertEqual(self.load(f"[scheduled_links]\nend_pause_minutes = 1\nend_local_minutes = {value}\n"
                                           "end_limit_minutes = 30\n"), (1, 30))
            self.assertEqual(len(logs.output), 1)
            self.assertIn("[scheduled_links] ignoring end_local_minutes", logs.output[0])

    def test_bad_values_warn_and_keep_the_default(self):
        for value in ("0", "-1", "nan", "inf", "soon"):
            with self.subTest(value), self.assertLogs("asl_rm", "WARNING") as logs:
                self.assertEqual(self.load(f"[scheduled_links]\nend_pause_minutes = {value}\n"), (3, 180))
            self.assertIn("[scheduled_links] end_pause_minutes", logs.output[0])


class ShortTimesTests(EndCase):
    def start_service(self):
        short = partial(Settings, end_pause_minutes=0.5, end_limit_minutes=5.0)
        with mock.patch("test_scheduled_links.Settings", short):
            super().start_service()

    async def test_the_settings_are_what_an_end_goes_by(self):
        await self.begin(CANYON, EVENT_1)
        self.talks("20:50", "21:30", EVENT_1, EVENT_GUEST)
        await self.ends_at(CANYON, EVENT_1, "21:05")
        self.assertEqual([text for _, text in self.told()][:2], [
            "waiting for 30 seconds with no key-ups on Event 1",
            "forced: no pause came within 5 minutes",
        ])


class NoRolesTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_site_without_roles_polls_and_hears_as_before(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            settings = Settings(demo=True, data_dir=data)
            settings.nodes = [NodeConfig(node="1998", host="demo", port=0, user="demo", password="")]
            auth = AuthStore(data / "asl-rm.db")
            engine = Engine(settings, auth, NodeDirectory(data / "a.txt", data / "b.txt", "", 15), None, None,
                            ScheduleStore(data / "schedule.db"), scheduled_links=ScheduledLinkStore(data / "scheduled_links.db"))
            engine.schedule.add(Job(node="1998", action="disconnect", at="21:00", days=list(range(7)), owner="ada", target="1999"))
            await engine.link_runner.tick(at("21:00"))
            await engine._record({"node": "1998", "online": True, "rx_keyed": True, "conns": []})
            self.assertEqual((engine._polled(set()), engine._polled({"1998"}), engine.keys.open), (set(), {"1998"}, {}))
            await asyncio.wait_for(engine.run_due(datetime.fromtimestamp(at("21:00"))), 5)
            self.assertIn("skipped: the account ada was removed", engine.schedule.jobs()[0].last_result)
            await engine.close()
            auth.close()


if __name__ == "__main__":
    unittest.main()
