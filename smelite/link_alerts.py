"""What a scheduled link says on the air (fork feature, arakasi1/sm-elite#151): which alerts it has, and their words.

- ``BEFORE``: a warning some minutes before the start.
- ``GOING_BACK``: a warning once the end's pause has come, just before the link is dropped.
- ``AFTER``: a confirmation once the node has left.

All of them play on the node that is linked. A repeater plays them on its own RF
and has all three. A hub has no RF, so it plays to its links, and has no
``GOING_BACK``: the node it dialed out to would hear that.

Each one says a standard message unless someone set their own words, a saved
sound, or nothing. Only what was set is stored, so the standard message follows
a changed name, time or label. ``link_alert_player.py`` plays them.
"""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any

from .sounds import clean_text
from .verbs import Verbs

BEFORE, GOING_BACK, AFTER = "before", "leaving", "after"
ALERTS = (BEFORE, GOING_BACK, AFTER)
STANDARD, TEXT, SOUND, OFF = "standard", "text", "sound", "off"

TITLES = {
    BEFORE: "warning before the start",
    GOING_BACK: "warning before it goes back",
    AFTER: "confirmation that it has left",
}
# The longest one that plays: a node is not put back before its confirmation is over.
MAX_SECONDS = 60.0
# What is spoken besides letters, accented ones too, and digits. Speech programs, and gates in front of them, choke on the rest.
SPOKEN = frozenset(" .,;:!?'\"()-/&%+#@$°–—‘’“”…0123456789")


@dataclass(frozen=True)
class Say:
    """What one alert plays: the standard message, ``text``, the saved ``sound``, or nothing."""

    play: str = STANDARD
    text: str = ""
    sound: str = ""


def dump(alerts: Mapping[str, Say]) -> str:
    """The alerts as stored: only what differs from the standard message; "" when nothing does."""
    changed = {which: asdict(alerts[which]) for which in ALERTS if alerts.get(which, Say()) != Say()}
    return json.dumps(changed, ensure_ascii=False) if changed else ""


def load(stored: str) -> dict[str, Say]:
    """Every alert, from what ``dump`` stored."""
    changed = json.loads(stored) if stored else {}
    return {which: Say(**changed.get(which, {})) for which in ALERTS}


def alerts_of(node: str, verbs: Verbs) -> tuple[str, ...]:
    """The alerts a scheduled link of ``node`` has."""
    return ALERTS if node in verbs.repeaters else (BEFORE, AFTER)


def from_page(raw: Any, node: str, verbs: Verbs, *, max_chars: int, sounds: Mapping[str, float | None]) -> dict[str, Say]:
    """The alerts someone set, raising ValueError with a message the page can show. ``sounds`` are the ones ``node`` can play."""
    asked = raw if isinstance(raw, dict) else {}
    alerts = load("")
    for which in alerts_of(node, verbs):
        item = asked.get(which)
        item = item if isinstance(item, dict) else {}
        play = str(item.get("play") or STANDARD)
        if play == TEXT:
            try:
                alerts[which] = Say(TEXT, text=clean_text(str(item.get("text") or ""), max_chars))
            except ValueError as exc:
                raise ValueError(f"{TITLES[which]}: {exc}") from exc
        elif play == SOUND:
            sound = str(item.get("sound") or "")
            if sound not in sounds:
                raise ValueError(f"{TITLES[which]}: pick one of the saved sounds {verbs.name(node)} can play")
            seconds = sounds[sound]
            if seconds is None or seconds > MAX_SECONDS:
                raise ValueError(f"{TITLES[which]}: " + (
                    "that sound's length can't be read" if seconds is None
                    else f"keep it to {MAX_SECONDS:g} seconds; {sound} takes {seconds:g}"))
            alerts[which] = Say(SOUND, sound=sound)
        elif play in (STANDARD, OFF):
            alerts[which] = Say(play)
        else:
            raise ValueError(f"{TITLES[which]}: pick what it plays")
    return alerts


# ---- the standard messages ----

def standard(which: str, name: str, node: str, target: str, start: str, verbs: Verbs) -> str:
    """The standard message. The warning names the time, so it stays true when it has to wait for the node to clear."""
    name = _speakable(name) or "The scheduled link"
    node, target = _called(node, verbs), _called(target, verbs)
    return {
        BEFORE: f"{name} starts at {_spoken_time(start)}. {node} will be linked to {target}.",
        GOING_BACK: f"{name} is ending here. {node} is leaving {target} now.",
        AFTER: f"{name} has ended here. {node} is no longer linked to {target}.",
    }[which]


def _speakable(text: str) -> str:
    return " ".join("".join(ch if ch in SPOKEN or unicodedata.category(ch)[0] in "LM" else " " for ch in text).split())


def _called(node: str, verbs: Verbs) -> str:
    """A node's label, or its number digit by digit, so that it isn't read as a quantity."""
    label = _speakable(verbs.name(node)) if node else "another node"
    return f"node {' '.join(node)}" if label == node else label


def _spoken_time(clock: str) -> str:
    """"7:45 PM" for 19:45; "noon" and "midnight", which 12 PM and 12 AM leave in doubt."""
    if not clock:
        return "the start time"
    hour, minute = int(clock[:2]), clock[3:]
    if clock in ("00:00", "12:00"):
        return "noon" if hour else "midnight"
    return f"{hour % 12 or 12}{'' if minute == '00' else ':' + minute} {'PM' if hour >= 12 else 'AM'}"
