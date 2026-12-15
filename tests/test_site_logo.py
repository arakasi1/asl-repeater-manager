"""Fork feature (site logo, arakasi1/sm-elite#156): the site's own logo in the header, uploaded by an admin."""

import base64
import tempfile
import unittest
from pathlib import Path

from aiohttp import FormData, web
from aiohttp.test_utils import AioHTTPTestCase

from smelite import backup, site_logo
from smelite.astdb import NodeDirectory
from smelite.auth import AuthStore
from smelite.config import load_settings
from smelite.image_type import TYPES
from smelite.monitor import Engine
from smelite.server import bootstrap, forwarded, guard, headers, index, settings_restore
from smelite.site_logo_api import add_routes
from test_image_type import JPEG, PNG, WEBP

ROOT = Path(__file__).resolve().parent.parent
STOCK = ROOT / "config" / "smelite.ini"
HUB_DEMO = ROOT / "config" / "hub-demo" / "smelite.ini"
MEGABYTE = 1024 * 1024
INVALID = b"\xff\xfe not UTF-8"  # put in the database as text, which SQLite allows and then can't read back

SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
GIF = base64.b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")


class SiteLogoApp(AioHTTPTestCase):
    """The real middlewares and handlers on a site that isn't in demo mode, asked as each role and as a visitor."""

    CONFIG = STOCK

    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        data = Path(self.tmp.name)
        settings = load_settings(self.CONFIG)
        settings.demo = False
        settings.data_dir = data
        settings.sessions_enabled = False
        settings.admin_enabled = True  # for the settings restore
        self.auth = AuthStore(data / "smelite.db")
        self.engine = Engine(settings, auth=self.auth, directory=NodeDirectory(data / "astdb.txt", data / "private.txt", "", 15))
        self.logged = []
        self.engine.record = lambda user, action, **fields: self.logged.append((user, action, fields))
        self.tokens = {}
        for role in ("admin", "operator", "viewer"):
            self.auth.create_user(f"the-{role}", "long-password", role)
            self.tokens[role] = self.auth.create_session(self.auth.get_user(f"the-{role}"))
        app = web.Application(middlewares=[forwarded, headers, guard])
        app["engine"] = self.engine
        app.router.add_get("/", index)
        app.router.add_get("/api/bootstrap", bootstrap)
        app.router.add_post("/api/admin/settings-restore", settings_restore)
        add_routes(app)
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.auth.close()
        self.tmp.cleanup()

    def cookie(self, role):
        return {"Cookie": f"smelite={self.tokens[role]}"} if role else {}

    async def upload(self, data, role="admin", filename="logo.png", content_type="image/png"):
        form = FormData(quote_fields=False)  # a browser sends the name as it is
        form.add_field("file", data, filename=filename, content_type=content_type)
        response = await self.client.post("/api/site/logo", data=form, headers=self.cookie(role))
        return response.status, await response.json()

    async def remove(self, role="admin"):
        response = await self.client.delete("/api/site/logo", headers=self.cookie(role))
        return response.status, await response.json()

    async def startup(self, role=None):
        response = await self.client.get("/api/bootstrap", headers=self.cookie(role))
        self.assertEqual(response.status, 200)
        return await response.json()

    async def logo(self, role=None):
        """The logo as the page loads it: its status, type and bytes."""
        version = (await self.startup(role)).get("site_logo", "none")
        response = await self.client.get(f"/site/logo?v={version}", headers=self.cookie(role))
        return response.status, response.content_type, await response.read()


    async def restore(self, **settings):
        """Restore this site's accounts from a backup whose settings were changed by hand."""
        changed = AuthStore(Path(self.tmp.name) / "changed.db")
        changed.restore_from(self.auth.path)
        for key, value in settings.items():
            as_text = "CAST(? AS TEXT)" if value is INVALID else "?"
            changed._db.execute(f"INSERT OR REPLACE INTO settings (key, value) VALUES (?, {as_text})", (key, value))
        changed._db.commit()
        blob = backup.create(self.engine.settings.config_dir, {"smelite.db": changed}, "0.0.1", "node-a")
        changed.close()
        form = FormData({"password": "long-password", "parts": "accounts"})
        form.add_field("file", blob, filename="backup.tar.gz")
        response = await self.client.post("/api/admin/settings-restore", data=form, headers=self.cookie("admin"))
        self.assertEqual(response.status, 200, await response.text())
        self.tokens = {role: self.auth.create_session(self.auth.get_user(f"the-{role}")) for role in self.tokens}


