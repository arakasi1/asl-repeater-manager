"""Fork feature (site themes, arakasi1/sm-elite#108): the site's own list of custom themes, kept beside the default.

The site default stays the ``theme`` setting in ``smelite.db``, a whole theme as
``themes.clean`` gives it, so writing that setting by hand still works. The list
is the ``site_themes`` setting. Each entry is a custom theme with a ``key`` the
server picks, which a browser's pick refers to, so a rename keeps it.

The rule that keeps a custom default from being lost: the list a visitor gets
is the stored list, with the custom default first when no entry is that theme.
That covers a site upgraded from before the list, and a default written by
hand. Every write here stores that list, so the outgoing default stays in it
when another theme becomes the default. The list never holds more than
``MAX_THEMES``: a default written by hand beside a full list stays out of it,
and the default can't change until an admin removes a theme to make room.

The admin routes in ``server.py`` are thin: they check the login, call the
``*_request`` functions here and log the detail they return.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from typing import Any

from . import limited_view, themes

SETTING = "site_themes"
# Each entry is a few hundred bytes and every page load carries the list, so it stays short.
MAX_THEMES = 20
KEY = re.compile(r"[a-z0-9]{1,16}")
NOT_FOUND = "that theme is not one of the site's themes"


class UnknownTheme(LookupError):
    """A key that is none of the site's themes."""


def stored(auth: Any) -> list[dict]:
    """The stored list, each entry cleaned; a bad entry is dropped on its own.

    Every page load reads it, so only the first ``MAX_THEMES`` entries are looked at, however long a list written by
    hand is.
    """
    try:
        raw = json.loads(auth.get_setting(SETTING) or "[]")
    except ValueError:
        return []
    entries: list[dict] = []
    seen: set[str] = set()
    for item in raw[:MAX_THEMES] if isinstance(raw, list) else []:
        entry = _entry(item)
        if entry is not None and entry["key"] not in seen:
            seen.add(entry["key"])
            entries.append(entry)
    return entries


def default(auth: Any) -> dict | None:
    """The site default as ``themes.clean`` gives it, with its list entry's ``key`` when it has one."""
    try:
        raw = json.loads(auth.get_setting("theme") or "null")
        theme = themes.clean(raw)
    except ValueError:
        return None
    if theme is not None and theme["id"] == "custom" and KEY.fullmatch(str(raw.get("key") or "")):
        theme["key"] = raw["key"]
    return theme


def listed(auth: Any) -> list[dict]:
    """The site's themes: the stored list, with a custom default that isn't in it as the first entry while there's room."""
    entries = stored(auth)
    theme = _unlisted_default(auth, entries)
    if theme is None or len(entries) >= MAX_THEMES:
        return entries
    return [{**theme, "key": theme.get("key") or _content_key(theme)}, *entries]


def reply(auth: Any) -> dict:
    """What a change answers: the site default and the site's themes, as the startup data carries them."""
    return {"site_theme": default(auth), "site_themes": limited_view.public_site_themes(listed(auth))}


# What each admin route does with its request's key and body. Each returns the action log's detail; an unknown key
# raises UnknownTheme.

def add_request(auth: Any, key: str, body: dict) -> str:
    return add(auth, body.get("theme"))["label"]


def rename_request(auth: Any, key: str, body: dict) -> str:
    return rename(auth, key, body.get("label"))["label"]


def remove_request(auth: Any, key: str, body: dict) -> str:
    label, was_default = remove(auth, key)
    return f"{label} (was the site default)" if was_default else label


def add(auth: Any, value: Any) -> dict:
    """Add a custom theme to the list and return its entry; a theme already in the list isn't added twice."""
    theme = themes.clean(value)
    if theme is None or theme["id"] != "custom":
        raise ValueError("only a custom theme can be added to the site's themes")
    entries = listed(auth)
    entry = _take(entries, theme)
    _save(auth, entries)
    return entry


