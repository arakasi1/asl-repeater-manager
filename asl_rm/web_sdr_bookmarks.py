"""The Web SDR's bookmarks (#402): frequencies the site chose to name in the dock, each with the mode to hear it in.

The list is the ``web_sdr_bookmarks`` setting in ``asl-rm.db``, so it is in the users group of a settings backup, and one
from before there were any restores as an empty list. Every read checks each entry as one that an admin typed is checked:
a backup is a file that anyone may have changed, and everyone with the dock is sent the list.

A bookmark is known by its frequency, in whole Hz as a Web SDR's settings have it, since there is one for each. Nothing
here waits between reading the list and storing it, so two admins' changes can't both take the last place or one
frequency. And each change says what the admin saw on the frequency, the name and the mode in ``was``, or None for nothing:
where that isn't what is there, another admin was at it, and nothing they did is undone. A copy of the Web SDR's own
(#404) is taken as a whole or not at all. Who is sent the list is
``limited_view.py``'s to say; the admin routes are ``web_sdr_api.py``.
"""

from __future__ import annotations

import json
import re
from typing import Any

from .scheduled_links import clean_name

SETTING = "web_sdr_bookmarks"
MOST = 200
MOST_CHARACTERS = 40
# Hz. What the page takes for a Web SDR's center is below this (WEB_SDR_CENTER in web/js/web-sdr-band.js), converters and
# all, so nothing above it could ever show. Below it every whole number of Hz can: a listener is tuned to the Hz.
MOST_HERTZ = 10**12 - 1
# What an admin picks from, and what each is called: the page's WEB_SDR_MODES.
MODES = {
    "nfm": "FM", "am": "AM", "usb": "USB", "lsb": "LSB", "cw": "CW", "dmr": "DMR", "ysf": "YSF", "dstar": "D-STAR", "nxdn": "NXDN",
    "p25": "P25", "m17": "M17",
}
# A bookmark of the Web SDR's own can be in another of its modes, such as TETRA, and keeps it.
OTHER_MODE = re.compile(r"[a-z0-9-]{1,32}")


class NoBookmark(LookupError):
    """There is none on that frequency."""


class ListChanged(ValueError):
    """The list isn't what an admin went by any more, or has no room for what was copied."""


def listed(auth: Any) -> list[dict]:
    """The bookmarks, lowest frequency first, without any entry that isn't as it has to be."""
    try:
        raw = json.loads(auth.get_setting(SETTING) or "[]")
    except (ValueError, RecursionError):
        return []
    found: dict[int, dict] = {}
    # Every page load reads it, however long a list someone put there is.
    for item in raw[:MOST] if isinstance(raw, list) else []:
        try:
            entry = _clean(item, OTHER_MODE.fullmatch)
        except ValueError:
            continue
        found.setdefault(entry["frequency"], entry)
    return _sorted(found.values())


def add(auth: Any, typed: dict) -> dict:
    """Keeps a new bookmark and returns it. ValueError says what is wrong with it, or that the list is full."""
    entries = listed(auth)
    entry = _clean(typed, MODES.__contains__)
    _refuse_taken(entries, entry)
    if len(entries) >= MOST:
        raise ValueError(f"the list is full: it holds {MOST} bookmarks")
    _save(auth, [*entries, entry])
    return entry


def edit(auth: Any, frequency: int, typed: dict, was: Any) -> tuple[dict, dict]:
    """Changes the bookmark on a frequency, which can change too, and returns it as it was and as it is."""
    entries = listed(auth)
    before = _on(entries, frequency)
    entry = _clean(typed, lambda mode: mode in MODES or mode == before["mode"])
    others = [item for item in entries if item is not before]
    _refuse_taken(others, entry)
    if entry != before:
        _refuse_changed(before, was, "saved")
    _save(auth, [*others, entry])
    return before, entry


def delete(auth: Any, frequency: int, was: Any) -> dict:
    """Deletes the bookmark on a frequency and returns it."""
    entries = listed(auth)
    gone = _on(entries, frequency)
    _refuse_changed(gone, was, "deleted")
    _save(auth, [item for item in entries if item is not gone])
    return gone


