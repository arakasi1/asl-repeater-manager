"""Fork feature (Admin page: Maintenance, #301): what its tabs ask for, and who gets it.

Demo mode stands in for the root helper: the last class, whose site isn't in demo mode, asks only for what is refused
before the helper would run."""

import unittest

from aiohttp.test_utils import AioHTTPTestCase
from test_public_limited import STOCK, SiteApp

from asl_rm import node_io
from asl_rm.config import NodeConfig, load_settings
from asl_rm.server import (
    admin_action, admin_backup_compare, admin_backups, admin_file_get, admin_file_save, admin_info, admin_log, admin_restore, settings_backup, settings_inspect, settings_restore,
)

READS = ("/api/admin", "/api/admin/file?name=rpt.conf", "/api/admin/log", "/api/admin/backups?name=rpt.conf")
# Every route that changes something or gives out the passwords in a backup, with a body the page would send.
CHANGES = {
    "/api/admin/action": {"action": "reboot"},
    "/api/admin/file": {"name": "rpt.conf", "text": "; new\n", "sha256": ""},
    "/api/admin/restore": {"name": "rpt.conf", "stamp": "20260101-000000", "sha256": ""},
    "/api/admin/settings-backup": {},
}
NOT_ADMINS = {"": 401, "viewer": 403, "operator": 403}


class Maintenance(SiteApp):
    demo = True

    async def get_application(self):
        app = await super().get_application()
        self.engine.settings.demo = self.engine.admin.demo = self.demo
        self.engine.node_io = node_io.for_engine(self.engine)
        self.engine.admin.enabled = self.demo
        app.router.add_get("/api/admin", admin_info)
        app.router.add_get("/api/admin/file", admin_file_get)
        app.router.add_post("/api/admin/file", admin_file_save)
        app.router.add_get("/api/admin/log", admin_log)
        app.router.add_get("/api/admin/backups", admin_backups)
        app.router.add_get("/api/admin/backup", admin_backup_compare)
        app.router.add_post("/api/admin/restore", admin_restore)
        app.router.add_post("/api/admin/action", admin_action)
        app.router.add_post("/api/admin/settings-backup", settings_backup)
        app.router.add_post("/api/admin/settings-inspect", settings_inspect)
        app.router.add_post("/api/admin/settings-restore", settings_restore)
        self.tokens = {"": None, **{role: self.log_in(role) for role in ("viewer", "operator", "admin")}}
        return app

    async def get(self, path, role="admin"):
        return await self.ask(path, "read", self.tokens[role])

    async def post(self, path, body, role="admin"):
        cookies = {"Cookie": f"asl-rm={self.tokens[role]}"} if role else {}
        response = await self.client.post(path, json=body, headers=cookies)
        return response.status, (await response.json() if response.content_type == "application/json" else await response.read())


class HubMaintenanceTests(Maintenance, AioHTTPTestCase):
    """A hub network with the admin tools on."""

    async def test_only_an_admin_is_told_the_tools_are_on(self):
        # The page offers the group by this; public = limited leaves it out for someone not logged in.
        self.assertIs((await self.ask("/api/bootstrap", "read", self.tokens["admin"]))[1]["admin_tools"], True)
        self.assertNotIn("admin_tools", (await self.ask("/api/bootstrap", "limited"))[1])

    async def test_nobody_else_reads_or_changes_anything(self):
        for role, refused in NOT_ADMINS.items():
            for path in READS:
                status, reply = await self.get(path, role)
                self.assertEqual((status, list(reply)), (refused, ["error"]), (role, path))
            for path, body in CHANGES.items():
                status, reply = await self.post(path, {**body, "password": "long-password"}, role)
                self.assertEqual((status, list(reply)), (refused, ["error"]), (role, path))

    async def test_every_change_asks_for_the_password(self):
        for path, body in CHANGES.items():
            for password in ({}, {"password": "wrong"}):
                self.assertEqual(await self.post(path, {**body, **password}), (403, {"error": "password is incorrect"}), path)

    async def test_the_nodes_to_restart_come_with_the_files_and_the_helper(self):
        status, info = await self.get("/api/admin")
        self.assertEqual(status, 200)
        self.assertEqual(info["nodes"], self.engine.settings.monitored_ids())
        self.assertEqual([(item["name"], item["group"]) for item in info["files"]], [
            ("rpt.conf", "asterisk"), ("iax.conf", "asterisk"), ("extensions.conf", "asterisk"),
            ("asdb.txt", "asl-rm"), ("node_info.ini", "asl-rm")])
        self.assertEqual((info["helper_ok"], info["path_problems"]), (True, []))

    async def test_a_file_is_saved_compared_and_put_back(self):
        _, before = await self.get("/api/admin/file?name=rpt.conf")
        change = {"name": "rpt.conf", "text": "; new\n", "sha256": before["sha256"], "password": "long-password"}
        status, saved = await self.post("/api/admin/file", change)
        # What the page goes on with, without asking again.
        self.assertEqual((status, saved["name"], saved["text"], saved["applied"]), (200, "rpt.conf", "; new\n", ""))
        self.assertTrue(saved["backup"])
        # Saved over what was loaded before that: refused, so nobody's change is lost.
        status, reply = await self.post("/api/admin/file", {**change, "text": "; mine\n"})
        self.assertEqual((status, reply["error"]), (400, "the file changed since it was loaded; reload it and try again"))
        _, kept = await self.get("/api/admin/backups?name=rpt.conf")
        stamp = kept["backups"][0]["stamp"]
        _, compared = await self.get(f"/api/admin/backup?name=rpt.conf&stamp={stamp}")
        self.assertIn("-; new", compared["diff"].splitlines())
        status, restored = await self.post(
            "/api/admin/restore", {"name": "rpt.conf", "stamp": stamp, "sha256": saved["sha256"], "password": "long-password"})
        self.assertEqual((status, restored["name"], restored["text"]), (200, "rpt.conf", before["text"]))


class NoRolesMaintenanceTests(HubMaintenanceTests):
    """A site with no role keys gets the same tabs."""

    def settings(self):
        settings = load_settings(STOCK)
        settings.nodes = [NodeConfig(node=node, host="demo", port=0, user="demo", password="") for node in ("1998", "1999")]
        return settings

    async def test_this_site_has_no_roles(self):
        self.assertFalse(self.engine.settings.has_roles())


class ToolsOffTests(Maintenance, AioHTTPTestCase):
    """The admin tools off: the page leaves the group out, and the server refuses what its tabs would ask."""

    demo = False

    async def test_an_admin_is_told_they_are_off(self):
        self.assertIs((await self.ask("/api/bootstrap", "read", self.tokens["admin"]))[1]["admin_tools"], False)

    async def test_an_admin_is_refused_every_route(self):
        off = (403, {"error": "admin tools are off; set [admin] enabled = yes in asl-rm.ini"})
        for path in READS:
            self.assertEqual(await self.get(path), off, path)
        for path, body in CHANGES.items():
            self.assertEqual(await self.post(path, {**body, "password": "long-password"}), off, path)


if __name__ == "__main__":
    unittest.main()
