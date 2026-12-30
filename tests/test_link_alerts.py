"""Scheduled link alerts (fork feature, #151): what plays where, when, and who hears it.

The demo network notes every sound a node is told to play, and works out from its own links who heard it. Time is the
tests' own here too: a wait takes no real time, and the node whose wait is over first goes on first.
"""

import asyncio
import json
import sqlite3
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from test_scheduled_link_end import EndCase
from test_scheduled_links import (
    CANYON, EVENT_1, EVENT_2, EVENT_GUEST, HUB, MESA, OTHER, OUTSIDE, PARTNER, PARTNER_HUB, RIDGE, SUNDAY, SiteCase, at,
)

from asl_rm import demo, demo_network
from asl_rm.astdb import NodeDirectory
from asl_rm.config import NodeConfig, Settings, load_settings
from asl_rm.demo_network import LiveLinks
from asl_rm.link_alert_player import OwnAsterisk
from asl_rm.link_alerts import AFTER, ALERTS, BEFORE, GOING_BACK, OFF, SOUND, TEXT, AlertWords, LinkForm, Say, load, within
from asl_rm.message_schedule import MessageSchedules
from asl_rm.messages import Message, Messages, MessageStore
from asl_rm.monitor import Engine
from asl_rm.schedule import Job
from asl_rm.scheduled_links import ScheduledLink, ScheduledLinkStore
from asl_rm.sounds import SoundError, Sounds
from asl_rm.wording import NodeWords, OnAir

JOINS = '"Sunday Net starts at 7:45 PM. This repeater will be linked to Event 1."'
LEAVES = '"Sunday Net is ending here. This repeater is leaving Event 1 now."'
LEFT = '"Sunday Net has ended here. This repeater is no longer linked to Event 1."'


class DemoPlayTests(unittest.TestCase):
    """What the demo network notes of a playback command."""

    def setUp(self):
        self.links = LiveLinks(mute=frozenset({EVENT_2}))
        self.links.links = [link for link in self.links.links if link.window is None]

    def send(self, command, local):
        return demo.command_result(command, local, self.links, 1000.0)

    def heard(self):
        return [(play.node, play.links, play.sound, set(play.heard_by)) for play in self.links.plays]

    def test_a_local_play_stays_on_the_node_and_one_to_the_links_goes_all_the_way(self):
        self.assertTrue(self.send(f"rpt localplay {HUB} /tts/a", HUB).startswith("OK"))
        self.assertTrue(self.send(f"rpt playback {EVENT_1} /tts/b", EVENT_1).startswith("OK"))
        self.links.links.append(demo_network.Link(EVENT_1, HUB))
        self.send(f"rpt playback {HUB} /tts/c", HUB)
        self.assertEqual(self.heard(), [
            (HUB, False, "/tts/a", set()), (EVENT_1, True, "/tts/b", {EVENT_GUEST}),
            (HUB, True, "/tts/c", {RIDGE, MESA, CANYON, OUTSIDE, OTHER, "N0APP", EVENT_1, EVENT_GUEST}),
        ])

    def test_a_node_that_cannot_play_refuses_but_still_links(self):
        self.assertEqual(self.send(f"rpt playback {EVENT_2} /tts/a", EVENT_2), demo_network.REFUSED)
        self.assertEqual(self.send(f"rpt localplay {RIDGE} /tts/a", RIDGE), demo_network.REFUSED)  # a read-only login
        self.assertTrue(self.send(f"rpt cmd {EVENT_2} ilink 13 {OTHER}", EVENT_2).startswith("OK"))
        self.assertEqual(self.heard(), [])


class AlertCase(EndCase):
    """Links with their standard alerts, on repeaters that can play (control = direct)."""

    control = "direct"

    def start_service(self):
        super().start_service()
        self.sleepers = []
        self.engine.link_alerts.monotonic = lambda: self.now
        self.engine.link_alerts.sleep = self.sleep
        self.on_air[:] = self.bursts

    async def sleep(self, seconds):
        until = self.now + seconds
        self.sleepers.append(until)
        try:
            while True:
                for _ in range(30):
                    await asyncio.sleep(0)
                if self.now < until <= min(self.sleepers):
                    self.now = until
                if self.now >= until:
                    return
        finally:
            self.sleepers.remove(until)

    def schedule(self, node, target, start="19:45", end="21:00", **more):
        more.setdefault("alerts", load(""))
        return super().schedule(node, target, start, end, **more)

    async def tick(self, clock, day=17):
        self.on_air[:] = self.bursts
        await super().tick(clock, day)

    def heard(self):
        """Each sound played: when, on which node, on itself or to its links, and who heard it there."""
        return [(self.clock(play.at), play.node, "links" if play.links else "local", set(play.heard_by))
                for play in self.links.plays]

    @staticmethod
    def clock(moment):
        seconds = round(moment - at("00:00"))
        return f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}"

    def alerts(self):
        """What the action log says of them: node, result and words."""
        return [(row["node"], row["result"], row["detail"].removeprefix("Sunday Net · "))
                for row in reversed(self.log.recent()) if row["action"] == "scheduled link alert"]

    def log_order(self):
        return [row["action"].removeprefix("scheduled link ") for row in reversed(self.log.recent())]

    async def linked_for_a_while(self, node, target, **more):
        """Run the start without its warning."""
        link = self.schedule(node, target, **more)
        self.store.warned(link.id, at("19:45"))
        await self.tick("19:45")
        self.assertIn(target, self.linked(node))
        self.links.plays.clear()
        return link


