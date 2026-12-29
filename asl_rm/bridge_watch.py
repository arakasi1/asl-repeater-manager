"""Bridges (fork feature, spec #222, #224): a bridge leaves its hub while the hub links out (ADR 0007).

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

The dashboard's own outgoing links (#229) go through ``dialing``
first, which drops the bridge before the hub dials, so none goes out at all:
``Engine.send_command`` calls it for every ``rpt cmd N ilink`` connect the
dashboard sends, from the verbs (Link to, Add, a scheduled link's start, Undo
and a scheduled link's end putting a link back), Advanced controls and
Admin's Schedule tab alike. Advanced controls' Disconnect first, whose ``ilink 6`` on
the hub would cut the bridge too, goes through ``cutting`` before that.

A change of the verbs or of a scheduled link (``verbs.Change``) is sent by ``make``, which
sees to everything else it means for a bridge: the choices to keep one in, the saved drops,
and what no round may do meanwhile. The order of that is told there and nowhere else (#332).

- **Outside** is what the class rule calls Linked on the hub's side: a node that
  is neither ours nor a partner's, which the hub dialed. It counts while it is
  still connecting, so a link being dialed already keeps the bridge out.
- **Joined hubs** are our hubs, partner hubs included, with a link between them,
  grouped as the page groups them (``hub-panels.js``). Unlike the page, a join
  counts in any state and as either end shows it: one being dialed is about to
  carry the hubs' audio, and the dashboard drops the bridge before it dials.
- **The drop and the return are commands to the bridge's own node,** never to the
  hub, so nothing Link to, Add, Undo or a scheduled link does with the hub's links
  ever touches the bridge, and no change on the hub is held up. Only the finish of
  a move (below) may be sent to a hub: to one that dialed the bridge.
- **Each drop is saved before it is sent** (``ScheduledLinkStore.bridge_drops``),
  so it survives a restart, and kept until the bridge is seen back in its hub.
  Only a saved drop is ever returned. A bridge someone has linked elsewhere by then
  is left there, and its drop forgotten. One linked back into its hub by hand
  while the hub is still linked out is dropped again.
- **A hub that isn't answering** may have an outside link, so a bridge isn't
  returned while its hub, a hub joined to it, or the bridge itself can't be read.
- **A link being dialed counts as made,** from ``dialing`` until a read shows it,
  ``not_dialed`` says it failed, or ``HOLD`` seconds pass. So the bridge isn't
  brought back in between, and a dial that fails brings it back at once.
- **A bridge's hub is whichever it dials** (#277): Add moves
  it to another hub, dialing from its own node. Whether it may go there is
  decided by ``may_join`` alone (#333), for everyone who wants it in a hub but
  the rounds: a person is warned where it will be heard, and it is then kept in
  for those links (#318), also in the hub it is out of; an Undo is refused, or
  waits when the change forgot a saved drop for there (#355); a
  scheduled link waits, or leaves it to the rounds. Once it has dialed the hub,
  a drop saved for another is forgotten, so it is never brought back there.
- **A move that was cut short is finished** (#344). The new hub is linked before the old link is dropped, so a drop that
  fails, or a stop in between, leaves the bridge in both. Each move is saved before its dial (``BridgeMove``), and a round
  that finds both links there, the new one up, drops the old one, every ``RETRY`` seconds while it shows. A second link
  without a saved move was made by someone else and stays. The move is over as soon as what can be read shows that either
  link is gone, or that one now there was dialed from the other end, so by someone since (``_is_over``); with the next
  move of that bridge, and a Disconnect or Remove that dropped one of the two; and when its dial fails. A change made
  before that drops the old link too, and neither its Undo nor its scheduled link's end puts it back (``taking_out``).
- **A canceled dial may come up after all** (#350), when the command that takes it back was refused or got no answer. The page
  said that the bridge wasn't moved, so that late link is the one to go, whatever is done with the bridge since: it is saved
  (``LateLink``), and dropped every ``RETRY`` seconds while it shows and the bridge is in another hub, is to go back to one, or
  was disconnected (``_late_goes``). Once it is all there is, it stays. It has ``RETRY`` seconds from the cancel to show, and
  is over once it was seen and is gone, or is dialed anew, so that one made by hand later stays (``_look_for_late``).
- **A link that was told to go isn't counted on,** by a round or a change, until it is seen gone, was refused, or still
  shows ``RETRY`` seconds later (``_going``, from the one record ``_told_to_go``). It may go at any moment, and the bridge
  would be in no hub. So a change that would leave the bridge on such a link first waits (``settled``), and then goes by
  the links there are. No finish is sent meanwhile, so that takes ``RETRY`` seconds at most. A link that a round drops as
  the hub links out isn't one of these: its saved drop brings the bridge back. After a restart it is (#353), as nothing
  else tells then that the bridge isn't back in that hub; but not once a round had seen it gone or dialed it back.
- **Disconnect on a bridge** (#316) forgets its saved drop, so
  it stays out until someone links it again. So does Remove, for the hub it takes the bridge out of (#355). While that link
  still shows, a round that finds the hub linked out drops it again, but saves no drop for it.
- **A bridge can be kept in for one outside link, by choice** (#317): a saved ``BridgeKeep`` says for which bridge,
  the hub that dialed and the outside node. ``_covered`` is the one place that asks whether a link is covered, so a
  round, the drop before a dial, the verbs and the ⚠ agree; any other outside link still takes the bridge out.
  ``would_take_out`` says which bridges a Link to would take out, for its question or a scheduled link's start (#319),
  and ``make`` saves the choices before the dial. One ends once a read has shown for ``HOLD`` seconds that its link
  is gone, or no longer reaches the bridge (it was moved, disconnected or its hub unjoined), and at once after a change
  that did that. While that can't be told, because a hub isn't answering, it stays. A link the dashboard dials with nobody
  asked (Advanced controls, a scheduled command) is a new one: a choice left from an earlier link to the same node is
  forgotten first.
- **A hub's run that keeps bridges in** (#319) also saves which outside links its link brings to a hub (``brings``), as a
  bridge may come there later. ``brought_by_runs`` turns them into choices for one that is about to, by its own scheduled
  link or going home from it. They end as a choice does, with their link or the run's own, or with the run.
- **A bridge's own scheduled link can keep it in for its whole window** (#321): in the hub that link is to, whatever
  outside link reaches it there, whoever made it. ``ScheduledLinkStore.window_hubs`` tells that from the run in progress,
  so it is saved nowhere else, survives a restart and is over with the run. ``_covered`` asks it for the hub the bridge
  is in, so it doesn't go along to another.
- A drop is sent again once ``RETRY`` seconds have passed without the bridge
  leaving, and a return once they have passed without its link coming up, for as
  long as the links still call for it.

Why a bridge is out (#230): while a saved drop keeps it out of
its hub, every page is told so in the ``network`` message (``out`` on its
``bridges`` entry, cut by ``limited_view.bridge_out``): which hub linked out to
which outside node, or, once none does, that it is on its way back. A bridge
whose return was refused, or still out ``BACK_WITHIN`` seconds after nothing
keeps it out, should be back but isn't, so its hub gets a ⚠ (``overdue``, which ``limited_view.schedule_flags``
lays over the failure flags). It is worked out from the links each round and
stored nowhere, so it goes by itself once the bridge is back, its drop is
forgotten or the hub links out again; a restart only starts its wait again.
The pages are told a bridge is out from the round that drops it, and after a
restart from the saved drops until the first round, since a map that sees the
bridge gone before it is told has it in no hub (#242).
What a bridge is kept in for goes the same way, as ``kept`` (``limited_view.bridge_kept``), while it is in.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Collection, Iterable, Iterator, Mapping
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from functools import partial
from typing import Any, NamedTuple

from . import limited_view, socket_messages
from .actions import DONE, FAILED
from .ami import AmiError
from .command_result import Kind
from .commands import DROP, LinkCommand, drop as drop_link, link as make_link
from .link_class import LINKED, OUTGOING
from .network import is_established
from .scheduled_links import BridgeDrop, BridgeKeep, BridgeMove, LateLink, RunLink, ScheduledLinkStore
from .verbs import (
    Answer, Asks, Change, Link, Outcome, Settled, StaysOut, TakenOut, Unread, VerbError, Verbs, Verdict, listed, turned,
)

log = logging.getLogger("asl_rm")

# How often the links are read: ADR 0007 has outside audio reach the talkgroup for a second or two at most.
EVERY = 2.0
# How long a drop or return that was sent waits to show before it is sent again, while the links still call for it.
RETRY = 30.0
# How long a link the dashboard is about to dial counts as made without showing (#229).
HOLD = 30.0
# The action log's entries, and the name they go under.
LEAVE, RETURN, FINISH = "bridge leave", "bridge return", "bridge move finish"
BY = "dashboard"
# How long a bridge may still be out once nothing keeps it out, before its hub's ⚠ says it should be back: time for the
# return and the one sent again RETRY seconds later to take, so the ⚠ means two tries didn't.
BACK_WITHIN = 2 * RETRY
# The ⚠'s kind (schedule-flags.js), beside the failure flags'.
KIND = "bridge"


class Outside(NamedTuple):
    """An outside node (``remote``) that one of our hubs (``source``) dialed."""

    source: str
    remote: str


class ToldToGo(NamedTuple):
    """That a change, or a round that finishes one, told a bridge's link to a hub to go, and when; or, from before a restart,
    any round. ``may_go`` is False once that was refused, or the link had its time and is there still. ``for_good`` is for a
    Disconnect or Remove that was taken, after which the bridge isn't to come back there."""

    at: float
    may_go: bool = True
    by_round: bool = False
    for_good: bool = False


