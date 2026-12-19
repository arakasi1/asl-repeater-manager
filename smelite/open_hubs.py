"""Open hubs (fork feature, spec #240, arakasi1/sm-elite#245): a visitor that brings too many nodes is dropped (ADR 0008).

A hub with ``max_behind`` set in ``nodes.ini`` is an open hub: anyone may dial in, as long as they come alone. app_rpt
never says which link brought which nodes: a node's tree (``LinkedNodes``, the snapshot's ``tree``) merges every link's
list. So ``OpenHubWatch.tick(now)`` reads every node of ours fresh, whoever made the links, page open or not, and
``verdict`` works out from the trees what it can pin on one link:

- **The group** is the open hub and every node of ours linked to it, directly or through another of ours, as either end
  shows the link: joined hubs, their repeaters and bridges, and a partner hub we poll. Nodes reached through those
  links, and every direct far end of the group, are taken off the open hub's tree. What's left is **behind** the
  group's outside links: direct links from a node of the group to a node we don't poll, in any state. App users
  (callsigns, not node numbers) can't bring nodes, so their links are never outside links, and never watched.
- **A lone outside link**, the only one in the group in this round and the last, gets everything that is left. The
  last round too, since a node of ours that dropped a link stops showing it at once, while the hub's tree still holds
  what it brought until our node's new list reaches it, a quarter second later. For the same reason, nothing that was
  one of ours or linked straight to one of ours in the last round is behind anyone, and the group is as each round had
  it: a node of ours that just left took its outside links along, but not yet what they brought.
- **A link keeps what was pinned on it**, less whatever leaves the tree, once it is no longer alone. Anything else
  can't be pinned on any link: it is the open hub's ``unplaced`` count, and nobody is dropped for it.
- **Only Visitor and Member links on an open hub are watched**, by the class rule asked afresh each round, so Club,
  Partner and Linked links, and the bridge (which is ours), are never dropped.
- **What counts** behind a link: not private numbers (below ``[database] private_below``, 2000 by default), nor nodes
  registered to the far end's own callsign in the node directory. An unregistered node matches nobody. EchoLink and
  IRLP nodes count like any other.
- **A link is judged only once its list has reached the hub**: it was established in the round before as well. After
  a restart, nothing is known of when the links already up arrived (``Held.arrived`` is None), and a lone one is
  still judged.
- **When a node of ours in the group can't be read**, its links and tree can't be taken off, so the group can't be
  told about: nothing is pinned or dropped there that round.
- **A loop** (#247), whatever ``max_behind`` is: a watched far end that our reads show linked straight to another node
  of ours as well, both links up, joined or not (exact, so judged at once, even while the group can't be told about);
  or one of our nodes in the open hub's tree behind a lone link that is ready to judge, when it isn't in the group now
  or the round before (one that just left is still in the tree for a moment). It names the other node of ours, or the
  one behind the link that is linked straight to a node not ours, where the loop came in. Loops are checked first.

One over ``max_behind``, or a loop, is dropped with ``ilink 11`` sent to the open hub through the dashboard's own
command path (never the other end of a loop), and the action log has it under ``dashboard`` with how many were
behind it, or ``loop via`` the node of ours. A drop that hasn't shown yet isn't sent again
for ``RETRY`` seconds; once a read shows the link gone, the node is judged afresh if it dials in again.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from types import SimpleNamespace
from typing import Any

from . import callsigns, demo
from .actions import DONE, FAILED
from .ami import AmiError
from .commands import ilink
from .link_class import MEMBER, VISITOR
from .network import is_established
from .verbs import VerbError, Verbs

log = logging.getLogger("smelite")

# How often every node of ours is read: a link's list reaches the hub a quarter second after the link comes up.
EVERY = 2.0
# How long a drop that was sent waits to show before it is sent again, while the link is still there.
RETRY = 30.0
# The action log's entry, and the name it goes under.
DROP = "open hub drop"
BY = "dashboard"
# The classes an open hub watches.
WATCHED = (VISITOR, MEMBER)

# An outside link: (the node of ours it is on, the far end).
Key = tuple[str, str]


@dataclass(frozen=True)
class Read:
    """One node of ours as a round read it: its links by far end, and every node its tree reaches."""

    conns: Mapping[str, Mapping[str, Any]]
    tree: frozenset[str]


@dataclass(frozen=True)
class Held:
    """What the watcher holds on one outside link from round to round.

    ``arrived`` is when it was first seen, None for one already up when the watcher started. ``up`` is whether it was
    established when last read. ``pinned`` is every node pinned behind it, before ``counts`` decides which count;
    None when nothing ever was, so what is behind it can't be told.
    """

    arrived: float | None
    up: bool = False
    pinned: frozenset[str] | None = None


@dataclass(frozen=True)
class Holding:
    """What a round leaves for the next: each outside link's state, and every node of ours read and every node seen
    linked straight to one of them."""

    links: dict[Key, Held]
    near: frozenset[str]
    # Each open hub's group: a node of ours that just left it took its outside links along, but not yet what they
    # brought; and it is still in the hub's tree, where it is no loop (#247).
    groups: Mapping[str, frozenset[str]] = field(default_factory=dict)


@dataclass(frozen=True)
class Rules:
    """What a verdict goes by: our nodes, the open hubs' limits, the private range, the class rule and callsigns."""

    ours: frozenset[str]
    open: Mapping[str, int]
    private_below: int
    classify: Callable[[str, str, str], str]
    call_of: Callable[[str], str]


