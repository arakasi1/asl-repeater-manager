"""Scheduled link alerts through allstar-ami-gate (fork feature, arakasi1/sm-elite#153).

``FakeGate`` speaks the gate's documented commands on a local port, so the wire is tested here. What scheduled links
make of it is tested on the demo network, whose repeaters can have a simulated gate.
"""

import asyncio
import contextlib
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from test_link_alerts import JOINS, LEAVES, LEFT, AlertCase
from test_scheduled_links import CANYON, EVENT_1, EVENT_2, HUB, MESA, RIDGE, SiteCase

from smelite import server
from smelite.astdb import NodeDirectory
from smelite.auth import AuthStore
from smelite.config import NodeConfig, NodeInfo, Settings
from smelite.gate_speaker import GateSpeaker
from smelite.link_alert_player import LOCAL, Alert, Broken, Skip
from smelite.link_alerts import AFTER, BEFORE, GOING_BACK, OFF, SOUND, TEXT, AlertWords, LinkForm, Say, fitted, load
from smelite.monitor import Engine
from smelite.schedule import ScheduleStore
from smelite.scheduled_links import ScheduledLinkStore
from smelite.scheduled_links_api import scheduled_links_alerts
from smelite.wording import NodeWords, OnAir

NOT_PERMITTED = "Command not permitted by the gate"
SECRET = "gate-secret"


class FakeGate:
    """One AMI port with a gate behind it, or whatever ``answer`` a test puts there."""

    def __init__(self):
        self.nodes, self.max_chars = "1990,1992", 300
        self.speak = self.play = True
        self.sounds = ["back-home", "net-soon"]
        self.fixed = {}  # the raw reply to a command, or to every command that starts with it
        self.asked, self.waiting, self.on_air = [], {}, []
        self.sessions, self.writers = 0, set()
        self.held, self.rendering = None, False  # renders wait for the event put here
        self.server, self.port = None, 0

    @property
    def open(self):
        return len(self.writers)

    async def start(self, port=0):
        self.server = await asyncio.start_server(self._session, "127.0.0.1", port)
        self.port = self.server.sockets[0].getsockname()[1]

    async def stop(self):
        self.server.close()
        for writer in list(self.writers):
            writer.close()
        await asyncio.sleep(0)

    async def _session(self, reader, writer):
        self.writers.add(writer)
        self.sessions += 1
        writer.write(b"Asterisk Call Manager/5.0.0\r\n")
        try:
            while True:
                raw = (await reader.readuntil(b"\r\n\r\n")).decode()
                headers = dict(line.split(": ", 1) for line in raw.strip().split("\r\n"))
                headers = {name.lower(): value for name, value in headers.items()}
                if headers["action"] == "Login":
                    good = headers["secret"] == SECRET
                    reply = "Response: Success" if good else "Response: Error\r\nMessage: Authentication failed"
                elif headers["action"] == "Logoff":
                    break
                else:
                    self.asked.append(headers["command"])
                    reply, rendered = await self.answer(headers["command"])
                    if reply is None:
                        break  # the session ends with no answer
                    if rendered and (reader.at_eof() or reader.exception()):
                        del self.waiting[rendered]  # nobody is left to hear its id
                        break
                head, _, rest = reply.partition("\r\n")
                writer.write(f"{head}\r\nActionID: {headers.get('actionid', '')}\r\n{rest}{chr(13) + chr(10) if rest else ''}\r\n".encode())
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            self.writers.discard(writer)
            writer.close()

    @staticmethod
    def lines(*lines):
        return "\r\n".join(["Response: Success", "Message: Command output follows", *(f"Output: {line}" for line in lines)])

    @staticmethod
    def error(reason):
        return f"Response: Error\r\nMessage: {reason}\r\nOutput: {reason}"

    async def answer(self, command):
        """The raw reply to one command, and the id of a text it rendered."""
        for start, reply in self.fixed.items():
            if command.startswith(start):
                return reply, None
        _gate, verb, *rest = command.split(" ", 3)
        if verb == "features":
            offered = []
            if self.speak:
                offered.append(f"speak nodes={self.nodes} max_chars={self.max_chars}")
            if self.play:
                offered.append(f"play nodes={self.nodes}")
            return self.lines(*offered), None
        if not (self.speak if verb in ("render", "speak") else self.play):
            return self.error(f"{'speak' if verb in ('render', 'speak') else 'play'} is not enabled"), None
        node = rest[0]
        if node not in self.nodes.split(","):
            return self.error(f"{node} is not a local node"), None
        if verb == "render":
            if len(rest[1]) > self.max_chars:
                return self.error(f"the text is longer than {self.max_chars} characters"), None
            if self.held is not None:
                if self.rendering:
                    return self.error(f"{node} is already rendering a text; try again when it is done"), None
                self.rendering = True
                await self.held.wait()
                self.rendering = False
            if len(self.waiting) >= 5:
                return self.error(f"{node} already has 5 rendered texts waiting; speak one, or wait until they expire"), None
            ident = f"{len(self.asked):016x}"
            self.waiting[ident] = (node, rest[1])
            return self.lines(f"id={ident} seconds=2.4 expires=600"), ident
        if verb == "speak":
            if self.waiting.get(rest[1], ("",))[0] != node:
                return self.error("no text with that id is waiting; it may have been spoken already or expired"), None
            self.on_air.append(self.waiting.pop(rest[1]))
            return self.lines(), None
        if verb == "sounds":
            return self.lines(*self.sounds), None
        if rest[1] not in self.sounds:
            return self.error(f"no sound named {rest[1]}"), None
        self.on_air.append((node, rest[1]))
        return self.lines("Asterisk's own words"), None


