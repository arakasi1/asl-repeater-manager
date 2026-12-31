"""Plays scheduled links' alerts (fork feature, #151), on time or not at all.

An alert is got ready first, which can be slow, and played once the node has
been unkeyed for a moment, which is quick. How a node plays is a ``Speaker``:
``OwnAsterisk`` for the nodes of the Asterisk the dashboard runs beside, with
its own speech and sounds. The first speaker that can play on a node does.

An alert is never late. It has to be over ``by`` a given time, and it waits for
the node no longer than it is told to; after that it isn't played at all. Right
before it plays, ``still`` says whether it still applies. On a repeater it takes turns with what else the dashboard plays
there (turns.py): it waits for a sound that is on as it does for a busy node.

**Outside nodes never hear one.** What a hub plays goes to everything linked to
it, through our other hubs too. So before each play the links are read afresh,
from the hub on through every node of ours they lead to (``hearers.py``). One
outside node that the hub or any of those dialed, or may have dialed, and it
isn't played; the same when one of our nodes can't be read. Whoever dialed in is
that hub's own user and does hear it. While it plays, all those nodes are kept
from being linked elsewhere (``Verbs.hold``), and it doesn't begin when a
scheduled start on one of them would come before it is over.
"""

from __future__ import annotations

import asyncio
import logging
import math
import socket
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from .ami import AmiError
from .hearers import hearers
from .link_alerts import MAX_SECONDS, OFF, SOUND, STANDARD, Say, within
from .sounds import SoundBusy, SoundError, Sounds
from .turns import ALERT, TAIL, Turns
from .verbs import VerbBusy, Verbs

log = logging.getLogger("asl_rm")

# How long before it is due an alert is got ready.
AHEAD = 60.0
# How old a prepared alert may be when it is asked for: rendered speech is removed after 7 minutes. One that couldn't be
# prepared isn't tried again for as long.
FRESH = 240.0
# How long it is remembered that a node didn't answer: that may pass before the alert is due.
SILENT = 10.0
# After this long nobody asks for an alert again.
FORGOTTEN = 3600.0
# How long after something is in the way it is looked at again.
RETRY = 1.0

LOCAL, LINKS = "local", "links"


class Skip(Exception):
    """The alert isn't played, and nothing is wrong that someone has to put right."""


class Unanswered(Skip):
    """The node didn't answer, which may pass, so the alert may be got ready ``tries`` times in all."""

    def __init__(self, reason: str, tries: int = 3):
        super().__init__(reason)
        self.tries = tries


class Broken(Exception):
    """The alert can't be played until someone puts something right."""


class Unplayed(Broken):
    """The node didn't begin to play it, so it may be tried once more: with the same clip, or with a new one if it is ``lost``."""

    def __init__(self, reason: str, *, lost: bool):
        super().__init__(reason)
        self.lost = lost


@dataclass(frozen=True)
class Alert:
    """One alert of a scheduled link (``of`` tells them apart), in full: ``say`` is never off, and ``text`` is what to speak,
    as the page and the log show it. A ``Speaker`` has QST and callsigns in it spelled out for its voice.

    ``shorter`` are the forms of a standard message for where ``text`` is too long, and ``unsayable`` is why there is no
    ``text``: a blank in it that can't be filled in, say.
    """

    of: tuple[str, int, str]
    node: str
    scope: str
    owner: str
    say: Say
    text: str
    shorter: tuple[str, ...] = ()
    unsayable: str = ""

    @property
    def what(self) -> str:
        return f"the sound {self.say.sound}" if self.say.play == SOUND else f'"{self.text}"'


@dataclass(frozen=True)
class Clip:
    """An alert that is ready: how long it takes, what plays it at once, and for how many seconds it stays good.

    After it is asked for it can still be minutes before it plays, so ``keeps`` leaves room for that. ``says`` are its
    words when they aren't just the alert's.
    """

    seconds: float
    play: Callable[[], Awaitable[None]]
    keeps: float = FRESH
    says: str = ""