class RepeaterTests(AlertCase):
    async def test_a_repeater_is_warned_before_the_start_and_the_drop_and_told_after_on_its_own_rf_only(self):
        self.schedule(CANYON, EVENT_1)
        await self.tick("19:41:50")
        self.assertEqual((self.heard(), self.alerts()), ([], []))
        await self.tick("19:42:10")  # got ready now, played when it is due
        self.assertEqual(self.heard(), [("19:43:02", CANYON, "local", set())])
        await self.tick("19:45")
        self.assertIn(EVENT_1, self.linked(CANYON))
        await self.tick("21:00")
        self.assertEqual(set(self.linked(CANYON)), {HUB})
        self.assertEqual([play[1:] for play in self.heard()], [(CANYON, "local", set())] * 3)
        self.assertEqual(self.alerts(), [
            (CANYON, "done", f"warning before the start: played {JOINS}"),
            (CANYON, "done", f"warning before it goes back: played {LEAVES}"),
            (CANYON, "done", f"confirmation that it has left: played {LEFT}"),
        ])
        # Why it ends, the warning, the drop, the old link, that it is over, the confirmation.
        self.assertEqual(self.log_order(), ["alert", "start", "end", "alert", "end", "restore", "end", "alert"])
        self.assertEqual(self.flags(), {})

    async def test_the_drop_waits_until_the_warning_is_over(self):
        await self.linked_for_a_while(CANYON, EVENT_1)
        dropped = []
        self.on_send = lambda command, local: dropped.append(self.now) if "ilink 11" in command else None
        await self.tick("21:00")
        warned = self.links.plays[0].at
        self.assertGreater(dropped[0] - warned, len(LEAVES) / 14)
        self.assertLess(dropped[0] - warned, 12)
        self.assertGreater(self.links.plays[1].at, dropped[0])

    async def test_a_repeater_on_an_outside_node_plays_on_its_own_rf(self):
        self.schedule(CANYON, OUTSIDE)
        await self.tick("19:43")
        await self.tick("19:45")
        await self.tick("21:00")
        self.assertEqual([play[1:] for play in self.heard()], [(CANYON, "local", set())] * 3)

    async def test_an_alert_waits_until_nobody_is_keyed(self):
        self.says("19:42:50", 40, CANYON)  # to 19:43:30
        self.schedule(CANYON, EVENT_1)
        await self.tick("19:43")
        self.assertEqual(self.heard(), [("19:43:32", CANYON, "local", set())])

    async def test_several_repeaters_are_each_told(self):
        for repeater in (RIDGE, MESA, CANYON):
            self.schedule(repeater, EVENT_1)
        await self.tick("19:43")
        self.assertEqual({play[1] for play in self.heard()}, {RIDGE, MESA, CANYON})

    async def test_a_node_already_on_the_target_is_told_nothing(self):
        self.schedule(CANYON, HUB)
        await self.tick("19:43")
        await self.tick("19:45")
        await self.tick("21:00")
        self.assertEqual((self.heard(), self.alerts()), (
            [], [(CANYON, "refused", "warning before the start: skipped: Canyon Point is on Hub already")]))

    async def test_a_start_that_fails_gets_no_confirmation(self):
        self.schedule(CANYON, EVENT_1)
        await self.tick("19:43")
        self.links.connect_seconds = 1e6
        await self.tick("19:45")
        await self.tick("21:00")
        self.assertEqual(len(self.heard()), 1)


    async def test_a_start_that_is_taken_back_later_gets_no_confirmation(self):
        link = self.schedule(EVENT_2, OUTSIDE)
        self.store.warned(link.id, at("19:45"))
        self.links.connect_seconds = 1e6
        refusals = ["Error: busy"]
        self.on_send = lambda command, local: refusals.pop() if "ilink 11" in command and refusals else None
        await self.tick("19:45")
        self.assertEqual((self.linked(EVENT_2), self.heard(), self.alerts()), ({}, [], []))


class HubTests(AlertCase):
    """A hub plays to its links, and an outside node it dialed, or one of those hubs dialed, must never hear it."""

    async def test_a_hub_warns_its_links_before_it_dials_and_confirms_once_the_outside_node_is_gone(self):
        self.drop(MESA, HUB)
        self.dial(MESA, EVENT_2)
        self.dial(OTHER, EVENT_2)  # it called in, so it is the hub's own user
        self.schedule(EVENT_2, OUTSIDE)
        await self.tick("19:43")
        await self.tick("19:45")
        self.assertIn(OUTSIDE, self.linked(EVENT_2))
        await self.tick("21:00")
        self.assertEqual(self.heard(), [("19:43:02", EVENT_2, "links", {MESA, OTHER}),
                                        ("21:00:02", EVENT_2, "links", {MESA, OTHER})])
        self.assertEqual(self.alerts(), [
            (EVENT_2, "done", 'warning before the start: played '
                              '"Sunday Net starts at 7:45 PM. Event 2 will be linked to node 1 9 8 1."'),
            (EVENT_2, "done", 'confirmation that it has left: played '
                              '"Sunday Net has ended here. Event 2 is no longer linked to node 1 9 8 1."')])

    async def test_an_outside_node_the_start_will_drop_does_not_hear_the_warning(self):
        self.schedule(EVENT_1, OUTSIDE)
        await self.tick("19:43")
        self.assertEqual((self.heard(), self.alerts(), self.flags()), ([], [
            (EVENT_1, "refused", f"warning before the start: skipped: {EVENT_GUEST} would hear it: Event 1 is linked to it"),
        ], {}))
        await self.tick("19:45")
        self.assertIn(OUTSIDE, self.linked(EVENT_1))

    async def test_the_confirmation_is_over_before_an_old_outside_link_is_made_again(self):
        await self.linked_for_a_while(EVENT_1, OUTSIDE)
        sent = []
        self.on_send = lambda command, local: sent.append((self.now, command)) if "ilink" in command else None
        await self.tick("21:00")
        (dropped, drop), (restored, restore) = sent
        self.assertEqual((drop, restore), (f"rpt cmd {EVENT_1} ilink 11 {OUTSIDE}", f"rpt cmd {EVENT_1} ilink 13 {EVENT_GUEST}"))
        play, = self.links.plays
        self.assertEqual(play.heard_by, frozenset())
        self.assertGreaterEqual(play.at, dropped)
        self.assertGreater(restored - play.at, len("Sunday Net has ended here. Event 1 is no longer linked to node 1 9 8 1.") / 14)
        self.assertEqual(set(self.linked(EVENT_1)), {EVENT_GUEST})

    async def test_an_outside_node_dialed_by_hand_during_the_window_does_not_hear_the_confirmation(self):
        await self.linked_for_a_while(EVENT_2, OUTSIDE)
        self.dial(EVENT_2, OTHER)
        await self.tick("21:00")
        self.assertEqual(self.heard(), [])
        self.assertIn(f"skipped: {OTHER} would hear it", self.alerts()[0][2])
        self.assertNotIn(OUTSIDE, self.linked(EVENT_2))

    async def test_an_outside_node_further_along_is_found(self):
        for caller, callee, who in ((EVENT_1, EVENT_2, "Event 1"), (EVENT_2, EVENT_1, "Event 1")):
            with self.subTest(caller=caller):
                self.dial(caller, callee)
                self.schedule(EVENT_2, OUTSIDE) if caller == EVENT_1 else None
                self.store._db.execute("UPDATE links SET warned = NULL")
                await self.tick("19:43")
                self.assertEqual(self.heard(), [])
                self.assertIn(f"skipped: {EVENT_GUEST} would hear it: {who} is linked to it", self.alerts()[-1][2])
                self.drop(caller, callee)

    async def test_an_outside_node_dialed_by_a_repeater_in_the_hub_is_found(self):
        self.dial(CANYON, OTHER)
        self.drop(OTHER, HUB)
        self.schedule(HUB, EVENT_2)
        await self.tick("19:43")
        self.assertEqual(self.heard(), [])
        self.assertIn(f"{OTHER} would hear it: Canyon Point is linked to it", self.alerts()[0][2])

    async def test_a_link_whose_dialer_is_not_known_counts_as_dialed(self):
        self.dial(OTHER, EVENT_2)
        poll = self.engine._poll_node

        async def vague(node):
            snapshot = await poll(node)
            return {**snapshot, "conns": [{**conn, "direction": ""} for conn in snapshot["conns"]]}

        self.engine._poll_node = vague
        self.schedule(EVENT_2, OUTSIDE)
        await self.tick("19:43")
        self.assertEqual(self.heard(), [])
        self.assertIn("who dialed isn't known", self.alerts()[0][2])

    def silence(self, silent):
        poll = self.engine._poll_node

        async def read(node):
            return {"node": node, "online": False, "conns": []} if node == silent else await poll(node)

        self.engine._poll_node = read

    async def test_a_linked_node_that_cannot_be_read_leaves_it_unplayed(self):
        self.silence(CANYON)
        self.schedule(HUB, EVENT_2)
        await self.tick("19:43")
        self.assertEqual(self.heard(), [])
        self.assertIn("who would hear it isn't known: Canyon Point isn't answering", self.alerts()[0][2])

    async def test_a_link_still_trying_to_reach_a_dead_repeater_does_not_silence_the_hub(self):
        self.drop(CANYON, HUB)
        self.dial(HUB, CANYON, made=at("19:00"), connecting=1e6)
        self.silence(CANYON)
        self.schedule(HUB, EVENT_2)
        await self.tick("19:43")
        self.assertEqual(len(self.heard()), 1)

    async def test_two_hubs_and_a_partner_hub_play_to_their_links_too(self):
        self.schedule(EVENT_2, HUB, name="Joined")
        await self.tick("19:43")
        await self.tick("19:45")
        await self.tick("21:00")
        self.store.delete(1)
        self.schedule(PARTNER_HUB, HUB, "22:00", "23:00", name="Visit")
        await self.tick("21:58")
        await self.tick("22:00")
        await self.tick("23:00")
        partners = {PARTNER, "1985"}
        self.assertEqual([play[1:] for play in self.heard()], [
            (EVENT_2, "links", set()), (EVENT_2, "links", set()),
            (PARTNER_HUB, "links", partners), (PARTNER_HUB, "links", partners)])

    async def test_nobody_can_link_a_node_that_hears_it_while_it_plays(self):
        self.dial(EVENT_2, HUB)
        self.drop(EVENT_1, EVENT_GUEST)
        self.schedule(EVENT_2, EVENT_1)
        verbs = self.engine.verbs
        refused = []
        sleep = self.engine.link_alerts.sleep

        async def by_hand(seconds):
            if self.links.plays and not refused:
                outcome = await asyncio.gather(
                    verbs.carry_out(lambda: verbs.link(HUB, "1234"), "ada"), return_exceptions=True)
                refused.append(str(outcome[0]))
            await sleep(seconds)

        self.engine.link_alerts.sleep = by_hand
        await self.tick("19:43")
        self.assertEqual(refused, ["a change to Hub is still running"])
        self.assertEqual((await verbs.carry_out(lambda: verbs.link(HUB, "1234"), "ada")).ok, True)  # and after it, again

    async def test_it_does_not_begin_just_before_a_hub_that_hears_it_dials_out(self):
        self.dial(EVENT_2, HUB)
        self.drop(EVENT_1, EVENT_GUEST)
        self.schedule(EVENT_2, EVENT_1)
        other = self.schedule(HUB, OUTSIDE.replace("1981", "1234"), "19:43", "19:44", name="Other")
        self.store.warned(other.id, at("19:43"))
        await self.tick("19:42:50")  # waits out the start of the other, then finds its node
        self.assertEqual(self.heard(), [])
        self.assertIn('"Other" starts', self.alerts()[-1][2])