@dataclass(frozen=True)
class Judged:
    """A watched link's verdict: the nodes pinned behind it (None: can't tell), how many of them count, and whether
    its list has reached the hub, so it may be acted on. ``loop`` (#247) is the node of ours it makes a loop with, set
    only once that may be acted on."""

    behind: frozenset[str] | None
    count: int
    ready: bool
    loop: str | None = None


@dataclass(frozen=True)
class Verdict:
    """One round's verdict: each watched link on an open hub, each open hub that could be read with the count behind
    its outside links that can't be pinned on any of them (0 when none of those is watched), and what to hold for the
    next round."""

    links: dict[Key, Judged]
    unplaced: dict[str, int]
    held: Holding


def counts(node: str, far: Iterable[str], rules: Rules) -> bool:
    """Whether a node behind the far end(s) ``far`` counts: not a private number, nor on one of their callsigns."""
    if node.isascii() and node.isdigit() and int(node) < rules.private_below:
        return False
    call = rules.call_of(node)
    return not call or all(call != rules.call_of(end) for end in far)


def _brings(far: str) -> bool:
    """Whether a far end can bring nodes: a node number, not an app user's callsign."""
    return far.isascii() and far.isdigit()


def _group(hub: str, reads: Mapping[str, Read | None], ours: frozenset[str]) -> tuple[frozenset[str], set[str]]:
    """The nodes of ours linked to ``hub``, directly or through others of ours, as either end shows it; and those of
    them that couldn't be read."""
    group, ahead, unread = {hub}, [hub], set()
    while ahead:
        node = ahead.pop()
        read = reads.get(node)
        if read is None:
            unread.add(node)
        near = {far for far in read.conns if far in ours} if read is not None else set()
        near |= {other for other, seen in reads.items() if seen is not None and node in seen.conns}
        for other in near - group:
            group.add(other)
            ahead.append(other)
    return frozenset(group), unread


def _doubled(key: Key, outside: Mapping[Key, Mapping[str, Any]]) -> str | None:
    """The other node of ours that the far end of ``key`` is linked straight to as well, both links up: a loop, exact
    from our own reads. None when there's none."""
    hub, far = key
    if not is_established(outside[key]):
        return None
    others = [node for node, end in outside if end == far and node != hub and is_established(outside[(node, end)])]
    return min(others, key=int) if others else None


def _reached(nodes: frozenset[str], reads: Mapping[str, Read | None], ours: frozenset[str]) -> str:
    """Which of our ``nodes`` behind a link to name for the loop: one linked straight to a node not ours (not an app
    user, who can't carry it), where the loop most likely came in, rather than a repeater behind it."""
    entries = [node for node in nodes
               if reads.get(node) is not None and any(far not in ours and _brings(far) for far in reads[node].conns)]
    return min(entries or nodes, key=int)


