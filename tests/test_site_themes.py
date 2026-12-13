"""Fork feature (site themes, arakasi1/sm-elite#108): the site's own custom themes, kept beside the default."""

import json
import tempfile
import unittest
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase

from smelite import site_themes, themes
from smelite.astdb import NodeDirectory
from smelite.auth import AuthStore
from smelite.config import load_settings
from smelite.monitor import Engine
from smelite.server import bootstrap, forwarded, guard, headers, site_theme_set
from smelite.server import site_themes_add, site_themes_delete, site_themes_rename

STOCK = Path(__file__).resolve().parent.parent / "config" / "smelite.ini"
HUB_DEMO = Path(__file__).resolve().parent.parent / "config" / "hub-demo" / "smelite.ini"


def colors(bg):
    """A full custom theme's colors on the given page background."""
    return {**{key: "#c0c0c0" for key in themes.COLOR_KEYS}, "bg": bg}


NIGHT = {"id": "custom", "label": "Club Night", "colors": colors("#101820"), "font": "Club Sans"}
DAY = {"id": "custom", "label": "Club Day", "colors": colors("#f0f0e8")}


class SiteThemeApp(AioHTTPTestCase):
    """The real middlewares and handlers on a site that isn't in demo mode, asked as an admin and as a visitor."""

    CONFIG = STOCK

    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        data = Path(self.tmp.name)
        settings = load_settings(self.CONFIG)
        settings.demo = False
        settings.data_dir = data
        settings.sessions_enabled = False
        self.auth = AuthStore(data / "smelite.db")
        self.engine = Engine(settings, auth=self.auth, directory=NodeDirectory(data / "astdb.txt", data / "private.txt", "", 15))
        self.auth.create_user("ada", "long-password", "admin")
        self.auth.create_user("op", "long-password", "operator")
        self.admin = self.auth.create_session(self.auth.get_user("ada"))
        self.operator = self.auth.create_session(self.auth.get_user("op"))
        app = web.Application(middlewares=[forwarded, headers, guard])
        app["engine"] = self.engine
        app.router.add_get("/api/bootstrap", bootstrap)
        app.router.add_post("/api/site/theme", site_theme_set)
        app.router.add_post("/api/site/themes", site_themes_add)
        app.router.add_post("/api/site/themes/{key}", site_themes_rename)
        app.router.add_delete("/api/site/themes/{key}", site_themes_delete)
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.auth.close()
        self.tmp.cleanup()

    async def call(self, method, path, body=None, token=None):
        token = self.admin if token is None else token
        response = await self.client.request(method, path, json=body, headers={"Cookie": f"smelite={token}"} if token else {})
        return response.status, await response.json()

    async def add(self, theme):
        status, reply = await self.call("POST", "/api/site/themes", {"theme": theme})
        self.assertEqual(status, 200, reply)
        return next(item for item in reply["site_themes"] if item["label"] == theme["label"])

    async def make_default(self, theme):
        status, reply = await self.call("POST", "/api/site/theme", {"theme": theme})
        self.assertEqual(status, 200, reply)
        return reply

    async def visitor(self):
        status, reply = await self.call("GET", "/api/bootstrap", token="")
        self.assertEqual(status, 200)
        return reply

    def labels(self, reply):
        return [item["label"] for item in reply.get("site_themes", [])]


