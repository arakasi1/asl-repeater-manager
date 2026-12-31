"""New wording for a message that is scheduled on a repeater behind an AMI gate (#374), and Admin's schedule for such a
repeater: over HTTP, with ``FakeGate`` in front of it."""

import asyncio
import unittest
from dataclasses import replace
from unittest import mock

from test_gate_alerts import NOT_PERMITTED, FakeGate
from test_messages import AMY, HUB, NET
from test_repeater_announce import CANYON, MESA, RIDGE
from test_schedule_gate import UNCHECKED, GateMessageCase

from asl_rm import gate_messages
from asl_rm.config import NodeInfo
from asl_rm.wording import OnAir

TOO_LONG = "{}'s gate takes 25 characters at most, and this comes to 30 as it is spoken"
LONGER = "The net is at eight tomorrow.."  # 30, where the dashboard takes many more
RECORDED = "this one has no wording, and Ridge Hill can only speak: it can't play the dashboard's recordings"
WHY = "Ridge Hill isn't on the dashboard's own Asterisk, so a scheduled sound can't play there"


class EditCase(GateMessageCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.gate.max_chars = 25

    async def new_wording(self, text=LONGER, user="ada", title="Net tonight", **fields):
        """What an edit of Net tonight answers."""
        status, reply = await self.call(user, "edit", {"name": NET, "title": title, "text": text, "voice": AMY, "node": HUB, **fields})
        self.assertEqual(status, 200, reply)
        return reply

    @staticmethod
    def told(reply):
        return reply.get("unsayable", []), reply.get("unchecked", "")


class EditTests(EditCase):
    async def test_wording_the_gate_cannot_say_is_saved_with_a_warning_and_fails_when_it_is_due(self):
        await self.schedule()
        self.assertEqual(self.told(await self.new_wording()), ([TOO_LONG.format("Ridge Hill")], ""))
        self.assertEqual((await self.listed())["text"], LONGER)
        await self.start()
        await self.over()
        why = f"failed: {TOO_LONG.format('Ridge Hill')}"
        self.assertEqual((await self.last(), self.flag(), self.gate.on_air), (why, f"Play sound {NET}: {why}", []))
        self.assertEqual(self.told(await self.new_wording("The net is off.")), ([], ""))
        await self.start()
        await self.over()
        self.assertEqual(self.gate.on_air, [(RIDGE, "The net is off.")])

    async def test_every_way_to_give_a_message_other_wording_warns(self):
        await self.schedule()
        _, reply = await self.call("op", "save", {"title": "Net tonight", "name": NET, "text": LONGER, "voice": AMY, "node": HUB})
        self.assertEqual((reply["saved"]["text"], *self.told(reply)), (LONGER, [TOO_LONG.format("Ridge Hill")], ""))
        _, reply = await self.upload("op", title="Net tonight", name=NET.split("/")[1])
        self.assertEqual((reply["saved"]["text"], *self.told(reply)), ("", [RECORDED], ""))
        self.assertEqual(self.told(await self.new_wording("Back to words.")), ([], ""))

    async def test_a_reason_other_than_the_gates_limit_warns_too(self):
        await self.schedule()
        await self.schedule(node=CANYON)
        self.gate.max_chars = 300
        for text, whys in (("The net is at eight * sharp.", ["Ridge Hill's gate can't speak “*”", "Canyon Point's gate can't speak “*”"]),
                           ("This is the {club}.", ["Canyon Point has no club name set, so it can't say this: set club for 1992 in nodes.ini"])):
            self.assertEqual(self.told(await self.new_wording(text)), (whys, ""))
        self.gate.fixed = {"gate features": FakeGate.error(NOT_PERMITTED)}
        self.assertEqual(self.told(await self.new_wording("The net is off."))[0], [
            f"{name} isn't on the dashboard's own Asterisk, and its gate is an older one that can't speak or play sounds"
            for name in ("Ridge Hill", "Canyon Point")])

    async def test_a_blank_that_a_schedule_has_no_word_for_is_still_refused(self):
        await self.schedule()
        status, reply = await self.call("ada", "edit", {"name": NET, "title": "Net tonight", "text": "{what} soon.", "voice": AMY, "node": HUB})
        self.assertEqual((status, "it is scheduled with nothing filled in for {what} (Ridge Hill: " in reply["error"]), (400, True), reply)
        self.assertEqual((await self.listed())["text"], "The net is at eight.")

    async def test_what_each_schedule_fills_in_counts(self):
        name = (await self.save(title="Event", text="{what} soon.", node=HUB))["name"]
        for what in ("Net", "Net", "The big breakfast"):
            await self.schedule(name=name, words={"what": what})
        self.assertEqual(self.told(await self.new_wording("{what} very soon.", name=name)),
                         (["Ridge Hill's gate takes 25 characters at most, and this comes to 28 as it is spoken"], ""))

    async def test_only_the_repeaters_the_account_may_control_are_named_or_asked(self):
        self.gate.max_chars = 300
        await self.schedule()
        await self.schedule(node=CANYON)
        self.gate.max_chars = 25
        for limit, named in (([MESA], []), ([RIDGE, HUB], ["Ridge Hill"]), (None, ["Ridge Hill", "Canyon Point"])):
            with self.subTest(limit=limit):
                self.auth.update_user("eve", "operator", limit)
                self.gate.asked.clear()
                await self.new_wording("The net is off.")
                self.gate.asked.clear()
                reply = await self.new_wording(user="eve", node="")
                self.assertEqual(self.told(reply), ([TOO_LONG.format(name) for name in named], ""))
                self.assertEqual(bool(self.gate.asked), bool(named))

    async def test_what_is_over_or_not_a_scheduled_message_there_is_left_alone_and_a_paused_one_is_not(self):
        self.stored(node=RIDGE, scope="links")
        self.stored(node=RIDGE, days=[], date="2026-12-15")
        self.stored(node=HUB, scope="links")
        self.gate.asked.clear()
        self.assertEqual((self.told(await self.new_wording()), self.gate.asked), (([], ""), []))
        self.stored(node=RIDGE, enabled=False)
        self.assertEqual(self.told(await self.new_wording(LONGER + ".")), ([TOO_LONG.format("Ridge Hill").replace("30", "31")], ""))

    async def test_one_on_the_dashboards_own_asterisk_goes_by_what_the_dashboard_can_say(self):
        self.stored(node=MESA)
        self.assertEqual(self.told(await self.new_wording("This is the {club}, longer than the gate takes.")), ([], ""))
        self.engine.words.nodes = {**self.engine.words.nodes, MESA: OnAir()}
        self.assertEqual(self.told(await self.new_wording("We are the {club}.")),
                         (["Mesa Peak has no club name set, so it can't say this: set club for 1991 in nodes.ini"], ""))
        self.assertEqual(self.gate.asked, [])

    async def test_a_new_title_or_voice_alone_asks_nothing(self):
        await self.schedule()
        self.gate.asked.clear()
        self.assertEqual(self.told(await self.new_wording("The net is at eight.", title="Net")), ([], ""))
        self.assertEqual(self.gate.asked, [])

    async def test_a_gate_that_does_not_answer_is_named_and_the_wording_is_saved(self):
        await self.schedule()
        await self.gate.stop()
        self.assertEqual(self.told(await self.new_wording()), ([], UNCHECKED))
        self.assertEqual((await self.listed())["text"], LONGER)
        self.assertEqual(self.told(await self.new_wording("Net * soon.")), (["Ridge Hill's gate can't speak “*”"], ""))

    async def test_several_are_asked_at_once_after_it_is_saved(self):
        await self.schedule()
        await self.schedule(node=CANYON)
        next(config for config in self.engine.settings.nodes if config.node == CANYON).user = "another login"
        held, asked, speech = asyncio.Event(), [], self.engine.gate_speaker.ask

        async def slowly(command, node, *how):
            asked.append(node)
            await held.wait()
            return await speech(command, node, *how)

        self.engine.gate_speaker.ask = slowly
        with mock.patch.object(gate_messages, "PATIENCE", 0.3):
            saving = asyncio.create_task(self.new_wording())
            await self.until(lambda: len(asked) == 2)
            self.assertEqual(((await self.listed())["text"], self.logged()[-1][1]), (LONGER, "edit sound"))
            reply = await saving
        self.assertEqual((sorted(asked), self.told(reply)), ([RIDGE, CANYON], ([], f"{UNCHECKED}. {UNCHECKED.replace('Ridge Hill', 'Canyon Point')}")))


class AdminTests(GateMessageCase):
    """Admin → Schedule, where only a saved message with wording can be set there, on the repeater's own radio."""

    async def admin(self, method="POST", path="", body=None):
        return await self.ask(method, f"/api/schedule{path}", "ada", body)

    @staticmethod
    def action(node=RIDGE, **fields):
        return {"node": node, "action": "play", "sound": NET, "scope": "local", "at": "19:00", "days": [2], **fields}

    async def test_one_with_wording_is_added_edited_and_spoken_by_the_repeater(self):
        status, reply = await self.admin(body=self.action(mode="priority"))
        self.assertEqual((status, reply["job"]["mode"], "unchecked" in reply), (200, "priority", False), reply)
        status, reply = await self.admin("PUT", f"/{reply['job']['id']}", self.action(at="20:00", mode="priority"))
        self.assertEqual((status, reply["job"]["at"], reply["job"]["mode"]), (200, "20:00", "priority"))
        await self.start("20:00")
        await self.over()
        self.assertEqual((self.gate.on_air, self.sent), ([(RIDGE, "The net is at eight.")], []))

    async def test_a_recording_and_the_links_are_refused_with_the_reason_also_while_the_gate_is_silent(self):
        jingle = (await self.recording())["name"]
        old = self.stored(node=RIDGE)
        for silent in (False, True):
            self.gate.fixed = {"gate features": None} if silent else {}
            for method, path in (("POST", ""), ("PUT", f"/{old.id}")):
                for fields, why in (({"sound": jingle}, RECORDED), ({"sound": "rebooted"}, WHY), ({"scope": "links"}, WHY),
                                    ({"sound": jingle, "scope": "links"}, WHY)):
                    with self.subTest(silent=silent, method=method, fields=fields):
                        status, reply = await self.admin(method, path, self.action(**fields))
                        self.assertEqual((status, reply.get("error")), (400, why))
        self.assertEqual([(job.sound, job.scope) for job in self.jobs()], [(NET, "local")])

    async def test_what_the_gate_cannot_say_is_refused(self):
        self.gate.max_chars = 15
        self.assertEqual(await self.admin(body=self.action()),
                         (400, {"error": "Ridge Hill's gate takes 15 characters at most, and this comes to 20 as it is spoken"}))
        self.gate.fixed = {"gate features": FakeGate.error(NOT_PERMITTED)}
        status, reply = await self.admin(body=self.action())
        self.assertEqual((status, "its gate is an older one" in reply["error"]), (400, True))
        self.assertEqual(self.jobs(), [])

    async def test_a_gate_that_does_not_answer_holds_nobody_up_and_the_answer_says_so(self):
        await self.gate.stop()
        status, reply = await self.admin(body=self.action())
        self.assertEqual((status, reply.get("unchecked")), (200, UNCHECKED), reply)
        status, reply = await self.admin("PUT", f"/{reply['job']['id']}", self.action(at="20:00"))
        self.assertEqual((status, reply.get("unchecked"), self.jobs()[0].at), (200, UNCHECKED, "20:00"))

    async def test_one_that_is_there_already_fails_with_the_reason_and_can_be_moved_mended_and_removed(self):
        jingle = (await self.recording())["name"]
        for fields, why in (({"sound": jingle}, RECORDED), ({"sound": "rebooted"}, WHY), ({"scope": "links"}, WHY)):
            for changes in ({"node": MESA}, {"node": HUB, "scope": "links"}, {"sound": NET, "scope": "local"}):
                with self.subTest(fields=fields, changes=changes):
                    job = self.stored(node=RIDGE, **fields)
                    await self.start()
                    await self.over()
                    self.assertEqual(self.engine.schedule.get(job.id).last_result, f"failed: {why}")
                    status, reply = await self.admin("PUT", f"/{job.id}", {**self.action(**fields), **changes})
                    self.assertEqual((status, reply.get("error")), (200, None))
                    self.assertEqual((await self.admin("DELETE", f"/{job.id}"))[0], 200)
            old = self.stored(node=RIDGE, **fields)
            self.assertEqual((await self.admin("DELETE", f"/{old.id}"))[0], 200)
        self.assertEqual((self.jobs(), self.gate.on_air), ([], []))

    async def test_an_action_that_is_removed_while_the_gate_is_asked_stays_removed(self):
        job, held, answer = self.stored(node=RIDGE), asyncio.Event(), self.gate.answer

        async def slowly(command):
            await held.wait()
            return await answer(command)

        self.gate.answer = slowly
        saving = asyncio.create_task(self.admin("PUT", f"/{job.id}", self.action(at="20:00")))
        await self.until(lambda: self.gate.asked)
        await self.admin("DELETE", f"/{job.id}")
        held.set()
        self.assertEqual((await saving, self.jobs()), ((404, {"error": "that scheduled action is gone"}), []))

    async def test_the_form_is_told_what_can_be_spoken_and_where_only_that_plays(self):
        await self.recording()
        await self.save(title="Asks", text="{what} soon.", node=HUB)
        _, info = await self.admin("GET")
        play, = (item for item in info["actions"] if item["id"] == "play")
        self.assertEqual((play["refused"], info["speakable"]), ({RIDGE: WHY, CANYON: WHY.replace("Ridge Hill", "Canyon Point")}, [NET]))
        self.assertEqual(sorted(info["sounds"]), ["announcements/jingle", NET, "rebooted"])
        self.assertEqual(self.gate.asked, [])

    async def test_a_repeater_on_the_dashboards_own_asterisk_keeps_everything(self):
        jingle = (await self.recording())["name"]
        for sound in (NET, jingle, "rebooted"):
            for scope in ("local", "links"):
                status, reply = await self.admin(body=self.action(MESA, sound=sound, scope=scope))
                self.assertEqual((status, reply["job"]["sound"], reply["job"]["scope"]), (200, sound, scope), reply)
        self.assertEqual(self.gate.asked, [])

    async def test_an_admin_limited_to_other_nodes_and_everyone_else_is_refused_before_the_gate_is_asked(self):
        self.auth.update_user("eve", "admin", [MESA])
        for user, status in (("eve", 403), ("op", 403), ("vi", 401), (None, 401)):
            self.assertEqual((await self.ask("POST", "/api/schedule", user, self.action()))[0], status, user)
        self.assertEqual((self.gate.asked, self.jobs()), ([], []))


class NoRolesTests(GateMessageCase):
    """The same nodes with no ``role``: nothing is added to an answer, and no gate is asked."""

    @staticmethod
    def nodes():
        return [replace(config, network=NodeInfo()) for config in GateMessageCase.nodes()]

    async def test_nothing_changed(self):
        self.stored(node=RIDGE)
        status, reply = await self.call("ada", "save", {"name": NET.split("/")[1], "text": "Net * soon.", "voice": AMY})
        self.assertEqual((status, set(reply)), (200, {"saved", "library"}))
        body = {"node": RIDGE, "action": "play", "sound": "rebooted", "scope": "links", "at": "20:00", "days": [2]}
        status, reply = await self.ask("POST", "/api/schedule", "ada", body)
        self.assertEqual((status, set(reply)), (200, {"job"}))
        status, reply = await self.ask("PUT", f"/api/schedule/{reply['job']['id']}", "ada", body)
        self.assertEqual((status, set(reply)), (200, {"job"}))
        _, info = await self.ask("GET", "/api/schedule", "ada")
        self.assertEqual(set(info), {"jobs", "nodes", "actions", "commands", "sounds", "timezone", "now", "weekday", "today"})
        self.assertIn({"id": "play", "label": "Play sound"}, info["actions"])
        self.assertEqual(self.gate.asked, [])


if __name__ == "__main__":
    unittest.main()