def copy(auth: Any, entries: Any) -> tuple[list[dict], list[tuple[dict, dict]]]:
    """Takes what an admin ticked of the Web SDR's own bookmarks, all of it or nothing, and returns the new ones and
    each changed one as it was and as it is.

    An entry on a frequency that has one takes its place, if that is what the admin saw there. What another admin did
    meanwhile on other frequencies stays and is in nobody's way.
    """
    if not isinstance(entries, list) or not entries:
        raise ValueError("tick at least one bookmark to copy")
    if len(entries) > MOST:
        raise ValueError(f"the list holds {MOST} bookmarks, and these are {len(entries)}")
    there = {entry["frequency"]: entry for entry in listed(auth)}
    wanted: dict[int, dict] = {}
    added, changed = [], []
    for item in entries:
        entry = _clean(item, OTHER_MODE.fullmatch)
        frequency = entry["frequency"]
        if frequency in wanted:
            raise ValueError(f"two of these are on {channel(frequency)}")
        wanted[frequency] = entry
        before = there.get(frequency)
        if before == entry:
            continue
        _refuse_changed(before or {"frequency": frequency}, item.get("was"), "copied")
        if before is None:
            added.append(entry)
        else:
            changed.append((before, entry))
    room = MOST - len(there)
    if len(added) > room:
        fit = "no new one fits" if not room else f"{room} of these {len(added)} new ones fit" if room > 1 else f"1 of these {len(added)} new ones fits"
        raise ListChanged(f"the list holds {MOST} bookmarks and has {len(there)}: {fit}")
    if added or changed:
        _save(auth, {**there, **wanted}.values())
    return added, changed


def channel(frequency: int) -> str:
    """A frequency as the page writes it (webSdrChannel): 146.520 MHz, with more decimals only where it has them."""
    whole, rest = divmod(frequency, 1_000_000)
    decimals = f"{rest:06d}"
    return f"{whole}.{decimals[:3]}{decimals[3:].rstrip('0')} MHz"


def described(entry: dict) -> str:
    """Where a bookmark is, for the action log."""
    return f"{channel(entry['frequency'])} {MODES.get(entry['mode'], entry['mode'].upper())}"


def _clean(item: Any, offers: Any) -> dict:
    """A bookmark made of only what belongs in one. ``offers`` says whether it may be in a mode."""
    name, frequency, mode = (item.get(key) for key in ("name", "frequency", "mode")) if isinstance(item, dict) else (None,) * 3
    name = clean_name(name) if isinstance(name, str) else ""
    if not name:
        raise ValueError("a bookmark needs a name")
    if len(name) > MOST_CHARACTERS:
        raise ValueError(f"keep the name to {MOST_CHARACTERS} characters")
    if type(frequency) is not int or not 1 <= frequency <= MOST_HERTZ:  # True is an int too
        raise ValueError("give the frequency in MHz, such as 146.520, above 0 and below 1,000,000, with no more than 6 decimals")
    if not isinstance(mode, str) or not offers(mode):
        raise ValueError("pick a mode from the list")
    return {"name": name, "frequency": frequency, "mode": mode}


def _on(entries: list[dict], frequency: int) -> dict:
    for entry in entries:
        if entry["frequency"] == frequency:
            return entry
    raise NoBookmark(f"there is no bookmark on {channel(frequency)} any more")


def _refuse_taken(entries: list[dict], entry: dict) -> None:
    for other in entries:
        if other["frequency"] == entry["frequency"]:
            raise ValueError(f"{other['name']} is on {channel(other['frequency'])} already")


def _refuse_changed(there: dict, was: Any, done: str) -> None:
    """Refuses what goes by something else than is there now. Nothing on a frequency is an entry without a name."""
    if was != ({"name": there["name"], "mode": there["mode"]} if "name" in there else None):
        raise ListChanged(f"what is on {channel(there['frequency'])} changed meanwhile, so nothing was {done}")


def _sorted(entries: Any) -> list[dict]:
    return sorted(entries, key=lambda entry: entry["frequency"])


def _save(auth: Any, entries: list[dict]) -> None:
    auth.set_setting(SETTING, json.dumps(_sorted(entries)) if entries else None)
