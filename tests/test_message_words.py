"""What a message says on each node (fork feature, arakasi1/sm-elite#194): its settings, and callsigns for the voice."""

import asyncio
import hashlib
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from test_messages import AMY, EVENT_1, HUB, NET, RYAN, AnnounceCase, node

from smelite.config import load_settings
from smelite.link_alerts import SOUND, Say
from smelite.link_alert_player import Alert, Broken
from smelite.message_schedule import MessageSchedules
from smelite.message_audio import Speech
from smelite.messages import Messages
from smelite.schedule import Job
from smelite.sounds import SoundError
from smelite.wording import NodeWords, OnAir

TEMPLATE = "QST from the {club}. … This is {callsign}."
EVENT_2 = "1995"
WORDING = "QST from the {club}. Net at 8. This is {callsign}."
ON_HUB = "Q, S, T from the Hub Club. Net at 8. This is N, 0, H, U, B."
ON_EVENT_1 = "Q, S, T from the Event Club. Net at 8. This is N, 0, R, D, G."
NO_CALLSIGN = "Event 2 has no callsign set, so it can't say this: set callsign for 1995 in nodes.ini"


class SettingTests(unittest.TestCase):
    def load(self, nodes, sounds=f"[sounds]\nmessage_template = {TEMPLATE}\n"):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "smelite.ini"
            path.write_text(f"[server]\ndata_dir = {tmp}\n{sounds}", encoding="utf-8")
            (Path(tmp) / "nodes.ini").write_text(nodes, encoding="utf-8")
            return load_settings(path).on_air

    def test_each_node_has_its_own_and_a_multinode_gets_them_from_its_own_section(self):
        on_air = self.load("[1993]\nhost = 127.0.0.1\nmultinodes = 1994\nclub = Hub  Club\ncallsign = n0hub\n\n"
                           "[1994]\nrole = hub\nclub = Event Club\ncallsign = N0RDG/R\nmessage_template = This is {callsign}.\n")
        self.assertEqual(on_air, {"1993": OnAir("Hub Club", "N0HUB", TEMPLATE),
                                  "1994": OnAir("Event Club", "N0RDG/R", "This is {callsign}.")})

    def test_unset_is_empty(self):
        self.assertEqual(self.load("[1993]\nhost = 127.0.0.1\n", ""), {"1993": OnAir()})

    def test_a_value_that_would_be_spoken_wrong_is_ignored_with_a_warning(self):
        with self.assertLogs("smelite", "WARNING") as logged:
            on_air = self.load("[1993]\nhost = 127.0.0.1\nclub = The {callsign} club\ncallsign = N0HUB repeater\n", "")
        self.assertEqual(on_air, {"1993": OnAir()})
        self.assertEqual(len(logged.output), 2)


class FinishedWordingTests(unittest.TestCase):
    def setUp(self):
        self.words = NodeWords({"1993": OnAir("Hub Club", "N0HUB"), "1994": OnAir("Event Club", "N0RDG"), "1995": OnAir("Third Club")},
                               lambda node: {"1995": "Event 2"}.get(node, node))

    def test_each_node_fills_in_its_own(self):
        text = "QST from the {club}. {Club} net at 8. This is { callsign }."
        self.assertEqual(self.words.finish(text, "1993", 300), "QST from the Hub Club. Hub Club net at 8. This is N0HUB.")
        self.assertEqual(self.words.finish(text, "1994", 300), "QST from the Event Club. Event Club net at 8. This is N0RDG.")

    def test_a_missing_setting_is_named_and_only_when_the_wording_needs_it(self):
        self.assertEqual(self.words.finish("From the {club}", "1995", 300), "From the Third Club")
        for number, text, told in (("1995", TEMPLATE, "Event 2 has no callsign set, so it can't say this: set callsign for 1995 in nodes.ini"),
                                 ("1996", TEMPLATE, "1996 has no club name or callsign set, so it can't say this: "
                                                    "set club and callsign for 1996 in nodes.ini"),
                                 ("", TEMPLATE, "pick the node whose club name and callsign to fill in")):
            with self.assertRaises(SoundError) as raised:
                self.words.finish(text, number, 300)
            self.assertEqual(str(raised.exception), told)

    def test_the_limit_is_on_the_finished_wording(self):
        self.assertEqual(self.words.finish("{club}", "1993", 8), "Hub Club")  # longer only as typed
        self.assertEqual(self.words.finish("{callsign}{callsign}{callsign}", "1993", 15), "N0HUB" * 3)
        with self.assertRaises(SoundError) as raised:
            self.words.finish("From the {club}", "1994", 18)
        self.assertEqual(str(raised.exception), "on 1994 this comes to 19 characters, and 18 is the most")

    def test_braces_that_are_no_blank_are_left_as_typed(self):
        self.assertEqual(self.words.finish("{event at 8 {}", "1996", 300), "{event at 8 {}")


