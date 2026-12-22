"""Fork feature (digital talkers, arakasi1/sm-elite#227): who is talking on a bridge's digital side.

app_rpt never learns who that is: a bridge's node carries audio alone. MMDVM_Bridge does, and writes it to its log as
each over starts and ends. These forms are the format strings in the binary of MMDVM_Bridge 1.6.8, and MMDVMHost's
DMRSlot.cpp has the same, but for an end line that also says who::

    M: 2026-12-21 04:14:06.851 DMR Slot 2, received network voice header from N0CALL to TG 64999
    M: 2026-12-21 04:14:07.103 DMR Slot 2, received network late entry from N0CALL to TG 64999
    M: 2026-12-21 04:14:34.396 DMR Slot 2, received network end of voice transmission, 27.5 seconds, 0% packet loss, BER: 0.0%
    M: 2026-12-21 04:14:34.396 DMR Slot 2, network watchdog has expired, 27.5 seconds, 9% packet loss, BER: 0.0%

``from`` is a callsign, or the ID's number when the bridge's ID list doesn't have it. ``Begin TX:`` lines are our own
audio going out. The other modes' overs have lines of other forms: they name nobody, but count as somebody unknown.
Every other line is ignored. With ``talkers`` on a bridge's section of ``nodes.ini`` (the folder of that log), three
parts here put the name on the bridge's own key-ups:

- ``TalkerLog`` reads the log's new lines: a file a day, by UTC date, in UTC. It blocks, so it runs on a thread.
- ``TalkerMatch`` keeps one bridge's overs and says whose a key-up is. It has no files or clock of its own.
- ``DigitalTalkers`` is the engine's: for each poll of a bridge it reads the log, then names the key-ups.

**Whose key-up.** MMDVM_Bridge writes the line and then the audio keys the node, so an over's own times, not when its
line is read, are held against what the polls saw: when the receiver was last unkeyed before the key-up, when it was
first seen keyed and when last. An over is the key-up's when it was under way in that stretch, and a key-up is named
only when every such over is one person's and together they cover it. So two people the polls never saw a gap between,
a talker whose line couldn't be read and one whose line is missing all leave it without a name: none beats a wrong one.
An over the receiver was seen to carry and drop is over, so a quick reply is the next person's alone.

A line that comes after its key-up was stored still counts for ``LATE_LINE``: the row is corrected and sent again.
"""

from __future__ import annotations

import asyncio
import logging
import math
import os
import re
import stat
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NamedTuple, Protocol

from . import demo_network, limited_view
from .history import LOCAL, KeyTracker, Keyup

log = logging.getLogger("smelite")

# How far behind a poll can be, in seconds: what it saw may be this much older than the moment it is recorded at.
LATE_POLL = 2.0
# How long after an over ends its audio can still key the node.
LATE_AUDIO = 1.0
# How long after a key-up is seen its over's line may be dated. The line comes first, but for a clock being adjusted.
EARLY_AUDIO = 0.5
# How long after a key-up is stored a line can still change whose it was.
LATE_LINE = 10.0
# An over with no end line ends when the receiver has been unkeyed this long after carrying it (MMDVM_Bridge's own
# watchdog takes 1.5 s), or after LONGEST when it was never seen to key.
QUIET = 5.0
LONGEST = 300.0
# Overs are kept this long after they end, and at most this many.
KEEP = 30.0
MOST = 200

# Most read at once, and how far back from its end a file is first read: enough for an over still open there.
CHUNK = 64 * 1024
LOG_NAME = re.compile(r"MMDVM_Bridge-(\d{4}-\d{2}-\d{2})\.log")

LINE = re.compile(r"[A-Z]: (?P<at>\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3}) (?P<mode>[A-Z][A-Za-z0-9-]{1,7})(?: Slot (?P<slot>\d))?, "
                  r"(?P<said>.*)")
STARTS = re.compile(r"received network (?:voice header|late entry) from (?P<who>.*) to (?:TG )?\S+\s*")
# How the other modes start one (YSF, P25 and NXDN, D-STAR). Those aren't named, but may be who keys the node instead.
STARTS_UNNAMED = re.compile(r"received network (?:data|transmission|header) from ")
ENDS = re.compile(r"received network end of (?:voice )?transmission\b|network watchdog has expired\b")
# The log is a file from outside, so a name that isn't plainly a callsign or an ID is taken for nobody's.
WHO = re.compile(r"(?=[A-Za-z0-9/-]*[A-Za-z0-9])[A-Za-z0-9/-]{1,12}")


class Said(NamedTuple):
    """One line that starts (``who``, "" for a name that isn't one) or ends (None) an over, on one mode and slot."""

    at: float
    mode: str
    slot: str
    who: str | None


def parse(line: str) -> Said | None:
    """What a line of MMDVM_Bridge's log says about a talker, or None."""
    found = LINE.fullmatch(line.rstrip("\r\n"))
    if found is None:
        return None
    start = STARTS.fullmatch(found["said"])
    unnamed = STARTS_UNNAMED.match(found["said"])
    if start is None and unnamed is None and not ENDS.match(found["said"]):
        return None
    try:
        at = datetime.strptime(found["at"], "%Y-%m-%d %H:%M:%S.%f").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None
    who = None if unnamed is None else ""
    if start is not None:
        who = start["who"].strip()
        who = who if WHO.fullmatch(who) else ""
    return Said(at, found["mode"], found["slot"] or "", who)


