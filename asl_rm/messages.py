"""Saved messages (fork feature, #192): what Announce can play, with the wording behind it.

A message is a sound in ``announcements/`` plus what is known about it: its
title and, for a typed one, its wording, its voice and a digest of the audio
made from them. Playing uses that audio and renders nothing. A recording, and a
sound saved before messages were kept, has no wording; one nobody has edited
since has no row here either, and is listed all the same.

A message's ``name`` is its sound's name in the library (``announcements/net``).
It is made from the title when the message is saved and never changes after
that, so whatever plays the sound by name (a scheduled action, a scheduled
link's alert) goes on working, with the new wording, once it is edited.

The audio is written first and the wording after it. Rendering touches no saved
file and the root helper swaps a file in one step, so a failure in either leaves
both as they were. Anything else that parts the two (a settings restore, which
brings no audio back, or a file changed by hand) shows in the digest. The list
says so, and the message is spoken from its wording when it plays, like the ones
below, until its audio is made again. A recording without its file can't play.

What a message says can depend on the node it plays on (``wording.py``). One
that does is spoken for that node when it plays (``on``), and the file under
its name holds what it says on the node it was saved on. So nothing may play a
message straight from its file: ``Engine.saved_sound`` is the way.

A message with blanks that someone fills in, such as ``{event}``
(#197), has nothing to say until then, so it has no file at
all, and is listed without a length. The words come with each play, and each
schedule keeps its own.

What is scheduled of a message goes with it (message_schedule.py).

Only sites with node roles have messages. ``refuses_messages`` decides who may
change them, on every site.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import sqlite3
import time
import unicodedata
from collections.abc import Collection
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from .message_audio import MessageAudio, Speech
from .scheduled_links import clean_name
from .sounds import ANNOUNCE_DIR, ANNOUNCE_NAME, SOUND_EXTS, SoundError, Sounds, clean_text, speed_scale
from .store import SQLiteStore
from .wording import NodeWords, fill, has_blanks, refuse_braces, to_fill

if TYPE_CHECKING:
    from .auth import User
    from .message_schedule import MessageSchedules
    from .monitor import Engine

log = logging.getLogger("asl_rm")

MAX_TITLE = 60
MAX_NAME = 40  # what ANNOUNCE_NAME and the root helper allow
PREFIX = ANNOUNCE_DIR + "/"
CHARS_A_SECOND = 14  # about how fast the voices speak
# Whether a message's audio is the one made from its wording.
OK, MISSING, CHANGED = "ok", "missing", "changed"


class MessageGone(SoundError):
    """The message asked for isn't there (any more)."""


def refuses_messages(engine: Engine, user: User | None) -> str:
    """Why ``user`` may not write, upload, edit or delete messages; "" when they may.

    Without node roles only admins may, as ever. With them operators may too, any message and not only their own,
    as long as the site offers it ([admin] enabled or [sounds] uploads).
    """
    if not engine.settings.has_roles():
        return "" if user is not None and user.allows("admin") else "admin required"
    if user is None or not user.allows("operator"):
        return "operator required"
    if not (engine.admin.enabled or engine.settings.sounds_uploads):
        return "saving is off on this server: [admin] enabled and [sounds] uploads are both no"
    return ""


@dataclass(frozen=True)
class Message:
    """One message as stored. ``text`` is "" for a recording, and then so are ``voice``, ``speed`` and ``digest``."""

    name: str
    title: str
    text: str = ""
    voice: str = ""
    digest: str = ""
    speed: str = ""  # one of SPEEDS, or "" for the voice's own
    id: int | None = None

    @property
    def short(self) -> str:
        """The name of its file, as the root helper takes it."""
        return self.name.removeprefix(PREFIX)


