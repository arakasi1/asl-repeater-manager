"""Speech made for the node a message plays on (fork feature, arakasi1/sm-elite#194).

A message that says ``{club}`` or ``{callsign}`` sounds different on each node,
so its one file in ``announcements/`` isn't enough, and one with blanks to fill
in has no file. Nor has any message after a settings restore on another machine.
The speech for each finished wording is kept in a folder of the dashboard's own
in the data folder, named after the voice, its speed and the very words given to it. So one
wording is made once and used wherever and whenever it comes up, and a changed
message or setting can't be played from old speech: it has another name.
``tidy`` removes what nothing says any more.

Nothing here needs the root helper, so a message plays with saving turned off
too. Asterisk can't read the data folder: ``play_file`` gives it a copy next to
typed speech, which is removed once it can no longer be waiting to play.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path

from .sounds import POLITE_WAIT, SoundError, Sounds, ensure_tts_dir, tts_dir

log = logging.getLogger("smelite")


@dataclass(frozen=True)
class Speech:
    """Finished wording to be spoken: ``text`` as it is shown, ``said`` as the voice gets it."""

    text: str
    said: str
    voice: str
    speed: str = ""

    @property
    def file(self) -> str:
        # The voice's own speed adds nothing, so speech kept before there were speeds is still found.
        pace = f"\n{self.speed}" if self.speed else ""
        return hashlib.sha256(f"{self.voice}\n{self.said}{pace}".encode()).hexdigest() + ".ul"


class MessageAudio:
    """The speech that is kept, each in a file of ``folder``."""

    def __init__(self, sounds: Sounds, folder: Path):
        self.sounds = sounds
        self.folder = folder
        # One is made at a time, so two nodes with the same wording at the same minute share it.
        self._making = asyncio.Lock()

    def kept(self, speech: Speech) -> bool:
        """Whether ``speech`` can play without being made first. The demo makes none."""
        return self.sounds.demo or (self.folder / speech.file).is_file()

    def makeable(self, speech: Speech) -> Speech:
        """``speech``, in the first installed voice when it isn't kept and its own voice is gone."""
        return speech if self.kept(speech) else replace(speech, voice=self.sounds.voice_for(speech.voice))

    def refuse_unmakeable(self, speech: Speech) -> None:
        """Raise SoundError when ``speech`` isn't kept and can't be made here."""
        if self.kept(speech):
            return
        if not self.sounds.tts_ready():
            raise SoundError("text-to-speech isn't installed, so it can't be spoken")

    def keep(self, speech: Speech, audio: bytes) -> None:
        """Keep speech for the next time. Without room for it, it is made again then."""
        target = self.folder / speech.file
        fresh = target.with_suffix(".new")
        try:
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            fresh.write_bytes(audio)
            fresh.replace(target)
        except OSError as exc:
            log.warning("sound: could not keep speech in %s: %s", self.folder, exc.strerror)

    async def play_file(self, speech: Speech, keep: bool = True) -> tuple[str, float]:
        """A file for Asterisk to play (its path without extension) and its length, made first unless it is kept.

        With ``keep`` off, what is made now isn't kept: words someone filled in for one play rarely come up again.
        """
        if self.sounds.demo:
            return await self.sounds.speak(speech.text, speech.voice, speed=speech.speed)
        async with self._making:
            try:
                audio = (self.folder / speech.file).read_bytes()
            except OSError:
                audio = await self._make(speech)
                if keep:
                    self.keep(speech, audio)
        seconds = round(len(audio) / 8000, 1)
        return self._lend(audio, seconds), seconds

    async def _make(self, speech: Speech) -> bytes:
        self.refuse_unmakeable(speech)
        base, _ = await self.sounds.speak(speech.text, speech.voice, speech.said, wait=True, speed=speech.speed)
        made = Path(base + ".ul")
        try:
            return made.read_bytes()
        finally:
            made.unlink(missing_ok=True)

    @staticmethod
    def _lend(audio: bytes, seconds: float) -> str:
        path = ""
        try:
            fd, path = tempfile.mkstemp(prefix="tts-", suffix=".ul", dir=ensure_tts_dir(tts_dir()))
            with os.fdopen(fd, "wb") as handle:
                handle.write(audio)
                os.fchmod(handle.fileno(), 0o644)  # for Asterisk; the service's umask would keep it private
        except OSError as exc:
            if path:
                Path(path).unlink(missing_ok=True)
            raise SoundError(f"the speech can't be put where Asterisk reads it: {exc.strerror}") from exc
        # As long as Sounds.speak leaves typed speech: it may wait for a quiet moment first.
        asyncio.get_running_loop().call_later(seconds + 120 + POLITE_WAIT, Path(path).unlink, True)
        return path.removesuffix(".ul")

    def tidy(self, wanted: Iterable[Speech]) -> None:
        """Remove all speech but ``wanted``. One that is about to play has its copy."""
        names = {speech.file for speech in wanted}
        try:
            for path in list(self.folder.iterdir()):
                if path.name not in names:
                    path.unlink(missing_ok=True)
        except FileNotFoundError:
            pass  # nothing was ever kept
        except OSError as exc:
            log.warning("sound: could not tidy %s: %s", self.folder, exc.strerror)
