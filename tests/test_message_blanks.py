"""Messages with blanks to fill in, such as "{event} is tonight at {time}" (fork feature, arakasi1/sm-elite#197)."""

import tracemalloc
import unittest
from datetime import datetime
from pathlib import Path

from test_message_schedule import DENVER, REPEATER, MessageScheduleCase, message
from test_messages import AMY, EVENT_1, HUB, NET, node

from smelite.link_alert_player import Alert, Broken
from smelite.link_alerts import SOUND, Say
from smelite.message_schedule import MessageSchedules
from smelite.messages import Message, Messages
from smelite.monitor import Engine
from smelite.sounds import SoundError
from smelite.wording import NodeWords, OnAir, refuse_braces, to_fill

WORDING = "{event} is tonight at {time}. This is {callsign}."
WORDS = {"event": "Club meeting", "time": "19:00"}


class BlankTests(unittest.TestCase):
    def setUp(self):
        self.words = NodeWords({"1993": OnAir("Hub Club", "N0HUB"), "1994": OnAir("Event Club")}, str)

    def refused(self, text, words=None, node="1993", limit=300):
        with self.assertRaises(SoundError) as raised:
            self.words.finish(text, node, limit, words)
        return str(raised.exception)

    def test_each_blank_is_asked_for_once_and_the_nodes_own_are_not(self):
        self.assertEqual(to_fill("{Event} at { time }: the {event} of {club}, {callsign}. {event time}"), ["event", "time", "event time"])
        self.assertEqual(to_fill("QST from the {club}. {} { } {a{b"), [])

    def test_they_are_filled_in_wherever_they_stand(self):
        self.assertEqual(self.words.finish("{Event}! The { event } is at {time}. {callsign}", "1993", 300, WORDS),
                         "Club meeting! The Club meeting is at 19:00. N0HUB")
        self.assertEqual(self.words.finish("{event} at {time}", "", 300, WORDS), "Club meeting at 19:00")  # no node needed
        self.assertEqual(self.words.finish("{  event\t} at {\n time}", "1993", 300, WORDS), "Club meeting at 19:00")  # as typed
        refuse_braces("{  event\t} at {\n time}")

    def test_one_left_empty_is_named(self):
        for words, told in ((None, "fill in event and time first"), ({"event": "Net"}, "fill in time first"),
                            ({"event": " \u200b\n", "time": "8"}, "fill in event first"), ({"event": 5, "time": "8"}, "fill in event first")):
            self.assertEqual(self.refused(WORDING, words), told)
        self.assertIn("1994 has no callsign set", self.refused(WORDING, node="1994"))

    def test_what_is_filled_in_is_only_words(self):
        for value in ("{callsign}", "{time}", "a } b", "{"):
            self.assertEqual(self.refused(WORDING, {**WORDS, "event": value}), "what you fill in for event can't have { or } in it")
        # Nor can it take the place of the node's own club name and callsign.
        self.assertEqual(self.words.finish("{event} {club}", "1993", 300, {"event": " The\tnet ", "club": "Other"}), "The net Hub Club")

    def test_callsigns_and_qst_in_it_are_spelled(self):
        said = self.words.said(self.words.finish("{what} by {who}", "1993", 300, {"what": "QST", "who": "KA0XYZ"}))
        self.assertEqual(said, "Q, S, T by K, A, 0, X, Y, Z")

    def test_the_limit_is_on_the_finished_wording(self):
        self.assertEqual(self.words.finish("{a very long name} now", "1993", 6, {"a very long name": "It"}), "It now")
        self.assertEqual(self.refused("{event}", WORDS, limit=11), "on 1993 this comes to 12 characters, and 11 is the most")
        self.assertEqual(self.refused("{event}", WORDS, node="", limit=11), "this comes to 12 characters, and 11 is the most")

    def test_wording_that_could_never_fit_is_refused_however_short_what_goes_in(self):
        self.words.refuse_hopeless("Net {event} {event}", "1993", 7)
        with self.assertRaises(SoundError) as raised:
            self.words.refuse_hopeless("Net {event} {event}", "1993", 6)
        self.assertEqual(str(raised.exception), "on 1993 this comes to at least 7 characters once it is filled in, and 6 is the most")
        with self.assertRaises(SoundError):
            self.words.refuse_hopeless("{event} {callsign}", "1994", 300)

    def test_a_huge_result_is_refused_without_being_built(self):
        value = "long " * 200_000  # a million characters, 290 times over
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        told = self.refused("{a}" * 290, {"a": value})
        self.assertEqual(told, f"on 1993 this comes to {290 * (len(value) - 1)} characters, and 300 is the most")
        self.assertLess(tracemalloc.get_traced_memory()[1], 60_000_000)

    def test_more_blanks_than_fit_are_refused_before_any_is_named(self):
        text = " ".join(f"{{blank number {number}}}" for number in range(5000))
        for refuse in (lambda: self.words.finish(text, "1993", 300), lambda: self.words.refuse_hopeless(text, "1993", 300)):
            with self.assertRaises(SoundError) as raised:
                refuse()
            self.assertEqual(str(raised.exception), "on 1993 this comes to at least 9999 characters once it is filled in, and 300 is the most")

    def test_a_stray_or_badly_written_brace_is_told_plainly(self):
        for text in ("{event", "event}", "{{event}}", "{}", "{ }", "{event} }", "{" + "x" * 31 + "}", "{a{b}}"):
            with self.assertRaises(SoundError, msg=text) as raised:
                refuse_braces(text)
            self.assertEqual(str(raised.exception), "write a blank as {event}: one name of up to 30 characters between { and }, "
                                                    "and no other { or }")
        refuse_braces("{" + "x" * 30 + "} and { event's date }, {club}")


