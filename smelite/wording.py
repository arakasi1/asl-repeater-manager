"""What a message says on one node (fork feature, arakasi1/sm-elite#194).

A message can have the **blanks** ``{club}`` and ``{callsign}``, filled in from
the settings of the node it plays on. ``NodeWords.finish`` is the one place that
does it: it gives the **finished wording**, the words a node is heard saying, or
raises SoundError when one of its settings is missing or the result is too
long. Nothing is rendered or played from wording that hasn't been through it.

The finished wording is what the page shows and the log keeps. The voice gets
``NodeWords.said`` of it instead, with QST and callsigns letter by letter.

The settings are ``club``, ``callsign`` and ``message_template`` in a node's
section of nodes.ini, and ``message_template`` in ``[sounds]`` for every node
without its own. They aren't part of ``NodeInfo``, which goes to everyone who
opens the page; only ``GET /api/sounds`` sends them, to whoever may play there.
"""

from __future__ import annotations

import configparser
import logging
import re
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .sounds import SoundError, clean_text

log = logging.getLogger("smelite")

# The page uses both patterns too (js/message-words.js), so they keep to what JavaScript reads the same way.
BLANK = r"\{\s*(club|callsign)\s*\}"
# A callsign in free text, in capitals. A pattern can't know them all, so it keeps to forms that ordinary words, sizes,
# rooms and times don't take: a one-letter prefix only where one is given out whole, and a single letter after the digit
# only for US calls. Whatever is set as a node's ``callsign`` counts as one too, in any form.
CALLSIGN = (
    r"\b(?:[BFGIKMNRW][0-9Ø][A-Z]{2,3}|[KNW][0-9Ø][A-Z]|(?:A[A-L]|[KNW][A-Z])[0-9Ø][A-Z]"
    r"|[A-Z]{2}[0-9Ø][A-Z]{2,3}|[0-9][A-Z][0-9Ø][A-Z]{2,3})(?:/[A-Z0-9]{1,2})?\b"
)
_BLANK = re.compile(BLANK, re.IGNORECASE)
_SET_CALLSIGN = re.compile(r"(?=.*[0-9Ø])(?=.*[A-Z])[A-Z0-9Ø]{3,10}(?:[/-][A-Z0-9]{1,4})?")
_SAID = {"Ø": "0", "/": "slash", "-": "dash"}
NAMES = {"club": "club name", "callsign": "callsign"}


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


def has_blanks(text: str) -> bool:
    """Whether what ``text`` says depends on the node it plays on."""
    return _BLANK.search(text) is not None


class NodeWords:
    """The site's nodes as messages name them. ``name`` gives what the page calls a node."""

    def __init__(self, nodes: Mapping[str, OnAir], name: Callable[[str], str]):
        self.nodes = nodes
        self.name = name
        known = sorted({re.escape(node.callsign) for node in nodes.values() if node.callsign}, key=len, reverse=True)
        self._letters = re.compile("|".join([CALLSIGN, rf"(?i:\b(?:{'|'.join(['QST', *known])})\b)"]))

    def finish(self, text: str, node: str, limit: int) -> str:
        """The words ``text`` comes to on ``node``, at most ``limit`` characters of them."""
        if not has_blanks(text):
            return clean_text(text, limit)
        if not node:
            raise SoundError("pick the node whose club name and callsign to fill in")
        here = self.nodes.get(node, OnAir())
        asked = {blank.lower() for blank in _BLANK.findall(text)}
        if missing := [key for key in NAMES if key in asked and not getattr(here, key)]:
            raise SoundError(f"{self.name(node)} has no {' or '.join(NAMES[key] for key in missing)} set, so it can't say this: "
                             f"set {' and '.join(missing)} for {node} in nodes.ini")
        finished = _BLANK.sub(lambda blank: getattr(here, blank[1].lower()), text)
        finished = clean_text(finished, len(finished))
        if len(finished) > limit:
            raise SoundError(f"on {self.name(node)} this comes to {len(finished)} characters, and {limit} is the most")
        return finished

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
        here = {node: self.nodes.get(node, OnAir()) for node in nodes}
        return {"blank": BLANK, "callsign": CALLSIGN,
                "nodes": {node: {"club": own.club, "callsign": own.callsign, "template": own.template} for node, own in here.items()}}