class SpokenTests(unittest.TestCase):
    def setUp(self):
        self.said = NodeWords({"1993": OnAir("", "N0HUB"), "1994": OnAir("", "LU0X")}, str).said

    def test_qst_and_callsigns_are_spoken_letter_by_letter(self):
        # Made up: US calls whose suffix starts with X aren't given to amateurs.
        for text, said in (
            ("QST from the club. This is N0HUB.", "Q, S, T from the club. This is N, 0, H, U, B."),
            ("qst qst", "Q, S, T Q, S, T"),
            ("W1XAW, K7XA and KA7XCD", "W, 1, X, A, W, K, 7, X, A, and K, A, 7, X, C, D"),
            ("K7XA's net", "K, 7, X, A's net"),
            ("Ask W7X.", "Ask W, 7, X."),
            ("NØXYZ/7 and VE3XBC, 2E0XYZ", "N, 0, X, Y, Z, slash, 7 and V, E, 3, X, B, C, 2, E, 0, X, Y, Z"),
            # A node's own, in any form.
            ("this is n0hub, or LU0X", "this is N, 0, H, U, B, or L, U, 0, X"),
        ):
            self.assertEqual(self.said(text), said)

    def test_ordinary_words_numbers_rooms_and_dates_are_left_alone(self):
        for text in ("Room 2B, room A1, 12/25/2026 and 3PM to 10 PM", "H2O, B2B, P2P, MP3, MP3S, 5G, 4X4, A1, A1C, K9, R2D2, COVID19",
                     "Take I15 to exit 8, US89A, on 146.940 MHz, PL 100.0, D023", "The 2ND and 3RD of DEC, 70CM and 2M",
                     "FEMA IS700, SKYWARN, ARES, a Q and A", "n0xyz and b2bx"):
            self.assertEqual(self.said(text), text)


class NodeWordingCase(AnnounceCase):
    """Two hubs with a club name and a callsign each, and one whose callsign isn't set."""

    on_air = {HUB: OnAir("Hub Club", "N0HUB", TEMPLATE), EVENT_1: OnAir("Event Club", "N0RDG"), EVENT_2: OnAir("Third Club")}

    @staticmethod
    def nodes():
        return [node(HUB, "hub", "Hub"), node(EVENT_1, "hub", "Event 1"), node(EVENT_2, "hub", "Event 2")]

    async def save(self, user="op", text=WORDING, node=HUB, **more):
        return await super().save(user, text=text, node=node, **more)

    async def play(self, where, user="op", name=NET, **more):
        return await self.call(user, "play", {"node": where, "name": name, "scope": "links", **more})

    def spoken(self):
        """What each sound sent to Asterisk says: the node, and the words the voice was given."""
        return [(number, next(file for end in (".ul", ".ulaw") if (file := Path(path + end)).exists()).read_text().split("\n")[1])
                for _, _, number, path in map(str.split, self.sent)]

    def set_on_air(self, **nodes):
        """The service started again with other settings."""
        self.engine.words = NodeWords({number[1:]: values for number, values in nodes.items()}, self.engine.verbs.name)
        self.engine.messages = Messages(self.store, self.engine.sounds, MessageSchedules(self.engine), self.engine.words)

    def job(self, where, name=NET):
        job = Job(node=where, action="play", at="20:00", days=[1], owner="op", sound=name, scope="links")
        self.engine.schedule.add(job)
        return job

    def kept(self):
        return len(list((self.root / "message-audio").glob("*")))


