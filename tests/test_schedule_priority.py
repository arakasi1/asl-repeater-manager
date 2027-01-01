"""Polite or Priority for a scheduled Play sound (#371): one plays in a gap, the other at its time, with its speech made ahead."""

import asyncio
import contextlib
import sqlite3
import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from test_message_schedule import DENVER, REPEATER, MessageScheduleCase, message
from test_messages import AMY, EVENT_1, HUB, NET, node
from test_scheduled_actions import DUE, ActionsCase

from asl_rm.schedule import ScheduleStore
from asl_rm.wording import OnAir

EVENT = "announcements/event"
DAY = "2026-12-16"
# As asl-tts in test_messages.py, but it holds each speech back until the test lets it go, or has ended and taken its folder
# away: one test ends with a speech held, and the script would otherwise wait for as long as the computer runs.
SLOW_TTS = """#!/bin/sh
echo run >> "$RENDERS"
while [ "$1" ]; do [ "$1" = -f ] && out=$2; shift; done
while [ -e "$0" ] && [ ! -e "$(dirname "$0")/go" ]; do sleep 0.01; done
cat > "$out.ul"
"""


class PriorityCase(MessageScheduleCase):
    """The hubs with people talking on them all the time, and a message with a blank, so nothing it says is made yet."""

    on_air = {HUB: OnAir("Hub Club", "N0HUB"), EVENT_1: OnAir("Event Club", "N0EVT")}

    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.save(title="Event", text="{what} is on.")
        self.before = self.rendered()
        poll, self.talking, self.outside, self.reads = self.engine._poll_node, True, [], 0

        async def polled(node_id):
            self.reads += 1
            return {**await poll(node_id), "rx_keyed": self.talking, "conns": self.outside}

        self.engine._poll_node = polled

    def event(self, **fields):
        return self.schedule(**{"name": EVENT, "words": {"what": "The picnic"}, "mode": "priority", **fields})

    async def until(self, true):
        async with asyncio.timeout(10):
            while not true():
                await asyncio.sleep(0.01)

    async def still_waiting(self):
        """Until the busy hub was read some more, by a play that waits for it."""
        reads = self.reads
        await self.until(lambda: self.reads > reads + 3)

    def made(self):
        return self.rendered() - self.before

    def look_ahead(self, clock="18:59:05", day=DAY, fold=0):
        self.now = datetime.fromisoformat(f"{day} {clock}").replace(tzinfo=DENVER, fold=fold).timestamp()
        self.engine.look_ahead()

    async def ready(self, count=1):
        """Until all that is being made ahead is there."""
        await self.until(lambda: self.made() == count)
        await asyncio.gather(*self.engine.scheduled_actions.under_way())

    def hold_speech(self):
        self.engine.sounds.asl_tts = self.script("slow-tts", SLOW_TTS)
        self.script("asl-tts-voice", "")

    def let_go(self):
        (self.root / "go").touch()

    def start(self, clock="19:00", day=DAY):
        return self.engine.run_due(datetime.fromisoformat(f"{day} {clock}"))

    async def over(self):
        await asyncio.gather(*self.engine.scheduled_actions.plays.values())

    def said(self):
        """What was played, by the words in each file."""
        return [Path(f"{command.split()[-1]}.ul").read_text().split("\n")[-1] for command in self.sent]

    async def last(self):
        return (await self.coming(user="ada"))[0]["last_result"]