def rename(auth: Any, key: str, label: Any) -> dict:
    """Rename an entry, and the site default when it is that theme. Raises UnknownTheme for an unknown key."""
    name = " ".join(str(label or "").split())[:40]
    if not name:
        raise ValueError("a theme needs a name")
    entries = listed(auth)
    entry = _by_key(entries, key)
    is_default = _is_default(auth, entry)
    entry["label"] = name
    _save(auth, entries)
    if is_default:
        _set_default(auth, entry)
    return entry


def remove(auth: Any, key: str) -> tuple[str, bool]:
    """Remove an entry and return its name, and whether it was the site default, which then goes back to the stock
    theme. Raises UnknownTheme for an unknown key."""
    entries = listed(auth)
    entry = _by_key(entries, key)
    was_default = _is_default(auth, entry)
    _save(auth, [item for item in entries if item is not entry])
    if was_default:
        auth.set_setting("theme", None)
    return entry["label"], was_default


def set_default(auth: Any, value: Any) -> dict | None:
    """Make a theme the site default and return it. A custom theme becomes one of the site's themes if it isn't yet.

    The list is stored first, so a custom default from before the list, or written by hand, stays in it.
    """
    theme = themes.clean(value)
    entries = listed(auth)
    outgoing = _unlisted_default(auth, entries)
    if outgoing is not None and not (theme is not None and theme["id"] == "custom" and _same(theme, outgoing)):
        raise ValueError(
            f"{outgoing['label']} is the site default but not one of the site's themes, which are full "
            f"(at most {MAX_THEMES}); remove one first so {outgoing['label']} isn't lost"
        )
    if theme is not None and theme["id"] == "custom":
        key = value.get("key") if isinstance(value, dict) else None
        entry = next((item for item in entries if item["key"] == key), None) or _take(entries, theme)
        _save(auth, entries)
        return _set_default(auth, entry)
    _save(auth, entries)
    auth.set_setting("theme", None if theme is None else json.dumps(theme))
    return theme


def _is_default(auth: Any, entry: dict) -> bool:
    """Whether the site default is this entry's theme: the same key, or for a default without one, the same theme."""
    current = default(auth)
    return current is not None and current["id"] == "custom" and _find([entry], current) is not None


def _unlisted_default(auth: Any, entries: list[dict]) -> dict | None:
    """The site default when it is a custom theme that no entry is."""
    current = default(auth)
    if current is None or current["id"] != "custom" or _find(entries, current) is not None:
        return None
    return current


def _set_default(auth: Any, entry: dict) -> dict:
    auth.set_setting("theme", json.dumps(entry))
    return dict(entry)


def _take(entries: list[dict], theme: dict) -> dict:
    """The entry that is this theme, appended to ``entries`` with a new key if there is none."""
    entry = _find(entries, theme)
    if entry is None:
        if len(entries) >= MAX_THEMES:
            raise ValueError(f"the site keeps at most {MAX_THEMES} themes; remove one first")
        entry = {**theme, "key": secrets.token_hex(5)}
        entries.append(entry)
    return entry


def _entry(item: Any) -> dict | None:
    if not isinstance(item, dict) or not KEY.fullmatch(str(item.get("key") or "")):
        return None
    try:
        theme = themes.clean({**item, "id": "custom"})
    except ValueError:
        return None
    return {**theme, "key": item["key"]}


def _find(entries: list[dict], theme: dict) -> dict | None:
    """The entry that is this theme: the same key, or the same name, colors and font."""
    return next((item for item in entries if item["key"] == theme.get("key") or _same(item, theme)), None)


def _same(a: dict, b: dict) -> bool:
    return (a["label"], a["colors"], a.get("font", "")) == (b["label"], b["colors"], b.get("font", ""))


def _by_key(entries: list[dict], key: str) -> dict:
    entry = next((item for item in entries if item["key"] == key), None)
    if entry is None:
        raise UnknownTheme(key)
    return entry


def _content_key(theme: dict) -> str:
    """A key for a default that has none, the same on every read, so a browser's pick of it holds until it is stored."""
    content = json.dumps([theme["label"], theme["colors"], theme.get("font", "")], sort_keys=True)
    return hashlib.sha256(content.encode()).hexdigest()[:10]


def _save(auth: Any, entries: list[dict]) -> None:
    auth.set_setting(SETTING, json.dumps(entries) if entries else None)