EVENT = "announcements/event-tonight"
SAID = "Club meeting is tonight at 19:00. This is N, 0, H, U, B."
FINISHED = "Club meeting is tonight at 19:00. This is N0HUB."


class BlanksCase(MessageScheduleCase):
    """Two hubs with callsigns, and the message "Event tonight" with an event and a time to fill in."""

    on_air = {HUB: OnAir("Hub Club", "N0HUB"), EVENT_1: OnAir("Event Club", "N0RDG")}

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.saved = await self.save(title="Event tonight", text=WORDING, node=HUB)
        self.renders.unlink()  # that of the message without blanks

    def body(self, **fields):
        return super().body(**{"name": EVENT, "words": WORDS, **fields})

    async def play(self, words=WORDS, node=HUB, name=EVENT, **more):
        return await self.call("op", "play", {"node": node, "name": name, "scope": "links", "words": words, **more})

    async def edit(self, text, title="Event tonight", name=EVENT, **more):
        return await self.call("op", "edit", {"name": name, "title": title, "text": text, "voice": AMY, "node": HUB, **more})

    def spoken(self):
        return [(number, Path(path + ".ul").read_text().split("\n")[1]) for _, _, number, path in map(str.split, self.sent)]

    def kept(self):
        return len(list((self.root / "message-audio").glob("*")))

    def restarted(self):
        """The service started again on the same data."""
        self.engine.messages = Messages(self.store, self.engine.sounds, MessageSchedules(self.engine), self.engine.words)


