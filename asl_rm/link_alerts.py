"""What a scheduled link says on the air (fork feature, #151): which alerts it has, and their words.

- ``BEFORE``: a warning some minutes before the start.
- ``GOING_BACK``: a warning once the end's pause has come, just before the link is dropped.
- ``AFTER``: a confirmation once the node has left.

All of them play on the node that is linked. A repeater plays them on its own RF
and has all three. A hub has no RF, so it plays to its links, and has no
``GOING_BACK``: the node it dialed out to would hear that.

Each one says a standard message unless someone set their own words, a saved
sound, or nothing. Only what was set is stored, so the standard message follows
a changed name, time or label. So do someone's own words, where they have the
standard message's blanks (#201). ``AlertWords`` fills those in.
``link_alert_player.py`` plays them.
"""

from __future__ import annotations

import json
import sys
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any, NamedTuple, Protocol

from .sounds import clean_text
from .verbs import Verbs
from .wording import BLANK, NodeWords, blanks_that_work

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
    """The alerts a scheduled link of ``node`` has. A bridge's has none: they would go out on its talkgroup (ADR 0007)."""
    if node in verbs.bridges:
        return ()
    return ALERTS if node in verbs.repeaters else (BEFORE, AFTER)


def none_for_a_bridge(raw: Any, name: str) -> dict[str, Say]:
    """The alerts of a bridge's scheduled link: all off. Raises ValueError when someone set one for it anyway."""
    asked = raw.values() if isinstance(raw, dict) else ()
    if any(not isinstance(item, dict) or item.get("play") != OFF for item in asked):
        raise ValueError(f"{name} is a bridge, so its scheduled links have no alerts")
    return {which: Say(OFF) for which in ALERTS}


def from_page(raw: Any, link: LinkFacts, words: AlertWords, *, sounds: Mapping[str, float | None],
              gate_chars: int | None = None) -> dict[str, Say]:
    """The alerts someone set for ``link``, raising ValueError with a message the page can show. ``sounds`` are the ones
    its node can play, and ``gate_chars`` how long a text its gate takes, when one speaks for it.

    Someone's own words are kept with their blanks, but what is checked is what they come to.
    """
    node, verbs = link.node, words.verbs
    asked = raw if isinstance(raw, dict) else {}
    alerts = load("")
    for which in alerts_of(node, verbs):
        item = asked.get(which)
        item = item if isinstance(item, dict) else {}
        play = str(item.get("play") or STANDARD)
        if play == TEXT:
            try:
                typed = str(item.get("text") or "")
                text = clean_text(typed, len(typed))
                finished = words.own(text, link)
            except ValueError as exc:
                raise ValueError(f"{TITLES[which]}: {exc}") from exc
            if gate_chars and (why := unspoken(words.node_words.said(finished), gate_chars, verbs.name(node))):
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


# ---- the words ----

# Each standard message: the sentence a short one is cut to, and the other.
STANDARD_WORDS = {
    BEFORE: ("{name} starts at {start}.", "{node} will be linked to {target}."),
    GOING_BACK: ("{name} is ending here.", "{node} is leaving {target} now."),
    AFTER: ("{name} has ended here.", "{node} is no longer linked to {target}."),
}
CLOSER = "This is {callsign}."


class LinkFacts(Protocol):
    """What an alert says of a scheduled link: a ScheduledLink, its Run, or a form. ``start`` is HH:MM, "" for not known."""

    name: str
    node: str
    target: str
    start: str


class LinkForm(NamedTuple):
    """A link as far as someone has filled in the dialog."""

    name: str
    node: str
    target: str
    start: str


