"""Fork feature (callsign names, #97): names and places from callook.info, opt-in.

With ``[database] callsign_lookup = callook`` the server looks up the callsigns
on the page at callook.info (the FCC's license data, so US calls only): an app
user's callsign, and for a node number the callsign in its directory entry. App
users show their name and place on a second line, node rows their owner's name
on hover and, for some outside nodes, on a second line (``ownerShown`` in
js/callsigns.js). Off by default, because it fetches from the internet (ADR 0003).

What is looked up comes only from what the engine sees, the links its polls
report and, at start, the ``HEARD_SEED`` newest sources in Last heard, never from
a request, so no visitor can spend callook's budget. One request at a time, at
least ``GAP`` seconds apart.
Each answer, "not found" included, is kept ``KEEP_DAYS`` days in sqlite; a failed
request logs a warning, shows nothing, and is tried again only after a pause.
Demo mode reads the cache and never asks callook.

Names go out on the socket as ``names`` messages ({key: {"name", "place"}}, the
key an app user's callsign or a node number), only to the sockets
``limited_view.may_see_names`` allows. They never ride the snapshots, the startup
data or Last heard. The cache holds callsigns only, no node numbers, and isn't in
the settings backup: it is rebuilt from callook.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Iterable
from pathlib import Path

import aiohttp

from .store import SQLiteStore

log = logging.getLogger("asl_rm")

CALLOOK_URL = "https://callook.info/{call}/json"
# The only value that turns the lookup on; these others say off without a warning.
CALLOOK = "callook"
OFF = {"", "no", "off", "none", "false", "0"}
CACHE_FILE = "callsigns.db"
# Seconds between requests. callook names no limit; this keeps us far from any.
GAP = 2.0
KEEP_DAYS = 30
# After a failed request: that call waits an hour, every call five minutes, so an outage logs a few warnings an hour.
RETRY_SECONDS = 3600.0
PAUSE_SECONDS = 300.0
# Different sources in Last heard looked up at start, the last heard first. Sources, not rows: one transmission is a
# row on each node that heard it, so a count of rows reaches back less far than the page does.
HEARD_SEED = 200
# Calls waiting for an answer, with room for the links on the page beside the sources looked up at start; and names
# held for the socket's replay: a page's worth, many times over.
MAX_PENDING = HEARD_SEED + 200
MAX_NAMES = 500
# An answer is a few hundred bytes; anything far bigger isn't one.
MAX_REPLY = 64 * 1024
# A US call: a K, N or W prefix of one or two letters, or AA to AL; a digit; a suffix of one to three letters.
_US_CALL = re.compile(r"(?:[KNW][A-Z]?|A[A-L])[0-9][A-Z]{1,3}")


def us_call(raw: str) -> str:
    """The US callsign in an app user's id or a directory entry ("n0app-p" is N0APP); blank when there is none."""
    head = re.split(r"[-/\s]", str(raw or "").strip().upper(), maxsplit=1)[0]
    return head if _US_CALL.fullmatch(head) else ""


def parse_setting(value: str) -> str:
    """``[database] callsign_lookup``: callook turns it on; anything else is off, with a warning unless it says off."""
    lookup = (value or "").strip().lower()
    if lookup == CALLOOK:
        return lookup
    if lookup not in OFF:
        log.warning("[database] callsign_lookup %r is not callook; callsign names stay off", lookup)
    return ""


def directory_call(directory, key: str) -> str:
    """An app user's callsign as it is; a node number's from its entry in the node directory."""
    return str(directory.rows.get(key, {}).get("call", "")) if key.isascii() and key.isdigit() else key


def _words(text: str) -> str:
    return " ".join(str(text or "").split())