@dataclass(frozen=True)
class Offer:
    """What a node can play: ``why`` it can't play anything, ``no_speech`` why it can't speak, and its saved sounds
    with their lengths in seconds (None when that can't be read), or ``no_sounds`` why it has none to offer.

    ``max_chars`` is set when the node takes only texts that ``link_alerts.unspoken`` has nothing against, and
    ``silent`` when what it can't play is only because it didn't answer just now.
    """

    why: str = ""
    no_speech: str = ""
    sounds: Mapping[str, float | None] = field(default_factory=dict)
    no_sounds: str = ""
    max_chars: int | None = None
    silent: bool = False


class Speaker(Protocol):
    """One way to play on a node."""

    async def offer(self, node: str) -> Offer:
        """What ``node`` can play this way."""

    async def prepare(self, alert: Alert) -> Clip:
        """Get an alert ready for a node that can play it; may take a minute. Raises Skip, Broken or ValueError."""


# ---- the dashboard's own Asterisk ----

class OwnAsterisk:
    """The dashboard's speech and sounds library, for the nodes of the Asterisk on the same machine: it plays files there.

    ``here(node)`` tells which those are, and ``play(node, path, scope, actor)`` has Asterisk play a file.
    ``saved(sound, node)`` gives the file for a saved sound, and its length when that isn't the library's
    (``Engine.saved_sound``). ``unfiled()`` has the messages that play without a file, with about how long each takes. One
    with blanks to fill in has no length, since an alert can't ask: that keeps it from being picked, and one set before its
    message got a blank says why it doesn't play. ``said(words)`` spells them out for the voice (``NodeWords.said``).
    """

    def __init__(self, sounds: Sounds, *, here: Callable[[str], Awaitable[bool]],
                 play: Callable[[str, str, str, str], Awaitable[object]], name: Callable[[str], str], said: Callable[[str], str],
                 saved: Callable[[str, str], Awaitable[tuple[str, float | None]]], unfiled: Callable[[], Mapping[str, float | None]] = dict):
        self.sounds = sounds
        self.here = here
        self.play = play
        self.name = name
        self.said = said
        self.saved = saved
        self.unfiled = unfiled
        self._turn = asyncio.Lock()

    async def offer(self, node: str) -> Offer:
        if not await self.here(node):
            return Offer(f"{self.name(node)} isn't on the dashboard's own Asterisk, so nothing can be played there")
        return Offer("", "" if self.sounds.tts_ready() else "speech isn't installed on the dashboard's machine",
                     self.sounds.lengths() | self.unfiled())

    async def prepare(self, alert: Alert) -> Clip:
        says = ""
        if alert.say.play == SOUND:
            path, seconds = await self.saved(alert.say.sound, alert.node)
            if seconds is None:
                seconds = (await self.offer(alert.node)).sounds.get(alert.say.sound)
            if seconds is None:
                raise Broken(f"the length of the sound {alert.say.sound} can't be read")
        else:
            says = within((alert.text, *alert.shorter), self.sounds.max_chars) if alert.say.play == STANDARD else alert.text
            path, seconds = await self._speak(says)

        async def play() -> None:
            await self.play(alert.node, path, alert.scope, alert.owner)

        return Clip(seconds, play, says=says)

    async def _speak(self, text: str) -> tuple[str, float]:
        # One at a time: several repeaters can join a net in the same minute, and someone may be using Announce.
        async with self._turn:
            while True:
                try:
                    return await self.sounds.speak(text, next(iter(self.sounds.voices()), ""), self.said(text))
                except SoundBusy:
                    await asyncio.sleep(RETRY)


async def on_this_machine(host: str) -> bool:
    """Whether ``host``, a name or an address, is this machine: one of its addresses can be bound here."""
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host, 0, type=socket.SOCK_DGRAM)
    except (OSError, UnicodeError):
        return False
    for family, kind, protocol, _name, address in found:
        try:
            with socket.socket(family, kind, protocol) as probe:
                probe.bind(address)
            return True
        except OSError:
            continue
    return False


# ---- playing one ----

