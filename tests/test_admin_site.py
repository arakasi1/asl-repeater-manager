"""Fork feature (Admin page, arakasi1/sm-elite#299): what the Site tab changes, who may, and what each leaves in the log."""

import unittest

from aiohttp import FormData
from aiohttp.test_utils import AioHTTPTestCase
from test_public_limited import LOGO, STOCK, SiteApp

from smelite.actions import DONE, REFUSED, ActionLog
from smelite.config import NodeConfig, load_settings
from smelite.server import (
    site_disconnect_first_set, site_theme_reset, site_theme_set, site_themes_add, site_themes_delete, site_themes_rename,
)

COLORS = {
    "bg": "#102030", "bg-raise": "#182838", "line": "#405060", "text": "#f0f4f8", "muted": "#b0bcc8", "accent": "#88ccee",
    "accent-ink": "#081018",
}
CLUB = {"id": "custom", "label": "Canyon Night", "colors": COLORS}


class SiteTab(SiteApp):
    """An admin sets the site up from the tab, and everyone's next page load has it."""

    async def get_application(self):
        app = await super().get_application()
        self.actions = self.engine.actions = ActionLog(self.engine.settings.data_dir / "actions.db")
        app.router.add_post("/api/site/theme", site_theme_set)
        app.router.add_post("/api/site/theme/reset", site_theme_reset)
        app.router.add_post("/api/site/themes", site_themes_add)
        app.router.add_post("/api/site/themes/{key}", site_themes_rename)
        app.router.add_delete("/api/site/themes/{key}", site_themes_delete)
        app.router.add_post("/api/site/disconnect-first", site_disconnect_first_set)
        self.tokens = {"": None, **{role: self.log_in(role) for role in ("viewer", "operator", "admin")}}
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.actions.close()

    async def change(self, method, path, body=None, role="admin"):
        token = self.tokens[role]
        if path == "/api/site/logo" and method == "POST":
            body = FormData()
            body.add_field("file", LOGO, filename="logo.png")
        kind = {"data": body} if isinstance(body, FormData) else {"json": body}
        response = await self.client.request(method, path, headers={"Cookie": f"smelite={token}"} if token else {}, **kind)
        return response.status, await response.json()

    def logged(self):
        return [(row["user"], row["action"], row["detail"]) for row in reversed(self.actions.recent(50)) if row["result"] == DONE]

    async def test_an_admin_changes_all_of_it_and_everyone_gets_it(self):
        status, reply = await self.change("POST", "/api/site/themes", {"theme": CLUB})
        self.assertEqual(status, 200, reply)
        key = reply["site_themes"][0]["key"]
        for method, path, body in (
            ("POST", f"/api/site/themes/{key}", {"label": "Mesa"}),
            ("POST", "/api/site/theme", {"theme": {**CLUB, "label": "Mesa", "key": key}}),
            ("POST", "/api/site/theme/reset", None),
            ("POST", "/api/site/logo", None),
            ("POST", "/api/site/disconnect-first", {"enabled": True}),
        ):
            status, reply = await self.change(method, path, body)
            self.assertEqual(status, 200, (path, reply))
        for public in ("read", "limited", "none"):
            for role, token in self.tokens.items():
                _, page = await self.ask("/api/bootstrap", public, token)
                got = (page["site_theme"]["label"], [theme["label"] for theme in page["site_themes"]], page["disconnect_first_default"])
                self.assertEqual(got, ("Mesa", ["Mesa"], True), (public, role))
                self.assertTrue({"theme_reset", "site_logo"} <= set(page), (public, role))
        for path in (f"/api/site/themes/{key}", "/api/site/logo"):
            self.assertEqual((await self.change("DELETE", path))[0], 200, path)
        await self.change("POST", "/api/site/disconnect-first", {"enabled": False})
        _, page = await self.ask("/api/bootstrap", "read")
        self.assertEqual((page["site_theme"], page["disconnect_first_default"]), (None, False))
        self.assertFalse({"site_themes", "site_logo"} & set(page))
        self.assertEqual(self.logged(), [
            ("admin", "add site theme", "Canyon Night"),
            ("admin", "rename site theme", "Mesa"),
            ("admin", "set site theme", "Mesa"),
            ("admin", "reset everyone's theme", "to the site default, Mesa"),
            ("admin", "upload site logo", "logo.png"),
            ("admin", "set disconnect first default", "on"),
            ("admin", "remove site theme", "Mesa (was the site default)"),
            ("admin", "remove site logo", ""),
            ("admin", "set disconnect first default", "off"),
        ])

    async def test_nobody_else_changes_any_of_it(self):
        _, reply = await self.change("POST", "/api/site/themes", {"theme": CLUB})
        key = reply["site_themes"][0]["key"]
        _, before = await self.ask("/api/bootstrap", "read")
        routes = (
            ("POST", "/api/site/theme", {"theme": {"id": "light"}}), ("POST", "/api/site/theme/reset", None),
            ("POST", "/api/site/themes", {"theme": {**CLUB, "label": "Other"}}), ("POST", f"/api/site/themes/{key}", {"label": "Other"}),
            ("DELETE", f"/api/site/themes/{key}", None), ("POST", "/api/site/logo", None), ("DELETE", "/api/site/logo", None),
            ("POST", "/api/site/disconnect-first", {"enabled": True}),
        )
        for role in ("", "viewer", "operator"):
            for method, path, body in routes:
                self.assertEqual((await self.change(method, path, body, role))[0], 401, (role, method, path))
        _, after = await self.ask("/api/bootstrap", "read")
        for name in ("site_theme", "site_themes", "disconnect_first_default"):
            self.assertEqual(after[name], before[name])
        self.assertFalse({"theme_reset", "site_logo"} & set(after))
        self.assertEqual(len(self.logged()), 1)
        refused = [row for row in self.actions.recent(50) if row["result"] == REFUSED and row["user"] == "operator"]
        self.assertEqual(len(refused), len(routes))


class HubSiteTabTests(SiteTab, AioHTTPTestCase):
    """A hub network."""


class NoRolesSiteTabTests(SiteTab, AioHTTPTestCase):
    """A site with no role keys, whose control bar starts with the Disconnect first set here."""

    def settings(self):
        settings = load_settings(STOCK)
        settings.nodes = [NodeConfig(node=node, host="demo", port=0, user="demo", password="") for node in ("1998", "1999")]
        return settings

    async def test_this_site_has_no_roles(self):
        self.assertFalse(self.engine.settings.has_roles())


if __name__ == "__main__":
    unittest.main()