class MessageStore(SQLiteStore):
    """What is known about each saved sound, by its name in the library."""

    tables = ("messages",)

    def _init(self) -> None:
        # AUTOINCREMENT: the id of a deleted message is never given to another one.
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                title TEXT NOT NULL,
                text TEXT NOT NULL DEFAULT '',
                voice TEXT NOT NULL DEFAULT '',
                digest TEXT NOT NULL DEFAULT '',
                updated REAL NOT NULL
            );
            """
        )
        if "speed" not in {row["name"] for row in self._db.execute("PRAGMA table_info(messages)")}:
            self._db.execute("ALTER TABLE messages ADD COLUMN speed TEXT NOT NULL DEFAULT ''")

    @staticmethod
    def _message(row: sqlite3.Row) -> Message:
        return Message(**{key: row[key] for key in ("name", "title", "text", "voice", "digest", "speed", "id")})

    def messages(self) -> list[Message]:
        return [self._message(row) for row in self._db.execute("SELECT * FROM messages ORDER BY id")]

    def get(self, name: str) -> Message | None:
        row = self._db.execute("SELECT * FROM messages WHERE name = ?", (name,)).fetchone()
        return None if row is None else self._message(row)

    def put(self, message: Message) -> Message:
        """Store ``message``, in place of the one with its name, whose id it keeps."""
        with self._db:
            self._db.execute(
                "INSERT INTO messages (name, title, text, voice, digest, speed, updated) VALUES (?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT (name) DO UPDATE SET title = excluded.title, text = excluded.text, voice = excluded.voice,"
                " digest = excluded.digest, speed = excluded.speed, updated = excluded.updated",
                (message.name, message.title, message.text, message.voice, message.digest, message.speed, time.time()))
        return self.get(message.name)

    def delete(self, name: str) -> None:
        with self._db:
            self._db.execute("DELETE FROM messages WHERE name = ?", (name,))


def clean_title(title: str) -> str:
    title = clean_name(title)
    if len(title) > MAX_TITLE:
        raise SoundError(f"keep the title under {MAX_TITLE} characters")
    return title


def short_name(title: str) -> str:
    """A file name made from a title: "Café: net at 8!" is cafe-net-at-8, and one with no usable letter is message."""
    plain = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:MAX_NAME].rstrip("-") or "message"


def _full(name: str) -> str:
    """A message's name in the library, however the request gave it ("net" or "announcements/net")."""
    return PREFIX + name.removeprefix(PREFIX)


