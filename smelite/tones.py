"""Fork feature (directory tones, arakasi1/sm-elite#98): PL tones for every node from AllStarLink, opt-in.

With ``[database] tones = asl`` the server downloads AllStarLink's ``mapData``
once a day: tab-separated lines of node, callsign, latitude, longitude,
location, description and tone, about 800 KB, which the stats server allows
once a minute. It keeps the download as a file in the data folder, like the
node directory's, and serves each listed node's tone in the form
``smelite.tone.clean`` gives ("100.0" or "D023"). A blank or unreadable tone is
no tone. A ``tone`` in nodes.ini wins over the directory (``Engine.tone_of``).

Freshness comes from the file's modification time, so a restart inside the day
reads the file and asks nothing. A failed download, an error status, or a body
with no node lines keeps the last copy, logs a warning, and is tried again only
after ``RETRY_SECONDS``. Only the engine's directory loop fetches (start just
reads the copy), never a request, so no visitor can spend the stats server's
budget. Demo mode reads the file and never asks. Off by default, because it fetches from the
internet (ADR 0003).

Tones reach the page as the ``tone`` key the startup data already carries for
our own nodes (arakasi1/sm-elite#95) and, for every other node, as ``tone`` on
each link of the socket's snapshots (which the network map's outside nodes
copy), so the page gets the tones of the nodes it shows and never the whole table.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from collections.abc import Callable
from pathlib import Path

import aiohttp

from .tone import clean

log = logging.getLogger("smelite")

MAPDATA_URL = "https://stats.allstarlink.org/api/stats/mapData"
# The only value that turns directory tones on; these others say off without a warning.
ASL = "asl"
OFF = {"", "no", "off", "none", "false", "0"}
CACHE_FILE = "asl-mapdata.tsv"
REFRESH_SECONDS = 86400.0
# After a failure: well past the stats server's one request a minute, and a few warnings a day at most.
RETRY_SECONDS = 3600.0
# The download is about 800 KB; anything far bigger isn't it.
MAX_BODY = 16 * 1024 * 1024
TONE_COLUMN = 6
_NODE_ID = re.compile(r"[0-9]{1,8}")
# Written-out forms a directory may use around a plain tone: "PL 100.0", "100.0 Hz".
_DECORATION = re.compile(r"^(?:PL|CTCSS)\s*|\s*HZ$", re.IGNORECASE)


def parse_setting(value: str) -> str:
    """``[database] tones``: asl turns it on; anything else is off, with a warning unless it says off."""
    tones = (value or "").strip().lower()
    if tones == ASL:
        return tones
    if tones not in OFF:
        log.warning("[database] tones %r is not asl; directory tones stay off", tones)
    return ""


def tone_of(settings, directory: "ToneDirectory | None", node: str) -> str:
    """A node's tone, nodes.ini's before AllStarLink's directory's (when the site has it on); "" for none."""
    return settings.node_info(node).tone or (directory.tone(node) if directory is not None else "")


def parse_map_data(text: str) -> dict[str, str]:
    """Every node a mapData download lists, with its tone in served form ("" for a blank or unreadable one).

    Lines whose first column isn't a node number (a header, an HTML error page) are skipped.
    """
    found: dict[str, str] = {}
    for line in text.splitlines():
        parts = line.split("\t")
        node = parts[0].strip()
        if not _NODE_ID.fullmatch(node):
            continue
        raw = parts[TONE_COLUMN].strip() if len(parts) > TONE_COLUMN else ""
        found[node] = clean(_DECORATION.sub("", raw))
    return found


class ToneDirectory:
    """AllStarLink's tones by node, from the cached download, refreshed once a day."""

    def __init__(self, file: Path, url: str):
        self.file = file
        self.url = url  # "" reads the file only (demo mode)
        self.tones: dict[str, str] = {}
        self.fetched_at = 0.0
        self.retry_at = 0.0
        self.loaded = False

    @classmethod
    def for_site(cls, settings) -> "ToneDirectory | None":
        """The directory for ``[database] tones = asl``, else None. Demo mode never asks AllStarLink."""
        if settings.tones != ASL:
            return None
        return cls(Path(settings.data_dir) / CACHE_FILE, "" if settings.demo else MAPDATA_URL)

    def tone(self, node: str) -> str:
        return self.tones.get(node, "")

    def stamp(self, snapshot: dict, tone_of: Callable[[str], str]) -> None:
        """Each link's tone on its row of ``snapshot``, only where ``tone_of`` knows one."""
        for conn in snapshot.get("conns") or []:
            tone = tone_of(str(conn.get("node", "")))
            if tone:
                conn["tone"] = tone

    async def load(self) -> None:
        """``load_file`` off the event loop, since the copy is about 800 KB."""
        self.loaded = True  # before the wait, so the directory loop doesn't read it a second time meanwhile
        await asyncio.to_thread(self.load_file)

    async def update(self, session: aiohttp.ClientSession | None, now: float | None = None) -> None:
        """Read the last download if it hasn't been read, then, with a session, fetch a new one once a day."""
        if not self.loaded:
            await self.load()
        if session is not None:
            await self.refresh(session, now)

    def load_file(self) -> None:
        """Read the last download, if there is one, and when it was fetched."""
        self.loaded = True
        try:
            text = self.file.read_text(encoding="utf-8", errors="replace")
            fetched = self.file.stat().st_mtime
        except FileNotFoundError:
            return
        except OSError as exc:
            log.warning("directory tones: can't read %s: %s", self.file, exc)
            return
        self._keep(parse_map_data(text))
        self.fetched_at = fetched

    def _keep(self, listed: dict[str, str]) -> None:
        self.tones = {node: tone for node, tone in listed.items() if tone}

    def needs_refresh(self, now: float) -> bool:
        return bool(self.url) and now >= max(self.fetched_at + REFRESH_SECONDS, self.retry_at)

    async def refresh(self, session: aiohttp.ClientSession, now: float | None = None) -> None:
        """Download mapData when the copy is a day old; on any failure keep the copy and wait RETRY_SECONDS."""
        now = time.time() if now is None else now
        if not self.needs_refresh(now):
            return
        try:
            text = await self._download(session)
            listed = await asyncio.to_thread(self._save, text, now)  # about 800 KB to read and write
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as exc:
            log.warning("directory tones: AllStarLink's mapData download failed: %s; keeping the last copy", exc)
            self.retry_at = now + RETRY_SECONDS
            return
        self._keep(listed)
        self.fetched_at = now
        log.info("directory tones: AllStarLink's mapData lists %d nodes, %d with a tone", len(listed), len(self.tones))

    def _save(self, text: str, now: float) -> dict[str, str]:
        """The nodes a download lists, once it has replaced the last copy, stamped ``now``; ValueError for none."""
        listed = parse_map_data(text)
        if not listed:
            raise ValueError("no node lines in the download")
        self.file.parent.mkdir(parents=True, exist_ok=True)
        temp = self.file.with_name(self.file.name + ".tmp")
        temp.write_text(text, encoding="utf-8")
        os.utime(temp, (now, now))
        os.replace(temp, self.file)
        return listed

    async def _download(self, session: aiohttp.ClientSession) -> str:
        async with session.get(self.url, timeout=aiohttp.ClientTimeout(total=60)) as response:
            if response.status != 200:
                raise ValueError(f"HTTP {response.status}")
            body = bytearray()
            async for chunk in response.content.iter_chunked(64 * 1024):
                body += chunk
                if len(body) > MAX_BODY:
                    raise ValueError(f"the download is over {MAX_BODY} bytes")
        return body.decode("utf-8", errors="replace")