class SetTests(PriorityCase):
    async def test_what_was_picked_is_kept_and_polite_is_the_default(self):
        self.assertEqual((await self.schedule())["mode"], "polite")
        self.assertEqual((await self.schedule(mode="polite", times=["19:10"]))["mode"], "polite")
        self.assertEqual((await self.schedule(mode="priority", times=["19:20"]))["mode"], "priority")
        self.assertEqual([item["mode"] for item in await self.coming()], ["polite", "polite", "priority"])
        self.assertEqual([row[3] for row in self.logged() if row[1] == "schedule message"],
                         ["Wed at 19:00", "Wed at 19:10", "Wed at 19:20 · Priority"])

    async def test_anything_else_is_refused(self):
        for path in ("", "/preview"):
            status, reply = await self.ask("POST", f"/api/message-schedules{path}", body=self.body(mode="now"))
            self.assertEqual((status, reply["error"]), (400, "pick polite or priority"))
        self.assertEqual(self.jobs(), [])

    async def test_pausing_and_resuming_keeps_it(self):
        made = await self.schedule(mode="priority")
        for enabled in (False, True):
            _, reply = await self.ask("POST", f"/api/message-schedules/{made['id']}", body={"enabled": enabled})
            self.assertEqual(reply["schedule"]["mode"], "priority")