class PlayedTests(BlanksCase):
    async def test_it_is_listed_with_its_blanks_and_has_no_audio_of_its_own(self):
        self.assertEqual(self.saved, {"name": EVENT, "title": "Event tonight", "text": WORDING, "voice": AMY, "seconds": None,
                                      "saved": True, "speed": "", "audio": "ok"})
        self.assertEqual(await self.listed(EVENT), self.saved)
        self.assertEqual((list((self.library / "announcements").glob("event*")), self.rendered()), ([], 0))

    async def test_playing_one_says_what_was_filled_in_and_the_message_keeps_its_blanks(self):
        for words, node_id in ((WORDS, HUB), ({"EVENT": "The net", "time": "20:00", "more": "x"}, EVENT_1)):
            status, reply = await self.play(words, node_id)
            self.assertEqual(status, 200, reply)
        self.assertEqual(self.spoken(), [(HUB, SAID), (EVENT_1, "The net is tonight at 20:00. This is N, 0, R, D, G.")])
        self.assertEqual((await self.listed(EVENT))["text"], WORDING)
        self.assertEqual(self.logged()[-2][1:4], ("play sound", "node and links", f"{EVENT} · {FINISHED}"))

    async def test_it_is_refused_with_a_blank_left_empty(self):
        for words, told in ((None, "fill in event and time first"), ([], "fill in event and time first"),
                            ({"event": "Net", "time": " "}, "fill in time first"),
                            ({"event": "{callsign}", "time": "8"}, "what you fill in for event can't have { or } in it")):
            self.assertEqual(await self.play(words), (400, {"error": told}))
        self.assertEqual((self.sent, self.rendered()), ([], 0))

    async def test_the_limit_is_on_the_finished_wording(self):
        self.engine.sounds.max_chars = len(FINISHED)
        self.assertEqual((await self.play())[0], 200)
        status, reply = await self.play({**WORDS, "time": "19:000"})
        self.assertEqual((status, reply["error"]), (400, f"on Hub this comes to {len(FINISHED) + 1} characters, and {len(FINISHED)} is the most"))

    async def test_a_huge_text_or_value_is_refused_on_every_route_and_echoed_nowhere(self):
        many, huge = "{a}" * 250, {"a": "x" * 500_000}
        await self.save(title="Many", text="{a}" * 250, node=HUB)
        name = "announcements/many"
        schedule = self.body(name=name, words=huge)
        speak = {"node": HUB, "voice": AMY, "scope": "links"}
        write = {"name": name, "title": "Many", "voice": AMY, "node": HUB, "text": "{a}" * 100_000}
        replies = [await self.play(huge, name=name), await self.call("op", "speak", {**speak, "text": many, "words": huge}),
                   await self.call("op", "speak", {**speak, "text": write["text"], "words": huge}),
                   await self.call("op", "save", write), await self.call("op", "edit", write),
                   await self.ask("POST", "/api/message-schedules", body=schedule),
                   await self.ask("POST", "/api/message-schedules/preview", body=schedule)]
        for status, reply in replies:
            self.assertEqual((status, reply["error"].endswith("300 is the most"), len(reply["error"]) < 120), (400, True, True), reply["error"][:200])
        self.assertTrue(all(len(row[3]) < 1000 for row in self.logged()))
        self.assertEqual(((await self.listed(name))["text"], self.jobs(), self.sent), (many, [], []))

    async def test_what_was_filled_in_for_one_play_is_not_kept(self):
        await self.play()
        self.assertEqual(self.kept(), 0)

    async def test_speak_fills_in_typed_blanks_the_same_way(self):
        body = {"node": HUB, "text": WORDING, "voice": AMY, "scope": "links"}
        self.assertEqual(await self.call("op", "speak", body), (400, {"error": "fill in event and time first"}))
        status, reply = await self.call("op", "speak", {**body, "text": "{event at 8"})
        self.assertEqual((status, reply["error"].startswith("write a blank as {event}")), (400, True))
        self.assertEqual((await self.call("op", "speak", {**body, "words": WORDS}))[0], 200)
        self.assertEqual((self.spoken(), self.logged()[-1][3]), ([(HUB, SAID)], FINISHED))

    async def test_it_plays_with_no_root_helper_and_after_a_restore_without_audio(self):
        self.helper_fails = True
        self.assertEqual((await self.play())[0], 200)

    async def test_an_outside_node_is_asked_about_before_the_speech_is_made(self):
        async def poll(node_id):
            return {"node": node_id, "online": True, "conns": [{"node": "1981", "direction": "OUT", "state": "ESTABLISHED"}]}

        self.engine._poll_node = poll
        status, reply = await self.play()
        self.assertEqual((status, reply["nodes"], self.rendered()), (409, ["1981"], 0))
        self.assertEqual((await self.play(confirmed=["1981"]))[0], 200)

    async def test_deleting_one_needs_no_file(self):
        self.assertEqual((await self.call("op", "delete", {"name": EVENT}))[0], 200)
        self.assertIsNone(await self.listed(EVENT))


