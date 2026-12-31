"""Saved messages (fork feature, #192): what Announce keeps of a message, and who may change it."""

import asyncio
import contextlib
import os
import sqlite3
import stat
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from aiohttp import FormData, web
from aiohttp.test_utils import AioHTTPTestCase

from asl_rm import backup, messages_api, sounds
from asl_rm.actions import ActionLog
from asl_rm.admin import AdminError
from asl_rm.astdb import NodeDirectory
from asl_rm.auth import AuthStore
from asl_rm.config import NodeConfig, NodeInfo, Settings
from asl_rm.messages import Message, MessageStore, short_name
from asl_rm.monitor import Engine
from asl_rm.schedule import ScheduleStore
from asl_rm.server import guard, schedule_add, sounds_delete, sounds_get, sounds_play, sounds_save, sounds_speak, sounds_upload

HUB, EVENT_1 = "1993", "1994"
AMY, RYAN = "en_US-amy-low", "en_US-ryan-low"
NET = "announcements/net-tonight"
# The "audio" is the voice and the text themselves, so a test can read what a file says.
ASL_TTS = """#!/bin/sh
echo run >> "$RENDERS"
[ -n "$TTS_FAILS" ] && { echo "no such model" >&2; exit 1; }
while [ "$1" ]; do [ "$1" = -f ] && out=$2; [ "$1" = -v ] && model=$2; [ "$1" = -l ] && pace=" at $2"; shift; done
{ echo "$(basename "$model" .onnx)$pace"; cat; } > "$out.ul"
"""
SOX = """#!/bin/sh
prev=
for arg; do
  [ "$prev" = ul ] && out=$arg
  case "$arg" in *.wav|*.mp3) in=$arg;; esac
  prev=$arg
done
cp "$in" "$out"
"""


def node(number, role="", label=""):
    return NodeConfig(node=number, host="demo", port=0, user="demo", password="", label=label, network=NodeInfo(role=role))


