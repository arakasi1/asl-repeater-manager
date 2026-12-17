"""What a message says on one node (fork feature, arakasi1/sm-elite#194).

A message can have **blanks**, each a name in braces. ``{club}`` and
``{callsign}`` are filled in from the settings of the node it plays on. Any
other, such as ``{event}``, is filled in by whoever plays or schedules it
(arakasi1/sm-elite#197). In a scheduled link's alert nobody can be asked, so
there the link fills in a few more and any other is refused (link_alerts.py,
arakasi1/sm-elite#201). ``NodeWords.finish`` is the one place that does it: it
gives the **finished wording**, the words a node is heard saying, or raises
SoundError when a setting is missing, a blank is left empty or the result is too
long. Nothing is rendered or played from wording that hasn't been through it.

The finished wording is what the page shows and the log keeps. The voice gets
``NodeWords.said`` of it instead, with QST and callsigns letter by letter.

The settings are ``club``, ``callsign`` and ``message_template`` in a node's
section of nodes.ini, and ``message_template`` in ``[sounds]`` for every node
without its own. They aren't part of ``NodeInfo``, which goes to everyone who
opens the page; only ``GET /api/sounds`` and ``/api/scheduled-links/alerts`` send
them, to whoever may play there.
"""

from __future__ import annotations

import configparser
import logging
import re
import unicodedata
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .sounds import SoundError, clean_text

log = logging.getLogger("smelite")

# The page uses both patterns too (js/message-words.js, and js/link-alerts.js the first), so they keep to what JavaScript reads the same way.
# With one space at most between words, as clean_text leaves them.
BLANK = r"\{ ?([^{}\s](?:[^{}]{0,28}[^{}\s])?) ?\}"
# A callsign in free text, in capitals. A pattern can't know them all, so it keeps to forms that ordinary words, sizes,
# rooms and times don't take: a one-letter prefix only where one is given out whole, and a single letter after the digit
# only for US calls. Whatever is set as a node's ``callsign`` counts as one too, in any form.
CALLSIGN = (
    r"\b(?:[BFGIKMNRW][0-9Ø][A-Z]{2,3}|[KNW][0-9Ø][A-Z]|(?:A[A-L]|[KNW][A-Z])[0-9Ø][A-Z]"
    r"|[A-Z]{2}[0-9Ø][A-Z]{2,3}|[0-9][A-Z][0-9Ø][A-Z]{2,3})(?:/[A-Z0-9]{1,2})?\b"
)
_BLANK = re.compile(BLANK)
_SET_CALLSIGN = re.compile(r"(?=.*[0-9Ø])(?=.*[A-Z])[A-Z0-9Ø]{3,10}(?:[/-][A-Z0-9]{1,4})?")
_SAID = {"Ø": "0", "/": "slash", "-": "dash"}
NAMES = {"club": "club name", "callsign": "callsign"}
BRACES = "write a blank as {event}: one name of up to 30 characters between { and }, and no other { or }"


@dataclass(frozen=True)
class OnAir:
    """How one node names itself in messages, and what a new message there starts with. "" is not set."""

    club: str = ""
    callsign: str = ""
    template: str = ""


def load(nodes_file: Path, template: str) -> dict[str, OnAir]:
    """Each section's settings in nodes.ini, with ``template`` for those that have none of their own."""
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.read(nodes_file, encoding="utf-8")
    return {name.strip(): OnAir(_club(parser[name]), _callsign(parser[name]),
                                _one_line(parser[name].get("message_template", "")) or _one_line(template))
            for name in parser.sections()}


def _one_line(text: str) -> str:
    return " ".join("".join(" " if unicodedata.category(ch)[0] == "C" else ch for ch in text).split())


def _club(entry: configparser.SectionProxy) -> str:
    club = _one_line(entry.get("club", ""))
    if "{" in club or "}" in club:  # it fills a blank, so one of its own would be spoken as typed
        log.warning("nodes.ini [%s]: ignoring club = %s (it can't have { or } in it)", entry.name, club)
        return ""
    return club


def _callsign(entry: configparser.SectionProxy) -> str:
    callsign = entry.get("callsign", "").strip().upper()
    if callsign and not _SET_CALLSIGN.fullmatch(callsign):
        log.warning("nodes.ini [%s]: ignoring callsign = %s (expected one callsign, such as N0CALL)", entry.name, callsign)
        return ""
    return callsign


def _blanks(text: str) -> list[str]:
    return [name.lower() for name in _BLANK.findall(_one_line(text))]


def has_blanks(text: str) -> bool:
    """Whether what ``text`` says depends on the node it plays on, or on what someone fills in."""
    return bool(_blanks(text))


def to_fill(text: str) -> list[str]:
    """The blanks in ``text`` that someone has to fill in, each once, in order. {Event} and {event} are one."""
    return [name for name in dict.fromkeys(_blanks(text)) if name not in NAMES]


def fill(text: str, words: object) -> dict[str, str]:
    """What ``words`` puts in each blank of ``text``, and nothing else it may hold.

    Raises SoundError when one is left empty, or has a brace in it, which could pass for another blank.
    """
    given = {str(name).lower(): value for name, value in words.items()} if isinstance(words, Mapping) else {}
    filled = {name: _one_line(value) if isinstance(value := given.get(name), str) else "" for name in to_fill(text)}
    if empty := [name for name, value in filled.items() if not value]:
        raise SoundError(f"fill in {' and '.join(empty)} first")
    for name, value in filled.items():
        if "{" in value or "}" in value:
            raise SoundError(f"what you fill in for {name} can't have {{ or }} in it")
    return filled