class OnTimeTests(AlertCase):
    """No link change waits for an alert longer than it may, and none plays late or twice."""

    async def test_a_node_that_stays_busy_starts_on_time_and_is_not_warned_late(self):
        self.says("19:42", 400, CANYON)
        self.schedule(CANYON, EVENT_1)
        await self.tick("19:43")
        self.assertLess(self.now, at("19:45"))
        self.assertIn("skipped: Canyon Point stayed busy", self.alerts()[0][2])
        await self.tick("19:45")
        self.assertIn(EVENT_1, self.linked(CANYON))
        self.assertEqual((self.heard(), len(self.alerts())), ([], 1))

    async def test_a_pause_too_short_before_the_start_is_not_used(self):
        self.says("19:42", 170, CANYON)  # to 19:44:50
        self.schedule(CANYON, EVENT_1)
        await self.tick("19:43")
        self.assertEqual(self.heard(), [])

    async def test_a_start_goes_ahead_while_a_warning_is_still_being_made(self):
        self.schedule(CANYON, EVENT_1)
        never = asyncio.Event()
        self.engine.sounds.speak = lambda *_: never.wait()
        self.engine.link_alerts.sleep = lambda seconds: asyncio.Event().wait()  # hangs, whatever the time
        self.now = at("19:43")
        warning = asyncio.create_task(self.engine.link_runner.tick(self.now))
        await asyncio.sleep(0.05)
        self.now = at("19:45")
        await asyncio.wait_for(self.engine.link_runner.tick(self.now), 5)
        self.assertIn(EVENT_1, self.linked(CANYON))
        warning.cancel()

    async def test_slow_speech_holds_the_end_up_for_half_a_minute_at_most(self):
        await self.linked_for_a_while(CANYON, EVENT_1)
        never = asyncio.Event()
        self.engine.sounds.speak = lambda *_: never.wait()
        dropped = []
        self.on_send = lambda command, local: dropped.append(self.now) if "ilink 11" in command else None
        await self.tick("21:00")
        self.assertLessEqual(dropped[0] - at("21:00"), 31)
        self.assertEqual(set(self.linked(CANYON)), {HUB})
        self.assertEqual([result for _node, result, _text in self.alerts()], ["refused", "refused"])
        self.assertIn("it wasn't ready in time", self.alerts()[0][2])

    async def test_someone_talking_after_the_pause_holds_the_end_up_for_half_a_minute_at_most(self):
        await self.linked_for_a_while(CANYON, EVENT_1)
        self.says("20:59:59", 600, CANYON)
        dropped = []
        self.on_send = lambda command, local: dropped.append(self.now) if "ilink 11" in command else None
        await self.tick("21:00")
        self.assertLessEqual(dropped[0] - at("21:00"), 31)
        self.assertIn("Canyon Point stayed busy for 30 seconds", self.alerts()[0][2])

    async def test_what_starts_at_the_end_time_finds_the_links_put_back_at_once(self):
        await self.linked_for_a_while(CANYON, EVENT_1)
        self.schedule(CANYON, EVENT_2, "21:00", "22:00", name="Next", alerts={which: Say(OFF) for which in load("")})
        sent = []
        self.on_send = lambda command, local: sent.append(self.now) if "ilink" in command else None
        await self.tick("21:00")
        self.assertEqual(set(self.linked(CANYON)), {EVENT_2})
        self.assertLess(sent[-1] - at("21:00"), 1)
        self.assertEqual(self.heard(), [])
        self.assertIn('skipped: there was no time for it before "Next" starts', self.alerts()[0][2])

    async def test_a_scheduled_action_at_the_end_time_counts_the_same(self):
        await self.linked_for_a_while(EVENT_2, OUTSIDE)
        self.engine.schedule.add(Job(node=EVENT_2, action="connect", at="21:00", days=[SUNDAY], owner="ada", target=OTHER))
        await self.tick("21:00")
        self.assertEqual((self.heard(), self.linked(EVENT_2)), ([], {}))
        self.assertLess(self.now - at("21:00"), 1)

    async def test_with_half_a_minute_to_go_before_the_next_start_there_is_time(self):
        await self.linked_for_a_while(CANYON, EVENT_1)
        self.schedule(CANYON, EVENT_2, "21:01", "22:00", name="Next")
        await self.tick("21:00")
        self.assertEqual(self.heard()[0][:2], ("21:00:02", CANYON))
        self.assertIn(HUB, self.linked(CANYON))
        self.assertLess(self.links.plays[-1].at, at("21:00:50"))

    async def test_an_end_forced_by_the_next_start_has_its_warning_in_a_gap(self):
        await self.begin(CANYON, EVENT_1, alerts=load(""))
        self.schedule(MESA, EVENT_1, "21:20", "22:00", name="Next", alerts={which: Say(OFF) for which in load("")})
        self.links.plays.clear()
        self.talks("20:50", "21:40", EVENT_1, EVENT_GUEST)
        await self.until("21:19")
        self.assertEqual(set(self.linked(CANYON)), {HUB})
        self.assertIn(f"played {LEAVES}", self.alerts()[0][2])
        self.assertTrue(self.heard()[0][0].startswith("21:19:"))

    async def at_the_limit(self):
        """The link has been up for 3 hours after its end, and goes. Returns when it was dropped."""
        self.on_air[:] = self.bursts
        self.now = at("00:00", 18)
        run, = self.store.runs()
        run.phase = "waiting"
        self.store.save(run)
        dropped = []
        self.on_send = lambda command, local: dropped.append(self.now) if "ilink 11" in command else None
        await self.engine.link_runner.tick(self.now)
        self.assertEqual(set(self.linked(CANYON)), {HUB})
        return dropped[0]

    async def test_at_the_ends_limit_the_warning_plays_in_a_gap_too(self):
        await self.linked_for_a_while(CANYON, EVENT_1)
        self.says("23:50", 612, CANYON)  # to 12 seconds past the limit
        dropped = await self.at_the_limit()
        self.assertIn(f"played {LEAVES}", self.alerts()[0][2])
        self.assertTrue(at("00:00:12", 18) <= self.links.plays[0].at < dropped, self.heard())

    async def test_with_no_gap_at_the_limit_it_is_skipped_and_the_link_goes_after_half_a_minute(self):
        await self.linked_for_a_while(CANYON, EVENT_1)
        self.says("20:30", 13000, CANYON)
        self.assertLessEqual(await self.at_the_limit() - at("00:00", 18), 31)
        self.assertIn("skipped: Canyon Point stayed busy for 30 seconds", self.alerts()[0][2])

    async def test_a_warning_is_not_played_again_after_a_restart(self):
        self.schedule(CANYON, EVENT_1)
        await self.tick("19:43")
        await self.restart()
        await self.tick("19:43:30")
        self.assertEqual((len(self.heard()), len(self.alerts())), (1, 1))
        await self.tick("19:43", day=24)
        self.assertEqual(len(self.heard()), 2)  # but the next week's is

    async def test_a_restart_before_it_played_still_plays_it(self):
        self.schedule(CANYON, EVENT_1)
        await self.restart()
        await self.tick("19:43:40")
        self.assertEqual(len(self.heard()), 1)

    async def test_a_stop_while_the_warning_of_the_end_plays_neither_repeats_nor_forgets_anything(self):
        await self.linked_for_a_while(CANYON, EVENT_1)
        hung = asyncio.Event()

        async def hang(seconds):
            if self.links.plays:
                hung.set()
                await asyncio.Event().wait()
            await self.sleep(seconds)

        self.engine.link_alerts.sleep = hang
        self.now = at("21:00")
        self.hear_silence()
        self.engine.tick_scheduled_links()
        await asyncio.wait_for(hung.wait(), 5)
        await self.restart()
        await self.tick("21:00:30")
        self.assertEqual(set(self.linked(CANYON)), {HUB})
        self.assertEqual([detail.split(":")[0] for _node, _result, detail in self.alerts()],
                         ["warning before it goes back", "confirmation that it has left"])
        self.assertEqual(len(self.heard()), 2)

    async def test_an_old_end_that_works_at_last_is_no_news(self):
        await self.linked_for_a_while(CANYON, EVENT_1)
        self.on_send = lambda command, local: "Error: try later" if "ilink 13" in command else None
        await self.tick("21:00")
        self.on_send = None
        await self.tick("21:10")
        self.assertEqual(set(self.linked(CANYON)), {HUB})
        self.assertEqual(len(self.heard()), 1)  # the warning


    async def test_a_long_wait_does_not_make_the_speech_over_and_over(self):
        await self.begin(CANYON, EVENT_1, alerts=load(""))
        spoken = []
        speak = self.engine.sounds.speak

        async def counted(*words):
            spoken.append(self.clock(self.now))
            return await speak(*words)

        self.engine.sounds.speak = counted
        self.links.plays.clear()
        self.talks("20:50", "21:20", EVENT_1, EVENT_GUEST)  # the last key-up ends at 21:19:55
        await self.until("21:18")
        self.assertEqual(spoken, [])
        await self.until("21:23")
        self.assertEqual(len(spoken), 2)  # both, once most of the pause was there
        self.assertLess(max(spoken), "21:22:30")
        self.assertTrue(self.heard()[0][0].startswith("21:23:0"))