class SiteThemeListTests(SiteThemeApp):
    async def test_the_list_survives_making_a_built_in_theme_the_default(self):
        await self.add(NIGHT)
        day = await self.add(DAY)
        await self.make_default({"id": "custom", **day})
        self.assertEqual((await self.visitor())["site_theme"]["label"], "Club Day")
        await self.make_default({"id": "light"})
        reply = await self.visitor()
        self.assertEqual(reply["site_theme"], {"id": "light"})
        self.assertEqual(self.labels(reply), ["Club Night", "Club Day"])
        night = reply["site_themes"][0]
        self.assertEqual((night["colors"]["bg"], night["font"]), ("#101820", "Club Sans"))

    async def test_a_custom_default_from_before_the_list_becomes_its_first_entry(self):
        # An upgraded site, or a default written on the server by hand, as AuthStore.set_setting does.
        self.auth.set_setting("theme", json.dumps(themes.clean(NIGHT)))
        await self.add(DAY)
        before = await self.visitor()
        self.assertEqual(self.labels(before), ["Club Night", "Club Day"])
        self.assertEqual(before["site_theme"]["label"], "Club Night")
        await self.make_default({"id": "dark"})
        after = await self.visitor()
        self.assertEqual(after["site_theme"], {"id": "dark"})
        self.assertEqual(after["site_themes"], before["site_themes"])  # keys too, so a browser's pick still holds

    async def test_an_upgraded_custom_default_is_kept_when_the_default_is_cleared(self):
        self.auth.set_setting("theme", json.dumps(themes.clean(NIGHT)))
        self.assertEqual(self.labels(await self.visitor()), ["Club Night"])
        await self.make_default(None)
        reply = await self.visitor()
        self.assertIsNone(reply["site_theme"])
        self.assertEqual(self.labels(reply), ["Club Night"])

    async def test_a_browsers_custom_theme_made_the_default_joins_the_list(self):
        reply = await self.make_default(DAY)
        self.assertEqual(self.labels(reply), ["Club Day"])
        self.assertEqual(reply["site_theme"]["key"], reply["site_themes"][0]["key"])
        await self.make_default({"id": "light"})
        self.assertEqual(self.labels(await self.visitor()), ["Club Day"])

    async def test_adding_the_same_theme_twice_keeps_one(self):
        first = await self.add(NIGHT)
        second = await self.add(NIGHT)
        self.assertEqual(first["key"], second["key"])
        self.assertEqual(self.labels(await self.visitor()), ["Club Night"])

    async def test_renaming_the_default_renames_it_everywhere(self):
        night = await self.add(NIGHT)
        await self.make_default({"id": "custom", **night})
        status, reply = await self.call("POST", f"/api/site/themes/{night['key']}", {"label": "  Club   Evening "})
        self.assertEqual(status, 200, reply)
        reply = await self.visitor()
        self.assertEqual(self.labels(reply), ["Club Evening"])
        self.assertEqual((reply["site_theme"]["label"], reply["site_theme"]["key"]), ("Club Evening", night["key"]))
        self.assertEqual(reply["site_themes"][0]["key"], night["key"])

    async def test_removing_a_theme_that_isnt_the_default_leaves_the_default(self):
        night = await self.add(NIGHT)
        await self.make_default({"id": "seafoam"})
        status, reply = await self.call("DELETE", f"/api/site/themes/{night['key']}")
        self.assertEqual(status, 200, reply)
        reply = await self.visitor()
        self.assertEqual((reply["site_theme"], self.labels(reply)), ({"id": "seafoam"}, []))
        self.assertNotIn("site_themes", reply)

    async def test_removing_the_default_puts_the_stock_theme_back(self):
        night = await self.add(NIGHT)
        await self.add(DAY)
        await self.make_default({"id": "custom", **night})
        status, reply = await self.call("DELETE", f"/api/site/themes/{night['key']}")
        self.assertEqual(status, 200, reply)
        self.assertIsNone(reply["site_theme"])
        reply = await self.visitor()
        self.assertIsNone(reply["site_theme"])
        self.assertEqual(self.labels(reply), ["Club Day"])
        self.assertIsNone(self.auth.get_setting("theme"))

    async def test_removing_a_default_from_before_the_list_puts_the_stock_theme_back(self):
        self.auth.set_setting("theme", json.dumps(themes.clean(NIGHT)))
        night = (await self.visitor())["site_themes"][0]
        status, reply = await self.call("DELETE", f"/api/site/themes/{night['key']}")
        self.assertEqual(status, 200, reply)
        self.assertIsNone(reply["site_theme"])
        self.assertNotIn("site_themes", await self.visitor())
        self.assertIsNone(self.auth.get_setting("theme"))

    async def test_an_unknown_theme_is_not_found(self):
        self.assertEqual((await self.call("DELETE", "/api/site/themes/abc123"))[0], 404)
        self.assertEqual((await self.call("POST", "/api/site/themes/abc123", {"label": "X"}))[0], 404)

    async def test_the_list_has_a_cap(self):
        for at in range(site_themes.MAX_THEMES):
            await self.add({"id": "custom", "label": f"Theme {at}", "colors": colors(f"#0000{at:02x}")})
        extra = {"id": "custom", "label": "One too many", "colors": colors("#ff0000")}
        status, reply = await self.call("POST", "/api/site/themes", {"theme": extra})
        self.assertEqual(status, 400)
        self.assertIn("at most", reply["error"])
        self.assertEqual((await self.call("POST", "/api/site/theme", {"theme": extra}))[0], 400)
        reply = await self.visitor()
        self.assertEqual(len(reply["site_themes"]), site_themes.MAX_THEMES)
        self.assertIsNone(reply["site_theme"])

    async def fill(self):
        """The site's themes, full."""
        for at in range(site_themes.MAX_THEMES):
            await self.add({"id": "custom", "label": f"Theme {at}", "colors": colors(f"#0000{at:02x}")})

    def stored_count(self):
        return len(json.loads(self.auth.get_setting(site_themes.SETTING) or "[]"))

    async def test_a_default_written_by_hand_on_a_full_list_is_never_lost(self):
        await self.fill()
        self.auth.set_setting("theme", json.dumps(themes.clean(NIGHT)))
        reply = await self.visitor()
        self.assertEqual(reply["site_theme"]["label"], "Club Night")
        self.assertEqual(len(reply["site_themes"]), site_themes.MAX_THEMES)
        # It isn't in the list and there's no room for it, so changing the default would lose it: refused.
        for other in ({"id": "light"}, None, {"id": "custom", **reply["site_themes"][3]}):
            status, refused = await self.call("POST", "/api/site/theme", {"theme": other})
            self.assertEqual(status, 400, other)
            self.assertIn("Club Night", refused["error"])
        self.assertEqual((await self.visitor())["site_theme"]["label"], "Club Night")
        # Renaming another theme still works and stores no more than the cap.
        first = reply["site_themes"][0]
        self.assertEqual((await self.call("POST", f"/api/site/themes/{first['key']}", {"label": "Renamed"}))[0], 200)
        self.assertEqual(self.stored_count(), site_themes.MAX_THEMES)
        # Removing one makes room: the default joins the list, and then the default can change.
        self.assertEqual((await self.call("DELETE", f"/api/site/themes/{first['key']}"))[0], 200)
        self.assertEqual(self.labels(await self.visitor())[0], "Club Night")
        await self.make_default({"id": "light"})
        reply = await self.visitor()
        self.assertEqual(reply["site_theme"], {"id": "light"})
        self.assertEqual((len(reply["site_themes"]), reply["site_themes"][0]["label"]), (site_themes.MAX_THEMES, "Club Night"))
        self.assertEqual(self.stored_count(), site_themes.MAX_THEMES)

    async def test_a_long_list_written_by_hand_is_read_only_up_to_the_cap(self):
        entries = [{"key": f"k{at}", "label": f"Theme {at}", "colors": colors("#101010")} for at in range(500)]
        self.auth.set_setting(site_themes.SETTING, json.dumps([entries[0], entries[0], *entries]))
        reply = await self.visitor()
        self.assertLessEqual(len(reply["site_themes"]), site_themes.MAX_THEMES)
        self.assertEqual(self.labels(reply)[:2], ["Theme 0", "Theme 1"])
        await self.make_default({"id": "light"})
        self.assertLessEqual(self.stored_count(), site_themes.MAX_THEMES)

    async def test_only_custom_themes_with_good_colors_are_added(self):
        for bad in ({"id": "light"}, None, {"id": "custom", "label": "X", "colors": {**colors("#000000"), "text": "red"}}):
            self.assertEqual((await self.call("POST", "/api/site/themes", {"theme": bad}))[0], 400, bad)
        self.assertNotIn("site_themes", await self.visitor())

    async def test_only_admins_change_the_list(self):
        night = await self.add(NIGHT)
        for token in (self.operator, ""):
            self.assertEqual((await self.call("POST", "/api/site/themes", {"theme": DAY}, token=token))[0], 401)
            self.assertEqual((await self.call("POST", f"/api/site/themes/{night['key']}", {"label": "X"}, token=token))[0], 401)
            self.assertEqual((await self.call("DELETE", f"/api/site/themes/{night['key']}", token=token))[0], 401)
        self.assertEqual(self.labels(await self.visitor()), ["Club Night"])

    async def test_a_bad_stored_entry_is_dropped_on_its_own(self):
        await self.add(NIGHT)
        saved = json.loads(self.auth.get_setting(site_themes.SETTING))
        self.auth.set_setting(site_themes.SETTING, json.dumps([{"key": "zz", "label": "Broken", "colors": {}}, *saved]))
        self.assertEqual(self.labels(await self.visitor()), ["Club Night"])

    async def test_a_site_without_themes_gets_no_list(self):
        reply = await self.visitor()
        self.assertNotIn("site_themes", reply)
        self.assertIsNone(reply["site_theme"])


if __name__ == "__main__":
    unittest.main()
