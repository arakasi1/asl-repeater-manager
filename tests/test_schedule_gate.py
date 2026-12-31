"""Scheduled messages on a repeater behind an AMI gate (#373), which speaks them itself: over HTTP, with ``FakeGate`` in front
of it."""

import asyncio
import contextlib
import time
import unittest
from dataclasses import replace
from datetime import datetime
from unittest import mock

from test_gate_alerts import NOT_PERMITTED, FakeGate
from test_message_schedule import DENVER
from test_messages import HUB, NET
from test_repeater_announce import CANYON, RIDGE
from test_schedule_repeater import DAY, RepeaterMessageCase

from asl_rm import gate_messages, limited_view, scheduled_actions
from asl_rm.config import NodeInfo
from asl_rm.messages import Message
from asl_rm.wording import OnAir

NET_ON_AIR = (RIDGE, "The net is at eight.")
ID = "announcements/id"
BUSY = "1990 is already rendering a text; try again when it is done"
FULL = "1990 already has 5 rendered texts waiting; speak one, or wait until they expire"
TOO_MANY = "1990 has had 20 texts in a short time; wait a few minutes"
GONE = "no text with that id is waiting; it may have been spoken already or expired"
NO_ASTERISK = "Asterisk closed the session"
UNCHECKED = "Ridge Hill's gate didn't answer, so it couldn't be checked that it can say this"
NO_SUCH = "No such command 'gate features' (type 'core show help gate' for other possible commands)"
LATE = "(tried until 5 minutes after its time)"


def gate_message(text):
    """A message as it may be stored: longer than the dashboard's own limit, say."""
    return Message(ID, "ID", text, "en_US-amy-low")