def _has_stray(text: str) -> bool:
    """Whether ``text`` has a brace that isn't part of a blank."""
    return bool(re.search("[{}]", _BLANK.sub("", _one_line(text))))


def refuse_braces(text: str) -> None:
    """Raise SoundError when ``text`` has a brace that isn't part of a blank. Not asked when a message plays: one saved
    before blanks could be written goes on as it was."""
    if _has_stray(text):
        raise SoundError(BRACES)


def _refuse_others(text: str, names: Collection[str]) -> None:
    """Raise SoundError when ``text`` has a blank that is neither a node's setting nor one of ``names``, or a stray brace."""
    work = blanks_that_work(names)
    if others := [name for name in to_fill(text) if name not in names]:
        raise SoundError(f"{_listed(others)} can't be filled in: {work}")
    if _has_stray(text):
        raise SoundError(f"{{ and }} are only for blanks: {work}")


def blanks_that_work(names: Iterable[str]) -> str:
    """Names the blanks of a text in which only a node's settings and ``names`` can be filled in."""
    return f"the blanks that work here are {_listed([*NAMES, *names])}"


def _listed(names: list[str]) -> str:
    """The blanks as they are written: "{club}, {name} and {start}"."""
    written = [f"{{{name}}}" for name in names]
    return " and ".join(filter(None, [", ".join(written[:-1]), written[-1]]))


class NodeWords:
    """The site's nodes as messages name them. ``name`` gives what the page calls a node."""

    def __init__(self, nodes: Mapping[str, OnAir], name: Callable[[str], str]):
        self.nodes = nodes
        self.name = name
        known = sorted({re.escape(node.callsign) for node in nodes.values() if node.callsign}, key=len, reverse=True)
        self._letters = re.compile("|".join([CALLSIGN, rf"(?i:\b(?:{'|'.join(['QST', *known])})\b)"]))

    def settings(self, node: str) -> OnAir:
        """What ``node`` has set; all of it empty when nothing is."""
        return self.nodes.get(node, OnAir())

    def finish(self, text: str, node: str, limit: int, words: object = None, *, asks: bool = True) -> str:
        """The words ``text`` comes to on ``node``, at most ``limit`` characters of them.

        ``words`` has what someone filled in, by the blank's name. Without ``asks`` nobody can be asked for more, so
        ``words`` has every blank there is besides the node's settings, and any other is refused, as a stray brace is.
        """
        if not asks:
            if has_blanks(text):  # first, as in _filled_in: it bounds how many names the message can hold
                self._refuse_long(len(_BLANK.sub("x", clean_text(text, len(text)))), node, limit, least=True)
            _refuse_others(text, dict(words or {}))
        return self._filled_in(text, node, limit, words) if has_blanks(text) else clean_text(text, limit)

    def refuse_hopeless(self, text: str, node: str, limit: int) -> None:
        """Raise SoundError when ``text`` can't be said on ``node`` whatever is filled in."""
        self._filled_in(text, node, limit, dict.fromkeys(to_fill(text), "x"), least=True)

    def _filled_in(self, text: str, node: str, limit: int, words: object, least: bool = False) -> str:
        """``finish`` for a text with blanks. With ``least``, ``words`` are the shortest there can be.

        The length is worked out before anything is put in: a short request can ask for gigabytes. It is that of the
        result, since neither the text nor a value has spaces to lose.
        """
        text = clean_text(text, len(text))
        uses = Counter(_blanks(text))
        outside = len(_BLANK.sub("", text))
        # Nothing filled in is empty. This also bounds wording as it is stored, and how many names a message below can hold.
        self._refuse_long(outside + uses.total(), node, limit, least=True)
        asked = NAMES.keys() & uses.keys()
        if asked and not node:
            raise SoundError("pick the node whose club name and callsign to fill in")
        here = self.settings(node)
        if missing := [key for key in NAMES if key in asked and not getattr(here, key)]:
            raise SoundError(f"{self.name(node)} has no {' or '.join(NAMES[key] for key in missing)} set, so it can't say this: "
                             f"set {' and '.join(missing)} for {node} in nodes.ini")
        values = {**fill(text, words), **{key: getattr(here, key) for key in asked}}
        self._refuse_long(outside + sum(len(values[name]) * count for name, count in uses.items()), node, limit, least)
        # In one pass, so nothing that was filled in is taken for a blank.
        return _BLANK.sub(lambda blank: values[blank[1].lower()], text)

    def _refuse_long(self, length: int, node: str, limit: int, least: bool) -> None:
        if length > limit:
            where = f"on {self.name(node)} " if node else ""
            comes = f"at least {length} characters once it is filled in" if least else f"{length} characters"
            raise SoundError(f"{where}this comes to {comes}, and {limit} is the most")

    def said(self, finished: str) -> str:
        """``finished`` as the voice is to have it: QST and callsigns letter by letter.

        With a comma after each, since between spaces Piper reads an A as the word "a".
        """
        def letters(found: re.Match[str]) -> str:
            parts = [_SAID.get(ch, ch) for ch in found[0].upper()]
            runs_on = parts[-1] == "A" and re.match(r"\s+[^\s.,;:!?…]", finished[found.end():])
            return ", ".join(parts) + ("," if runs_on else "")

        return self._letters.sub(letters, finished)

    def page(self, nodes: Iterable[str]) -> dict[str, Any]:
        """What the page needs to show the finished wording on each of ``nodes``."""
        here = {node: self.settings(node) for node in nodes}
        return {"blank": BLANK, "braces": BRACES, "callsign": CALLSIGN,
                "nodes": {node: {"club": own.club, "callsign": own.callsign, "template": own.template} for node, own in here.items()}}
