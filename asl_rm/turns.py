"""Whose turn it is on a repeater (#375): a scheduled link's alert or a scheduled message, one at a time.

The alerts are link_alert_player.py's and the messages scheduled_actions.py's. An alert goes first, since it can't be
late: a message doesn't begin while one is due, nor when it would still be on as one comes due.
What is due is the scheduled links' to say, looked up each time it matters, so an alert that is skipped, fails or no
longer applies is in nobody's way and nothing has to be given back. An alert only waits for what is on already.

A sound counts as on from when the order to play it leaves until its length and ``TAIL`` have passed. That goes by the
clock, so whatever becomes of who ordered it, the repeater is free again after that. Announce by hand takes no turns, nor do an
admin's other scheduled sounds, and hubs have none.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Collection, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from .ami import AmiError, AmiNotSent, AmiRejected

# app_rpt starts a sound a moment after it is told to, so it isn't over until this long after its own length.
TAIL = 5.0

ALERT, MESSAGE_ON = "a scheduled link's alert", "a scheduled message"


@dataclass(frozen=True)
class _Sound:
    """What is on. Without times the order to play it isn't answered yet, however long that takes."""

    what: str
    begins: float = -math.inf
    ends: float = math.inf


class Turns:
    """The turns on each of ``repeaters``; on any other node nothing is ever in the way.

    ``due(node)`` is when the next alert there may be due, by ``clock``: a time that has passed while one is, and
    infinity when none is known of.
    """

    def __init__(self, repeaters: Collection[str] = (), *, name: Callable[[str], str] = str,
                 clock: Callable[[], float] = time.time, due: Callable[[str], float] = lambda node: math.inf):
        self.repeaters = repeaters
        self.name = name
        self.clock = clock
        self.due = due
        self._on: dict[str, _Sound] = {}

    def playing(self, node: str) -> str:
        """What is on, in words: all that an alert waits for. "" for nothing."""
        sound = self._on.get(node)
        # A clock that was set back would have it end much later, so then it is taken to be over.
        if node not in self.repeaters or sound is None or not sound.begins <= self.clock() < sound.ends:
            return ""
        return f"{sound.what} was still playing on {self.name(node)}"

    def in_the_way(self, node: str, seconds: float) -> str:
        """Why a message of ``seconds`` can't begin now; "" when it can."""
        if node in self.repeaters and self.due(node) < self.clock() + seconds + TAIL:
            return f"{ALERT} goes first on {self.name(node)}"
        return self.playing(node)

    def over(self, node: str) -> None:
        """What was on has been waited out, so the clock isn't needed to tell."""
        self._on.pop(node, None)

    @contextmanager
    def order(self, node: str, seconds: float, what: str) -> Iterator[Callable[[], None]]:
        """Around the order to play one sound. Call what this gives as the order leaves, with no wait since it was asked
        whether anything is on or in the way.

        When the order fails and surely nothing plays, the turn is over at once. One that got no answer, or that nobody
        waited out, may have been carried out.
        """
        mine: _Sound | None = None

        def leaves() -> None:
            nonlocal mine
            mine = self._on[node] = _Sound(what)

        silent = False
        try:
            yield leaves
        except Exception as exc:
            silent = not _may_play(exc)
            raise
        finally:
            if mine is not None:
                now = self.clock()
                self._on[node] = _Sound(what, now, now if silent else now + seconds + TAIL)


def _may_play(failure: Exception) -> bool:
    """Whether the node may be playing it after all: the order went out and no answer came. That is an AmiError, or what
    was raised from one."""
    lost = failure if isinstance(failure, AmiError) else failure.__cause__
    return isinstance(lost, AmiError) and not isinstance(lost, (AmiNotSent, AmiRejected))