class AlertPlayer:
    """Plays alerts through the first of ``speakers`` that can.

    ``clear(node, seconds, clock, sleep)`` waits until a node is unkeyed
    (``Engine.wait_until_clear``). ``clock`` is the time scheduled links go by.
    ``turns`` are those on the repeaters.
    """

    def __init__(self, speakers: Sequence[Speaker], verbs: Verbs, *, clock: Callable[[], float],
                 clear: Callable[..., Awaitable[None]], turns: Turns):
        self.speakers = speakers
        self.verbs = verbs
        self.clock = clock
        self.clear = clear
        self.turns = turns
        # How waits are measured; a test has both go by its own clock.
        self.monotonic: Callable[[], float] = time.monotonic
        self.sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
        # When each alert began to be got ready, for which time in a row, and the work.
        self._ready: dict[Alert, tuple[float, int, asyncio.Task[Clip]]] = {}

    async def offer(self, node: str) -> Offer:
        """What ``node`` can play, by the first speaker that can play there at all."""
        return (await self._speaker(node))[1]

    async def _speaker(self, node: str) -> tuple[Speaker | None, Offer]:
        nowhere = Offer("nothing here can play on it")
        for speaker in self.speakers:
            offer = await speaker.offer(node)
            if not offer.why:
                return speaker, offer
            nowhere = offer
        return None, nowhere

    # ---- ahead of time ----

    def prepare(self, alert: Alert) -> asyncio.Task[Clip]:
        """Get the alert ready in the background, unless it is or was a moment ago."""
        return self._prepared(alert)[1]

    def _prepared(self, alert: Alert) -> tuple[int, asyncio.Task[Clip]]:
        """``prepare``, and for which time in a row."""
        now = self.monotonic()
        # Long gone by: another alert's count is its own business until then.
        self._ready = {kept: entry for kept, entry in self._ready.items() if not entry[2].done() or now - entry[0] <= FORGOTTEN}
        since, tried, task = self._ready.get(alert, (-math.inf, 0, None))
        if task is None or task.done() and now - since > self._keeps(task, tried):
            if task is not None and not self._failed(task):
                tried = 0
            task = asyncio.create_task(self._prepare(alert), name="scheduled link alert")
            # Why it failed is told when it is to play, if it still is by then.
            task.add_done_callback(lambda done: done.cancelled() or done.exception())
            self._ready[alert] = now, tried + 1, task
        return self._ready[alert][1:]

    @staticmethod
    def _failed(done: asyncio.Task[Clip]) -> bool:
        return done.cancelled() or done.exception() is not None

    def _keeps(self, done: asyncio.Task[Clip], tries: int) -> float:
        if not self._failed(done):
            return done.result().keeps
        why = None if done.cancelled() else done.exception()
        return SILENT if isinstance(why, Unanswered) and tries < why.tries else FRESH

    async def _prepare(self, alert: Alert) -> Clip:
        if alert.unsayable:
            raise Broken(alert.unsayable)
        speaker, offer = await self._speaker(alert.node)
        if speaker is None:
            raise (Unanswered if offer.silent else Skip)(offer.why)
        if alert.say.play == SOUND and alert.say.sound not in offer.sounds:
            if offer.no_sounds:
                raise (Unanswered if offer.silent else Skip)(offer.no_sounds)
            raise Broken(f"the sound {alert.say.sound} is no longer there")
        if alert.say.play != SOUND and offer.no_speech:
            raise Skip(offer.no_speech)
        try:
            clip = await speaker.prepare(alert)
        except (SoundError, AmiError, OSError) as exc:
            raise Broken(str(exc)) from exc
        if clip.seconds > MAX_SECONDS:
            raise Broken(f"it takes {clip.seconds:g} seconds, and {MAX_SECONDS:g} is the most")
        return clip

    async def close(self) -> None:
        """Stop what is still being prepared."""
        tasks = [task for *_, task in self._ready.values()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    # ---- on the air ----

    async def play(self, alert: Alert, *, by: float, before: str, wait: float, still: Callable[[], Awaitable[str]],
                   starts: Callable[[set[str], float], str], sending: Callable[[], None], played: Callable[[str], None]) -> None:
        """Play the alert when its node is clear, and return once it is over. Raises Skip or Broken when it isn't played.

        It is over ``by`` then, which is when ``before`` (in words) happens, and
        begins within ``wait`` seconds. ``still`` says why it no longer applies,
        "" when it does, and ``starts(nodes, until)`` what is scheduled to start
        on any of these nodes before then, "" for nothing. ``sending`` is called
        just before it is sent and ``played`` as soon as it has been, with what it was.
        """
        latest = self.monotonic() + min(wait, by - self.clock())
        clip = await self._clip(alert, latest)
        lasts, tried = clip.seconds + TAIL, False
        latest = min(latest, self.monotonic() + by - self.clock() - lasts)
        why = f"there was no time for it before {before}"
        while (room := latest - self.monotonic()) > 0:
            if playing := self.turns.playing(alert.node):
                why = playing
                await self.sleep(min(RETRY, room))
                continue
            await self._unkeyed(alert.node, room)
            if gone := await still():
                raise Skip(gone)
            if self.monotonic() > latest:
                break
            if alert.scope == LOCAL:
                if self.turns.playing(alert.node):
                    continue  # another alert there was first
                try:
                    await self._send(alert, clip, sending, played)
                except Unplayed as exc:
                    if tried:
                        raise
                    tried, why = True, str(exc)
                    if exc.lost:
                        self._ready.pop(alert, None)
                        clip = await self._clip(alert, latest)
                    continue
                await self.sleep(lasts)
                self.turns.over(alert.node)
                return
            reached = await self._reach(alert.node)
            if why := starts(reached, self.clock() + lasts):
                await self.sleep(RETRY)
                continue
            try:
                with self.verbs.hold(reached):
                    # Read again now that nothing can change them: a link made during the first look doesn't slip by.
                    if await self._reach(alert.node) <= reached and self.monotonic() <= latest:
                        try:
                            await self._send(alert, clip, sending, played)
                        except Broken:
                            await self.sleep(lasts)  # an error doesn't prove that Asterisk isn't playing it
                            raise
                        await self.sleep(lasts)
                        return
                    why = "the links kept changing"
            except VerbBusy as exc:
                why = str(exc)
            await self.sleep(RETRY)
        raise Skip(why)

    async def _clip(self, alert: Alert, latest: float) -> Clip:
        while True:
            tries, task = self._prepared(alert)
            await asyncio.sleep(0)
            while not task.done():
                if self.monotonic() >= latest:
                    raise Skip("it wasn't ready in time")
                await self.sleep(0.5)
            try:
                return task.result()
            except Unanswered as exc:
                again = SILENT + RETRY
                if tries >= exc.tries or self.monotonic() + again >= latest:
                    raise
                await self.sleep(again)

    async def _unkeyed(self, node: str, room: float) -> None:
        try:
            await self.clear(node, room, self.monotonic, self.sleep)
        except ValueError as exc:  # StayedBusy
            raise Skip(str(exc)) from exc

    async def _send(self, alert: Alert, clip: Clip, sending: Callable[[], None], played: Callable[[str], None]) -> None:
        sending()
        try:
            with self.turns.order(alert.node, clip.seconds, ALERT) as leaves:
                leaves()
                await clip.play()
        except (AmiError, ValueError, OSError) as exc:
            raise Broken(str(exc).removeprefix("Error: ") or "Asterisk did not answer") from exc
        played(f'"{clip.says}"' if clip.says else alert.what)

    async def _reach(self, hub: str) -> set[str]:
        """Our nodes that hear what ``hub`` plays to its links; raises Skip when an outside node one of them dialed would too."""
        heard = await hearers(self.verbs, hub)
        if heard.doubts:
            raise Skip(next(iter(heard.doubts.values())))
        return heard.ours


def wanted(say: Say) -> bool:
    """Whether the alert is on."""
    return say.play != OFF