class SavedTests(BlanksCase):
    async def test_a_stray_or_badly_written_brace_is_refused_when_saving(self):
        for text in ("The {event is on.", "The {} is on.", "The event} is on."):
            for status, reply in (await self.call("op", "save", {"title": "New", "text": text, "voice": AMY, "node": HUB}), await self.edit(text)):
                self.assertEqual((status, reply["error"].startswith("write a blank as {event}")), (400, True), text)
        self.assertEqual((await self.listed(EVENT))["text"], WORDING)
        self.assertIsNone(await self.listed("announcements/new"))

    async def test_wording_that_could_never_fit_and_a_voice_that_is_not_there_are_refused(self):
        self.engine.sounds.max_chars = 40
        status, reply = await self.edit("{event} " + "is on " * 8)
        self.assertEqual((status, "this comes to at least 49 characters once it is filled in, and 40 is the most" in reply["error"]), (400, True), reply)
        self.assertEqual((await self.edit("{event}", voice="nobody"))[0], 400)

    async def test_blanks_can_be_added_to_a_message_and_taken_out_again(self):
        self.assertEqual((await self.edit("The net is at {time}.", "Net tonight", NET))[0], 200)
        listed = await self.listed()
        self.assertEqual((listed["audio"], listed["seconds"], (self.library / f"{NET}.ulaw").exists()), ("ok", None, False))
        self.assertEqual((await self.play({}, name=NET))[0], 400)
        self.assertEqual((await self.edit("The net is at nine.", "Net tonight", NET))[0], 200)
        self.assertEqual(((await self.listed())["audio"], self.audio()), ("ok", f"{AMY}\nThe net is at nine."))
        self.assertEqual((await self.play(None, name=NET))[0], 200)
        self.assertEqual(self.sent, [f"rpt playback {HUB} {self.library}/{NET}"])

    async def test_audio_that_cannot_be_removed_is_never_played_or_offered(self):
        self.helper_fails = True
        self.assertEqual((await self.edit("The net is at {time}.", "Net tonight", NET))[0], 200)
        self.assertTrue((self.library / f"{NET}.ulaw").exists())
        self.assertEqual((await self.play({}, name=NET))[0], 400)
        _, info = await self.ask("GET", "/api/schedule", "ada")
        self.assertEqual(info["sounds"], ["rebooted"])

    async def test_a_message_from_before_blanks_could_be_written_goes_on_or_says_why_not(self):
        for name, text in (("stray", "The net {at eight"), ("blank", "The net is at {time}")):
            (self.library / "announcements" / f"{name}.ulaw").write_text(f"{AMY}\n{text}")
            self.store.put(Message(f"announcements/{name}", name, text, AMY))
            self.engine.schedule.add(message(days=[2], sound=f"announcements/{name}"))
        self.restarted()
        await self.run_at("2026-12-16", "19:00")
        self.assertEqual(self.sent, [f"rpt playback {HUB} {self.library}/announcements/stray"])
        results = {item["name"]: (item["last_result"], item["problem"]) for item in await self.coming()}
        self.assertEqual(results, {"announcements/stray": ("played announcements/stray", ""),
                                   "announcements/blank": ("failed: fill in time first", "fill in time first")})
        self.assertEqual(list(self.engine.schedule.flags.unseen("op", [HUB], ("message",))), [HUB])
        # Either can be given another title as it is.
        self.assertEqual((await self.edit("The net {at eight", "Stray", "announcements/stray"))[0], 200)
        self.assertEqual((await self.edit("The net is at {time}", "Blank", "announcements/blank"))[0], 200)