class PlayedPerNodeTests(NodeWordingCase):
    async def test_one_message_names_each_hubs_own_club_and_callsign(self):
        saved = await self.save()
        self.assertEqual(saved["text"], WORDING)
        for where in (HUB, EVENT_1):
            self.assertEqual((await self.play(where))[0], 200)
        self.assertEqual(self.spoken(), [(HUB, ON_HUB), (EVENT_1, ON_EVENT_1)])

    async def test_each_finished_wording_is_made_once_and_used_again_after_a_restart_too(self):
        await self.save()
        for where in (HUB, EVENT_1, EVENT_1, HUB):
            await self.play(where)
        self.assertEqual(self.rendered(), 2)
        self.set_on_air(**{f"n{number}": values for number, values in self.on_air.items()})
        await self.play(EVENT_1)
        self.assertEqual((self.rendered(), len(self.sent)), (2, 5))

    async def test_two_hubs_that_play_it_in_the_same_minute_both_get_it(self):
        self.engine.words.nodes[EVENT_2] = OnAir("Event Club", "N0RDG")
        await self.save()
        self.engine.wait_until_clear = mock.AsyncMock()
        results = await asyncio.gather(*(self.engine.run_scheduled(self.job(where)) for where in (HUB, EVENT_1, EVENT_2)))
        self.assertEqual(results, [f"played {NET}"] * 3)
        self.assertEqual(sorted(self.spoken()), [(HUB, ON_HUB), (EVENT_1, ON_EVENT_1), (EVENT_2, ON_EVENT_1)])
        self.assertEqual(self.rendered(), 2)

    async def test_new_wording_or_a_changed_setting_is_never_played_from_old_audio(self):
        await self.save()
        await self.play(EVENT_1)
        await self.call("op", "edit", {"name": NET, "title": "Net", "text": "This is {callsign}.", "voice": AMY, "node": HUB})
        await self.play(EVENT_1)
        self.set_on_air(n1993=OnAir("Hub Club", "N0HUB"), n1994=OnAir("Event Club", "N0NET"))
        await self.play(EVENT_1)
        self.assertEqual([words for _, words in self.spoken()], [ON_EVENT_1, "This is N, 0, R, D, G.", "This is N, 0, N, E, T."])

    async def test_audio_nothing_says_any_more_is_removed(self):
        await self.save()
        for where in (HUB, EVENT_1):
            await self.play(where)
        self.assertEqual(self.kept(), 2)
        self.set_on_air(n1993=OnAir("Hub Club", "N0HUB"), n1994=OnAir("Event Club", "N0NET"))
        self.assertEqual(self.kept(), 1)
        await self.call("op", "edit", {"name": NET, "title": "Net", "text": "{club} net.", "voice": AMY, "node": HUB})
        self.assertEqual(self.kept(), 1)
        await self.call("op", "delete", {"name": NET})
        self.assertEqual(self.kept(), 0)

    async def test_it_plays_with_the_root_helper_off(self):
        await self.save()
        self.helper_fails = True
        self.assertEqual((await self.play(EVENT_1))[0], 200)

    async def test_asterisk_can_read_what_it_is_given(self):
        await self.save()
        await self.play(EVENT_1)
        path = Path(self.sent[0].split()[3] + ".ul")
        self.assertEqual(path.stat().st_mode & 0o777, 0o644)

    async def test_kept_speech_goes_by_its_speed_and_keeps_its_old_name_without_one(self):
        plain = Speech("Hello", "Hello", AMY)
        self.assertEqual(plain.file, hashlib.sha256(f"{AMY}\nHello".encode()).hexdigest() + ".ul")
        self.assertNotEqual(replace(plain, speed="slower").file, plain.file)
        await self.save(speed="slower")
        await self.play(EVENT_1)
        path = Path(self.sent[0].split()[3] + ".ul")
        self.assertEqual(path.read_text(), f"{AMY} at 1.25\n{ON_EVENT_1}")

    async def test_another_voice_steps_in_for_one_that_is_gone(self):
        await self.save(voice=RYAN)
        (self.root / "voices" / f"{RYAN}.onnx").unlink()
        self.assertEqual((await self.play(HUB))[0], 200)  # made when it was saved
        self.assertEqual(self.spoken()[-1], (HUB, ON_HUB.replace(AMY, RYAN)))
        self.assertEqual((await self.play(EVENT_1))[0], 200)  # not made before, so the first installed voice says it
        self.assertEqual(self.spoken()[-1], (EVENT_1, ON_EVENT_1))
        self.assertEqual((await self.listed())["voice"], RYAN)  # it is back once its voice is

    async def test_typed_speech_is_filled_in_the_same_way(self):
        status, _ = await self.call("op", "speak", {"node": EVENT_1, "text": WORDING, "voice": AMY, "scope": "links"})
        self.assertEqual((status, self.spoken()), (200, [(EVENT_1, ON_EVENT_1)]))
        self.assertEqual(self.logged()[-1][3], "QST from the Event Club. Net at 8. This is N0RDG.")
        status, reply = await self.call("op", "speak", {"node": EVENT_2, "text": WORDING, "voice": AMY, "scope": "links"})
        self.assertEqual((status, reply["error"], len(self.sent)), (400, NO_CALLSIGN, 1))

    async def test_a_message_without_blanks_plays_from_its_own_file_with_qst_and_callsigns_spelled(self):
        await self.save(text="QST, this is N0XYZ.", node="")
        await self.play(EVENT_2)
        self.assertEqual(self.sent, [f"rpt playback {EVENT_2} {self.library}/{NET}"])
        self.assertEqual((self.audio(), self.kept()), (f"{AMY}\nQ, S, T, this is N, 0, X, Y, Z.", 0))


