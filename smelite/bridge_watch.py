"""Bridges (fork feature, spec #222, arakasi1/sm-elite#224): a bridge leaves its hub while the hub links out (ADR 0007).

A bridge (``role = bridge``) dials into one of our hubs and carries a digital
talkgroup there. While that hub, or a hub joined to it, has a Linked session (an
outside node it dialed), the talkgroup would go out over that link, so the
bridge's link to its hub is dropped. Once the last such link has ended, the
bridge dials its hub again, in the mode it had and permanent or not as it was.

``BridgeWatch.tick(now)`` does it from the links as they are, read fresh, whoever
made them: the dashboard, DTMF, Allmon3 or the Asterisk console. The engine runs
it every ``EVERY`` seconds, page open or not, and those reads are what keep the
hubs watched when nothing else polls them. A link made outside the dashboard is
seen only once it is there, so outside audio can reach the talkgroup until then.

- **Outside** is what the class rule calls Linked on the hub's side: a node that
  is neither ours nor a partner's, which the hub dialed. It counts while it is
  still connecting, so a link being dialed already keeps the bridge out.
- **Joined hubs** are our hubs, partner hubs included, with a link between them,
  grouped as the page groups them (``hub-panels.js``). Unlike the page, a join
  counts in any state and as either end shows it: one being dialed is about to
  carry the hubs' audio, and the dashboard drops the bridge before it dials.
- **The drop and the return are commands to the bridge's own node,** never to the
  hub, so nothing Link to, Add, Undo or a scheduled link does with the hub's links
  ever touches the bridge, and no change on the hub is held up.
- **Each drop is saved before it is sent** (``ScheduledLinkStore.bridge_drops``),
  so it survives a restart, and kept until the bridge is seen back in its hub.
  Only a saved drop is ever returned. A bridge someone has linked elsewhere by then
  is left there, and its drop forgotten. One linked back into its hub by hand
  while the hub is still linked out is dropped again.
- **A hub that isn't answering** may have an outside link, so a bridge isn't
  returned while its hub, a hub joined to it, or the bridge itself can't be read.
- A drop is sent again once ``RETRY`` seconds have passed without the bridge
  leaving, and a return once they have passed without its link coming up, for as
  long as the links still call for it.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from typing import Any, NamedTuple

from .actions import DONE, FAILED
from .ami import AmiError
from .commands import ilink
from .link_class import LINKED, OUTGOING
from .network import is_established
from .scheduled_links import BridgeDrop, ScheduledLinkStore
from .verbs import MODE_CODES, PERMANENT, VerbError, Verbs

log = logging.getLogger("smelite")

# How often the links are read: ADR 0007 has outside audio reach the talkgroup for a second or two at most.
EVERY = 2.0
# How long a drop or return that was sent waits to show before it is sent again, while the links still call for it.
RETRY = 30.0
# The action log's entries, and the name they go under.
LEAVE, RETURN = "bridge leave", "bridge return"
BY = "dashboard"


class Outside(NamedTuple):
    """An outside node (``remote``) that one of our hubs (``source``) dialed."""

    source: str
    remote: str


def _outgoing(conn: Mapping[str, Any]) -> bool:
    return str(conn.get("direction") or "").upper() == OUTGOING


def _turned(conn: Mapping[str, Any]) -> dict[str, Any]:
    """A link as the other end has it: what one dialed, the other received."""
    return {**conn, "direction": {"OUT": "IN", "IN": "OUT"}.get(str(conn.get("direction") or "").upper(), "")}


def joined_hubs(hubs: Iterable[str], links: Mapping[str, Mapping[str, Any]]) -> dict[str, frozenset[str]]:
    """Each hub's group of joined hubs (itself included), from the ``links`` of those that were read, by node.

    A link between two hubs joins them in any state, as either end shows it.
    """
    hubs = list(hubs)
    group = {hub: {hub} for hub in hubs}
    for hub in hubs:
        for other in links.get(hub, {}):
            if other in group and group[other] is not group[hub]:
                merged = group[hub] | group[other]
                for member in merged:
                    group[member] = merged
    return {hub: frozenset(members) for hub, members in group.items()}


class BridgeWatch:
    """Drops each bridge from its hub while the hub's group links out, and dials it back after.

    ``outside(hub, remote)`` is whether a link the hub dialed to ``remote`` is a Linked session; ``record(user, action,
    **fields)`` writes the action log.
    """

    def __init__(self, verbs: Verbs, store: ScheduledLinkStore, outside: Callable[[str, str], bool],
                 record: Callable[..., None]):
        self.verbs = verbs
        self.store = store
        self.outside = outside
        self.record = record
        # The drop or return last sent, by bridge and hub, and when: until it shows, nothing is sent for RETRY seconds.
        self._sent: dict[tuple[str, str], tuple[str, float]] = {}
        self._lock = asyncio.Lock()

    @classmethod
    def for_engine(cls, engine: Any) -> BridgeWatch | None:
        """The engine's watcher; None on a site with no bridge, no network, or no store to keep drops in."""
        if not (engine.verbs.bridges and engine.verbs.hubs and engine.network.active) or engine.scheduled_links is None:
            return None
        return cls(engine.verbs, engine.scheduled_links,
                   lambda hub, remote: engine.class_rule.classify(hub, remote, OUTGOING) == LINKED, engine.record)

    async def run(self, stop: asyncio.Event, clock: Callable[[], float]) -> None:
        """``tick`` every ``EVERY`` seconds until ``stop`` is set."""
        while not stop.is_set():
            await asyncio.sleep(EVERY)
            try:
                await self.tick(clock())
            except Exception:
                log.exception("bridges: could not look at the links; trying again")

    async def tick(self, now: float) -> None:
        """Read every hub and bridge now, and drop or return each bridge as their links call for."""
        async with self._lock:
            bridges = [node for node in self.verbs.roles if node in self.verbs.bridges]
            nodes = [*self.verbs.hubs, *bridges]
            read = await asyncio.gather(*map(self._links, nodes))
            links = {node: found for node, found in zip(nodes, read, strict=True) if found is not None}
            groups = joined_hubs(self.verbs.hubs, links)
            for bridge in bridges:
                try:
                    await self._watch(bridge, links, groups, now)
                except Exception:  # never a reason to leave the others
                    log.exception("bridges: could not look at %s", bridge)

    async def _links(self, node: str) -> dict[str, dict] | None:
        """A node's links now, up or not; None when it can't be read."""
        try:
            return await self.verbs.answering(node)
        except (VerbError, AmiError):
            return None

    def _outside(self, hub: str, groups: Mapping[str, frozenset[str]], links: Mapping[str, dict]) -> list[Outside]:
        """The outside nodes that the hub, or a hub joined to it, dialed: the hub's own first."""
        group = groups.get(hub, frozenset({hub}))
        order = [hub, *(other for other in self.verbs.hubs if other in group and other != hub)]
        return [Outside(source, remote) for source in order for remote, conn in links.get(source, {}).items()
                if _outgoing(conn) and self.outside(source, remote)]

    async def _watch(self, bridge: str, links: Mapping[str, dict], groups: Mapping[str, frozenset[str]], now: float) -> None:
        # The bridge's links to our hubs, as the bridge has them, or else as the hub does.
        own = links.get(bridge, {})
        in_hubs = {hub: own[hub] if hub in own else _turned(links[hub][bridge]) for hub in self.verbs.hubs
                   if hub in own or bridge in links.get(hub, {})}
        drops = {drop.hub: drop for drop in self.store.bridge_drops(node=bridge)}
        for hub in self.verbs.hubs:
            shown = RETURN if is_established(in_hubs.get(hub)) else LEAVE if hub not in in_hubs else None
            if shown and self._sent.get((bridge, hub), ("", 0.0))[0] == shown:
                del self._sent[(bridge, hub)]
        for hub, conn in in_hubs.items():
            if causes := self._outside(hub, groups, links):
                await self._leave(bridge, hub, conn, causes[0], now, drops.get(hub))
            elif hub in drops and is_established(conn):
                self.store.bridge_back(bridge, hub)
        for hub, drop in drops.items():
            # Its return still connecting is sent again (``_return`` waits RETRY seconds); one that is up is back.
            coming = hub in in_hubs
            if is_established(in_hubs.get(hub)) or any(member not in links for member in groups.get(hub, {hub})) \
                    or bridge not in links:
                continue
            if causes := self._outside(hub, groups, links):
                if not coming and Outside(drop.source, drop.remote) not in causes:  # still out, for another link now
                    self.store.bridge_dropped(replace(drop, source=causes[0].source, remote=causes[0].remote))
            elif any(other != hub for other in own):  # someone linked it somewhere else: it stays there
                self.store.bridge_back(bridge, hub)
            else:
                await self._return(drop, now)

    def _due(self, bridge: str, hub: str, which: str, now: float) -> bool:
        """Whether a drop or return can be sent: the same wasn't sent in the last ``RETRY`` seconds without showing yet."""
        last, at = self._sent.get((bridge, hub), ("", 0.0))
        if last == which and now - at < RETRY:
            return False
        self._sent[(bridge, hub)] = which, now
        return True

    async def _leave(self, bridge: str, hub: str, conn: dict, cause: Outside, now: float, earlier: BridgeDrop | None) -> None:
        if not self._due(bridge, hub, LEAVE, now):
            return
        if earlier is not None and not is_established(conn):
            # Back on its way in when the hub linked out again: a link still dialing says less of how it was.
            drop = replace(earlier, source=cause.source, remote=cause.remote, at=now)
        else:
            link = (await self.verbs.as_they_are(bridge, {hub: conn}))[0]
            drop = BridgeDrop(bridge, hub, link.mode, link.permanent, cause.source, cause.remote, now)
        self.store.bridge_dropped(drop)
        why = f"while {self.verbs.name(cause.source)} is linked to {self.verbs.name(cause.remote)}"
        await self._send(LEAVE, drop, ilink(bridge, 11, hub), why)

    async def _return(self, drop: BridgeDrop, now: float) -> None:
        if not self._due(drop.node, drop.hub, RETURN, now):
            return
        code = MODE_CODES.get(drop.mode, MODE_CODES["Transceive"])
        code += 0 if drop.permanent is False else PERMANENT
        # The join may have ended rather than the outside link, so this says only what is sure.
        why = (f"{self.verbs.name(drop.hub)} no longer links out; "
               f"it left while {self.verbs.name(drop.source)} was linked to {self.verbs.name(drop.remote)}")
        await self._send(RETURN, drop, ilink(drop.node, code, drop.hub), why)

    async def _send(self, action: str, drop: BridgeDrop, command: str, why: str) -> None:
        """Send one command to the bridge's own node, and log it."""
        try:
            reply = await self.verbs.run(command, drop.node)
        except AmiError as exc:
            error = str(exc) or "Asterisk did not answer"
        else:
            first = reply.strip().splitlines()[0] if reply.strip() else ""
            error = (first[7:] or "command was rejected") if first.startswith("Error: ") else ""
        if error:
            log.warning("bridges: %s %s %s failed: %s", action, drop.node, drop.hub, error)
        self.record(BY, action, node=drop.node, target=drop.hub, detail=f"{why}: {error}" if error else why,
                    result=FAILED if error else DONE)