# ---- The log ----


class Source(Protocol):
    """Where a bridge's lines come from: its log, or the hub demo's script (demo_network.TalkerLines)."""

    def read(self, now: float) -> list[str] | None: ...


class TalkerLog:
    """The new lines of the newest ``MMDVM_Bridge-<UTC date>.log`` in a folder, as ``read`` is called."""

    def __init__(self, node: str, folder: Path) -> None:
        self.node = node
        self.folder = folder
        self._path: Path | None = None
        # The file read last (device and inode) and how far; None until it has been opened.
        self._file: tuple[int, int] | None = None
        self._offset = 0
        self._failed = False

    def read(self, now: float) -> list[str] | None:
        """The complete lines written since the last call, or None while the log can't be read (one warning).

        At first, and where the file was cut short or replaced, only its last ``CHUNK`` is read, as it is of a file
        that grew by more than that. What that has of earlier overs is told by the lines' own times.
        """
        try:
            lines = self._read(now)
        except OSError as exc:
            self._path = self._file = None
            if not self._failed:
                self._failed = True
                log.warning("nodes.ini [%s]: can't read MMDVM_Bridge's log in talkers = %s (%s); its digital talkers have "
                            "no names until it can be read", self.node, self.folder, exc.strerror or exc)
            return None
        self._failed = False
        return lines

    def _read(self, now: float) -> list[str]:
        newest = self._newest(now)
        lines: list[str] = []
        if newest != self._path:
            if self._path is not None:
                try:
                    lines = self._more()  # what the day before got after the last look
                except OSError:
                    pass  # tidied away
            self._path, self._file = newest, None
        return lines + self._more()

    def _newest(self, now: float) -> Path:
        # Never a day that hasn't begun: logrotate can name an empty file by the local date, ahead of UTC's.
        today = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")
        with os.scandir(self.folder) as entries:
            days = [found[1] for entry in entries if (found := LOG_NAME.fullmatch(entry.name)) and found[1] <= today]
        if not days:
            raise FileNotFoundError("no MMDVM_Bridge-<date>.log there")
        return self.folder / f"MMDVM_Bridge-{max(days)}.log"

    def _more(self) -> list[str]:
        # Not blocking, should the name be a pipe's.
        fd = os.open(self._path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        with open(fd, "rb") as file:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise OSError("not a regular file")
            start = self._offset
            if self._file != (info.st_dev, info.st_ino) or info.st_size < start or info.st_size - start > CHUNK:
                start = max(0, info.st_size - CHUNK)
            cut = start > 0 and start != self._offset  # so its first line may be the end of one
            self._file = (info.st_dev, info.st_ino)
            file.seek(start)
            data = file.read(CHUNK)
        # A line still being written waits for the next read; one longer than a whole read is no line of the log.
        whole = data.rfind(b"\n") + 1 or (len(data) if len(data) == CHUNK else 0)
        self._offset = start + whole
        lines = data[:whole].decode("utf-8", "replace").split("\n")[:-1]
        return lines[1:] if cut else lines


# ---- Whose key-up it was ----


@dataclass
class Over:
    """One person's talk on the digital side, by the log's times."""

    who: str
    mode: str
    slot: str
    started: float
    ended: float | None = None
    # When the first key-up it was in started, and when the receiver was then first seen unkeyed; None for not yet.
    carried: float | None = None
    unkeyed: float | None = None


@dataclass
class _Key:
    keyup: Keyup
    # When the receiver was last seen unkeyed before it.
    low: float


class TalkerMatch:
    """One bridge's overs, held against its own receiver's key-ups as the polls see them."""

    def __init__(self) -> None:
        self.overs: list[Over] = []
        self._low = -math.inf
        self._live: _Key | None = None
        self._done: list[_Key] = []

    def hear(self, lines: Iterable[str]) -> None:
        """Take the log's new lines."""
        for said in filter(None, map(parse, lines)):
            last = next((over for over in reversed(self.overs) if (over.mode, over.slot) == (said.mode, said.slot)), None)
            if last is not None and (said.at < last.started or (said.at == last.started and said.who is not None)):
                continue  # read before: the file was cut short or replaced
            if last is not None and last.ended is None:
                last.ended = said.at
                if said.who is not None and last.unkeyed is not None:
                    # Its end line is missing, and the receiver was seen to drop it sooner.
                    last.ended = min(said.at, last.unkeyed)
            if said.who is not None:
                self.overs.append(Over(said.who, said.mode, said.slot, said.at))
        self.overs = sorted(self.overs, key=lambda over: over.started)[-MOST:]

    def forget(self) -> None:
        """The log can't be read, so who talks is unknown until it can: no name from what was read before."""
        self.overs.clear()
        self._done.clear()

    def name(self, live: Keyup | None, *, unkeyed: bool, now: float) -> tuple[bool, list[Keyup]]:
        """After a poll: name the receiver's key-up in progress (``live``) and those that ended lately.

        ``unkeyed`` is whether the poll saw it unkeyed (a failed poll saw nothing). Returns whether the name on the one
        in progress changed, and the key-ups already stored whose name did.
        """
        if self._live is not None and self._live.keyup is not live:
            self._done.append(self._live)
            self._live = None
        if live is not None and self._live is None:
            self._live = _Key(live, self._low)
        self._time_out(now)
        changed = self._live is not None and self._name(self._live)
        stored = [key.keyup for key in self._done if self._name(key) and key.keyup.id is not None]
        if unkeyed:
            self._low = now
        for over in self.overs:
            if over.ended is None and over.carried is not None:
                if live is not None:
                    over.unkeyed = None
                elif unkeyed and over.unkeyed is None:
                    over.unkeyed = now
        # One from the future is from before the clock was set back.
        self.overs = [over for over in self.overs if (over.ended is None or over.ended > now - KEEP) and over.started < now + KEEP]
        self._done = [key for key in self._done if (key.keyup.ended or now) > now - LATE_LINE]
        return changed, stored

    def _time_out(self, now: float) -> None:
        for over in self.overs:
            if over.ended is not None:
                continue
            if over.unkeyed is not None and now - over.unkeyed > QUIET:
                over.ended = over.unkeyed
            elif over.carried is None and now - over.started > LONGEST:
                over.ended = over.started + LONGEST

    def _name(self, key: _Key) -> bool:
        """Name one key-up; True when that changed its name."""
        over = self._whose(key)
        name = (over.who, over.mode) if over is not None and over.who else ("", "")
        if (key.keyup.talker, key.keyup.talker_mode) == name:
            return False
        key.keyup.talker, key.keyup.talker_mode = name
        return True

    def _whose(self, key: _Key) -> Over | None:
        keyup = key.keyup
        since = max(key.low, keyup.started - LATE_POLL)
        overs = []
        for over in self.overs:
            if over.started > keyup.seen or (over.ended is not None and over.ended + LATE_AUDIO <= since):
                continue
            # Carried by an earlier key-up and over before the receiver was last seen unkeyed: that was all of it.
            if (over.carried is not None and over.carried < keyup.started
                    and over.ended is not None and over.ended <= key.low):
                continue
            overs.append(over)
        for over in overs:
            over.carried = keyup.started if over.carried is None else min(over.carried, keyup.started)
        if len({(over.who, over.mode) for over in overs}) != 1:
            return None
        # Someone whose line is missing talked where nothing covers it.
        covered = keyup.started + EARLY_AUDIO
        for over in overs:
            if over.started > covered:
                return None
            covered = max(covered, math.inf if over.ended is None else over.ended + LATE_POLL)
        return overs[0] if keyup.seen <= covered else None


# ---- The engine's ----


class DigitalTalkers:
    """The bridges whose talkers are named: their logs, and the names on their key-ups in ``KeyTracker``."""

    def __init__(self, keys: KeyTracker, sources: dict[str, Source]) -> None:
        self.keys = keys
        self.sources = sources
        self.matches = {node: TalkerMatch() for node in sources}

    @classmethod
    def for_engine(cls, engine: Any) -> DigitalTalkers | None:
        """The engine's; None on a site with no network, or with no bridge that sets ``talkers``."""
        settings = engine.settings
        folders = {node: folder for node in settings.monitored_ids() if (folder := settings.node_info(node).talkers)}
        if not folders or not settings.has_roles():
            return None
        if settings.demo:  # made up; the folder is never read
            return cls(engine.keys, {node: demo_network.TalkerLines(node) for node in folders})
        return cls(engine.keys, {node: TalkerLog(node, Path(folder)) for node, folder in folders.items()})

    async def read(self, node: str, now: float) -> None:
        """Read a bridge's log; anyone else has none. After its poll, so that who keyed what it saw is there."""
        if node not in self.sources:
            return
        lines = await asyncio.to_thread(self.sources[node].read, now)
        if lines is None:
            self.matches[node].forget()
        else:
            self.matches[node].hear(lines)

    def name(self, snapshot: dict[str, Any], now: float) -> tuple[bool, list[Keyup]]:
        """After ``KeyTracker.observe`` of the same poll: ``TalkerMatch.name`` for a bridge's own receiver."""
        node = str(snapshot.get("node"))
        if node not in self.matches:
            return False, []
        unkeyed = bool(snapshot.get("online")) and not snapshot.get("rx_keyed")
        return self.matches[node].name(self.keys.open.get((node, LOCAL)), unkeyed=unkeyed, now=now)

    def now(self) -> dict[str, dict[str, str]]:
        """Who talks on each bridge's digital side right now, where that is known, as everyone gets it."""
        live = {node: self.keys.open.get((node, LOCAL)) for node in self.matches}
        return {node: limited_view.digital_talker(keyup.talker, keyup.talker_mode)
                for node, keyup in live.items() if keyup is not None and keyup.talker}