class GateMessageCase(RepeaterMessageCase):
    """Net tonight on Ridge Hill, which speaks through its gate. The dashboard's clock runs on from ``self.now``."""

    async def get_application(self):
        self.set_at = time.monotonic()
        app = await super().get_application()
        self.reads, poll = 0, self.engine._poll_node

        async def polled(number):
            self.reads += 1
            return await poll(number)

        self.engine._poll_node = polled
        self.engine.clock = lambda: self.now + time.monotonic() - self.set_at
        for module, name, value in ((scheduled_actions, "AGAIN", 0.02), (scheduled_actions, "LOOK", 0.01)):
            patch = mock.patch.object(module, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        return app

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.at("19:00")

    def at(self, clock):
        self.set_at = time.monotonic()  # so that it is this time, however long the test took to get here
        self.now = datetime.fromisoformat(f"{DAY} {clock}").replace(tzinfo=DENVER).timestamp()

    def body(self, **fields):
        return super().body(**{"node": RIDGE, **fields})

    async def coming(self, node=RIDGE, user="op"):
        return await super().coming(node, user)

    async def last(self):
        return (await self.coming(user="ada"))[0]["last_result"]

    async def start(self, clock="19:00"):
        """What is due at that minute begins, some seconds into it as the schedule's loop has it."""
        self.at(f"{clock}:04")
        await self.engine.run_due(datetime.fromisoformat(f"{DAY} {clock}"))

    async def over(self):
        async with asyncio.timeout(20):
            await asyncio.gather(*self.engine.scheduled_actions.plays.values())

    async def asked(self, verb, times=1):
        """Until the gate has got that many of these commands."""
        await self.until(lambda: self.verbs().count(verb) >= times)

    async def still_waiting(self):
        """Until the busy repeater was read some more, by a play that waits for it."""
        reads = self.reads
        await self.until(lambda: self.reads > reads + 3)

    def refuses(self, verb, reason):
        self.gate.fixed = {f"gate {verb}": FakeGate.error(reason) if reason else None}

    def flag(self, user="op"):
        return limited_view.flags_for(self.engine, self.auth.get_user(user)).get(RIDGE, {}).get("reason")

    async def edit(self, text, name=NET, title="Net tonight"):
        status, reply = await self.call("ada", "edit", {"name": name, "title": title, "text": text, "voice": "en_US-amy-low", "node": HUB})
        self.assertEqual(status, 200, reply)


class PlayTests(GateMessageCase):
    async def test_the_repeater_speaks_the_finished_wording_itself(self):
        name = (await self.save(title="ID", text="{what} on the {club}. This is {callsign}.", node=HUB))["name"]
        made = await self.schedule(name=name, words={"what": "Net"})
        self.assertEqual((made["text"], made["problem"]), ("Net on the Ridge Club. This is N0RDG.", ""))
        rendered = self.rendered()
        await self.start()
        await self.over()
        self.assertEqual(self.gate.on_air, [(RIDGE, "Net on the Ridge Club. This is N, 0, R, D, G.")])
        self.assertEqual((self.sent, self.rendered(), self.flag()), ([], rendered, None))
        self.assertEqual(await self.last(), f"played {name}")
        self.assertEqual(self.logged()[-1], ("op", "scheduled play sound", RIDGE, name,
                                             f"played {name} · Net on the Ridge Club. This is N0RDG.", "done"))


    async def test_polite_waits_for_a_gap_and_priority_plays_over_whoever_talks(self):
        self.keyed = True
        await self.schedule()
        await self.schedule(name=(await self.save(title="ID", text="Now."))["name"], mode="priority")
        await self.start()
        await self.until(lambda: self.gate.on_air)
        await self.until(lambda: self.gate.waiting)
        self.assertEqual((self.gate.on_air, list(self.gate.waiting.values())), ([(RIDGE, "Now.")], [NET_ON_AIR]))
        self.keyed = False
        await self.over()
        self.assertEqual(self.gate.on_air[1:], [NET_ON_AIR])

    async def test_a_priority_one_is_made_in_the_minute_before_and_played_at_its_time(self):
        await self.schedule(mode="priority")
        self.at("18:59:05")
        self.engine.look_ahead()
        await asyncio.gather(*self.engine.scheduled_actions.under_way())
        self.assertEqual((self.verbs(), self.gate.on_air), (["features", "features", "render"], []))
        await self.start()
        await self.over()
        self.assertEqual((self.verbs()[3:], self.gate.on_air), (["speak"], [NET_ON_AIR]))

    async def test_the_gates_limit_counts_with_callsigns_spelled_out_and_not_the_dashboards(self):
        self.gate.max_chars, self.engine.sounds.max_chars = 40, 20
        self.engine.sounds.asl_tts = "/nowhere/asl-tts"  # nor does it need any speech of the dashboard's
        self.store.put(gate_message("This is N0RDG at 35 as spoken."))
        made = await self.schedule(name=ID)
        self.assertEqual(made["problem"], "")
        await self.start()
        await self.over()
        self.assertEqual(self.gate.on_air, [(RIDGE, "This is N, 0, R, D, G at 35 as spoken.")])
        self.store.put(gate_message("This is N0RDG at 41 as it is spoken."))
        why = "Ridge Hill's gate takes 40 characters at most, and this comes to 44 as it is spoken"
        self.assertEqual((await self.coming())[0]["problem"], why)
        await self.start()
        await self.over()
        self.assertEqual((await self.last(), self.verbs().count("render")), (f"failed: {why}", 1))

    async def test_run_now_plays_it_and_says_so_when_that_takes_long(self):
        made = await self.schedule()
        _, reply = await self.ask("POST", f"/api/schedule/{made['id']}/run", "ada", {})
        self.assertEqual((reply["result"], self.gate.on_air), (f"played {NET}", [NET_ON_AIR]))
        self.engine.turns.over(RIDGE)
        self.keyed = True
        with mock.patch.object(scheduled_actions, "RUN_NOW_WAIT", 0.05):
            _, reply = await self.ask("POST", f"/api/schedule/{made['id']}/run", "ada", {})
        self.assertEqual(reply["result"], "not played yet: it is tried for 5 minutes, and Last run will say how it went")
        await self.still_waiting()
        self.at("19:05:01")  # counted from when it was pressed
        await self.over()
        self.assertEqual((await self.last(), len(self.gate.on_air)), ("failed: Ridge Hill stayed busy for 5 minutes", 1))

    async def test_what_an_admin_set_on_its_own_radio_plays_too_and_anything_else_fails_as_before(self):
        self.stored(node=RIDGE)
        self.stored(node=RIDGE, at="19:01", scope="links")
        self.stored(node=RIDGE, at="19:02", sound="rebooted")
        for clock in ("19:00", "19:01", "19:02"):
            await self.start(clock)
            await self.over()
        self.assertEqual(self.gate.on_air, [NET_ON_AIR])
        why = "failed: Ridge Hill isn't on the dashboard's own Asterisk, so a scheduled sound can't play there"
        self.assertEqual([job.last_result for job in self.jobs()], [f"played {NET}", why, why])
        self.assertEqual(self.sent, [])


class PassingTests(GateMessageCase):
    CAUSES = (("features", None, "isn't answering"), ("render", None, "stopped answering"), ("render", BUSY, BUSY), ("render", FULL, FULL),
              ("render", TOO_MANY, TOO_MANY), ("render", NO_ASTERISK, NO_ASTERISK), ("speak", GONE, GONE), ("speak", NO_ASTERISK, NO_ASTERISK))

    async def asyncSetUp(self):
        await super().asyncSetUp()

        async def at_once(_seconds):
            await asyncio.sleep(0)

        self.engine.gate_speaker.sleep = at_once  # its own tries while another text is made

    async def test_it_is_tried_again_and_plays_once_the_cause_has_passed(self):
        for mode in ("polite", "priority"):
            await self.schedule(mode=mode)
            for verb, reason, _ in self.CAUSES:
                with self.subTest(mode=mode, verb=verb, reason=reason):
                    self.gate.asked.clear()
                    self.gate.on_air.clear()
                    self.refuses(verb, reason)
                    await self.start()
                    await self.asked(verb, 3)
                    self.assertEqual(self.gate.on_air, [])
                    self.at("19:04:50")
                    self.gate.fixed = {}
                    await self.over()
                    self.assertEqual((self.gate.on_air, await self.last(), self.flag()), ([NET_ON_AIR], f"played {NET}", None))
                    self.engine.turns.over(RIDGE)  # the next one is at the same time again
            for job in self.jobs():
                self.engine.schedule.delete(job.id)

    async def test_it_fails_with_the_cause_5_minutes_after_its_time_and_never_plays_later(self):
        await self.schedule(mode="priority")
        for verb, reason, why in self.CAUSES:
            with self.subTest(verb=verb, reason=reason):
                self.gate.asked.clear()
                self.refuses(verb, reason)
                await self.start()
                await self.asked(verb, 16 if reason == BUSY else 3)  # GateSpeaker asks 14 times by itself then
                self.at("19:05:00")
                await self.over()
                self.gate.fixed = {}
                result = await self.last()
                self.assertTrue(result.startswith("failed: Ridge Hill") and result.endswith(LATE) and why in result, result)
                self.assertEqual((self.gate.on_air, self.flag()), ([], f"Play sound {NET}: {result}"))
        self.assertEqual(self.engine.scheduled_actions.under_way(), [])

    async def test_a_text_that_is_still_there_is_played_and_not_made_again(self):
        await self.schedule(mode="priority")
        self.refuses("speak", NO_ASTERISK)
        await self.start()
        await self.asked("speak", 3)
        self.gate.fixed = {}
        await self.over()
        self.assertEqual((self.verbs().count("render"), self.gate.on_air), (1, [NET_ON_AIR]))

    async def test_in_the_minute_before_it_is_only_a_first_try(self):
        await self.schedule(mode="priority")
        self.refuses("render", FULL)
        self.at("18:59:05")
        self.engine.look_ahead()
        await asyncio.gather(*self.engine.scheduled_actions.under_way())
        self.assertEqual((await self.last(), self.flag()), ("", None))
        self.gate.fixed = {}
        await self.start()
        await self.over()
        self.assertEqual((self.gate.on_air, self.flag()), ([NET_ON_AIR], None))

    async def test_one_that_is_made_too_slowly_is_given_up_and_its_text_dropped(self):
        await self.schedule(mode="priority")
        self.gate.held = asyncio.Event()
        self.at("18:59:05")
        self.engine.look_ahead()  # and it takes until long after its time
        await self.until(lambda: self.gate.rendering)
        await self.start()
        self.at("19:05:01")
        await self.over()
        self.assertEqual(await self.last(), "failed: it couldn't play within 5 minutes of its time")
        await self.engine.gate_speaker.speech(CANYON, afresh=True)  # answered once the gate has seen the other session end
        self.gate.held.set()
        await self.until(lambda: not self.gate.rendering)
        self.assertEqual((self.gate.waiting, self.gate.on_air, self.verbs().count("speak")), ({}, [], 0))

    async def test_the_wait_for_a_gap_is_part_of_the_5_minutes(self):
        await self.schedule()
        self.keyed = True
        self.refuses("render", FULL)
        await self.start()
        await self.asked("render", 2)
        self.at("19:04:58")
        self.gate.fixed = {}
        await self.until(lambda: self.gate.waiting)
        await self.still_waiting()
        self.at("19:05:00")
        await self.over()
        self.keyed = False
        self.assertRegex(await self.last(), r"^failed: Ridge Hill stayed busy for [12] seconds$")
        self.assertEqual((self.gate.on_air, self.flag()), ([], f"Play sound {NET}: {await self.last()}"))

    async def test_a_minute_that_is_run_late_has_no_more_time_than_that(self):
        await self.schedule(mode="priority")
        self.at("19:05:01")
        await self.engine.run_due(datetime.fromisoformat(f"{DAY} 19:00"))
        await self.over()
        self.assertEqual((await self.last(), "render" in self.verbs(), self.gate.on_air),
                         ("failed: it couldn't play within 5 minutes of its time", False, []))

    async def test_a_time_that_the_clocks_skip_counts_from_when_they_jump(self):
        await self.schedule(times=["02:30"], days=[6], mode="priority")
        self.refuses("render", FULL)
        self.now = datetime(2027, 3, 14, 3, 0, 4, tzinfo=DENVER).timestamp()
        await self.engine.run_due(datetime(2027, 3, 14, 2, 30))
        await self.asked("render", 2)
        self.now += 300
        await self.over()
        self.assertTrue((await self.last()).endswith(LATE))

    async def test_one_still_waiting_when_its_next_time_comes_is_for_that_one_then(self):
        await self.schedule(times=["19:00", "19:03"])
        self.keyed = True
        await self.start()
        await self.asked("render")
        await self.start("19:03")
        self.at("19:07")
        self.keyed = False
        await self.over()
        self.assertEqual(self.gate.on_air, [NET_ON_AIR])


class OrderTests(GateMessageCase):
    """The order to play, which nobody should hear twice."""

    @contextlib.asynccontextmanager
    async def connection_taken(self):
        """The gate takes its time over another command on the connection the order goes over, so the order waits after all
        was looked at. ``ordered`` tells when it does."""
        held, answer, ask = asyncio.Event(), self.gate.answer, self.engine.gate_speaker.ask
        self.ordered = asyncio.Event()

        async def slowly(command):
            await held.wait()
            return await answer(command)

        async def noted(command, *how):
            if command.startswith("gate speak"):
                self.ordered.set()
            return await ask(command, *how)

        self.gate.answer, self.engine.gate_speaker.ask = slowly, noted
        count = len(self.gate.asked)
        asking = asyncio.create_task(self.engine.gate_speaker.speech(CANYON, afresh=True))
        await self.until(lambda: len(self.gate.asked) > count)
        try:
            yield
        finally:
            held.set()
            await asking
            self.gate.answer, self.engine.gate_speaker.ask = answer, ask

    async def test_no_answer_to_it_is_not_tried_again_and_says_that_it_may_have_played(self):
        for mode in ("polite", "priority"):
            with self.subTest(mode=mode):
                self.gate.asked.clear()
                made = await self.schedule(mode=mode)
                self.refuses("speak", None)
                await self.start()
                await self.over()
                result = await self.last()
                self.assertEqual(result, "failed: Ridge Hill's gate stopped answering: AMI closed the connection, so it isn't known whether it played")
                self.assertEqual((self.verbs().count("speak"), self.flag()), (1, f"Play sound {NET}: {result}"))
                self.engine.schedule.delete(made["id"])

    async def test_one_that_never_left_is_given_again(self):
        self.engine.pool.retry_after = 0
        await self.schedule()
        for down in (True, False):  # no connection to be had, or the one there was is closed by the time of the order
            with self.subTest(down=down):
                self.gate.on_air.clear()
                self.gate.asked.clear()
                self.keyed = True
                await self.start()
                await self.until(lambda: self.gate.waiting)
                await self.gate.stop()
                if not down:
                    await self.gate.start(self.gate.port)
                    reader, writer = await asyncio.open_connection("127.0.0.1", self.gate.port)
                    await reader.readline()  # by now the dashboard has seen the other one end
                    writer.close()
                tries, speak = [], self.engine.gate_speaker.ask

                async def noted(*asked):
                    tries.append(asked)
                    return await speak(*asked)

                self.engine.gate_speaker.ask = noted
                self.keyed = False
                await self.until(lambda: len(tries) >= 2)
                self.engine.gate_speaker.ask = speak
                if down:
                    await self.gate.start(self.gate.port)
                await self.over()
                self.assertEqual((self.gate.on_air, self.verbs(), await self.last()),
                                 ([NET_ON_AIR], ["features", "render", "speak"], f"played {NET}"))

    async def test_it_does_not_leave_once_it_is_too_late_paused_removed_edited_or_barred(self):
        async def pause(made):
            await self.ask("POST", f"/api/message-schedules/{made['id']}", body={"enabled": False})

        async def remove(made):
            await self.ask("DELETE", f"/api/message-schedules/{made['id']}")

        async def another(made):
            job = self.engine.schedule.get(made["id"])
            job.mode = "priority"
            self.engine.schedule.update(job)

        async def bar(_made):
            self.auth.update_user("eve", "operator", [HUB])

        async def late(_made):
            self.at("19:05")

        for change, why in ((pause, "skipped: it was paused while it waited to play"), (remove, "skipped: it was removed while it waited to play"),
                            (another, "skipped: it was edited while it waited to play"), (bar, "skipped: eve may not control 1990"),
                            (late, "failed: it couldn't play within 5 minutes of its time")):
            with self.subTest(change=change.__name__):
                self.auth.update_user("eve", "operator", [RIDGE])
                self.gate.waiting.clear()
                made = await self.schedule("eve")
                self.keyed = True
                await self.start()
                await self.until(lambda: self.gate.waiting)
                async with self.connection_taken():
                    self.keyed = False
                    await self.ordered.wait()
                    await change(made)
                await self.over()
                self.assertEqual((self.gate.on_air, self.verbs().count("speak"), self.logged()[-1][4].split(" · ")[0]), ([], 0, why))
                for job in self.jobs():
                    self.engine.schedule.delete(job.id)


class LastingTests(GateMessageCase):
    async def fails(self, why, renders=0):
        """What is due fails at once with ``why``, after so many texts were asked for."""
        self.gate.asked.clear()
        await self.start()
        await self.over()
        self.assertEqual((await self.last(), self.flag()), (f"failed: {why}", f"Play sound {self.jobs()[0].sound}: failed: {why}"))
        self.assertEqual((self.verbs().count("render"), self.gate.on_air), (renders, []))

    async def test_a_gate_that_cannot_speak(self):
        await self.schedule()
        none = "its gate offers neither speech nor sounds to the dashboard's login: both are off there, or can't work, or the login is read-only"
        for reply, why in ((FakeGate.error(NO_SUCH), "its own has no gate in front of it that can speak or play sounds"),
                           (FakeGate.error(NOT_PERMITTED), "its gate is an older one that can't speak or play sounds"),
                           (FakeGate.lines(f"play nodes={RIDGE}"), "its gate doesn't offer speech"), (FakeGate.lines(), none)):
            with self.subTest(why):
                self.gate.fixed = {"gate features": reply}
                await self.fails(f"Ridge Hill isn't on the dashboard's own Asterisk, and {why}")

    async def test_what_the_gate_refuses_for_good(self):
        await self.schedule()
        for verb in ("render", "speak"):
            for reason in ("speak is not enabled", "login is read-only", "the text has a character that can't be spoken: *",
                           "the text is longer than 5 characters", "the text-to-speech program failed"):
                with self.subTest(verb=verb, reason=reason):
                    self.refuses(verb, reason)
                    await self.fails(f"Ridge Hill's gate: {reason}", renders=1)
                    self.gate.waiting.clear()

    async def test_what_the_dashboard_can_tell_takes_no_place_at_the_gate(self):
        await self.save(title="ID", text="{what} is on.", node=HUB)
        await self.schedule(name=ID, words={"what": "The net"})
        for text, why in (("{what} is at {where}.", "fill in where first"), ("{what} * on.", "Ridge Hill's gate can't speak “*”"),
                          ("{what} is on. " * 30, "Ridge Hill's gate takes 300 characters at most, and this comes to 449 as it is spoken"),
                          ("", "this one has no wording, and Ridge Hill can only speak: it can't play the dashboard's recordings")):
            with self.subTest(why):
                self.store.put(gate_message(text.strip()))
                if not text:
                    (self.library / "announcements" / "id.ulaw").write_bytes(b"recorded")
                await self.fails(why)

    async def test_a_missing_callsign(self):
        self.engine.words.nodes = {RIDGE: OnAir("Ridge Club")}
        self.stored(node=RIDGE, sound=ID)
        self.store.put(gate_message("This is {callsign}."))
        await self.fails("Ridge Hill has no callsign set, so it can't say this: set callsign for 1990 in nodes.ini")


class ChangedTests(GateMessageCase):
    """One that is changed after its time has come."""

    async def pause(self, made):
        await self.ask("POST", f"/api/message-schedules/{made['id']}", body={"enabled": False})

    async def remove(self, made):
        await self.ask("DELETE", f"/api/message-schedules/{made['id']}")

    async def another(self, made):
        job = self.engine.schedule.get(made["id"])
        job.mode = "priority"
        self.engine.schedule.update(job)

    async def bar(self, _made):
        self.auth.update_user("eve", "operator", [HUB])

    async def changed(self, reach):
        """Change one in every way once ``reach`` has got it somewhere; it never plays. ``reach`` returns what lets it go on."""
        for change, why in ((self.pause, "it was paused while it waited to play"), (self.remove, "it was removed while it waited to play"),
                            (self.another, "it was edited while it waited to play"), (self.bar, "eve may not control 1990")):
            with self.subTest(change.__name__):
                self.auth.update_user("eve", "operator", [RIDGE])
                self.gate.waiting.clear()
                self.gate.asked.clear()
                made = await self.schedule("eve")
                go_on = await reach()
                await change(made)
                go_on()
                await self.over()
                self.assertEqual((self.gate.on_air, self.verbs().count("speak"), self.logged()[-1][4].split(" · ")[0]), ([], 0, f"skipped: {why}"))
                self.assertEqual(self.flag("ada") is None, change != self.bar)
                for job in self.jobs():
                    self.engine.schedule.delete(job.id)

    async def test_while_it_is_made(self):
        async def reach():
            self.gate.held = asyncio.Event()
            await self.start()
            await self.asked("render")
            return self.gate.held.set

        await self.changed(reach)

    async def test_while_it_is_looked_up_where_the_repeater_is(self):
        here = self.engine.on_own_asterisk

        async def reach():
            asked, go_on = asyncio.Event(), asyncio.Event()

            async def slowly(node):
                asked.set()
                await go_on.wait()
                return await here(node)

            self.engine.on_own_asterisk = slowly
            await self.start()
            await asked.wait()
            self.engine.on_own_asterisk = here
            return go_on.set

        await self.changed(reach)

    async def test_while_it_waits_for_a_gap(self):
        async def reach():
            self.keyed = True
            await self.start()
            await self.until(lambda: self.gate.waiting)
            await self.still_waiting()
            return lambda: setattr(self, "keyed", False)

        await self.changed(reach)

    async def test_while_it_is_tried_again(self):
        async def reach():
            self.refuses("render", FULL)
            await self.start()
            await self.asked("render", 2)
            return self.gate.fixed.clear

        await self.changed(reach)

    async def test_new_wording_after_it_was_made_is_made_and_said_within_the_same_5_minutes(self):
        self.keyed = True
        await self.schedule()
        await self.start()
        await self.until(lambda: self.gate.waiting)
        self.at("19:04:00")
        await self.edit("The net is off.")
        self.keyed = False
        await self.over()
        self.assertEqual(self.gate.on_air, [(RIDGE, "The net is off.")])
        self.keyed = True
        await self.start()
        await self.until(lambda: len(self.gate.waiting) == 2)
        await self.edit("The net is on.")
        self.gate.held = asyncio.Event()  # making the new one takes too long
        self.keyed = False
        await self.until(lambda: self.gate.rendering)
        self.at("19:05:01")
        await self.over()
        self.assertEqual((await self.last(), len(self.gate.on_air)), ("failed: it couldn't play within 5 minutes of its time", 1))

    async def test_new_wording_in_the_minute_before(self):
        await self.schedule(mode="priority")
        self.at("18:59:05")
        self.engine.look_ahead()
        await asyncio.gather(*self.engine.scheduled_actions.under_way())
        await self.edit("The net is off.")
        await self.start()
        await self.over()
        self.assertEqual(self.gate.on_air, [(RIDGE, "The net is off.")])

    async def test_the_service_stops_while_it_is_made(self):
        await self.schedule()
        self.gate.held = asyncio.Event()
        await self.start()
        await self.asked("render")
        task, = self.engine.scheduled_actions.under_way()
        task.cancel()
        await asyncio.wait({task})
        self.assertEqual((await self.last(), self.verbs().count("speak")), ("failed: the dashboard was stopped while this ran", 0))


class StartedAgainTests(GateMessageCase):
    """One that was edited while it waited, and whose new time comes, or that someone runs, before it has given up."""

    async def put(self, job, at="19:02", **fields):
        status, reply = await self.ask("PUT", f"/api/schedule/{job.id}", "ada", {
            "node": RIDGE, "action": "play", "at": at, "sound": NET, "scope": "local", "days": [2], "mode": "priority", **fields})
        self.assertEqual(status, 200, reply)

    def told(self):
        return [row[4].split(" · ")[0] for row in self.logged() if row[1] == "scheduled play sound"]

    async def ended(self):
        """Until every start of it is over, the first ones too."""
        async with asyncio.timeout(20):
            await asyncio.gather(*self.engine.scheduled_actions.under_way())

    EDITED = "skipped: it was edited while it waited to play"

    async def test_its_new_time_plays_while_the_old_one_still_waits_for_a_gap(self):
        job = self.stored(node=RIDGE)
        self.keyed = True
        await self.start()
        await self.until(lambda: self.gate.waiting)
        await self.put(job)
        await self.start("19:02")
        await self.over()
        self.assertEqual((self.gate.on_air, await self.last()), ([NET_ON_AIR], f"played {NET}"))
        self.keyed = False
        await self.ended()
        self.assertEqual((self.gate.on_air, self.told(), self.flag()), ([NET_ON_AIR], [f"played {NET}", self.EDITED], None))
        self.assertEqual(await self.last(), f"played {NET}")  # and not how the old one ended, later

    async def test_run_now_after_the_edit(self):
        job = self.stored(node=RIDGE)
        self.keyed = True
        await self.start()
        await self.still_waiting()
        await self.put(job, "19:00")
        _, reply = await self.ask("POST", f"/api/schedule/{job.id}/run", "ada", {})
        self.assertEqual((reply["result"], self.gate.on_air), (f"played {NET}", [NET_ON_AIR]))
        self.keyed = False
        await self.ended()
        self.assertEqual((self.gate.on_air, await self.last()), ([NET_ON_AIR], f"played {NET}"))

    async def test_while_the_old_one_is_tried_again(self):
        job = self.stored(node=RIDGE)
        self.refuses("render", FULL)
        with mock.patch.object(scheduled_actions, "AGAIN", 0.3):
            await self.start()
            await self.asked("render")
            await self.put(job, "19:01")
            self.gate.fixed = {}
            await self.start("19:01")
            await self.ended()
        self.assertEqual((self.gate.on_air, await self.last(), sorted(self.told())), ([NET_ON_AIR], f"played {NET}", [f"played {NET}", self.EDITED]))

    async def test_edited_there_and_back_only_the_last_start_plays(self):
        job = self.stored(node=RIDGE)
        self.keyed = True
        await self.start()
        await self.still_waiting()
        for mode, clock in (("priority", "19:01"), ("polite", "19:02")):
            self.refuses("speak", NO_ASTERISK)
            await self.put(job, clock, mode=mode, owner="ada")
            await self.start(clock)
            await self.still_waiting() if mode == "polite" else await self.asked("speak")
        self.gate.fixed = {}
        self.keyed = False
        await self.ended()
        self.assertEqual((self.gate.on_air, await self.last()), ([NET_ON_AIR], f"played {NET}"))
        self.assertEqual(sorted(self.told()), [f"played {NET}", self.EDITED, self.EDITED])

    async def test_the_old_one_leaves_the_new_ones_time_and_what_is_ready_for_it_alone(self):
        job = self.stored(node=RIDGE, mode="priority")
        here, asked, go_on = self.engine.on_own_asterisk, asyncio.Event(), asyncio.Event()

        async def slowly(node):
            asked.set()
            await go_on.wait()
            return await here(node)

        self.engine.on_own_asterisk = slowly
        await self.start()  # the old one is still being looked up
        await asked.wait()
        self.engine.on_own_asterisk = here
        await self.put(job, "19:01", note="new", mode="priority", scope="local", sound=(await self.save(title="ID", text="Now."))["name"])
        self.at("19:00:30")
        self.engine.look_ahead()
        await self.asked("render")
        go_on.set()
        await self.until(lambda: self.told() == [self.EDITED])
        self.refuses("speak", NO_ASTERISK)
        await self.start("19:01")
        await self.asked("speak")
        self.at("19:05:50")  # more than 5 minutes after the old time
        self.gate.fixed = {}
        await self.over()
        self.assertEqual((self.gate.on_air, self.verbs().count("render")), ([(RIDGE, "Now.")], 1))


class SetTests(GateMessageCase):
    """Adding, previewing and resuming ask the gate, and nothing else does."""

    async def both(self, **fields):
        """What previewing and adding one answer."""
        return [await self.ask("POST", f"/api/message-schedules{path}", body=self.body(**fields)) for path in ("/preview", "")]

    async def test_a_gate_that_can_say_it(self):
        for status, reply in await self.both():
            self.assertEqual((status, "unchecked" in reply), (200, False), reply)
        self.assertEqual((len(self.jobs()), set(self.verbs())), (1, {"features"}))
        status, reply = await self.ask("POST", f"/api/message-schedules/{self.jobs()[0].id}", body={"enabled": True})
        self.assertEqual((status, reply["schedule"]["enabled"], "unchecked" in reply), (200, True, False))

    async def test_a_gate_that_says_it_cannot_speak(self):
        job = self.stored(node=RIDGE, enabled=False)
        self.gate.fixed = {"gate features": FakeGate.error(NOT_PERMITTED)}
        why = "Ridge Hill isn't on the dashboard's own Asterisk, and its gate is an older one that can't speak or play sounds"
        answers = await self.both()
        for path, user in ((f"/api/message-schedules/{job.id}", "op"), (f"/api/schedule/{job.id}", "ada")):
            answers.append(await self.ask("POST", path, user, {"enabled": True}))
        self.assertEqual([(status, reply["error"]) for status, reply in answers], [(400, why)] * 4)
        self.assertEqual([job.enabled for job in self.jobs()], [False])

    async def test_a_message_that_cannot_be_said_there_whether_the_gate_answers_or_not(self):
        recorded = (await self.recording())["name"]
        await self.save(title="ID", text="{what} is on.", node=HUB)
        self.store.put(replace(gate_message("Net * soon."), name="announcements/odd", title="Odd"))
        for reply in ((), (None,)):
            self.gate.fixed = dict.fromkeys(("gate features",) if reply else (), None)
            for fields, why in (
                ({"name": recorded}, "this one has no wording, and Ridge Hill can only speak: it can't play the dashboard's recordings"),
                ({"name": ID}, "fill in what first"), ({"name": "announcements/odd"}, "Ridge Hill's gate can't speak “*”")):
                with self.subTest(silent=bool(reply), why=why):
                    self.assertEqual([(status, reply.get("error")) for status, reply in await self.both(**fields)], [(400, why)] * 2)
        self.assertEqual(self.jobs(), [])

    async def test_one_that_is_too_long_for_the_gate(self):
        job = self.stored(node=RIDGE, enabled=False)
        self.gate.max_chars = 15
        why = "Ridge Hill's gate takes 15 characters at most, and this comes to 20 as it is spoken"
        answers = [*await self.both(), await self.ask("POST", f"/api/message-schedules/{job.id}", body={"enabled": True})]
        self.assertEqual([(status, reply["error"]) for status, reply in answers], [(400, why)] * 3)

    async def test_a_silent_gate_holds_nobody_up_and_the_answer_says_that_it_was_not_checked(self):
        await self.gate.stop()
        self.gate.max_chars = 15
        for status, reply in await self.both():
            self.assertEqual((status, reply.get("unchecked")), (200, UNCHECKED), reply)
        job, = self.jobs()
        for path, user in ((f"/api/message-schedules/{job.id}", "op"), (f"/api/schedule/{job.id}", "ada")):
            await self.ask("POST", path, user, {"enabled": False})
            status, reply = await self.ask("POST", path, user, {"enabled": True})
            self.assertEqual((status, reply["unchecked"]), (200, UNCHECKED))
        self.assertTrue(self.jobs()[0].enabled)

    async def test_the_repeaters_own_announce_is_told_that_the_gate_is_only_silent(self):
        for reply, silent in ((None, True), (FakeGate.error(NOT_PERMITTED), None)):
            self.gate.fixed = {"gate features": reply}
            _, offer = await self.ask("GET", f"/api/sounds/repeater?node={RIDGE}")
            self.assertEqual((bool(offer["why"]), offer.get("silent")), (True, silent))

    async def test_a_gate_that_takes_its_time_is_not_waited_for(self):
        held, answer = asyncio.Event(), self.gate.answer
        self.addCleanup(held.set)

        async def slowly(command):
            await held.wait()
            return await answer(command)

        self.gate.answer = slowly
        with mock.patch.object(gate_messages, "PATIENCE", 0.05):
            self.assertEqual([reply.get("unchecked") for _, reply in await self.both()], [UNCHECKED] * 2)

    async def test_the_form_does_not_ask_with_every_change_but_saving_does(self):
        later, clock = 0, self.engine.gate_speaker.clock
        self.engine.gate_speaker.clock = lambda: clock() + later
        for reply, asked in ((FakeGate.lines(f"speak nodes={RIDGE} max_chars=300"), 1), (None, 2)):  # a silent one is asked twice
            later += 3600
            self.gate.asked.clear()
            self.gate.fixed = {"gate features": reply}
            for at in ("19:00", "20:00", "21:00"):
                await self.ask("POST", "/api/message-schedules/preview", body=self.body(times=[at]))
            self.assertEqual(self.verbs(), ["features"] * asked)
            await self.schedule()
            self.assertEqual(self.verbs(), ["features"] * asked * 2)

    async def test_listing_pausing_and_removing_never_ask(self):
        await self.schedule(name=(await self.save(title="ID", text="This is {callsign}.", node=HUB))["name"])
        self.stored(node=CANYON)
        self.gate.asked.clear()
        self.gate.speak = False
        row, = await self.coming()
        self.assertEqual((row["text"], row["problem"]), ("This is N0RDG.", ""))
        for number in (RIDGE, CANYON):
            row, = await self.coming(number)
            status, reply = await self.ask("POST", f"/api/message-schedules/{row['id']}", body={"enabled": False})
            self.assertEqual((status, reply["schedule"]["enabled"]), (200, False))
            self.assertEqual((await self.ask("DELETE", f"/api/message-schedules/{row['id']}"))[0], 200)
        self.assertEqual((self.jobs(), self.gate.asked), ([], []))

    async def test_only_who_may_control_the_repeater_may(self):
        job = self.stored(node=RIDGE)
        for user, status in (("eve", 403), ("vi", 401), (None, 401)):
            for method, path, body in (("POST", "", self.body()), ("POST", "/preview", self.body()), ("GET", f"?node={RIDGE}", None),
                                       ("POST", f"/{job.id}", {"enabled": True}), ("DELETE", f"/{job.id}", None)):
                self.assertEqual((await self.ask(method, f"/api/message-schedules{path}", user, body))[0], status)
        self.assertEqual(self.gate.asked, [])


class NoRolesTests(GateMessageCase):
    """The same nodes with no ``role``: a sound is sent as a file at once, however busy the node, and no gate is asked."""

    @staticmethod
    def nodes():
        return [replace(config, network=NodeInfo()) for config in RepeaterMessageCase.nodes()]

    async def test_nothing_changed(self):
        self.keyed = True
        self.stored(node=RIDGE, owner="op")
        self.at("18:59:05")
        self.engine.look_ahead()
        await self.start()
        self.assertEqual((self.sent, self.jobs()[0].last_result), ([f"rpt localplay {RIDGE} {self.library}/{NET}"], f"played {NET}"))
        self.assertEqual((self.gate.asked, self.logged()[-1][4]), ([], f"played {NET}"))


if __name__ == "__main__":
    unittest.main()