class GateCase(unittest.IsolatedAsyncioTestCase):
    """An engine outside the demo, with two repeaters behind one gate login and a hub."""

    secret = SECRET

    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.gate = FakeGate()
        await self.gate.start()
        self.addAsyncCleanup(self.gate.stop)
        settings = Settings(data_dir=Path(tmp.name))
        settings.nodes = [
            NodeConfig(node=number, host="127.0.0.1", port=self.gate.port, user="hub", password=self.secret, label=label,
                       network=NodeInfo(role=role, label=label))
            for number, role, label in ((RIDGE, "repeater", "Ridge Hill"), (CANYON, "repeater", "Canyon Point"),
                                        (HUB, "hub", "Hub"))]
        self.engine = Engine(settings, None, NodeDirectory(Path(tmp.name) / "a", Path(tmp.name) / "b", "", 15))
        self.addAsyncCleanup(self.engine.close)
        # The gate is on this machine here, which the dashboard's own Asterisk would claim.
        self.speaker, = (speaker for speaker in self.engine.link_alerts.speakers if isinstance(speaker, GateSpeaker))
        self.engine.link_alerts.speakers = [self.speaker]
        self.later = 0.0
        clock = self.speaker.clock
        self.speaker.clock = lambda: clock() + self.later

    async def offer(self, node=CANYON):
        return await self.engine.link_alerts.offer(node)


class OfferTests(GateCase):
    """What a gate offers, and everything that isn't one that does."""

    async def test_a_gate_that_speaks_and_plays_offers_its_own_sounds_and_its_limit(self):
        self.gate.max_chars = 200
        offer = await self.offer()
        self.assertEqual((offer.why, offer.no_speech, offer.no_sounds, offer.max_chars), ("", "", "", 200))
        self.assertEqual(list(offer.sounds), ["back-home", "net-soon"])
        self.assertNotIn(None, offer.sounds.values())

    async def test_one_of_the_two_alone_is_enough(self):
        self.gate.play = False
        offer = await self.offer()
        self.assertEqual((offer.why, offer.no_speech, dict(offer.sounds)), ("", "", {}))
        self.assertIn("saved sounds", offer.no_sounds)
        self.gate.speak, self.gate.play, self.later = False, True, 3600
        offer = await self.offer()
        self.assertEqual((offer.why, offer.no_sounds, len(offer.sounds)), ("", "", 2))
        self.assertIn("speech", offer.no_speech)

    async def test_what_is_no_such_gate_cannot_play_and_says_why(self):
        no_such = "No such command 'gate features' (type 'core show help gate' for other possible commands)"
        for reply, why in (
            (FakeGate.error(NOT_PERMITTED), "an older one"),
            (FakeGate.error(no_such), "no gate in front of it"),
            (FakeGate.lines(no_such), "no gate in front of it"),
            (f"Response: Follows\r\nPrivilege: Command\r\n\r\n{no_such}\r\n--END COMMAND--", "no gate in front of it"),
            (FakeGate.lines(), "offers neither speech nor sounds"),  # a read login, or both are off
            ("Response: Error\r\nMessage: Permission denied", "Permission denied"),
            (FakeGate.lines("speak nodes=1990 max_chars=300"), "isn't one of its gate's nodes"),
            (FakeGate.lines("sing nodes=1992", "speak=1992", "speak nodes=1992 max_chars=lots"), "offers neither"),
            ("Nonsense: yes", "made no sense"),
        ):
            with self.subTest(reply=reply):
                self.gate.fixed = {"gate features": reply}
                self.later += 3600
                offer = await self.offer()
                self.assertTrue(offer.why.startswith("Canyon Point isn't on the dashboard's own Asterisk, and "), offer.why)
                self.assertIn(why, offer.why)
                self.assertEqual(dict(offer.sounds), {})

    async def test_a_host_that_does_not_answer_and_a_refused_login(self):
        await self.gate.stop()
        self.assertIn("isn't answering", (await self.offer()).why)
        self.engine.settings.nodes[1].password = "wrong"
        await self.gate.start(self.gate.port)
        self.engine.pool.retry_after, self.later = 0, 3600
        self.assertIn("AMI login was rejected", (await self.offer()).why)

    async def test_a_hub_cannot_play_through_one_and_its_gate_is_not_asked(self):
        self.assertIn("Hub isn't on the dashboard's own Asterisk", (await self.offer(HUB)).why)
        self.assertEqual(self.gate.asked, [])

    async def test_a_gate_is_asked_once_for_many_previews_and_both_its_nodes(self):
        self.gate.fixed = {"gate features": FakeGate.error(NOT_PERMITTED)}
        await asyncio.gather(*(self.offer(node) for node in (RIDGE, CANYON) * 5))
        self.assertEqual(self.gate.asked, ["gate features"])
        self.gate.fixed, self.later = {}, 3600
        await asyncio.gather(*(self.offer() for _ in range(5)))
        self.assertEqual(self.gate.asked[1:], ["gate features", f"gate sounds {CANYON}"])

    async def test_a_gate_upgraded_or_turned_off_later_is_noticed(self):
        self.gate.fixed = {"gate features": FakeGate.error(NOT_PERMITTED)}
        self.assertTrue((await self.offer()).why)
        self.gate.fixed, self.later = {}, 601
        self.assertEqual((await self.offer()).why, "")
        self.gate.speak = self.gate.play = False
        self.later = 1300
        self.assertIn("offers neither", (await self.offer()).why)

    async def test_names_that_are_no_sound_names_are_left_out(self):
        self.gate.sounds = ["ok", "OK", "../etc", "a b", "<b>", "-x", "x" * 65, "", "a/b", "naïve"]
        self.assertEqual(list((await self.offer()).sounds), ["ok", "OK"])
        self.gate.sounds, self.later = [f"s{number}" for number in range(5000)], 3600
        self.assertLessEqual(len((await self.offer()).sounds), 500)
        self.gate.sounds, self.later = [], 7200
        offer = await self.offer()
        self.assertEqual((dict(offer.sounds), offer.no_sounds), ({}, ""))

    async def test_a_sound_folder_that_cannot_be_read_is_told(self):
        self.gate.fixed = {"gate sounds": FakeGate.error("the sound folder can't be read: \x1b[31m" + "x" * 5000)}
        offer = await self.offer()
        self.assertEqual((offer.why, dict(offer.sounds)), ("", {}))
        self.assertIn("the sound folder can't be read: [31mxxx", offer.no_sounds)
        self.assertLess(len(offer.no_sounds), 300)