class AlertWords:
    """What alerts say, from the settings of the node they play on (``node_words``) and the link's own facts.

    ``max_chars`` is the dashboard's limit, on finished words as they are written. A gate has its own, on what it is sent.
    """

    def __init__(self, node_words: NodeWords, verbs: Verbs, max_chars: int):
        self.node_words = node_words
        self.verbs = verbs
        self.max_chars = max_chars

    def facts(self, link: LinkFacts) -> dict[str, str]:
        """What the link fills in, by the blank's name.

        A repeater's alerts play on its own RF only, where "this repeater" is plain even when another one has the same label.
        The start is a time, so that a warning stays true when it has to wait for the node to clear.
        """
        return {"name": _speakable(link.name) or "The scheduled link", "start": _spoken_time(link.start),
                "node": "This repeater" if link.node in self.verbs.repeaters else _called(link.node, self.verbs),
                "target": _called(link.target, self.verbs)}

    def template(self, which: str, node: str) -> str:
        """The standard message with its blanks. It says the callsign of a node that has one."""
        return " ".join([*STANDARD_WORDS[which], *self._closer(node)])

    def _closer(self, node: str) -> list[str]:
        return [CLOSER] if self.node_words.settings(node).callsign else []

    def standard(self, which: str, link: LinkFacts) -> tuple[str, ...]:
        """The standard message, and then the shorter forms of it: without the callsign, and its first sentence."""
        first, second = STANDARD_WORDS[which]
        forms = dict.fromkeys([self.template(which, link.node), f"{first} {second}", first])
        return tuple(self.node_words.finish(form, link.node, sys.maxsize, self.facts(link), asks=False) for form in forms)

    def page(self, link: LinkFacts) -> dict[str, Any]:
        """What the page needs to show someone's own words as they are heard; "" is a setting the node doesn't have."""
        here = self.node_words.settings(link.node)
        values = {"club": here.club, "callsign": here.callsign, **self.facts(link)}
        return {"blank": BLANK, "values": values, "work": blanks_that_work(self.facts(link))}

    def own(self, text: str, link: LinkFacts) -> str:
        """Someone's own words with their blanks filled in. Raises SoundError when that can't be done or is too long."""
        return self.node_words.finish(text, link.node, self.max_chars, self.facts(link), asks=False)


def within(forms: Sequence[str], max_chars: int) -> str:
    """The standard message as the dashboard speaks it: without its closer when that makes it too long. It isn't cut to its
    first sentence, the last of its ``forms``, as for a gate: one that is too long all the same fails, as it always did."""
    return next((form for form in forms[:-1] if len(form) <= max_chars), forms[0])


# An AMI gate takes a line under 1000 bytes, and some of that is the command before the text.
GATE_BYTES = 960


def unspoken(text: str, max_chars: int, name: str) -> str:
    """Why the AMI gate in front of ``name`` would not speak a text, spelled out as it is sent; "" when it would. It
    composes accents first."""
    text = unicodedata.normalize("NFC", text)
    if len(text) > max_chars:
        return f"{name}'s gate takes {max_chars} characters at most, and this comes to {len(text)} as it is spoken"
    if odd := next((ch for ch in text if not (ch.isalpha() or ch in SPOKEN)), ""):
        return f"{name}'s gate can't speak {f'“{odd}”' if odd.isprintable() else f'U+{ord(odd):04X}'}"
    if len(text.encode()) > GATE_BYTES:
        return f"it is too long for {name}'s gate: an accented letter counts as more than one there"
    return "" if any(map(str.isalnum, text)) else f"{name}'s gate wants a letter or digit in it"


def fitted(forms: Sequence[str], max_chars: int, said: Callable[[str], str]) -> str:
    """A standard message as such a gate takes it: the first of its ``forms`` that is short enough once it is spelled out
    (``said``), and otherwise as much as fits of the last."""
    text = ""

    def fits(part: str) -> bool:
        spoken = said(part)
        return len(spoken) <= max_chars and len(spoken.encode()) <= GATE_BYTES

    for form in forms:
        text = " ".join("".join(ch if ch.isalpha() or ch in SPOKEN else " " for ch in unicodedata.normalize("NFC", form)).split())
        if fits(text):
            return text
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
    return f"node {' '.join(node)}" if label in ("", node) else label


def _spoken_time(clock: str) -> str:
    """"7:45 PM" for 19:45; "noon" and "midnight", which 12 PM and 12 AM leave in doubt."""
    if not clock:
        return "the start time"
    hour, minute = int(clock[:2]), clock[3:]
    if clock in ("00:00", "12:00"):
        return "noon" if hour else "midnight"
    return f"{hour % 12 or 12}{'' if minute == '00' else ':' + minute} {'PM' if hour >= 12 else 'AM'}"