class PlayTests(PriorityCase):
    async def test_priority_plays_at_its_time_while_people_talk_and_polite_waits(self):
        await self.schedule(mode="priority")
        await self.schedule("eve", node=EVENT_1)
        await self.start()
        await self.until(lambda: self.sent)
        self.assertEqual(self.sent, [f"rpt playback {HUB} {self.library}/{NET}"])
        self.talking = False
        await self.over()
        self.assertEqual(self.sent[1:], [f"rpt playback {EVENT_1} {self.library}/{NET}"])

    async def test_its_speech_is_made_in_the_minute_before_and_nothing_else_happens_then(self):
        await self.event(days=[], date=DAY)
        self.look_ahead("18:58:59")
        self.assertEqual(self.engine.scheduled_actions.under_way(), [])
        self.look_ahead("18:59:05")
        await self.ready()
        self.look_ahead("18:59:55")
        row, = await self.coming()
        self.assertEqual((self.sent, row["enabled"], row["over"], row["last_result"]), ([], True, False, ""))
        await self.run_at(DAY, "19:00")
        self.assertEqual((self.said(), self.made(), self.jobs()[0].enabled), (["The picnic is on."], 1, False))
        await self.run_at(DAY, "19:01")
        self.assertEqual(len(self.sent), 1)

    async def test_nobody_looked_ahead_as_after_a_restart(self):
        await self.event()
        await self.run_at(DAY, "19:00")
        self.assertEqual((self.said(), await self.last()), (["The picnic is on."], f"played {EVENT}"))

    async def test_a_polite_ones_speech_is_not_made_ahead(self):
        await self.event(mode="polite")
        self.look_ahead()
        self.assertEqual((self.engine.scheduled_actions.under_way(), self.made()), ([], 0))

    async def test_nothing_is_made_for_one_that_will_not_play(self):
        await self.event()
        paused = await self.event(times=["19:00"], words={"what": "The hike"})
        await self.ask("POST", f"/api/message-schedules/{paused['id']}", body={"enabled": False})
        self.auth.update_user("op", "viewer", None)
        self.look_ahead()
        self.assertEqual((self.engine.scheduled_actions.under_way(), self.made()), ([], 0))

    async def test_speech_that_is_still_being_made_at_its_time_plays_once_it_is_there(self):
        self.hold_speech()
        await self.event()
        self.look_ahead()
        await self.until(lambda: self.made() == 1)
        await self.start()
        await asyncio.sleep(0)
        self.assertEqual(self.sent, [])
        self.look_ahead("19:00:05")
        self.let_go()
        await self.over()
        self.assertEqual((self.said(), self.made()), (["The picnic is on."], 1))

    async def test_speech_made_ahead_for_one_time_is_not_played_at_another(self):
        made = await self.event(times=["19:00", "20:00"])
        self.look_ahead()
        await self.ready()
        first = list((self.root / "tts").iterdir())
        await self.ask("POST", f"/api/message-schedules/{made['id']}", body={"enabled": False})
        await self.run_at(DAY, "19:00")
        self.look_ahead("19:00:05")
        await self.ask("POST", f"/api/message-schedules/{made['id']}", body={"enabled": True})
        for path in first:  # as it is gone by itself after some minutes
            path.unlink()
        await self.run_at(DAY, "20:00")
        self.assertEqual(self.said(), ["The picnic is on."])

    async def test_the_minute_before_is_right_when_the_clocks_change(self):
        # 02:30 doesn't exist on March 14 and runs as the clocks jump from 01:59 to 03:00; 01:59 comes twice on November 7.
        for count, (day, at, fold) in enumerate((("2027-03-14", "02:30", 0), ("2027-11-07", "02:00", 1)), 1):
            self.now = datetime.fromisoformat(f"{day} 00:00").replace(tzinfo=DENVER).timestamp()
            await self.event(days=[], date=day, times=[at], words={"what": day})
            self.look_ahead("01:59:05", day, fold)
            await self.ready(count)
        self.assertEqual(self.sent, [])

    async def test_each_look_at_the_schedule_runs_what_is_due_and_then_looks_ahead(self):
        looks, real = [], asyncio.sleep

        async def run_due(_moment):
            looks.append("due")

        def look_ahead():
            looks.append("ahead")
            if len(looks) == 3:
                self.engine.stop.set()

        self.engine.run_due, self.engine.look_ahead = run_due, look_ahead
        minutes = iter([[datetime(2026, 12, 16, 19, 0)], []])
        with mock.patch("asl_rm.monitor.asyncio.sleep", lambda _seconds: real(0)), \
                mock.patch("asl_rm.monitor.due_minutes", lambda last, now: next(minutes)):
            async with asyncio.timeout(10):
                await self.engine._schedule_loop()
        self.assertEqual(looks, ["due", "ahead", "ahead"])

    async def test_the_service_stops_while_speech_is_made_ahead(self):
        self.hold_speech()
        self.addCleanup(self.let_go)
        await self.event()
        self.look_ahead()
        await self.until(lambda: self.made() == 1)
        task, = self.engine.scheduled_actions.under_way()
        await self.engine.close()
        self.assertTrue(task.cancelled())

    async def test_an_outside_node_would_hear_it(self):
        self.outside = [{"node": "1986", "direction": "OUT", "state": "ESTABLISHED"}]
        await self.event()
        self.look_ahead()
        await self.ready()
        await self.run_at(DAY, "19:00")
        self.assertEqual((await self.last(), self.sent), ("skipped: 1986 would hear it: Hub is linked to it", []))

    async def test_speech_that_cannot_be_made_fails_once_when_it_is_due(self):
        await self.event()
        self.engine.sounds.asl_tts = "/nowhere/asl-tts"
        for clock in ("18:59:05", "18:59:15"):
            self.look_ahead(clock)
            await asyncio.gather(*self.engine.scheduled_actions.under_way())
        self.assertEqual(await self.last(), "")
        await self.run_at(DAY, "19:00")
        self.assertEqual(await self.last(), "failed: text-to-speech isn't installed, so it can't be spoken")
        self.assertEqual(len([row for row in self.logged() if row[1] == "scheduled play sound"]), 1)

    async def test_run_now_follows_it(self):
        polite, urgent = await self.event(mode="polite"), await self.event()
        self.talking = True
        status, reply = await self.ask("POST", f"/api/schedule/{urgent['id']}/run", "ada", {})
        self.assertEqual((status, reply["result"], self.said()), (200, f"played {EVENT}", ["The picnic is on."]))
        with self.subTest("polite"), mock.patch("asl_rm.scheduled_actions.RUN_NOW_WAIT", 0.05):
            _, reply = await self.ask("POST", f"/api/schedule/{polite['id']}/run", "ada", {})
            self.assertEqual((reply["result"], len(self.sent)), ("waiting for Hub to be unkeyed; Last run will say how it went", 1))

    async def test_run_now_says_when_the_speech_takes_long(self):
        self.hold_speech()
        made = await self.event()
        with mock.patch("asl_rm.scheduled_actions.RUN_NOW_WAIT", 0.05):
            _, reply = await self.ask("POST", f"/api/schedule/{made['id']}/run", "ada", {})
        self.assertEqual(reply["result"], "still making the speech; Last run will say how it went")
        self.let_go()
        await self.over()
        self.assertEqual(self.said(), ["The picnic is on."])


