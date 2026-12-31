"""A scheduled link's alert and a scheduled message take turns on a repeater (#375): over HTTP with ``FakeGate`` in front of
Ridge Hill and Canyon Point, and with the whole of a scheduled link on the demo network."""

import asyncio
import unittest
from dataclasses import replace
from datetime import datetime
from unittest import mock

from test_gate_alerts import DemoCase, FakeGate
from test_link_alerts import LEAVES, LEFT
from test_message_schedule import DENVER
from test_messages import AMY, HUB, NET, node
from test_repeater_announce import CANYON, MESA, RIDGE
from test_schedule_gate import NET_ON_AIR, GateMessageCase
from test_schedule_repeater import DAY, JINGLE
from test_scheduled_links import EVENT_1, EVENT_GUEST, SILENT, SUNDAY, at

from asl_rm import scheduled_actions, scheduled_links_runner
from asl_rm.ami import AmiError, AmiNotSent
from asl_rm.link_alerts import BEFORE, TEXT, Say, load
from asl_rm.messages import Message, MessageStore
from asl_rm.schedule import Job
from asl_rm.scheduled_links import ScheduledLink, ScheduledLinkStore

ALERT = "The club net is next."
FIRST = "a scheduled link's alert goes first on Ridge Hill"
IN_VAIN = "it couldn't play within 5 minutes of its time"
JINGLE_SECONDS = 60


class TurnsCase(GateMessageCase):
    """Net tonight at 19:00 on Ridge Hill, and scheduled links whose warning is due when a test wants it. A sound of the gate's
    takes 2.4 seconds."""

    def more_stores(self):
        return {"scheduled_links": ScheduledLinkStore(self.root / "scheduled_links.db")}

    async def get_application(self):
        app = await super().get_application()
        self.looks, in_the_way, self.alert_looks, playing = 0, self.engine.turns.in_the_way, 0, self.engine.turns.playing

        def looked(*asked):
            self.looks += 1
            return in_the_way(*asked)

        def alert_looked(number):
            self.alert_looks += 1
            return playing(number)

        self.engine.turns.in_the_way, self.engine.link_alerts.turns = looked, mock.Mock(wraps=self.engine.turns, playing=alert_looked)
        player = self.engine.link_alerts
        player.monotonic, player.sleep = lambda: self.engine.clock(), self.sleep
        player.speakers[0].here = self.engine.on_own_asterisk  # what RepeaterCase put there
        return app

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.ticks = []
        self.at("18:58")

    async def asyncTearDown(self):
        for tick in self.ticks:
            tick.cancel()
        await asyncio.gather(*self.ticks, return_exceptions=True)
        await super().asyncTearDown()

    async def sleep(self, seconds):
        until = self.engine.clock() + seconds
        while self.engine.clock() < until:
            await asyncio.sleep(0.005)

    def link(self, due="19:00", number=RIDGE):
        """A scheduled link that starts 10 minutes after its warning is due."""
        self.engine.link_runner.lead = 600
        start = f"{due[:3]}{int(due[3:]) + 10}"
        return self.engine.scheduled_links.add(ScheduledLink("Club net", number, HUB, start, "21:00", [2], "ada", alerts={
            **SILENT, BEFORE: Say(TEXT, text=ALERT)}), self.engine.clock())

    async def tick(self):
        """The scheduled links' loop comes round; returns once the alerts are made."""
        self.ticks.append(asyncio.create_task(self.engine.link_runner.tick(self.engine.clock())))
        await self.until(lambda: [text for _, text in self.gate.waiting.values()].count(ALERT) or self.alert_told())

    def alert_told(self):
        return [row[4].removeprefix("Club net · warning before the start: ") for row in self.logged() if row[1] == "scheduled link alert"]

    async def held(self):
        """Until a message has looked some more times whether it is its turn, and it isn't."""
        looks = self.looks
        await self.until(lambda: self.looks > looks + 5)

    async def play(self, clock="19:00"):
        await self.start(clock)
        await self.over()

    async def results(self, number=RIDGE):
        return [item["last_result"] for item in await self.coming(number, "ada")]