class StillTests(AlertCase):
    """Whether it still applies is looked at again right before it plays."""

    async def meanwhile(self, change):
        """Have the node busy until 19:43:20, and ``change`` happen before that."""
        self.says("19:42", 80, CANYON)
        self.schedule(CANYON, EVENT_1, owner="op")
        clear = self.engine.wait_until_clear

        async def cleared(*args):
            change()
            await clear(*args)

        self.engine.link_alerts.clear = cleared
        await self.tick("19:43")
        self.assertEqual(self.heard(), [])
        return self.alerts()[0][2]

    async def test_paused(self):
        self.assertIn("it was paused", await self.meanwhile(lambda: self.store.set_enabled(1, False, self.now)))

    async def test_removed(self):
        self.assertIn("removed", await self.meanwhile(lambda: self.store.delete(1)))

    async def test_the_owner_lost_the_node(self):
        self.assertIn(f"op may not control {CANYON}",
                      await self.meanwhile(lambda: self.auth.update_user("op", "operator", [EVENT_1, HUB])))

    async def test_the_owner_lost_the_hub_it_leaves_so_it_will_not_start(self):
        self.assertIn(f"op may not control {HUB}",
                      await self.meanwhile(lambda: self.auth.update_user("op", "operator", [CANYON, EVENT_1])))

    async def test_moved_by_hand_to_the_target(self):
        def by_hand():
            self.drop(CANYON, HUB)
            self.dial(CANYON, EVENT_1)

        self.assertIn("Canyon Point is on Event 1 already", await self.meanwhile(by_hand))

    async def test_moved_off_the_target_while_the_end_was_about_to_warn(self):
        await self.linked_for_a_while(CANYON, EVENT_1)
        self.says("20:59:59", 10, CANYON)
        clear = self.engine.wait_until_clear

        async def cleared(*args):
            self.drop(CANYON, EVENT_1)
            await clear(*args)

        self.engine.link_alerts.clear = cleared
        await self.tick("21:00")
        self.assertEqual(self.heard(), [])
        self.assertEqual([text for _node, _result, text in self.alerts()],
                         ["warning before it goes back: skipped: Canyon Point had already left Event 1"])

    async def test_an_owner_without_the_node_still_gets_it_put_back_unannounced(self):
        await self.linked_for_a_while(CANYON, EVENT_1, owner="op")
        self.auth.delete_user("op")
        await self.tick("21:00")
        self.assertEqual((self.heard(), set(self.linked(CANYON))), ([], {HUB}))
        self.assertIn("the account op was removed", self.alerts()[0][2])

    async def test_an_edit_before_it_is_due_plays_the_new_one_only(self):
        self.schedule(CANYON, EVENT_1)
        link = self.store.get(1)
        link.alerts = {**link.alerts, BEFORE: Say(TEXT, text="New words")}
        sleep = self.engine.link_alerts.sleep

        async def edited(seconds):
            if self.now < at("19:43"):
                self.store.update(link, self.now)
            await sleep(seconds)

        self.engine.link_alerts.sleep = edited
        await self.tick("19:42:30")
        self.assertEqual(self.alerts(), [])
        await self.tick("19:43:10")
        self.assertEqual(self.alerts(), [(CANYON, "done", 'warning before the start: played "New words"')])