def parse_callook(data: object) -> tuple[str, str] | None:
    """(name, place) from a callook answer; ("", "") for a call it doesn't know; None for no answer (try later).

    A person's name is written as people write it ("ROE, RICHARD" is Richard Roe); a club's stays as licensed.
    The place is the city and state of the mailing address ("RIDGE TOWN, UT 84000" is Ridge Town UT); the street
    is never kept.
    """
    if not isinstance(data, dict):
        return None
    status = data.get("status")
    if status == "INVALID":
        return "", ""
    if status != "VALID":
        return None  # UPDATING during callook's daily reload, or anything else
    name = _words(data.get("name"))
    if data.get("type") == "PERSON":
        last, comma, first = name.partition(",")
        if comma and first.strip():
            name = f"{first.strip()} {last.strip()}"
        name = name.title()
    address = data.get("address")
    line = _words(address.get("line2")) if isinstance(address, dict) else ""
    city, comma, rest = line.rpartition(",")
    place = ""
    if comma and city.strip():
        state = rest.split()[0] if rest.split() else ""
        place = " ".join(part for part in (city.strip().title(), state if re.fullmatch(r"[A-Z]{2}", state) else "") if part)
    return name[:80], place[:80]


class CallsignCache(SQLiteStore):
    """callook's answers by callsign, with when each was asked; a blank name is a call it doesn't know."""

    tables = ("callsigns",)

    def _init(self) -> None:
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS callsigns (call TEXT PRIMARY KEY, name TEXT NOT NULL, place TEXT NOT NULL,"
            " checked REAL NOT NULL)"
        )
        self._db.commit()

    def get(self, call: str, now: float) -> tuple[str, str] | None:
        """The answer for ``call`` if it was asked in the last KEEP_DAYS days, else None."""
        row = self._db.execute(
            "SELECT name, place FROM callsigns WHERE call = ? AND checked > ?", (call, now - KEEP_DAYS * 86400)
        ).fetchone()
        return None if row is None else (row["name"], row["place"])

    def put(self, call: str, name: str, place: str, now: float) -> None:
        self._db.execute(
            "INSERT OR REPLACE INTO callsigns (call, name, place, checked) VALUES (?, ?, ?, ?)", (call, name, place, now)
        )
        self._db.commit()