class AlertFirstTests(TurnsCase):
    async def test_due_together_the_alert_plays_first_and_the_message_once_it_is_over(self):
        for mode in ("polite", "priority"):
            with self.subTest(mode=mode):
                self.gate.on_air.clear()
                self.at("18:59:10")
                link, made = self.link(), await self.schedule(mode=mode)
                await self.tick()
                await self.start()
                await self.until(lambda: self.gate.on_air)
                await self.held()
                self.assertEqual(self.gate.on_air, [(RIDGE, ALERT)])
                self.at("19:00:20")
                await self.over()
                self.assertEqual((self.gate.on_air[1:], await self.last(), self.flag()), ([NET_ON_AIR], f"played {NET}", None))
                self.engine.scheduled_links.delete(link.id)
                self.engine.schedule.delete(made["id"])

    async def test_it_waits_too_while_the_alert_waits_for_a_gap_and_while_it_is_made(self):
        self.link()
        await self.schedule(mode="priority")
        self.keyed = True
        self.at("18:59:10")
        await self.tick()
        await self.start()
        await self.held()
        self.assertEqual(self.gate.on_air, [])
        self.keyed = False
        await self.until(lambda: self.gate.on_air)
        self.at("19:01")
        await self.over()
        self.assertEqual(self.gate.on_air, [(RIDGE, ALERT), NET_ON_AIR])

    async def test_an_alert_that_is_due_goes_first_before_the_loop_has_come_round(self):
        self.link()
        await self.schedule(mode="priority")
        await self.start()
        await self.held()
        self.assertEqual(self.gate.on_air, [])
        await self.tick()
        await self.until(lambda: self.gate.on_air)
        self.at("19:01")
        await self.over()
        self.assertEqual(self.gate.on_air, [(RIDGE, ALERT), NET_ON_AIR])

    async def test_a_message_starts_only_when_it_is_over_before_the_alert_is_due(self):
        self.link("19:01")
        await self.schedule(mode="priority")
        await self.start()  # at 19:00:04, with 7.4 seconds to play
        await self.over()
        self.assertEqual(self.gate.on_air, [NET_ON_AIR])
        self.at("19:00:50")
        await self.schedule(mode="priority", times=["19:02"], date=DAY, days=[])
        await self.tick()
        self.at("19:00:54")
        await self.engine.run_due(datetime.fromisoformat(f"{DAY} 19:02"))
        await self.held()
        self.assertEqual(len(self.gate.on_air), 1)
        self.at("19:01")
        await self.until(lambda: len(self.gate.on_air) == 2)
        self.at("19:01:10")
        await self.over()
        self.assertEqual(self.gate.on_air[1:], [(RIDGE, ALERT), NET_ON_AIR])

    async def test_nothing_slips_in_while_the_order_waits_for_the_connection(self):
        await self.schedule(mode="priority")
        ask, ordered, held = self.engine.gate_speaker.ask, asyncio.Event(), asyncio.Event()

        async def slowly(command, *how):
            if command.startswith("gate speak"):
                ordered.set()
                await held.wait()
            return await ask(command, *how)

        self.engine.gate_speaker.ask = slowly
        await self.start()
        await ordered.wait()
        self.link()
        held.set()
        await self.held()
        self.assertEqual((self.gate.on_air, self.verbs().count("speak")), ([], 0))

    async def test_on_the_dashboards_own_asterisk_it_is_the_same(self):
        self.link(number=MESA)
        for mode in ("polite", "priority"):
            await self.schedule(node=MESA, mode=mode)
        self.at("18:59:10")
        self.ticks.append(asyncio.create_task(self.engine.link_runner.tick(self.engine.clock())))
        await self.start()
        await self.until(lambda: self.sent)
        await self.held()
        self.assertEqual((len(self.sent), len(self.alert_told())), (1, 1))
        self.assertNotIn(NET, self.sent[0])
        self.at("19:00:30")
        await self.until(lambda: len(self.sent) == 2)
        await self.held()
        self.assertEqual(len(self.sent), 2)  # nor do two messages overlap
        self.at("19:01")
        await self.over()
        self.assertEqual(self.sent[1:], [f"rpt localplay {MESA} {self.library}/{NET}"] * 2)
        self.assertEqual(await self.results(MESA), [f"played {NET}"] * 2)