def verdict(reads: Mapping[str, Read | None], held: Holding | None, rules: Rules, now: float) -> Verdict:
    """Judge every open hub's watched links from this round's ``reads`` of our nodes (None: not read) and what was
    ``held`` from the round before (None in the first round after a start)."""
    before = held.links if held is not None else {}
    # Whatever our nodes no longer show stays in a tree until their new lists reach it: last round's ours and their
    # direct far ends are never behind anyone this round. While a node can't be read, what it had is kept too.
    near = frozenset(node for node, read in reads.items() if read is not None).union(
        *(read.conns for read in reads.values() if read is not None))
    if held is not None and None in reads.values():
        near |= held.near
    outside = {(node, far): conn for node, read in reads.items() if read is not None
               for far, conn in read.conns.items() if far not in rules.ours and _brings(far)}
    after = {key: Held(before[key].arrived if key in before else None if held is None else now, is_established(conn),
                       before[key].pinned if key in before else None)
             for key, conn in outside.items()}
    links: dict[Key, Judged] = {}
    unplaced: dict[str, int] = {}
    groups: dict[str, frozenset[str]] = {}
    done: set[str] = set()
    for hub in rules.open:
        if hub in done:
            continue
        group, unread = _group(hub, reads, rules.ours)
        done |= group
        mine = [key for key in outside if key[0] in group]
        watched = [key for key in mine if key[0] in rules.open
                   and rules.classify(*key, str(outside[key].get("direction") or "")) in WATCHED]
        hubs = [node for node in group if node in rules.open]
        lately = frozenset().union(*(held.groups.get(node, frozenset()) for node in hubs)) if held else frozenset()
        if unread:
            # What the silent ones had stays as it was until they can be read again.
            after.update({key: was for key, was in before.items() if key[0] in unread})
            groups.update(dict.fromkeys(hubs, group | lately))
            links.update({key: Judged(None, 0, False, _doubled(key, outside)) for key in watched})
            continue
        groups.update(dict.fromkeys(hubs, group))
        far_ends = {far for node in group for far in reads[node].conns}
        tree = frozenset().union(*(reads[node].tree for node in group if node in rules.open))
        behind = tree - group - far_ends - (held.near if held is not None else frozenset())
        # A node of ours that left the group took its outside links with it, but the tree holds what they brought
        # for a moment longer: alone only when nothing outside was in the group as it was last round either.
        lone = len(mine) == 1 and {key for key in before if key[0] in group | lately} == set(mine)
        if lone:
            after[mine[0]] = replace(after[mine[0]], pinned=behind)
        else:
            for key in mine:
                if after[key].pinned is not None:
                    after[key] = replace(after[key], pinned=after[key].pinned & behind)
        placed = frozenset().union(*(after[key].pinned or frozenset() for key in mine))
        # Only said of a group with a watched link, which could have brought them: nets alone accuse nobody.
        lost = sum(counts(node, [far for _node, far in mine], rules) for node in behind - placed) if watched else 0
        unplaced.update(dict.fromkeys((node for node in group if node in rules.open), lost))
        for key in watched:
            pinned = after[key].pinned
            ready = after[key].up and key in before and before[key].up
            # Ours in the tree but not reached through ours, now or a round ago, is behind the lone link (#247).
            reached = (tree & rules.ours) - group - lately if lone and ready else frozenset()
            loop = _doubled(key, outside) or (_reached(reached, reads, rules.ours) if reached else None)
            links[key] = Judged(pinned, sum(counts(node, [key[1]], rules) for node in pinned or ()), ready, loop)
    return Verdict(links, unplaced, Holding(after, near, groups))


