"""Scheduled messages on a repeater behind an AMI gate (#373): whether one can be said there, and saying it.

The repeater speaks the wording itself, so a message needs wording, and the gate's limit counts, with callsigns spelled
out. The dashboard's files, voices and limit don't matter. It goes through the one ``GateSpeaker``, like the alerts of
scheduled links and Announce.

Setting one asks the gate (``ask``), and what comes back is what its check goes by (``wording``), so nothing is awaited
between that and saving it. A gate that doesn't answer keeps nobody from setting one. The lists never ask (``known``).

Playing one is ``ready``: the gate makes the text and gives an id for it, good for one play within 10 minutes. Whatever
can be checked is checked first, since a text that is never spoken keeps one of the node's 5 places there until then.
What may pass raises ``TryAgain``, and ``ScheduledActions`` decides how often and until when.
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Callable
from dataclasses import dataclass

from .ami import AmiError, AmiNotSent
from .gate_speaker import SILENCE_KEPT, TEXT_GONE, GateSpeaker, Refused
from .link_alerts import GATE_BYTES, unspoken
from .messages import Messages
from .schedule import Job
from .scheduled_actions import Ready, TryAgain
from .sounds import SoundError

log = logging.getLogger("asl_rm")

# How long someone who sets a message waits for the gate to say what it takes.
PATIENCE = 5.0
# How long before the gate drops a text it is made anew: the order to play takes a moment to get there.
SPARE = 10.0


@dataclass(frozen=True)
class Gate:
    """What is known of a gate: it takes texts of up to ``limit`` characters. ``unchecked`` is what to tell when it didn't
    answer, so that the message may turn out not to be sayable there."""

    limit: int
    unchecked: str = ""


class GateMessages:
    def __init__(self, gate: GateSpeaker, messages: Messages):
        self.gate = gate
        self.messages = messages
        self._limits: dict[str, int] = {}  # what each gate said last
        self._silent: dict[str, float] = {}  # until when it is remembered that one didn't answer

    async def ask(self, node: str, *, afresh: bool = True) -> Gate:
        """What the gate takes now. Raises ValueError with the reason when it answers and can't speak.

        Without ``afresh`` an answer from a moment ago will do: the form asks with every change in it.
        """
        now = self.gate.clock
        if afresh or now() >= self._silent.get(node, -math.inf):
            try:
                async with asyncio.timeout(PATIENCE):
                    offer = await self.gate.speech(node, afresh=afresh)
            except TimeoutError:
                offer = None
            if offer is not None and not offer.silent:
                self._silent.pop(node, None)
                if offer.why:
                    raise ValueError(offer.why)
                self._limits[node] = offer.max_chars or 0
                return Gate(self._limits[node])
            self._silent[node] = now() + SILENCE_KEPT
        return Gate(GATE_BYTES, f"{self.gate.name(node)}'s gate didn't answer, so it couldn't be checked that it can say this")

    def known(self, node: str) -> Gate:
        """The same without asking: by what the gate said last, and before that by what no gate takes."""
        return Gate(self._limits.get(node, GATE_BYTES))

    def wording(self, job: Job, limit: int) -> str:
        """The finished wording of the job's message. Raises SoundError when a gate with that ``limit`` can't say it."""
        text = self.messages.wording(job.node, job.sound, GATE_BYTES, job.words)  # so that one reason tells of the limit
        if why := unspoken(self.gate.spoken(text), limit, self.gate.name(job.node)):
            raise SoundError(why)
        return text

    async def ready(self, job: Job) -> Ready:
        """Have the gate make the message. Raises TryAgain when it couldn't now, and ValueError when it can't."""
        node = job.node
        self.wording(job, GATE_BYTES)
        offer = await self.gate.speech(node, afresh=True)
        if offer.why:
            raise (TryAgain if offer.silent else ValueError)(offer.why)
        limit = offer.max_chars or 0
        text = self.wording(job, limit)
        try:
            made = await self.gate.render(node, self.gate.spoken(text))
        except Refused as exc:
            raise self._refused(node, str(exc)) from exc
        except AmiError as exc:
            raise TryAgain(self.gate.no_answer(node, exc)) from exc
        until, gone = self.gate.clock() + made.expires - SPARE, False

        def current() -> bool:
            return not gone and self.gate.clock() < until and self.wording(job, limit) == text

        async def play(last_look: Callable[[], None]) -> None:
            nonlocal gone
            try:
                await self.gate.speak(node, made.ident, last_look)
            except Refused as exc:
                gone = bool(TEXT_GONE.fullmatch(str(exc)))
                raise self._refused(node, str(exc)) from exc
            except AmiNotSent as exc:
                raise TryAgain(self.gate.no_answer(node, exc)) from exc
            except AmiError as exc:  # it may be on the air, and nobody should hear it twice
                raise AmiError(self.gate.no_answer(node, exc, playing=True)) from exc
            log.info("sound: %s's %s played on %s through its gate", job.owner, job.sound, node)

        return Ready(current, play, made.seconds)

    def _refused(self, node: str, reason: str) -> ValueError:
        return (TryAgain if self.gate.passes(reason) else ValueError)(self.gate.refusal(node, reason))