class InVainTests(TurnsCase):
    async def test_after_5_minutes_it_fails_and_says_what_it_waited_for(self):
        for number, name in ((RIDGE, "Ridge Hill"), (MESA, "Mesa Peak")):
            with self.subTest(name):
                self.keyed = True  # so that the alert waits as long as it may
                link = self.link(number=number)
                await self.schedule(node=number, mode="priority")
                self.at("18:59:10")
                self.ticks.append(asyncio.create_task(self.engine.link_runner.tick(self.engine.clock())))
                await self.start()
                await self.held()
                self.at("19:04:50")
                await self.held()
                self.at("19:05:00")
                await self.over()
                why = f"failed: {IN_VAIN}: a scheduled link's alert goes first on {name}"
                self.assertEqual(await self.results(number), [why])
                self.assertEqual(self.engine.schedule.flags.unseen("op", [number])[number]["reason"], f"Play sound {NET}: {why}")
                self.assertEqual((self.gate.on_air, self.sent, self.alert_told()), ([], [], []))
                self.engine.scheduled_links.delete(link.id)
                self.engine.schedule.delete(self.jobs()[0].id)

    async def test_on_the_own_asterisk_a_polite_one_has_no_more_than_that_for_its_gap_after_the_alert(self):
        self.link(number=MESA)
        await self.schedule(node=MESA)
        await self.start()
        await self.held()
        self.keyed = True
        self.engine.scheduled_links.set_enabled(1, False, self.engine.clock())
        await self.still_waiting()
        self.at("19:05:00")
        await self.over()
        self.assertRegex((await self.results(MESA))[0], "^failed: Mesa Peak stayed busy for ")
        self.assertEqual(self.sent, [])

    async def test_one_paused_edited_removed_or_barred_while_it_waits_does_not_play(self):
        async def pause(made):
            await self.ask("POST", f"/api/message-schedules/{made['id']}", body={"enabled": False})

        async def edit(made):
            job = self.engine.schedule.get(made["id"])
            job.mode = "polite"
            self.engine.schedule.update(job)

        async def remove(made):
            await self.ask("DELETE", f"/api/message-schedules/{made['id']}")

        async def bar(made):
            self.auth.update_user("op", "operator", [HUB])

        link = self.link()
        for change, why in ((pause, "it was paused while it waited to play"), (edit, "it was edited while it waited to play"),
                            (remove, "it was removed while it waited to play"), (bar, "op may not control 1990")):
            with self.subTest(why):
                self.engine.scheduled_links.set_enabled(link.id, True, self.engine.clock())
                made = await self.schedule(mode="priority")
                await self.start()
                await self.held()
                await change(made)
                self.engine.scheduled_links.set_enabled(link.id, False, self.engine.clock())
                await self.over()
                self.assertTrue(self.logged()[-1][4].startswith(f"skipped: {why}"), self.logged()[-1])
                self.assertEqual(self.gate.on_air, [])
                for job in self.jobs():
                    self.engine.schedule.delete(job.id)

    async def test_run_now_says_what_it_waits_for(self):
        self.link(number=MESA)
        made = await self.schedule(node=MESA, mode="priority")
        self.at("19:00:01")
        with mock.patch.object(scheduled_actions, "RUN_NOW_WAIT", 0.1):
            _, reply = await self.ask("POST", f"/api/schedule/{made['id']}/run", "ada", {})
        self.assertEqual(reply["result"], "not played yet: a scheduled link's alert goes first on Mesa Peak; Last run will say how it went")