class ScheduledTests(BlanksCase):
    async def test_each_schedule_keeps_its_own_words(self):
        first = await self.schedule(times=["19:00"], words={**WORDS, "other": "x"})
        second = await self.schedule(times=["20:00"], words={"event": "License testing", "time": " 17:30 "})
        self.assertEqual([item["text"] for item in await self.coming()], [FINISHED, "License testing is tonight at 17:30. This is N0HUB."])
        self.assertEqual((first["problem"], second["text"]), ("", "License testing is tonight at 17:30. This is N0HUB."))
        self.assertEqual([job.words for job in self.jobs()], [WORDS, {"event": "License testing", "time": "17:30"}])
        for clock in ("19:00", "20:00"):
            await self.run_at("2026-12-16", clock)
        self.assertEqual(self.spoken(), [(HUB, SAID), (HUB, "License testing is tonight at 17:30. This is N, 0, H, U, B.")])
        self.assertIn(("op", "schedule message", EVENT, f"Wed at 19:00 · {FINISHED}", "done"), self.logged())

    async def test_one_with_a_blank_left_empty_is_not_scheduled(self):
        for words, told in ((None, "fill in event and time first"), ({"event": "Net"}, "fill in time first"),
                            ({**WORDS, "event": "x" * 300}, "is the most")):
            for path in ("", "/preview"):
                status, reply = await self.ask("POST", f"/api/message-schedules{path}", body=self.body(words=words))
                self.assertEqual((status, told in reply["error"]), (400, True), reply)
        self.assertEqual(self.jobs(), [])

    async def test_schedule_advanced_neither_offers_nor_takes_one(self):
        _, info = await self.ask("GET", "/api/schedule", "ada")
        self.assertEqual(info["sounds"], ["rebooted", NET])
        form = {"node": HUB, "action": "play", "sound": EVENT, "scope": "links", "at": "19:00", "days": [2], "words": WORDS}
        self.assertEqual((await self.ask("POST", "/api/schedule", "ada", form))[0], 400)
        other = self.engine.schedule.add(message(days=[2]))
        self.assertEqual((await self.ask("PUT", f"/api/schedule/{other.id}", "ada", form))[0], 400)
        self.assertEqual([job.sound for job in self.jobs()], [NET])

    async def test_schedule_advanced_shows_its_words_runs_it_and_cannot_edit_them_away(self):
        made = await self.schedule()
        _, info = await self.ask("GET", "/api/schedule", "ada")
        job, = info["jobs"]
        self.assertEqual((job["words"], job["when"]), (WORDS, "Wed at 19:00"))
        status, reply = await self.ask("PUT", f"/api/schedule/{made['id']}", "ada", {
            "node": HUB, "action": "play", "sound": NET, "scope": "links", "at": "19:00", "days": [2]})
        self.assertEqual((status, "schedule the message again in Announce" in reply["error"]), (400, True))
        self.assertEqual((await self.ask("POST", f"/api/schedule/{made['id']}/run", "ada", {}))[1]["result"], f"played {EVENT}")
        self.assertEqual(self.spoken(), [(HUB, SAID)])

    async def test_one_without_its_words_is_not_resumed_or_run_by_any_route(self):
        job = self.engine.schedule.add(message(days=[2], sound=EVENT, enabled=False))
        for path, user in ((f"/api/schedule/{job.id}", "ada"), (f"/api/message-schedules/{job.id}", "op")):
            self.assertEqual(await self.ask("POST", path, user, {"enabled": True}), (400, {"error": "fill in event and time first"}))
            self.assertEqual((await self.ask("POST", path, user, {"enabled": False}))[0], 200)
        _, reply = await self.ask("POST", f"/api/schedule/{job.id}/run", "ada", {})
        self.assertEqual((reply["result"], self.sent), ("failed: fill in event and time first", []))

    async def test_words_changed_while_it_waits_stop_that_play(self):
        await self.schedule()
        job, = self.jobs()

        async def changed(_node):
            self.engine.schedule.update(message(**{**{key: getattr(job, key) for key in ("node", "sound", "owner", "id", "days")},
                                                   "words": {**WORDS, "time": "20:00"}}))

        self.engine.wait_until_clear = changed
        self.assertEqual(await self.engine.run_scheduled(job), "skipped: it was edited while it waited to play")
        self.assertEqual(self.sent, [])

    async def test_its_speech_is_kept_until_nothing_scheduled_says_it(self):
        await self.schedule()
        for _ in range(2):
            await self.run_at("2026-12-16", "19:00")
            self.restarted()
        self.assertEqual((self.kept(), self.rendered(), len(self.sent)), (1, 1, 2))
        await self.schedule(times=["20:00"], days=[], date="2026-12-17", words={**WORDS, "time": "20:00"})
        await self.run_at("2026-12-17", "20:00")
        self.assertEqual(self.kept(), 2)
        self.now = datetime(2026, 12, 18, 12, 0, tzinfo=DENVER).timestamp()
        await self.schedule(times=["21:00"])  # the second is over by now
        self.assertEqual(self.kept(), 1)

    async def test_a_monthly_one_keeps_its_words_too(self):
        made = await self.schedule(days=[], monthly={"weeks": ["3"], "weekday": 2, "before": 1}, times=["12:00", "18:00"])
        self.assertEqual((made["when"], made["text"], made["next_run_label"]),
                         ("3rd Wednesday, 1 day before, at 12:00 and 18:00", FINISHED, "Tue Jan 19, 12:00 MST"))
        _, info = await self.ask("GET", "/api/schedule", "ada")
        self.assertEqual((info["jobs"][0]["words"], info["jobs"][0]["when"]), (WORDS, made["when"]))
        for day in ("2027-01-19", "2027-01-20"):
            await self.run_at(day, "18:00")
        self.assertEqual(self.spoken(), [(HUB, SAID)])

    async def test_a_message_without_blanks_takes_no_words(self):
        made = await self.schedule(name=NET)
        self.assertEqual((made["text"], self.jobs()[0].words), ("The net is at eight.", {}))


