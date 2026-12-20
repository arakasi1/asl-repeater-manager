"""Fork feature (network map far rings, arakasi1/sm-elite#100): the network beyond our links, from AllStarLink's stats.

With ``[site] network_map = asl`` the server crawls
``https://stats.allstarlink.org/api/stats/<node>`` for the nodes linked to ours and
the far nodes in an open branch, and adds what it finds to the near layer
(``smelite/netmap.py``) as far nodes and far links. Off by default, since it
fetches from the internet (ADR 0003).

Branches and caps: the nodes linked to ours, from our own polls, are asked about
first. One whose stats list links beyond the map carries ``more`` (its "+N"), and
nothing beyond it is drawn until a click on that opens its branch (``expand``,
arakasi1/sm-elite#166). A far node names the node whose branch it is in (``via``)
and has a ``more`` and a branch of its own the same way. One that several open
branches link to is drawn once, in the one opened first, so opening a branch never
changes another. No more than ``MAX_NODES`` nodes are drawn in all (``capped`` once
a full map leaves some out, and the page links to AllStarLink's own chart). Our own
nodes always come from our own polls: they are never asked about, and a far node's
stats never add a link to one of them.

Fork feature (map while talking, arakasi1/sm-elite#254): the first level beyond a
node one of our hubs dialed out to (class Linked: the net or hub it is visiting)
is asked about with its branch closed too, no more than ``MAX_FIRST`` of it, so
that the link can name who is keyed beyond it (``far_talker``: the last of them
to key up, with how many are). That level isn't drawn until its branch is
opened. Beyond a station that dialed in, a repeater's Linked node, and further
out, only open branches are asked about.

The budget: one request at least ``GAP`` seconds after the last (20 a minute),
each also waiting its turn on the site's shared stats limiter, which upstream's
favorites stats use too, so the two together keep under AllStarLink's 30 a
minute per address. A 429 pauses both for its Retry-After. The crawl runs only
while some page has the map open, asks about what is drawn before that first
level, and keeps each node's answer
``CACHE_SECONDS`` before it is asked again, in one cache every page shares.
Nothing a page sends causes a request: a "+N" click only changes which nodes
are drawn, and drawn nodes and that first level are fetched in turn within the same budget, so a
visitor can't spend more of it than anyone else. Up to ``MAX_EXPANDED``
branches are open at once, for every page alike (there is one map), until a page
closes them or the last one closes the map; one more closes the oldest that it
isn't inside. Closing a branch closes the ones opened inside it. A page's clicks
count one each ``MORE_GAP`` seconds at most, since each redraws the map. A failed
request logs a warning and pauses the crawl; the map keeps the last answer it had.
Demo mode never asks AllStarLink: there the hub demo's made-up stats (``demo_network.allstar_stats``) stand in for
its answers (arakasi1/sm-elite#253), with the demo's own private range (``[database] private_below``) as the public
floor, and everything after the answer (the budget, the limiter, the cache) works as on a live site.

The stats' link-mode letters (``T``, ``R``, ``C`` in the ``nodes`` string) are
undocumented: they are taken as transceive, receive-only (the reporting node
listens) and connecting, and anything else is a plain link. Only what the map
draws leaves the server: node numbers, the directory's description, link modes,
the keyed flag, when it was posted or read (``asof``) and a tone where the site knows one. A far node's ``keyed`` is the
flag from its stats, up to a minute or more old (dropped when the stats say
they were posted over ``STALE_SECONDS`` before we read them); it never makes a
talker or an audio path. A Linked link's ``far_talker`` goes by the same flags.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass, field
from typing import Any

import aiohttp

from . import link_class, netmap

log = logging.getLogger("smelite")

STATS_URL = "https://stats.allstarlink.org/api/stats/{node}"
# Seconds between requests: 20 a minute at most, against AllStarLink's 30 per address.
GAP = 3.0
CACHE_SECONDS = 120.0
# A node AllStarLink has no stats for is asked again only after this long.
NO_STATS_SECONDS = 600.0
# After a failed request, nothing is asked for this long, so an outage logs a warning a minute.
FAIL_PAUSE = 60.0
MAX_NODES = 80
MAX_EXPANDED = 8
# The first level beyond the nodes our hubs dialed out to, asked about with their branches closed (arakasi1/sm-elite#254):
# no more than this in all, which kept fresh is at most half the budget.
MAX_FIRST = 20
MAX_CACHE = 1000
# A busy hub's answer lists every linked node's server; far bigger isn't an answer.
MAX_REPLY = 1024 * 1024
# A keyed flag posted longer ago than this before we read it is too old to show.
STALE_SECONDS = 300.0
# AllStarLink's public node numbers; below is private, above is EchoLink and the like, with no stats.
PUBLIC_FROM = 2000
PUBLIC_TO = 2_000_000
MODES = {"T": "transceive", "R": "monitor", "C": "connecting"}
# A socket's "+N" clicks count at most one each this many seconds, so a page can't make the server redraw the map
# (and turn the shared branches over) on every message it sends.
MORE_GAP = 1.0
# Node numbers are ASCII digits only: str.isdigit() and \d also take other scripts' digits and superscripts.
_TOKEN = re.compile(r"([A-Z]?)([0-9]+)")
_NODE = re.compile(r"[0-9]+")


@dataclass
class Entry:
    """A node's last answer: when it was read, its links (node -> mode letter) and keyed flag; found False: no stats.

    ``posted`` is when the node posted those stats, where the answer gives a time that reads as one.
    """

    fetched: float
    links: dict[str, str] = field(default_factory=dict)
    keyed: bool = False
    found: bool = True
    posted: float | None = None
    # When its stats first showed it keyed, in a run of answers that all do (arakasi1/sm-elite#254); _store carries it on.
    keyed_since: float | None = None

    def __post_init__(self) -> None:
        if self.keyed_since is None:
            self.keyed_since = self.asof

    @property
    def asof(self) -> float:
        return self.posted if self.posted is not None else self.fetched

    @property
    def shows_keyed(self) -> bool:
        """Keyed, by stats posted recently enough to mean something."""
        return self.found and self.keyed and self.fetched - self.asof <= STALE_SECONDS


@dataclass
class Plan:
    """The far layer as the cache draws it now, and the nodes due to be asked, most wanted first."""

    nodes: list[str]
    via: dict[str, str]  # each far node -> the node whose open branch it is in
    links: list[tuple[str, str]]
    more: dict[str, int]
    capped: bool
    due: list[str]
    next_due: float | None
    # Fork feature (map while talking, arakasi1/sm-elite#254): each node a hub of ours dialed out to -> the first level
    # beyond it the crawl keeps fresh, drawn or not.
    beyond: dict[str, list[str]] = field(default_factory=dict)


def _items(value: Any) -> list[str]:
    """The node tokens in a links list (strings, numbers or objects with a name) or a comma-separated string."""
    if isinstance(value, str):
        return [part for part in re.split(r"[,\s]+", value) if part]
    if not isinstance(value, list):
        return []
    found = []
    for item in value:
        if isinstance(item, dict):
            item = item.get("name") or item.get("node") or ""
        if isinstance(item, (str, int)) and not isinstance(item, bool):
            found.append(str(item))
    return found


def parse_stats(payload: Any, now: float) -> Entry | None:
    """An /api/stats/<node> answer read at ``now``; None when it isn't one.

    The shape is undocumented, so it is read loosely: links from ``links``, the ``nodes`` string (with its mode
    letters) and ``linkedNodes``, whichever are lists of nodes; the time posted from ``time`` only where it reads as a
    Unix time no later than now.
    """
    stats = payload.get("stats") if isinstance(payload, dict) else None
    data = stats.get("data") if isinstance(stats, dict) else None
    if not isinstance(data, dict):
        return None
    letters: dict[str, str] = {}
    for token in _items(data.get("nodes")):
        match = _TOKEN.fullmatch(token.strip().upper())
        if match:
            letters[match.group(2)] = match.group(1)
    links: dict[str, str] = {}
    for token in _items(data.get("links")):
        match = _TOKEN.fullmatch(token.strip().upper())
        if match:
            links[match.group(2)] = letters.get(match.group(2), match.group(1))
    for node, letter in letters.items():
        links.setdefault(node, letter)
    for token in _items(data.get("linkedNodes")):
        if _NODE.fullmatch(token):
            links.setdefault(token, "")
    posted = None
    try:
        stamp = float(data.get("time"))
    except (TypeError, ValueError):
        stamp = None
    if stamp is not None and 1e9 < stamp <= now + 60:
        posted = min(stamp, now)
    keyed = data.get("keyed") in (True, 1, "1", "true", "True")
    return Entry(now, links, keyed, posted=posted)


def _inside(node: str, via: dict[str, str]) -> list[str]:
    """The open branches a node is in: the one it was drawn from, the one that node was drawn from, and so on."""
    found = []
    while node in via:
        node = via[node]
        found.append(node)
    return found


class FarRings:
    """The crawl and its cache: ``extend`` adds the far layer to a near map; ``step`` asks for at most one node."""

    def __init__(
        self,
        url: str,
        near: Callable[[], dict],
        publish: Callable[[], Awaitable[None]],
        viewers: Callable[[], bool],
        describe: Callable[[str], str],
        tone: Callable[[str], str],
        retry_after: Callable[[Any], float],
        limiter: Any = None,
        fetch: Callable[[str, float], Awaitable[tuple[int, Any, bytes]]] | None = None,
        hubs: Collection[str] = (),
    ):
        self.url = url
        self.near = near
        self.publish = publish
        self.viewers = viewers
        self.describe = describe
        self.tone = tone  # arakasi1/sm-elite#98's tones, as the near layer's outside nodes get them
        self.retry_after = retry_after
        self.limiter = limiter  # the site's shared stats limiter (stats.StatsLimiter): wait() and backoff()
        # A node's answer (status, response, body) at a time: AllStarLink's (_get) unless the demo's stands in.
        self.fetch = fetch or self._get
        self.hubs = frozenset(hubs)  # our hubs: the first level beyond what they dialed out to is asked about (#254)
        self.clock: Callable[[], float] = time.time
        self.gap = GAP
        self.public_from = PUBLIC_FROM
        self.cache: OrderedDict[str, Entry] = OrderedDict()
        self.expanded: list[str] = []
        self._failed: dict[str, float] = {}
        self._asked_at = float("-inf")
        self._quiet_until = 0.0
        self._wake = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._http: aiohttp.ClientSession | None = None

    @classmethod
    def for_site(cls, settings: Any, **hooks: Any) -> FarRings | None:
        """The crawl the site asked for, or None: off unless network_map is asl; in demo mode only on the demo's stats."""
        if settings.network_map != netmap.ASL or (settings.demo and hooks.get("fetch") is None):
            return None
        far = cls(STATS_URL, **hooks)
        if settings.demo:
            far.public_from = settings.private_below
        return far

    def public(self, node: str) -> bool:
        return bool(_NODE.fullmatch(node)) and self.public_from <= int(node) < PUBLIC_TO

    # ---- The far layer ----

    def plan(self, near: dict, now: float) -> Plan:
        """The open branches through the cached answers: what to draw, and which drawn nodes are due."""
        ours = {node["id"] for node in near["nodes"] if node.get("ours")}
        drawn = {node["id"] for node in near["nodes"]}
        count = len(drawn)
        visited = [node["id"] for node in near["nodes"] if not node.get("ours") and self.public(node["id"])]
        ring = len(visited)
        via: dict[str, str] = {}
        # In the order they were opened, so a click never takes a node out of a branch that is already open.
        waiting = [node for node in self.expanded if node in self.cache]
        while (node := next((node for node in waiting if node in visited), None)) is not None:
            waiting.remove(node)
            for other in self.cache[node].links:
                if other in drawn or not self.public(other) or count >= MAX_NODES:
                    continue
                drawn.add(other)
                count += 1
                via[other] = node
                visited.append(other)
        # Links and "+N" once every drawn node is known, so a link to a node drawn later in the walk isn't hidden.
        near_links = {frozenset((link["a"], link["b"])) for link in near["links"]}
        links: dict[frozenset[str], tuple[str, str]] = {}
        more: dict[str, int] = {}
        for node in visited:
            entry = self.cache.get(node)
            if entry is None:
                continue
            hidden = 0
            for other in entry.links:
                if other in ours or not self.public(other):
                    continue
                key = frozenset((node, other))
                if other not in drawn:
                    hidden += 1
                elif key not in near_links and key not in links:
                    links[key] = (node, other)
            # Every open branch may be one this node is in: opening it would have to close one of them, and this node too.
            if hidden and len(_inside(node, via)) < MAX_EXPANDED:
                more[node] = hidden
        beyond, watched = self._beyond(near, visited[:ring], drawn, ours)
        due, waits = [], []
        for node in [*visited, *watched]:
            ready = self._ready_at(node)
            if ready <= now:
                due.append(node)
            else:
                waits.append(ready)
        # What is drawn before what isn't, so the first level beyond a Linked node never holds up an open branch. Never
        # asked first, as drawn: the nodes linked to ours, then each open branch's. Then the stalest.
        fresh = set(watched)
        due.sort(key=lambda node: (node in fresh, node in self.cache, self.cache[node].fetched if node in self.cache else 0.0))
        capped = count >= MAX_NODES and bool(more)
        return Plan(visited[ring:], via, list(links.values()), more, capped, due, min(waits) if waits else None, beyond)

    def _beyond(self, near: dict, linked: list[str], drawn: set[str],
                ours: set[str]) -> tuple[dict[str, list[str]], list[str]]:
        """Fork feature (map while talking, arakasi1/sm-elite#254): the first level beyond each node one of our hubs
        dialed out to (class Linked), by its cached links, and those of them not drawn, which are asked about too.

        A station that dialed in, a repeater's Linked node and deeper levels are asked about only in an open branch.
        """
        near_ids = {node["id"] for node in near["nodes"]}
        dialed = [link["b"] for link in near["links"]
                  if link.get("class") == link_class.LINKED and link["a"] in self.hubs and link["b"] in linked]
        beyond: dict[str, list[str]] = {}
        watched: list[str] = []
        for node in dict.fromkeys(dialed):
            entry = self.cache.get(node)
            for other in entry.links if entry is not None else ():
                if other in near_ids or other in ours or not self.public(other):
                    continue
                if other not in drawn and other not in watched:
                    if len(watched) >= MAX_FIRST:
                        continue
                    watched.append(other)
                beyond.setdefault(node, []).append(other)
        return beyond, watched

    def _ready_at(self, node: str) -> float:
        entry = self.cache.get(node)
        ready = float("-inf") if entry is None else entry.fetched + (CACHE_SECONDS if entry.found else NO_STATS_SECONDS)
        return max(ready, self._failed.get(node, float("-inf")) + CACHE_SECONDS)

    def extend(self, near: dict) -> dict:
        """The near map with the far layer added; the near map itself when nothing has been read yet."""
        now = self.clock()
        plan = self.plan(near, now)
        if not any(node in self.cache for node in (node["id"] for node in near["nodes"])) and not plan.nodes:
            return near
        nodes = [self._facts(dict(node), plan) if not node.get("ours") else node for node in near["nodes"]]
        for node in plan.nodes:
            item: dict[str, Any] = {"id": node, "far": True, "via": plan.via[node]}
            desc = self.describe(node)
            if desc:
                item["desc"] = desc
            tone = self.tone(node)
            if tone:
                item["tone"] = tone
            nodes.append(self._facts(item, plan))
        near_links = [self._far_talker(link, plan, now) for link in near["links"]]
        result = {**near, "nodes": nodes, "links": [*near_links, *(self._link(a, b) for a, b in plan.links)]}
        if plan.capped:
            result["capped"] = True
        return result

    def _facts(self, item: dict[str, Any], plan: Plan) -> dict[str, Any]:
        entry = self.cache.get(item["id"])
        if entry is not None:
            item["asof"] = round(entry.asof)
            if entry.shows_keyed:
                item["keyed"] = True
        if plan.more.get(item["id"]):
            item["more"] = plan.more[item["id"]]
        return item

    def _far_talker(self, link: dict[str, Any], plan: Plan, now: float) -> dict[str, Any]:
        """Fork feature (map while talking, arakasi1/sm-elite#254): a hub's Linked link with who its stats show keyed
        in the first level beyond it (``far_talker``: the last of them to key up, and how many are); the link as it
        was when nobody is. The far node stays no talker: the link is where the audio comes in.

        That level is asked after everything drawn, so a full map or a long pause can leave an answer unasked for long:
        one read over STALE_SECONDS ago names nobody."""
        if link.get("class") != link_class.LINKED or link["a"] not in self.hubs:
            return link
        entries = [(node, self.cache[node]) for node in plan.beyond.get(link["b"], ()) if node in self.cache]
        keyed = [(node, entry) for node, entry in entries if entry.shows_keyed and now - entry.fetched <= STALE_SECONDS]
        if not keyed:
            return link
        node, entry = max(keyed, key=lambda item: item[1].keyed_since)
        talker: dict[str, Any] = {"id": node, "asof": round(entry.asof), "count": len(keyed)}
        desc = self.describe(node)
        if desc:
            talker["desc"] = desc
        return {**link, "far_talker": talker}

    def _link(self, a: str, b: str) -> dict[str, Any]:
        """A far link with its mode as either end's stats give it; on a receive-only link the end that says R listens."""
        said = {end: (self.cache[end].links.get(other) if end in self.cache else None)
                for end, other in ((a, b), (b, a))}
        letters = {letter for letter in said.values() if letter}
        link: dict[str, Any] = {"a": a, "b": b, "mode": "transceive"}
        if "C" in letters:
            link["mode"] = "connecting"
        elif "R" in letters:
            link["mode"] = "monitor"
            listeners = [end for end, letter in said.items() if letter == "R"]
            if len(listeners) == 1:
                link["listener"] = listeners[0]
        link["far"] = True
        return link

    def expand(self, node: str, open_: bool = True) -> bool:
        """Open a node's branch (its "+N": the nodes its stats link to beyond the map) or close it; True on a change.

        It opens only if it has some and there is room. Past MAX_EXPANDED branches the oldest closes, so nobody can hold
        every branch open for everyone else; never one the new branch is inside, which would take it off the map too.
        """
        near = self.near()
        if not open_:
            if node not in self.expanded:
                return False
            self.expanded.remove(node)
            self._drop_undrawn(near)
            return True
        plan = self.plan(near, self.clock())
        if node in self.expanded or not plan.more.get(node) or plan.capped:
            return False
        self._drop_undrawn(near)
        if len(self.expanded) >= MAX_EXPANDED:
            inside = _inside(node, plan.via)
            self.expanded.remove(next(other for other in self.expanded if other not in inside))
            self._drop_undrawn(near)
        self.expanded.append(node)
        self._wake.set()
        return True

    def _drop_undrawn(self, near: dict) -> None:
        """Close the branches whose node is no longer on the map: those opened inside one that closed, for instance."""
        drawn = {item["id"] for item in near["nodes"]} | set(self.plan(near, self.clock()).nodes)
        self.expanded = [item for item in self.expanded if item in drawn]

    def forget(self) -> None:
        """Close every branch: the map's first page since none had it open starts with none."""
        self.expanded.clear()

    # ---- The crawl ----

    def wake(self) -> None:
        self._wake.set()

    async def step(self) -> float | None:
        """Ask for the most wanted node due, if the budget allows; the seconds to wait before the next step, or None
        to wait for a wake (no page has the map open, or nothing is due)."""
        now = self.clock()
        if not self.viewers():
            return None
        wait = max(self._quiet_until, self._asked_at + self.gap) - now
        if wait > 0:
            return wait
        plan = self.plan(self.near(), now)
        if not plan.due:
            return None if plan.next_due is None else max(plan.next_due - now, self.gap)
        node = plan.due[0]
        if self.limiter is not None:
            await self.limiter.wait()
        if not self.viewers():
            return None
        self._asked_at = self.clock()
        await self._ask(node, self._asked_at)
        await self.publish()
        return self.gap

    async def _get(self, node: str, _now: float) -> tuple[int, Any, bytes]:
        """AllStarLink's answer for a node: its status, the response (for a 429's Retry-After) and, on a 200, up to
        MAX_REPLY + 1 bytes of its body."""
        if self._http is None:
            self._http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15))
        async with self._http.get(self.url.format(node=node), allow_redirects=False) as response:
            body = b""
            while response.status == 200 and len(body) <= MAX_REPLY:
                chunk = await response.content.read(MAX_REPLY + 1 - len(body))
                if not chunk:
                    break
                body += chunk
            return response.status, response, body

    async def _ask(self, node: str, now: float) -> None:
        try:
            status, response, body = await self.fetch(node, now)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
            self._fail(node, now, str(exc) or type(exc).__name__)
            return
        if status == 429:
            seconds = self.retry_after(response)  # logs the warning
            self._quiet_until = max(self._quiet_until, now + max(seconds, self.gap))
            if self.limiter is not None:
                await self.limiter.backoff(seconds)
            return
        if status == 404:
            self._store(node, Entry(now, found=False))
            return
        if status != 200:
            self._fail(node, now, f"HTTP {status}")
            return
        try:
            payload = json.loads(body) if len(body) <= MAX_REPLY else None
        except ValueError:
            payload = None
        # Fork fix (arakasi1/sm-elite#243): a registered node that posts no stats is answered "stats": null. That is a node
        # with none, as a 404 is, not a failure that pauses the crawl, which asking again each pass would repeat.
        if isinstance(payload, dict) and "stats" in payload and payload["stats"] is None:
            self._store(node, Entry(now, found=False))
            return
        entry = parse_stats(payload, now)
        if entry is None:
            self._fail(node, now, "no usable answer")
            return
        self._store(node, entry)

    def _store(self, node: str, entry: Entry) -> None:
        self._failed.pop(node, None)
        before = self.cache.get(node)
        if before is not None and before.shows_keyed and entry.shows_keyed:
            entry.keyed_since = before.keyed_since
        self.cache[node] = entry
        self.cache.move_to_end(node)
        while len(self.cache) > MAX_CACHE:
            self.cache.popitem(last=False)

    def _fail(self, node: str, now: float, why: str) -> None:
        log.warning("network map: AllStarLink stats for %s failed (%s); far rings pause %.0f seconds", node, why, FAIL_PAUSE)
        # A failure only matters for CACHE_SECONDS (_ready_at): drop the older ones, so this stays small.
        self._failed = {other: at for other, at in self._failed.items() if at + CACHE_SECONDS > now}
        self._failed[node] = now
        self._quiet_until = max(self._quiet_until, now + FAIL_PAUSE)

    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name="network map far rings")

    async def _run(self) -> None:
        while True:
            self._wake.clear()
            try:
                wait = await self.step()
            except Exception:  # noqa: BLE001 - one bad step must not stop the crawl
                log.exception("network map: far rings step failed")
                wait = FAIL_PAUSE
            try:
                await asyncio.wait_for(self._wake.wait(), wait)
            except asyncio.TimeoutError:
                pass

    async def close(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
        if self._http is not None:
            await self._http.close()
            self._http = None


# ---- The engine's hooks ----


def for_engine(engine: Any, fetch: Callable[[str, float], Awaitable[tuple[int, Any, bytes]]] | None = None
               ) -> FarRings | None:
    """The engine's crawl, on its snapshots, budget and directory, or None when the site has it off.

    ``fetch`` answers in AllStarLink's place: the hub demo's made-up stats (arakasi1/sm-elite#253). A demo without one
    never crawls."""
    return FarRings.for_site(
        engine.settings, near=lambda: netmap.build(engine.settings, engine.hub.snapshots),
        publish=lambda: netmap.publish(engine), viewers=lambda: bool(engine.hub.map_viewers),
        describe=lambda node: far_desc(engine, node), tone=engine.tone_of,
        retry_after=engine._retry_after, limiter=engine.stats_limit, fetch=fetch,
        hubs=[node for node in engine.settings.display_order() if engine.settings.node_info(node).role == "hub"],
    )


def far_desc(engine: Any, node: str) -> str:
    """A far node's directory entry, or nothing (never "Private")."""
    return engine.describe(node) if node in engine.directory.rows or node in engine.settings.overrides else ""


class Clicks:
    """One socket's "+N" clicks, opening and closing alike: at most one each MORE_GAP seconds."""

    def __init__(self) -> None:
        self.last = float("-inf")

    def allow(self, now: float) -> bool:
        if now < self.last + MORE_GAP:
            return False
        self.last = now
        return True


async def expand_map(engine: Any, ws: Any, node: str, open_: bool, clicks: Clicks) -> None:
    """A page opened or closed a node's branch (the socket action ``netmap-more``); it only changes what is drawn."""
    far = engine.far
    if far is None or ws not in engine.hub.map_viewers or not clicks.allow(far.clock()):
        return
    if far.expand(node, open_):
        await netmap.publish(engine)