class GivenUpTests(TurnsCase):
    """An alert that doesn't play is in nobody's way."""

    async def waits(self):
        await self.schedule(mode="priority")
        self.at("18:59:10")
        await self.tick()
        await self.start()

    async def test_one_whose_link_is_paused_or_removed_while_it_waits_for_a_gap(self):
        self.keyed = True
        for change in (lambda link: self.engine.scheduled_links.set_enabled(link.id, False, self.engine.clock()),
                       lambda link: self.engine.scheduled_links.delete(link.id)):
            self.gate.on_air.clear()
            self.engine.turns.over(RIDGE)
            link = self.link()
            await self.waits()
            await self.held()
            self.assertEqual(self.gate.on_air, [])
            change(link)
            await self.over()
            self.assertEqual(self.gate.on_air, [NET_ON_AIR])
            self.engine.schedule.delete(self.jobs()[0].id)

    def on_hub(self, linked):
        """Whether Ridge Hill is linked to the hub, as both ends show it."""
        async def poll(number):
            other, direction = (HUB, "OUT") if number == RIDGE else (RIDGE, "IN")
            up = linked() and number in (RIDGE, HUB)
            return {"node": number, "online": True, "rx_keyed": self.keyed, "conns": [
                {"node": other, "direction": direction, "state": "ESTABLISHED", "mode": "Transceive"}] if up else []}

        self.engine._poll_node = poll

    async def test_one_whose_start_would_change_nothing_unless_that_changes_in_its_time(self):
        there = self.keyed = True
        self.on_hub(lambda: there)
        self.link()
        with mock.patch.object(scheduled_links_runner, "ASK_AGAIN", 0.05):
            await self.waits()
            await self.over()
            self.assertEqual((self.gate.on_air, self.alert_told()), ([NET_ON_AIR], []))  # so it may still play
            there = False
            self.at("19:01")
            await self.until(lambda: self.engine.turns.in_the_way(RIDGE, 1) == FIRST)
            await self.engine.run_due(datetime.fromisoformat(f"{DAY} 19:00"))
            await self.held()
            self.assertEqual(len(self.gate.on_air), 1)
            self.keyed = False
            await self.until(lambda: len(self.gate.on_air) == 2)
            self.at("19:01:30")
            await self.over()
        self.assertEqual(self.gate.on_air, [NET_ON_AIR, (RIDGE, ALERT), NET_ON_AIR])

    async def test_nothing_is_read_for_one_that_no_message_waits_for(self):
        self.keyed = True
        self.on_hub(lambda: True)
        self.link()
        read, poll = [], self.engine._poll_node

        async def noted(number):
            read.append(number)
            return await poll(number)

        self.engine._poll_node = noted
        self.at("19:00")
        with mock.patch.object(scheduled_links_runner, "ASK_AGAIN", 0.05):
            await self.tick()
            await self.until(lambda: read.count(RIDGE) > 3)
        self.assertNotIn(HUB, read[read.index(RIDGE):])

    async def test_one_that_is_skipped_or_fails(self):
        for reason, told in (("the text has a character that isn't allowed", "skipped"), ("the speech program failed", "failed")):
            with self.subTest(reason):
                self.gate.on_air.clear()
                self.gate.fixed = {f"gate render {RIDGE} {ALERT}": FakeGate.error(reason)}
                link = self.link()
                await self.schedule(mode="priority")
                await self.start()
                self.ticks.append(asyncio.create_task(self.engine.link_runner.tick(self.engine.clock())))
                await self.over()
                self.assertEqual(self.gate.on_air, [NET_ON_AIR])
                # Not the last one there: alerts are logged by the dashboard's clock, which start() sets back.
                self.assertIn(f"{told}: Ridge Hill's gate: {reason}", self.alert_told())
                self.engine.turns.over(RIDGE)
                self.engine.scheduled_links.delete(link.id)
                self.engine.schedule.delete(self.jobs()[0].id)

    async def test_one_whose_owner_may_no_longer_control_the_repeater(self):
        self.auth.create_user("bob", "long-password", "operator", [RIDGE, HUB])
        link = self.link()
        self.engine.scheduled_links.delete(link.id)
        link.owner = "bob"
        self.engine.scheduled_links.add(link, self.engine.clock())
        self.keyed = True
        await self.waits()
        await self.held()
        self.auth.update_user("bob", "operator", [HUB])
        await self.over()
        self.assertEqual(self.gate.on_air, [NET_ON_AIR])

    async def test_one_whose_tick_is_canceled(self):
        self.keyed = True
        link = self.link()
        await self.waits()
        await self.held()
        self.engine.scheduled_links.warned(link.id, datetime.fromisoformat(f"{DAY} 19:10").replace(tzinfo=DENVER).timestamp())
        await self.held()  # it is being told still
        self.ticks[0].cancel()
        await self.over()
        self.assertEqual(self.gate.on_air, [NET_ON_AIR])


