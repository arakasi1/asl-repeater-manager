"""Site-wide default theme. The colors themselves live in web/js/theme.js."""

from __future__ import annotations

import re
from typing import Any

# Fork feature (light theme): "daylight" is the fork's sunlight theme; the rest are upstream's ids, with new colors in web/js/theme.js.
BUILT_IN = ("dark", "light", "blue", "green", "seafoam", "neon-purple", "daylight")
# Fork feature (link class colors): kept when a theme has them; theme.js fills them in the browser (STOCK_STATUS, or
# LIGHT_STATUS on a light page) otherwise, so a theme saved before them is served with the keys it has always had.
CLASS_KEYS = ("class-club", "class-member", "class-partner", "class-linked", "class-visitor")
COLOR_KEYS = (
    "bg", "bg-raise", "line", "text", "muted", "accent", "accent-ink",
    "local", "network", "telemetry", "playback", "idle", "linked", "keyed", "danger", "heat",
    "warn",  # Fork feature (graphite palette)
    *CLASS_KEYS,
)
# Fills keys that older custom themes omit after a new status color is added.
# Fork feature (graphite palette): web/js/theme.js STOCK_STATUS has the same values.
DEFAULT_COLORS = {
    "local": "#f9b13e",
    "network": "#6dbbe8",
    "telemetry": "#b8a8d8",
    "playback": "#b8a8d8",
    "linked": "#74c692",
    "keyed": "#f9b13e",
    "heat": "#e488be",
    "idle": "#747b83",
    "danger": "#f26a64",
    "warn": "#e3cc4a",
}
# A light custom theme saved before warnings had a color gets a dark one (theme.js LIGHT_WARN).
LIGHT_WARN = "#7a5600"
HEX = re.compile(r"#[0-9a-fA-F]{6}")
# Fork feature (theme fonts): a custom theme may name a font family, which goes
# into a CSS font-family list, so only plain family names are allowed.
# web/js/theme.js has the same pattern as THEME_FONT.
FONT = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,59}")


def clean(value: Any) -> dict | None:
    """A built-in theme as {"id"}, a custom one as {"id": "custom", "label", "colors"}, or None for the stock look."""
    if value in (None, "", {}):
        return None
    if not isinstance(value, dict):
        raise ValueError("pick a theme")
    theme_id = str(value.get("id") or "")
    if theme_id in BUILT_IN:
        return {"id": theme_id}
    if theme_id != "custom":
        raise ValueError("unknown theme")
    colors = value.get("colors")
    if not isinstance(colors, dict):
        raise ValueError("a custom theme needs every color as #rrggbb")
    cleaned: dict[str, str] = {}
    for key in COLOR_KEYS:
        raw = str(colors.get(key) or "")
        if key in CLASS_KEYS and not HEX.fullmatch(raw):
            continue  # Fork feature (link class colors)
        if not HEX.fullmatch(raw):
            raw = DEFAULT_COLORS.get(key, "")
            if key == "warn" and _luminance(cleaned["bg"]) > 0.4:
                raw = LIGHT_WARN
        if not HEX.fullmatch(raw):
            raise ValueError("a custom theme needs every color as #rrggbb")
        cleaned[key] = raw.lower()
    label = " ".join(str(value.get("label") or "").split())[:40] or "Custom"
    # Fork feature (theme fonts): a custom theme may carry a font family.
    theme = {"id": "custom", "label": label, "colors": cleaned}
    font = clean_font(value.get("font"))
    if font:
        theme["font"] = font
    return theme


def clean_font(value: Any) -> str:
    """A custom theme's font family name with spaces tidied, or "" for none."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("a theme font is a family name")
    name = " ".join(value.split())
    if name and not FONT.fullmatch(name):
        raise ValueError("a theme font is a family name of letters, digits, spaces and hyphens")
    return name


def label(theme: dict | None) -> str:
    if theme is None:
        return "stock dark"
    return theme.get("label") or theme["id"]


def _luminance(color: str) -> float:
    """WCAG relative luminance of a #rrggbb color, as theme.js computes it to tell light themes from dark."""
    channels = []
    for at in (1, 3, 5):
        value = int(color[at:at + 2], 16) / 255
        channels.append(value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]