class WordingTests(AlertCase):
    """Club names, callsigns and the link's own blanks in what is heard (#201)."""

    def start_service(self):
        super().start_service()
        self.engine.settings.on_air.update({CANYON: OnAir("Canyon Club", "N0CYN"), EVENT_2: OnAir("Event Club", "N0RDG")})
        self.voiced = []
        speak = self.engine.sounds.speak

        async def noted(text, voice, said=""):
            self.voiced.append(said)
            return await speak(text, voice, said)

        self.engine.sounds.speak = noted

    def own(self, text):
        return {which: Say(TEXT, text=text) for which in ALERTS}

    async def through(self):
        for clock in ("19:43", "19:45", "21:00"):
            await self.tick(clock)

    def played(self):
        return [text.split(": played ")[-1] for _node, _result, text in self.alerts()]

    async def test_standard_messages_name_the_callsign_which_only_the_voice_gets_letter_by_letter(self):
        self.schedule(CANYON, EVENT_1)
        await self.through()
        self.assertEqual(self.played(), [f'{words[:-1]} This is N0CYN."' for words in (JOINS, LEAVES, LEFT)])
        self.assertEqual(self.voiced[0], "Sunday Net starts at 7:45 PM. This repeater will be linked to Event 1. This is N, 0, C, Y, N.")

    async def test_own_words_on_a_repeater_and_a_hub_say_that_nodes_settings_and_the_links_facts(self):
        self.schedule(CANYON, EVENT_1, alerts=self.own("QST {club}: {name} {start}, {node} to {target}, {callsign}"))
        self.schedule(EVENT_2, OUTSIDE, alerts=self.own("{club}: {start}, {node} to {target}, {callsign}"))
        await self.through()
        told = {node: {text.split(": played ")[-1] for on, _result, text in self.alerts() if on == node} for node in (CANYON, EVENT_2)}
        self.assertEqual(told, {CANYON: {'"QST Canyon Club: Sunday Net 7:45 PM, This repeater to Event 1, N0CYN"'},
                                EVENT_2: {'"Event Club: 7:45 PM, Event 2 to node 1 9 8 1, N0RDG"'}})
        self.assertEqual(len(self.alerts()), 5)
        self.assertIn("Q, S, T Canyon Club: Sunday Net 7:45 PM, This repeater to Event 1, N, 0, C, Y, N", self.voiced)

    async def test_own_words_follow_a_later_change_to_the_link(self):
        link = self.schedule(CANYON, EVENT_1, alerts=self.own("{name} at {start} on {target}"))
        link.name, link.target, link.start = "Late Net", EVENT_2, "20:00"
        self.store.update(link, self.now)
        await self.tick("19:58")
        self.assertEqual(self.played(), ['"Late Net at 8 PM on Event 2"'])

    async def test_the_end_says_the_start_of_its_own_window_after_an_edit_and_a_restart(self):
        link = await self.linked_for_a_while(CANYON, EVENT_1, alerts=self.own("It began at {start}"))
        link.start = "18:30"
        self.store.update(link, self.now)
        await self.restart()
        await self.tick("21:00")
        self.assertEqual(self.played(), ['"It began at 7:45 PM"'] * 2)

    async def test_a_run_without_a_start_that_can_be_read_ends_as_usual(self):
        self.schedule(CANYON, EVENT_1, alerts=self.own("It began at {start}"))
        for day, start in ((17, ""), (24, "soon")):
            with self.subTest(start=start):
                await self.tick("19:45", day)
                self.assertIn(EVENT_1, self.linked(CANYON))
                self.store._db.execute("UPDATE runs SET start = ?", (start,))
                await self.tick("21:00", day)
                self.assertEqual(set(self.linked(CANYON)), {HUB})
                self.assertEqual(self.played()[-2:], ['"It began at the start time"'] * 2)

    async def test_words_that_cannot_be_said_are_flagged_and_never_played_and_the_link_still_runs(self):
        work = "the blanks that work here are {club}, {callsign}, {name}, {start}, {node} and {target}"
        for day, text, why in (
            (17, "{event} soon", f"{{event}} can't be filled in: {work}"),
            (24, "Soon }", f"{{ and }} are only for blanks: {work}"),
            (31, "{callsign}", f"Canyon Point has no callsign set, so it can't say this: set callsign for {CANYON} in nodes.ini"),
        ):
            with self.subTest(text):
                self.engine.settings.on_air[CANYON] = OnAir("Canyon Club")
                link = self.schedule(CANYON, EVENT_1, alerts=self.own(text))
                await self.tick("19:43", day)
                await self.tick("19:45", day)
                self.assertIn(EVENT_1, self.linked(CANYON))
                await self.tick("21:00", day)
                self.assertEqual(set(self.linked(CANYON)), {HUB})
                self.assertEqual(self.alerts()[-3:], [(CANYON, "failed", f"{title}: failed: {why}") for title in (
                    "warning before the start", "warning before it goes back", "confirmation that it has left")])
                self.assertIn(why, self.flags()[CANYON])
                self.store.delete(link.id)
        self.assertEqual((self.heard(), self.voiced), ([], []))

    async def test_own_words_without_braces_are_said_as_before(self):
        self.schedule(CANYON, EVENT_1, alerts=self.own("Net soon, on 1 4 7 point 3"))
        await self.tick("19:43")
        self.assertEqual((self.played(), self.voiced), (['"Net soon, on 1 4 7 point 3"'], ["Net soon, on 1 4 7 point 3"]))

    async def test_a_closer_that_does_not_fit_the_dashboards_limit_is_left_out(self):
        self.engine.sounds.max_chars = len(JOINS)
        self.schedule(CANYON, EVENT_1)
        await self.tick("19:43")
        self.assertEqual(self.played(), [JOINS])