class EditedTests(BlanksCase):
    async def test_the_schedules_words_go_into_the_new_wording(self):
        await self.schedule()
        status, info = await self.edit("At {time}: {event}.")
        self.assertEqual((status, [item["words"] for item in info["scheduled"][EVENT]]), (200, [WORDS]))
        self.assertEqual((await self.coming())[0]["text"], "At 19:00: Club meeting.")
        await self.run_at("2026-12-16", "19:00")
        self.assertEqual(self.spoken(), [(HUB, "At 19:00: Club meeting.")])

    async def test_an_edit_that_adds_a_blank_is_refused_while_a_schedule_has_no_word_for_it(self):
        made = await self.schedule()
        text = "{event} is at {place} at {time}."
        told = ("it is scheduled with nothing filled in for {place} (Hub: Wed at 19:00): remove that from the schedule first, or leave {place} out")
        self.assertEqual(await self.edit(text), (400, {"error": told}))
        # Saving over it from the text box is the same edit.
        status, reply = await self.call("op", "save", {"name": EVENT, "title": "Event tonight", "text": text, "voice": AMY, "node": HUB})
        self.assertEqual((status, reply["error"]), (400, told))
        self.assertEqual((await self.listed(EVENT))["text"], WORDING)
        await self.ask("DELETE", f"/api/message-schedules/{made['id']}")
        self.assertEqual((await self.edit(text))[0], 200)

    async def test_a_message_that_had_no_blanks_gets_none_while_it_is_scheduled(self):
        self.engine.schedule.add(message(node=REPEATER, days=[1], owner="ada", enabled=False))  # an admin's, and paused
        status, reply = await self.edit("The net is at {time}.", "Net tonight", NET)
        self.assertEqual((status, "{time} (Ridge Hill: Tue at 19:00 (paused))" in reply["error"]), (400, True), reply)
        self.assertEqual(((await self.listed())["text"], self.audio()), ("The net is at eight.", f"{AMY}\nThe net is at eight."))

    async def test_one_whose_schedules_are_over_gets_what_blanks_anyone_likes(self):
        await self.schedule(days=[], date="2026-12-16")
        self.now = datetime(2026, 12, 17, 12, 0, tzinfo=DENVER).timestamp()
        self.assertEqual((await self.edit("{event} at {place}."))[0], 200)