def _outgoing(conn: Mapping[str, Any]) -> bool:
    return str(conn.get("direction") or "").upper() == OUTGOING


def _dialed(links: Mapping[str, dict], hub: str, other: str) -> dict[str, dict]:
    """``links`` with the hub's link to ``other`` added as connecting, where they don't show it yet."""
    if other in links.get(hub, {}) or hub in links.get(other, {}):
        return dict(links)
    more = {hub: {**links.get(hub, {}), other: {"node": other, "direction": "OUT", "state": "CONNECTING"}}}
    if other in links:
        more[other] = {**links[other], hub: {"node": hub, "direction": "IN", "state": "CONNECTING"}}
    return {**links, **more}


def _without(links: Mapping[str, dict], dropped: Iterable[Link]) -> dict[str, dict]:
    """``links`` as they are once these are dropped."""
    gone = {frozenset((link.a, link.b)) for link in dropped}
    return {node: {other: conn for other, conn in conns.items() if frozenset((node, other)) not in gone}
            for node, conns in links.items()}


async def cut_first(watch: BridgeWatch | None, hub: str, target: str) -> Callable[[], Awaitable[None]]:
    """``watch.cutting`` before Advanced controls' Disconnect first; returns what to await when ``hub``'s links stay as
    they are and ``target`` isn't dialed."""
    if watch is None:
        return _nothing
    await watch.cutting(hub, target)
    return lambda: watch.not_cut(hub, target)


