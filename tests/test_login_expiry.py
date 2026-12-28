"""Expired logins (fork fix, #107): what the page learns from the server when a login runs out."""

import tempfile
import time
from pathlib import Path
from unittest import mock

from aiohttp import WSMsgType, web
from aiohttp.test_utils import AioHTTPTestCase

from asl_rm import monitor
from asl_rm.actions import ActionLog
from asl_rm.astdb import NodeDirectory
from asl_rm.auth import SESSION_TTL, AuthStore
from asl_rm.config import NodeConfig, Settings
from asl_rm.monitor import Engine
from asl_rm.server import bootstrap, command, guard, heard, websocket


class LoginExpiryTests(AioHTTPTestCase):
    """The real guard and handlers around the stock demo's nodes (no roles), with session cookies."""

    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        data = Path(self.tmp.name)
        settings = Settings(demo=True, data_dir=data)
        settings.nodes = [NodeConfig(node=node, host="demo", port=0, user="demo", password="") for node in ("1998", "1999")]
        self.auth = AuthStore(data / "asl-rm.db")
        self.auth.create_user("op", "long-password", "operator")
        self.auth.create_user("vic", "long-password", "viewer")
        self.engine = Engine(settings, self.auth, NodeDirectory(data / "astdb.txt", data / "asdb.txt", "", 15), None,
                             ActionLog(data / "actions.db"), None)
        app = web.Application(middlewares=[guard])
        app["engine"] = self.engine
        app.router.add_get("/api/bootstrap", bootstrap)
        app.router.add_get("/api/heard", heard)
        app.router.add_post("/api/command", command)
        app.router.add_get("/ws", websocket)
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        await self.engine.close()
        self.auth.close()
        self.tmp.cleanup()

    def log_in(self, name="op"):
        return self.auth.create_session(self.auth.get_user(name))

    async def boot(self, token, public="read"):
        self.engine.settings.public = public
        response = await self.client.get("/api/bootstrap", headers={"Cookie": f"asl-rm={token}"})
        self.assertEqual(response.status, 200)
        return await response.json()

    async def connect(self, token):
        body = {"node": "1998", "action": "connect", "target": "2000"}
        response = await self.client.post("/api/command", json=body, headers={"Cookie": f"asl-rm={token}"})
        return response.status, await response.json()

    async def test_the_startup_data_says_when_the_login_runs_out(self):
        before = int(time.time())
        token = self.log_in()
        for public in ("read", "limited", "none"):
            reply = await self.boot(token, public)
            self.assertEqual(reply["user"]["name"], "op")
            self.assertGreaterEqual(reply["login_expires"], before + SESSION_TTL, public)
            self.assertLessEqual(reply["login_expires"], int(time.time()) + SESSION_TTL, public)

    async def test_after_the_ttl_a_command_is_refused_and_the_startup_data_shows_nobody_logged_in(self):
        token = self.log_in()
        self.assertEqual((await self.connect(token))[0], 200)
        later = time.time() + SESSION_TTL + 1
        with mock.patch("asl_rm.auth.time.time", return_value=later):
            for public in ("read", "limited", "none"):
                self.engine.settings.public = public
                status, _ = await self.connect(token)
                self.assertEqual(status, 401, public)
                reply = await self.boot(token, public)
                self.assertIsNone(reply["user"], public)
                self.assertNotIn("login_expires", reply, public)

    async def test_a_deleted_session_is_refused_the_same_way(self):
        token = self.log_in()
        self.auth.drop_session(token)
        status, _ = await self.connect(token)
        self.assertEqual(status, 401)
        reply = await self.boot(token)
        self.assertIsNone(reply["user"])
        self.assertNotIn("login_expires", reply)

    async def test_with_none_an_expired_login_is_refused_the_live_apis_too(self):
        token = self.log_in()
        self.engine.settings.public = "none"
        response = await self.client.get("/api/heard", headers={"Cookie": f"asl-rm={token}"})
        self.assertEqual(response.status, 200)
        self.auth.drop_session(token)
        response = await self.client.get("/api/heard", headers={"Cookie": f"asl-rm={token}"})
        self.assertEqual(response.status, 401)

    async def test_a_logged_in_viewer_refused_a_command_still_shows_logged_in(self):
        # The page tells an expired login from a role refusal by asking the startup data: both answer 401.
        token = self.log_in("vic")
        status, _ = await self.connect(token)
        self.assertEqual(status, 401)
        reply = await self.boot(token)
        self.assertEqual(reply["user"]["name"], "vic")
        self.assertIn("login_expires", reply)

    async def test_a_running_server_closes_the_live_connection_of_a_login_that_ended(self):
        # #323. What the check does is in test_public_limited.py; here the server runs it by itself.
        self.assertLess(monitor.LOGIN_CHECK + monitor.SEND_TIMEOUT, 10)
        token = self.log_in()
        socket = await self.client.ws_connect("/ws", headers={"Cookie": f"asl-rm={token}"})
        with mock.patch.object(monitor, "LOGIN_CHECK", 0.01):
            await self.engine.start()
            self.auth.drop_session(token)
            self.assertEqual((await socket.receive(timeout=30)).type, WSMsgType.CLOSE)
