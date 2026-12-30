"""Announce on one repeater, on its own radio (#154): over HTTP, with ``FakeGate`` in front of the repeaters elsewhere."""

import asyncio
import unittest
from dataclasses import replace
from unittest import mock

from test_gate_alerts import NOT_PERMITTED, SECRET, FakeGate
from test_messages import AMY, HUB, AnnounceCase, node

from asl_rm import gate_announce, monitor, repeater_announce_api
from asl_rm.config import NodeConfig, NodeInfo
from asl_rm.link_alert_player import LOCAL, Alert
from asl_rm.link_alerts import BEFORE, TEXT, Say
from asl_rm.wording import OnAir

RIDGE, MESA, CANYON = "1990", "1991", "1992"
THIS_NODE = "this node only"


class RepeaterCase(AnnounceCase):
    """Ridge Hill and Canyon Point are elsewhere, behind one gate; Mesa Peak runs on the dashboard's own Asterisk."""

    on_air = {RIDGE: OnAir("Ridge Club", "N0RDG"), MESA: OnAir("Mesa Club", "N0MSA"), HUB: OnAir("Hub Club", "N0HUB")}
    here = (HUB, MESA)

    @staticmethod
    def nodes():
        return [node(HUB, "hub", "Hub"), node(MESA, "repeater", "Mesa Peak"),
                *(NodeConfig(node=number, host="127.0.0.1", port=0, user="hub", password=SECRET, label=label,
                             network=NodeInfo(role="repeater", label=label))
                  for number, label in ((RIDGE, "Ridge Hill"), (CANYON, "Canyon Point")))]

    async def get_application(self):
        app = await super().get_application()
        repeater_announce_api.add_routes(app)
        self.gate = FakeGate()
        await self.gate.start()
        self.addAsyncCleanup(self.gate.stop)
        for config in self.engine.settings.nodes:
            if config.node in (RIDGE, CANYON):
                config.port = self.gate.port
        self.keyed, self.silent = False, False

        async def here(number):  # the gate is on this machine too, so the address can't tell
            return number in self.here

        async def poll(number):
            return {"node": number, "online": not self.silent, "rx_keyed": self.keyed, "conns": []}

        self.engine.on_own_asterisk, self.engine._poll_node = here, poll
        for name, value in (("POLITE_POLL", 0.01), ("POLITE_CLEAR", 0.03)):
            patch = mock.patch.object(monitor, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        return app

    async def post(self, how, user="ada", **body):
        response = await self.client.post(f"/api/sounds/{how}", json={"node": RIDGE, "scope": "local", "mode": "priority", **body},
                                          headers={"Cookie": f"asl-rm={self.tokens[user]}"})
        return response.status, await response.json()

    async def speak(self, text="Net soon.", **body):
        return await self.post("speak", text=text, **body)

    def logged(self):
        """The action log, the oldest first."""
        return [(entry["user"], entry["action"], entry["node"], entry["target"], entry["detail"], entry["result"])
                for entry in reversed(self.log.recent())]

    async def until(self, condition):
        async with asyncio.timeout(10):
            while not condition():
                await asyncio.sleep(0.01)

    def verbs(self):
        return [command.split()[1] for command in self.gate.asked]


class SpeakTests(RepeaterCase):
    async def test_typed_text_is_rendered_and_spoken_by_the_gate_on_the_repeater_alone(self):
        status, data = await self.speak("QST from the {club}. {event} soon. This is {callsign}.", words={"event": "Net"})
        self.assertEqual((status, data), (200, {"ok": True, "seconds": 2.4, "waiting": False}))
        self.assertEqual(self.gate.on_air, [(RIDGE, "Q, S, T from the Ridge Club. Net soon. This is N, 0, R, D, G.")])
        self.assertEqual(self.sent, [])  # nothing for Asterisk itself, which has no such file there
        self.assertEqual(self.logged(), [("ada", "speak", RIDGE, THIS_NODE, "QST from the Ridge Club. Net soon. This is N0RDG.", "done")])

    async def test_the_links_choice_is_refused_there_and_the_gate_is_not_asked(self):
        saved = await self.save()
        for how, what in (("speak", {"text": "Net soon."}), ("play", {"name": saved["name"]})):
            status, data = await self.post(how, scope="links", **what)
            self.assertEqual((status, data["error"]), (400, "Ridge Hill plays on its own radio only; to reach every linked repeater, "
                                                            "announce on the hub"))
        self.assertEqual((self.gate.asked, self.sent), ([], []))

    async def test_only_who_may_control_the_repeater_may(self):
        for user, status in (("eve", 403), ("vi", 401)):  # an operator of another node, and a viewer
            for how, what in (("speak", {"text": "Net soon."}), ("play", {"name": "rebooted"})):
                self.assertEqual((await self.post(how, user, **what))[0], status)
        self.assertEqual(self.gate.asked, [])

    async def test_the_limit_is_the_gates_with_callsigns_spelled_out(self):
        self.gate.max_chars = 22
        self.assertEqual((await self.speak("This is N0RDG."))[0], 200)  # comes to 22
        self.gate.asked.clear()
        status, data = await self.speak("That is N0RDG..")
        self.assertEqual((status, data["error"]), (400, "Ridge Hill's gate takes 22 characters at most, and this comes to 23 as it is spoken"))
        self.assertEqual((await self.speak("Net * soon"))[1]["error"], "Ridge Hill's gate can't speak “*”")
        self.assertNotIn("render", self.verbs())

    async def test_what_the_gate_refuses_is_told_and_logged_with_the_words(self):
        for command, reason in (
            ("gate render", "1990 already has 5 rendered texts waiting; speak one, or wait until they expire"),
            ("gate render", "1990 has had 30 texts in the last hour; try again later"),
            ("gate render", "the text has a character that isn't allowed"),
            ("gate speak", "no text with that id is waiting; it may have been spoken already or expired"),
        ):
            with self.subTest(reason):
                self.gate.fixed = {command: FakeGate.error(reason)}
                status, data = await self.speak()
                self.assertEqual((status, data["error"]), (400, f"Ridge Hill's gate: {reason}"))
                self.assertEqual(self.logged()[-1], ("ada", "speak", RIDGE, THIS_NODE, f"Ridge Hill's gate: {reason} · Net soon.", "refused"))
        self.assertEqual(self.gate.on_air, [])

    async def test_no_answer_is_a_failure_that_says_whether_it_may_have_played(self):
        for command, unsure in (("gate render", False), ("gate speak", True)):
            with self.subTest(command):
                self.gate.fixed = {command: None}
                status, data = await self.speak()
                self.assertEqual(status, 502)
                self.assertTrue(data["error"].startswith("Ridge Hill's gate stopped answering: "), data["error"])
                self.assertEqual(data["error"].endswith("so it isn't known whether it played"), unsure)
                self.assertEqual(self.logged()[-1][4:], (f"{data['error']} · Net soon.", "failed"))

    async def test_a_gate_that_is_busy_for_someone_else_is_asked_again_and_not_without_end(self):
        busy = FakeGate.error("1990 is already rendering a text; try again when it is done")
        self.gate.fixed = {"gate render": busy}
        asked = []

        async def sleep(seconds):
            asked.append(seconds)
            if len(asked) == 3:
                self.gate.fixed = {}

        self.engine.gate_speaker.sleep = sleep
        self.assertEqual((await self.speak())[0], 200)
        self.gate.fixed = {"gate render": busy}
        self.assertEqual((await self.speak())[1]["error"], "Ridge Hill's gate: 1990 is already rendering a text; try again when it is done")

    async def test_a_gate_that_takes_too_long_is_given_up_on_and_its_text_dropped(self):
        self.gate.held = asyncio.Event()
        with mock.patch.object(gate_announce, "PATIENCE", 0.1):
            status, data = await self.speak()
        self.assertEqual((status, data["error"]), (502, "Ridge Hill's gate is taking too long to make the speech; try again in a moment"))
        self.gate.held.set()
        await self.until(lambda: not self.gate.rendering)
        self.assertEqual(self.gate.waiting, {})

    async def test_a_second_one_while_the_first_is_made_is_refused_at_once(self):
        self.gate.held = asyncio.Event()
        first = asyncio.create_task(self.speak())
        await self.until(lambda: "render" in self.verbs())
        status, data = await self.speak("Another.")
        self.assertEqual((status, data["error"]), (400, "another announcement is being prepared; try again in a moment"))
        self.gate.held.set()
        self.assertEqual((await first)[0], 200)
        self.assertEqual(self.gate.on_air, [(RIDGE, "Net soon.")])


class WhenTests(RepeaterCase):
    """Polite waits once the text is rendered; Priority doesn't."""

    async def test_polite_plays_at_once_on_a_quiet_node_and_priority_on_a_busy_one(self):
        self.assertFalse((await self.speak(mode="polite"))[1]["waiting"])
        self.keyed = True
        self.assertFalse((await self.speak(mode="priority"))[1]["waiting"])
        self.assertEqual(len(self.gate.on_air), 2)

    async def test_polite_waits_on_a_busy_node_with_the_text_ready_and_one_at_a_time(self):
        self.keyed = True
        status, data = await self.speak(mode="polite")
        self.assertEqual((status, data["waiting"], len(self.gate.waiting), self.gate.on_air), (200, True, 1, []))
        self.assertEqual(self.logged()[-1][4:], ("Net soon. · waiting for the node to clear", "done"))
        status, data = await self.speak("Another.", mode="polite")
        self.assertEqual((status, data["error"]), (400, "an announcement is already waiting for Ridge Hill to clear"))
        self.assertEqual(self.verbs().count("render"), 1)
        self.keyed = False
        await self.until(lambda: self.gate.on_air)
        self.assertEqual(self.gate.on_air, [(RIDGE, "Net soon.")])

    async def test_one_that_waits_in_vain_or_fails_after_it_is_logged(self):
        self.keyed = True
        with mock.patch.object(monitor, "POLITE_WAIT", 0.05):
            await self.speak(mode="polite")
            await self.until(lambda: self.logged()[-1][1] == "sound not played")
        self.assertEqual(self.logged()[-1][:5], ("ada", "sound not played", RIDGE, "speech", "Ridge Hill stayed busy for 5 minutes"))
        await self.speak(mode="polite")
        self.gate.fixed = {"gate speak": FakeGate.error("Asterisk closed the session")}
        self.keyed = False
        await self.until(lambda: self.logged()[-1][1] == "sound not played")
        self.assertEqual(self.logged()[-1][4], "Ridge Hill's gate: Asterisk closed the session")
        self.assertEqual(self.gate.on_air, [])

    async def test_a_node_that_does_not_answer_counts_as_busy(self):
        self.silent = True
        self.assertTrue((await self.speak(mode="polite"))[1]["waiting"])

    async def test_it_takes_turns_with_a_scheduled_links_alert(self):
        self.engine.link_alerts.speakers = [self.engine.gate_speaker]
        self.gate.held = asyncio.Event()
        alert = self.engine.link_alerts.prepare(Alert(("link", 1, BEFORE), RIDGE, LOCAL, "ada", Say(TEXT, text="Alert."), "Alert."))
        await self.until(lambda: "render" in self.verbs())
        speaking = asyncio.create_task(self.speak())
        await asyncio.sleep(0.05)  # time enough to ask the gate, which would refuse a second text meanwhile
        self.assertEqual(self.verbs().count("render"), 1)
        self.gate.held.set()
        self.assertEqual((await speaking)[0], 200)
        await alert
        self.assertEqual([command.split(" ", 3)[3] for command in self.gate.asked if command.startswith("gate render")], ["Alert.", "Net soon."])
        self.assertEqual([words for _, words in self.gate.waiting.values()], ["Alert."])


class PlayTests(RepeaterCase):
    """Saved messages: a repeater behind a gate speaks their wording itself."""

    async def test_a_messages_wording_is_spoken_with_the_repeaters_own_names_and_what_was_filled_in(self):
        saved = await self.save(title="Net", text="{event} on the {club} repeater. This is {callsign}.", node=HUB)
        made = self.rendered()
        status, data = await self.post("play", name=saved["name"], words={"event": "Net"})
        self.assertEqual((status, data), (200, {"ok": True, "seconds": 2.4, "waiting": False}))
        self.assertEqual(self.gate.on_air, [(RIDGE, "Net on the Ridge Club repeater. This is N, 0, R, D, G.")])
        self.assertEqual((self.sent, self.rendered()), ([], made))  # neither the file nor the dashboard's voice
        self.assertEqual(self.logged()[-1], ("ada", "play sound", RIDGE, THIS_NODE,
                                             f"{saved['name']} · Net on the Ridge Club repeater. This is N0RDG.", "done"))

    async def test_one_without_blanks_is_spoken_too_with_its_words_in_the_log(self):
        saved = await self.save(text="The net is at eight.")
        self.assertEqual((await self.post("play", name=saved["name"]))[0], 200)
        self.assertEqual(self.gate.on_air, [(RIDGE, "The net is at eight.")])
        self.assertEqual(self.logged()[-1][4], f"{saved['name']} · The net is at eight.")

    async def test_it_needs_no_voice_on_the_dashboards_machine(self):
        saved = await self.save()
        for voice in (self.root / "voices").iterdir():
            voice.unlink()
        self.assertEqual((await self.post("play", name=saved["name"]))[0], 200)

    async def test_a_blank_left_empty_is_refused_and_nothing_is_rendered(self):
        saved = await self.save(text="{event} is tonight.")
        status, data = await self.post("play", name=saved["name"])
        self.assertEqual((status, data["error"]), (400, "fill in event first"))
        self.assertNotIn("render", self.verbs())

    async def test_a_recording_is_refused_with_the_reason(self):
        _, uploaded = await self.upload("ada", title="Jingle")
        for name in (uploaded["saved"]["name"], "rebooted"):
            status, data = await self.post("play", name=name)
            self.assertEqual((status, data["error"]),
                             (400, "this one has no wording, and Ridge Hill can only speak: it can't play the dashboard's recordings"))
        self.assertEqual(await self.post("play", name="nothing"), (400, {"error": "that sound is not in the library"}))
        self.assertEqual((self.sent, self.gate.on_air), ([], []))


class OfferTests(RepeaterCase):
    """What the dialog asks as it opens on a repeater."""

    async def offered(self, number=RIDGE, user="ada"):
        response = await self.client.get("/api/sounds/repeater", params={"node": number}, headers={"Cookie": f"asl-rm={self.tokens[user]}"})
        return response.status, await response.json()

    async def test_a_gate_that_speaks_gives_its_limit_and_its_sounds_are_not_asked_for(self):
        self.gate.max_chars = 200
        self.assertEqual(await self.offered(), (200, {"gate": True, "max_chars": 200, "why": ""}))
        self.assertEqual(self.gate.asked, ["gate features"])

    async def test_one_that_cannot_speak_says_why_and_speak_is_refused_with_it(self):
        no_such = "No such command 'gate features' (type 'core show help gate' for other possible commands)"
        later, clock = 0, self.engine.gate_speaker.clock
        self.engine.gate_speaker.clock = lambda: clock() + later
        for reply, why in (
            (FakeGate.error(no_such), "its own has no gate in front of it that can speak or play sounds"),
            (FakeGate.error(NOT_PERMITTED), "its gate is an older one that can't speak or play sounds"),
            (FakeGate.lines(f"play nodes={RIDGE}"), "its gate doesn't offer speech"),
            (FakeGate.lines(), "its gate offers neither speech nor sounds to the dashboard's login: both are off there, or can't work, "
                               "or the login is read-only"),
        ):
            with self.subTest(why):
                later += 3600
                self.gate.fixed = {"gate features": reply}
                told = f"Ridge Hill isn't on the dashboard's own Asterisk, and {why}"
                self.assertEqual(await self.offered(), (200, {"gate": True, "max_chars": 0, "why": told}))
                self.assertEqual(await self.speak(), (400, {"error": told}))
        self.assertNotIn("render", self.verbs())

    async def test_the_gate_is_asked_each_time_the_dialog_opens(self):
        for reply, why in ((None, "its own isn't answering"), (FakeGate.error(NOT_PERMITTED), "an older one")):
            self.gate.fixed = {"gate features": reply}
            self.assertIn(why, (await self.offered())[1]["why"])
            self.gate.fixed = {}
            self.assertEqual((await self.offered())[1]["why"], "")

    async def test_speak_to_one_that_does_not_answer_is_a_failure_logged_with_the_words(self):
        self.gate.fixed = {"gate features": None}
        status, data = await self.speak()
        self.assertEqual(status, 502)
        self.assertIn("its own isn't answering", data["error"])
        self.assertEqual(self.logged(), [("ada", "speak", RIDGE, THIS_NODE, f"{data['error']} · Net soon.", "failed")])

    async def test_it_is_for_repeaters_and_who_may_control_them(self):
        self.assertEqual((await self.offered(HUB))[0], 400)
        for user, status in (("eve", 403), ("vi", 401)):
            self.assertEqual((await self.offered(user=user))[0], status)
        self.assertEqual(self.gate.asked, [])


class OwnAsteriskTests(RepeaterCase):
    async def test_a_repeater_on_the_dashboards_own_asterisk_plays_files_as_a_hub_does(self):
        response = await self.client.get("/api/sounds/repeater", params={"node": MESA}, headers={"Cookie": f"asl-rm={self.tokens['ada']}"})
        self.assertEqual(await response.json(), {"gate": False, "max_chars": self.engine.sounds.max_chars, "why": ""})
        self.assertEqual((await self.speak(node=MESA, voice=AMY))[0], 200)
        self.assertEqual((await self.post("play", node=MESA, name="rebooted"))[0], 200)
        self.assertEqual([command.rsplit("/", 1)[0].split()[:3] for command in self.sent], [["rpt", "localplay", MESA]] * 2)
        self.assertEqual(self.gate.asked, [])


class NoRolesTests(RepeaterCase):
    """The same nodes without a role: today's API, and no gate is asked."""

    @staticmethod
    def nodes():
        return [replace(config, network=NodeInfo()) for config in RepeaterCase.nodes()]

    async def test_nothing_changed(self):
        response = await self.client.get("/api/sounds/repeater", params={"node": RIDGE}, headers={"Cookie": f"asl-rm={self.tokens['ada']}"})
        self.assertEqual(response.status, 404)
        for scope, verb in (("local", "localplay"), ("links", "playback")):
            self.sent.clear()
            status, data = await self.speak(voice=AMY, scope=scope)
            self.assertEqual((status, data["ok"]), (200, True))
            self.assertEqual(await self.post("play", name="rebooted", scope=scope), (200, {"ok": True, "waiting": False}))
            self.assertEqual([command.split()[:3] for command in self.sent], [["rpt", verb, RIDGE]] * 2)
        self.assertEqual(self.gate.asked, [])


if __name__ == "__main__":
    unittest.main()
