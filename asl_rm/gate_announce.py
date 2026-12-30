"""Announce on one repeater behind an AMI gate, on its own radio (#154).

The repeater makes the speech itself, with the one voice its gate has, so only text plays there: what someone typed, and
the wording of a saved message. It shares its ``GateSpeaker`` with the scheduled links' alerts.

The gate makes the text first, which can take a minute. Then it plays: a polite one once the node is unkeyed, within 5
minutes, which is well inside the 10 the gate keeps it. A text that is never spoken keeps one of the node's 5 places
there until then, so whatever can be refused is refused before it is made.
"""

from __future__ import annotations

import asyncio
import logging
import unicodedata
from collections.abc import Awaitable, Callable

from .ami import AmiError
from .gate_speaker import GateSpeaker, Refused
from .link_alerts import unspoken

log = logging.getLogger("asl_rm")

# How long someone waits for the speech, also while the gate makes an alert first. Above the gate's own minute for a
# text, and below the 100 seconds after which Cloudflare gives up on an answer.
PATIENCE = 80.0


class GateAnnouncer:
    """``busy(node)`` reads whether the node is keyed now, ``clear(node)`` waits until it isn't
    (``Engine.wait_until_clear``), and ``record`` writes to the action log. What it raises is for the page as it is:
    ValueError when it can't be said there, AmiError when the gate didn't answer.
    """

    def __init__(self, gate: GateSpeaker, *, busy: Callable[[str], Awaitable[bool]], clear: Callable[[str], Awaitable[None]],
                 record: Callable[..., None]):
        self.gate = gate
        self.busy = busy
        self.clear = clear
        self.record = record
        self._making: set[str] = set()
        self._waiting: dict[str, asyncio.Task[None]] = {}

    async def limit(self, node: str) -> int:
        """How many characters the node takes, callsigns spelled out."""
        offer = await self.gate.speech(node)
        if offer.why:
            raise (AmiError if offer.silent else ValueError)(offer.why)
        return offer.max_chars or 0

    async def announce(self, node: str, text: str, most: int, actor: str, *, polite: bool, label: str) -> tuple[float, bool]:
        """Speak ``text``, finished wording of at most ``most`` characters: how many seconds it takes, and False when it
        waits for the node to clear. ``label`` is what the action log calls one that isn't played after all."""
        name = self.gate.name(node)
        spoken = self.gate.said(unicodedata.normalize("NFC", text))
        if why := unspoken(spoken, most, name):
            raise ValueError(why)
        if node in self._making:
            raise ValueError("another announcement is being prepared; try again in a moment")
        if polite and node in self._waiting:
            raise ValueError(f"an announcement is already waiting for {name} to clear")
        self._making.add(node)
        try:
            ident, seconds = await self._render(node, spoken)
            if polite and await self.busy(node):
                task = self._waiting[node] = asyncio.create_task(self._speak_when_clear(node, ident, actor, label), name=f"polite-{node}")
                task.add_done_callback(lambda _task: self._waiting.pop(node, None))
                return seconds, False
        finally:
            self._making.discard(node)
        await self._speak(node, ident, actor)
        return seconds, True

    async def close(self) -> None:
        waiting = list(self._waiting.values())
        for task in waiting:
            task.cancel()
        await asyncio.gather(*waiting, return_exceptions=True)

    async def _render(self, node: str, spoken: str) -> tuple[str, float]:
        try:
            async with asyncio.timeout(PATIENCE):
                made = await self.gate.render(node, spoken)
        except TimeoutError as exc:
            raise AmiError(f"{self.gate.name(node)}'s gate is taking too long to make the speech; try again in a moment") from exc
        except Refused as exc:
            raise ValueError(self.gate.refusal(node, str(exc))) from exc
        except AmiError as exc:
            raise AmiError(self.gate.no_answer(node, exc)) from exc
        return made.ident, made.seconds

    async def _speak(self, node: str, ident: str, actor: str) -> None:
        try:
            await self.gate.speak(node, ident)
        except Refused as exc:
            raise ValueError(self.gate.refusal(node, str(exc))) from exc
        except AmiError as exc:
            raise AmiError(self.gate.no_answer(node, exc, playing=True)) from exc
        log.info("sound: %s announced on %s through its gate", actor, node)

    async def _speak_when_clear(self, node: str, ident: str, actor: str, label: str) -> None:
        try:
            await self.clear(node)
            await self._speak(node, ident, actor)
        except (AmiError, OSError, ValueError) as exc:
            log.warning("sound: %s on %s not played: %s", label, node, exc)
            self.record(actor, "sound not played", node=node, target=label, detail=str(exc))