class CannotPlayTests(AlertCase):
    """The links change all the same."""

    async def through(self, node, target):
        for clock in ("19:43", "19:45", "21:00"):
            await self.tick(clock)
            if clock == "19:45":
                self.assertIn(target, self.linked(node))
        self.assertNotIn(target, self.linked(node))

    async def test_a_node_that_cannot_play_is_skipped_without_a_flag(self):
        self.links.mute = frozenset({CANYON})
        self.schedule(CANYON, EVENT_1)
        await self.through(CANYON, EVENT_1)
        why = ("skipped: Canyon Point isn't on the dashboard's own Asterisk, and its own has no gate in front of it that can "
               "speak or play sounds")
        self.assertEqual(self.alerts(), [
            (CANYON, "refused", f"warning before the start: {why}"), (CANYON, "refused", f"warning before it goes back: {why}"),
            (CANYON, "refused", f"confirmation that it has left: {why}")])
        self.assertEqual((self.heard(), self.flags()), ([], {}))

    async def test_without_speech_installed_a_saved_sound_still_plays(self):
        self.engine.sounds.tts_ready = lambda: False
        self.schedule(CANYON, EVENT_1, alerts={**load(""), AFTER: Say(SOUND, sound="announcements/net-tonight")})
        await self.through(CANYON, EVENT_1)
        self.assertEqual([(result, text.split(": ", 1)[1]) for _node, result, text in self.alerts()], [
            ("refused", "skipped: speech isn't installed on the dashboard's machine")] * 2
            + [("done", "played the sound announcements/net-tonight")])
        self.assertEqual((len(self.heard()), self.flags()), (1, {}))
        self.assertTrue(self.links.plays[0].sound.endswith("announcements/net-tonight"))

    async def test_a_sound_that_is_gone_raises_the_flag(self):
        self.schedule(CANYON, EVENT_1, alerts={**{which: Say(OFF) for which in load("")}, BEFORE: Say(SOUND, sound="announcements/gone")})
        await self.tick("19:43")
        self.assertEqual(self.alerts(), [
            (CANYON, "failed", "warning before the start: failed: the sound announcements/gone is no longer there")])
        self.assertIn("announcements/gone is no longer there", self.flags()[CANYON])
        await self.tick("19:45")
        self.assertIn(EVENT_1, self.linked(CANYON))

    async def test_a_play_that_is_refused_is_told_once_and_stops_nothing(self):
        self.on_send = lambda command, local: "Error: no such file" if "play" in command else None
        self.schedule(EVENT_2, OUTSIDE)
        await self.through(EVENT_2, OUTSIDE)
        self.assertEqual([(result, text.split(": ", 1)[1]) for _node, result, text in self.alerts()],
                         [("failed", "failed: no such file")] * 2)

    async def test_an_error_nobody_thought_of_stops_nothing(self):
        self.schedule(CANYON, EVENT_1)
        self.engine.link_alerts.clear = mock.AsyncMock(side_effect=RuntimeError("boom"))
        with self.assertLogs("asl_rm", "ERROR"):
            await self.through(CANYON, EVENT_1)
        self.assertEqual({text.split(": ", 1)[1] for _node, _result, text in self.alerts()},
                         {"failed: an unexpected error, see the service's log"})

    async def test_alerts_that_are_off_play_and_log_nothing(self):
        self.schedule(CANYON, EVENT_1, alerts={which: Say(OFF) for which in load("")})
        await self.through(CANYON, EVENT_1)
        self.assertEqual((self.heard(), self.alerts()), ([], []))