class LostAudioTests(NodeWordingCase):
    """A typed message whose file isn't the audio made from its wording is spoken from the wording (review of #192 and #194)."""

    PLAIN = "QST, the net is at eight."
    SAID = "Q, S, T, the net is at eight."

    async def lose(self, name=NET):
        """As after a settings restore on another machine, which brings the wording and no audio."""
        (self.library / f"{name}.ulaw").unlink()

    async def test_one_whose_file_is_missing_is_spoken_once_and_played_wherever_it_is_wanted(self):
        await self.save(text=self.PLAIN)
        await self.lose()
        self.assertEqual((await self.listed())["audio"], "missing")
        for where in (HUB, EVENT_2):
            self.assertEqual((await self.play(where))[0], 200)
        await self.save(title="Another", text="Something else.")  # which removes the speech nothing says any more
        self.engine.wait_until_clear = mock.AsyncMock()
        self.assertEqual(await self.engine.run_scheduled(self.job(EVENT_1)), f"played {NET}")
        self.assertEqual(self.spoken(), [(HUB, self.SAID), (EVENT_2, self.SAID), (EVENT_1, self.SAID)])
        self.assertEqual((self.rendered(), self.kept()), (3, 1))  # the two messages, and this one's speech

    async def test_audio_that_is_not_the_wordings_is_never_played(self):
        await self.save(text=self.PLAIN)
        (self.library / f"{NET}.ulaw").write_text("an older\nwording")
        listed = await self.listed()
        self.assertEqual((listed["audio"], listed["seconds"]), ("changed", None))  # that file's length isn't the message's
        self.assertEqual((await self.play(HUB))[0], 200)
        self.assertEqual(self.spoken(), [(HUB, self.SAID)])

    async def test_once_its_audio_is_made_again_it_plays_from_its_file(self):
        await self.save(text=self.PLAIN)
        await self.lose()
        await self.play(HUB)
        await self.call("op", "edit", {"name": NET, "title": "Net", "text": self.PLAIN, "voice": AMY, "node": HUB})
        await self.play(HUB)
        self.assertEqual((self.sent[-1], self.kept()), (f"rpt playback {HUB} {self.library}/{NET}", 0))

    async def test_one_that_names_the_club_and_callsign_needs_no_file_either(self):
        await self.save()
        await self.lose()
        for where in (HUB, EVENT_1):
            self.assertEqual((await self.play(where))[0], 200)
        self.assertEqual(self.spoken(), [(HUB, ON_HUB), (EVENT_1, ON_EVENT_1)])

    async def test_one_that_cannot_be_spoken_is_refused_with_the_reason(self):
        await self.save(text=self.PLAIN, voice=RYAN)
        await self.lose()
        self.engine.sounds.max_chars = 10
        self.assertEqual(await self.play(HUB), (400, {"error": "keep it under 10 characters"}))
        self.engine.sounds.max_chars = 300
        (self.root / "voices" / f"{RYAN}.onnx").unlink()
        self.engine.sounds.asl_tts = "/nowhere/asl-tts"
        why = "text-to-speech isn't installed, so it can't be spoken"
        self.assertEqual(await self.play(HUB), (400, {"error": why}))
        self.assertEqual(await self.engine.run_scheduled(self.job(HUB)), f"failed: {why}")
        self.assertEqual(self.sent, [])

    async def test_a_recording_without_its_file_still_cannot_play(self):
        await self.upload("op", title="Club song")
        song = "announcements/club-song"
        await self.lose(song)
        self.assertEqual(await self.play(HUB, name=song), (400, {"error": "that sound is not in the library"}))