class CallsignNames:
    """Looks up the calls the engine sees, one at a time, and publishes each name found."""

    def __init__(
        self,
        cache: CallsignCache,
        publish: Callable[[dict], Awaitable[None]],
        call_of: Callable[[str], str],
        url: str,
        gap: float,
    ):
        self.cache = cache
        self.publish = publish
        self.call_of = call_of
        self.url = url  # blank in demo mode: the cache only
        self.gap = gap
        # key -> the call it was last resolved through, so a poll repeats nothing.
        self._resolved: OrderedDict[str, str] = OrderedDict()
        # call -> (name, place) answered; call -> keys waiting on it.
        self._answers: OrderedDict[str, tuple[str, str]] = OrderedDict()
        self._pending: dict[str, set[str]] = {}
        self._retry: dict[str, float] = {}
        self._quiet_until = 0.0
        self._asked_at = 0.0
        self._wake = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._http: aiohttp.ClientSession | None = None

    @classmethod
    def for_site(cls, settings, publish: Callable[[dict], Awaitable[None]], call_of: Callable[[str], str]) -> CallsignNames | None:
        """The lookup the site asked for, or None when it is off."""
        if settings.callsign_lookup != CALLOOK:
            return None
        cache = CallsignCache(Path(settings.data_dir) / CACHE_FILE)
        return cls(cache, publish, call_of, "" if settings.demo else CALLOOK_URL, GAP)

    async def start(self, heard: Iterable[str] = ()) -> None:
        """Start the lookups, with the sources in Last heard ``heard``, in the order to ask for them."""
        if self._task is None:
            self._http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15))
            self._task = asyncio.create_task(self._run(), name="callsign names")
        await self.observe(heard)

    async def close(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
        if self._http is not None:
            await self._http.close()
            self._http = None
        self.cache.close()

    async def observe(self, keys: Iterable[str]) -> None:
        """Note the app users' callsigns and node numbers on the page; publish the names already known."""
        found: dict[str, dict[str, str]] = {}
        for key in keys:
            key = str(key)
            call = us_call(self.call_of(key))
            if not call or self._resolved.get(key) == call or time.time() < self._retry.get(call, 0.0):
                continue
            answer = self._answers.get(call)
            if answer is not None:
                self._remember(key, call)
                if answer[0]:
                    found[key] = {"name": answer[0], "place": answer[1]}
            elif call in self._pending:
                self._pending[call].add(key)
            elif len(self._pending) < MAX_PENDING:
                self._pending[call] = {key}
                self._wake.set()
        if found:
            await self.publish(found)

    def _remember(self, key: str, call: str) -> None:
        self._resolved[key] = call
        self._resolved.move_to_end(key)
        while len(self._resolved) > MAX_NAMES:
            self._resolved.popitem(last=False)

    async def _run(self) -> None:
        while True:
            await self._wake.wait()
            self._wake.clear()
            while self._pending:
                # Calls already in the cache never wait behind calls that must be asked.
                for call in list(self._pending):
                    cached = self._cached(call)
                    if cached is not None:
                        await self._settle(call, cached)
                if not self._pending:
                    break
                wait = max(self._asked_at + self.gap, self._quiet_until) - time.time()
                if wait > 0:
                    # A new call wakes this early, to be served from the cache if it can.
                    try:
                        async with asyncio.timeout(wait):
                            await self._wake.wait()
                    except asyncio.TimeoutError:
                        pass
                    self._wake.clear()
                    continue
                call = next(iter(self._pending))
                try:
                    answer = await self._fetch(call)
                except Exception:  # noqa: BLE001 - one bad answer must not stop the lookups
                    log.exception("callsign names: looking up %s failed", call)
                    answer = None
                await self._settle(call, answer)

    async def _settle(self, call: str, answer: tuple[str, str] | None) -> None:
        """Hand ``call``'s answer to the keys waiting on it, publishing a name; None (a failure) leaves them blank."""
        keys = self._pending.pop(call, set())
        if answer is None:
            return
        self._answers[call] = answer
        while len(self._answers) > MAX_NAMES:
            self._answers.popitem(last=False)
        for key in keys:
            self._remember(key, call)
        if answer[0] and keys:
            await self.publish({key: {"name": answer[0], "place": answer[1]} for key in sorted(keys)})

    def _cached(self, call: str) -> tuple[str, str] | None:
        """The cached answer; in demo mode a call not in the cache is "not found", and isn't looked for again."""
        cached = self.cache.get(call, time.time())
        if cached is None and not self.url:
            return "", ""
        return cached

    async def _fetch(self, call: str) -> tuple[str, str] | None:
        """callook's answer, stored; None after a failure, when the call waits RETRY_SECONDS and every call PAUSE_SECONDS."""
        self._asked_at = time.time()
        answer = await self._ask(call)
        if answer is None:
            now = time.time()
            # Only failures stay here, each for RETRY_SECONDS: drop the waits that are over, so it stays small.
            self._retry = {other: until for other, until in self._retry.items() if until > now}
            self._retry[call] = now + RETRY_SECONDS
            self._quiet_until = time.time() + PAUSE_SECONDS
            return None
        self._retry.pop(call, None)
        self.cache.put(call, answer[0], answer[1], time.time())
        return answer

    async def _ask(self, call: str) -> tuple[str, str] | None:
        assert self._http is not None
        try:
            async with self._http.get(self.url.format(call=call), allow_redirects=False) as response:
                if response.status != 200:
                    log.warning("callsign names: callook answered HTTP %s for %s; no name shown", response.status, call)
                    return None
                # read(n) returns what has arrived so far, so read to the end, stopping past the cap.
                body = b""
                while len(body) <= MAX_REPLY:
                    chunk = await response.content.read(MAX_REPLY + 1 - len(body))
                    if not chunk:
                        break
                    body += chunk
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
            log.warning("callsign names: callook lookup of %s failed: %s; no name shown", call, exc)
            return None
        try:
            answer = parse_callook(json.loads(body)) if len(body) <= MAX_REPLY else None
        except ValueError:
            answer = None
        if answer is None:
            log.warning("callsign names: callook gave no usable answer for %s; no name shown", call)
        return answer