class SetupTests(SiteCase):
    """Setting them in the dialog."""

    def alerts(self, **changes):
        return {which: {"play": "standard"} for which in (BEFORE, GOING_BACK, AFTER)} | changes

    async def preview(self, user="ada", **query):
        response = await self.client.get("/api/scheduled-links/alerts", params=query, headers=self.cookie(user))
        return response.status, await response.json()

    async def test_the_dialog_gets_the_words_for_what_is_in_the_form(self):
        self.links.read_only = frozenset()
        _, data = await self.preview(name="Sunday Net", node=CANYON, target=EVENT_1, start="19:45")
        self.assertEqual([(item["which"], f'"{item["text"]}"') for item in data["alerts"]],
                         [(BEFORE, JOINS), (GOING_BACK, LEAVES), (AFTER, LEFT)])
        self.assertEqual((data["why"], data["no_speech"], data["lead_seconds"], data["repeater"]), ("", "", 120, True))
        self.assertIn("announcements/net-tonight", data["sounds"])
        _, data = await self.preview(node=EVENT_1)
        self.assertEqual([(item["which"], item["text"]) for item in data["alerts"]], [
            (BEFORE, "The scheduled link starts at the start time. Event 1 will be linked to another node."),
            (AFTER, "The scheduled link has ended here. Event 1 is no longer linked to another node.")])

    async def test_it_says_when_the_node_cannot_play(self):
        _, data = await self.preview(node=CANYON)
        self.assertEqual((data["sounds"], data["why"]),
                         ([], "Canyon Point isn't on the dashboard's own Asterisk, and its own has no gate in front of it that "
                              "can speak or play sounds"))

    async def test_only_who_may_play_on_the_node_gets_them_or_saves_one(self):
        for user, status in ((None, 401), ("vic", 401), ("vra", 403), ("op", 200)):
            self.assertEqual((await self.preview(user, node=CANYON))[0], status, user)
        self.assertEqual((await self.save("vra", alerts=self.alerts()))[0], 403)

    async def test_what_is_saved_is_cleaned_listed_and_kept_by_an_edit_that_does_not_name_it(self):
        self.links.read_only = frozenset()
        _, data = await self.save(alerts=self.alerts(
            before={"play": "text", "text": "  Net\n soon ", "sound": "x"}, leaving={"play": "off"},
            after={"play": "sound", "sound": "announcements/net-tonight"}))
        saved = {"before": {"play": "text", "text": "Net soon", "sound": ""}, "leaving": {"play": "off", "text": "", "sound": ""},
                 "after": {"play": "sound", "text": "", "sound": "announcements/net-tonight"}}
        self.assertEqual(data["link"]["alerts"], saved)
        body = {key: value for key, value in self.NET.items() if key != "alerts"}
        _, data = await self.call("PUT", f"/{data['link']['id']}", **body)
        self.assertEqual(data["link"]["alerts"], saved)
        self.assertNotIn("alerts changed", self.details()[-1])
        await self.call("PUT", f"/{data['link']['id']}", **{**body, "alerts": {}})
        self.assertIn("alerts changed", self.details()[-1])

    async def test_what_cannot_be_played_is_refused(self):
        self.links.read_only = frozenset()
        self.engine.sounds._demo_saved["announcements/long"] = 61
        for say, error in (
            ({"play": "text", "text": " "}, "warning before the start: type something to say"),
            ({"play": "text", "text": "x" * 301}, "warning before the start: keep it under 300 characters"),
            ({"play": "sound", "sound": "../x"}, "pick one of the saved sounds Canyon Point can play"),
            ({"play": "sound", "sound": "announcements/long"}, "keep it to 60 seconds"),
            ({"play": "loud"}, "pick what it plays"),
        ):
            await self.refused(error, alerts=self.alerts(before=say))

    async def test_own_words_are_checked_as_they_are_heard_and_kept_with_their_blanks(self):  # #201
        self.links.read_only = frozenset()
        self.engine.settings.on_air[EVENT_1] = OnAir("Event Club", "N0RDG")
        text = "{name} at {start} from the {club}. This is {callsign}."
        _, data = await self.save(node=EVENT_1, target=OUTSIDE, alerts=self.alerts(before={"play": "text", "text": text}))
        self.assertEqual(data["link"]["alerts"]["before"]["text"], text)
        for typed, error in (("{callsign}", "warning before the start: Canyon Point has no callsign set"),
                             ("{event} soon", "warning before the start: {event} can't be filled in: the blanks that work here are {club}"),
                             ("soon }", "warning before the start: { and } are only for blanks"),
                             ("{name}" + "x" * 291, "this comes to 301 characters, and 300 is the most")):
            await self.refused(error, alerts=self.alerts(before={"play": "text", "text": typed}))
        self.assertEqual((await self.save(alerts=self.alerts(before={"play": "text", "text": "{start}" + "x" * 293})))[0], 200)

    async def test_the_dialog_gets_what_fills_in_someones_own_words(self):
        self.engine.settings.on_air[EVENT_1] = OnAir("Event Club", "N0RDG")
        form = {"name": "Sunday Net", "target": OUTSIDE, "start": "19:45"}
        _, data = await self.preview("op", node=EVENT_1, **form)
        self.assertTrue(data["alerts"][0]["text"].endswith("linked to node 1 9 8 1. This is N0RDG."))
        self.assertEqual(data["wording"]["values"], {"club": "Event Club", "callsign": "N0RDG", "name": "Sunday Net", "start": "7:45 PM",
                                                     "node": "Event 1", "target": "node 1 9 8 1"})
        _, data = await self.preview("op", node=CANYON, **form)
        self.assertEqual((data["wording"]["values"]["callsign"], data["wording"]["values"]["node"]), ("", "This repeater"))

    async def test_a_message_the_node_has_no_callsign_for_is_refused(self):  # #194
        self.links.read_only = frozenset()
        store = MessageStore(self.data / "messages.db")
        self.addCleanup(store.close)
        store.put(Message("announcements/net-tonight", "Net tonight", "This is {callsign}.", "en_US-amy-low"))
        words = NodeWords({EVENT_1: OnAir(callsign="N0HUB")}, self.engine.verbs.name)
        self.engine.messages = Messages(store, self.engine.sounds, MessageSchedules(self.engine), words)
        sound = {"play": "sound", "sound": "announcements/net-tonight"}
        await self.refused("warning before the start: Canyon Point has no callsign set", alerts=self.alerts(before=sound))
        status, _ = await self.save(node=EVENT_1, target=OUTSIDE, alerts=self.alerts(before=sound))
        self.assertEqual(status, 200)

    async def test_a_run_in_progress_keeps_its_own(self):
        self.links.read_only = frozenset()
        _, data = await self.save(alerts=self.alerts(after={"play": "text", "text": "Old words"}))
        await self.call("PUT", f"/{data['link']['id']}", **{**self.NET, "alerts": self.alerts(after={"play": "text", "text": "Words"})})
        self.store.warned(1, at("19:45"))
        await self.tick("19:45")
        await self.call("PUT", f"/{data['link']['id']}", **{**self.NET, "alerts": {}})
        await self.restart()
        self.assertEqual(self.store.runs()[0].alerts[AFTER], Say(TEXT, text="Words"))