class MessagePlaysTests(TurnsCase):
    """What an alert, and another message, make of a message that is on already."""

    async def jingle(self):
        """A recording of a minute on Mesa Peak, from 19:00:04 on."""
        await self.recording()
        (self.library / f"{JINGLE}.ulaw").write_bytes(b"\0" * 8000 * JINGLE_SECONDS)
        await self.schedule(node=MESA, name=JINGLE, mode="priority")
        await self.play()
        self.assertEqual(len(self.sent), 1)

    async def alert(self):
        """One that is due by now, since its link was only just added."""
        self.link(number=MESA)
        self.ticks.append(asyncio.create_task(self.engine.link_runner.tick(self.engine.clock())))
        await self.until(lambda: self.alert_looks)

    async def test_the_alert_waits_until_it_is_over(self):
        await self.jingle()
        await self.alert()
        self.at("19:01:06")  # it is on for its length and 5 seconds
        looks = self.alert_looks
        await self.until(lambda: self.alert_looks > looks)
        self.assertEqual((len(self.sent), self.alert_told()), (1, []))
        self.at("19:01:10")
        await self.until(lambda: len(self.sent) == 2)
        self.assertEqual(self.alert_told(), [f'played "{ALERT}"'])

    async def test_it_waits_no_longer_than_an_alert_may(self):
        self.engine.link_runner.lead = 600
        with mock.patch(f"{__name__}.JINGLE_SECONDS", 590):
            await self.jingle()
        await self.alert()
        self.at("19:05:05")  # an alert before the start waits for 5 minutes at most
        await self.until(self.alert_told)
        self.assertEqual((self.alert_told(), len(self.sent)), (["skipped: a scheduled message was still playing on Mesa Peak"], 1))

    async def test_an_order_with_no_answer_may_be_on_the_air_and_one_refused_is_not(self):
        self.engine.clock = lambda: self.now  # stands still, so that what plays at once can be told
        for reason, told, at_once in ((None, "isn't known whether it played", False), ("speak is not enabled", "speak is not enabled", True)):
            with self.subTest(reason):
                self.gate.on_air.clear()
                self.at("19:00")
                await self.schedule(mode="priority")
                self.refuses("speak", reason)
                await self.play()
                self.assertIn(told, await self.last())
                self.gate.fixed = {}
                await self.schedule(mode="priority", times=["19:01"], name=(await self.save(title="ID", text="Now."))["name"])
                await self.engine.run_due(datetime.fromisoformat(f"{DAY} 19:01"))
                if not at_once:
                    await self.held()
                    self.assertEqual(self.gate.on_air, [])
                    self.at("19:01")
                await self.over()
                self.assertEqual(self.gate.on_air, [(RIDGE, "Now.")])
                self.engine.turns.over(RIDGE)
                for job in self.jobs():
                    self.engine.schedule.delete(job.id)

    async def test_the_same_on_the_own_asterisk(self):
        self.engine.clock = lambda: self.now
        answers = []

        async def answer(command, local):
            self.sent.append(command)
            if answers:
                raise answers.pop() from None
            return "OK"

        self.engine.run_command = answer
        for lost, at_once in ((AmiError("AMI connection dropped"), False), (AmiNotSent("no connection"), True)):
            with self.subTest(lost=lost):
                self.sent.clear()
                self.at("19:00")
                answers.append(lost)
                await self.schedule(node=MESA, mode="priority")
                await self.play()
                self.assertEqual(await self.results(MESA), [f"failed: {lost}"])
                await self.start()
                if not at_once:
                    await self.held()
                    self.assertEqual(len(self.sent), 1)
                    self.at("19:01")
                await self.over()
                self.assertEqual(len(self.sent), 2)
                self.engine.turns.over(MESA)
                self.engine.schedule.delete(self.jobs()[0].id)

    async def test_two_messages_due_together_follow_each_other(self):
        now = (await self.save(title="ID", text="Now."))["name"]
        await self.schedule(name=now, mode="priority")
        await self.schedule(mode="priority")
        await self.start()
        await self.until(lambda: self.gate.on_air)
        await self.held()
        self.assertEqual(len(self.gate.on_air), 1)
        self.at("19:00:20")
        await self.over()
        self.assertEqual(sorted(self.gate.on_air), sorted([NET_ON_AIR, (RIDGE, "Now.")]))

    async def test_a_play_that_is_canceled_keeps_the_repeater_for_its_length_at_most(self):
        self.engine.clock = lambda: self.now  # stands still, so that the second start isn't before the sound began
        await self.schedule(mode="priority")
        self.gate.answer, answer, asked = self.never(), self.gate.answer, asyncio.Event()
        self.stuck = asked
        await self.start()
        await asked.wait()
        play, = self.engine.scheduled_actions.plays.values()
        play.cancel()
        await asyncio.gather(play, return_exceptions=True)
        self.gate.answer = answer
        await self.start()
        await self.held()
        self.at("19:01")
        await self.over()
        self.assertEqual(self.gate.on_air, [NET_ON_AIR])

    def never(self):
        answer = self.gate.answer

        async def stuck(command):
            if command.startswith("gate speak"):
                self.stuck.set()
                await asyncio.Event().wait()
            return await answer(command)

        return stuck


