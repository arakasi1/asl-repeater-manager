import itertools
import json
import math
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase

from smelite import themes
from smelite.auth import AuthStore
from smelite.server import site_disconnect_first_set, site_theme_set

THEME_JS = Path(__file__).resolve().parent.parent / "web" / "js" / "theme.js"
COLORS = {key: "#123abc" for key in themes.COLOR_KEYS}


class CleanTests(unittest.TestCase):
    def test_built_in_and_custom_themes(self):
        self.assertIsNone(themes.clean(None))
        self.assertEqual(themes.clean({"id": "seafoam", "colors": {"bg": "x"}}), {"id": "seafoam"})
        custom = themes.clean({"id": "custom", "label": "  Club   colors ", "colors": {**COLORS, "bg": "#ABCDEF", "extra": "#000000"}})
        self.assertEqual(custom["label"], "Club colors")
        self.assertEqual(custom["colors"]["bg"], "#abcdef")
        self.assertNotIn("extra", custom["colors"])

    def test_bad_themes_are_refused(self):
        for bad in ("dark", {"id": "rainbow"}, {"id": "custom", "colors": {**COLORS, "text": "red"}},
                    {"id": "custom", "colors": {**COLORS, "bg": "#fff;}body{"}}):
            with self.assertRaises(ValueError, msg=bad):
                themes.clean(bad)

    def test_missing_status_colors_use_defaults(self):
        colors = {key: value for key, value in COLORS.items() if key != "keyed"}
        cleaned = themes.clean({"id": "custom", "label": "Club", "colors": colors})
        self.assertEqual(cleaned["colors"]["keyed"], themes.DEFAULT_COLORS["keyed"])
        self.assertEqual(cleaned["colors"]["bg"], COLORS["bg"])

    def test_custom_theme_carries_a_font(self):
        cleaned = themes.clean({"id": "custom", "label": "Club", "colors": COLORS, "font": "  Open   Sans "})
        self.assertEqual(cleaned["font"], "Open Sans")
        self.assertNotIn("font", themes.clean({"id": "custom", "label": "Club", "colors": COLORS, "font": " "}))
        self.assertNotIn("font", themes.clean({"id": "custom", "label": "Club", "colors": COLORS}))
        self.assertEqual(themes.clean({"id": "light", "font": "Open Sans"}), {"id": "light"})

    def test_bad_fonts_are_refused(self):
        # The name lands in a CSS font-family list, so anything but a plain family name is refused.
        for bad in ('Open Sans"; } body { x', "url(https://fonts.example/x)", "Sans;", "A" * 61, ["Open Sans"]):
            with self.assertRaises(ValueError, msg=bad):
                themes.clean({"id": "custom", "label": "Club", "colors": COLORS, "font": bad})

    def test_a_custom_theme_keeps_its_saved_colors(self):
        # arakasi1/sm-elite#157: retuning the built-in themes leaves a saved custom theme alone, also one copied from
        # an older Dark, whose colors are closer together than the built-in themes' may be.
        old_dark = {"local": "#f9b13e", "network": "#6dbbe8", "telemetry": "#b8a8d8", "playback": "#b8a8d8",
                    "linked": "#74c692", "keyed": "#f9b13e", "heat": "#e488be", "danger": "#f26a64", "warn": "#e3cc4a"}
        saved = {**COLORS, **old_dark}
        self.assertEqual(themes.clean({"id": "custom", "label": "Club", "colors": saved})["colors"], saved)

    def test_matches_the_browser_side(self):
        source = THEME_JS.read_text(encoding="utf-8")
        built_in = re.findall(r'^\s+id: "([a-z-]+)", label:', source, re.M)
        self.assertEqual(tuple(built_in), themes.BUILT_IN)
        keys = re.findall(r'\{ key: "([a-z-]+)", label:', source)
        self.assertEqual(sorted(keys), sorted(themes.COLOR_KEYS))
        font = re.search(r"^const THEME_FONT = /\^(.+)\$/;$", source, re.M)
        self.assertEqual(font.group(1), themes.FONT.pattern)