class PlayTests(GateCase):
    """Getting an alert ready on the gate and playing it."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.player = self.engine.link_alerts
        self.cleared = 0

        async def clear(*_args):
            self.cleared += 1

        self.player.clear = clear
        self.player.sleep = lambda seconds: asyncio.sleep(0.001)
        self.speaker.sleep = lambda seconds: asyncio.sleep(0.01)
        self.said = []

    def alert(self, text="Net soon.", say=None, which=BEFORE, node=CANYON):
        return Alert(("link", 1, which), node, LOCAL, "ada", say or Say(TEXT, text=text), text)

    async def play(self, alert):
        async def still():
            return ""

        now = self.player.clock()
        await self.player.play(alert, by=now + 100, before="the start", wait=60, still=still, starts=lambda nodes, until: "",
                               sending=lambda: None, played=self.said.append)

    async def until(self, condition):
        async with asyncio.timeout(5):
            while not condition():
                await asyncio.sleep(0.01)

    def verbs(self):
        return [command.split()[1] for command in self.gate.asked]

    async def test_a_text_is_rendered_ahead_and_spoken_by_its_id_on_the_session_that_polls(self):
        self.gate.held = asyncio.Event()
        alert = self.alert("Réseau à 7:45 PM.")
        ready = self.player.prepare(alert)
        await self.until(lambda: "render" in self.verbs())
        # The pooled session still answers while the other one waits.
        self.assertEqual(await self.engine.run_command(f"gate sounds {CANYON}", CANYON), "back-home\nnet-soon")
        self.assertEqual((self.gate.open, self.gate.on_air), (2, []))
        self.gate.held.set()
        self.assertEqual((await ready).seconds, 2.4)
        await self.until(lambda: self.gate.open <= 1)
        await self.play(alert)
        self.assertEqual(self.gate.on_air, [(CANYON, "Réseau à 7:45 PM.")])
        self.assertEqual((self.said, self.gate.sessions, self.cleared), (['"Réseau à 7:45 PM."'], 2, 1))

    async def test_rendering_is_stopped_with_the_dashboard(self):
        self.gate.held = asyncio.Event()
        self.player.prepare(self.alert())
        await self.until(lambda: "render" in self.verbs())
        await self.player.close()
        self.gate.held.set()
        await self.until(lambda: self.gate.open <= 1)
        self.assertEqual(self.gate.waiting, {})  # so it takes no place there

    async def test_a_prepared_text_is_kept_for_most_of_the_time_the_gate_keeps_it(self):
        passed = 0.0
        monotonic = self.player.monotonic
        self.player.monotonic = lambda: monotonic() + passed
        for passed in (0, 200, 470):
            await self.player.prepare(self.alert())
        self.assertEqual(self.verbs().count("render"), 1)
        passed = 490
        await self.player.prepare(self.alert())
        self.assertEqual(self.verbs().count("render"), 2)

    async def test_two_alerts_of_one_repeater_are_rendered_one_after_the_other(self):
        self.gate.held = asyncio.Event()
        both = [self.player.prepare(self.alert(which, which=which)) for which in (GOING_BACK, AFTER)]
        await self.until(lambda: "render" in self.verbs())
        self.gate.held.set()
        await asyncio.gather(*both)
        self.assertEqual(self.verbs().count("render"), 2)

    async def test_a_gate_that_is_rendering_for_someone_else_is_asked_again(self):
        busy = FakeGate.error(f"{CANYON} is already rendering a text; try again when it is done")
        self.gate.fixed = {"gate render": busy}
        ready = self.player.prepare(self.alert())
        await self.until(lambda: self.verbs().count("render") >= 3)
        self.gate.fixed = {}
        self.assertEqual((await ready).seconds, 2.4)
        self.gate.fixed = {"gate render": busy}
        with self.assertRaisesRegex(Skip, "already rendering"):
            await self.player.prepare(self.alert("Another"))

    async def test_a_text_the_gate_lost_meanwhile_is_made_again_once(self):
        await self.player.prepare(self.alert())
        self.gate.waiting.clear()  # the gate restarted
        await self.play(self.alert())
        self.assertEqual((len(self.gate.on_air), self.verbs().count("render"), self.cleared), (1, 2, 2))
        self.gate.fixed = {"gate speak": FakeGate.error("no text with that id is waiting; it may have been spoken already or expired")}
        with self.assertRaisesRegex(Broken, "no text with that id is waiting"):
            await self.play(self.alert("Other words"))
        self.assertEqual(self.verbs().count("render"), 4)

    async def test_a_gate_that_lost_its_asterisk_is_tried_once_more_with_the_same_text(self):
        async def clear(*_args):
            self.cleared += 1
            if self.cleared == 2:
                self.gate.fixed = {}

        self.player.clear = clear
        self.gate.fixed = {"gate speak": FakeGate.error("Asterisk closed the session")}
        await self.play(self.alert())
        self.assertEqual((len(self.gate.on_air), self.verbs().count("render")), (1, 1))

    async def test_a_saved_sound_plays_by_name(self):
        await self.play(self.alert("", Say(SOUND, sound="net-soon")))
        self.assertEqual((self.gate.on_air, self.said), ([(CANYON, "net-soon")], ["the sound net-soon"]))
        self.assertNotIn("render", self.verbs())

    async def test_a_saved_sound_that_is_gone_is_broken_as_in_the_dashboards_own_library(self):
        gone = self.alert("", Say(SOUND, sound="net-soon"))
        await self.player.prepare(gone)
        self.gate.sounds.remove("net-soon")
        with self.assertRaisesRegex(Broken, "^the sound net-soon is no longer there$"):
            await self.play(gone)  # found out as it is to play
        with self.assertRaisesRegex(Broken, "^the sound net-soon is no longer there$"):
            await self.play(self.alert("", Say(SOUND, sound="net-soon"), AFTER))
        with self.assertRaisesRegex(Broken, "is no longer there"):  # one from the dashboard's library, say
            await self.play(self.alert("", Say(SOUND, sound="x\r\nAction: Logoff"), AFTER))
        self.gate.play, self.later = False, 3600
        with self.assertRaisesRegex(Skip, "doesn't offer saved sounds"):
            await self.play(self.alert("", Say(SOUND, sound="back-home"), AFTER))

    async def test_what_the_gate_refuses_is_skipped_or_broken_with_its_reason(self):
        for number, (kind, reason) in enumerate((
            (Skip, "login is read-only"), (Skip, "speak is not enabled"), (Skip, f"{CANYON} is not a local node"),
            (Skip, NOT_PERMITTED),
            (Skip, f"{CANYON} already has 5 rendered texts waiting; speak one, or wait until they expire"),
            (Skip, f"{CANYON} has had 20 texts in a short time; wait a few minutes"),
            (Skip, "the text has a character that can't be spoken: ~"),
            (Skip, "the text is longer than 5 characters"),
            (Broken, "the text-to-speech program failed"), (Broken, "the text takes longer than 60 seconds to say"),
            (Broken, "/usr/bin/sox can't be run"), (Broken, "something new"),
        )):
            for verb in ("render", "speak"):
                with self.subTest(reason=reason, verb=verb):
                    self.gate.fixed = {f"gate {verb}": FakeGate.error(reason)}
                    with self.assertRaises(kind) as raised:
                        await self.play(self.alert(f"Words {number} {verb}"))
                    self.assertIs(type(raised.exception), kind)
                    self.assertEqual(str(raised.exception), f"Canyon Point's gate: {reason}")
                    self.gate.waiting.clear()
        self.assertEqual(self.gate.on_air, [])

    async def test_a_refusal_has_the_gate_asked_again_what_it_offers(self):
        await self.offer()
        self.gate.speak = False
        with self.assertRaises(Skip):
            await self.play(self.alert())
        self.assertIn("doesn't offer speech", (await self.offer()).no_speech)

    async def test_an_answer_to_render_that_is_not_as_documented_is_not_used(self):
        for number, line in enumerate((
                "id=../../etc seconds=2 expires=600", "id=3f9c01d27ab4e856 seconds=nan expires=600", "seconds=2 expires=600",
                     "id=3f9c01d27ab4e856 seconds=2", "id=3f9c01d27ab4e856 seconds=-1 expires=600", "", "id=3F9C01D27AB4E856 seconds=2 expires=600")):
            with self.subTest(line=line):
                self.gate.fixed = {"gate render": FakeGate.lines(line)}
                with self.assertRaisesRegex(Broken, "made no sense"):
                    await self.player.prepare(self.alert(f"Words {number}"))
        self.assertNotIn("speak", self.verbs())
        self.gate.fixed = {"gate render": FakeGate.lines("id=3f9c01d27ab4e856 seconds=61.5 expires=600 voice=amy")}
        with self.assertRaisesRegex(Broken, "it takes 61.5 seconds"):
            await self.player.prepare(self.alert())

    async def test_a_host_that_goes_silent_meanwhile_is_skipped(self):
        await self.offer()
        await self.gate.stop()
        with self.assertRaisesRegex(Skip, "Canyon Point's gate stopped answering"):
            await self.player.prepare(self.alert())
        self.later = 3600
        with self.assertRaisesRegex(Skip, "its own isn't answering"):
            await self.speaker.prepare(self.alert())

    def later_clock(self):
        """Have the player and the gate's memory go by one clock that only moves while the player waits."""
        self.later = 0.0
        self.player.monotonic = self.speaker.clock = lambda: self.later
        real = asyncio.sleep

        async def sleep(seconds):
            self.later += seconds
            await real(0.001)

        self.player.sleep = sleep

    def breaks(self, command, times):
        """The gate ends the session without an answer the first ``times`` times it gets this command."""
        answer, left = self.gate.answer, [times]

        async def broken(asked):
            if asked.startswith(command) and left[0]:
                left[0] -= 1
                return None, None
            return await answer(asked)

        self.gate.answer = broken
        self.engine.pool.retry_after = 0

    async def test_a_gate_that_did_not_answer_for_a_moment_is_asked_again_in_time(self):
        for number, (command, times) in enumerate((("gate features", 1), ("gate features", 2), ("gate features", 4), ("gate render", 1))):
            with self.subTest(command=command, times=times):
                self.later_clock()
                self.speaker._features._found.clear()
                self.gate.waiting.clear()
                self.breaks(command, times)
                alert = self.alert(f"Words {number}")
                with contextlib.suppress(Skip):
                    await self.player.prepare(alert)  # a minute ahead
                self.later += 60
                await self.play(alert)
                self.assertEqual(self.gate.on_air[-1], (CANYON, f"Words {number}"))

    async def test_a_gate_that_stays_silent_is_not_asked_without_end(self):
        self.later_clock()
        await self.offer()
        self.gate.asked.clear()
        self.breaks("gate render", 99)
        with self.assertRaisesRegex(Skip, "stopped answering"):
            await self.play(self.alert())
        self.assertEqual(self.verbs().count("render"), 2)
        for _ in range(5):
            self.later += 20
            with self.assertRaises(Skip):
                await self.player.prepare(self.alert())
        self.assertEqual(self.verbs().count("render"), 2)

    async def test_two_alerts_got_ready_together_keep_their_own_count(self):
        self.later_clock()
        await self.offer()
        self.breaks("gate render", 99)
        both = [self.alert(which, which=which) for which in (GOING_BACK, AFTER)]
        for _ in range(12):
            for alert in both:
                with self.assertRaises(Skip):
                    await self.player.prepare(alert)
            self.later += 10.5
        self.assertEqual(self.verbs().count("render"), 4)

    async def test_waiting_for_one_alert_survives_another_being_got_ready(self):
        self.later_clock()
        await self.offer()
        self.breaks("gate render", 1)
        first, second = (self.alert(which, which=which) for which in (GOING_BACK, AFTER))
        sleep = self.player.sleep

        async def meanwhile(seconds):
            await sleep(seconds)
            self.player.prepare(second)

        self.player.sleep = meanwhile
        await self.play(first)
        self.assertEqual(self.gate.on_air, [(CANYON, GOING_BACK)])

    async def test_no_answer_to_speak_or_play_is_a_skip_and_not_tried_again(self):
        for command, say in (("gate speak", Say(TEXT, text="Net soon.")), ("gate play", Say(SOUND, sound="net-soon"))):
            with self.subTest(command):
                self.breaks(command, 1)
                with self.assertRaisesRegex(Skip, "so it isn't known whether it played"):
                    await self.play(self.alert(say=say))
                self.assertEqual(self.verbs().count(command.split()[1]), 1)

    async def test_a_text_the_gate_would_refuse_is_not_sent(self):
        self.gate.max_chars = 480
        for text, why in (("under_score", "can't speak “_”"), ("x" * 481, "480 characters"), ("ế" * 480, "too long"), ("?!", "letter or digit"),
                          ("4²", "can't speak “²”"), ("a\u200bb", "can't speak U\\+200B")):
            with self.subTest(text=text[:20]), self.assertRaisesRegex(Skip, why):
                await self.player.prepare(self.alert(text))
        self.assertNotIn("render", self.verbs())
        await self.player.prepare(self.alert("Cafe\u0301 “at” 7:45 – 72°!"))  # an accent typed apart
        self.assertIn(f"gate render {CANYON} Café “at” 7:45 – 72°!", self.gate.asked)

    async def test_a_standard_message_is_cut_to_the_gates_limit_and_logged_as_spoken(self):
        self.gate.max_chars = 40
        whole = "Sunday Net starts at 7:45 PM. This repeater will be linked to Event 1."
        alert = replace(self.alert(whole, Say()), shorter=("Sunday Net starts at 7:45 PM.",))
        await self.play(alert)
        self.assertEqual((self.gate.on_air, self.said), ([(CANYON, "Sunday Net starts at 7:45 PM.")], ['"Sunday Net starts at 7:45 PM."']))
        self.gate.max_chars, self.later = 12, 3600
        await self.play(self.alert("Sunday Net starts at 7:45 PM.", Say(), AFTER))
        self.assertEqual(self.gate.on_air[-1], (CANYON, "Sunday Net"))

    def test_the_first_sentence_is_the_whole_of_it_whatever_the_names(self):
        words = AlertWords(NodeWords({}, str), SimpleNamespace(repeaters=(), label=lambda node: "St. Mary Hill"), 300)
        for which, start, text in ((BEFORE, "19:45", "St. Mary Net starts at 7:45 PM."), (BEFORE, "12:00", "St. Mary Net starts at noon."),
                                   (BEFORE, "", "St. Mary Net starts at the start time."),
                                   (GOING_BACK, "", "St. Mary Net is ending here."), (AFTER, "", "St. Mary Net has ended here.")):
            self.assertEqual(fitted(words.standard(which, LinkForm("St. Mary Net", CANYON, EVENT_1, start)), 45, str), text)