class StoreTests(unittest.TestCase):
    def test_links_and_runs_from_before_there_were_alerts_still_open(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scheduled_links.db"
            db = sqlite3.connect(path)
            db.executescript("""
                CREATE TABLE links (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, node TEXT NOT NULL,
                    target TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL, days TEXT NOT NULL,
                    date TEXT NOT NULL DEFAULT '', owner TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1, checked REAL,
                    last_run REAL, last_result TEXT NOT NULL DEFAULT '');
                CREATE TABLE runs (id INTEGER PRIMARY KEY AUTOINCREMENT, link INTEGER NOT NULL, name TEXT NOT NULL,
                    node TEXT NOT NULL, target TEXT NOT NULL, owner TEXT NOT NULL, started REAL NOT NULL, ends REAL NOT NULL,
                    phase TEXT NOT NULL, made INTEGER NOT NULL, tried REAL);
                INSERT INTO links (name, node, target, start, end, days, owner, checked)
                    VALUES ('Net', '1992', '1994', '19:45', '21:00', '6', 'ada', 5.0);
                INSERT INTO runs (link, name, node, target, owner, started, ends, phase, made)
                    VALUES (1, 'Net', '1992', '1994', 'ada', 1.0, 2.0, 'linked', 1);
            """)
            db.close()
            for _ in range(2):  # and once more, as they are now
                store = ScheduledLinkStore(path)
                link, run = store.links()[0], store.runs()[0]
                self.assertEqual((link.name, link.checked, link.warned, link.alerts), ("Net", 5.0, None, load("")))
                self.assertEqual((run.name, run.ends, run.made, run.alerts, run.start), ("Net", 2.0, True, load(""), ""))
                store.close()

    def test_a_backup_from_before_there_were_alerts_restores(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, path = ScheduledLinkStore(Path(tmp) / "now.db"), Path(tmp) / "old.db"
            old.add(ScheduledLink("Net", CANYON, EVENT_1, "19:45", "21:00", [SUNDAY], "ada"), 5.0)
            old.backup_to(path)
            with sqlite3.connect(path) as db:
                for table, column in (("links", "alerts"), ("links", "warned"), ("runs", "alerts"), ("runs", "start")):
                    db.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
            db.close()
            old.restore_from(path)
            self.assertEqual((old.links()[0].name, old.links()[0].alerts, old.runs()), ("Net", load(""), []))
            old.close()


class WordsTests(unittest.TestCase):
    """The words of an alert: the standard message, and someone's own with blanks in them (#201)."""

    def words(self, *, labels={}, repeaters=(), on_air={}, most=300):
        verbs = SimpleNamespace(label=lambda node: labels.get(node, node), repeaters=repeaters)
        return AlertWords(NodeWords(on_air, lambda node: labels.get(node, node)), verbs, most)

    def link(self, name="Sunday Net", node="1", target="2", start="19:45"):
        return LinkForm(name, node, target, start)

    def test_labels_and_names_are_made_fit_to_be_spoken(self):
        words = self.words(labels={"1": "Mesa_Peak <147.1>"})
        for start, spoken in (("00:00", "midnight"), ("00:05", "12:05 AM"), ("12:00", "noon"), ("19:00", "7 PM")):
            self.assertEqual(words.standard(BEFORE, self.link("Net *one* 🎙", "1", "512345", start))[0],
                             f"Net one starts at {spoken}. Mesa Peak 147.1 will be linked to node 5 1 2 3 4 5.")
        self.assertTrue(words.standard(AFTER, self.link("🎙"))[0].startswith("The scheduled link has ended here."))

    def test_a_standard_message_ends_with_the_callsign_of_the_node_it_plays_on(self):
        words = self.words(labels={"1": "Canyon", "2": "Event"}, repeaters=("1",), on_air={"1": OnAir(callsign="N0CYN"), "2": OnAir()})
        self.assertEqual([words.standard(which, self.link())[0] for which in ALERTS], [
            "Sunday Net starts at 7:45 PM. This repeater will be linked to Event. This is N0CYN.",
            "Sunday Net is ending here. This repeater is leaving Event now. This is N0CYN.",
            "Sunday Net has ended here. This repeater is no longer linked to Event. This is N0CYN."])
        self.assertEqual(words.standard(BEFORE, self.link(node="2", target="1")),
                         ("Sunday Net starts at 7:45 PM. Event will be linked to Canyon.", "Sunday Net starts at 7:45 PM."))

    def test_own_words_with_the_standard_messages_blanks_say_the_same(self):
        words = self.words(repeaters=("1",), on_air={"1": OnAir(callsign="N0CYN")})
        self.assertEqual(words.template(BEFORE, "1"), "{name} starts at {start}. {node} will be linked to {target}. This is {callsign}.")
        self.assertEqual(words.template(BEFORE, "2"), "{name} starts at {start}. {node} will be linked to {target}.")
        self.assertEqual(words.own(words.template(GOING_BACK, "1"), self.link()),
                         "Sunday Net is ending here. This repeater is leaving node 2 now. This is N0CYN.")

    def test_own_words_take_the_nodes_blanks_and_the_links(self):
        words = self.words(labels={"2": "Event"}, on_air={"1": OnAir("Canyon Club", "N0CYN")})
        self.assertEqual(words.own("{Club}: { name } at {start}, {node} to {target}. {callsign}", self.link("The {club} net", start="")),
                         "Canyon Club: The club net at the start time, node 1 to Event. N0CYN")

    def test_a_blank_nobody_can_fill_in_and_a_stray_brace_are_refused(self):
        words = self.words(on_air={"1": OnAir("Canyon Club", "N0CYN")})
        use = "the blanks that work here are {club}, {callsign}, {name}, {start}, {node} and {target}"
        for text, why in (("{event} at {time}, {event}", f"{{event}} and {{time}} can't be filled in: {use}"),
                          ("Net at 8 }", f"{{ and }} are only for blanks: {use}"), ("{}", f"{{ and }} are only for blanks: {use}")):
            with self.subTest(text), self.assertRaises(SoundError) as raised:
                words.own(text, self.link())
            self.assertEqual(str(raised.exception), why)

    def test_the_limit_is_on_the_finished_words(self):
        words = self.words(on_air={"1": OnAir(callsign="N0CYN")}, most=13)
        self.assertEqual(words.own("is {callsign}", self.link()), "is N0CYN")
        with self.assertRaisesRegex(SoundError, "this comes to 15 characters, and 13 is the most"):
            words.own("{name} {callsign}", self.link("Net today"))

    def test_a_standard_message_over_the_dashboards_limit_loses_its_closer(self):
        link = self.link()
        words = self.words(on_air={"1": OnAir(callsign="N0CYN")})
        forms = words.standard(AFTER, link)
        self.assertEqual(within(forms, 70), "Sunday Net has ended here. node 1 is no longer linked to node 2.")
        self.assertEqual(within(forms, 40), forms[0])  # too long either way, so it fails as before

    def test_stored_alerts_hold_only_what_was_set(self):
        self.assertEqual(json.loads('{"before": {"play": "off", "text": "", "sound": ""}}')["before"]["play"], load(
            '{"before": {"play": "off", "text": "", "sound": ""}}')[BEFORE].play)


class OwnAsteriskTests(unittest.IsolatedAsyncioTestCase):
    """Outside the demo: which nodes can play, and how long a sound takes."""

    async def test_only_nodes_of_the_asterisk_on_this_machine_can_play_its_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(data_dir=Path(tmp))
            settings.nodes = [
                NodeConfig(node=number, host=host, port=5038, user="", password="", extras=extras)
                for number, host, extras in ((HUB, "127.0.0.1", [EVENT_1]), (EVENT_2, "localhost", []), (RIDGE, "192.0.2.11", []),
                                             (MESA, "no-such-host.invalid", []))]
            engine = Engine(settings, None, NodeDirectory(Path(tmp) / "a", Path(tmp) / "b", "", 15))
            found = {node: await engine.on_own_asterisk(node) for node in settings.monitored_ids()}
            self.assertEqual(found, {HUB: True, EVENT_1: True, EVENT_2: True, RIDGE: False, MESA: False})
            await engine.close()

    async def test_the_length_of_a_wav_file_is_read_from_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            with wave.open(f"{tmp}/net.wav", "wb") as sound:
                sound.setparams((1, 2, 8000, 0, "NONE", ""))
                sound.writeframes(bytes(2 * 8000 * 3))
            Path(tmp, "odd.wav").write_bytes(b"RIFF")
            Path(tmp, "old.ulaw").write_bytes(bytes(16000))
            speaker = OwnAsterisk(Sounds(Settings(sounds_dir=Path(tmp)), helper=None), here=mock.AsyncMock(return_value=True),
                                  play=mock.AsyncMock(), name=str, said=str, saved=mock.AsyncMock())
            self.assertEqual((await speaker.offer(HUB)).sounds, {"net": 3.0, "odd": None, "old": 2.0})


class SettingTests(unittest.TestCase):
    def test_the_lead_time_is_a_setting(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "asl-rm.ini"
            for text, minutes in (("", 2.0), ("[scheduled_links]\nalert_lead_minutes = 5\n", 5.0)):
                path.write_text(f"[server]\ndata_dir = {tmp}\n{text}")
                self.assertEqual(load_settings(path).alert_lead_minutes, minutes)


if __name__ == "__main__":
    unittest.main()
