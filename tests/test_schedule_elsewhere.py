"""A scheduled Play sound on a repeater that isn't on the dashboard's own Asterisk (#369), over HTTP, with ``FakeGate`` in
front of those repeaters."""

import asyncio
import unittest
from datetime import datetime

from test_gate_alerts import NOT_PERMITTED, SECRET, FakeGate
from test_messages import HUB
from test_repeater_announce import CANYON, MESA, RIDGE, RepeaterCase

from asl_rm.config import NodeConfig
from asl_rm.schedule import Job
from asl_rm.server import schedule_delete, schedule_edit, schedule_get, schedule_run, schedule_update

DUE = datetime(2099, 11, 10, 20, 0)  # a Tuesday
SOUND = "rebooted"
WHY = "{} isn't on the dashboard's own Asterisk, so a scheduled sound can't play there"


class ElsewhereCase(RepeaterCase):
    async def get_application(self):
        app = await super().get_application()
        del self.engine.run_command  # so that commands go out on the wire
        self.gate.fixed["rpt "] = FakeGate.error(NOT_PERMITTED)  # what the gate says to localplay and playback
        app.router.add_get("/api/schedule", schedule_get)
        app.router.add_post("/api/schedule/{id}", schedule_update)
        app.router.add_put("/api/schedule/{id}", schedule_edit)
        app.router.add_delete("/api/schedule/{id}", schedule_delete)
        app.router.add_post("/api/schedule/{id}/run", schedule_run)
        return app

    async def call(self, method, path="", body=None):
        response = await self.client.request(method, f"/api/schedule{path}", json=body, headers={"Cookie": f"asl-rm={self.tokens['ada']}"})
        return response.status, await response.json()

    @staticmethod
    def body(node=RIDGE, **fields):
        return {"node": node, "action": "play", "sound": SOUND, "scope": "local", "at": "20:00", "days": [1], **fields}

    def saved(self, node=RIDGE, **fields):
        """One that is there already, saved before this was refused."""
        return self.engine.schedule.add(Job(owner="ada", **self.body(node, **fields)))

    def result(self, job):
        return self.engine.schedule.get(job.id).last_result

    async def due(self):
        await self.engine.run_due(DUE)
        await asyncio.gather(*self.engine.scheduled_actions.plays.values())


class ElsewhereTests(ElsewhereCase):
    async def test_one_that_is_already_scheduled_fails_with_the_reason_and_sends_nothing(self):
        self.keyed = True  # it fails at once, however busy the node is
        for scope in ("local", "links"):
            with self.subTest(scope=scope):
                job = self.saved(scope=scope)
                await self.due()
                self.assertEqual(self.result(job), f"failed: {WHY.format('Ridge Hill')}")
                self.assertEqual(self.engine.schedule.flags.unseen("ada", [RIDGE])[RIDGE]["reason"],
                                 f"Play sound {SOUND}: failed: {WHY.format('Ridge Hill')}")
                _, data = await self.call("POST", f"/{job.id}/run", {})
                self.assertEqual(data["result"], f"failed: {WHY.format('Ridge Hill')}")
                self.assertEqual(self.gate.asked, [])
                self.engine.schedule.delete(job.id)

    async def test_none_can_be_added_or_made_of_another_action(self):
        connect = self.saved(action="connect", target=HUB)
        for method, path in (("POST", ""), ("PUT", f"/{connect.id}")):
            for node, name in ((RIDGE, "Ridge Hill"), (CANYON, "Canyon Point")):
                for scope in ("local", "links"):
                    with self.subTest(method=method, node=node, scope=scope):
                        status, data = await self.call(method, path, self.body(node, scope=scope))
                        self.assertEqual((status, data.get("error")), (400, WHY.format(name)))
        self.assertEqual([job.action for job in self.engine.schedule.jobs()], ["connect"])

    async def test_one_that_is_there_can_be_paused_moved_and_removed_but_not_resumed(self):
        job = self.saved()
        status, data = await self.call("POST", f"/{job.id}", {"enabled": False})
        self.assertEqual((status, data["job"]["enabled"]), (200, False))
        status, data = await self.call("POST", f"/{job.id}", {"enabled": True})
        self.assertEqual((status, data.get("error")), (400, WHY.format("Ridge Hill")))
        self.assertFalse(self.engine.schedule.get(job.id).enabled)
        status, data = await self.call("PUT", f"/{job.id}", self.body(MESA))
        self.assertEqual((status, data["job"]["node"], data["job"]["enabled"]), (200, MESA, True))
        status, _ = await self.call("DELETE", f"/{self.saved().id}")
        self.assertEqual((status, [kept.node for kept in self.engine.schedule.jobs()]), (200, [MESA]))

    async def test_hubs_repeaters_on_the_dashboards_own_asterisk_and_other_actions_are_as_before(self):
        for body in (self.body(HUB, scope="links"), self.body(MESA), self.body(MESA, scope="links"), self.body(action="disconnect_all")):
            with self.subTest(body=body):
                status, data = await self.call("POST", "", body)
                self.assertEqual(status, 200, data)
                status, data = await self.call("POST", f"/{data['job']['id']}", {"enabled": True})
                self.assertEqual(status, 200, data)

    async def test_the_form_is_told_where_no_sound_can_play_and_why(self):
        _, info = await self.call("GET")
        self.assertEqual([item for item in info["actions"] if "refused" in item], [
            {"id": "play", "label": "Play sound", "refused": {RIDGE: WHY.format("Ridge Hill"), CANYON: WHY.format("Canyon Point")}}])


class NoRolesTests(ElsewhereCase):
    """A site with no ``role`` keys: nothing is refused or looked up, and the command goes out as it always did."""

    @staticmethod
    def nodes():
        return [NodeConfig(node=RIDGE, host="127.0.0.1", port=0, user="hub", password=SECRET)]

    async def test_a_play_on_a_node_elsewhere_is_saved_resumed_and_sent_as_before(self):
        async def here(number):
            raise AssertionError("asked where a node is")

        self.engine.on_own_asterisk = here
        self.gate.fixed["rpt "] = FakeGate.lines()
        _, info = await self.call("GET")
        self.assertIn({"id": "play", "label": "Play sound"}, info["actions"])
        status, data = await self.call("POST", "", self.body())
        self.assertEqual(status, 200, data)
        job = self.engine.schedule.get(data["job"]["id"])
        status, data = await self.call("POST", f"/{job.id}", {"enabled": True})
        self.assertEqual(status, 200, data)
        await self.due()
        self.assertEqual((self.result(job), self.gate.asked), (f"played {SOUND}", [f"rpt localplay {RIDGE} {self.library}/{SOUND}"]))


if __name__ == "__main__":
    unittest.main()