class DemoCase(AlertCase):
    """Canyon Point and Mesa Peak run on an Asterisk elsewhere, and Canyon Point's has a gate in front of it."""

    def start_service(self):
        super().start_service()
        self.links.mute = frozenset({CANYON, MESA})
        self.links.gate.nodes = {CANYON}
        speaker, = (speaker for speaker in self.engine.link_alerts.speakers if isinstance(speaker, GateSpeaker))
        speaker.clock = lambda: self.now

    async def through(self, *nodes):
        """The whole of a scheduled link of each node to Event 1."""
        for clock in ("19:43", "19:45", "21:00"):
            await self.tick(clock)
            if clock == "19:45":
                for node in nodes:
                    self.assertIn(EVENT_1, self.linked(node))
        for node in nodes:
            self.assertEqual(set(self.linked(node)), {HUB})

    def told(self, node=CANYON):
        return [(result, text) for which, result, text in self.alerts() if which == node]


class RunTests(DemoCase):
    async def test_alerts_play_on_the_repeater_with_a_gate_and_are_skipped_on_the_one_without(self):
        for node in (CANYON, MESA):
            self.schedule(node, EVENT_1)
        await self.through(CANYON, MESA)
        self.assertEqual([(play.node, play.links, play.sound, play.heard_by) for play in self.links.plays],
                         [(CANYON, False, text.strip('"'), frozenset()) for text in (JOINS, LEAVES, LEFT)])
        self.assertEqual(self.told(), [
            ("done", f"warning before the start: played {JOINS}"),
            ("done", f"warning before it goes back: played {LEAVES}"),
            ("done", f"confirmation that it has left: played {LEFT}")])
        why = ("skipped: Mesa Peak isn't on the dashboard's own Asterisk, and its own has no gate in front of it that "
               "can play alerts")
        self.assertEqual(self.told(MESA), [
            ("refused", f"warning before the start: {why}"), ("refused", f"warning before it goes back: {why}"),
            ("refused", f"confirmation that it has left: {why}")])
        self.assertEqual(self.flags(), {})

    async def test_a_repeater_whose_links_are_made_from_the_hubs_can_play_too(self):
        self.links.read_only = frozenset({CANYON})
        self.assertEqual((await self.engine.link_alerts.offer(CANYON)).why, "")

    async def test_its_own_saved_sound_plays_and_one_that_is_gone_raises_the_flag(self):
        self.schedule(CANYON, EVENT_1, alerts={**load(""), BEFORE: Say(SOUND, sound="net-soon"), GOING_BACK: Say(OFF),
                                               AFTER: Say(SOUND, sound="announcements/net-tonight")})  # not the gate's
        await self.through(CANYON)
        self.assertEqual([play.sound for play in self.links.plays], ["net-soon"])
        self.assertEqual(self.told(), [
            ("done", "warning before the start: played the sound net-soon"),
            ("failed", "confirmation that it has left: failed: the sound announcements/net-tonight is no longer there")])
        self.assertIn("is no longer there", self.flags()[CANYON])

    async def test_the_gate_gets_callsigns_letter_by_letter_and_the_log_has_them_as_written(self):  # arakasi1/sm-elite#201
        self.engine.settings.on_air[CANYON] = OnAir("Canyon Club", "N0CYN")
        self.schedule(CANYON, EVENT_1, alerts={**load(""), BEFORE: Say(TEXT, text="QST {club}: {name}, {node} to {target}. {callsign}"),
                                               GOING_BACK: Say(OFF)})
        await self.through(CANYON)
        self.assertEqual([play.sound for play in self.links.plays], [
            "Q, S, T Canyon Club: Sunday Net, This repeater to Event 1. N, 0, C, Y, N", f"{LEFT[1:-1]} This is N, 0, C, Y, N."])
        self.assertEqual(self.told(), [
            ("done", 'warning before the start: played "QST Canyon Club: Sunday Net, This repeater to Event 1. N0CYN"'),
            ("done", f'confirmation that it has left: played {LEFT[:-1]} This is N0CYN."')])

    async def test_words_the_gate_refuses_are_skipped_with_its_reason(self):
        self.schedule(CANYON, EVENT_1, alerts={**{which: Say(OFF) for which in load("")}, BEFORE: Say(TEXT, text="Net_soon")})
        await self.through(CANYON)
        self.assertEqual(self.told(), [("refused", "warning before the start: skipped: Canyon Point's gate can't speak “_”")])
        self.assertEqual((self.heard(), self.flags()), ([], {}))

    async def test_a_hub_elsewhere_has_no_gate_to_play_to_its_links(self):
        self.links.mute |= {EVENT_2}
        self.links.gate.nodes |= {EVENT_2}
        self.schedule(EVENT_2, HUB)
        await self.tick("19:43")
        self.assertEqual(self.told(EVENT_2), [(
            "refused", "warning before the start: skipped: Event 2 isn't on the dashboard's own Asterisk, and only a repeater can play "
                       "through a gate")])