class MissingSettingTests(NodeWordingCase):
    async def test_nothing_is_saved_or_played_with_a_blank_in_it(self):
        for where, told in ((EVENT_2, NO_CALLSIGN), ("", "pick the node whose club name and callsign to fill in")):
            body = {"title": "Net tonight", "text": WORDING, "voice": AMY, "node": where}
            self.assertEqual(await self.call("op", "save", body), (400, {"error": told}))
        self.assertIsNone(await self.listed())
        await self.save()
        self.assertEqual(await self.play(EVENT_2), (400, {"error": NO_CALLSIGN}))
        body = {"name": NET, "title": "Net", "text": "{callsign} {club}", "voice": AMY, "node": EVENT_2}
        self.assertEqual(await self.call("op", "edit", body), (400, {"error": NO_CALLSIGN}))
        self.assertEqual(((await self.listed())["text"], self.sent), (WORDING, []))

    async def test_a_setting_removed_later_stops_a_scheduled_play_before_its_wait_and_flags_it(self):
        await self.save()
        self.set_on_air(n1993=OnAir("Hub Club"))
        self.engine.wait_until_clear = mock.AsyncMock()
        result = await self.engine.run_scheduled(self.job(HUB))
        self.assertEqual(result, "failed: Hub has no callsign set, so it can't say this: set callsign for 1993 in nodes.ini")
        self.assertEqual((self.sent, self.engine.wait_until_clear.await_count), ([], 0))
        self.assertEqual(list(self.engine.schedule.flags.unseen("ada", [HUB])), [HUB])

    async def test_an_edit_during_the_wait_for_a_quiet_moment_is_what_plays(self):
        await self.save()

        async def edited(_node):
            await self.call("op", "edit", {"name": NET, "title": "Net", "text": "{club} net is off.", "voice": AMY, "node": HUB})

        self.engine.wait_until_clear = edited
        self.assertEqual(await self.engine.run_scheduled(self.job(HUB)), f"played {NET}")
        self.assertEqual(self.spoken(), [(HUB, "Hub Club net is off.")])

    async def test_the_limit_is_on_what_each_node_says(self):
        self.engine.sounds.max_chars = 20
        await self.save(text="{club} {callsign} net")  # longer as typed, 18 on Hub and 20 on Event 1
        self.assertEqual((await self.play(EVENT_1))[0], 200)
        self.engine.sounds.max_chars = 19
        self.assertEqual(await self.play(EVENT_1), (400, {"error": "on Event 1 this comes to 20 characters, and 19 is the most"}))
        self.assertEqual((await self.play(HUB))[0], 200)

    async def test_an_account_kept_to_some_nodes_saves_for_those_and_is_sent_only_theirs(self):
        body = {"title": "Net tonight", "text": WORDING, "voice": AMY}
        self.assertEqual((await self.call("eve", "save", {**body, "node": HUB}))[0], 403)
        self.assertEqual((await self.call("eve", "save", {**body, "node": EVENT_1}))[0], 200)
        self.assertEqual((await self.call("eve", "edit", {**body, "name": NET, "node": HUB}))[0], 403)
        _, info = await self.call("eve")
        self.assertEqual(info["wording"]["nodes"], {EVENT_1: {"club": "Event Club", "callsign": "N0RDG", "template": ""}})
        _, info = await self.call("op")
        self.assertEqual(list(info["wording"]["nodes"]), [HUB, EVENT_1, EVENT_2])
        self.assertEqual(info["wording"]["nodes"][HUB]["template"], TEMPLATE)


