"""The favorites HTTP API and the file on disk, through the real middlewares (fork feature, spec #127)."""

import tempfile
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase

from smelite.actions import ActionLog
from smelite.astdb import NodeDirectory
from smelite.auth import AuthStore
from smelite.config import load_settings
from smelite.monitor import Engine
from smelite.server import favorites_add, favorites_delete, favorites_get, guard

STOCK = Path(__file__).resolve().parent.parent / "config" / "smelite.ini"
FILE_TEXT = """\
; a comment the server keeps on a read
[general]
label[] = "Net hub"
cmd[] = "rpt cmd %node% ilink 3 27339"
"""


class FavoritesApp(AioHTTPTestCase):
    """The stock demo's config (no roles), as a real site, with an action log and a favorites folder."""

    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        data = Path(self.tmp.name)
        settings = load_settings(STOCK)
        settings.demo = False
        settings.data_dir = data
        settings.sessions_enabled = False
        settings.favorites_dir = data / "favorites"
        self.folder = settings.favorites_dir
        self.folder.mkdir()
        self.path = self.folder / "favorites.ini"
        self.path.write_text(FILE_TEXT, encoding="utf-8")
        self.auth = AuthStore(data / "smelite.db")
        self.log = ActionLog(data / "actions.db")
        self.engine = Engine(
            settings, auth=self.auth, actions=self.log,
            directory=NodeDirectory(data / "astdb.txt", data / "private.txt", "", 15),
        )
        app = web.Application(middlewares=[guard])
        app["engine"] = self.engine
        app.router.add_get("/api/favorites", favorites_get)
        app.router.add_post("/api/favorites", favorites_add)
        app.router.add_delete("/api/favorites", favorites_delete)
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.auth.close()
        self.log.close()
        self.tmp.cleanup()

    def log_in(self, role):
        self.auth.create_user(role, "long-password", role)
        return self.auth.create_session(self.auth.get_user(role))

    async def call(self, method, body=None, token=None, file="favorites.ini"):
        headers = {"Cookie": f"smelite={token}"} if token else {}
        if method == "GET":
            response = await self.client.get(f"/api/favorites?file={file}", headers=headers)
        else:
            response = await self.client.request(method, "/api/favorites", json=body, headers=headers)
        return response.status, await response.json()

    async def version(self, token=None):
        status, reply = await self.call("GET", token=token)
        self.assertEqual(status, 200, reply)
        return reply["version"]


class FavoritesVersionTests(FavoritesApp):
    """arakasi1/sm-elite#130: a change made from an old copy of the file is refused, never written."""

    async def test_get_returns_a_version_that_follows_the_files_text(self):
        token = self.log_in("viewer")
        first = await self.version(token)
        self.assertTrue(first)
        self.assertEqual(await self.version(token), first)
        # A comment changes no favorite, but it is a change someone made to the file.
        self.path.write_text("; edited in a shell\n" + FILE_TEXT, encoding="utf-8")
        self.assertNotEqual(await self.version(token), first)

    async def test_add_and_remove_with_the_current_version_work_as_before(self):
        token = self.log_in("operator")
        self.assertFalse(self.engine.settings.has_roles())  # a site with no role keys
        status, reply = await self.call("POST", {"file": "favorites.ini", "node": "28404", "label": "Neighbour",
                                                 "version": await self.version(token)}, token)
        self.assertEqual((status, reply), (200, {"ok": True}))
        self.assertIn("ilink 3 28404", self.path.read_text(encoding="utf-8"))
        status, _ = await self.call("DELETE", {"file": "favorites.ini", "node": "27339", "version": await self.version(token)}, token)
        self.assertEqual(status, 200)
        text = self.path.read_text(encoding="utf-8")
        self.assertNotIn("27339", text)
        self.assertIn("28404", text)
        done = [(row["action"], row["target"], row["detail"], row["result"]) for row in reversed(self.log.recent())]
        self.assertEqual(done, [
            ("add favorite", "28404", "favorites.ini", "done"),
            ("remove favorite", "27339", "favorites.ini", "done"),
        ])

    async def test_old_version_is_refused_and_changes_nothing(self):
        token = self.log_in("operator")
        loaded = await self.version(token)
        status, _ = await self.call("POST", {"file": "favorites.ini", "node": "28404", "version": loaded}, token)
        self.assertEqual(status, 200)
        # A second change from the same, now old, copy of the file.
        before = self.path.read_bytes()
        for method, body in (
            ("POST", {"file": "favorites.ini", "node": "42235", "version": loaded}),
            ("DELETE", {"file": "favorites.ini", "node": "27339", "version": loaded}),
        ):
            status, reply = await self.call(method, body, token)
            self.assertEqual(status, 409, method)
            self.assertIn("changed", reply["error"])
            self.assertEqual(self.path.read_bytes(), before, method)
        refused = [(row["action"], row["result"]) for row in reversed(self.log.recent()) if row["result"] != "done"]
        self.assertEqual(refused, [("add favorite", "refused"), ("remove favorite", "refused")])

    async def test_an_edit_straight_to_the_file_after_loading_is_refused(self):
        token = self.log_in("admin")
        loaded = await self.version(token)
        self.path.write_text(FILE_TEXT + 'label[] = "Added in a shell"\ncmd[] = "rpt cmd %node% ilink 3 42235"\n', encoding="utf-8")
        before = self.path.read_bytes()
        status, _ = await self.call("DELETE", {"file": "favorites.ini", "node": "27339", "version": loaded}, token)
        self.assertEqual(status, 409)
        status, _ = await self.call("POST", {"file": "favorites.ini", "node": "28404", "version": loaded}, token)
        self.assertEqual(status, 409)
        self.assertEqual(self.path.read_bytes(), before)
        # Loading again picks up the edit and lets the change through.
        status, _ = await self.call("POST", {"file": "favorites.ini", "node": "28404", "version": await self.version(token)}, token)
        self.assertEqual(status, 200)
        self.assertIn("Added in a shell", self.path.read_text(encoding="utf-8"))

    async def test_a_change_without_a_version_is_refused_unless_it_starts_the_file(self):
        token = self.log_in("operator")
        status, _ = await self.call("POST", {"file": "favorites.ini", "node": "28404"}, token)
        self.assertEqual(status, 409)
        status, _ = await self.call("DELETE", {"file": "favorites.ini", "node": "27339"}, token)
        self.assertEqual(status, 409)
        # No file yet (the page could load no version): the first favorite starts one.
        status, _ = await self.call("POST", {"file": "favorites-net.ini", "node": "28404"}, token)
        self.assertEqual(status, 200)
        self.assertIn("ilink 3 28404", (self.folder / "favorites-net.ini").read_text(encoding="utf-8"))
        status, _ = await self.call("POST", {"file": "favorites-new.ini", "node": "28404", "version": "an old version"}, token)
        self.assertEqual(status, 409)
        self.assertFalse((self.folder / "favorites-new.ini").exists())

    async def test_viewers_and_visitors_still_may_not_change_the_list(self):
        viewer = self.log_in("viewer")
        current = await self.version(viewer)
        before = self.path.read_bytes()
        for token in (viewer, None):
            for version in (current, "an old version"):
                for method, body in (
                    ("POST", {"file": "favorites.ini", "node": "28404", "version": version}),
                    ("DELETE", {"file": "favorites.ini", "node": "27339", "version": version}),
                ):
                    status, reply = await self.call(method, body, token)
                    self.assertEqual((status, reply), (401, {"error": "operator required"}), (method, token, version))
        self.assertEqual(self.path.read_bytes(), before)