class DialogTests(SiteCase):
    """The Scheduled links dialog for a repeater behind a gate."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.links.gate.nodes = {CANYON}
        self.later = 0
        speaker, = (speaker for speaker in self.engine.link_alerts.speakers if isinstance(speaker, GateSpeaker))
        speaker.clock = lambda: self.now + self.later

    async def preview(self, node=CANYON, **query):
        response = await self.client.get("/api/scheduled-links/alerts", params={"node": node, **query}, headers=self.cookie("ada"))
        self.assertEqual(response.status, 200)
        return await response.json()

    def alerts(self, **before):
        return {BEFORE: before, GOING_BACK: {"play": "off"}, AFTER: {"play": "off"}}

    async def test_the_picker_has_the_repeaters_own_sounds_and_its_gates_limit(self):
        data = await self.preview()
        self.assertEqual((data["why"], data["no_speech"], data["no_sounds"], data["sounds"]), ("", "", "", ["back-home", "net-soon"]))
        self.assertEqual(data["max_chars"], 300)
        self.links.gate.max_chars, self.later = 35, 3600
        data = await self.preview(name="Sunday Net", target=EVENT_1, start="19:45")
        self.assertEqual((data["max_chars"], data["alerts"][0]["text"]), (35, "Sunday Net starts at 7:45 PM."))
        self.links.gate.sounds, self.later = None, 7200
        data = await self.preview()
        self.assertEqual((data["why"], data["sounds"], data["no_sounds"]), ("", [], "its gate doesn't offer saved sounds"))
        self.links.gate.max_chars, self.later = 0, 10800
        self.assertIn("offers neither speech nor sounds", (await self.preview())["why"])
        self.assertIn("no gate in front of it", (await self.preview(MESA))["why"])

    async def test_its_own_sounds_can_be_saved_and_the_dashboards_cannot(self):
        await self.refused("pick one of the saved sounds Canyon Point can play",
                           alerts=self.alerts(play="sound", sound="announcements/net-tonight"))
        status, data = await self.save(alerts=self.alerts(play="sound", sound="net-soon"))
        self.assertEqual((status, data["link"]["alerts"][BEFORE]["sound"]), (200, "net-soon"))

    async def test_words_its_gate_would_refuse_are_refused_as_they_are_saved(self):
        await self.refused("warning before the start: Canyon Point's gate can't speak “_”", alerts=self.alerts(play="text", text="Net_soon"))
        self.links.gate.max_chars, self.later = 10, 3600
        await self.refused("warning before the start: Canyon Point's gate takes 10 characters at most, and this comes to 11 as it is spoken", alerts=self.alerts(play="text", text="Net is soon"))
        self.links.gate.nodes, self.later = set(), 7200  # it can't be known now, so it is skipped when it is due
        self.assertEqual((await self.save(alerts=self.alerts(play="text", text="Net_soon")))[0], 200)

    async def test_its_limit_is_on_the_words_as_they_are_spelled_out(self):  # arakasi1/sm-elite#201
        self.engine.settings.on_air[CANYON] = OnAir("Canyon_Club", "N0CYN")
        whole = "Sunday Net starts at 7:45 PM. This repeater will be linked to Event 1. This is N0CYN."  # 12 more spoken
        form = {"name": "Sunday Net", "target": EVENT_1, "start": "19:45"}
        for step, (most, shown) in enumerate(((len(whole) + 8, whole), (len(whole) + 7, whole.removesuffix(" This is N0CYN.")),
                                              (40, "Sunday Net starts at 7:45 PM."))):
            self.links.gate.max_chars, self.later = most, 3600 * step
            self.assertEqual((await self.preview(**form))["alerts"][0]["text"], shown)
        self.links.gate.max_chars, self.later = 12, 14400
        await self.refused("Canyon Point's gate takes 12 characters at most, and this comes to 13 as it is spoken",
                           alerts=self.alerts(play="text", text="{callsign}"))
        self.links.gate.max_chars, self.later = 13, 18000
        await self.refused("Canyon Point's gate can't speak “_”", alerts=self.alerts(play="text", text="{club}"))
        self.assertEqual((await self.save(alerts=self.alerts(play="text", text="{callsign}")))[0], 200)

    async def test_an_edit_keeps_a_sound_while_the_gate_cannot_be_asked(self):
        _, data = await self.save(alerts=self.alerts(play="sound", sound="net-soon"))
        self.links.gate.nodes, self.later = set(), 3600
        edit = {**self.NET, "end": "21:30", "alerts": self.alerts(play="sound", sound="net-soon")}
        status, data = await self.call("PUT", "/1", **edit)
        self.assertEqual((status, data["link"]["alerts"][BEFORE]["sound"]), (200, "net-soon"))
        status, data = await self.call("PUT", "/1", **{**edit, "alerts": self.alerts(play="sound", sound="back-home")})
        self.assertEqual(status, 400)
        self.links.gate.nodes, self.links.gate.sounds, self.later = {CANYON}, ["back-home"], 7200  # now it is known to be gone
        self.assertEqual((await self.call("PUT", "/1", **edit))[0], 400)


    def slow_gate(self):
        """Have asking the gate take until the returned event is set; ``asked`` counts who waits for it."""
        player, go = self.engine.link_alerts, asyncio.Event()
        offer, self.asked = player.offer, 0

        async def slow(node):
            self.asked += 1
            await go.wait()
            return await offer(node)

        player.offer = slow
        return go

    async def waits(self, count=1):
        async with asyncio.timeout(5):
            while self.asked < count:
                await asyncio.sleep(0.01)

    async def test_two_that_overlap_are_not_both_saved_while_a_gate_takes_its_time(self):
        go = self.slow_gate()
        both = [asyncio.create_task(self.save(name=name, target=target)) for name, target in (("A", EVENT_1), ("B", EVENT_2))]
        await self.waits(2)
        go.set()
        answers = await asyncio.gather(*both)
        self.assertEqual(sorted(status for status, _ in answers), [200, 400])
        self.assertEqual(len(self.store.links()), 1)

    async def test_an_edit_goes_by_what_is_saved_once_the_gate_has_answered(self):
        await self.save()
        await self.save(name="Other", node=MESA)
        for change, expected in ((lambda: self.store.update(replace(self.store.get(2), node=CANYON), self.now), 400),
                                 (lambda: self.store.delete(1), 404)):
            with self.subTest(expected=expected):
                go = self.slow_gate()
                edit = asyncio.create_task(self.call("PUT", "/1", **{**self.NET, "end": "21:30"}))
                await self.waits()
                change()
                go.set()
                self.assertEqual((await edit)[0], expected)

    async def test_who_may_not_make_one_has_no_gate_asked(self):
        self.slow_gate()
        self.assertEqual((await self.save(user="vra"))[0], 403)
        self.assertEqual(self.asked, 0)


class NoRolesTests(unittest.IsolatedAsyncioTestCase):
    """A site with no roles has no alerts, so no gate is ever asked anything."""

    async def test_nothing_is_asked_and_there_is_no_route(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            auth = AuthStore(data / "smelite.db")
            self.addCleanup(auth.close)
            auth.create_user("ada", "long-password", "admin")
            settings = Settings(demo=True, data_dir=data)
            settings.nodes = [NodeConfig(node=number, host="demo", port=0, user="demo", password="") for number in ("1998", "1999")]
            engine = Engine(settings, auth, NodeDirectory(data / "a", data / "b", "", 15), schedule=ScheduleStore(data / "s.db"),
                            scheduled_links=ScheduledLinkStore(data / "l.db"))
            asked = []
            engine.demo_links.ask_gate = lambda command, local, now: asked.append(command)
            app = web.Application(middlewares=[server.guard])
            app["engine"] = engine
            app.router.add_get("/api/scheduled-links/alerts", scheduled_links_alerts)
            cookie = {"Cookie": f"smelite={auth.create_session(auth.get_user('ada'))}"}
            async with TestClient(TestServer(app)) as client:
                response = await client.get("/api/scheduled-links/alerts", params={"node": "1999"}, headers=cookie)
                self.assertEqual(response.status, 404)
            await engine.link_runner.tick(1000.0)
            self.assertEqual(asked, [])
            await engine.close()


if __name__ == "__main__":
    unittest.main()
