"""Site tag colours (fork feature, arakasi1/sm-elite#101), through the settings file and the HTTP app.

``[site] site_tag_colors = TAG:#rrggbb, ...`` gives a site tag (the site's own
``site_tag`` or a partner's ``operator`` tag) a colour on the page. The startup
data carries the colours of the tags its nodes carry, and has no key at all
without the setting. What someone who isn't logged in gets under
``public = limited`` is in test_public_limited.py.
"""

import tempfile
import unittest
from pathlib import Path

from smelite.config import load_settings
import test_link_classes as link_classes
from test_link_classes import HUB_DEMO, ClassApp


class SettingTests(unittest.TestCase):
    def load(self, value):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "smelite.ini"
            path.write_text(f"[site]\nsite_tag_colors = {value}\n", encoding="utf-8")
            return load_settings(path).site_tag_colors

    def test_tags_and_colours_short_ones_spelled_out(self):
        self.assertEqual(self.load(" HDC:#2A6 ,VRA : #c0632b "), {"HDC": "#22aa66", "VRA": "#c0632b"})

    def test_bad_entries_are_ignored_with_a_warning_and_the_good_ones_kept(self):
        with self.assertLogs("smelite", "WARNING") as logs:
            colors = self.load("HDC:#2a6, VRA:red, :#123456, NOCOLON, ABC:#12345, XYZ:#1234567")
        self.assertEqual(colors, {"HDC": "#22aa66"})
        self.assertEqual(len(logs.output), 5)

    def test_off_when_unset(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "smelite.ini"
            path.write_text("[site]\ntitle = Demo\n", encoding="utf-8")
            self.assertEqual(load_settings(path).site_tag_colors, {})


def coloured(settings, colors):
    settings.site_tag = "HDC"
    settings.site_tag_colors = colors
    return settings


class StartupDataTests(ClassApp):
    """The hub demo's nodes: ours carry the site tag HDC, the partner's VRA."""

    SESSIONS = False

    def settings(self):
        return coloured(load_settings(HUB_DEMO), {"HDC": "#22aa66", "VRA": "#c0632b", "XYZ": "#123456"})

    async def test_carries_the_colours_of_the_tags_on_its_nodes(self):
        startup = await self.get("/api/bootstrap")
        # XYZ is on no node, so it isn't sent.
        self.assertEqual(startup["site_tag_colors"], {"HDC": "#22aa66", "VRA": "#c0632b"})

    async def test_every_login_role_gets_the_same_colours(self):
        for role in ("viewer", "operator", "admin"):
            startup = await self.get("/api/bootstrap", token=self.log_in(role))
            self.assertEqual(startup["site_tag_colors"], {"HDC": "#22aa66", "VRA": "#c0632b"}, role)


class UnsetTests(ClassApp):
    """Without the setting, the startup data has no colours key."""

    SESSIONS = False

    def settings(self):
        return coloured(load_settings(HUB_DEMO), {})

    async def test_no_key_without_the_setting(self):
        self.assertNotIn("site_tag_colors", await self.get("/api/bootstrap"))


class UnusedTests(ClassApp):
    """Colours only for tags no node carries: nothing to send, so no key."""

    SESSIONS = False

    def settings(self):
        return coloured(load_settings(HUB_DEMO), {"XYZ": "#123456"})

    async def test_no_key_when_no_node_carries_a_coloured_tag(self):
        self.assertNotIn("site_tag_colors", await self.get("/api/bootstrap"))


class NoRolesTests(ClassApp):
    """A site with no role keys shows no tags, so it gets no colours and its startup data is unchanged."""

    SESSIONS = False

    def settings(self):
        return coloured(link_classes.NoRolesTests.settings(self), {"HDC": "#22aa66"})

    async def test_no_colours_on_a_site_without_roles(self):
        startup = await self.get("/api/bootstrap")
        self.assertFalse(startup["network"])
        self.assertNotIn("site_tag_colors", startup)


if __name__ == "__main__":
    unittest.main()
