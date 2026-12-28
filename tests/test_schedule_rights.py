"""Who may add, change, run and remove a scheduled action, and whose still runs: every action, role and way in, over the
routes, on a site with node roles and on one without (schedule_rights.py has the table)."""

import contextlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase
from schedule_rights import ANNOUNCE_WAYS, MESSAGE, NETWORK, REFUSED, STOCK, TIME, WAYS, WHO

from asl_rm import message_schedule_api, monitor
from asl_rm.actions import ActionLog
from asl_rm.astdb import NodeDirectory
from asl_rm.auth import AuthStore
from asl_rm.config import CommandTemplate, Settings
from asl_rm.demo_network import LiveLinks
from asl_rm.messages import MessageStore
from asl_rm.monitor import Engine
from asl_rm.schedule import Job, ScheduleStore
from asl_rm.server import guard, schedule_add, schedule_delete, schedule_edit, schedule_run, schedule_update


class NetworkRightsTests(AioHTTPTestCase):
    """A site with node roles."""

    site = NETWORK

    async def get_application(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data = Path(tmp.name)
        settings = Settings(demo=True, data_dir=data, nodes=self.site.nodes, commands=[CommandTemplate(TIME, "Say time")])
        self.auth = AuthStore(data / "asl-rm.db")
        self.auth.create_user("root", "long-password", "admin")
        self.tokens = {}
        self.store = ScheduleStore(data / "schedule.db")
        self.log = ActionLog(data / "actions.db")
        self.engine = Engine(settings, self.auth, NodeDirectory(data / "astdb.txt", data / "asdb.txt", "", 15), None, self.log, self.store,
                             messages=MessageStore(data / "messages.db"))
        self.engine.demo_links = LiveLinks(connect_seconds=0, links=[])
        self.engine.verbs.confirm_poll = self.engine.verbs.left_seconds = 0.01
        for name, value in (("POLITE_POLL", 0), ("POLITE_CLEAR", 0)):
            patch = mock.patch.object(monitor, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.sent = []

        send, poll = self.engine.node_io.send, self.engine._poll_node

        async def recorded(command, local):
            self.sent.append(command)
            return await send(command, local)

        async def quiet(number):
            return {**await poll(number), "rx_keyed": False, "remote_keyed": False}

        self.engine.node_io.send, self.engine._poll_node = recorded, quiet
        app = web.Application(middlewares=[guard])
        app["engine"] = self.engine
        app.router.add_post("/api/schedule", schedule_add)
        app.router.add_post("/api/schedule/{id}", schedule_update)
        app.router.add_put("/api/schedule/{id}", schedule_edit)
        app.router.add_delete("/api/schedule/{id}", schedule_delete)
        app.router.add_post("/api/schedule/{id}/run", schedule_run)
        message_schedule_api.add_routes(app)
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        await self.engine.close()
        self.auth.close()

    async def ask(self, who, method, path, body=None):
        headers = {"Cookie": f"asl-rm={self.tokens[who]}"} if who in self.tokens else {}
        response = await self.client.request(method, path, json=body, headers=headers)
        return response.status, await response.json()

    @contextlib.contextmanager
    def account(self, who, kind):
        """The name of the account ``who`` stands for, which is there and logged in meanwhile."""
        name = who.replace(" ", "-")
        if not WHO[who][0]:
            yield name
            return
        self.auth.create_user(name, "long-password", WHO[who][0], self.site.kept_to(who, kind))
        self.tokens[who] = self.auth.create_session(self.auth.get_user(name))
        yield name
        self.auth.delete_user(name)
        del self.tokens[who]

    def clear(self):
        """No action is saved, no node is linked and nothing was sent."""
        for job in self.store.jobs():
            self.store.delete(job.id)
        self.engine.demo_links.links = []
        self.sent.clear()

    async def by_route(self, who, way, kind):
        """What a route answers, as (status, error), and what is stored of the action afterward."""
        body = self.site.fields(kind)
        if way == "add":
            status, data = await self.ask(who, "POST", "/api/schedule", body)
            return (status, data.get("error", "")), self.store.jobs()
        saved = self.store.add(Job(owner="root", **body))
        self.store.set_enabled(saved.id, way != "resume")
        path = f"/api/schedule/{saved.id}"
        method, where, sent = {
            "edit": ("PUT", path, {**body, "at": "21:00"}), "away": ("PUT", path, {**self.site.away(), "at": "21:00"}),
            "pause": ("POST", path, {"enabled": False}), "resume": ("POST", path, {"enabled": True}),
            "run": ("POST", f"{path}/run", {}), "remove": ("DELETE", path, None)}[way]
        status, data = await self.ask(who, method, where, sent)
        if "result" in data:
            self.assertNotRegex(data["result"], "^(skipped|failed)")
        return (status, data.get("error", "")), self.store.jobs()

    def changed(self, way, jobs):
        """Whether ``way`` was carried out, by what is stored."""
        if way in ("add", "remove"):
            return bool(jobs) == (way == "add")
        job, = jobs
        return {"edit": job.at == "21:00", "away": (job.at, job.node) == ("21:00", self.site.elsewhere), "pause": not job.enabled,
                "resume": job.enabled, "run": job.last_run is not None}[way]

    async def test_every_action_role_and_way_in_over_the_routes(self):
        for kind, who, letters in self.site.each():
            with self.account(who, kind):
                for way, letter in zip(WAYS[:-1], letters):
                    self.clear()
                    with self.subTest(kind=kind, who=who, way=way):
                        answer, jobs = await self.by_route(who, way, kind)
                        if letter == "?":
                            expected = 400, "pick an action" if way in ("add", "edit") else self.site.impossible[kind]
                        else:
                            expected = REFUSED.get(letter, (200, ""))
                        self.assertEqual((answer, self.changed(way, jobs)), (expected, letter == "+"))
                        if (way, letter) != ("run", "+"):
                            self.assertEqual(self.sent, [])

    async def test_whose_still_run_when_they_come_due(self):
        for kind, who, letters in self.site.each():
            self.clear()
            with self.subTest(kind=kind, who=who), self.account(who, kind) as name:
                saved = self.store.add(Job(owner=name, **self.site.fields(kind)))
                result = await self.engine.run_scheduled(saved)
                if (letter := letters[-1]) == "+":
                    self.assertNotRegex(result, "^(skipped|failed)")
                else:
                    self.assertEqual(result, self.site.skipped(who, kind, letter, name))
                    self.assertEqual(self.sent, [])
                self.assertEqual(self.store.get(saved.id).last_result, result)

    async def test_a_message_from_announce(self):
        for who, letters in self.site.announce.items():
            with self.account(who, "message"):
                for way, letter in zip(ANNOUNCE_WAYS, letters):
                    self.clear()
                    with self.subTest(who=who, way=way):
                        answer, jobs = await self.from_announce(who, way)
                        self.assertEqual((answer, self.changed(way, jobs)), (REFUSED.get(letter, (200, "")), letter == "+"))

    async def from_announce(self, who, way):
        """``by_route`` for a message, by the routes Announce has."""
        if way == "add":
            method, path = "POST", "/api/message-schedules"
            sent = {"node": self.site.kinds["message"]["node"], "name": MESSAGE, "times": ["20:00"], "days": [1]}
        else:
            saved = self.store.add(Job(owner="root", **self.site.fields("message")))
            self.store.set_enabled(saved.id, way != "resume")
            path = f"/api/message-schedules/{saved.id}"
            method, sent = {"pause": ("POST", {"enabled": False}), "resume": ("POST", {"enabled": True}), "remove": ("DELETE", None)}[way]
        status, data = await self.ask(who, method, path, sent)
        return (status, data.get("error", "")), self.store.jobs()


class StockRightsTests(NetworkRightsTests):
    """A site without node roles, where the schedule is every operator's."""

    site = STOCK


if __name__ == "__main__":
    unittest.main()