_COLOR = r'("[a-z-]+"|[a-z]+): "(#[0-9a-f]{6})"'
# Fork feature (status colors apart): the colors that each mean one state. keyed is local and playback is telemetry.
STATUS = ("local", "network", "telemetry", "linked", "heat", "danger", "warn")
MIN_DISTANCE = 12
# Fork feature (link class colors): the link class tags' colors.
CLASSES = ("class-club", "class-member", "class-partner", "class-linked", "class-visitor")


def _built_in_colors(theme_id: str) -> dict[str, str]:
    source = THEME_JS.read_text(encoding="utf-8")
    block = re.search(rf'id: "{theme_id}", label: "[^"]+",\s*colors: \{{(.*?)\}},', source, re.S).group(1)
    colors = {}
    if "...STOCK_STATUS" in block:
        stock = re.search(r"^const STOCK_STATUS = \{(.*?)\};", source, re.S | re.M).group(1)
        colors.update((key.strip('"'), value) for key, value in re.findall(_COLOR, stock))
    colors.update((key.strip('"'), value) for key, value in re.findall(_COLOR, block))
    return colors


def _luminance(color: str) -> float:
    channels = []
    for at in (1, 3, 5):
        value = int(color[at:at + 2], 16) / 255
        channels.append(value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def _contrast(a: str, b: str) -> float:
    light, dark = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def _oklab(color: str) -> tuple[float, float, float]:
    """OKLab coordinates of a #rrggbb color (https://bottosson.github.io/posts/oklab/)."""
    r, g, b = (
        value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
        for value in (int(color[at:at + 2], 16) / 255 for at in (1, 3, 5))
    )
    long = math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
    medium = math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
    short = math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
    return (
        0.2104542553 * long + 0.7936177850 * medium - 0.0040720468 * short,
        1.9779984951 * long - 2.4285922050 * medium + 0.4505937099 * short,
        0.0259040371 * long + 0.7827717662 * medium - 0.8086757660 * short,
    )


def _distance(a: str, b: str) -> float:
    """How far apart two colors look: Euclidean distance in OKLab x 100, so black to white is 100."""
    return 100 * math.dist(_oklab(a), _oklab(b))


def _tint(color: str, percent: int, base: str) -> str:
    """CSS color-mix(in srgb, color percent%, base)."""
    mixed = [
        round(int(color[at:at + 2], 16) * percent / 100 + int(base[at:at + 2], 16) * (100 - percent) / 100)
        for at in (1, 3, 5)
    ]
    return "#" + "".join(f"{value:02x}" for value in mixed)


class BuiltInThemeTests(unittest.TestCase):
    """Fork feature (graphite palette): every built-in theme meets WCAG AA where app.css uses its colors."""

    def test_has_every_color(self):
        for theme_id in themes.BUILT_IN:
            self.assertEqual(sorted(_built_in_colors(theme_id)), sorted(themes.COLOR_KEYS), theme_id)

    def test_text_meets_aa(self):
        for theme_id in themes.BUILT_IN:
            c = _built_in_colors(theme_id)
            pairs = [
                ("text", c["text"], c["bg"]), ("text on panels", c["text"], c["bg-raise"]),
                ("secondary text", c["muted"], c["bg-raise"]), ("secondary text on page", c["muted"], c["bg"]),
                ("button text", c["accent-ink"], c["accent"]), ("links", c["accent"], c["bg-raise"]),
            ]
            # Status colors are text on panels and on the page (the key), and on their own tint in the transmit
            # banner, the lamps and keyed rows (app.css: 16% of --keyed over the panel).
            for key in ("local", "network", "telemetry", "playback", "linked", "keyed", "danger", "heat", "warn", *CLASSES):
                pairs.append((key, c[key], c["bg-raise"]))
                pairs.append((f"{key} on page", c[key], c["bg"]))
            for key in ("local", "network", "telemetry", "playback", "keyed"):
                pairs.append((f"{key} banner", c[key], _tint(c[key], 22, c["bg"])))
            pairs.append(("keyed row", c["keyed"], _tint(c["keyed"], 16, c["bg-raise"])))
            # theme.js picks near-black or white ink for text on --danger, whichever reads better.
            ink = max(("#111111", "#ffffff"), key=lambda color: _contrast(color, c["danger"]))
            pairs.append(("danger button text", ink, c["danger"]))
            for name, fore, back in pairs:
                self.assertGreaterEqual(_contrast(fore, back), 4.5, f"{theme_id}: {name}")
            self.assertGreaterEqual(_contrast(c["idle"], c["bg-raise"]), 3, f"{theme_id}: idle lamp")

    def test_tags_and_favorite_rows_meet_aa(self):
        # Fork feature (link class colors, arakasi1/sm-elite#101): network.css draws RF in (--local), app (--network) and
        # each link class tag in its color over a 10% fill of it, on panels, the page and favorite rows (8% --heat
        # over the panel); on talking rows (16% --keyed over the panel) and the on-air line (18% --keyed over the page)
        # without the fill. A favorite row's name is --heat, beside the row's text and secondary text.
        for theme_id in themes.BUILT_IN:
            c = _built_in_colors(theme_id)
            favorite = _tint(c["heat"], 8, c["bg-raise"])
            for key in ("local", "network", *CLASSES):
                grounds = {
                    "panel": _tint(c[key], 10, c["bg-raise"]), "page": _tint(c[key], 10, c["bg"]),
                    "favorite row": _tint(c[key], 10, favorite),
                    "talking row": _tint(c["keyed"], 16, c["bg-raise"]), "on-air line": _tint(c["keyed"], 18, c["bg"]),
                }
                for ground, back in grounds.items():
                    self.assertGreaterEqual(_contrast(c[key], back), 4.5, f"{theme_id}: {key} tag on {ground}")
            for key in ("heat", "text", "muted"):
                self.assertGreaterEqual(_contrast(c[key], favorite), 4.5, f"{theme_id}: {key} on a favorite row")

    def test_the_network_maps_lines_show_at_rest(self):
        # Fork feature (network map, arakasi1/sm-elite#187): netmap.css draws a link in --muted, the line between two
        # joined hubs in 70% --text and one to a far branch in 75% --muted, over the map's background, --bg.
        for theme_id in themes.BUILT_IN:
            c = _built_in_colors(theme_id)
            lines = {"link": c["muted"], "join": _tint(c["text"], 70, c["bg"]), "branch": _tint(c["muted"], 75, c["bg"])}
            for name, color in lines.items():
                self.assertGreaterEqual(_contrast(color, c["bg"]), 3, f"{theme_id}: {name}")

    def test_on_the_air_is_one_color(self):
        for theme_id in themes.BUILT_IN:
            c = _built_in_colors(theme_id)
            self.assertEqual(c["keyed"], c["local"], theme_id)
            # Favorite activity isn't an error, and machine audio is one quiet color.
            self.assertNotEqual(c["heat"], c["danger"], theme_id)
            self.assertEqual(c["telemetry"], c["playback"], theme_id)

    def test_no_two_status_colors_are_close(self):
        # Fork feature (status colors apart, arakasi1/sm-elite#157): unrounded, so 11.99 fails.
        self.assertAlmostEqual(_distance("#000000", "#ffffff"), 100, places=3)
        for theme_id in themes.BUILT_IN:
            c = _built_in_colors(theme_id)
            for a, b in itertools.combinations(STATUS, 2):
                with self.subTest(theme=theme_id, pair=f"{a}/{b}"):
                    self.assertGreaterEqual(_distance(c[a], c[b]), MIN_DISTANCE)

    def test_daylight_is_amber_on_the_air_and_cobalt_for_network(self):
        # Fork feature (status colors apart): they were one cobalt, so RF in and app looked the same.
        c = _built_in_colors("daylight")
        red, green, blue = (int(c["local"][at:at + 2], 16) for at in (1, 3, 5))
        self.assertTrue(red > green > blue, c["local"])
        red, green, blue = (int(c["network"][at:at + 2], 16) for at in (1, 3, 5))
        self.assertTrue(blue > green > red, c["network"])
        self.assertNotEqual(c["accent"], c["local"])

    def test_daylight_reads_in_sun(self):
        # Fork feature (theme rework): secondary text and every status color at AAA (7:1) on panels and the page.
        c = _built_in_colors("daylight")
        for key in ("muted", "local", "network", "telemetry", "linked", "heat", "danger", "warn", *CLASSES):
            for ground in ("bg-raise", "bg"):
                self.assertGreaterEqual(_contrast(c[key], c[ground]), 7, f"{key} on {ground}")

    def test_stock_colors_match_the_browser_side(self):
        dark = _built_in_colors("dark")
        for key, value in themes.DEFAULT_COLORS.items():
            self.assertEqual(dark[key], value, key)
        css = (THEME_JS.parent.parent / "css" / "app.css").read_text(encoding="utf-8")
        for key, value in dark.items():
            self.assertIn(f"--{key}: {value};", css, key)

    def test_a_light_custom_theme_without_warn_gets_a_dark_one(self):
        light = {key: value for key, value in _built_in_colors("daylight").items() if key != "warn"}
        dark = {key: value for key, value in _built_in_colors("dark").items() if key != "warn"}
        self.assertEqual(themes.clean({"id": "custom", "colors": light})["colors"]["warn"], themes.LIGHT_WARN)
        self.assertEqual(themes.clean({"id": "custom", "colors": dark})["colors"]["warn"], themes.DEFAULT_COLORS["warn"])
        self.assertGreaterEqual(_contrast(themes.LIGHT_WARN, "#ffffff"), 4.5)

    def test_a_custom_theme_saved_before_class_colors_gets_ones_for_its_ground(self):
        # Fork feature (link class colors): an older custom theme lacks the class colors. The server leaves them out
        # and theme.js fills them: a light one gets dark ones (LIGHT_STATUS), a dark one the stock ones
        # (STOCK_STATUS), and either still meets AA on its panels.
        source = THEME_JS.read_text(encoding="utf-8")

        def js_colors(name):
            body = re.search(rf"^const {name} = \{{(.*?)\}};", source, re.S | re.M).group(1)
            return {key.strip('"'): value for key, value in re.findall(_COLOR, body)}

        for base, filled in (("light", js_colors("LIGHT_STATUS")), ("dark", js_colors("STOCK_STATUS"))):
            colors = {key: value for key, value in _built_in_colors(base).items() if key not in CLASSES}
            cleaned = themes.clean({"id": "custom", "label": "Old", "colors": colors})["colors"]
            self.assertFalse(set(CLASSES) & set(cleaned), base)
            for key in CLASSES:
                for ground in (_tint(filled[key], 10, cleaned["bg-raise"]), _tint(cleaned["keyed"], 16, cleaned["bg-raise"])):
                    self.assertGreaterEqual(_contrast(filled[key], ground), 4.5, f"{base}: {key}")


CSS_DIR = THEME_JS.parent.parent / "css"
_PLAIN_VAR = re.compile(r"var\(--([a-z-]+)\)")
_TALK_VAR = re.compile(r"var\(--(talk-[a-z]+), ((?:[^()]|\((?:[^()]|\([^()]*\))*\))*)\)")
_MIX = re.compile(r"color-mix\(in srgb, (#[0-9a-f]{6}) (\d+)%, (#[0-9a-f]{6}|transparent)\)")


def _drawn(css: str, selector: str, prop: str, colors: dict[str, str], ground: str, talk: dict[str, str] | None = None) -> str:
    """The color a rule gives `prop` over `ground`, with the theme's colors and what a site set for talking."""
    source = re.sub(r"/\*.*?\*/", "", (CSS_DIR / css).read_text(encoding="utf-8"), flags=re.S)
    rule = re.search(rf"(?:^|[,}}])\s*{re.escape(selector)}\s*(?:,[^{{}}]*)?\{{([^}}]*)\}}", source, re.M).group(1)
    value = re.search(rf"(?:^|[;\s]){prop}: ([^;]+);", rule).group(1)
    value = _TALK_VAR.sub(lambda use: (talk or {}).get(use.group(1), use.group(2)), value)
    value = _PLAIN_VAR.sub(lambda use: colors[use.group(1)], value)
    return _MIX.sub(lambda mix: _tint(mix.group(1), int(mix.group(2)), ground if mix.group(3) == "transparent" else mix.group(3)), value)


class TalkingColorTests(unittest.TestCase):
    """Fork feature (a talking color of its own, arakasi1/sm-elite#208): --talk-fill, --talk-ink and --talk-edge, which a
    site stylesheet may set. Read from the rules themselves, so a rule that stops using them fails here."""

    LIVE_ROW = "tr.keyed.talking td"
    # What draws in the edge color on the map: a talker's rim, what gets the audio, and the audio's dashes.
    EDGES = (
        ".netmap-node.talker .plate", ":is(.netmap-card, .netmap-box).hears > .plate", ".netmap-rail.hears > .plate",
        ".wire .flow:is(.in, .out, .both)", ".netmap-swatch .key-talker", ".netmap-swatch .key-audio", ".netmap-swatch .key-hears",
    )
    FILLS = (".netmap-node.talker .plate", ".netmap-swatch .key-talker")
    INK = ".netmap-svg .netmap-node.talker .body > text:not(.apart)"
    # Last heard's tab on the right edge, while it is hidden (arakasi1/sm-elite#206): its mark while someone talks.
    TAB_MARK = ".heard-tab.talking .heard-tab-mark"

    def test_unset_it_is_the_transmitting_color_and_reads(self):
        for theme_id in themes.BUILT_IN:
            c = _built_in_colors(theme_id)
            with self.subTest(theme=theme_id):
                for rule in self.FILLS:
                    self.assertEqual(_drawn("netmap.css", rule, "fill", c, c["bg"]), c["keyed"], rule)
                for rule in self.EDGES:
                    self.assertEqual(_drawn("netmap.css", rule, "stroke", c, c["bg"]), c["keyed"], rule)
                self.assertEqual(_drawn("netmap.css", self.INK, "fill", c, c["bg"]), c["bg-raise"])
                self.assertEqual(_drawn("network.css", self.LIVE_ROW, "background", c, c["bg-raise"]), _tint(c["keyed"], 16, c["bg-raise"]))
                self.assertEqual(_drawn("network.css", self.LIVE_ROW, "color", c, c["bg-raise"]), c["keyed"])
                self.assertEqual(_drawn("heard-panel.css", self.TAB_MARK, "background", c, c["bg-raise"]), c["keyed"])
                self.assertEqual(_drawn("heard-panel.css", self.TAB_MARK, "border-color", c, c["bg-raise"]), c["keyed"])
                self.assertGreaterEqual(_contrast(c["bg-raise"], c["keyed"]), 4.5, "ink on the fill")
                # A pill's box has a ground of its own, 45% of the panel's color over the map's.
                for ground in (c["bg"], _tint(c["bg-raise"], 45, c["bg"])):
                    self.assertGreaterEqual(_contrast(c["keyed"], ground), 3, "edges and lines")

    def test_a_site_sets_it_apart_from_the_transmitting_color(self):
        talk = {"talk-fill": "#ffc043", "talk-ink": "#241a05", "talk-edge": "#9a5f00"}
        for theme_id in themes.BUILT_IN:
            c = _built_in_colors(theme_id)
            with self.subTest(theme=theme_id):
                for rule in self.FILLS:
                    self.assertEqual(_drawn("netmap.css", rule, "fill", c, c["bg"], talk), talk["talk-fill"], rule)
                for rule in self.EDGES:
                    self.assertEqual(_drawn("netmap.css", rule, "stroke", c, c["bg"], talk), talk["talk-edge"], rule)
                self.assertEqual(_drawn("netmap.css", self.INK, "fill", c, c["bg"], talk), talk["talk-ink"])
                self.assertEqual(_drawn("network.css", self.LIVE_ROW, "background", c, c["bg-raise"], talk), talk["talk-fill"])
                self.assertEqual(_drawn("network.css", self.LIVE_ROW, "color", c, c["bg-raise"], talk), talk["talk-ink"])
                self.assertEqual(_drawn("heard-panel.css", self.TAB_MARK, "background", c, c["bg-raise"], talk), talk["talk-fill"])
                self.assertEqual(_drawn("heard-panel.css", self.TAB_MARK, "border-color", c, c["bg-raise"], talk), talk["talk-edge"])

    # Fork feature (full repeater cards on the map, arakasi1/sm-elite#209): the talking card's top ("amber top") is the
    # fill in its ink, with the edge all round; the ⚠, the health dot and ⋯ sit on the fill, each on a ground of its own.
    CARD = ".tile.rcard.talking"
    CARD_TOP = ".tile.rcard.talking > header"
    CARD_GROUND = ".tile.rcard.talking > header :is(.schedule-flag, .tile-menu > summary)"

    def test_the_talking_card_has_the_fill_on_top_and_reads(self):
        for theme_id in themes.BUILT_IN:
            c = _built_in_colors(theme_id)
            with self.subTest(theme=theme_id):
                self.assertEqual(_drawn("repeater-card.css", self.CARD_TOP, "background", c, c["bg-raise"]), c["keyed"])
                self.assertEqual(_drawn("repeater-card.css", self.CARD_TOP, "color", c, c["bg-raise"]), c["bg-raise"])
                self.assertEqual(_drawn("repeater-card.css", self.CARD, "border-color", c, c["bg"]), c["keyed"])
                ground = _drawn("repeater-card.css", self.CARD_GROUND, "background", c, c["keyed"])
                self.assertEqual(ground, c["bg-raise"])
                # The ⚠ is a symbol: 3:1 on its ground, as the warning color always is on a panel.
                self.assertGreaterEqual(_contrast(c["warn"], ground), 3, "the ⚠ on its ground")
                self.assertGreaterEqual(_contrast(ground, c["keyed"]), 3, "the ground on the fill")

    def test_a_site_sets_the_talking_cards_colors(self):
        talk = {"talk-fill": "#ffc043", "talk-ink": "#241a05", "talk-edge": "#9a5f00"}
        c = _built_in_colors("light")
        self.assertEqual(_drawn("repeater-card.css", self.CARD_TOP, "background", c, c["bg-raise"], talk), talk["talk-fill"])
        self.assertEqual(_drawn("repeater-card.css", self.CARD_TOP, "color", c, c["bg-raise"], talk), talk["talk-ink"])
        self.assertEqual(_drawn("repeater-card.css", self.CARD, "border-color", c, c["bg"], talk), talk["talk-edge"])

    def test_every_use_says_what_it_is_when_unset(self):
        # No stylesheet of ours declares them, so one without a fallback would draw nothing on most sites.
        for path in sorted(CSS_DIR.glob("*.css")):
            source = path.read_text(encoding="utf-8")
            self.assertEqual(len(re.findall(r"var\(--talk-", source)), len(_TALK_VAR.findall(source)), path.name)
            self.assertIsNone(re.search(r"--talk-[a-z]+:", source), path.name)


@web.middleware
async def token_user(request, handler):
    token = request.headers.get("X-Token")
    request["token"] = token
    request["user"] = request.app["engine"].auth.user_for_token(token) if token else None
    try:
        return await handler(request)
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)