class ChangedTests(PriorityCase):
    """One that is changed after its speech was begun."""

    async def edit(self, made, **fields):
        status, reply = await self.ask("PUT", f"/api/schedule/{made['id']}", "ada", {
            "node": HUB, "action": "play", "sound": NET, "scope": "links", "at": "19:00", "days": [2], **fields})
        self.assertEqual(status, 200, reply)

    async def test_one_paused_removed_or_barred_while_its_speech_is_made_does_not_play(self):
        async def pause(made):
            await self.ask("POST", f"/api/message-schedules/{made['id']}", body={"enabled": False})

        async def remove(made):
            await self.ask("DELETE", f"/api/message-schedules/{made['id']}")

        async def bar(_made):
            self.auth.update_user("eve", "operator", [HUB])

        self.hold_speech()
        for count, (change, why) in enumerate(((pause, "it was paused while it waited to play"),
                                               (remove, "it was removed while it waited to play"),
                                               (bar, f"eve may not control {EVENT_1}")), 1):
            with self.subTest(why):
                (self.root / "go").unlink(missing_ok=True)
                made = await self.event(user="eve", node=EVENT_1, words={"what": why})
                await self.start()
                await self.until(lambda: self.made() == count)
                await change(made)
                self.let_go()
                await self.over()
                self.assertEqual((self.logged()[-1][3], self.sent), (f"skipped: {why}", []))
                for job in self.jobs():
                    self.engine.schedule.delete(job.id)

    async def test_another_pick_while_it_waits_drops_it(self):
        polite = await self.schedule("ada")
        await self.start()
        await self.still_waiting()
        await self.edit(polite, mode="priority")
        self.talking = False
        await self.over()
        self.assertEqual((self.logged()[-1][3], self.sent), ("skipped: it was edited while it waited to play", []))
        self.assertIn("now Wed 19:00 play sound (Priority)", self.logged()[-2][3])

    async def test_its_new_time_plays_though_the_old_one_is_still_waiting(self):
        polite = await self.schedule("ada")
        await self.start()
        await self.still_waiting()
        await self.edit(polite, mode="priority", at="19:02")
        await self.run_at(DAY, "19:02")
        played = [f"rpt playback {HUB} {self.library}/{NET}"]
        self.assertEqual((self.sent, await self.last()), (played, f"played {NET}"))
        self.talking = False
        await asyncio.gather(*self.engine.scheduled_actions.under_way())
        self.assertEqual((self.sent, await self.last()), (played, f"played {NET}"))
        self.assertEqual([row[3] for row in self.logged()[-2:]], [f"played {NET}", "skipped: it was edited while it waited to play"])

    async def test_another_sound_picked_in_the_minute_before_is_what_plays(self):
        made = await self.schedule("ada", mode="priority")
        self.look_ahead()
        await asyncio.gather(*self.engine.scheduled_actions.under_way())
        await self.edit(made, sound="rebooted")
        await self.run_at(DAY, "19:00")
        self.assertEqual(self.sent, [f"rpt playback {HUB} {self.library}/rebooted"])

    async def test_it_says_what_the_message_says_by_then(self):
        await self.event()
        self.look_ahead()
        await self.ready()
        await self.call("op", "edit", {"name": EVENT, "title": "Event", "text": "{what} is off.", "voice": AMY})
        await self.run_at(DAY, "19:00")
        self.assertEqual(self.said(), ["The picnic is off."])

    async def test_also_when_that_changes_as_the_speech_is_made(self):
        self.hold_speech()
        await self.event()
        await self.start()
        await self.until(lambda: self.made() == 1)
        await self.call("op", "edit", {"name": EVENT, "title": "Event", "text": "{what} is off.", "voice": AMY})
        self.let_go()
        await self.over()
        self.assertEqual((self.said(), self.made()), (["The picnic is off."], 2))

    async def test_a_polite_one_that_gets_new_wording_while_it_waits_makes_that_and_waits_again(self):
        await self.event(mode="polite")
        await self.start()
        await self.until(lambda: self.made() == 1)
        self.hold_speech()
        await self.call("op", "edit", {"name": EVENT, "title": "Event", "text": "{what} is off.", "voice": AMY})
        self.talking = False
        await self.until(lambda: self.made() == 2)
        self.talking = True
        self.let_go()
        await self.still_waiting()
        self.assertEqual(self.sent, [])
        self.talking = False
        await self.over()
        self.assertEqual(self.said(), ["The picnic is off."])

    async def test_new_wording_gives_a_polite_one_no_more_than_the_rest_of_its_5_minutes(self):
        for made, late, why in ((2, 0, "Hub stayed busy for 2 seconds"),
                                (4, 2, "it couldn't play within 5 minutes: its wording was changed while it waited")):
            with self.subTest(why):
                (self.root / "go").touch()
                self.talking = True
                job = await self.event(mode="polite", words={"what": why})
                await self.start()
                await self.still_waiting()
                self.hold_speech()
                (self.root / "go").unlink()
                self.now += 298
                await self.call("op", "edit", {"name": EVENT, "title": "Event", "text": f"{{what}} is off{'.' * made}", "voice": AMY})
                self.talking = False
                await self.until(lambda: self.made() == made)
                self.talking = True
                self.now += late
                self.let_go()
                await self.over()
                self.assertEqual((await self.last(), self.sent), (f"failed: {why}", []))
                await self.ask("DELETE", f"/api/message-schedules/{job['id']}")

    async def test_wording_that_can_no_longer_be_said_there_fails_with_the_reason(self):
        await self.event()
        self.look_ahead()
        await self.ready()
        self.store.put(replace(self.store.get(EVENT), text="{what} at {where}."))  # as a settings restore may leave it
        await self.run_at(DAY, "19:00")
        self.assertEqual((await self.last(), self.sent), ("failed: fill in where first", []))