class AlertTests(BlanksCase):
    """A scheduled link's alert can't ask for anything."""

    @staticmethod
    def nodes():
        nodes = BlanksCase.nodes()
        for each in nodes:
            each.host = "127.0.0.1"
        return nodes

    async def test_one_has_no_length_there_so_it_cannot_be_picked_and_says_why_it_does_not_play(self):
        offer = await self.engine.link_alerts.offer(HUB)
        self.assertEqual((offer.sounds[EVENT], offer.sounds[NET]), (None, 0.0))
        with self.assertRaises(Broken) as raised:
            await self.engine.link_alerts.prepare(Alert(("start", 1, "before"), HUB, "links", "op", Say(SOUND, sound=EVENT), ""))
        self.assertEqual(str(raised.exception), "fill in event and time first")


class RestartTests(BlanksCase):
    on_air = {HUB: OnAir("Hub Club", "N0HUB"), EVENT_1: OnAir("Event Club")}

    async def test_the_dashboard_starts_with_a_message_one_hub_cannot_say(self):
        await self.save(title="Station ID", text="This is {callsign}.", node=HUB)
        await self.schedule()
        engine = Engine(self.engine.settings, self.auth, self.engine.directory, None, self.log, self.engine.schedule, messages=self.store)
        self.assertEqual(len(engine.messages.listing()), 4)


class NoRolesTests(MessageScheduleCase):
    """A site with no ``role`` keys: braces are ordinary text, and what is sent has no word of this."""

    on_air = BlanksCase.on_air

    @staticmethod
    def nodes():
        return [node(HUB), node(EVENT_1)]

    async def test_braces_are_spoken_saved_and_scheduled_as_typed(self):
        for name, text in (("event", WORDING), ("odd", "{event at} 8 {}")):
            status, reply = await self.call("ada", "save", {"name": name, "text": text, "voice": AMY})
            self.assertEqual((status, reply["saved"]), (200, {"name": f"announcements/{name}", "seconds": 0.0, "saved": True}))
            self.assertEqual(self.audio(f"announcements/{name}"), f"{AMY}\n{text}")
            self.assertEqual((await self.call("op", "speak", {"node": HUB, "text": text, "voice": AMY, "words": WORDS}))[0], 200)
            self.assertEqual(Path(self.sent[-1].split()[3] + ".ul").read_text(), f"{AMY}\n{text}")
        self.assertEqual((await self.call("op", "play", {"node": HUB, "name": "announcements/event"}))[0], 200)
        self.assertEqual((self.sent[-1], self.logged()[-1][3]), (f"rpt localplay {HUB} {self.library}/announcements/event", "announcements/event"))
        status, reply = await self.ask("POST", "/api/schedule", "op", {
            "node": HUB, "action": "play", "sound": "announcements/event", "at": "19:00", "days": [2], "words": WORDS})
        self.assertEqual((status, {"words", "when"} & set(reply["job"])), (200, set()))
        _, info = await self.ask("GET", "/api/schedule", "op")
        self.assertEqual(info["sounds"], ["rebooted", "announcements/event", NET, "announcements/odd"])
        self.assertEqual((await self.ask("POST", f"/api/schedule/{reply['job']['id']}/run", "op", {}))[1]["result"], "played announcements/event")


if __name__ == "__main__":
    unittest.main()