class OutsideLinkTests(NodeWordingCase):
    async def test_the_question_about_an_outside_node_comes_before_the_speech_is_made(self):
        await self.save()

        async def poll(node_id):
            conns = [{"node": "1981", "direction": "OUT", "state": "ESTABLISHED", "mode": "T"}] if node_id == EVENT_1 else []
            return {"node": node_id, "online": True, "conns": conns}

        self.engine._poll_node = poll
        status, reply = await self.play(EVENT_1)
        self.assertEqual((status, reply["nodes"], self.rendered()), (409, ["1981"], 1))
        status, _ = await self.play(EVENT_1, confirmed=["1981"])
        self.assertEqual((status, self.spoken()), (200, [(EVENT_1, ON_EVENT_1)]))


class LinkAlertTests(NodeWordingCase):
    """A scheduled link's alert that plays a saved message."""

    @staticmethod
    def nodes():
        nodes = NodeWordingCase.nodes()
        for each in nodes:
            each.host = "127.0.0.1"  # the dashboard's own Asterisk, which plays its files
        return nodes

    def alert(self, where, sound=NET):
        return Alert(("start", 1, "before"), where, "links", "op", Say(SOUND, sound=sound), "")

    async def test_it_says_the_wording_of_the_node_it_plays_on(self):
        await self.save()
        clip = await self.engine.link_alerts.prepare(self.alert(EVENT_1))
        await clip.play()
        self.assertEqual(self.spoken(), [(EVENT_1, ON_EVENT_1)])
        with self.assertRaises(Broken) as raised:
            await self.engine.link_alerts.prepare(self.alert(EVENT_2))
        self.assertEqual(str(raised.exception), NO_CALLSIGN)

    async def test_a_message_without_its_audio_is_spoken_and_can_be_picked(self):
        await self.save(text="The net is at eight.")
        (self.library / f"{NET}.ulaw").unlink()
        offer = await self.engine.link_alerts.offer(EVENT_2)
        self.assertEqual(offer.sounds[NET], 1.4)  # about, until it is made
        clip = await self.engine.link_alerts.prepare(self.alert(EVENT_2))
        await clip.play()
        self.assertEqual(self.spoken(), [(EVENT_2, "The net is at eight.")])

    async def test_other_sounds_play_from_their_files_as_before(self):
        await self.save(text="The net is at eight.", node="")
        for sound in (NET, "rebooted"):
            clip = await self.engine.link_alerts.prepare(self.alert(EVENT_2, sound))
            await clip.play()
        self.assertEqual(self.sent, [f"rpt playback {EVENT_2} {self.library}/{sound}" for sound in (NET, "rebooted")])


class NoRolesWordingTests(AnnounceCase):
    """A site with no ``role`` keys: text is spoken as typed, whatever nodes.ini says."""

    on_air = NodeWordingCase.on_air

    @staticmethod
    def nodes():
        return [node(HUB), node(EVENT_1)]

    async def test_nothing_is_filled_in_spelled_or_sent_to_the_page(self):
        await self.call("ada", "save", {"name": "net-tonight", "text": WORDING, "voice": AMY, "node": HUB})
        self.assertEqual(self.audio(), f"{AMY}\n{WORDING}")
        status, _ = await self.call("op", "speak", {"node": HUB, "text": WORDING, "voice": AMY})
        self.assertEqual((status, Path(self.sent[0].split()[3] + ".ul").read_text()), (200, f"{AMY}\n{WORDING}"))
        await self.call("op", "play", {"node": HUB, "name": NET})
        self.assertEqual(self.sent[1], f"rpt localplay {HUB} {self.library}/{NET}")
        _, info = await self.call("op")
        self.assertNotIn("wording", info)
        self.assertFalse((self.root / "message-audio").exists())


if __name__ == "__main__":
    unittest.main()