class OpenHubWatch:
    """Drops each Visitor or Member on an open hub that brings more nodes behind it than the hub's ``max_behind``.

    ``rules()`` gives what this round's verdict goes by; ``record(user, action, **fields)`` writes the action log.
    ``verdict`` is the last round's.
    """

    def __init__(self, verbs: Verbs, rules: Callable[[], Rules], record: Callable[..., None],
                 clock: Callable[[], float] = time.monotonic, reason: Callable[[str, str, str], Any] | None = None):
        self.verbs = verbs
        self.rules = rules
        self.record = record
        self.clock = clock
        # Fork feature (open hubs, #251): told (hub, far end, why) for each drop that was sent, for connection history.
        self.reason = reason
        self.verdict: Verdict | None = None
        # What the last round left for the next; None until the first round after a start.
        self._held: Holding | None = None
        # When a drop went to each link that every read since has still shown: until RETRY has passed, it isn't sent
        # again. A link no read shows any more has its stamp cleared, so one there with no stamp has dialed in again.
        self._sent: dict[Key, float] = {}
        self._lock = asyncio.Lock()

    @classmethod
    def for_engine(cls, engine: Any) -> OpenHubWatch | None:
        """The engine's watcher; None on a site with no network, or no hub with ``max_behind``."""
        limits = {hub: engine.verbs.roles[hub].max_behind for hub in engine.verbs.hubs
                  if engine.verbs.roles[hub].max_behind is not None}
        if not (limits and engine.network.active):
            return None

        def rules() -> Rules:
            rows = dict(engine.directory.rows)
            if engine.settings.demo:  # as Engine.describe has them, so a test's engine that never started agrees
                rows = {**demo.directory(engine.settings.monitored_ids()), **rows}
            directory = SimpleNamespace(rows=rows)
            return Rules(frozenset(engine.verbs.roles), limits, engine.settings.private_below,
                         lambda node, remote, direction: engine.class_rule.classify(node, remote, direction),
                         lambda key: callsigns.directory_call(directory, key))

        def reason(hub: str, remote: str, why: str) -> None:
            if engine.session_store is not None and engine.sessions is not None:
                engine.session_store.set_drop_reason(hub, remote, why)

        return cls(engine.verbs, rules, engine.record, lambda: engine.clock(), reason)

    async def run(self, stop: asyncio.Event, clock: Callable[[], float]) -> None:
        """``tick`` every ``EVERY`` seconds until ``stop`` is set."""
        while not stop.is_set():
            await asyncio.sleep(EVERY)
            try:
                await self.tick(clock())
            except Exception:
                log.exception("open hubs: could not look at the links; trying again")

    async def tick(self, now: float) -> None:
        """Read every node of ours now, and drop each watched link that brings more than its hub allows."""
        async with self._lock:
            nodes = list(self.verbs.roles)
            reads = dict(zip(nodes, await asyncio.gather(*map(self._read, nodes)), strict=True))
            rules = self.rules()
            self.verdict = verdict(reads, self._held, rules, now)
            self._held = self.verdict.held
            for key in [key for key in self._sent if key not in self._held.links]:
                del self._sent[key]  # the drop has shown
            for (hub, remote), judged in self.verdict.links.items():
                if judged.loop is not None:  # whatever the count (#247)
                    why = f"loop via {judged.loop}"
                elif judged.ready and judged.count > rules.open[hub]:
                    why = f"{judged.count} behind"
                else:
                    continue
                try:
                    await self._drop(hub, remote, why, now)
                except Exception:  # never a reason to leave the others
                    log.exception("open hubs: could not drop %s from %s", remote, hub)

    async def _read(self, node: str) -> Read | None:
        """A node's links and tree now; None when it can't be read, or its read has no tree."""
        try:
            snapshot = await self.verbs.read(node)
        except (VerbError, AmiError):
            return None
        if not snapshot or not snapshot.get("online") or "tree" not in snapshot:
            return None
        return Read({str(conn.get("node")): conn for conn in snapshot.get("conns") or []},
                    frozenset(str(node) for node in snapshot["tree"]))

    async def _drop(self, hub: str, remote: str, why: str, now: float) -> None:
        """Drop ``remote`` from ``hub`` and log it with ``why``, unless a drop sent less than ``RETRY`` ago hasn't shown."""
        if (hub, remote) in self._sent and now - self._sent[(hub, remote)] < RETRY:
            return
        self._sent[(hub, remote)] = now
        try:
            reply = await self.verbs.run(ilink(hub, 11, remote), hub)
        except AmiError as exc:
            error = str(exc) or "Asterisk did not answer"
        else:
            first = reply.strip().splitlines()[0] if reply.strip() else ""
            error = (first[7:] or "command was rejected") if first.startswith("Error: ") else ""
        if error:
            log.warning("open hubs: dropping %s from %s failed: %s", remote, hub, error)
        elif self.reason is not None:  # Fork feature (open hubs, #251): the session that ends says why
            self.reason(hub, remote, why)
        self.record(BY, DROP, node=hub, target=remote, detail=f"{why}: {error}" if error else why,
                    result=FAILED if error else DONE)
