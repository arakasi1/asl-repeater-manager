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
import re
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


def from_page(raw: Any, node: str, verbs: Verbs, *, max_chars: int, sounds: Mapping[str, float | None],
              gate_chars: int | None = None) -> dict[str, Say]:
    """The alerts someone set, raising ValueError with a message the page can show. ``sounds`` are the ones ``node`` can
    play, and ``gate_chars`` how long a text its gate takes, when one speaks for it."""
    asked = raw if isinstance(raw, dict) else {}
    alerts = load("")
    for which in alerts_of(node, verbs):
        item = asked.get(which)
        item = item if isinstance(item, dict) else {}
        play = str(item.get("play") or STANDARD)
        if play == TEXT:
            try:
                text = clean_text(str(item.get("text") or ""), min(max_chars, gate_chars or max_chars))
            except ValueError as exc:
                raise ValueError(f"{TITLES[which]}: {exc}") from exc
            if gate_chars and (why := unspoken(text, gate_chars, verbs.name(node))):
                raise ValueError(f"{TITLES[which]}: {why}")
            alerts[which] = Say(TEXT, text=text)
        elif play == SOUND:
            sound = str(item.get("sound") or "")
            if sound not in sounds:
                raise ValueError(f"{TITLES[which]}: pick one of the saved sounds {verbs.name(node)} can play")
            seconds = sounds[sound]
            if seconds is None or seconds > MAX_SECONDS:
                raise ValueError(f"{TITLES[which]}: " + (
                    "that sound has blanks to fill in, or its length can't be read" if seconds is None
                    else f"keep it to {MAX_SECONDS:g} seconds; {sound} takes {seconds:g}"))
            alerts[which] = Say(SOUND, sound=sound)
        elif play in (STANDARD, OFF):
            alerts[which] = Say(play)
        else:
            raise ValueError(f"{TITLES[which]}: pick what it plays")
    return alerts


# ---- the standard messages ----

def standard(which: str, name: str, node: str, target: str, start: str, verbs: Verbs) -> str:
    """The standard message. The warning names the time, so it stays true when it has to wait for the node to clear.

    A repeater's plays on its own RF only, where "this repeater" is plain even when another one has the same label.
    """
    name = _speakable(name) or "The scheduled link"
    node = "This repeater" if node in verbs.repeaters else _called(node, verbs)
    target = _called(target, verbs)
    return {
        BEFORE: f"{name} starts at {_spoken_time(start)}. {node} will be linked to {target}.",
        GOING_BACK: f"{name} is ending here. {node} is leaving {target} now.",
        AFTER: f"{name} has ended here. {node} is no longer linked to {target}.",
    }[which]


# An AMI gate takes a line under 1000 bytes, and some of that is the command before the text.
GATE_BYTES = 960


def unspoken(text: str, max_chars: int, name: str) -> str:
    """Why the AMI gate in front of ``name`` would not speak a text; "" when it would. It composes accents first."""
    text = unicodedata.normalize("NFC", text)
    if len(text) > max_chars:
        return f"{name}'s gate takes {max_chars} characters at most"
    if odd := next((ch for ch in text if not (ch.isalpha() or ch in SPOKEN)), ""):
        return f"{name}'s gate can't speak {f'“{odd}”' if odd.isprintable() else f'U+{ord(odd):04X}'}"
    if len(text.encode()) > GATE_BYTES:
        return f"it is too long for {name}'s gate: an accented letter counts as more than one there"
    return "" if any(map(str.isalnum, text)) else f"{name}'s gate wants a letter or digit in it"


# How the first sentence of each standard message ends; a name can have a full stop in it too.
FIRST_SENTENCE = re.compile(r".*? (?:at (?:[0-9:]+ [AP]M|noon|midnight|the start time)|here)\.(?= )")


def fitted(text: str, max_chars: int) -> str:
    """A standard message as such a gate takes it: its first sentence when it is too long, and as much as fits of that."""
    text = unicodedata.normalize("NFC", text)
    text = " ".join("".join(ch if ch.isalpha() or ch in SPOKEN else " " for ch in text).split())

    def fits(part: str) -> bool:
        return len(part) <= max_chars and len(part.encode()) <= GATE_BYTES

    if not fits(text):
        first = FIRST_SENTENCE.match(text)
        text = first[0] if first else text
    while not fits(text) and " " in text:
        text = text.rpartition(" ")[0]
    return text


def _speakable(text: str) -> str:
    return " ".join("".join(ch if ch in SPOKEN or unicodedata.category(ch)[0] in "LM" else " " for ch in text).split())


def _called(node: str, verbs: Verbs) -> str:
    """A node's label, or its number digit by digit, so that it isn't read as a quantity.

    The label as the site wrote it: the suffix that tells two with the same one apart is for reading, not for the air.
    """
    label = _speakable(verbs.label(node)) if node else "another node"
    return f"node {' '.join(node)}" if label == node else label


def _spoken_time(clock: str) -> str:
    """"7:45 PM" for 19:45; "noon" and "midnight", which 12 PM and 12 AM leave in doubt."""
    if not clock:
        return "the start time"
    hour, minute = int(clock[:2]), clock[3:]
    if clock in ("00:00", "12:00"):
        return "noon" if hour else "midnight"
    return f"{hour % 12 or 12}{'' if minute == '00' else ':' + minute} {'PM' if hour >= 12 else 'AM'}"