class OthersTests(TurnsCase):
    async def by_hand(self, number):
        status, reply = await self.ask("POST", "/api/sounds/speak", body={
            "node": number, "scope": "local", "mode": "priority", "text": "By hand.", "voice": AMY})
        self.assertEqual(status, 200, reply)

    async def test_other_repeaters_hubs_and_announce_by_hand_do_not_wait(self):
        self.link()
        for number in (RIDGE, CANYON, MESA, HUB):
            await self.schedule(node=number, mode="priority")
        await self.schedule(node=HUB, mode="priority")
        await self.start()
        await self.until(lambda: len(self.sent) == 3 and self.gate.on_air)
        await self.held()
        self.assertEqual(self.gate.on_air, [(CANYON, NET_ON_AIR[1])])
        self.assertEqual(sorted(self.sent), sorted([f"rpt localplay {MESA} {self.library}/{NET}"] + [f"rpt playback {HUB} {self.library}/{NET}"] * 2))
        for number in (RIDGE, MESA):
            await self.by_hand(number)
        self.assertEqual((self.gate.on_air[-1], len(self.sent)), ((RIDGE, "By hand."), 4))
        await self.schedule(node=CANYON, mode="priority", times=["19:01"])
        self.at("19:00:30")
        await self.by_hand(CANYON)
        await self.engine.run_due(datetime.fromisoformat(f"{DAY} 19:01"))
        await self.until(lambda: self.gate.on_air[-1] == (CANYON, NET_ON_AIR[1]))  # nor does a message for that


    async def test_nor_does_what_else_an_admin_set_there(self):
        self.link(number=MESA)
        self.stored(sound="rebooted", mode="priority")
        self.stored(scope="links", mode="priority")
        self.stored(mode="priority")
        await self.start()
        await self.until(lambda: len(self.sent) == 2)
        await self.held()
        self.assertEqual(sorted(self.sent), [f"rpt localplay {MESA} {self.library}/rebooted", f"rpt playback {MESA} {self.library}/{NET}"])