async def _nothing() -> None:
    pass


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
    **fields)`` writes the action log. ``told_out`` is awaited when ``out`` or ``kept`` changed, ``told_overdue`` when
    ``overdue`` did.
    """

    def __init__(self, verbs: Verbs, store: ScheduledLinkStore, outside: Callable[[str, str], bool],
                 record: Callable[..., None], clock: Callable[[], float] = time.monotonic,
                 told_out: Callable[[], Awaitable[None]] | None = None,
                 told_overdue: Callable[[], Awaitable[None]] | None = None):
        self.verbs = verbs
        self.store = store
        self.outside = outside
        self.record = record
        self.clock = clock
        # Links the dashboard is dialing, as (the hub that dials, the node dialed): until when they count as made.
        self._dialing: dict[tuple[str, str], float] = {}
        # Each bridge a saved drop keeps out, as every page is told it (limited_view.bridge_out). Fork fix
        # (#242): from the saved drops at start, as they were told before, until the first round can
        # read the links; with nothing the map would have the bridge in no hub until then.
        self.out: dict[str, dict[str, str]] = {}
        for drop in store.bridge_drops():
            self.out.setdefault(drop.node, limited_view.bridge_out(drop, True))
        # What each bridge that is in is kept in for, as every page is told it (limited_view.bridge_kept).
        self.kept: dict[str, list[dict[str, str]]] = {}
        # Choices whose change is being carried out: never stale. Those whose link was seen not to reach their bridge,
        # and since when. Those that end as soon as that is seen, and until when that goes for them.
        self._asked: set[BridgeKeep] = set()
        self._gone: dict[BridgeKeep | RunLink, float] = {}
        self._ending: dict[BridgeKeep, float] = {}
        # Bridges that a change is dialing into a hub, or disconnecting (#347): no round brings one back to a hub meanwhile.
        # Before that, each whose move or Disconnect is being planned, and the hub it is to go to, "" for none.
        self._moving: set[str] = set()
        self._planned: dict[str, str] = {}
        # Bridges whose links changes are about to change, or wait for, and how many do: no round finishes an earlier move of
        # one meanwhile (#344).
        self._changing: Counter[str] = Counter()
        # Each (bridge, hub) link that a change, or a round that finishes one, last told to go, until it is seen gone. After a
        # restart, those that were saved with a drop: an Undo's (#351), and a round's own (#353), as ``_sent`` is lost.
        self._told_to_go: dict[tuple[str, str], ToldToGo] = {
            join: ToldToGo(at) for join, at in store.told_to_go().items()}
        # How long ``settled`` waits for one. On the engine's clock it has had its time by then.
        self.settle_seconds = RETRY
        # Each (bridge, hub) whose drop this round sent and its node took: out already, though the links read show it in.
        self._left_now: set[tuple[str, str]] = set()
        # Each hub with a bridge that should be back but isn't: its ⚠, {at, reason, kind, bridge}.
        self.overdue: dict[str, dict[str, Any]] = {}
        self.told_out = told_out
        self.told_overdue = told_overdue
        # Since when nothing has kept each bridge out of its hub (hub, when); what its last return failed with; its ⚠.
        self._waiting: dict[str, tuple[str, float]] = {}
        self._failed: dict[str, str] = {}
        self._late: dict[str, dict[str, Any]] = {}
        # The drop or return last sent, by bridge and hub, and when: until it shows, nothing is sent for RETRY seconds.
        self._sent: dict[tuple[str, str], tuple[str, float]] = {}
        # Each (bridge, hub) whose last return Asterisk refused or never got, so that no link of it can show later.
        self._not_returned: set[tuple[str, str]] = set()
        self._lock = asyncio.Lock()

    @classmethod
    def for_engine(cls, engine: Any) -> BridgeWatch | None:
        """The engine's watcher; None on a site with no bridge, no network, or no store to keep drops in."""
        if not (engine.verbs.bridges and engine.verbs.hubs and engine.network.active) or engine.scheduled_links is None:
            return None
        watch = cls(engine.verbs, engine.scheduled_links,
                    lambda hub, remote: engine.class_rule.classify(hub, remote, OUTGOING) == LINKED,
                    record=engine.record, clock=lambda: engine.clock(),
                    told_overdue=lambda: engine.hub.cut_again(socket_messages.SCHEDULE_FLAGS))

        async def told_out() -> None:
            engine.network.bridges_out, engine.network.bridges_kept = watch.out, watch.kept
            await engine.hub.tell(socket_messages.NETWORK, engine.network.payload())

        watch.told_out = told_out
        engine.network.bridges_out = watch.out  # Fork fix (#242): the saved drops' until the first round
        return watch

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
            links, groups = await self._read([*self.verbs.hubs, *bridges], now)
            self._end_keeps(links, groups, now)
            for bridge in bridges:
                try:
                    await self._watch(bridge, links, groups, now)
                except Exception:  # never a reason to leave the others
                    log.exception("bridges: could not look at %s", bridge)
            await self._tell(bridges, links, groups, now)
            self._left_now.clear()

    async def dialing(self, dials: Iterable[tuple[str, str]]) -> None:
        """Before the dashboard dials these links, as (the node that dials, the node dialed), drop each bridge they
        would take out of its hub; until each shows, the watcher counts it as made, so it doesn't bring the bridge back.

        Only a hub's link to an outside node or another hub can do that. A drop refused doesn't hold up the dial:
        the watcher sends it again as it would for any outside link.
        """
        until = self.clock() + HOLD
        held = [(hub, other) for hub, other in dials
                if hub in self.verbs.hubs and (other in self.verbs.hubs or self.outside(hub, other))]
        if not held:
            return
        await self._forget_stale(held)
        self._dialing.update(dict.fromkeys(held, until))
        await self._round()

    async def may_join(self, bridge: str, hub: str, asks: Asks, kept: Collection[BridgeKeep] = (), *,
                       coming: bool = False) -> Answer:
        """Whether the bridge may go into ``hub`` as the links are now, for whoever ``asks`` (ADR 0007). Sends and saves
        nothing, so a plan may ask it again. Raises Unread when the hub, or a hub joined to it, can't be read, as it may
        link out.

        A round's own rule says which outside links reach the bridge there and which it is kept in for. ``kept`` are choices
        that count beside those: a start's and the way home's are what hubs' scheduled links keep it in for (#319), an
        Undo's are those it puts back. ``coming`` is for a start that found the bridge without any link and its saved drop
        for this hub, so that the rounds bring it there once they may.

        - **A person** is warned of every link that reaches it, and a Yes is a choice for each (#318). Refused only when
          nothing keeps the bridge out of the hub it left: the rounds bring it back, and a move would only be its Undo.
        - **A start** waits for a link that isn't in ``kept`` (#320). A choice from before doesn't count, as it wasn't about
          this move. One with the box goes whatever links there are (#321).
        - **An Undo** is refused for a link nobody chose. A saved drop for the hub is no reason: it goes with the change.
        - **The way home** is left to the rounds while such a link is up, or when they are to bring it there already.
        """
        reach = await self._heard_on(bridge, hub)
        saved = self.saved_drop(bridge)
        dropped = saved is not None and saved.hub == hub
        heard_on, kept = tuple(reach), tuple(kept)
        against = tuple(keep for keep, chosen in reach.items() if not chosen and keep not in kept)
        chooses = asks in (Asks.PERSON, Asks.STAYING_START)
        answer = partial(Answer, heard_on=heard_on, against=against,
                         controls=frozenset(keep.source for keep in heard_on) if chooses else frozenset())
        name, its_hub = self.verbs.name(bridge), self.verbs.name(hub)
        on_its_way = f"{name} is on its way back to {its_hub}"

        if asks is Asks.UNDO:
            if against:
                return answer(Verdict.REFUSED, self._linked_out(bridge, hub, against[0]))
            return answer(Verdict.GOES, keeps=kept)
        if asks is Asks.WAY_HOME:
            if against:
                first = against[0]  # the rounds see to the others too
                why = f"{name} goes back to {its_hub} once {self.verbs.name(first.source)} is no longer linked to " \
                      f"{self.verbs.name(first.remote)}"
                return answer(Verdict.LATER, why, keeps=kept, drop_for=None if dropped else first)
            return answer(Verdict.LATER, on_its_way, keeps=kept) if dropped else answer(Verdict.GOES, keeps=kept)
        if coming and (asks is Asks.STAYING_START or (kept and not against)):
            return answer(Verdict.LATER, f"{name} goes back to {its_hub}", keeps=kept)
        if dropped and all(reach.values()):
            return answer(Verdict.REFUSED if asks is Asks.PERSON else Verdict.LATER, on_its_way)
        if asks is Asks.START and (unasked := against or [keep for keep in heard_on if keep not in kept]):
            return answer(Verdict.WAITS, self._linked_out(bridge, hub, unasked[0]))
        return answer(Verdict.GOES, keeps=() if asks is Asks.STAYING_START else heard_on)

    def _linked_out(self, bridge: str, hub: str, cause: BridgeKeep) -> str:
        """Why the bridge can't join the hub now: ``cause``, an outside link of the hub or of one joined to it."""
        name = self.verbs.name
        via = "" if cause.source == hub else f" is joined to {name(cause.source)}, which"
        return f"{name(hub)}{via} is linked out to {name(cause.remote)}, so {name(bridge)} can't join it until that link ends"

    async def _heard_on(self, bridge: str, hub: str) -> dict[BridgeKeep, bool]:
        """Every outside link the bridge would be heard on in ``hub`` now, the hub's own first, each as the choice that
        keeps it in for that link, and whether it is kept in for it already (#318). Raises Unread when the hub, or a hub
        joined to it, can't be read: it may have one."""
        async with self._lock:
            links, groups = await self._read(self.verbs.hubs, self.clock())
        silent = [member for member in self.verbs.hubs if member in groups[hub] and member not in links]
        if silent:
            raise Unread(f"{self.verbs.name(silent[0])} isn't answering, so whether it links out can't be told")
        return {BridgeKeep(bridge, *link): self._covered(bridge, hub, link) for link in self._outside(hub, groups, links)}

    async def would_take_out(self, hub: str, target: str, dropping: Iterable[Link], *, also_out: bool = False) -> list[TakenOut]:
        """The bridges that ``hub`` dialing ``target``, and then dropping its links ``dropping``, would take out of their
        hubs, each with the outside links it would be heard on if it stayed: also one that goes as the change ends.

        A new link needs a choice of its own, so one left from an earlier link to the same node doesn't count. A bridge
        that is out already, or about to leave for another link, isn't taken out by this one, nor one whose own scheduled
        link keeps it in there. With ``also_out`` they count all the same, one that is out in the hub it is to go back to,
        and so does a link to ``target`` that is there already (#319).
        """
        async with self._lock:
            bridges = [node for node in self.verbs.roles if node in self.verbs.bridges]
            now, _groups = await self._read([*self.verbs.hubs, *bridges], self.clock())
            out = {drop.node: [drop.hub] for drop in self.store.bridge_drops()} if also_out else {}
        during = _dialed(now, hub, target)
        after = _without(during, dropping)
        if also_out:
            now = _without(now, [Link(hub, target)])
        groups, groups_during, groups_after = (joined_hubs(self.verbs.hubs, links) for links in (now, during, after))
        found = []
        for bridge in bridges:
            for own in self._in_hubs(bridge, now) or out.get(bridge, []):
                before = self._outside(own, groups, now)
                heard_on = [cause for cause in self._outside(own, groups_during, during) if cause not in before]
                lasting = set(self._outside(own, groups_after, after))
                leaves = own not in self.store.window_hubs(bridge) and not self._against(bridge, own, groups, now)
                if (also_out or leaves) and lasting.intersection(heard_on):
                    found.append(TakenOut(bridge, own, tuple(BridgeKeep(bridge, *cause) for cause in heard_on)))
        return found

    async def brings(self, hub: str, target: str) -> list[tuple[str, str]]:
        """The outside links that ``hub`` linked to ``target`` brings to a hub of ours, as (the hub that dialed, the node):
        that link itself, or those that joining another hub has reach more hubs. The same when the link is there already."""
        async with self._lock:
            links, _groups = await self._read(self.verbs.hubs, self.clock())
        before = _without(links, [Link(hub, target)])
        after = _dialed(before, hub, target)
        reached, reaches = ({own: self._outside(own, joined_hubs(self.verbs.hubs, there), there) for own in self.verbs.hubs}
                            for there in (before, after))
        return list(dict.fromkeys(tuple(link) for own in self.verbs.hubs for link in reaches[own] if link not in reached[own]))

    async def brought_by_runs(self, bridge: str, hub: str) -> dict[BridgeKeep, list[str]]:
        """The outside links that reach ``hub`` now through a hub's scheduled link that keeps bridges in (#319), each as the
        choice that keeps this one in for it, with the owners of those scheduled links: for a bridge that comes there while
        their runs are in progress. Not one that reaches the hub without them, or that was made since."""
        if not (runs := self.store.run_links()):
            return {}
        async with self._lock:
            links, groups = await self._read(self.verbs.hubs, self.clock())
        found: dict[BridgeKeep, list[str]] = {}
        here = self._outside(hub, groups, links)
        for one in runs:
            cause, without = Outside(one.source, one.remote), _without(links, [Link(one.node, one.target)])
            if cause in here and cause not in self._outside(hub, joined_hubs(self.verbs.hubs, without), without):
                found.setdefault(BridgeKeep(bridge, *cause), []).append(one.owner)
        return found

    def keeps(self) -> list[BridgeKeep]:
        """Every choice there is to keep a bridge in for an outside link."""
        return self.store.bridge_keeps()

    async def make(self, change: Change, send: Callable[[], Awaitable[Outcome]]) -> Outcome:
        """Make a change: ``send`` sends its commands and says how that went. What it means for bridges is seen to around
        that, in this order. Raises VerbError, before anything is sent, when what has to be saved first can't be.

        - **The choices** to keep a bridge in (``change.keeps``, #317) are saved first, or the drop before the dial
          (``dialing``, which each link's command goes through by itself) would take the bridge out. Those there were are
          noted for the Undo before that.
        - **No round returns a bridge that the change dials into a hub** (#277), from before the dial until its drop for any
          other hub is forgotten: it would be in two hubs. ``planning`` has seen to that since before its links were read (#343).
        - **A bridge's move from one hub to another** is saved before it is sent, by ``_moving_out`` around ``send`` (#344), so
          that the rounds can finish it.
        - **When the new links aren't made,** or the change is cut short, the choices end, and a bridge that left for a link
          Asterisk took but that never came up is brought back at once (#229). One that was to be moved isn't to be brought
          in by the watcher either, so its choices are forgotten first (#318).
        - **When they are,** a bridge's drop for any other hub is forgotten, but not one that an Undo saves again.
        - **The Undo of what was done with a bridge while it was out** saves that drop before anything is sent
          (``_waiting_again``, #342, #345): once the bridge has left, nothing else would bring it back.
        - **Last, the choices without a link that reaches their bridge end,** once that shows: of a bridge that was moved,
          disconnected or taken out of a hub. Forgotten while it is still seen in, it would be dropped by a round, and so
          brought back.
        - **A bridge's Disconnect or Remove** goes the other way round (``_staying_out``): its drop is forgotten first, and no
          round runs until it is sent. One that was still running then doesn't return it either (#347). That holds ``_lock``,
          which isn't reentrant and which a hub's dial takes (``dialing``), so it is only for a change that makes no links,
          such an Undo included. Everything else here is sent without it.

        The links have changed by the last two steps, so what fails there is logged, and the outcome, with its Undo, stands.
        """
        note = change.for_watch
        note.kept_before = self._kept_before(change)
        send = partial(self._moving_out, change, send)
        if note.stays_out:
            with self._moving_in([note.stays_out.bridge]):
                outcome = await self._staying_out(change, note.stays_out, send)
            await self._end_choices(change)
            return outcome
        dials = [(step.command.local, step.command.remote) for step in change.connects]
        joins = list(filter(None, (self.verbs.bridge_join(Link(*dial)) for dial in dials)))
        again = note.saves_again
        moving = {bridge for bridge, _hub in joins} | ({again.node} if again and dials else set())
        with self._moving_in(moving):
            outcome = None
            try:
                with self._keeping(change.keeps):
                    outcome = await (self._waiting_again(change, again, send) if again else send())
            finally:
                if outcome is None or not outcome.connected:
                    if change.node in self.verbs.bridges:  # not moved after all, so no round is to bring it in either (#318)
                        self._forget([keep for keep in change.keeps if keep not in note.kept_before])
                    await self._end(change.keeps)
                    if dials:
                        await self.not_dialed(dials)
            if outcome.connected and (joins or (again and outcome.ok)):
                try:
                    await self._moved(joins, again)
                except Exception:
                    log.exception("bridges: could not note the hub a bridge is in after: %s", change.message)
        if outcome.connected:
            await self._end_choices(change)
        return outcome

    async def _moving_out(self, change: Change, send: Callable[[], Awaitable[Outcome]]) -> Outcome:
        """Send a change with the moves of bridges in it saved first (#344), so that the rounds finish one whose old link
        isn't dropped. Raises VerbError, before anything is sent, when they can't be saved.

        The saved ones take the place of the same bridges' earlier ones once the new links are up. Until then those stand beside
        them, the new ones first, so that a stop before the dial leaves an unfinished move to be finished.
        """
        moves, bridges, name = self._moves_of(change), self._bridges_of(change), self.verbs.name
        earlier = [move for move in self.store.bridge_moves() if move.node in bridges]
        if moves:
            try:
                self.store.save_moves([*moves, *earlier])
            except sqlite3.Error as exc:
                raise VerbError(f"it couldn't be saved that {name(moves[0].node)} is to leave "
                                f"{listed(name(move.hub) for move in moves)}, so nothing was sent: {exc}") from exc
        with self._no_finish(bridges):
            late = self._dialed_anew(change)
            outcome = await send()
        self._note_told(change, outcome)
        self._note_late(change, moves, late, outcome)
        if not outcome.connected:
            # A canceled link that comes up isn't what an earlier move was to (#350).
            canceled = {(one.node, one.hub) for one in self.store.late_links()}
            earlier = [move for move in earlier if (move.node, move.target) not in canceled]
            if moves:
                try:
                    self.store.save_moves(earlier, instead_of=moves)
                except sqlite3.Error:  # a round ends them, as there is no link to the new hub
                    log.exception("bridges: could not forget a move that wasn't made: %s", change.message)
            return outcome
        if not moves:
            self._end_moves(earlier, outcome.change)
        elif earlier:
            try:
                self.store.save_moves(moves)
            except sqlite3.Error:  # the rounds end them, or finish them after the new ones
                log.exception("bridges: could not forget a move that is over: %s", change.message)
        if not outcome.ok and (still := self._still_in(moves, outcome)):
            leaves = f"be taken out of {listed(name(move.hub) for move in still)}."
            node, target = name(still[0].node), name(still[0].target)
            outcome.error += f" {node} will {leaves}" if change.connects else f" {node} is still in {target} too, and will {leaves}"
            outcome.finished_later = True
        return outcome

    def _dialed_anew(self, change: Change) -> list[LateLink]:
        """Forget the late links (#350) that a change is about to dial: one that comes up is its own now, also after a stop.
        Returns them, for when it doesn't."""
        dials = set(map(self.verbs.bridge_join, change.made))
        late = [one for one in self.store.late_links() if (one.node, one.hub) in dials]
        try:
            self.store.forget_late((one.node, one.hub) for one in late)
        except sqlite3.Error as exc:
            raise VerbError(f"it couldn't be saved that {self.verbs.name(late[0].node)} is dialed anew, so nothing was sent: "
                            f"{exc}") from exc
        return late

    def _note_late(self, change: Change, moves: Iterable[BridgeMove], earlier: list[LateLink], outcome: Outcome) -> None:
        """Save which links of bridges a change canceled that may come up after all (#350), and put in ``NotTakenBack.then``
        that they will go then, for its error. Or what it has done to those there were: ``earlier`` are those that it was to
        dial."""
        if outcome.connected:
            dropped = {join for join in map(self.verbs.bridge_join, outcome.change.dropped) if join}
            linked = {join[0] for join in map(self.verbs.bridge_join, change.made) if join}
            out = change.for_watch.stays_out
            disconnected = {out.bridge} if out and not out.hub else set()
            late = [replace(one, stays_out=one.node in disconnected) for one in self.store.late_links()
                    if one.node in linked | disconnected and (one.node, one.hub) not in dropped]
        else:
            # Canceled for good this time, whichever dial it was.
            not_taken = {(command.local, command.remote) for command in outcome.not_taken_back}
            taken_back = {(command.local, command.remote) for command in outcome.commands if command.name == DROP} - not_taken
            dropped = {join for ends in taken_back if (join := self.verbs.bridge_join(Link(*ends)))}
            earlier = [one for one in earlier if (one.node, one.hub) not in dropped]
            joins = {self.verbs.bridge_join(Link(command.local, command.remote)): command
                     for command in outcome.not_taken_back}
            # One in no hub, and not to go back to any, has only this link once it comes up, so that stays. Unless it was
            # disconnected since the first dial there was canceled: it is to stay out still, and this dial has its own time.
            homes = {(move.node, move.hub) for move in moves}
            if change.for_watch.saves_again is None:  # that one's drop goes with the change that failed
                homes |= {(drop.node, drop.hub) for drop in self.store.bridge_drops()}
            stay_out = {(one.node, one.hub) for one in earlier if one.stays_out}
            new = []
            for join, command in joins.items():
                has_home = join and any(node == join[0] and hub != join[1] for node, hub in homes)
                if has_home or join in stay_out:
                    new.append(LateLink(*join, command.local == join[1], self.clock() + RETRY, stays_out=not has_home))
            late = [*earlier, *new]
        try:
            self.store.forget_late(dropped)
            self.store.save_late(late)
        except sqlite3.Error:  # the commands were sent, so the outcome stands
            log.exception("bridges: could not note which canceled links may come up after all: %s", change.message)
            return
        if not outcome.connected:
            for one in new:
                name, link = self.verbs.name, outcome.not_taken_back[joins[(one.node, one.hub)]]
                link.then = (f"If it {'is still up' if link.up else 'comes up after all'}, {name(one.node)} will be taken out of "
                             f"{name(one.hub)}.")

    def _note_told(self, change: Change, outcome: Outcome) -> None:
        """Note which links of bridges to hubs a change told to go: its drops, the ones not sent as refused, or else what it
        took back."""
        now = self.clock()
        if not outcome.connected:
            refused = {(command.local, command.remote) for command, link in outcome.not_taken_back.items()
                       if link.result.kind is not Kind.NO_ANSWER}
            taken_back = [(command.local, command.remote) for command in outcome.commands if command.name == DROP]
            self._told_to_go |= {join: ToldToGo(now, ends not in refused) for ends in taken_back
                                 if (join := self.verbs.bridge_join(Link(*ends)))}
            return
        done = outcome.change
        may_go = [*done.dropped, *(done.kept[:1] if outcome.unsure else ())]
        # With the answer lost it may be in there still, and then a round takes it out like any other, to come back (#355).
        for_good = done.dropped if change.for_watch.stays_out else ()
        self._told_to_go |= {join: ToldToGo(now, link in may_go, for_good=link in for_good) for link in change.dropped
                             if (join := self.verbs.bridge_join(link))}

    def _end_moves(self, moves: Iterable[BridgeMove], done: Change) -> None:
        """End those of these moves whose bridge a change linked anew, or took out of one of the two hubs: where it is to be
        was decided since. Not left to the rounds, which can't tell while a hub is silent."""
        dropped = set(map(self.verbs.bridge_join, done.dropped))
        dialed = {join[0] for join in map(self.verbs.bridge_join, done.made) if join}
        for move in moves:
            if move.node in dialed or not dropped.isdisjoint({(move.node, move.hub), (move.node, move.target)}):
                try:
                    self.store.forget_move(move)
                except sqlite3.Error:  # the links have changed, so the outcome stands
                    log.exception("bridges: could not forget a move that is over: %s", done.message)

    def _moves_of(self, change: Change) -> list[BridgeMove]:
        """The moves of bridges from one hub to another in a change: each link to a hub that it drops while it makes one to
        another, or, in an Undo, leaves one there. A Remove leaves one too, but takes the bridge nowhere."""
        made = sorted(zip(change.made, change.connects, strict=True), key=lambda pair: not pair[0].up)
        to = [(link, step.command.local) for link, step in made] + [(link, link.a) for link in change.for_watch.stays]
        targets: dict[str, tuple[str, bool]] = {}
        for link, dialer in to:
            if join := self.verbs.bridge_join(link):
                targets.setdefault(join[0], (join[1], dialer == join[1]))
        moves = []
        for link, step in zip(change.dropped, change.drops, strict=True):
            join = self.verbs.bridge_join(link)
            if join and join[0] in targets:
                target, target_dialed = targets[join[0]]
                moves.append(BridgeMove(*join, target, step.command.local == join[1], target_dialed))
        return moves

    def _still_in(self, moves: Iterable[BridgeMove], outcome: Outcome) -> list[BridgeMove]:
        """Those of these moves whose old link the change couldn't drop."""
        kept = set(map(self.verbs.bridge_join, outcome.change.kept if outcome.change else ()))
        return [move for move in moves if (move.node, move.hub) in kept]

    @contextmanager
    def _no_finish(self, bridges: Collection[str]) -> Iterator[None]:
        """No round finishes an earlier move of these bridges while a change to their links is planned and sent (#344): one
        that takes a bridge out of the hub it was moved to would leave it in none."""
        self._changing.update(bridges)
        try:
            yield
        finally:
            self._changing.subtract(bridges)

    def is_moving(self, bridge: str) -> bool:
        """Whether a move of the bridge is saved, or a canceled link of it (#350), so that a link may have to go yet
        (``taking_out``)."""
        return bool(self.store.bridge_moves(node=bridge) or self.store.late_links(node=bridge))

    def taking_out(self, bridge: str, links: Mapping[str, dict]) -> set[str]:
        """The hubs that a saved move of the bridge has yet to take it out of (#344), by its ``links`` as a change has just read
        them. That change drops those links too, but neither its Undo nor its scheduled link's end puts them back: the bridge
        goes back to the hub it was moved to alone.

        None unless the link there is up, as in ``_finish``: without it the old hub is the bridge's still. Nor when the hub it
        was moved to is one that a later move takes it out of. A canceled link that came up after all is one of these
        too (#350)."""
        now, own = self.clock(), {bridge: links}
        hubs = {one.hub for one in self._late_shown(bridge, own) if self._late_goes(one, own, now)}
        for move in self.store.bridge_moves(node=bridge):
            if (move.hub in links and is_established(links.get(move.target)) and move.target not in hubs
                    and not self._is_over(move, {bridge: links})):
                hubs.add(move.hub)
        return hubs

    async def settled(self, bridge: str, *hubs: str) -> Settled:
        """Wait until none of the bridge's links to our hubs, or only to ``hubs``, is going any more (``_going``): before the
        links are read for a change that may leave the bridge on one of them. No finish is sent meanwhile, and a round that
        has sent one holds ``_lock`` until it has the answer, so that is waited for too. Without such a link nothing is read.

        One that was never seen to go has had its time after ``settle_seconds``, and counts as there again. So a drop that has
        no effect holds up a change once, and refuses none."""
        def told() -> dict[str, ToldToGo]:
            return {hub: what for (node, hub), what in self._told_to_go.items() if node == bridge and (not hubs or hub in hubs)}

        if not (asked := told()):
            return Settled()
        until, shown = self.verbs.clock() + self.settle_seconds, set()
        with self._no_finish([bridge]):
            while True:
                async with self._lock:
                    now = self.clock()
                    links, _groups = await self._read([*self.verbs.hubs, bridge], now)
                    self._see_gone(bridge, links)
                    left = told()
                    going = [hub for hub in left if self._going(bridge, hub, now)]
                    if not going or self.verbs.clock() >= until:
                        self._told_to_go.update({(bridge, hub): left[hub]._replace(may_go=False) for hub in going})
                        gone = frozenset(hub for hub, was in asked.items() if hub not in left and (was.by_round or hub in shown))
                        return Settled(gone, frozenset(left))
                    shown.update(going)
                await asyncio.sleep(self.verbs.confirm_poll)

    async def _waiting_again(self, change: Change, drop: BridgeDrop, send: Callable[[], Awaitable[Outcome]]) -> Outcome:
        """Send the Undo of what was done with a bridge while it was out, so that it waits for ``drop`` again: of a move, to
        another hub (#342) or back into its own (#345), or of a Disconnect or Remove. Raises VerbError, before anything is sent, when
        that can't be saved.

        The drop is saved first, so a stop at any moment leaves the bridge where it is or with a drop that brings it back.
        No round runs from then until it is sent and the choices made with the move (``ForWatch.ends``) are forgotten: one
        that found this hub linked out would save a drop for it in place of this one, one that found the bridge kept in by
        such a choice would dial it back, and one that found it still in its own hub would take the drop as over. A round
        after that knows a link that was told to go and still shows (``_going``), also after a restart, as that is saved with
        the drop (#351). After a stop before it was sent, and with that time over, a round finds the bridge in one hub and a
        drop for another, as when someone linked it by hand, or for that one: it leaves the bridge there, and forgets the drop
        once it could go back.

        The Undo of a Disconnect or Remove may have links to make, and their dials can take long. So rounds run meanwhile, and
        ``_moving_in`` alone keeps them from returning the bridge.
        """
        name = self.verbs.name
        async with nullcontext() if change.connects else self._lock:
            joins = map(self.verbs.bridge_join, change.dropped)
            told = {join: self.clock() for join in joins if join and join[0] == drop.node}
            earlier = self.saved_drop(drop.node)  # a round may have just taken it out of the hub it was moved to
            try:
                self.store.bridge_dropped(drop, told)
            except sqlite3.Error as exc:
                raise VerbError(f"it couldn't be saved that {name(drop.node)} is to go back to {name(drop.hub)}, so nothing "
                                f"was sent: {exc}") from exc
            outcome = await send()
            if outcome.ok:
                self._forget(change.for_watch.ends)
            elif not outcome.unsure:  # with its answer lost it may have left, so the drop stands
                try:
                    if earlier is not None:
                        self.store.bridge_dropped(earlier)
                    else:
                        self.store.bridge_back(drop.node, drop.hub)
                except sqlite3.Error:
                    log.exception("bridges: could not forget again that %s was to go back to %s", drop.node, drop.hub)
        return outcome

    async def comes_later(self, drop: BridgeDrop | None, keeps: Collection[BridgeKeep]) -> None:
        """A bridge isn't dialed into a hub now, but is to be brought there by a round once nothing keeps it out: ``drop``
        is saved for that, or None when it is already, with the choices ``keeps`` that a round then finds it kept in for.
        Raises VerbError when those can't be saved."""
        with self._keeping(keeps):
            if drop is not None:
                async with self._lock:
                    self.store.bridge_dropped(drop)
                await self._round()  # the pages are told at once

    async def leaves_for_good(self, bridge: str, hub: str, take_out: Callable[[], Awaitable[bool]]) -> bool:
        """The bridge's scheduled link into ``hub`` ends (#320): ``take_out`` sees to it that the bridge is out of there and
        says whether it is, which is returned. A bridge's drop for that hub is forgotten first, so that no round brings it
        back meanwhile, and again once it has left: a round may have dropped it at the same time. Any other node has none.
        """
        if bridge not in self.verbs.bridges:
            return await take_out()
        await self._not_back(bridge, hub)
        left = await take_out()
        if left:
            await self._not_back(bridge, hub)
        return left

    async def _end_choices(self, change: Change) -> None:
        """End the choices to keep a bridge in that a change left without a link that reaches their bridge (#317)."""
        moved, ends = self._bridges_of(change), change.for_watch.ends
        try:
            await self._end([*ends, *(keep for keep in self.keeps() if keep.node in moved and keep not in change.keeps)])
            if ends:  # a link an Undo took back isn't being dialed any more either
                await self.not_dialed([(link.a, link.b) for link in change.dropped])
        except Exception:  # the links have changed by then, so the outcome stands, as after ``_moved``
            log.exception("bridges: could not end what a bridge was kept in for after: %s", change.message)

    def _bridges_of(self, change: Change) -> set[str]:
        """The bridges a change moves, disconnects, or takes out of a hub."""
        joins = map(self.verbs.bridge_join, [*change.made, *change.dropped])
        return {join[0] for join in joins if join} | ({change.node} & self.verbs.bridges)

    def _kept_before(self, change: Change) -> list[BridgeKeep]:
        """The choices there are now that ``change`` may end, or whose link its Undo dials again: those for a link it
        drops, those of a bridge it moves or takes out, and all of them when it drops a link between two hubs, through
        which an outside link may reach a bridge."""
        dropped = {frozenset((link.a, link.b)) for link in change.dropped}
        moved = self._bridges_of(change)
        joins = any(map(self.verbs.joins_hubs, change.dropped))
        return [keep for keep in self.keeps() if joins or keep.node in moved or frozenset((keep.source, keep.remote)) in dropped]

    @contextmanager
    def _keeping(self, keeps: Collection[BridgeKeep]) -> Iterator[None]:
        """Save these choices, before their links are dialed; none of them ends while those are being made. Raises
        VerbError, before anything is sent, when they can't be saved."""
        try:
            self.store.keep_bridges(keeps)
        except sqlite3.Error as exc:
            raise VerbError(f"it couldn't be saved which bridge to keep in, so nothing was sent: {exc}") from exc
        for keep in keeps:
            self._gone.pop(keep, None)
            self._ending.pop(keep, None)
        self._asked.update(keeps)
        try:
            yield
        finally:
            self._asked.difference_update(keeps)

    @contextmanager
    def planning(self, change: Change) -> Iterator[None]:
        """While ``Verbs.carry_out`` makes the plan it will send, no round returns a bridge that is to be dialed into a hub to
        another one (#343), nor one that is to be disconnected to any (#347). What kept the bridge out can end once that plan
        has read its links: a round would bring it home, and the plan wouldn't know of a link there to drop.

        Nor does one finish an earlier move of a bridge that the change moves or takes out of a hub (``_no_finish``, #344).

        ``change`` is the plan from before, so this is on from the first read. ``make`` goes on with it (``_moving_in``), and
        nothing may be awaited in between. A round that had sent the return already is ``coming_home``'s to tell.
        """
        planned = dict(filter(None, map(self.verbs.bridge_join, change.made)))
        if change.for_watch.stays_out:
            planned[change.for_watch.stays_out.bridge] = ""
        self._planned.update(planned)
        try:
            with self._no_finish(self._bridges_of(change)):
                yield
        finally:
            for bridge in planned:
                del self._planned[bridge]

    @contextmanager
    def _moving_in(self, bridges: Collection[str]) -> Iterator[None]:
        """While a change dials these bridges into a hub and ``_moved`` notes it, no round returns one of them: what kept it
        out can end just then, and it would be in two hubs. Nor while a Disconnect waits for a round that is still running."""
        self._moving.update(bridges)
        try:
            yield
        finally:
            self._moving.difference_update(bridges)

    async def _end(self, keeps: Iterable[BridgeKeep]) -> None:
        """These choices end as soon as a read shows that their link doesn't reach the bridge, without the ``HOLD``: the
        link wasn't made, or someone took it or the bridge away. Not before, or a link that is still going would have
        the bridge dropped, and so brought back later."""
        until = self.clock() + HOLD
        if ending := dict.fromkeys(keeps, until):
            self._ending.update(ending)
            await self._round()

    def _forget(self, keeps: Collection[BridgeKeep]) -> None:
        """Forget these choices now, for a bridge that is to be out of the hub they keep it in: while its drop is saved,
        ``_end`` would take the link to reach it still, and the next round would dial it back in (#318)."""
        try:
            self.store.forget_keeps(keeps)
        except sqlite3.Error:
            log.exception("bridges: could not forget what a bridge was to be kept in for")

    def saved_drop(self, bridge: str) -> BridgeDrop | None:
        """The bridge's saved drop, while it is out of its hub; None when it isn't."""
        return next(iter(self.store.bridge_drops(node=bridge)), None)

    def coming_home(self, bridge: str) -> BridgeDrop | None:
        """The bridge's saved drop when a round sent its return less than ``RETRY`` seconds ago and no round has seen it back:
        its link may be there without showing yet (#343), also while that is still being sent. None when it isn't
        coming, or that return was refused."""
        drop = self.saved_drop(bridge)
        if drop is None or (bridge, drop.hub) in self._not_returned:
            return None
        return drop if self._just_sent(bridge, drop.hub, RETURN, self.clock()) else None

    async def _moved(self, joins: Iterable[tuple[str, str]], again: BridgeDrop | None = None) -> None:
        """Each bridge in ``joins``, as (bridge, hub), dialed that hub (#277), so it is never brought back to another: a
        drop saved for one is forgotten. ``again`` is one that an Undo has saved again, for a hub it is to go back to as it
        would have."""
        async with self._lock:
            for bridge, hub in joins:
                for drop in self.store.bridge_drops(node=bridge):
                    if drop.hub != hub and (again is None or drop.hub != again.hub):
                        self.store.bridge_back(bridge, drop.hub)
                # It was dialed since, so it isn't still leaving: a drop saved for this hub goes as the round sees it in.
                self._sent.pop((bridge, hub), None)
                self._told_to_go.pop((bridge, hub), None)
        await self._round()  # the pages are told at once

    async def _not_back(self, bridge: str, hub: str) -> None:
        """The bridge isn't brought back to this hub any more: its scheduled link into it ends (#320)."""
        async with self._lock:
            self.store.bridge_back(bridge, hub)

    async def _staying_out(self, change: Change, out: StaysOut, send: Callable[[], Awaitable[Outcome]]) -> Outcome:
        """Send a bridge's Disconnect (#316) or Remove (#355), its saved drop for there forgotten first, so it isn't brought
        back.

        No round runs meanwhile: one that had read the bridge in its hub could save a drop again after that, and one that
        found the drop still there could dial it back. Raises VerbError, before anything is sent, when it can't be forgotten.

        A Remove that was refused or never sent has changed nothing, so the drop is put back. With its answer lost it stays
        forgotten: the bridge may have left. What the Undo saves again is noted here (``Change.out_of``), as a round may have
        saved or forgotten one since the change was planned.
        """
        async with self._lock:
            drops = self.store.bridge_drops(node=out.bridge, hub=out.hub)
            told = {join: at for join, at in self.store.told_to_go().items() if join[0] == out.bridge}
            was_told = self._told_to_go.get((out.bridge, out.hub))
            try:
                for drop in drops:
                    self.store.bridge_back(out.bridge, drop.hub)
            except sqlite3.Error as exc:
                raise VerbError(f"it couldn't be saved that {self.verbs.name(out.bridge)} is to stay out, so nothing was sent: "
                                f"{exc}") from exc
            if out.hub or drops:  # a Disconnect that finds none any more keeps the one it was planned with
                change.out_of = drops[0] if drops else None
            outcome = await send()
            if out.hub and drops and not outcome.ok and not outcome.unsure:
                if was_told is not None and was_told.may_go:  # what a round sent may show yet (#353)
                    self._told_to_go[(out.bridge, out.hub)] = was_told
                try:
                    self.store.bridge_dropped(drops[0], told)
                except sqlite3.Error:
                    log.exception("bridges: could not save again that %s is to go back to %s", out.bridge, out.hub)
        await self._round()  # the pages are told at once
        return outcome

    async def not_dialed(self, dials: Iterable[tuple[str, str]]) -> None:
        """These links weren't made after all: a bridge kept out for them alone goes back now."""
        if [self._dialing.pop(dial) for dial in dials if dial in self._dialing]:
            await self._round()

    async def cutting(self, hub: str, target: str) -> None:
        """Before the dashboard drops every link of ``hub`` to dial ``target`` (Advanced controls' Disconnect first, an
        ``ilink 6`` that would cut the hub's bridge too, with no drop saved, so for good): a bridge in the hub leaves
        first from its own side, its drop saved with no outside node, so it comes back once nothing keeps it out, as
        after any drop. A link to ``target`` that would take it out holds it, as ``dialing`` does."""
        if hub not in self.verbs.hubs:
            return
        await self.dialing([(hub, target)])
        async with self._lock:
            now = self.clock()
            for bridge in (node for node in self.verbs.roles if node in self.verbs.bridges):
                own, hubs = await self._links(bridge) or {}, await self._links(hub) or {}
                conn = own[hub] if hub in own else turned(hubs[bridge]) if bridge in hubs else None
                if conn is None or self.store.bridge_drops(node=bridge, hub=hub):
                    continue
                await self._leave(bridge, hub, conn, Outside(hub, ""), now, None,
                                  why=f"before {self.verbs.name(hub)} drops all its links")

    async def not_cut(self, hub: str, target: str) -> None:
        """``hub``'s links stayed as they were and ``target`` wasn't dialed: a bridge that left for that is back now."""
        self._dialing.pop((hub, target), None)
        await self._round()

    async def _round(self) -> None:
        try:
            await self.tick(self.clock())
        except Exception:  # never a reason to hold up the link
            log.exception("bridges: could not look at the links")

    async def _read(self, nodes: list[str], now: float) -> tuple[dict[str, dict], dict[str, frozenset[str]]]:
        """These nodes' links now, those that could be read, with the links being dialed (``_as_dialed``), and each
        hub's joined hubs. Called holding ``_lock``, as ``_dialing`` changes."""
        read = await asyncio.gather(*map(self._links, nodes))
        links = {node: found for node, found in zip(nodes, read, strict=True) if found is not None}
        self._as_dialed(links, now)
        return links, joined_hubs(self.verbs.hubs, links)

    def _as_dialed(self, links: dict[str, dict], now: float) -> None:
        """Add the links being dialed to ``links`` as connecting; forget those that show, or have run out of time."""
        for (hub, other), until in list(self._dialing.items()):
            if other in links.get(hub, {}) or hub in links.get(other, {}) or now >= until:
                del self._dialing[(hub, other)]
            elif hub in links:  # a hub that can't be read holds every return anyway
                links.update(_dialed(links, hub, other))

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

    def _covered(self, bridge: str, hub: str, link: Outside) -> bool:
        """Whether someone chose to keep the bridge in ``hub`` while this outside link, which reaches it, is up: for that
        link, or for the window of the bridge's own scheduled link there (#321)."""
        return BridgeKeep(bridge, *link) in self.store.bridge_keeps() or hub in self.store.window_hubs(bridge)

    def _against(self, bridge: str, hub: str, groups: Mapping[str, frozenset[str]], links: Mapping[str, dict]) -> list[Outside]:
        """The outside links that take the bridge out of the hub: all that reach it (``_outside``) but those it is kept
        in for."""
        return [link for link in self._outside(hub, groups, links) if not self._covered(bridge, hub, link)]

    async def _forget_stale(self, dials: Iterable[tuple[str, str]]) -> None:
        """Forget each choice for an outside link that these new links bring to its bridge, unless it was made for them:
        it is from an earlier link, and nobody was asked about this one."""
        keeps = [keep for keep in self.store.bridge_keeps() if keep not in self._asked]
        runs = [one for one in self.store.run_links() if not one.starting]  # one that is starting dials it itself
        if not keeps and not runs:
            return
        async with self._lock:
            links, groups = await self._read([*self.verbs.hubs, *self.verbs.bridges], self.clock())
        dialed = links
        for hub, other in dials:
            dialed = _dialed(dialed, hub, other)
        after = joined_hubs(self.verbs.hubs, dialed)
        self.store.forget_keeps([keep for keep in keeps if self._reaches(keep, dialed, after)
                                 and self._reaches(keep, links, groups) is False])
        self.store.end_run_links([one for one in runs if self._brought(one, dialed) and self._brought(one, links) is False])

    def _brought(self, one: RunLink, links: Mapping[str, dict]) -> bool | None:
        """Whether the outside link is there, and the run's own link that brings it, connecting included; None when a node
        that isn't answering keeps that from being told."""
        if one.source not in links or one.node not in links:
            return None
        return (Outside(one.source, one.remote) in self._outside(one.source, {}, links)
                and (one.target in links[one.node] or one.node in links.get(one.target, {})))

    def _reaches(self, keep: BridgeKeep, links: Mapping[str, dict], groups: Mapping[str, frozenset[str]]) -> bool | None:
        """Whether the choice's outside link is there, connecting included, and reaches the hub its bridge is in, or is
        to go back to; None when a node that isn't answering keeps that from being told."""
        if keep.source not in links:
            return None
        if Outside(keep.source, keep.remote) not in self._outside(keep.source, {}, links):
            return False
        hubs = {*self._in_hubs(keep.node, links), *(drop.hub for drop in self.store.bridge_drops(node=keep.node))}
        if any(keep.source in groups.get(hub, {hub}) for hub in hubs):
            return True
        silent = [node for node in (self.verbs.hubs if hubs else [keep.node]) if node not in links]
        return None if silent else False

    def _end_keeps(self, links: Mapping[str, dict], groups: Mapping[str, frozenset[str]], now: float) -> None:
        """Forget the choices whose link has not reached their bridge for ``HOLD`` seconds, or that end at once, and what
        runs keep bridges in for once it is gone that long."""
        for one in self.store.run_links():
            if self._brought(one, links) is not False:
                self._gone.pop(one, None)
            elif now - self._gone.setdefault(one, now) >= HOLD:
                self.store.end_run_links([one])
                self._gone.pop(one, None)
        for keep in self.store.bridge_keeps():
            if keep in self._asked or self._reaches(keep, links, groups) is not False:
                self._gone.pop(keep, None)
            elif now - self._gone.setdefault(keep, now) >= HOLD or now < self._ending.get(keep, now):
                self.store.forget_keeps([keep])
                self._gone.pop(keep, None)
                self._ending.pop(keep, None)

    async def _watch(self, bridge: str, links: Mapping[str, dict], groups: Mapping[str, frozenset[str]], now: float) -> None:
        own = links.get(bridge, {})
        in_hubs = self._in_hubs(bridge, links)
        drops = {drop.hub: drop for drop in self.store.bridge_drops(node=bridge)}
        for hub in self.verbs.hubs:
            shown = RETURN if is_established(in_hubs.get(hub)) else LEAVE if hub not in in_hubs else None
            if shown and self._sent.get((bridge, hub), ("", 0.0))[0] == shown:
                del self._sent[(bridge, hub)]
        self._look_for_late(bridge, links, now)
        self._see_gone(bridge, links)
        late = [one for one in self._late_shown(bridge, links) if self._late_goes(one, links, now)]
        late_hubs = {one.hub for one in late}  # not to go back to, and not linked by someone (#350)
        for hub, conn in in_hubs.items():
            if causes := self._against(bridge, hub, groups, links):
                # Nor is one to come back that was just disconnected or removed, and whose link still shows (#355).
                for_good = self._going(bridge, hub, now) and self._told_to_go[(bridge, hub)].for_good and hub not in drops
                await self._leave(bridge, hub, conn, causes[0], now, drops.get(hub),
                                  comes_back=hub not in late_hubs and not for_good)
            elif hub in drops and is_established(conn) and not self._leaving(bridge, hub, now) \
                    and not self._going(bridge, hub, now):  # nor is it back when an Undo has just taken it out (#345)
                self.store.bridge_back(bridge, hub)
        for move in self.store.bridge_moves(node=bridge):
            if await self._finish(move, links, groups, now):
                drops.pop(move.hub, None)
        for one in late:
            await self._drop_late(one, links, now)
        for hub, drop in drops.items():
            # Its return still connecting is sent again (``_return`` waits RETRY seconds); one that is up is back.
            coming = hub in in_hubs
            if is_established(in_hubs.get(hub)) or any(member not in links for member in groups.get(hub, {hub})) \
                    or bridge not in links:
                continue
            if causes := self._against(bridge, hub, groups, links):
                if not coming and Outside(drop.source, drop.remote) not in causes:  # still out, for another link now
                    self.store.bridge_dropped(replace(drop, source=causes[0].source, remote=causes[0].remote))
            elif bridge in self._moving or self._planned.get(bridge, hub) != hub:
                pass  # that drop is for the change to forget, or stands when the bridge isn't moved after all (#318)
            elif elsewhere := [other for other in own if other != hub and other not in late_hubs]:
                # Someone linked it there, so it stays; unless a change has just dropped that link and it still shows (#345).
                if not all(self._going(bridge, other, now) for other in elsewhere):
                    self.store.bridge_back(bridge, hub)
            else:
                await self._return(drop, now, self._outside(hub, groups, links))

    def _look_for_late(self, bridge: str, links: Mapping[str, dict], now: float) -> None:
        """Note which canceled links of the bridge show (#350), and forget those that are over: seen and gone, not there in
        time, dialed from the other end, so by someone since, or up and all that the bridge has."""
        if bridge not in links or self._changing[bridge]:
            return
        in_hubs = self._in_hubs(bridge, links)
        for one in self.store.late_links(node=bridge):
            conn = in_hubs.get(one.hub)
            if conn is None:
                over = now >= one.until and (one.hub in links or not one.hub_dialed)  # that hub may be redialing unseen
            else:
                over = not self._is_ours(one, conn) or (is_established(conn) and not self._late_goes(one, links, now))
            if over:
                self.store.forget_late([(bridge, one.hub)])
            elif conn is not None and one.until:
                self.store.save_late([replace(one, until=0.0)])

    @staticmethod
    def _is_ours(one: LateLink, conn: Mapping[str, Any]) -> bool:
        """Whether a link as the bridge has it was dialed by the end that a canceled dial was sent to."""
        return not conn.get("direction") or _outgoing(conn) != one.hub_dialed

    def _late_shown(self, bridge: str, links: Mapping[str, dict]) -> list[LateLink]:
        """The bridge's canceled links that are there after all."""
        in_hubs = self._in_hubs(bridge, links)
        return [one for one in self.store.late_links(node=bridge)
                if one.hub in in_hubs and self._is_ours(one, in_hubs[one.hub])]

    def _late_goes(self, one: LateLink, links: Mapping[str, dict], now: float) -> bool:
        """Whether a canceled link can go without leaving the bridge in no hub (#350): it is up in another, which nothing has
        told it to leave, or has a saved drop that brings it back to one. Or that is what was asked for since."""
        late = {other.hub for other in self.store.late_links(node=one.node)} | {one.hub}
        if one.stays_out or any(drop.hub not in late for drop in self.store.bridge_drops(node=one.node)):
            return True
        return any(is_established(conn) and hub not in late
                   and not self._going(one.node, hub, now) and not self._leaving(one.node, hub, now)
                   for hub, conn in self._in_hubs(one.node, links).items())

    async def _drop_late(self, one: LateLink, links: Mapping[str, dict], now: float) -> None:
        """Drop a canceled link that is there after all, unless it was told to go less than ``RETRY`` seconds ago, or what
        kept the bridge in a hub has just changed."""
        told = self._told_to_go.get((one.node, one.hub))
        if (self._changing[one.node] or (one.hub_dialed and one.hub not in links) or (told and now - told.at < RETRY)
                or self._leaving(one.node, one.hub, now) or not self._late_goes(one, links, now)):
            return
        self._told_to_go[(one.node, one.hub)] = ToldToGo(now, by_round=True)
        await self._send(FINISH, one, drop_link(*((one.hub, one.node) if one.hub_dialed else (one.node, one.hub))),
                         f"its move to {self.verbs.name(one.hub)} was canceled, but it was linked there all the same")

    async def _finish(self, move: BridgeMove, links: Mapping[str, dict], groups: Mapping[str, frozenset[str]], now: float) -> bool:
        """Finish a saved move whose old link is still there (#344), or forget it once it is over (``_is_over``). True when that
        forgot a drop saved for the old hub too, as the bridge is in the new one.

        The old link goes only when the bridge is sure to stay in the new hub: that link is up, and nothing has just told it
        to go, such as this round when that hub links out. Nor is the old one dropped twice when it is the old hub that does.
        """
        bridge, hub, target = move.node, move.hub, move.target
        if self._changing[bridge] or bridge not in links:
            return False  # a later round's, when it can be told
        stays = is_established(links[bridge].get(target))
        if self._is_over(move, links):
            self.store.forget_move(move)
            if hub in self._in_hubs(bridge, links) or not stays or not self.store.bridge_drops(node=bridge, hub=hub):
                return False
            self.store.bridge_back(bridge, hub)
            return True
        if not stays or any(node not in links for node in (hub, *groups.get(target, {target}))):
            return False
        told = self._told_to_go.get((bridge, hub))
        if any(self._leaving(bridge, end, now) for end in (target, hub)) or self._going(bridge, target, now) \
                or (told and now - told.at < RETRY):  # a refused one is sent again no sooner
            return False
        self._told_to_go[(bridge, hub)] = ToldToGo(now, by_round=True)
        # app_rpt may redial a permanent link that the other end dropped.
        ends = (hub, bridge) if move.hub_dialed else (bridge, hub)
        await self._send(FINISH, move, drop_link(*ends),
                         f"it was moved to {self.verbs.name(target)} but was still in {self.verbs.name(hub)} too")
        return False

    def _is_over(self, move: BridgeMove, links: Mapping[str, dict]) -> bool:
        """Whether either link of a saved move is gone, by what can be read, with the bridge itself among that.

        One that the bridge dialed is gone when the bridge doesn't show it, whether its hub answers or not. A hub that dialed
        may be redialing unseen, so it has to answer. A link that the other end dialed was made by someone since."""
        in_hubs = self._in_hubs(move.node, links)
        for hub, hub_dialed in ((move.hub, move.hub_dialed), (move.target, move.target_dialed)):
            if hub not in in_hubs:
                if hub in links or not hub_dialed:
                    return True
            elif (direction := in_hubs[hub].get("direction")) and (str(direction).upper() != OUTGOING) != hub_dialed:
                return True
        return False

    def _going(self, bridge: str, hub: str, now: float) -> bool:
        """Whether this link may go at any moment: a change, or a round that finishes one, told it to in the last ``RETRY``
        seconds, that wasn't refused, and it hasn't been seen gone. The one place that says so. After a restart also one
        that any round had told to go before it (``_leave``, #353), with nothing known of a refusal."""
        told = self._told_to_go.get((bridge, hub))
        return told is not None and told.may_go and now - told.at < RETRY

    def _see_gone(self, bridge: str, links: Mapping[str, dict]) -> None:
        """Forget which links of the bridge were told to go that are gone by these reads: only when it answers itself, as it
        may be the one that shows a link."""
        if bridge in links:
            in_hubs = self._in_hubs(bridge, links)
            gone = [(bridge, hub) for hub in self.verbs.hubs if hub not in in_hubs]
            for join in gone:
                self._told_to_go.pop(join, None)
            self._forget_saved(gone)

    def _forget_saved(self, joins: Iterable[tuple[str, str]]) -> None:
        """After a restart, these links aren't ones that were told to go: they went, or were dialed since."""
        try:
            self.store.forget_told(joins)
        except sqlite3.Error:  # never a reason not to bring the bridge back
            log.exception("bridges: could not forget which links were told to go")

    def _leaving(self, bridge: str, hub: str, now: float) -> bool:
        """Whether a drop was sent in the last ``RETRY`` seconds that hasn't shown yet (#229): the bridge still in its
        hub isn't back, since a dial refused at once can leave it so for a moment."""
        return self._just_sent(bridge, hub, LEAVE, now)

    def _just_sent(self, bridge: str, hub: str, which: str, now: float) -> bool:
        """Whether that drop or return was the last sent, in the last ``RETRY`` seconds, and hasn't shown yet."""
        last, at = self._sent.get((bridge, hub), ("", 0.0))
        return last == which and now - at < RETRY

    def _in_hubs(self, bridge: str, links: Mapping[str, dict]) -> dict[str, dict]:
        """The bridge's links to our hubs, as the bridge has them, or else as the hub does."""
        own = links.get(bridge, {})
        return {hub: own[hub] if hub in own else turned(links[hub][bridge]) for hub in self.verbs.hubs
                if hub in own or bridge in links.get(hub, {})}

    async def _tell(self, bridges: list[str], links: Mapping[str, dict], groups: Mapping[str, frozenset[str]],
                    now: float) -> None:
        """Work out why each bridge is out and which hubs should have theirs back, from this round's reads, and tell the
        pages what changed."""
        out = dict(self.out)
        for bridge in bridges:
            drop = self.saved_drop(bridge)
            if drop is not None and (bridge not in links or any(member not in links for member in groups.get(drop.hub, {drop.hub}))):
                continue  # whether it should be out can't be told: as it was
            # A drop sent before this round's reads still shows the bridge in: it is out once that shows. One this round
            # sent is out now (Fork fix, #242): the map's next poll can show it gone before the next
            # round, and the map has it in no hub until it is told; while the map still shows its link, it is drawn in.
            in_now = is_established(self._in_hubs(bridge, links).get(drop.hub)) if drop is not None else False
            if drop is None or (in_now and (bridge, drop.hub) not in self._left_now):
                for kept in (out, self._waiting, self._failed, self._late):
                    kept.pop(bridge, None)
                continue
            held = bool(self._against(bridge, drop.hub, groups, links))
            out[bridge] = limited_view.bridge_out(drop, held)
            if held or self._waiting.get(bridge, (drop.hub,))[0] != drop.hub:
                for kept in (self._waiting, self._failed, self._late):
                    kept.pop(bridge, None)
            if not held:
                self._waiting.setdefault(bridge, (drop.hub, now))
                # A return refused at once can't take, so its ⚠ needn't wait; once up, it says what is so until it goes.
                if bridge in self._late or now - self._waiting[bridge][1] >= BACK_WITHIN or self._failed.get(bridge):
                    self._late[bridge] = {"at": self._late.get(bridge, {}).get("at", now), "kind": KIND, "bridge": bridge,
                                          "hub": drop.hub, "reason": self._why_late(drop)}
        overdue: dict[str, dict[str, Any]] = {}
        for bridge in bridges:
            if bridge in self._late:
                late = self._late[bridge]
                overdue.setdefault(late["hub"], {key: value for key, value in late.items() if key != "hub"})
        kept = self._kept(bridges, out, links, groups)
        if (out, kept) != (self.out, self.kept):
            self.out, self.kept = out, kept
            if self.told_out is not None:
                await self.told_out()
        if overdue != self.overdue:
            self.overdue = overdue
            if self.told_overdue is not None:
                await self.told_overdue()

    def _kept(self, bridges: list[str], out: Mapping[str, Any], links: Mapping[str, dict],
              groups: Mapping[str, frozenset[str]]) -> dict[str, list[dict[str, str]]]:
        """What each bridge that is in is kept in for now, as every page is told it; as it was where that can't be told."""
        kept = {}
        for bridge in bridges:
            hubs = self._in_hubs(bridge, links)
            if any(node not in links for hub in hubs for node in groups[hub]) or not (hubs or bridge in links):
                if bridge in self.kept:
                    kept[bridge] = self.kept[bridge]
                continue
            reach = [(hub, link) for hub in hubs for link in self._outside(hub, groups, links)]
            if reach and bridge not in out and all(self._covered(bridge, hub, link) for hub, link in reach):
                kept[bridge] = limited_view.bridge_kept(dict.fromkeys(link for _hub, link in reach))
        return kept

    def _why_late(self, drop: BridgeDrop) -> str:
        why = f"{self.verbs.name(drop.node)} should be back in {self.verbs.name(drop.hub)} but isn't; {self._left(drop)}"
        return f"{why}. Dialing it back failed: {self._failed[drop.node]}" if self._failed.get(drop.node) else why

    def _due(self, bridge: str, hub: str, which: str, now: float) -> bool:
        """Whether a drop or return can be sent: the same wasn't sent in the last ``RETRY`` seconds without showing yet."""
        if self._just_sent(bridge, hub, which, now):
            return False
        self._sent[(bridge, hub)] = which, now
        return True

    async def _leave(self, bridge: str, hub: str, conn: dict, cause: Outside, now: float, earlier: BridgeDrop | None,
                     why: str = "", comes_back: bool = True) -> None:
        """Drop the bridge from the hub, with that saved first unless it isn't to come back there: also that the link was told
        to go, which ``_sent`` knows only until a restart (#353)."""
        if not self._due(bridge, hub, LEAVE, now):
            return
        if earlier is not None and not is_established(conn):
            # Back on its way in when the hub linked out again: a link still dialing says less of how it was.
            drop = replace(earlier, source=cause.source, remote=cause.remote, at=now)
        else:
            link = (await self.verbs.as_they_are(bridge, {hub: conn}))[0]
            drop = BridgeDrop(bridge, hub, link.mode, link.permanent, cause.source, cause.remote, now)
        if comes_back:
            self.store.bridge_dropped(drop, {(bridge, hub): now})
        why = why or f"while {self.verbs.name(cause.source)} is linked to {self.verbs.name(cause.remote)}"
        if not await self._send(LEAVE, drop, drop_link(bridge, hub), why):
            self._left_now.add((bridge, hub))

    async def _return(self, drop: BridgeDrop, now: float, kept_for: list[Outside]) -> None:
        if not self._due(drop.node, drop.hub, RETURN, now):
            return
        self._not_returned.discard((drop.node, drop.hub))  # until this one is answered it may take, whatever the last did
        # The join may have ended rather than the outside link, so this says only what is sure.
        why = f"it is kept in {self.verbs.while_linked(kept_for)}" if kept_for else f"{self.verbs.name(drop.hub)} no longer links out"
        why += f"; {self._left(drop)}"
        await self._send(RETURN, drop, make_link(drop.node, drop.hub, drop.mode, drop.permanent), why)
        if (join := (drop.node, drop.hub)) not in self._not_returned:  # the old link may show as connecting still
            self._forget_saved([join])

    def _left(self, drop: BridgeDrop) -> str:
        """Why the bridge left, from its saved drop: one with no outside node left before Disconnect first (``cutting``)."""
        if not drop.remote:
            return f"it left before {self.verbs.name(drop.hub)} dropped all its links"
        return f"it left while {self.verbs.name(drop.source)} was linked to {self.verbs.name(drop.remote)}"

    async def _send(self, action: str, drop: BridgeDrop | BridgeMove | LateLink, command: LinkCommand, why: str) -> str:
        """Send one command to the node it is for, and log it; what it failed with, "" when it was taken."""
        result = await self.verbs.send(command, command.local)
        error = result.why
        if error:
            log.warning("bridges: %s %s %s failed: %s", action, drop.node, drop.hub, error)
        may_show = result.taken or result.kind is Kind.NO_ANSWER
        if action == FINISH and not may_show:
            self._told_to_go[(drop.node, drop.hub)] = self._told_to_go[(drop.node, drop.hub)]._replace(may_go=False)
        if action == RETURN:  # what the hub's ⚠ says, should the bridge not come back
            self._failed[drop.node] = error
            (self._not_returned.discard if may_show else self._not_returned.add)((drop.node, drop.hub))
        self.record(BY, action, node=drop.node, target=drop.hub, detail=f"{why}: {error}" if error else why,
                    result=FAILED if error else DONE)
        return error