class AdminTests(PriorityCase):
    def form(self, **fields):
        return {"node": HUB, "action": "play", "sound": NET, "scope": "links", "at": "19:00", "days": [2], "date": "", "note": "", **fields}

    async def test_the_list_marks_priority_and_an_edit_keeps_it(self):
        made = await self.schedule(mode="priority")
        await self.schedule(times=["20:00"])
        _, info = await self.ask("GET", "/api/schedule", "ada")
        self.assertEqual([job.get("mode") for job in info["jobs"]], ["priority", None])
        # The page sends what it shows; one from before the choice sends nothing.
        for more, kept in (({"mode": "priority"}, "priority"), ({}, "priority"), ({"mode": "polite"}, None)):
            _, reply = await self.ask("PUT", f"/api/schedule/{made['id']}", "ada", self.form(**more))
            self.assertEqual(reply["job"].get("mode"), kept)
        self.assertEqual((await self.ask("PUT", f"/api/schedule/{made['id']}", "ada", self.form(mode="now")))[0], 400)

    async def test_every_play_sound_can_have_it_a_repeaters_too_and_no_other_action(self):
        async def here(_node):
            return True

        self.engine.on_own_asterisk = here
        for fields, mode in (({"node": REPEATER, "sound": "rebooted", "scope": "local"}, "priority"), ({"action": "disconnect_all"}, None)):
            _, reply = await self.ask("POST", "/api/schedule", "ada", self.form(mode="priority", **fields))
            self.assertEqual(reply["job"].get("mode"), mode, reply)
        await self.run_at(DAY, "19:00")
        self.assertIn(f"rpt localplay {REPEATER} {self.library}/rebooted", self.sent)