class NoRolesTests(TurnsCase):
    @staticmethod
    def nodes():
        return [node(HUB), node(MESA)]

    async def test_a_site_without_roles_plays_all_at_once_as_before(self):
        self.engine.on_own_asterisk = mock.AsyncMock(return_value=True)
        self.link(number=MESA)
        for _ in range(2):
            self.stored(owner="op")
        await self.start()
        self.assertEqual(self.sent, [f"rpt localplay {MESA} {self.library}/{NET}"] * 2)


class EndTests(DemoCase):
    """The end of a scheduled link, with a Priority message on Canyon Point that looks all the time whether it may play."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        patch = mock.patch.object(scheduled_actions, "LOOK", 0.0)
        patch.start()
        self.addCleanup(patch.stop)

    def more_stores(self):
        messages = MessageStore(self.data / "messages.db")
        messages.put(Message(NET, "Net tonight", "The net is at eight.", "en_US-amy-low"))
        return {"messages": messages}

    def message(self, clock):
        self.engine.schedule.add(Job(node=CANYON, action="play", at=clock, days=[SUNDAY], owner="ada", sound=NET, scope="local",
                                     mode="priority"))

    async def due(self, clock):
        self.now = at(clock)
        self.hear_silence()
        await self.engine.run_due(datetime.fromtimestamp(self.now).replace(second=0))

    async def over(self):
        async with asyncio.timeout(10):
            await asyncio.gather(*self.engine.scheduled_actions.plays.values())

    def played(self):
        return [play.sound for play in self.links.plays]

    async def looks(self):
        for _ in range(200):
            await asyncio.sleep(0)

    async def test_nothing_comes_between_the_alerts_of_an_end(self):
        await self.linked_for_a_while(CANYON, EVENT_1)
        self.message("21:00")
        await self.due("21:00")
        await self.looks()
        self.assertEqual(self.played(), [])
        await self.tick("21:00")
        await self.looks()
        self.assertEqual(self.played()[:2], [LEAVES.strip('"'), LEFT.strip('"')])
        self.now += 10
        await self.over()
        self.assertEqual(self.played()[2:], ["The net is at eight."])

    async def test_an_end_that_waits_for_its_pause_leaves_time_for_a_message_until_the_pause_is_near(self):
        await self.begin(CANYON, EVENT_1, alerts=load(""))
        self.links.plays.clear()
        self.talks("20:50", "21:10", EVENT_1, EVENT_GUEST)  # the last key-up ends at 21:09:55
        await self.until("21:05")
        self.message("21:05")
        await self.engine.run_due(datetime.fromtimestamp(at("21:05")))
        await self.over()
        self.assertEqual(self.played(), ["The net is at eight."])
        await self.until("21:12:50")
        self.message("21:12")
        await self.engine.run_due(datetime.fromtimestamp(at("21:12")))
        await self.looks()
        self.assertEqual(len(self.played()), 1)
        await self.until("21:13")
        await self.over()
        self.assertEqual(self.played()[1:], [LEAVES.strip('"'), LEFT.strip('"'), "The net is at eight."])

    async def test_a_key_up_that_may_be_a_kerchunk_does_not_put_the_pause_off_and_a_longer_one_does(self):
        await self.begin(CANYON, EVENT_1, alerts=load(""))
        self.links.plays.clear()
        self.talks("20:50", "21:10", EVENT_1, EVENT_GUEST)  # the last key-up ends at 21:09:55, so the end is due at 21:12:55
        self.says("21:12:49", 1.2, CANYON)
        self.says("21:12:51", 30, CANYON)
        self.message("21:12")
        for clock, played in (("21:12:50", []), ("21:12:52", []), ("21:12:53", ["The net is at eight."])):
            await self.until(clock, step=0.4)
            await self.engine.run_due(datetime.fromtimestamp(at("21:12")))
            await self.looks()
            self.assertEqual(self.played(), played, clock)
        await self.over()

    async def test_nor_does_one_that_only_the_hub_has_shown_so_far(self):
        await self.begin(CANYON, EVENT_1, alerts=load(""))
        self.links.plays.clear()
        self.talks("20:50", "21:10", EVENT_1, EVENT_GUEST)
        self.says("21:12:49", 1.2, CANYON)
        self.message("21:12")
        await self.until("21:12:45")
        self.now = at("21:12:50")
        self.on_air[:] = self.bursts[-1:]
        await self.engine._record(await self.engine._poll_node(EVENT_1))
        self.assertTrue(self.engine.keys.open)
        await self.engine.run_due(datetime.fromtimestamp(at("21:12")))
        await self.looks()
        self.assertEqual(self.played(), [])
        await self.until("21:13:10", step=0.4)
        await self.over()

    async def test_an_end_moved_by_hand_counts_from_then(self):
        await self.linked_for_a_while(CANYON, EVENT_1)
        run, = self.store.runs()
        self.message("20:59")
        self.now = at("20:59:55")
        self.hear_silence()
        self.engine.link_runner.change_end([run], at("21:30"))
        await self.due("20:59:55")
        await self.over()
        self.assertEqual(self.played(), ["The net is at eight."])

    async def holds_nothing_up(self, change):
        await self.linked_for_a_while(CANYON, EVENT_1)
        self.message("21:00")
        await change()
        self.links.plays.clear()
        self.now += 60
        self.hear_silence()
        await self.engine.run_due(datetime.fromtimestamp(at("21:00")))
        await self.over()
        self.assertEqual(self.played(), ["The net is at eight."])

    async def test_an_end_that_cannot_be_done_holds_nothing_up(self):
        async def refused():
            self.on_send = lambda command, local: "Error: no" if "ilink 11" in command else None
            await self.tick("21:00")

        await self.holds_nothing_up(refused)

    async def test_nor_does_one_of_a_node_that_someone_moved(self):
        async def moved():
            self.now = at("20:59")
            self.hear_silence()
            self.drop(CANYON, EVENT_1)
            await self.engine.link_runner.look_for_moved()

        await self.holds_nothing_up(moved)

    async def test_nor_does_one_whose_node_leaves_while_its_warning_waits_for_a_gap(self):
        await self.linked_for_a_while(CANYON, EVENT_1)
        self.says("21:00", 60, CANYON)
        self.message("21:00")
        await self.due("21:00")
        sleep = self.engine.link_alerts.sleep

        async def leaves(seconds):
            if self.now > at("21:00:05"):
                self.drop(CANYON, EVENT_1)
            await sleep(seconds)

        self.engine.link_alerts.sleep = leaves
        with mock.patch.object(scheduled_links_runner, "ASK_AGAIN", 0.0):
            await self.tick("21:00")
            await self.over()
        self.assertEqual(self.played(), ["The net is at eight."])
        self.assertLess(self.links.plays[0].at, at("21:00:15"))  # the warning waits until 21:00:30

    async def test_nor_does_one_without_alerts(self):
        async def silent():
            self.now = at("20:59")
            self.hear_silence()
            run, = self.store.runs()
            self.store.save(replace(run, alerts=dict(SILENT)))

        await self.holds_nothing_up(silent)


if __name__ == "__main__":
    unittest.main()