class Messages:
    """The saved messages over the sounds library. Every change to one, whatever made it, goes through here."""

    def __init__(self, store: MessageStore, sounds: Sounds, schedules: MessageSchedules, words: NodeWords | None = None):
        self.store = store
        self.sounds = sounds
        self.schedules = schedules
        self.words = words or NodeWords({}, str)
        self.speeches = MessageAudio(sounds, store.path.parent / "message-audio")
        # One change at a time, from rendering to storing, so wording and audio always belong together.
        self._lock = asyncio.Lock()
        self._digests: dict[str, tuple[tuple[int, int], str]] = {}
        self.tidy()  # a node's settings may have changed since the last start

    # ---- on a node ----

    def on(self, node: str, name: str, words: object = None) -> Speech | None:
        """What the message ``name`` says on ``node`` when that depends on the node or on the ``words`` someone filled in,
        or when its file isn't the audio of its wording, else None: its file is what plays.

        Raises SoundError when it can't be said there: a blank is left empty, say. In place of a voice that is gone,
        the first installed one says it.
        """
        message = self.store.get(name)
        if message is None or not (has_blanks(message.text) or self._lost(message, self._files())):
            return None
        speech = self._speech(message, node, words)
        self.speeches.refuse_unmakeable(speech)
        return speech

    def wording(self, node: str, name: str, limit: int, words: object = None) -> str:
        """The finished wording of the message ``name`` on ``node``, which speaks it itself, so no file or voice here
        matters. Raises SoundError when it has none, or can't be said there."""
        message = self.store.get(name)
        if message is None or not message.text:
            self.sounds.resolve(name)
            raise SoundError(f"this one has no wording, and {self.words.name(node)} can only speak: it can't play the dashboard's recordings")
        return self.words.finish(message.text, node, limit, words)

    def asks(self, name: str) -> list[str]:
        """The blanks someone has to fill in before the message ``name`` can play."""
        message = self.store.get(name)
        return to_fill(message.text) if message is not None else []

    def unfiled(self) -> dict[str, float | None]:
        """The messages that don't play from a file of their own on any node, and how long each takes in seconds: about, as
        the speech may still have to be made, and None for one that someone has to fill in first."""
        files, found = self._files(), {}
        for message in self.store.messages():
            if to_fill(message.text):
                found[message.name] = None
            elif self._lost(message, files):
                found[message.name] = round(len(message.text) / CHARS_A_SECOND, 1)
        return found

    def offered(self) -> list[str]:
        """The sounds that can be set to play where nobody is asked to fill in blanks."""
        unfiled = self.unfiled()
        return [name for name in dict.fromkeys([entry["name"] for entry in self.sounds.library()] + list(unfiled))
                if unfiled.get(name, 0.0) is not None]

    def speakable(self) -> list[str]:
        """Those of ``offered`` that a repeater can speak through its gate: the messages with wording."""
        return [message.name for message in self.store.messages() if message.text and not to_fill(message.text)]

    def fill(self, name: str, words: object) -> dict[str, str]:
        """What ``words`` puts in the message's blanks, for a schedule to keep. Raises SoundError when one is left empty."""
        message = self.store.get(name)
        return fill(message.text, words) if message is not None else {}

    def _speech(self, message: Message, node: str, words: object = None) -> Speech:
        finished = self.words.finish(message.text, node, self.sounds.max_chars, words)
        return self.speeches.makeable(Speech(finished, self.words.said(finished), message.voice, message.speed))

    def tidy(self) -> None:
        """Remove the speech that no message says any more, on any node or on the schedule."""
        wanted, files = [], self._files()
        for message in self.store.messages():
            if to_fill(message.text):
                said = self.schedules.filled_in(message.name)
            elif has_blanks(message.text):
                said = [(node, None) for node in self.words.nodes]
            else:  # the same on every node
                said = [("", None)] if self._lost(message, files) else []
            for node, words in said:
                try:
                    wanted.append(self._speech(message, node, words))
                except SoundError:
                    continue  # it can't play there
        self.speeches.tidy(wanted)

    # ---- the list ----

    def listing(self) -> list[dict[str, Any]]:
        """All that Announce offers: the messages by title, then the library's other sounds."""
        rows = {message.name: message for message in self.store.messages()}
        listed = [self._view(entry, rows.pop(entry["name"], None)) for entry in self.sounds.library()]
        # A settings restore brings back a message's wording without its audio.
        listed += [self._view({"name": row.name, "seconds": None, "saved": True}, row, MISSING) for row in rows.values()]
        return sorted(listed, key=lambda item: (not item["saved"], item["title"].casefold(), item["name"]))

    def _view(self, entry: dict[str, Any], row: Message | None, audio: str = OK) -> dict[str, Any]:
        row = row or Message(entry["name"], entry["name"].removeprefix(PREFIX))
        if to_fill(row.text):  # it has no file, and one from before it had blanks never plays
            entry, audio = {**entry, "seconds": None}, OK
        elif audio == OK and self._changed(row):
            entry, audio = {**entry, "seconds": None}, CHANGED  # nor does that file
        return {**entry, "title": row.title, "text": row.text, "voice": row.voice, "speed": row.speed, "audio": audio}

    def _lost(self, message: Message, files: Collection[str]) -> bool:
        """Whether a typed message has no file among ``files``, or one that isn't the audio of its wording."""
        return bool(message.text) and (message.name not in files or self._changed(message))

    def _changed(self, message: Message) -> bool:
        return bool(message.digest) and self._digest(message.name) != message.digest

    def _entry(self, name: str) -> dict[str, Any] | None:
        return next((item for item in self.listing() if item["saved"] and item["name"] == name), None)

    def _digest(self, name: str) -> str:
        """The digest of a saved sound's audio; "" when there is no such file, as in the demo."""
        if self.sounds.demo:
            return ""
        path = self.sounds.dir / f"{name}.ulaw"
        try:
            info = path.stat()
            stamp = (info.st_mtime_ns, info.st_size)
            if name not in self._digests or self._digests[name][0] != stamp:
                self._digests[name] = (stamp, hashlib.sha256(path.read_bytes()).hexdigest())
        except OSError:
            return ""
        return self._digests[name][1]

    async def save(self, title: str, text: str, voice: str, name: str = "", node: str = "", speed: str = "") -> dict[str, Any]:
        """Render ``text`` as a new message, or in place of the one called ``name``, and return its list entry.

        ``node`` is the one to render it for, when its wording depends on that. The same goes for ``edit``.
        """
        async with self._lock:
            return await self._stored(await self._render(self._place(title, name), text, voice, node, speed))

    async def upload(self, title: str, filename: str, data: bytes, name: str = "") -> dict[str, Any]:
        """Keep an uploaded recording as a new message, or in place of the one called ``name``."""
        async with self._lock:
            message = self._place(title, name)
            self._refuse_other_format(message)
            await self.sounds.upload(message.short, filename, data)
            return await self._stored(replace(message, text="", voice="", digest="", speed=""))

    async def edit(self, name: str, title: str, text: str, voice: str, node: str = "", speed: str = "") -> tuple[Message, Message]:
        """Change a message and return it as it was and as it is. Only new wording, a new voice or a new speed is rendered.

        Wording given to a recording replaces it with speech; without any it stays a recording.
        """
        name = _full(name)
        async with self._lock:
            entry = self._entry(name)
            if entry is None:
                raise MessageGone("that message is gone")
            before = self.store.get(name) or Message(name, entry["title"])
            after = replace(before, title=clean_title(title))
            if not after.title:
                raise SoundError("give it a title")
            if before.text or text.strip():
                # Cleaned without the limit: a message saved under a longer one can still get a new title.
                same = (clean_text(text, len(text)), voice, speed) == (before.text, before.voice, before.speed)
                # Audio that is gone or isn't this wording's is made again too, where speech is installed.
                if not same or (entry["audio"] != OK and self.sounds.tts_ready()):
                    after = await self._render(after, text, voice, node, speed)
            return before, await self._put(after)

    async def delete(self, name: str, confirmed: Collection[str] = (), ask: bool = False) -> list[str]:
        """Delete a message and all that is scheduled of it, on every node, and say what was. Raises AskToDelete, and
        does nothing, unless the ids of those schedules are ``confirmed``, or with ``ask``, which only gets the question."""
        name = _full(name)
        async with self._lock:
            entry = self._entry(name)
            self.schedules.ask_first(name, entry["title"] if entry else name.removeprefix(PREFIX), confirmed, ask)
            # A message without audio has no file for the root helper to delete.
            if entry is None or self._has_file(name):
                await self.sounds.delete(name)
            self.store.delete(name)
            # With no wait since the sound went, so no new message can take the name first.
            unscheduled = self.schedules.remove(name)
            self.tidy()
            return unscheduled

    def _place(self, title: str, name: str) -> Message:
        """The message ``name``, with ``title`` if there is one, or a new one named after its title."""
        title, short = clean_title(title), name.removeprefix(PREFIX)
        if not short:
            if not title:
                raise SoundError("give it a title")
            return Message(PREFIX + self._free_name(short_name(title)), title)
        if not ANNOUNCE_NAME.fullmatch(short):
            raise SoundError("use lowercase letters, numbers, - and _ for the name (up to 40)")
        if PREFIX + short in self.schedules.names() and self._entry(PREFIX + short) is None:
            raise SoundError("something is still scheduled under that name: give it another title")
        known = self.store.get(PREFIX + short) or Message(PREFIX + short, short)
        return replace(known, title=title or known.title)

    def _free_name(self, short: str) -> str:
        # Also what a message that is gone left on the schedule, or the new one would play then.
        taken = {name.removeprefix(PREFIX) for name in self.schedules.names()}
        taken |= {item["name"].removeprefix(PREFIX) for item in self.listing() if item["saved"]}
        free, number = short, 1
        while free in taken:
            number += 1
            free = f"{short[:MAX_NAME - len(str(number)) - 1]}-{number}"
        return free

    async def _render(self, message: Message, text: str, voice: str, node: str, speed: str) -> Message:
        """Make the audio for ``text`` and keep it under the message's name. A failure leaves the old audio there."""
        # Cleaned without the limit, which is on the finished wording.
        speed_scale(speed)  # a message with blanks isn't rendered here, which would refuse a wrong one
        message = replace(message, text=clean_text(text, len(text)), voice=voice, speed=speed)
        refuse_braces(message.text)
        if to_fill(message.text):
            return self._unsaid(message, node)
        speech = self._speech(message, node)
        self._refuse_other_format(message)
        await self.sounds.save(message.short, speech.text, voice, speech.said, speed)
        if has_blanks(message.text) and not self.sounds.demo:
            try:
                self.speeches.keep(speech, (self.sounds.dir / f"{message.name}.ulaw").read_bytes())
            except OSError:
                pass  # it is made again when it plays
        return replace(message, digest=self._digest(message.name))

    def _unsaid(self, message: Message, node: str) -> Message:
        """A message someone fills in later: checked as far as it can be, with nothing to render yet."""
        if message.voice not in self.sounds.voices():
            raise SoundError("pick one of the installed voices")
        self.words.refuse_hopeless(message.text, node, self.sounds.max_chars)
        self._refuse_other_format(message)
        before = self.store.get(message.name)
        self.schedules.refuse_unfilled(message.name, before.text if before else "", message.text)
        return replace(message, digest="")

    def _files(self) -> set[str]:
        return {entry["name"] for entry in self.sounds.library()}

    def _has_file(self, name: str) -> bool:
        return name in self._files()

    def _refuse_other_format(self, message: Message) -> None:
        """The dashboard writes .ulaw files. Beside a copy in another format, Asterisk might go on playing that one."""
        others = [path.suffix for path in (self.sounds.dir / ANNOUNCE_DIR).glob(f"{message.short}.*")
                  if path.suffix.lower() in SOUND_EXTS and path.suffix != ".ulaw"]
        if others:
            raise SoundError(f"this sound is a {others[0]} file, which can't be replaced; delete it, or save a new message")

    async def _put(self, message: Message) -> Message:
        stored = self.store.put(message)
        self.tidy()
        if to_fill(stored.text) and self._has_file(stored.name):
            try:
                await self.sounds.delete(stored.name)
            except (OSError, ValueError) as exc:  # left over, it is never played
                log.warning("sound: could not remove the audio %s had before its blanks: %s", stored.name, exc)
        return stored

    async def _stored(self, message: Message) -> dict[str, Any]:
        return self._entry((await self._put(message)).name)