class SiteLogoTests(SiteLogoApp):
    async def test_an_uploaded_logo_is_served_to_a_visitor_with_its_own_type(self):
        for data, kind in ((PNG, "image/png"), (JPEG, "image/jpeg"), (WEBP, "image/webp")):
            status, reply = await self.upload(data)
            self.assertEqual(status, 200, reply)
            self.assertEqual(await self.logo(), (200, kind, data))

    async def test_a_replaced_logo_has_a_new_version_so_the_next_load_shows_it(self):
        _, first = await self.upload(PNG)
        _, second = await self.upload(WEBP)
        self.assertNotEqual(first["site_logo"], second["site_logo"])
        self.assertEqual((await self.startup())["site_logo"], second["site_logo"])
        self.assertEqual(await self.logo(), (200, "image/webp", WEBP))

    async def test_a_removed_logo_is_gone(self):
        await self.upload(PNG)
        self.assertEqual(await self.remove(), (200, {"site_logo": None}))
        self.assertNotIn("site_logo", await self.startup())
        self.assertEqual((await self.logo())[0], 404)
        status, reply = await self.remove()
        self.assertEqual((status, reply), (404, {"error": "the site has no logo"}))

    async def test_only_an_admin_may_upload_replace_or_remove(self):
        for role in ("operator", "viewer", None):
            self.assertEqual(await self.upload(PNG, role), (401, {"error": "admin required"}), role)
        self.assertNotIn("site_logo", await self.startup())
        await self.upload(PNG)
        for role in ("operator", "viewer", None):
            self.assertEqual((await self.upload(WEBP, role))[0], 401, role)
            self.assertEqual((await self.remove(role))[0], 401, role)
        self.assertEqual(await self.logo(), (200, "image/png", PNG))

    async def test_a_file_is_judged_by_its_content_not_its_name_or_sent_type(self):
        for data in (SVG, GIF, b"\xff\xd8\xff" + SVG, PNG[:16], b""):  # test_image_type.py has more
            status, reply = await self.upload(data, filename="logo.png", content_type="image/png")
            self.assertEqual(status, 400, data)
            self.assertIn("PNG, JPEG or WebP image of at most 1 MB", reply["error"])
        self.assertNotIn("site_logo", await self.startup())
        self.assertEqual((await self.upload(PNG, filename="logo.svg", content_type="image/svg+xml"))[0], 200)
        self.assertEqual(await self.logo(), (200, "image/png", PNG))

    async def test_a_logo_may_be_one_megabyte_and_no_more(self):
        await self.upload(WEBP)
        status, reply = await self.upload(PNG + b"\x00" * (MEGABYTE - len(PNG) + 1))
        self.assertEqual(status, 400)
        self.assertIn("PNG, JPEG or WebP image of at most 1 MB", reply["error"])
        self.assertEqual(await self.logo(), (200, "image/webp", WEBP))
        largest = PNG + b"\x00" * (MEGABYTE - len(PNG))
        self.assertEqual((await self.upload(largest))[0], 200)
        self.assertEqual(await self.logo(), (200, "image/png", largest))

    async def test_reading_stops_at_the_limit(self):
        # An admin's browser may send any amount; what is past the limit is never taken in.
        sent = 0

        async def endless():
            nonlocal sent
            yield b'--x\r\nContent-Disposition: form-data; name="file"; filename="a.png"\r\n\r\n' + PNG
            while sent < 64 * MEGABYTE:
                sent += 65536
                yield b"\x00" * 65536

        response = await self.client.post("/api/site/logo", data=endless(), headers={
            **self.cookie("admin"), "Content-Type": "multipart/form-data; boundary=x"})
        self.assertEqual(response.status, 400)
        self.assertLess(sent, 32 * MEGABYTE)

    async def test_a_request_without_a_file_is_refused(self):
        response = await self.client.post("/api/site/logo", json={"file": "x"}, headers=self.cookie("admin"))
        self.assertEqual(response.status, 400)
        form = FormData({"note": "x"})
        form.add_field("other", b"x", filename="x.png")
        response = await self.client.post("/api/site/logo", data=form, headers=self.cookie("admin"))
        self.assertEqual(response.status, 400)

    async def test_every_change_and_refusal_is_in_the_action_log_by_name(self):
        await self.upload(PNG, filename="our logo.png")
        await self.upload(WEBP, filename="new.webp")
        await self.upload(SVG, "operator")
        await self.upload(SVG)
        await self.remove()
        self.assertEqual([(user, action, fields.get("result", "done")) for user, action, fields in self.logged], [
            ("the-admin", "upload site logo", "done"),
            ("the-admin", "replace site logo", "done"),
            ("the-operator", "upload site logo", "refused"),
            ("the-admin", "upload site logo", "refused"),
            ("the-admin", "remove site logo", "done"),
        ])
        self.assertEqual(self.logged[0][2]["detail"], "our logo.png")

    async def test_the_logo_is_sent_with_nosniff(self):
        await self.upload(PNG)
        response = await self.client.get("/site/logo")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")

    async def test_a_stored_file_that_isnt_an_allowed_image_is_never_served(self):
        # A restored backup's settings were never checked.
        await self.upload(PNG)
        for stored in (base64.b64encode(SVG).decode(), base64.b64encode(PNG + bytes(MEGABYTE)).decode(), "%%%", "é", "", b"\x89PNG", INVALID):
            await self.restore(site_logo_image=stored)
            self.assertEqual((await self.logo())[0], 404, stored[:20])
        self.assertEqual((await self.upload(PNG))[0], 200)
        self.assertEqual(await self.logo(), (200, "image/png", PNG))

    async def test_a_stored_version_that_isnt_one_reads_as_no_logo(self):
        await self.upload(PNG)
        for stored in ('"><script>', "", "0123456789ab\n", b"0123456789ab", b"\xff\x00", INVALID):
            await self.restore(site_logo=stored)
            for role in ("admin", None):
                self.assertNotIn("site_logo", await self.startup(role), stored)
            self.assertEqual((await self.client.get("/site/logo")).status, 404, stored)
            self.assertEqual((await self.remove())[0], 404, stored)
        _, reply = await self.upload(WEBP)
        self.assertEqual((await self.startup())["site_logo"], reply["site_logo"])