class AnnounceCase(AioHTTPTestCase):
    """The sound routes on a real (not demo) engine, with stand-ins for asl-tts, sox, the root helper and Asterisk."""

    on_air = {}  # what nodes.ini says of each node's club name, callsign and template

    @staticmethod
    def nodes():
        return [node(HUB, "hub", "Hub"), node(EVENT_1, "hub", "Event 1")]

    def more_stores(self):
        """The other stores the engine gets."""
        return {}

    async def get_application(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = data = Path(tmp.name)
        self.library = data / "sounds"
        (self.library / "announcements").mkdir(parents=True)
        (self.library / "rebooted.ulaw").write_bytes(b"\0" * 8000)
        (data / "voices").mkdir()
        for voice in (AMY, RYAN):
            (data / "voices" / f"{voice}.onnx").write_bytes(b"")
            (data / "voices" / f"{voice}.onnx.json").write_text("{}")
        self.renders = data / "renders"
        for patch in (mock.patch.object(sounds, "TEMP_DIR", data / "tts"),
                      mock.patch.dict(os.environ, {"RUNTIME_DIRECTORY": "", "RENDERS": str(self.renders), "TTS_FAILS": ""})):
            patch.start()
            self.addCleanup(patch.stop)
        settings = Settings(demo=False, data_dir=data, sounds_dir=self.library, voices_dir=data / "voices",
                            asl_tts=self.script("asl-tts", ASL_TTS), sox=self.script("sox", SOX), sounds_uploads=True)
        self.script("asl-tts-voice", "")
        settings.nodes = self.nodes()
        settings.on_air = dict(self.on_air)
        self.auth = AuthStore(data / "asl-rm.db")
        self.tokens = {}
        for name, role, limit in (("ada", "admin", None), ("op", "operator", None), ("eve", "operator", [EVENT_1]),
                                  ("vi", "viewer", None)):
            self.auth.create_user(name, "long-password", role, limit)
            self.tokens[name] = self.auth.create_session(self.auth.get_user(name))
        self.log = ActionLog(data / "actions.db")
        self.store = MessageStore(data / "messages.db")
        self.engine = Engine(settings, self.auth, NodeDirectory(data / "astdb.txt", data / "asdb.txt", "", 15), None, self.log,
                             ScheduleStore(data / "schedule.db"), messages=self.store, **self.more_stores())
        self.helper_fails = False
        self.engine.sounds.helper = self.helper
        self.engine.sounds.check_folder = None
        self.answers = True
        self.sent = []

        async def check():
            return self.answers

        async def run_command(command, local):
            self.sent.append(command)
            return "OK"

        async def poll(node_id):  # nothing is linked, so no outside node would hear a sound
            return {"node": node_id, "online": True, "conns": []}

        self.engine._poll_node = poll
        self.engine.admin.check = check
        self.engine.run_command = run_command
        app = web.Application(middlewares=[guard])
        app["engine"] = self.engine
        app.router.add_get("/api/sounds", sounds_get)
        for action, handler in (("save", sounds_save), ("upload", sounds_upload), ("delete", sounds_delete), ("play", sounds_play),
                                ("speak", sounds_speak)):
            app.router.add_post(f"/api/sounds/{action}", handler)
        app.router.add_post("/api/schedule", schedule_add)
        messages_api.add_routes(app)
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        await self.engine.close()
        self.auth.close()

    def script(self, name, body):
        path = self.root / name
        path.write_text(body)
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
        return str(path)

    async def helper(self, args, data):
        """What deploy/asl-rm-admin does with sound-save and sound-delete."""
        action, name = args
        target = self.library / "announcements" / f"{name}.ulaw"
        if self.helper_fails:
            raise AdminError("sudo: a password is required")
        if action == "sound-save":
            target.write_bytes(data)
        elif target.is_file():
            target.unlink()
        else:
            raise AdminError("no such announcement")
        return "ok"

    async def call(self, user, action="", body=None, data=None):
        headers = {"Cookie": f"asl-rm={self.tokens[user]}"} if user else {}
        path = f"/api/sounds/{action}" if action else "/api/sounds"
        response = await self.client.request("POST" if action else "GET", path, json=body, data=data, headers=headers)
        return response.status, await response.json()

    async def upload(self, user, filename="net.mp3", audio=b"a recording", **fields):
        form = FormData()
        for key, value in fields.items():
            form.add_field(key, value)
        form.add_field("file", audio, filename=filename, content_type="audio/mpeg")
        return await self.call(user, "upload", data=form)

    async def save(self, user="op", title="Net tonight", text="The net is at eight.", voice=AMY, **more):
        status, reply = await self.call(user, "save", {"title": title, "text": text, "voice": voice, **more})
        self.assertEqual(status, 200, reply)
        return reply["saved"]

    async def listed(self, name=NET):
        _, reply = await self.call("ada")
        return next((item for item in reply["messages"] if item["name"] == name), None)

    def audio(self, name=NET):
        return (self.library / f"{name}.ulaw").read_text()

    def rendered(self):
        return len(self.renders.read_text().splitlines()) if self.renders.exists() else 0

    def logged(self):
        return [(row["user"], row["action"], row["target"], row["detail"], row["result"]) for row in reversed(self.log.recent())]


class SavedMessageTests(AnnounceCase):
    async def test_a_typed_message_keeps_its_title_wording_voice_and_audio(self):
        saved = await self.save()
        self.assertEqual(saved, {"name": NET, "title": "Net tonight", "text": "The net is at eight.", "voice": AMY,
                                 "seconds": 0.0, "saved": True, "speed": "", "audio": "ok"})
        self.assertEqual(self.audio(), f"{AMY}\nThe net is at eight.")
        self.assertEqual(await self.listed(), saved)

    async def test_playing_one_uses_the_kept_audio_and_renders_nothing(self):
        await self.save()
        status, reply = await self.call("op", "play", {"node": HUB, "name": NET, "scope": "links"})
        self.assertEqual((status, reply["waiting"]), (200, False))
        self.assertEqual(self.sent, [f"rpt playback {HUB} {self.library}/{NET}"])
        self.assertEqual(self.rendered(), 1)

    async def test_playing_is_still_limited_to_the_nodes_the_account_may_control(self):
        await self.save("eve")
        status, _ = await self.call("eve", "play", {"node": HUB, "name": NET, "scope": "links"})
        self.assertEqual((status, self.sent), (403, []))
        status, _ = await self.call("eve", "play", {"node": EVENT_1, "name": NET, "scope": "links"})
        self.assertEqual((status, len(self.sent)), (200, 1))

    async def test_new_wording_or_a_new_voice_is_rendered_again_under_the_same_name(self):
        await self.save()
        status, _ = await self.call("eve", "edit", {"name": NET, "title": "Net", "text": "The net is at  nine.", "voice": AMY})
        self.assertEqual(status, 200)
        self.assertEqual(self.audio(), f"{AMY}\nThe net is at nine.")
        listed = await self.listed()
        self.assertEqual((listed["title"], listed["text"], listed["audio"]), ("Net", "The net is at nine.", "ok"))
        await self.call("op", "edit", {"name": NET, "title": "Net", "text": "The net is at nine.", "voice": RYAN})
        self.assertEqual((self.audio(), (await self.listed())["voice"]), (f"{RYAN}\nThe net is at nine.", RYAN))

    async def test_a_message_keeps_its_speed_and_a_new_one_makes_the_audio_again(self):
        await self.save(speed="slower")
        self.assertEqual(((await self.listed())["speed"], self.audio()), ("slower", f"{AMY} at 1.25\nThe net is at eight."))
        same = {"name": NET, "title": "Net tonight", "text": "The net is at eight.", "voice": AMY}
        await self.call("op", "edit", {**same, "speed": "slower"})
        self.assertEqual(self.rendered(), 1)
        await self.call("op", "edit", {**same, "speed": ""})
        self.assertEqual(((await self.listed())["speed"], self.audio()), ("", f"{AMY}\nThe net is at eight."))
        self.assertIn("speed normal", self.logged()[-1])
        self.assertEqual((await self.call("op", "edit", {**same, "speed": "warp"}))[0], 400)
        self.assertEqual((await self.call("op", "save", {"title": "Asks", "text": "{event}", "voice": AMY, "speed": "warp"}))[0], 400)
        await self.upload("op", title="Net tonight", name="net-tonight")
        self.assertEqual((await self.listed())["speed"], "")

    async def test_a_new_title_alone_needs_no_rendering_and_no_root_helper(self):
        await self.save(text="The net is at eight o'clock.")
        self.helper_fails, self.engine.sounds.max_chars = True, 10
        status, reply = await self.call("op", "edit", {"name": NET, "title": "Club net", "text": "The net is at eight o'clock.", "voice": AMY})
        self.assertEqual(status, 200, reply)
        self.assertEqual(((await self.listed())["title"], self.rendered()), ("Club net", 1))

    async def test_a_failed_rendering_or_helper_leaves_the_old_wording_and_audio(self):
        before = await self.save()
        body = {"name": NET, "title": "Other", "text": "Something else.", "voice": RYAN}
        with mock.patch.dict(os.environ, {"TTS_FAILS": "yes"}):
            status, reply = await self.call("op", "edit", body)
            self.assertEqual((status, reply["error"]), (400, "asl-tts: no such model"))
        self.helper_fails = True
        for action, sent in (("edit", body), ("save", body), ("delete", {"name": NET})):
            status, reply = await self.call("op", action, sent)
            self.assertEqual((status, reply["error"]), (400, "sudo: a password is required"), action)
        self.assertEqual((await self.upload("op", name="net-tonight"))[0], 400)
        self.assertEqual(await self.listed(), before)
        self.assertEqual(self.audio(), f"{AMY}\nThe net is at eight.")

    async def test_two_edits_at_once_never_mix_one_wording_with_the_others_audio(self):
        await self.save()
        wrote = asyncio.Event()

        async def slow_first(args, data):
            reply = await self.helper(args, data)
            if not wrote.is_set():  # the first edit's audio is in place, and its helper takes its time to say so
                wrote.set()
                await asyncio.sleep(0.3)
            return reply

        self.engine.sounds.helper = slow_first
        first = asyncio.create_task(self.call("op", "edit", {"name": NET, "title": "Net", "text": "At six.", "voice": AMY}))
        await wrote.wait()
        status, _ = await self.call("eve", "edit", {"name": NET, "title": "Net", "text": "At seven.", "voice": AMY})
        self.assertEqual(((await first)[0], status), (200, 200))
        self.assertEqual(((await self.listed())["text"], self.audio()), ("At seven.", f"{AMY}\nAt seven."))

    async def test_uploads_and_older_sounds_are_listed_without_wording_and_can_be_played_and_deleted(self):
        (self.library / "announcements" / "old-id.ulaw").write_bytes(b"\0" * 16000)
        status, reply = await self.upload("op", title="Club song")
        self.assertEqual((status, reply["saved"]["name"]), (200, "announcements/club-song"))
        _, reply = await self.call("op")
        self.assertEqual([(item["title"], item["text"], item["saved"]) for item in reply["messages"]],
                         [("Club song", "", True), ("old-id", "", True), ("rebooted", "", False)])
        for name in ("announcements/club-song", "announcements/old-id"):
            self.assertEqual((await self.call("op", "play", {"node": HUB, "name": name}))[0], 200)
            status, reply = await self.call("op", "delete", {"name": name})
            self.assertEqual(status, 200)
            self.assertNotIn(name, [item["name"] for item in reply["messages"]])
        self.assertEqual(self.store.messages(), [])

    async def test_a_recording_gets_a_title_and_speech_in_its_place_only_when_given_wording(self):
        (self.library / "announcements" / "old-id.ulaw").write_text("a recording")
        old = "announcements/old-id"
        await self.call("op", "edit", {"name": old, "title": "Station ID", "text": " ", "voice": AMY})
        listed = await self.listed(old)
        self.assertEqual((listed["title"], listed["text"], self.audio(old)), ("Station ID", "", "a recording"))
        await self.call("op", "edit", {"name": old, "title": "Station ID", "text": "This is the club.", "voice": AMY})
        self.assertEqual((await self.listed(old))["text"], "This is the club.")
        self.assertEqual(self.audio(old), f"{AMY}\nThis is the club.")
        # Typed wording can't be emptied: that would leave speech nobody can read.
        status, _ = await self.call("op", "edit", {"name": old, "title": "Station ID", "text": "", "voice": AMY})
        self.assertEqual(((status, (await self.listed(old))["text"])), (400, "This is the club."))

    async def test_a_recording_uploaded_over_a_typed_message_takes_its_wording_away(self):
        await self.save()
        await self.upload("op", name="net-tonight")
        listed = await self.listed()
        self.assertEqual((listed["title"], listed["text"], listed["voice"], listed["audio"]), ("Net tonight", "", "", "ok"))

    async def test_a_page_loaded_before_messages_still_saves_by_name(self):
        status, reply = await self.call("ada", "save", {"name": "net-tonight", "text": "At eight.", "voice": AMY})
        self.assertEqual((status, reply["saved"]["title"], reply["saved"]["text"]), (200, "net-tonight", "At eight."))
        self.assertEqual((await self.call("ada", "save", {"name": "../evil", "text": "x", "voice": AMY}))[0], 400)

    async def test_a_new_message_never_takes_the_place_of_another_with_its_title(self):
        (self.library / "announcements" / "net-tonight.gsm").write_bytes(b"\0" * 1650)
        self.assertEqual((await self.save())["name"], "announcements/net-tonight-2")
        self.assertEqual((await self.save())["name"], "announcements/net-tonight-3")
        status, _ = await self.call("op", "save", {"title": " ", "text": "Hello", "voice": AMY})
        self.assertEqual(status, 400)
        status, _ = await self.call("op", "save", {"title": "x" * 61, "text": "Hello", "voice": AMY})
        self.assertEqual(status, 400)

    async def test_wording_whose_audio_is_gone_or_was_changed_is_told_and_made_again(self):
        await self.save()
        path = self.library / f"{NET}.ulaw"
        same = {"name": NET, "title": "Net tonight", "text": "The net is at eight.", "voice": AMY}
        path.write_text("something else")
        self.assertEqual((await self.listed())["audio"], "changed")
        await self.call("op", "edit", same)
        self.assertEqual(((await self.listed())["audio"], self.audio()), ("ok", f"{AMY}\nThe net is at eight."))
        path.write_text("something else")
        self.engine.sounds.asl_tts = "/nowhere/asl-tts"  # without speech the title can still be changed
        status, reply = await self.call("op", "edit", {**same, "title": "Net"})
        listed = await self.listed()
        self.assertEqual((status, listed["title"], listed["audio"]), (200, "Net", "changed"), reply)
        self.engine.sounds.asl_tts = str(self.root / "asl-tts")
        path.unlink()  # as after a settings restore on a new machine: it brings the wording, not the audio
        self.assertEqual((await self.listed())["audio"], "missing")
        await self.call("op", "edit", same)
        self.assertEqual((await self.listed())["audio"], "ok")
        path.unlink()
        self.assertEqual((await self.call("op", "delete", {"name": NET}))[0], 200)
        self.assertIsNone(await self.listed())

    async def test_a_file_in_another_format_is_not_left_to_play_in_place_of_new_wording(self):
        (self.library / "announcements" / "jingle.wav").write_bytes(b"RIFF")
        status, reply = await self.call("op", "edit", {"name": "announcements/jingle", "title": "Jingle", "text": "Hello", "voice": AMY})
        self.assertEqual(status, 400)
        self.assertIn(".wav", reply["error"])
        self.assertFalse((self.library / "announcements" / "jingle.ulaw").exists())

    async def test_only_a_saved_message_that_is_there_can_be_edited(self):
        for name in ("announcements/none", "rebooted", "../etc/passwd"):
            status, _ = await self.call("op", "edit", {"name": name, "title": "x", "text": "Hello", "voice": AMY})
            self.assertEqual(status, 404, name)

    async def test_a_sound_an_admin_scheduled_plays_the_new_wording_once_its_message_is_edited(self):
        await self.save("ada")
        headers = {"Cookie": f"asl-rm={self.tokens['ada']}"}
        response = await self.client.post("/api/schedule", headers=headers, json={
            "node": HUB, "action": "play", "sound": NET, "scope": "links", "at": "20:00", "days": [1]})
        self.assertEqual(response.status, 200)
        await self.call("op", "edit", {"name": NET, "title": "A whole new title", "text": "At nine.", "voice": AMY})
        job, = self.engine.schedule.jobs()
        self.engine.wait_until_clear = mock.AsyncMock()
        self.assertEqual(await self.engine.run_scheduled(job), f"played {NET}")
        self.assertEqual(self.sent, [f"rpt playback {HUB} {self.library}/{NET}"])
        self.assertEqual(self.audio(), f"{AMY}\nAt nine.")


class WhoMayChangeMessagesTests(AnnounceCase):
    def writes(self):
        return (("save", {"title": "Mine", "text": "Hello", "voice": AMY}),
                ("edit", {"name": NET, "title": "Mine", "text": "Hello", "voice": AMY}), ("delete", {"name": NET}))

    async def test_an_operator_manages_anyones_message_and_all_of_it_is_logged(self):
        await self.save("ada")
        await self.call("eve", "edit", {"name": NET, "title": "Net", "text": "At nine.", "voice": RYAN})
        await self.upload("eve", title="Club song", filename="song.mp3")
        await self.call("eve", "delete", {"name": NET})
        self.assertEqual(self.logged(), [
            ("ada", "save sound", NET, "The net is at eight.", "done"),
            ("eve", "edit sound", NET, f'was "Net tonight", now "Net" · voice {RYAN} · At nine.', "done"),
            ("eve", "upload sound", "announcements/club-song", "song.mp3", "done"),
            ("eve", "delete sound", NET, "", "done")])

    async def test_a_viewer_and_someone_not_logged_in_change_and_read_nothing(self):
        before = await self.save("ada")
        for user in ("vi", None):
            for action, body in self.writes():
                status, reply = await self.call(user, action, body)
                self.assertEqual((status, reply), (403, {"error": "operator required"}), (user, action))
            self.assertEqual((await self.upload(user, title="Mine"))[0], 403)
            self.assertEqual(await self.call(user), (401, {"error": "operator required"}))
        self.assertEqual(await self.listed(), before)
        self.assertEqual([row[:2] + row[4:] for row in self.logged()[1:]],
                         [("vi", f"{action} sound", "refused") for action in ("save", "edit", "delete", "upload")])

    async def test_a_site_that_offers_no_saving_refuses_it_too(self):
        await self.save("ada")
        self.engine.settings.sounds_uploads = False
        self.engine.admin.enabled = False
        for user in ("op", "ada"):
            _, info = await self.call(user)
            self.assertEqual((info["helper"], info["can_save"], info["can_upload"]), (False, False, False))
            self.assertEqual(info["messages"][0]["text"], "The net is at eight.")
            for action, body in self.writes():
                status, reply = await self.call(user, action, body)
                self.assertEqual(status, 403, (user, action))
                self.assertIn("[sounds] uploads", reply["error"])
            self.assertEqual((await self.upload(user, title="Mine"))[0], 403)
        self.engine.admin.enabled = True  # the admin tools bring the root helper's sound actions with it
        self.assertEqual((await self.call("op", *self.writes()[0]))[0], 200)


class NoRolesTests(AnnounceCase):
    """A site with no ``role`` keys: admins save by name, and nothing is kept but the audio."""

    @staticmethod
    def nodes():
        return [node(HUB), node(EVENT_1)]

    async def test_answers_are_as_before_and_no_wording_is_kept(self):
        entry = {"name": NET, "seconds": 0.0, "saved": True}
        status, reply = await self.call("ada", "save", {"name": "net-tonight", "title": "Net", "text": "At eight.", "voice": AMY})
        self.assertEqual((status, reply), (200, {"saved": entry, "library": [{"name": "rebooted", "seconds": 1.0, "saved": False}, entry]}))
        status, reply = await self.upload("ada", name="song", title="Club song")
        self.assertEqual((status, set(reply)), (200, {"saved", "library"}))
        self.assertEqual(reply["saved"], {"name": "announcements/song", "seconds": 0.0, "saved": True})
        _, info = await self.call("op")
        self.assertEqual(set(info), {"tts", "voices", "library", "max_chars", "can_save", "can_upload", "max_upload_mb"})
        self.assertEqual((info["can_save"], info["can_upload"]), (False, False))
        self.assertEqual(await self.call("ada", "delete", {"name": NET}), (200, {"library": [
            {"name": "rebooted", "seconds": 1.0, "saved": False}, {"name": "announcements/song", "seconds": 0.0, "saved": True}]}))
        self.assertEqual(self.store.messages(), [])

    async def test_operators_still_save_nothing_and_there_is_nothing_to_edit(self):
        for action, body in (("save", {"name": "net", "text": "Hello", "voice": AMY}), ("delete", {"name": "rebooted"})):
            self.assertEqual(await self.call("op", action, body), (403, {"error": "admin required"}))
        self.assertEqual(await self.upload("op", name="net"), (403, {"error": "admin required"}))
        self.assertEqual((await self.call("ada", "edit", {"name": NET, "title": "x"}))[0], 404)


class MessageStoreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = MessageStore(self.root / "messages.db")
        self.addCleanup(self.store.close)

    def test_a_message_keeps_its_id_through_edits_and_hands_it_to_no_other(self):
        first = self.store.put(Message(NET, "Net", "At eight.", AMY, "abc"))
        self.assertEqual(self.store.put(Message(NET, "Net", "At nine.", AMY, "def")).id, first.id)
        self.store.delete(NET)
        self.assertNotEqual(self.store.put(Message(NET, "Net")).id, first.id)

    def test_a_file_from_before_speeds_opens_at_the_voices_own(self):
        path = self.store.path.with_name("older.db")
        with contextlib.closing(sqlite3.connect(path)) as older, older:
            older.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, title TEXT NOT NULL,"
                          " text TEXT NOT NULL DEFAULT '', voice TEXT NOT NULL DEFAULT '', digest TEXT NOT NULL DEFAULT '', updated REAL NOT NULL)")
            older.execute("INSERT INTO messages (name, title, text, voice, updated) VALUES (?, 'Net', 'Hello', ?, 0)", (NET, AMY))
        for _ in range(2):  # adding the column again must do no harm
            store = MessageStore(path)
            self.assertEqual((store.get(NET).text, store.get(NET).speed), ("Hello", ""))
            store.close()

    def test_a_settings_backup_brings_the_messages_back(self):
        kept = self.store.put(Message(NET, "Net", "At eight.", AMY, "abc"))
        blob = backup.create(self.root, {"messages.db": self.store}, "0", "host", now=datetime(2026, 1, 1).timestamp())
        self.store.delete(NET)
        with backup.read(blob, {"messages.db": MessageStore.tables}) as archive:
            self.assertEqual((archive.summary()["messages"], archive.groups()), (1, ["accounts"]))
            self.store.restore_from(archive.data["messages.db"])
        self.assertEqual(self.store.messages(), [kept])

    def test_a_name_is_made_from_the_title(self):
        for title, name in (("Net tonight", "net-tonight"), ("Café: net at 8!", "cafe-net-at-8"), ("日本", "message"),
                            ("a" * 39 + " b", "a" * 39), ("--", "message")):
            self.assertEqual(short_name(title), name)


if __name__ == "__main__":
    unittest.main()