class SiteThemeTests(AioHTTPTestCase):
    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        auth = AuthStore(Path(self.tmp.name) / "smelite.db")
        auth.create_user("ada", "long-password", "admin")
        auth.create_user("op", "long-password", "operator")
        self.recorded = []
        self.engine = SimpleNamespace(
            auth=auth,
            record=lambda user, action, **fields: self.recorded.append((user, action, fields.get("detail"))),
        )
        self.ada = auth.create_session(auth.get_user("ada"))
        self.op = auth.create_session(auth.get_user("op"))
        app = web.Application(middlewares=[token_user])
        app["engine"] = self.engine
        app.router.add_post("/api/site/theme", site_theme_set)
        app.router.add_post("/api/site/disconnect-first", site_disconnect_first_set)
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.engine.auth.close()
        self.tmp.cleanup()

    async def post(self, token, theme):
        return await self.client.post("/api/site/theme", headers={"X-Token": token}, json={"theme": theme})

    async def test_only_admins_set_it(self):
        self.assertEqual((await self.post(self.op, {"id": "light"})).status, 401)
        self.assertIsNone(self.engine.auth.get_setting("theme"))

    async def test_set_custom_then_clear(self):
        response = await self.post(self.ada, {"id": "custom", "label": "Club", "colors": COLORS})
        self.assertEqual(response.status, 200)
        self.assertEqual((await response.json())["site_theme"]["label"], "Club")
        self.assertIn('"Club"', self.engine.auth.get_setting("theme"))
        self.assertEqual((await self.post(self.ada, {"id": "rainbow"})).status, 400)
        self.assertEqual((await self.post(self.ada, None)).status, 200)
        self.assertIsNone(self.engine.auth.get_setting("theme"))
        self.assertEqual([entry[2] for entry in self.recorded], ["Club", "stock dark"])

    async def test_a_theme_without_class_colors_is_stored_and_answered_without_them(self):
        # Fork feature (link class colors): theme.js fills them, so the server adds no keys to a theme saved without.
        colors = {key: "#123abc" for key in (
            "bg", "bg-raise", "line", "text", "muted", "accent", "accent-ink", "local", "network", "telemetry",
            "playback", "idle", "linked", "keyed", "danger", "heat", "warn")}
        response = await self.post(self.ada, {"id": "custom", "label": "Club", "colors": colors})
        self.assertEqual((await response.json())["site_theme"]["colors"], colors)
        self.assertEqual(json.loads(self.engine.auth.get_setting("theme"))["colors"], colors)

    async def test_site_theme_keeps_its_font(self):
        response = await self.post(self.ada, {"id": "custom", "label": "Club", "colors": COLORS, "font": "Open Sans"})
        self.assertEqual((await response.json())["site_theme"]["font"], "Open Sans")
        self.assertIn('"font": "Open Sans"', self.engine.auth.get_setting("theme"))
        bad = await self.post(self.ada, {"id": "custom", "label": "Club", "colors": COLORS, "font": "x;}"})
        self.assertEqual(bad.status, 400)
        self.assertIn('"Open Sans"', self.engine.auth.get_setting("theme"))

    async def test_disconnect_first_default(self):
        denied = await self.client.post(
            "/api/site/disconnect-first", headers={"X-Token": self.op}, json={"enabled": True}
        )
        self.assertEqual(denied.status, 401)
        on = await self.client.post(
            "/api/site/disconnect-first", headers={"X-Token": self.ada}, json={"enabled": True}
        )
        self.assertEqual(on.status, 200)
        self.assertTrue((await on.json())["disconnect_first_default"])
        self.assertEqual(self.engine.auth.get_setting("disconnect_first"), "yes")
        off = await self.client.post(
            "/api/site/disconnect-first", headers={"X-Token": self.ada}, json={"enabled": False}
        )
        self.assertEqual(off.status, 200)
        self.assertFalse((await off.json())["disconnect_first_default"])
        self.assertEqual(self.engine.auth.get_setting("disconnect_first"), "no")
        self.assertEqual([entry[2] for entry in self.recorded if entry[1] == "set disconnect first default"], ["on", "off"])


if __name__ == "__main__":
    unittest.main()