class NoLogoTests(SiteLogoApp):
    """A site with no logo is today's, here with no node roles."""

    async def test_the_startup_data_and_page_carry_no_logo(self):
        for role in ("admin", None):
            self.assertNotIn("site_logo", await self.startup(role))
        self.assertEqual((await self.client.get("/site/logo")).status, 404)
        page = await (await self.client.get("/")).text()
        brand = page.split('<div class="brand">', 1)[1].split("<h1", 1)[0]
        self.assertEqual(brand.split(), '<span id="tx-dot" class="tx-dot" aria-hidden="true"></span> <div>'.split())


class NoLogoHubTests(NoLogoTests):
    """The same on a hub network, whose nodes have roles."""

    CONFIG = HUB_DEMO


class LogoRulesTests(unittest.TestCase):
    """What a logo may be is written in the server, the script and the page: the three say the same."""

    def test_the_page_names_the_servers_limit_and_types(self):
        script, page = ((ROOT / "web" / name).read_text(encoding="utf-8") for name in ("js/site-logo.js", "index.html"))
        self.assertEqual(site_logo.MAX_BYTES, MEGABYTE)
        self.assertIn("const SITE_LOGO_MAX = 1024 * 1024;", script)
        self.assertIn(f'const SITE_LOGO_ALLOWED = "{site_logo.ALLOWED}";', script)
        self.assertEqual(site_logo.ALLOWED, "use a PNG, JPEG or WebP image of at most 1 MB")
        self.assertIn("A PNG, JPEG or WebP image of at most 1 MB", page)
        self.assertIn(f'id="site-logo-file" accept="{",".join(TYPES)}"', page)


if __name__ == "__main__":
    unittest.main()
