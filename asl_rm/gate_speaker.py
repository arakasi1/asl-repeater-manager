"""Speaks on repeaters elsewhere, through the AMI gate in front of them: scheduled links' alerts (#153), Announce
(#154, ``gate_announce.py``) and scheduled messages (#373, ``gate_messages.py``).

``allstar-ami-gate`` answers a few commands itself, each an ordinary ``Action: Command`` on the repeater's own AMI login:

- ``gate features``: what this login may use now, on which nodes;
- ``gate sounds <node>`` and ``gate play <node> <name>``: its folder of saved sounds;
- ``gate render <node> <text>``: make speech, up to a minute, and get an id for it;
- ``gate speak <node> <id>``: play that, once, within 10 minutes.

All of it plays on the node's own RF, so it serves repeaters only: a hub's alerts go to its links.

Rendering has a session of its own, since the gate answers nothing else on it meanwhile and the pooled one polls the
node. The id belongs to the login, so the pooled session can play it.

A gate is another machine, so nothing it answers is trusted: only what has exactly the documented form is used, and its
reasons are cut short and cleaned before anyone sees them.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
import time
import unicodedata
from collections.abc import Awaitable, Callable, Hashable, Iterable
from dataclasses import dataclass
from functools import partial
from typing import Any

from .ami import AmiError, AmiNotSent
from .link_alert_player import SILENT, Alert, Broken, Clip, Offer, Skip, Unanswered, Unplayed
from .link_alerts import SOUND, STANDARD, fitted, unspoken

log = logging.getLogger("asl_rm")

# How long the pooled session waits for an answer: what AmiClient does by itself.
QUICK = 8.0
# How long it is remembered what a gate offers. An older gate logs a warning each time.
FEATURES_KEPT = 600.0
# And that it didn't answer: no longer than AlertPlayer remembers that, so that getting an alert ready again asks again.
SILENCE_KEPT = SILENT - 1
# How long a list of sounds is: the gate logs every look, and the dialog asks again with every change in its form.
SOUNDS_KEPT = 30.0
MOST_SOUNDS = 500
# The gate doesn't say how long a sound is, so this is what is allowed for one. A longer one plays on while the links
# change, which nobody but the repeater's own listeners hears.
SOUND_SECONDS = 20.0

# The gate gives up on a text after 60 s.
RENDER_SECONDS = 70.0
# How long after "already rendering" it is asked again, and for how long: it doesn't queue them.
RENDER_RETRY = 5.0
# An alert can wait this long, once asked for, before it plays. What is left of the gate's 10 minutes, it stays ready:
# each new one takes another of the 5 places a node has for texts that weren't spoken.
PLAY_ROOM = 120.0

NODES = re.compile(r"[0-9]{1,7}(?:,[0-9]{1,7})*")
SOUND_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
MAX_CHARS = re.compile(r"[1-9][0-9]{0,3}")
IDENT = re.compile(r"[0-9a-f]{16}")
AMOUNT = re.compile(r"[0-9]{1,5}(?:\.[0-9]{1,3})?")
NO_SUCH_COMMAND = "No such command"
NOT_PERMITTED = "Command not permitted by the gate"
NO_SENSE = "its answer made no sense"
LONGEST_REASON = 200

# What a gate's reason to refuse means here. It offers the login no such thing now, whatever it said before:
NOT_OFFERED = re.compile(rf"login is read-only|(?:speak|play) is not enabled|[0-9]+ is not a local node|{NOT_PERMITTED}|{NO_SUCH_COMMAND}.*")
# It can't take this text, or not now, which isn't a fault either:
NOT_TAKEN = re.compile(r"the text (?:is longer than|has) .*")
NO_ROOM = re.compile(r"[0-9]+ already has [0-9]+ rendered texts.*|[0-9]+ has had [0-9]+ texts.*")
RENDERING = re.compile(r"[0-9]+ is already rendering a text.*")
NO_SOUND = re.compile(r"no sound named .*|no such sound")
# It played nothing, because the text is gone or because it lost Asterisk, which leaves the text where it was.
TEXT_GONE = re.compile(r"no text with that id is waiting.*")
NO_ASTERISK = "Asterisk closed the session"


class Refused(Exception):
    """The gate, or whatever answers in its place, said no."""


@dataclass(frozen=True)
class Features:
    """What a login is offered: the nodes that can speak, texts of how many characters, and the nodes that can play
    saved sounds; or ``why`` it is offered nothing, and whether that is only because the gate was ``silent``."""

    speak: frozenset[str] = frozenset()
    max_chars: int = 0
    play: frozenset[str] = frozenset()
    why: str = ""
    silent: bool = False


@dataclass(frozen=True)
class Rendered:
    """A text the gate has made and keeps for ``expires`` seconds, until it is spoken."""

    ident: str
    seconds: float
    expires: float


class Remembered:
    """Answers kept for a while, by what they are about. Whoever asks while one is on its way gets that one."""

    def __init__(self) -> None:
        self._found: dict[Hashable, tuple[float, Any]] = {}
        self._asking: dict[Hashable, asyncio.Lock] = {}

    async def get(self, key: Hashable, clock: Callable[[], float], ask: Callable[[], Awaitable[tuple[Any, float]]]) -> Any:
        """The answer for ``key``; ``ask`` gives a new one and for how many seconds it is good."""
        async with self._asking.setdefault(key, asyncio.Lock()):
            until, answer = self._found.get(key, (-math.inf, None))
            if clock() >= until:
                answer, lasts = await ask()
                self._found[key] = clock() + lasts, answer
            return answer

    def forget(self, key: Hashable, when: Callable[[Any], bool] = lambda answer: True) -> None:
        """Forget the answer for ``key``, if ``when`` says so of it."""
        if key in self._found and when(self._found[key][1]):
            del self._found[key]


class GateSpeaker:
    """The gates in front of ``repeaters``: an alert's ``Speaker``, and what Announce and scheduled messages speak through
    (``speech``, ``render`` and ``speak``). One for the whole dashboard, so that a repeater's texts are made one at a time,
    whoever asked.

    ``ask(command, node, seconds, last_look)`` gives the raw answer to a command sent over
    ``node``'s AMI login, on a session of its own when ``seconds`` is more than
    ``QUICK``, and ``login(node)`` tells the logins apart. ``said(words)`` spells
    them out for the voice (``NodeWords.said``): the gate speaks just what it is sent.
    """

    def __init__(self, ask: Callable[[str, str, float, Callable[[], None] | None], Awaitable[str]], *, login: Callable[[str], Hashable],
                 repeaters: Iterable[str], name: Callable[[str], str], said: Callable[[str], str]):
        self.ask = ask
        self.login = login
        self.repeaters = frozenset(repeaters)
        self.name = name
        self.said = said
        self.clock: Callable[[], float] = time.monotonic
        self.sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
        self._features = Remembered()
        self._sounds = Remembered()
        self._rendering: dict[str, asyncio.Lock] = {}

    # ---- what a node can play ----

    async def offer(self, node: str) -> Offer:
        if node not in self.repeaters:
            return self._cannot(node, "only a repeater can play through a gate")
        found = await self._offered(node)
        if found.why:
            return self._cannot(node, found.why, found.silent)
        if node not in found.speak | found.play:
            return self._cannot(node, "it isn't one of its gate's nodes")
        sounds, no_sounds, silent = (await self._library(node) if node in found.play
                                     else ((), "its gate doesn't offer saved sounds", False))
        if node not in found.speak:
            if no_sounds:
                return self._cannot(node, no_sounds, silent)
            return Offer(no_speech="its gate doesn't offer speech", sounds=dict.fromkeys(sounds, SOUND_SECONDS))
        return Offer(sounds=dict.fromkeys(sounds, SOUND_SECONDS), no_sounds=no_sounds, max_chars=found.max_chars,
                     silent=silent)

    def _cannot(self, node: str, why: str, silent: bool = False) -> Offer:
        return Offer(f"{self.name(node)} isn't on the dashboard's own Asterisk, and {why}", silent=silent)

    async def _offered(self, node: str) -> Features:
        """What the gate offers ``node``'s login."""
        async def ask() -> tuple[Features, float]:
            try:
                try:
                    lines = await self._tell("gate features", node)
                except AmiError:
                    # The pooled session may be the trouble, so once more on one of its own.
                    lines = await self._tell("gate features", node, QUICK + 1)
            except Refused as exc:
                return Features(why=_no_gate(str(exc))), FEATURES_KEPT
            except AmiError as exc:
                return Features(why=f"its own isn't answering: {tidy(str(exc))}", silent=True), SILENCE_KEPT
            return _features(lines), FEATURES_KEPT

        return await self._features.get(self.login(node), self.clock, ask)

    async def _library(self, node: str) -> tuple[tuple[str, ...], str, bool]:
        """The gate's saved sounds, or why there is no list of them and whether that is only because it was silent."""
        async def ask() -> tuple[tuple[tuple[str, ...], str, bool], float]:
            try:
                names = await self._tell(f"gate sounds {node}", node)
            except (Refused, AmiError) as exc:
                silent = isinstance(exc, AmiError)
                return ((), f"its gate can't list its sounds: {tidy(str(exc))}", silent), SILENCE_KEPT if silent else SOUNDS_KEPT
            return (tuple(filter(SOUND_NAME.fullmatch, names))[:MOST_SOUNDS], "", False), SOUNDS_KEPT

        return await self._sounds.get(node, self.clock, ask)

    # ---- one text, for whoever asks ----

    async def speech(self, node: str, *, afresh: bool = False) -> Offer:
        """``offer`` for speech alone: ``max_chars``, or ``why`` it can't speak. The gate is asked again when it didn't
        answer before, or with ``afresh``."""
        if node not in self.repeaters:
            return self._cannot(node, "only a repeater can play through a gate")
        self._features.forget(self.login(node), lambda known: afresh or known.silent)
        found = await self._offered(node)
        if why := found.why or ("" if node in found.speak else
                                "its gate doesn't offer speech" if node in found.play else "it isn't one of its gate's nodes"):
            return self._cannot(node, why, found.silent)
        return Offer(max_chars=found.max_chars)

    def spoken(self, text: str) -> str:
        """Finished wording as the gate is to get it."""
        return self.said(unicodedata.normalize("NFC", text))

    async def render(self, node: str, spoken: str) -> Rendered:
        """Have the gate make ``spoken``, which it is sent as it is. Takes up to a minute, and longer when it is making
        another text. Raises Refused with the gate's reason, or AmiError."""
        # The end's two alerts are got ready together, someone may be using Announce, and a gate makes one at a time.
        async with self._rendering.setdefault(node, asyncio.Lock()):
            tries = int(RENDER_SECONDS // RENDER_RETRY)
            while True:
                try:
                    lines = await self._tell(f"gate render {node} {spoken}", node, RENDER_SECONDS)
                    break
                except Refused as exc:
                    tries -= 1
                    if not RENDERING.fullmatch(str(exc)) or not tries:
                        raise
                await self.sleep(RENDER_RETRY)
        said = pairs(lines[0]) if len(lines) == 1 else {}
        ident, seconds, expires = (said.get(key, "") for key in ("id", "seconds", "expires"))
        if not (IDENT.fullmatch(ident) and AMOUNT.fullmatch(seconds) and AMOUNT.fullmatch(expires)):
            raise Refused(NO_SENSE)
        return Rendered(ident, float(seconds), float(expires))

    async def speak(self, node: str, ident: str, last_look: Callable[[], None] | None = None) -> None:
        """Play a rendered text, once. Raises Refused or AmiError, and whatever ``last_look`` raises: that is called as the
        order is about to leave, after any wait for the connection, and nothing is sent when it raises."""
        await self._tell(f"gate speak {node} {ident}", node, last_look=last_look)

    @staticmethod
    def passes(reason: str) -> bool:
        """Whether what the gate refused a text for may be over in a moment. It played nothing then."""
        return reason == NO_ASTERISK or any(known.fullmatch(reason) for known in (RENDERING, NO_ROOM, TEXT_GONE))

    def refusal(self, node: str, reason: str) -> str:
        """The gate's reason in a sentence. What it offers is asked anew when it no longer offers this."""
        if NOT_OFFERED.fullmatch(reason):
            self._features.forget(self.login(node))
        return f"{self.name(node)}'s gate: {reason}"

    def no_answer(self, node: str, exc: AmiError, playing: bool = False) -> str:
        """The same for no answer; ``playing`` when it was told to play."""
        known = "" if not playing or isinstance(exc, AmiNotSent) else ", so it isn't known whether it played"
        return f"{self.name(node)}'s gate stopped answering: {tidy(str(exc))}{known}"

    # ---- playing an alert ----

    async def prepare(self, alert: Alert) -> Clip:
        node = alert.node
        if alert.say.play == SOUND:  # one of the gate's own: AlertPlayer has looked
            return Clip(SOUND_SECONDS, partial(self._play, alert, f"gate play {node} {alert.say.sound}"))
        found = await self._offered(node)
        if found.why:
            raise (Unanswered if found.silent else Skip)(self._cannot(node, found.why).why)
        text = (fitted((alert.text, *alert.shorter), found.max_chars, self.said) if alert.say.play == STANDARD
                else unicodedata.normalize("NFC", alert.text))
        spoken = self.said(text)
        if why := unspoken(spoken, found.max_chars, self.name(node)):
            raise Skip(why)
        try:
            made = await self.render(node, spoken)
        except Refused as exc:
            raise self._meaning(alert, str(exc)) from exc
        except AmiError as exc:
            # Once the gate was asked it may have made the text all the same, and that takes one of its 5 places.
            raise Unanswered(self.no_answer(node, exc), tries=3 if isinstance(exc, AmiNotSent) else 2) from exc
        return Clip(made.seconds, partial(self._play, alert, f"gate speak {node} {made.ident}"),
                    keeps=max(PLAY_ROOM, made.expires - PLAY_ROOM), says=text)

    async def _play(self, alert: Alert, command: str) -> None:
        try:
            await self._tell(command, alert.node)
        except Refused as exc:
            raise self._meaning(alert, str(exc)) from exc
        except AmiError as exc:
            # Not tried again, even where it may not have played: nobody should hear it twice.
            raise Skip(self.no_answer(alert.node, exc, playing=True)) from exc
        log.info("sound: %s played %s on %s through its gate", alert.owner, alert.what, alert.node)

    def _meaning(self, alert: Alert, reason: str) -> Skip | Broken:
        """What to make of the gate's reason for refusing an alert. Whatever isn't known is for someone to look at."""
        if NO_SOUND.fullmatch(reason):
            self._sounds.forget(alert.node)
            return Broken(f"the sound {alert.say.sound} is no longer there")
        told = self.refusal(alert.node, reason)
        if TEXT_GONE.fullmatch(reason) or reason == NO_ASTERISK:
            return Unplayed(told, lost=reason != NO_ASTERISK)
        return Skip(told) if any(known.fullmatch(reason) for known in (NOT_OFFERED, NOT_TAKEN, NO_ROOM, RENDERING)) else Broken(told)

    # ---- the wire ----

    async def _tell(self, command: str, node: str, seconds: float = QUICK, last_look: Callable[[], None] | None = None) -> list[str]:
        """The answer's lines. Raises Refused with the reason, or AmiError."""
        return answer_lines(await self.ask(command, node, seconds, last_look))


def answer_lines(raw: str) -> list[str]:
    """The ``Output:`` lines of a raw AMI reply, or Refused with its reason, also when no gate answered it."""
    headers = [(name.strip().lower(), value.strip()) for name, _, value in (line.partition(":") for line in raw.split("\n"))]
    outputs = [value for name, value in headers if name == "output"]
    # Asterisk alone may call this a success, and an old one puts it on a line with no header.
    if unknown := next((line for line in [*outputs, *raw.split("\n")] if line.startswith(NO_SUCH_COMMAND)), ""):
        raise Refused(tidy(unknown))
    said = dict(reversed(headers))
    if said.get("response", "").lower() != "success":
        raise Refused(tidy((outputs or [""])[0] or said.get("message", "")) or NO_SENSE)
    return outputs


def tidy(reason: str) -> str:
    """A reason from another machine as one short line of printable characters."""
    text = " ".join("".join(ch if ch.isprintable() else " " for ch in reason[:4 * LONGEST_REASON]).split())
    return (text[:LONGEST_REASON] + "…" if len(text) > LONGEST_REASON else text).rstrip(".")


def _no_gate(reason: str) -> str:
    """Why a login that refused ``gate features`` can't play, in words."""
    if reason.startswith(NO_SUCH_COMMAND):
        return "its own has no gate in front of it that can speak or play sounds"
    if reason == NOT_PERMITTED:
        return "its gate is an older one that can't speak or play sounds"
    return f"asking its gate what it can play failed: {reason}"


def pairs(line: str) -> dict[str, str]:
    """The ``key=value`` words of a line."""
    return dict(word.split("=", 1) for word in line.split() if "=" in word)


def _features(lines: list[str]) -> Features:
    """What the lines of ``gate features`` offer. Features and keys nobody knows yet are passed over."""
    speak, play, max_chars = frozenset(), frozenset(), 0
    for line in lines:
        feature, _, rest = line.partition(" ")
        said = pairs(rest)
        if not NODES.fullmatch(said.get("nodes", "")):
            continue
        nodes = frozenset(said["nodes"].split(","))
        if feature == "play":
            play = nodes
        elif feature == "speak" and MAX_CHARS.fullmatch(said.get("max_chars", "")):
            speak, max_chars = nodes, int(said["max_chars"])
    return Features(speak, max_chars, play, "" if speak or play else "its gate offers neither speech nor sounds to the "
                    "dashboard's login: both are off there, or can't work, or the login is read-only")