class StoredTests(PriorityCase):
    def old_file(self):
        path = self.root / "old.db"
        store = ScheduleStore(path)
        store.add(message(days=[2]))
        store.close()
        with contextlib.closing(sqlite3.connect(path)) as db:
            db.execute("ALTER TABLE jobs DROP COLUMN mode")
            db.commit()
        return path

    async def test_what_was_scheduled_before_and_an_older_backup_read_as_polite(self):
        path = self.old_file()
        store = ScheduleStore(path)
        self.addCleanup(store.close)
        self.assertEqual([job.mode for job in store.jobs()], ["polite"])
        await self.schedule(mode="priority")
        self.engine.schedule.restore_from(path)
        self.assertEqual([job.mode for job in self.jobs()], ["polite"])
        self.assertEqual((await self.schedule(mode="priority"))["mode"], "priority")

    async def test_the_settings_backup_carries_it(self):
        await self.schedule(mode="priority")
        self.engine.schedule.backup_to(self.root / "copy.db")
        self.engine.schedule.delete(self.jobs()[0].id)
        self.engine.schedule.restore_from(self.root / "copy.db")
        self.assertEqual([job.mode for job in self.jobs()], ["priority"])


class NoRolesTests(MessageScheduleCase):
    @staticmethod
    def nodes():
        return [node(HUB), node(EVENT_1)]

    async def test_nothing_is_offered_kept_or_sent_and_it_plays_at_once_as_ever(self):
        _, reply = await self.ask("POST", "/api/schedule", "ada", {
            "node": HUB, "action": "play", "sound": NET, "scope": "links", "at": "19:00", "days": [2], "mode": "priority"})
        self.assertNotIn("mode", reply["job"])
        _, info = await self.ask("GET", "/api/schedule", "op")
        self.assertNotIn("mode", info["jobs"][0])
        with contextlib.closing(sqlite3.connect(self.root / "schedule.db")) as db:
            self.assertEqual(db.execute("SELECT mode FROM jobs").fetchall(), [("",)])
        self.now = datetime(2026, 12, 16, 18, 59, 5, tzinfo=DENVER).timestamp()
        self.engine.look_ahead()
        self.assertEqual(self.engine.scheduled_actions.under_way(), [])
        await self.run_at(DAY, "19:00")
        self.assertEqual(self.sent, [f"rpt playback {HUB} {self.library}/{NET}"])


class DueTests(ActionsCase):
    async def test_a_priority_play_does_not_wait_for_the_other_actions_of_its_minute(self):
        async def link_first(job):
            if job.action == "connect":
                await self.quiet.wait()

        self.quiet.clear()
        self.actions.make_way = link_first
        self.job()
        play = self.job("play", mode="priority")
        due = asyncio.create_task(self.actions.run_due(DUE))
        async with asyncio.timeout(10):
            while not self.result(play):
                await asyncio.sleep(0)
        self.assertEqual((self.result(play), due.done()), (f"played {play.sound}", False))
        self.quiet.set()
        await due

    async def test_what_is_got_ready_ahead_is_for_one_play_and_each_play_has_its_own(self):
        later = DUE + timedelta(minutes=1)
        play = self.job("play", mode="priority", more_times=[f"{later:%H:%M}"])
        for moment in (DUE, later):
            self.actions.get_ready([moment])
            await asyncio.gather(*self.actions.under_way())
            await self.actions.run_due(moment)
            self.actions.get_ready([])  # with no wait since it was started
            await self.over()
        self.assertEqual(self.happened, ["ready", "way for play", f"play {play.sound}"] * 2)

    async def test_one_that_an_outside_node_would_hear_raises_no_flag(self):
        self.heard = {"1986": "1986 would hear it"}
        await self.actions.run_now(self.job("play", mode="priority"), by="ada", peer="")
        self.assertEqual(self.flags, [])


if __name__ == "__main__":
    unittest.main()
