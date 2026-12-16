"""Fork feature (theme reset, arakasi1/sm-elite#170): an admin puts every browser back on the site default once."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aiohttp import FormData, web
from aiohttp.test_utils import AioHTTPTestCase

from smelite import backup
from smelite.actions import ActionLog
from smelite.astdb import NodeDirectory
from smelite.auth import AuthStore
from smelite.config import load_settings
from smelite.monitor import Engine
from smelite.server import bootstrap, forwarded, guard, headers, settings_restore, site_theme_reset, site_theme_set

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "long-password"


class ThemeResetTests(AioHTTPTestCase):
    """The real middlewares and handlers on a site with no node roles, asked as each kind of user."""

    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        data = Path(self.tmp.name)
        settings = load_settings(ROOT / "config" / "smelite.ini")
        settings.demo = False
        settings.data_dir = data
        settings.sessions_enabled = False
        settings.admin_enabled = True  # for the settings restore
        self.auth = AuthStore(data / "smelite.db")
        self.actions = ActionLog(data / "actions.db")
        self.engine = Engine(
            settings, auth=self.auth, actions=self.actions,
            directory=NodeDirectory(data / "astdb.txt", data / "private.txt", "", 15),
        )
        self.tokens = {"visitor": ""}
        for role in ("admin", "operator", "viewer"):
            self.auth.create_user(role, PASSWORD, role)
            self.tokens[role] = self.auth.create_session(self.auth.get_user(role))
        app = web.Application(middlewares=[forwarded, headers, guard])
        app["engine"] = self.engine
        app.router.add_get("/api/bootstrap", bootstrap)
        app.router.add_post("/api/site/theme", site_theme_set)
        app.router.add_post("/api/site/theme/reset", site_theme_reset)
        app.router.add_post("/api/admin/settings-restore", settings_restore)
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.auth.close()
        self.actions.close()
        self.tmp.cleanup()

    def cookie(self, who):
        return {"Cookie": f"smelite={self.tokens[who]}"} if self.tokens[who] else {}

    async def call(self, method, path, body=None, who="admin"):
        response = await self.client.request(method, path, json=body, headers=self.cookie(who))
        return response.status, await response.json()

    async def reset(self, at=None):
        """Reset everyone, at a given time on the server's clock, and return the moment the admin's page is told."""
        if at is None:
            status, reply = await self.call("POST", "/api/site/theme/reset")
        else:
            with mock.patch("smelite.theme_reset.time") as clock:  # not time.time itself, which logins run out by
                clock.time.return_value = at
                status, reply = await self.call("POST", "/api/site/theme/reset")
        self.assertEqual(status, 200, reply)
        return reply["theme_reset"]

    async def startup(self, who="visitor"):
        status, reply = await self.call("GET", "/api/bootstrap", who=who)
        self.assertEqual(status, 200)
        return reply

    async def restore(self, blob):
        form = FormData()
        form.add_field("password", PASSWORD)
        form.add_field("parts", "accounts")
        form.add_field("file", blob, filename="backup.tar.gz")
        response = await self.client.post("/api/admin/settings-restore", data=form, headers=self.cookie("admin"))
        self.assertEqual(response.status, 200, await response.text())
        # A restore logs everyone out.
        self.tokens["admin"] = self.auth.create_session(self.auth.get_user("admin"))

    def backup(self):
        return backup.create(self.engine.settings.config_dir, {"smelite.db": self.auth}, "0.0.1", "node-a")

    async def test_a_reset_reaches_every_page_load_and_tells_the_admin(self):
        told = await self.reset(at=1_700_000_000.9)
        self.assertEqual(told, 1_700_000_000)
        for who in self.tokens:
            self.assertEqual((await self.startup(who))["theme_reset"], told, who)

    async def test_with_no_reset_the_startup_data_has_no_key(self):
        for who in self.tokens:
            self.assertNotIn("theme_reset", await self.startup(who), who)

    async def test_changing_the_site_default_resets_nobody(self):
        for theme in ({"id": "light"}, None):
            status, reply = await self.call("POST", "/api/site/theme", {"theme": theme})
            self.assertEqual(status, 200, reply)
            self.assertNotIn("theme_reset", reply)
            self.assertNotIn("theme_reset", await self.startup())

    async def test_a_reset_answers_with_the_site_default_and_leaves_it(self):
        # Another admin may have changed the default since this admin's page loaded.
        await self.call("POST", "/api/site/theme", {"theme": {"id": "light"}})
        status, reply = await self.call("POST", "/api/site/theme/reset")
        self.assertEqual((status, reply["site_theme"], reply["site_themes"]), (200, {"id": "light"}, []))
        self.assertEqual((await self.startup())["site_theme"], {"id": "light"})

    async def test_each_reset_is_newer_than_the_last(self):
        # Two in one second, and one after the clock was set back, as on a computer with no clock battery.
        moments = [await self.reset(at=at) for at in (1_700_000_000, 1_700_000_000.5, 1_600_000_000, 1_800_000_000)]
        self.assertEqual(moments, [1_700_000_000, 1_700_000_001, 1_700_000_002, 1_800_000_000])

    async def test_restoring_an_older_backup_resets_nobody_and_the_next_reset_still_counts(self):
        never = self.backup()
        first = await self.reset(at=1_700_000_000)
        older = self.backup()
        applied = await self.reset(at=1_700_000_500)
        await self.restore(older)
        self.assertEqual((await self.startup())["theme_reset"], first)
        self.assertLess(first, applied)  # a browser that applied the later one ignores it
        await self.restore(never)
        self.assertNotIn("theme_reset", await self.startup())
        self.assertGreater(await self.reset(at=1_700_001_000), applied)

    async def test_only_admins_reset(self):
        for who in ("operator", "viewer", "visitor"):
            self.assertEqual((await self.call("POST", "/api/site/theme/reset", who=who))[0], 401, who)
        self.assertNotIn("theme_reset", await self.startup())

    async def test_resets_and_refusals_go_in_the_action_log(self):
        await self.call("POST", "/api/site/theme", {"theme": {"id": "light"}})
        await self.reset()
        await self.call("POST", "/api/site/theme/reset", who="operator")
        rows = [row for row in self.actions.recent(10) if row["action"] == "reset everyone's theme"]
        self.assertEqual({(row["user"], row["result"]) for row in rows}, {("admin", "done"), ("operator", "refused")})
        self.assertIn("light", next(row["detail"] for row in rows if row["user"] == "admin"))

    async def test_a_moment_that_isnt_one_is_no_reset(self):
        for bad in ("", "soon", "0", "-5", "1.5", "9" * 400):
            self.auth.set_setting("theme_reset", bad)
            self.assertNotIn("theme_reset", await self.startup(), bad[:10])
        self.assertEqual(await self.reset(at=1_700_000_000), 1_700_000_000)


if __name__ == "__main__":
    unittest.main()
