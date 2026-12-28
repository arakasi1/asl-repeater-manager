"""Manager verbs (fork feature): Link to, Add, Remove, Disconnect and Undo on a hub network.

Each verb is planned into a ``Change``: the links to make and the links to
drop, with the node whose AMI login sends each command. Carrying a change out
makes every new link permanently (ilink 13), waits until it is established,
and only then drops the old links (ilink 11), so a repeater is never left
alone mid-move (ADR 0002).

The page has one Link to for every node. On a repeater or a partner hub the
code calls it a move (``Verbs.move``, and ``move`` in the routes and the
schedule). It replaces every link the node dialed out (``Verbs.dialed_out``):
its hub link and any outside node it dialed. A link an outside node dialed into
it is never touched, nor one whose direction isn't known. A node sits in at most
one of our hubs, so its hub links are replaced whichever end dialed them (ADR 0006).

``Verbs.link`` has a hub dial an outside node or another of our hubs, and
replaces every link the hub dialed out by the same rule. Both always ask first,
naming any link they replace (``_ask_to_link``); the schedule has nobody to ask
and passes the question by. A link that would close a loop between our hubs is
refused (``refuse_loop``): the check counts the links that will be left, so one
that replaces part of the loop is made, though all of them are up for the moment
before the old one is dropped. Undo makes the same check.

Add is Link to from the other side: one of our repeaters or hubs joins the hub
it is pressed on. Between two club hubs the one picked dials, by ``Verbs.link``,
so no Add gives a hub a second dialed-out link. A bridge moves by Add alone
(#277), also when it is asked on the bridge's own card (#316), or by a scheduled
link of its own (``take``, #320): its own node
dials the hub, and the end that dialed its link to the one it was in drops that.
Into a hub that links out, or is joined to one that does, the question warns where
it will be heard, and a Yes keeps it in for those links (ADR 0007, #318). A
scheduled link has nobody to ask, so it waits (``KeptOut``).
Disconnect takes a bridge too, and forgets a saved drop, so it stays out.

Each dropped link is kept as it was: its mode, and whether it was permanent
(``read_permanence``). Undo puts every one back that way. app_rpt 3.10.9 and
older don't say whether a link is permanent, so there it comes back permanent.

Which node sends a link command depends on the repeater's ``control`` mode:
``direct`` sends it to the repeater's own login, ``hub`` has the hub dial or
drop the repeater. A link with no repeater on it is sent from the hub the verb
acts on: the hub being linked, the hub a link is removed from, or the partner
hub being moved or added. With ``hub`` nothing can reach an outside node the
repeater dialed, so a move replaces its hub links only.

A partner hub (a hub with an ``operator`` tag, ADR 0004) moves like a
repeater: it joins a club hub, leaves it, or visits an outside node. Link to and
Add send its links from its own login. Remove sends the drop from the hub it
names (the card the ✕ is on), so removing it from the club hub goes through
the club hub's login, and Undo dials the join again from there. Both hubs are
on the dashboard host's AMI, so either login can send. Its own repeater stays
in it wherever it goes, so a move leaves that link. Link to on its own card is
``link``, which plans the same links; another hub can link to it only while it
sits in no hub.

Planning reads every node fresh rather than trusting the last poll: nothing
is polled while no page is open. What is read can change while a plan is made,
so ``carry_out`` plans once more when it keeps every other change off the
nodes, and sends that one. A repeater's or partner hub's links are read from our
hubs too: while a link is redialed, only the end that dialed it shows it.

A successful change can be undone by the same user for a short while, and so can
the part that was done of one whose new link came up but whose drops didn't all
work. Undo is planned afresh too, and refused when a node the change moved has
been moved again since.

Where a hub's Link to would take a bridge out of its hub, the change says which
(``takes_out``), and the person may have those kept in for that outside link
(``keeps``, #317): the bridge watcher saves that before the link is dialed. Undo
puts back the choices a change ended and ends those it made.

Scheduled links (scheduled_links_runner.py) start with the same move or link
(``take``), and end with changes of their own (``plan``). ``carry_out`` with
``undo=False`` leaves their owner's Undo alone, and with ``wait`` it waits its
turn, as nobody is there to press the button again.
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
from collections import deque
from collections.abc import Awaitable, Callable, Collection, Iterable, Iterator, Mapping, Set
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, NamedTuple

from .ami import AmiError, AmiNotSent
from .auth import User
from .commands import NODE_RE, check_command, ilink
from .config import NodeInfo
from .link_class import OUTGOING
from .network import is_established

if TYPE_CHECKING:  # scheduled_links imports this module
    from .bridge_watch import Outside
    from .scheduled_links import BridgeDrop, BridgeKeep

log = logging.getLogger("asl_rm")

# The page offers Undo for UNDO_SECONDS; the server keeps it a little longer for slow replies.
UNDO_SECONDS = 10.0
UNDO_KEEP = UNDO_SECONDS + 5.0
CONFIRM_SECONDS = 12.0
CONFIRM_POLL = 0.5
# How long a link has to be missing from every read before it has left: one read can come at a bad moment.
LEFT_SECONDS = 3.0
# How long a hub that went silent is still known not to have had a node, from its last good read.
TRUSTED_SECONDS = 600.0
# How long a scheduled change waits for another one to the same nodes: several repeaters moving into one hub take turns.
BUSY_SECONDS = 120.0
# What every change that joins two of our hubs holds beside its nodes. Two of them can close a loop without sharing a node.
HUB_LINKS = "hub links"
# app_rpt's ilink codes; the permanent form is 10 more.
MODE_CODES = {"Transceive": 3, "Monitor": 2, "Local Monitor": 8}
PERMANENT = 10
# Where ``rpt lstats`` puts its RECONNECTS column in the app_rpt versions that mark permanent links: the change
# that added "(permanent)" also widened PEER from 20 to 39 characters. Earlier versions put it at 30.
MARKS_PERMANENT_AT = 49


class VerbError(ValueError):
    """The verb can't be done as asked; nothing was sent."""


class Unread(VerbError):
    """A node's links couldn't be read just now, so it can't be told what to do; nothing was sent."""


class KeptOut(VerbError):
    """A bridge can't join a hub yet (ADR 0007): the hub links out, or that just ended and the bridge is on its way back
    there. It can once that is over, so a scheduled link waits for it (#320)."""


class VerbBusy(VerbError):
    """Another change to one of the nodes is still running; nothing was sent."""


@dataclass(frozen=True)
class Link:
    """A link between two nodes, to make or as it was when dropped.

    ``permanent`` is None when app_rpt didn't say; making the link then makes it
    permanent, so that it's redialed after an outage. ``up`` is False for one
    that was still connecting: making it again doesn't wait for it.
    """

    a: str
    b: str
    mode: str = "Transceive"
    permanent: bool | None = None
    up: bool = True


@dataclass(frozen=True)
class Step:
    """One link command: ``local`` is the node whose AMI login sends it.

    ``wait`` is whether a connect has to be established before going on.
    """

    local: str
    remote: str
    code: int
    wait: bool = True

    @property
    def command(self) -> str:
        """The ``rpt cmd`` line sent through ``local``'s AMI login."""
        return ilink(self.local, self.code, self.remote)


class TakenOut(NamedTuple):
    """A bridge that a hub's new link would take out of ``hub`` (``BridgeWatch.would_take_out``), and the choices that
    keep it in: one for each outside link it would then be heard on."""

    bridge: str
    hub: str
    keeps: tuple[BridgeKeep, ...]

    @property
    def controls(self) -> set[str]:
        """What someone has to be allowed to control to keep it in: the bridge, its hub and each hub that links out."""
        return {self.bridge, self.hub, *(keep.source for keep in self.keeps)}


@dataclass
class Change:
    """What a verb will do. ``confirm`` is the question to ask first: always for Link to, Add,
    Remove and Disconnect, and for Undo when it would leave a repeater in no hub.

    ``made`` and ``dropped`` are the links it makes and drops, ``kept`` those it
    should have dropped but couldn't, and ``hubs_after`` the hubs each repeater
    or partner hub it touches will be in: what Undo checks and reverses. ``cleared`` is set when it leaves ``node`` with no
    dialed-out link but those made: Undo is then refused if it has dialed
    another since. An Undo is itself not ``undoable``.

    ``takes_out`` are the bridges its new link would take out of their hubs, ``keeps`` the choices to keep a bridge in
    that are saved before anything is sent, and ``ends`` those that end once it is done (#317). ``kept_before`` are the
    choices there were on what it changes, which its Undo saves again.
    """

    node: str
    target: str
    message: str
    connects: list[Step] = field(default_factory=list)
    drops: list[Step] = field(default_factory=list)
    confirm: str = ""
    touches: set[str] = field(default_factory=set)
    made: list[Link] = field(default_factory=list)
    dropped: list[Link] = field(default_factory=list)
    hubs_after: dict[str, set[str]] = field(default_factory=dict)
    kept: list[Link] = field(default_factory=list)
    cleared: bool = False
    undoable: bool = True
    # Fork feature (move a bridge, #277): ``out_of`` is the saved drop (bridge_watch.py) of a bridge
    # moved while out of its hub, which the move forgets; its Undo carries it too. ``saves_again`` is set on that Undo
    # alone: the drop to save once it is done, so the bridge waits to go back there as it did.
    out_of: BridgeDrop | None = None
    saves_again: BridgeDrop | None = None
    # A bridge's Disconnect (#316): its saved drop is forgotten before anything is sent, so the watcher doesn't bring
    # it back. ``out_of`` has that drop, for Undo.
    stays_out: bool = False
    takes_out: list[TakenOut] = field(default_factory=list)
    keeps: list[BridgeKeep] = field(default_factory=list)
    ends: list[BridgeKeep] = field(default_factory=list)
    kept_before: list[BridgeKeep] = field(default_factory=list)


@dataclass
class Outcome:
    """How carrying out a change went: the commands sent, and the error when it stopped short.

    ``connected`` is set once every new link is up, so also when a drop after that failed. ``change`` is what was
    done, as far as it was, and ``undo`` whether the user can undo that. ``unheard`` is set when a new link failed
    only because a node couldn't be asked, not because it refused or the link didn't come up.
    """

    ok: bool
    message: str
    commands: list[str]
    error: str = ""
    connected: bool = False
    change: Change | None = None
    undo: bool = False
    unheard: bool = False


class Reply(NamedTuple):
    """Asterisk's ``error`` for a command, "" when it was accepted, and whether the command ``reached`` it: None when
    the answer was lost, so it may have."""

    error: str = ""
    reached: bool | None = True


def listed(names: Iterable[str]) -> str:
    """Names in a sentence: "Hub", "Hub and 1981", "Hub, 1981 and 1982"."""
    *most, last = names
    return f"{', '.join(most)} and {last}" if most else last


def _number(value: Any, what: str) -> str:
    text = str(value or "").strip()
    if not NODE_RE.fullmatch(text):
        raise VerbError(f"{what} must be a node number")
    return text


def refused(user: User, nodes: Iterable[str]) -> str:
    """The first of ``nodes`` this user may not control, "" when they may make a change that acts on them all."""
    return next((node for node in sorted(nodes) if not user.can_command(node)), "")


def _conns(snapshot: dict | None) -> dict[str, dict]:
    if not snapshot or not snapshot.get("online"):
        return {}
    return {str(conn.get("node")): conn for conn in snapshot.get("conns") or []}


def read_permanence(reply: str) -> dict[str, bool]:
    """Whether each link in an ``rpt lstats`` reply is permanent, by the node at its far end.

    Empty when the reply doesn't tell: refused, or from an app_rpt that doesn't
    mark permanent links, where a link without the mark may still be permanent.
    """
    lines = [line.rstrip() for line in reply.splitlines()]
    header = next((line for line in lines if line.startswith("NODE ")), "")
    if header.find("RECONNECTS") < MARKS_PERMANENT_AT:
        return {}
    rows = (line for line in lines if line[:1].isdigit())
    return {line.split()[0]: line.endswith("(permanent)") for line in rows}


def _direction(conn: Mapping[str, Any]) -> str:
    """``OUT`` when the node dialed the link, ``IN`` when the far end did, else "" or whatever app_rpt said."""
    return str(conn.get("direction") or "").upper()


def find_loop(link: Link, links: Iterable[Link]) -> list[str]:
    """The nodes round the loop that ``link`` would close beside ``links``, from ``link.a`` on; empty when it closes none."""
    joined: dict[str, list[str]] = {}
    for other in links:
        joined.setdefault(other.a, []).append(other.b)
        joined.setdefault(other.b, []).append(other.a)
    paths = deque([[link.a, link.b]])
    seen = {link.b}
    while paths:
        path = paths.popleft()
        for node in joined.get(path[-1], []):
            if node == link.a:
                return path
            if node not in seen:
                seen.add(node)
                paths.append([*path, node])
    return []


class Verbs:
    """Plans and carries out the verbs for the nodes in ``roles`` (every monitored node, in config order).

    ``display`` has the labels of those that share theirs with another one (``shared_labels``).

    ``run(command, local)`` sends one command through ``local``'s AMI login and
    returns Asterisk's answer; ``read(node)`` polls one node's snapshot now.
    """

    def __init__(
        self,
        roles: Mapping[str, NodeInfo],
        run: Callable[[str, str], Awaitable[str]],
        read: Callable[[str], Awaitable[dict]],
        clock: Callable[[], float] = time.monotonic,
        display: Mapping[str, str] | None = None,
    ):
        self.roles = dict(roles)
        self.display = dict(display or {})
        self.hubs = [node for node, info in roles.items() if info.role == "hub"]
        self.repeaters = {node: info for node, info in roles.items() if info.role == "repeater"}
        self.partner_hubs = {node for node in self.hubs if roles[node].operator}
        # Fork feature (bridges, #223): a bridge dials into its hub itself, so nothing is ever linked to it.
        self.bridges = {node for node, info in roles.items() if info.role == "bridge"}
        # Fork feature (bridges, #229): the engine's BridgeWatch, told of each link before it is dialed; None without one.
        self.bridge_watch: Any = None
        self.run = run
        self.read = read
        self.clock = clock
        self.confirm_seconds = CONFIRM_SECONDS
        self.confirm_poll = CONFIRM_POLL
        self.left_seconds = LEFT_SECONDS
        self._undo: dict[str, tuple[float, Change]] = {}
        self._busy: set[str] = set()
        # When each node was last read, and what it was linked to then, up or not.
        self._noted: dict[str, tuple[float, frozenset[str]]] = {}

    # ---- names and checks ----

    def name(self, node: str) -> str:
        """What the page calls a node: its label, told apart from another node's, or its number when it has none."""
        return self.display.get(node) or self.label(node)

    def label(self, node: str) -> str:
        """A node's label as it is written, even when another one has the same, or its number when it has none."""
        info = self.roles.get(node)
        return info.label if info and info.label else node

    def _repeater(self, value: Any) -> str:
        node = _number(value, "the repeater")
        if node not in self.repeaters:
            raise VerbError(f"{node} is not one of the repeaters")
        return node

    def _moves(self, node: str) -> bool:
        """Whether ``move`` applies to the node: one of our repeaters or a partner hub."""
        return node in self.repeaters or node in self.partner_hubs

    def _movable(self, value: Any) -> str:
        node = _number(value, "the node to link")
        if not self._moves(node):
            raise VerbError(f"{node} is not one of the repeaters or partner hubs")
        return node

    def _hub(self, value: Any) -> str:
        node = _number(value, "the hub")
        if node not in self.hubs:
            raise VerbError(f"{node} is not one of the hubs")
        return node

    def _route(self, link: Link, code: int) -> Step:
        """The command for one link, sent where the repeater's control mode says."""
        repeater = link.a if link.a in self.repeaters else link.b if link.b in self.repeaters else None
        if repeater is None or link.a in self.bridges:  # a bridge has a login of its own, whatever its far end's mode
            return Step(link.a, link.b, code)
        other = link.b if repeater == link.a else link.a
        if self.repeaters[repeater].control == "direct":
            return Step(repeater, other, code)
        if other not in self.hubs:
            raise VerbError(
                f"{self.name(repeater)}'s links are made from the hubs (control = hub), "
                "so it can only join or leave a hub"
            )
        return Step(other, repeater, code)

    def _connect(self, link: Link) -> Step:
        code = MODE_CODES.get(link.mode, MODE_CODES["Transceive"])
        step = self._route(link, code if link.permanent is False else code + PERMANENT)
        return replace(step, wait=link.up)

    def _drop(self, link: Link) -> Step:
        return self._route(link, 11)

    def _change(self, node: str, target: str, message: str, add: list[Link], drop: list[Link],
                confirm: str = "", hubs_before: Mapping[str, list[str]] | None = None) -> Change:
        """Plan a change; ``hubs_before`` holds the hubs now of each repeater or partner hub it touches."""
        touches = {node, *(end for link in [*add, *drop] for end in (link.a, link.b) if end in self.roles)}
        before = {moved: hubs for moved, hubs in (hubs_before or {}).items() if moved in touches}
        return Change(node, target, message, [self._connect(link) for link in add], [self._drop(link) for link in drop],
                      confirm, touches, list(add), list(drop), self._hubs_after(before, add, drop))

    def _hubs_after(self, before: Mapping[str, list[str]], add: list[Link], drop: list[Link]) -> dict[str, set[str]]:
        """The hubs each repeater or partner hub in ``before`` will be in once these links are made and dropped."""
        def hubs(links: Iterable[Link], node: str) -> set[str]:
            return {end for link in links if node in (link.a, link.b) for end in (link.a, link.b)
                    if end in self.hubs and end != node}

        up = [link for link in add if link.up]
        return {node: (set(now) - hubs(drop, node)) | hubs(up, node) for node, now in before.items()}

    async def _read(self, node: str) -> dict:
        snapshot = await self.read(node)
        self.note(snapshot)
        return snapshot

    def note(self, snapshot: Mapping[str, Any] | None) -> None:
        """Remember what a node was linked to, from its snapshot: read here, or polled for the page."""
        if snapshot and snapshot.get("online"):
            self._noted[str(snapshot.get("node"))] = self.clock(), frozenset(_conns(dict(snapshot)))

    def had(self, hub: str, node: str) -> bool | None:
        """Whether a hub that is silent now had the node when it was last read; None when that is too long ago."""
        when, linked = self._noted.get(hub, (-math.inf, frozenset()))
        return node in linked if self.clock() - when <= TRUSTED_SECONDS else None

    async def _links(self, node: str) -> dict[str, dict]:
        """A node's links now. Those of a repeater, partner hub or bridge to our hubs are read from both ends."""
        if not (self._moves(node) or node in self.bridges):  # Fork feature (move a bridge, #277)
            return _conns(await self._read(node))
        own, (held, _silent) = await asyncio.gather(self._read(node), self._held_by_hubs(node))
        return self._both_ends(_conns(own), held)

    @staticmethod
    def _both_ends(own: dict[str, dict], held: dict[str, dict]) -> dict[str, dict]:
        """A node's links as it sees them (``own``) and as our hubs do (``held``).

        The end that dialed a link knows more: it shows the link while it redials it, and in what mode it dialed.
        """
        return own | {hub: conn for hub, conn in held.items() if hub not in own or _direction(conn) == "IN"}

    async def _held_by_hubs(self, node: str) -> tuple[dict[str, dict], set[str]]:
        """A repeater's, partner hub's or bridge's links to our hubs as the hubs see them, and the hubs that didn't answer."""
        found, silent = {}, set()
        hubs = [hub for hub in self.hubs if hub != node]
        # At the same time, so that one slow hub is waited for once.
        for hub, snapshot in zip(hubs, await asyncio.gather(*map(self._read, hubs)), strict=True):
            if not snapshot or not snapshot.get("online"):
                silent.add(hub)
            conn = _conns(snapshot).get(node)
            if conn is not None:
                found[hub] = self._turned(conn)
        return found, silent

    def _hubs_in(self, links: dict[str, dict]) -> list[str]:
        return [hub for hub in self.hubs if is_established(links.get(hub))]

    def dialed_out(self, node: str, links: Mapping[str, dict]) -> dict[str, dict]:
        """Which of a node's ``links`` (``_links``) it dialed out: what a move replaces, hubs first (ADR 0006).

        For a repeater or partner hub its links to our hubs count whichever end
        dialed them, since it sits in one hub; with ``control = hub`` they are
        all that count, since only the hubs can drop its links. A link to one of
        our repeaters never counts: the repeater is in that hub. Nor does an
        outside link whose direction isn't known: someone may have dialed in.
        """
        movable = self._moves(node) or node in self.bridges  # Fork feature (move a bridge, #277)
        hubs_only = node in self.repeaters and self.repeaters[node].control == "hub"
        found = {hub: links[hub] for hub in self.hubs if hub in links
                 and (movable or _direction(links[hub]) == OUTGOING)}
        if hubs_only:
            return found
        return found | {
            other: conn for other, conn in sorted(links.items())
            # Fork feature (bridges, #224): nor a bridge, even one this hub dialed. It belongs in the hub (ADR 0007).
            if other not in self.hubs and other not in self.repeaters and other not in self.bridges
            and NODE_RE.fullmatch(other) and _direction(conn) == OUTGOING
        }

    async def as_they_are(self, node: str, links: Mapping[str, dict]) -> list[Link]:
        """These links of ``node`` as they are now, so that a dropped one can be made again as it was."""
        told: dict[str, dict[str, bool]] = {}
        found = []
        for other, conn in links.items():
            # Only the end that dialed knows whether the link is permanent.
            dialer = {"OUT": node, "IN": other}.get(_direction(conn), "")
            if dialer in self.roles and dialer not in told:
                told[dialer] = await self._permanence(dialer)
            far = other if dialer == node else node
            found.append(Link(node, other, conn.get("mode") or "Transceive",
                              told.get(dialer, {}).get(far), is_established(conn)))
        return found

    async def _permanence(self, node: str) -> dict[str, bool]:
        """``read_permanence`` of a node now; a login that can't or may not ask tells nothing."""
        try:
            return read_permanence(await self.run(check_command(f"rpt lstats {node}"), node))
        except AmiError:
            return {}

    async def _linked(self, link: Link) -> bool:
        """Whether the link is there now, up or still connecting, as either of our ends sees it."""
        ends = [(end, other) for end, other in ((link.a, link.b), (link.b, link.a)) if end in self.roles]
        return any(other in links for (_end, other), links in
                   zip(ends, await asyncio.gather(*(self._links(end) for end, _other in ends)), strict=True))

    # ---- loops between our hubs ----

    def _joins_hubs(self, link: Link) -> bool:
        return link.a in self.hubs and link.b in self.hubs

    async def hub_links(self) -> list[Link]:
        """Every link between two of our hubs now, partner hubs included, up or still connecting, whichever end dialed.

        Each hub is read, so a link shows as long as one of its ends answers.
        """
        found: dict[frozenset[str], Link] = {}
        for hub, snapshot in zip(self.hubs, await asyncio.gather(*map(self._read, self.hubs)), strict=True):
            for other in _conns(snapshot):
                if other in self.hubs:
                    found.setdefault(frozenset((hub, other)), Link(hub, other))
        return list(found.values())

    def refuse_loop(self, add: Iterable[Link], beside: Iterable[Link]) -> None:
        """Raise VerbError, naming the loop, when making ``add`` would close one between our hubs.

        ``beside`` holds the links that will be there too: live ones
        (``hub_links``) less those to be dropped, or planned ones.
        """
        links = [link for link in beside if self._joins_hubs(link)]
        for link in filter(self._joins_hubs, add):
            loop = find_loop(link, links)
            if loop:
                around = " – ".join(self.name(node) for node in [*loop, link.a])
                raise VerbError(f"Linking {self.name(link.a)} to {self.name(link.b)} would make a loop: {around}")
            links.append(link)

    async def _refuse_live_loop(self, add: list[Link], drop: list[Link]) -> None:
        """``refuse_loop`` against the live links left once ``drop`` is gone."""
        if not any(map(self._joins_hubs, add)):
            return
        gone = {frozenset((link.a, link.b)) for link in drop}
        self.refuse_loop(add, [link for link in await self.hub_links() if frozenset((link.a, link.b)) not in gone])

    # ---- what is already so ----

    async def already_moved(self, node: str, target: str) -> bool:
        """Whether a move there has nothing left to do: the link is up, in transceive, and the only one the node dialed out.

        Raises VerbError, saying how, when the two are linked some other way: a move can't change that.
        """
        links = await self._links(node)
        conn = links.get(target)
        if conn is None:
            return False
        mode = conn.get("mode") or "Transceive"
        others = [self.name(other) for other in self.dialed_out(node, links) if other != target]
        if not is_established(conn):
            how = "the link is still connecting"
        elif mode != "Transceive":
            how = f"in {mode} mode"
        elif others:
            how = f"also to {' and '.join(others)}"
        else:
            return True
        raise VerbError(f"{self.name(node)} is linked to {self.name(target)}, but {how}")

    async def answering(self, node: str) -> dict[str, dict]:
        """A node's links now, refusing when it can't be read: no links would look the same."""
        snapshot = await self._read(node)
        if not snapshot or not snapshot.get("online"):
            raise Unread(f"{self.name(node)} isn't answering, so its links can't be read")
        return _conns(snapshot)

    # ---- where a node may go, whatever its links are now ----

    def allows(self, node: Any, target: Any) -> set[str]:
        """Our nodes that taking ``node`` to ``target`` acts on, for the permission check when one is scheduled.

        Raises VerbError when Link to could never do it. The
        links there are when it runs can add more nodes, so ``take``'s change
        is checked again then.
        """
        node = _number(node, "the node")
        check = self.check_move if self._moves(node) else self.check_bridge if node in self.bridges else self.check_link
        node, target = check(node, target)
        return self.plan(node, target, "", add=[Link(node, target)]).touches

    async def take(self, node: str, target: str, kept: Collection[BridgeKeep] = ()) -> Change:
        """``move`` for a repeater or partner hub, ``link`` for any other hub, and a bridge's Link to: how a scheduled link
        starts. A bridge that can't join the target yet raises KeptOut. ``kept`` are the choices that hubs' scheduled links
        make for a bridge that comes there."""
        if node in self.bridges:
            return self._from_its_end(await self._take_bridge(*self.check_bridge(node, target), kept))
        return await (self.move if self._moves(node) else self.link)(node, target)

    async def take_to_stay(self, bridge: str, hub: str) -> Change:
        """``take`` for a bridge whose scheduled link keeps it in for its window (#321): a hub that links out is no reason
        to wait. Whether its owner may choose that, for the change's ``keeps``, is the runner's to check."""
        return self._from_its_end(await self._move_bridge(*self.check_bridge(bridge, hub)))

    def plan(self, node: str, target: str, message: str, *, add: Iterable[Link] = (), drop: Iterable[Link] = ()) -> Change:
        """A change that makes and drops just these links, each sent from where the node's control mode says."""
        return self._from_its_end(self._change(node, target, message, list(add), list(drop)))

    @staticmethod
    def _from_its_end(change: Change) -> Change:
        """The links that a change drops, with its own node as their first end: a bridge's that a hub dialed has the hub
        there (``bridge_links``), and a scheduled link keeps them by the far end. Which end sends each drop stays."""
        change.dropped = [replace(link, a=link.b, b=link.a) if link.b == change.node else link for link in change.dropped]
        return change

    # ---- the links now, for a change that is undone long after it was made ----

    async def links_now(self, node: str, *sure_of: str) -> dict[str, dict]:
        """A node's links now, raising Unread when they can't be read: no links would look the same.

        A repeater only the hubs control is read from them when it isn't
        answering itself. Whether it is linked to one of ``sure_of`` is for
        that hub to say, so that one has to answer. With none given, it is in
        no hub when every hub answers and none has it.
        """
        return (await self.placed(node, *sure_of))[0]

    async def placed(self, node: str, *sure_of: str) -> tuple[dict[str, dict], set[str]]:
        """``links_now``, and the hubs of ours that the node may be in without its showing: those that didn't answer, or
        any when it is the node that doesn't, since only that one shows a link it is redialing."""
        if not (self._moves(node) or node in self.bridges):
            return await self.answering(node), set()
        snapshot, (held, silent) = await asyncio.gather(self._read(node), self._held_by_hubs(node))
        links = self._both_ends(_conns(snapshot), held)
        silent -= set(links)
        from_hubs = node in self.repeaters and self.repeaters[node].control == "hub"
        if not (snapshot and snapshot.get("online")) and not (from_hubs and (held or sure_of or not silent)):
            raise Unread(f"{self.name(node)} isn't answering, so its links can't be read")
        unsure = [hub for hub in sure_of if hub in silent]
        if from_hubs and unsure:
            raise Unread(f"{self.name(unsure[0])} isn't answering, so it can't be told whether {self.name(node)} is linked to it")
        if not links and not (snapshot and snapshot.get("online")):
            silent = set(self.hubs) - {node}
        return links, silent

    async def has_left(self, node: str, other: str, wait: float = 0.0) -> bool:
        """Whether ``node`` has no link to ``other`` any more, not even one being redialed.

        It has when every read for ``left_seconds`` says so; that may begin up
        to ``wait`` seconds from now. Raises Unread when it can't be told.
        """
        async def linked() -> bool:
            return other in await self.links_now(node, other)

        return await self._stays_away(linked, wait)

    async def are_apart(self, hub: str, node: str) -> bool:
        """``has_left`` for a hub and whatever node may be linked to it, as either of them sees it."""
        async def linked() -> bool:
            await self.answering(hub)
            return await self._between(hub, node) is not None

        return await self._stays_away(linked)

    async def _between(self, hub: str, node: str) -> dict | None:
        """The link of a hub and a node as the hub has it, or else turned round from the node's side: a repeater or
        partner hub that is redialing is the only one to show it."""
        conn = _conns(await self._read(hub)).get(node)
        if conn is None and self._moves(node):
            conn = _conns(await self._read(node)).get(hub)
            return conn and self._turned(conn)
        return conn

    @staticmethod
    def _turned(conn: dict) -> dict:
        """A link as the other end has it: what one dialed, the other received."""
        return {**conn, "direction": {"OUT": "IN", "IN": "OUT"}.get(_direction(conn), "")}

    async def _stays_away(self, there: Callable[[], Awaitable[bool]], wait: float = 0.0) -> bool:
        deadline = self.clock() + wait
        missing = None
        while True:
            try:
                linked = await there()
            except (VerbError, AmiError) as exc:
                if self.clock() >= deadline:
                    raise Unread(str(exc)) from exc
                missing = None
            else:
                if not linked:
                    if missing is None:
                        missing = self.clock()
                    elif self.clock() - missing >= self.left_seconds:
                        return True
                elif self.clock() >= deadline:
                    return False
                else:
                    missing = None
            await asyncio.sleep(self.confirm_poll)

    async def comes_up(self, link: Link, patience: float = 0.0) -> bool:
        """Whether the link is up within ``confirm_seconds``, as the node that commands it sees it.

        Up to ``patience`` seconds in which that node can't be read don't count.
        """
        return bool(await self._comes_up(self._connect(link), patience))

    async def found_in(self, hub: str, node: str) -> Link | None:
        """The node's link to a hub, as that hub shows it now; None when it shows none. Raises Unread."""
        conn = (await self.answering(hub)).get(node)
        return None if conn is None else (await self.as_they_are(node, {hub: self._turned(conn)}))[0]

    # ---- the verbs ----

    async def _taken_out(self, change: Change) -> list[TakenOut]:
        """The bridges that the link a hub makes in ``change`` would take out of their hubs."""
        if self.bridge_watch is None or change.node not in self.hubs:
            return []
        return await self.bridge_watch.would_take_out(change.node, change.target, change.dropped)

    def keep_question(self, taken: Iterable[TakenOut]) -> str:
        """What the box in a Link to's question says: which bridges to keep in which hub, and where they will be heard.
        "" when there are none."""
        in_hub: dict[str, list[str]] = {}
        heard_on: dict[str, None] = {}
        for bridge, hub, keeps in taken:
            in_hub.setdefault(hub, []).append(self.name(bridge))
            heard_on |= dict.fromkeys(self.name(keep.remote) for keep in keeps)
        if not in_hub:
            return ""
        them = "It" if sum(map(len, in_hub.values())) == 1 else "They"
        return f"Keep {listed(f'{listed(names)} in {self.name(hub)}' for hub, names in in_hub.items())}. " \
               f"{them} will be heard on {listed(heard_on)}."

    def while_linked(self, links: Iterable[tuple[str, str]]) -> str:
        """Outside links in words, each as (the hub that dialed, the outside node): "while Hub is linked to 1983"."""
        return f"while {listed(f'{self.name(source)} is linked to {self.name(remote)}' for source, remote in links)}"

    def kept_in(self, keeps: Iterable[BridgeKeep]) -> list[str]:
        """The choices a change saved, for the action log: "DMR Bridge kept in while Hub is linked to 1983"."""
        links: dict[str, list[tuple[str, str]]] = {}
        for keep in keeps:
            links.setdefault(keep.node, []).append((keep.source, keep.remote))
        return [f"{self.name(bridge)} kept in {self.while_linked(theirs)}" for bridge, theirs in links.items()]

    def _ask_to_link(self, node: str, target: str, replaced: Iterable[Link], warning: str = "") -> str:
        """The question before ``node`` is linked to ``target`` (#171), naming the links ``replaced``, if any."""
        return self._ask_replacing(node, replaced, f"Link {self.name(node)} to {self.name(target)}?",
                                   f"Link it to {self.name(target)} instead?{warning}")

    def _ask_to_call(self, node: str, hub: str, replaced: Iterable[Link], warning: str = "") -> str:
        """Add's question when the page asks who calls (#270): ``node`` calls into ``hub``, naming the
        links it replaces as Link to does."""
        call = f"will call into {self.name(hub)}"
        return self._ask_replacing(node, replaced, f"{self.name(node)} {call}.{warning} Go ahead?",
                                   f"It {call} instead.{warning} Go ahead?")

    def _heard_there(self, bridge: str, hub: str, keeps: Iterable[BridgeKeep]) -> str:
        """The warning in the question before a bridge joins a hub that links out, or is joined to one that does (#318):
        each outside link of ``keeps``, and that the bridge will be heard there. "" when there are none."""
        dialed: dict[str, list[str]] = {}
        for keep in keeps:
            dialed.setdefault(keep.source, []).append(self.name(keep.remote))
        if not dialed:
            return ""
        said = []
        for source, far in dialed.items():
            via = "" if source == hub else f" joined to {self.name(source)}, which is"
            said.append(f"{'It' if said else self.name(hub)} is{via} linked out to {listed(far)}.")
        everywhere = list(dict.fromkeys(name for far in dialed.values() for name in far))
        where = "there" if len(everywhere) == 1 else f"on {listed(everywhere)}"
        return f" {' '.join(said)} {self.name(bridge)} will be heard {where}."

    def _ask_replacing(self, node: str, replaced: Iterable[Link], alone: str, instead: str) -> str:
        """``alone`` when ``node`` replaces no link, else the links ``replaced`` named, then ``instead``."""
        # Fork feature (move a bridge, #277): a hub that dialed a bridge is the link's first end.
        names = [self.name(link.a if link.b == node else link.b) for link in replaced]
        if not names:
            return alone
        return f"{self.name(node)} is linked to {listed(names)}. {instead}"

    def check_move(self, node: Any, target: Any) -> tuple[str, str]:
        """The node and target of a move, refusing one that could never be made, whatever is linked now."""
        node = self._movable(node)
        target = _number(target, "where to link it")
        if target == node or target in self.repeaters or target in self.bridges:  # Fork feature (bridges, #223)
            raise VerbError("pick a hub or a node outside the network")
        self._connect(Link(node, target))  # Refused when nothing can send it.
        return node, target

    async def move(self, node: Any, target: Any) -> Change:
        """Link to for a repeater or a partner hub: into a hub or onto an outside node, replacing every link it dialed
        out; always asks first."""
        node, target = self.check_move(node, target)
        links = await self._links(node)
        if target in links:
            raise VerbError(f"{self.name(node)} is already linked to {self.name(target)}")
        hubs = self._hubs_in(links)
        replaced = await self.as_they_are(node, self.dialed_out(node, links))
        # A partner hub's repeater stays in it wherever it goes, so only a repeater can be stranded.
        stranded = node in self.repeaters and hubs and target not in self.hubs
        confirm = self._ask_to_link(node, target, replaced, " It will be in no hub." if stranded else "")
        change = self._change(node, target, f"Linked {self.name(node)} to {self.name(target)}",
                              [Link(node, target)], replaced, confirm, {node: hubs})
        change.cleared = True
        change.takes_out = await self._taken_out(change)
        return change

    def check_link(self, hub: Any, target: Any) -> tuple[str, str]:
        """The hub and target of a Link to, refusing one that could never be made, whatever is linked now."""
        hub = self._hub(hub)
        target = _number(target, "where to link it")
        if target == hub:
            raise VerbError("a hub can't be linked to itself")
        if target in self.repeaters:
            raise VerbError(f"{self.name(target)} is one of the repeaters. Use Add to bring it into {self.name(hub)}")
        if target in self.bridges:  # Fork feature (bridges, #223; move a bridge, #277: Add moves it)
            raise VerbError(f"{self.name(target)} is a bridge. Use Add to move it into {self.name(hub)}")
        return hub, target

    async def link(self, hub: Any, target: Any) -> Change:
        """Have a hub dial an outside node or another hub, replacing every link it dialed out; always asks first."""
        hub, target = self.check_link(hub, target)
        links = await self.links_now(hub)  # refuses a silent one: what it dialed isn't known, so the link could be its second
        if target in links:
            raise VerbError(f"{self.name(hub)} is already linked to {self.name(target)}")
        replaced = await self.as_they_are(hub, self.dialed_out(hub, links))
        new = Link(hub, target)
        await self._refuse_live_loop([new], replaced)
        before = {}
        for partner in sorted({hub, target, *(link.b for link in replaced)} & self.partner_hubs):
            theirs = await self._links(partner)
            before[partner] = self._hubs_in(theirs)
            # A join still connecting counts: it would land later and bridge the two hubs.
            joined = [other for other in self.hubs if other in theirs]
            if partner == target and joined:
                raise VerbError(f"{self.name(target)} is in {self.name(joined[0])}, and it sits in one hub at a time. "
                                f"Use Add to bring it into {self.name(hub)}")
        change = self._change(hub, target, f"Linked {self.name(hub)} to {self.name(target)}", [new], replaced,
                              self._ask_to_link(hub, target, replaced), before)
        change.cleared = True
        change.takes_out = await self._taken_out(change)
        return change

    async def add(self, hub: Any, node: Any, *, say_who_calls: bool = False) -> Change:
        """Bring one of our repeaters, bridges or hubs into a hub: ``move``, or ``link`` for a club hub, from this hub's side.

        With a partner hub and a club hub it is the partner hub that dials, whichever of them it is asked on.
        ``say_who_calls`` (a hub's Link to where the page has no Add, #270) asks which node calls which.
        """
        hub = self._hub(hub)
        node = _number(node, "the node to add")
        if node == hub:
            raise VerbError("a hub can't be added to itself")
        if self._moves(node):
            change = await self.move(node, hub)
        elif node in self.bridges:  # Fork feature (move a bridge, #277)
            change = await self._move_bridge(node, hub)
            # It is a choice about the links of the hubs that dialed them, so those are for the person's rights too.
            change.touches |= {keep.source for keep in change.keeps}
        elif hub in self.partner_hubs and node in self.hubs:
            change = await self.move(hub, node)
        elif node in self.hubs:
            change = await self.link(node, hub)
        else:
            raise VerbError(f"{self.name(node)} isn't one of our repeaters or hubs. "
                            f"Use Link to… to link {self.name(hub)} to it")
        change.message = f"Added {self.name(change.node)} to {self.name(change.target)}"
        if say_who_calls:
            change.confirm = self._ask_to_call(change.node, change.target, change.dropped,
                                               self._heard_there(change.node, change.target, change.keeps))
        return change

    def check_bridge(self, bridge: Any, hub: Any) -> tuple[str, str]:
        """The bridge and hub of a scheduled link, refusing any target but one of our hubs, whatever is linked now."""
        hub = _number(hub, "where to link it")
        if hub not in self.hubs:
            raise VerbError(f"{self.name(bridge)} is a bridge, so it can only be linked to one of our hubs")
        return bridge, hub

    async def _take_bridge(self, bridge: str, hub: str, kept: Collection[BridgeKeep]) -> Change:
        """``_move_bridge`` with nobody to ask (#320): KeptOut while the hub links out, or is joined to one that does,
        since the change would keep the bridge in for that link and no one chose it, except in ``kept`` (#319)."""
        if self.bridge_watch is not None:
            # Before anything else that is in the way, as this is what a start waits for as long as its window is open.
            await self._refuse_linked_out(bridge, hub, kept)
        change = await self._move_bridge(bridge, hub)
        for keep in change.keeps:
            if keep not in kept:  # dialed since, or kept in for by a choice from before, which isn't about this move
                raise KeptOut(self._linked_out(bridge, hub, keep))
        return change

    async def _move_bridge(self, bridge: str, hub: str) -> Change:
        """Add for a bridge (#277). Its own node dials the hub, in the mode it had and permanent, and then the link to the
        hub it was in is dropped by the end that dialed it.

        Where the hub, or a hub joined to it, links out (#318), the question names every outside link the bridge would be
        heard on, and the change keeps it in for each (``keeps``). That is also how one that is out for such a link is
        brought back into its own hub meanwhile.

        Refused, with nothing sent, when it is on its way back to that hub, and when a hub that isn't answering may link
        out, may hold the bridge or would have to drop it. Without a watcher nothing would take it out again, so it isn't
        moved."""
        if self.bridge_watch is None:
            raise VerbError(f"{self.name(bridge)} is a bridge. It links itself into its hub")
        heard_on = await self.bridge_watch.heard_on(bridge, hub)
        saved = self.bridge_watch.saved_drop(bridge)
        if saved is not None and saved.hub == hub and all(heard_on.values()):
            # Nothing keeps it out, so the watcher brings it back; a move there would only be its Undo.
            raise KeptOut(f"{self.name(bridge)} is on its way back to {self.name(hub)}")
        own, (held, silent) = await asyncio.gather(self.answering(bridge), self._held_by_hubs(bridge))
        # Whichever end dialed it: a hub that dialed the bridge would otherwise keep it, in two hubs.
        links = self._both_ends(own, held)
        # So a hub that isn't answering is a reason not to, unless the bridge dialed it: it may be redialing the bridge
        # unseen (only the end that dialed shows that), even one last read without it (#279), or be the one to drop it.
        for other in self.hubs:
            if other in silent and _direction(links.get(other, {})) != OUTGOING:
                if other in links:
                    raise Unread(f"{self.name(other)} isn't answering, so it can't drop {self.name(bridge)}")
                raise Unread(f"{self.name(other)} isn't answering, so it can't be told whether {self.name(bridge)} "
                             "is linked to it")
        if hub in links:
            raise VerbError(f"{self.name(bridge)} is already linked to {self.name(hub)}")
        hubs = self._hubs_in(links)
        replaced = await self.bridge_links(bridge, {other: links[other] for other in self.hubs if other in links})
        # One that is out of its hub while the hub links out has its link as it was in its saved drop.
        out_of = None if replaced else saved
        mode = replaced[0].mode if replaced else out_of.mode if out_of else "Transceive"
        change = self._change(bridge, hub, "", [Link(bridge, hub, mode)], replaced,
                              self._ask_to_link(bridge, hub, replaced) + self._heard_there(bridge, hub, heard_on), {bridge: hubs})
        change.cleared = True
        change.keeps = list(heard_on)
        change.out_of = out_of
        if out_of is not None:  # the hub it was to go back to is changed too; its Undo keeps these (``undo``)
            change.touches.add(out_of.hub)
        return change

    async def bridge_links(self, bridge: str, links: Mapping[str, dict]) -> list[Link]:
        """``as_they_are`` for these links of a bridge, each to be dropped from the end that dialed it when that is one of
        our hubs: app_rpt may redial a permanent link that the other end dropped."""
        dialed_it = [other for other in links if other in self.hubs and _direction(links[other]) == "IN"]
        found = await self.as_they_are(bridge, {other: conn for other, conn in links.items() if other not in dialed_it})
        for other in dialed_it:
            found += await self.as_they_are(other, {bridge: self._turned(links[other])})
        return found

    def _bridge_join(self, link: Link) -> tuple[str, str] | None:
        """Fork feature (move a bridge, #277): (bridge, hub) when the link joins a bridge to one of our
        hubs, whichever end dials it; None for any other."""
        for bridge, hub in ((link.a, link.b), (link.b, link.a)):
            if bridge in self.bridges and hub in self.hubs:
                return bridge, hub
        return None

    async def _refuse_linked_out(self, bridge: str, hub: str, also: Iterable[BridgeKeep] = ()) -> None:
        """Raise VerbError, saying why, when an Undo would put the bridge into a hub that links out, or is joined to one
        that does, by the bridge watcher's own rule: nobody was asked about that link. One it is kept in for is no
        reason, by a choice there is or one of ``also``, to be saved with the change.
        """
        for cause in await self.bridge_watch.keeps_out(bridge, hub, list(also)):
            raise KeptOut(self._linked_out(bridge, hub, cause))

    def _linked_out(self, bridge: str, hub: str, cause: BridgeKeep | Outside) -> str:
        """Why the bridge can't join the hub now: ``cause``, an outside link of the hub or of one joined to it."""
        via = "" if cause.source == hub else f" is joined to {self.name(cause.source)}, which"
        return (f"{self.name(hub)}{via} is linked out to {self.name(cause.remote)}, "
                f"so {self.name(bridge)} can't join it until that link ends")

    def check_remove(self, hub: Any, node: Any) -> tuple[str, str]:
        """The hub and node of a Remove, refusing one that could never be made, whatever is linked now."""
        return self._hub(hub), _number(node, "the node to remove")

    async def remove(self, hub: Any, node: Any) -> Change:
        """Drop one connection from a hub, always asking first (#110)."""
        hub, node = self.check_remove(hub, node)
        conn = await self._between(hub, node)
        if conn is None:
            raise VerbError(f"{self.name(node)} is not connected to {self.name(hub)}")
        dropped = await self.as_they_are(hub, {node: conn})
        # One question whether or not it strands a repeater: a stray ✕ drops a live link.
        confirm = f"Remove {self.name(node)} from {self.name(hub)}?"
        before = {}
        if node in self.repeaters:
            before[node] = self._hubs_in(await self._links(node))
        # A partner hub leaving a hub strands nothing, but Undo checks where it went.
        if node in self.hubs:
            for partner in sorted({hub, node} & self.partner_hubs):
                before[partner] = self._hubs_in(await self._links(partner))
        return self._change(hub, node, f"Removed {self.name(node)} from {self.name(hub)}", [], dropped, confirm, before)

    async def disconnect(self, node: Any) -> Change:
        """Drop all links of a repeater or a bridge: every one, or with ``control = hub`` a repeater's hubs. Always asks first."""
        if str(node or "").strip() in self.bridges:
            return await self._disconnect_bridge(str(node).strip())
        repeater = self._repeater(node)
        links = await self._links(repeater)
        direct = self.repeaters[repeater].control == "direct"
        reach = {other: conn for other, conn in links.items()
                 if NODE_RE.fullmatch(other) and (direct or other in self.hubs)}
        if not reach:
            raise VerbError(f"{self.name(repeater)} has no links to drop")
        dropped = await self.as_they_are(repeater, reach)
        hubs = self._hubs_in(links)
        # Always one question (#110); the stranding one when it leaves a hub.
        confirm = (f"Disconnect {self.name(repeater)}? It will be in no hub." if hubs
                   else f"Disconnect {self.name(repeater)} from every link?")
        change = self._change(repeater, "", f"Disconnected {self.name(repeater)}", [], dropped, confirm, {repeater: hubs})
        change.cleared = True
        return change

    async def _disconnect_bridge(self, bridge: str) -> Change:
        """Disconnect for a bridge (#316): drops every link it has, one to a hub from the end that dialed it.

        While it is out of its hub for an outside link there may be none to drop: its saved drop is forgotten then, so it
        stays out when that link ends, and its Undo saves the drop again.
        """
        saved = self.bridge_watch.saved_drop(bridge) if self.bridge_watch is not None else None
        own, (held, silent) = await asyncio.gather(self.answering(bridge), self._held_by_hubs(bridge))
        links = {other: conn for other, conn in self._both_ends(own, held).items() if NODE_RE.fullmatch(other)}
        for hub in filter(silent.__contains__, self.hubs):
            if hub in links and _direction(links[hub]) == "IN":
                raise Unread(f"{self.name(hub)} isn't answering, so it can't drop {self.name(bridge)}")
            # One that may be redialing it unseen is no reason to leave the links that do show.
            if not links and saved is None:
                raise Unread(f"{self.name(hub)} isn't answering, so it can't be told whether {self.name(bridge)} "
                             "is linked to it")
        if not links and saved is None:
            raise VerbError(f"{self.name(bridge)} has no links to drop")
        hubs = self._hubs_in(links)
        confirm = f"Disconnect {self.name(bridge)}"
        if saved is not None:
            confirm += f"? It won't go back to {self.name(saved.hub)}."
        else:
            confirm += "? It will be in no hub." if hubs else " from every link?"
        change = self._change(bridge, "", f"Disconnected {self.name(bridge)}", [], await self.bridge_links(bridge, links),
                              confirm, {bridge: hubs})
        change.cleared = change.stays_out = True
        change.out_of = saved
        if saved is not None:  # the hub it was to go back to is changed too
            change.touches.add(saved.hub)
        return change

    def last_change(self, user: str) -> Change | None:
        """What ``undo`` would undo for this user; None once that is too long ago."""
        until, change = self._undo.get(user, (-math.inf, None))
        return change if self.clock() <= until else None

    async def undo(self, user: str, of: Change | None = None) -> Change:
        """Undo the user's last change while it is fresh, planned against the links now.

        With ``of`` (``last_change``) it is refused when that isn't the last one any more. It was fresh when that was
        asked for, so however long the planning takes doesn't matter then.

        Refused when a repeater or partner hub the change moved is no longer in
        the hubs it left it in, or has dialed another node, when a hub it
        linked has dialed another node, or when it would close a loop between
        our hubs: someone has changed things since. Links it made that are gone
        are not dropped again, nor dropped links that are back made again.
        Asks first when it would leave a repeater in no hub. Carrying it out
        uses it up.
        """
        kept = self._undo.get(user)
        if kept is None or (self.clock() > kept[0] if of is None else kept[1] is not of):
            raise VerbError("there is nothing to undo")
        done = kept[1]
        # Fork feature (move a bridge, #277): both ends, as a hub that dialed a bridge is a link's first.
        known = {end for link in (*done.made, *done.dropped, *done.kept) for end in (link.a, link.b)}
        hubs_now = {}
        # A hub that Link to changed isn't in hubs_after: which hubs join it since is no reason to refuse.
        for changed in dict.fromkeys([*done.hubs_after, *([done.node] if done.cleared else [])]):
            links = await self._links(changed)
            hubs: list[str] = []
            if changed in done.hubs_after:
                hubs = hubs_now[changed] = self._hubs_in(links)
            elsewhere = [other for other in self.dialed_out(changed, links)
                         if done.cleared and changed == done.node and other not in known]
            # Fork feature (move a bridge, #277): a bridge moved while out of its hub that is now in
            # none is where its Undo leaves it, which still has its drop to save again.
            back_out = done.out_of is not None and changed == done.node and not hubs and not elsewhere
            if (set(hubs) != done.hubs_after.get(changed, set()) or elsewhere) and not back_out:
                where = ", ".join(self.name(other) for other in dict.fromkeys([*hubs, *elsewhere])) or "no hub"
                now = "in" if changed in done.hubs_after else "linked to"
                raise VerbError(f"{self.name(changed)} has changed since (now {now} {where}), so it was not undone")
        linked = await asyncio.gather(*map(self._linked, (*done.dropped, *done.made)))
        add = [link for link, there in zip(done.dropped, linked) if not there]
        drop = [link for link, there in zip(done.made, linked[len(done.dropped):], strict=True) if there]
        if not add and not drop and done.out_of is None:
            raise VerbError("there is nothing left to undo")
        await self._refuse_live_loop(add, drop)
        # Fork feature (move a bridge, #277): a bridge not back into a hub that links out now, whichever
        # end dials it (a ✕ is undone from the hub). Without a watcher nothing keeps it out, so that Undo is as it was.
        for join in filter(None, map(self._bridge_join, add)) if self.bridge_watch is not None else ():
            await self._refuse_linked_out(*join, done.kept_before)
        message = f"Undid: {done.message[0].lower()}{done.message[1:]}"
        change = self._change(done.node, done.target, message, add, drop, hubs_before=hubs_now)
        change.out_of = change.saves_again = done.out_of
        change.keeps = list(done.kept_before)
        change.ends = [keep for keep in done.keeps if keep not in done.kept_before]
        stranded = [repeater for repeater, hubs in hubs_now.items()
                    if repeater in self.repeaters and hubs and not change.hubs_after.get(repeater, hubs)]
        if stranded:
            change.confirm = f"Undo leaves {self.name(stranded[0])} in no hub. Undo anyway?"
        change.touches |= done.touches
        change.undoable = False
        return change

    # ---- carrying a change out ----

    @contextmanager
    def hold(self, nodes: Set[str]) -> Iterator[None]:
        """Keep every other change off these nodes; VerbBusy while one to any of them is running.

        A scheduled link's alert holds the nodes that hear it too, so that none of them dials an outside node meanwhile.
        """
        taken = self._busy & nodes
        if taken:
            busy = next((node for node in self.roles if node in taken), None)
            raise VerbBusy(f"a change to {self.name(busy)} is still running" if busy
                           else "another link between two hubs is still being made")
        held = set(nodes)
        self._busy |= held
        try:
            yield
        finally:
            self._busy -= held

    def _holds(self, change: Change) -> set[str]:
        """What ``hold`` keeps for a change: its nodes, and ``HUB_LINKS`` when it joins two hubs."""
        return change.touches | ({HUB_LINKS} if any(map(self._joins_hubs, change.made)) else set())

    async def carry_out(self, plan: Callable[[], Awaitable[Change]], user: str, *, undo: bool = True, wait: float = 0.0,
                        sending: Callable[[], None] = lambda: None) -> Outcome:
        """Send the change that ``plan`` makes for ``user``; it becomes that user's Undo, replacing the last.

        ``plan`` is called again once every other change is kept off the nodes it
        acts on, and that plan is the one sent: the links the first was made from
        may have changed meanwhile. So whatever a change needs to go ahead (the
        user's rights, the answer to its question) belongs in ``plan``, which
        raises to send nothing.

        With ``undo`` False (a change the schedule makes) that user's Undo is left as it is.
        While another change to one of the nodes runs, this waits up to ``wait`` seconds, and then raises VerbBusy. It
        also has that much patience with a node that can't be read while a new link is to come up. ``sending`` is
        called just before anything is sent.
        """
        deadline = self.clock() + wait
        nodes = self._holds(await plan())
        while True:
            try:
                with self.hold(nodes):
                    change = await plan()
                    if self._holds(change) <= nodes:
                        sending()
                        outcome = await self._dial_out(change, wait)
                        break
                nodes |= self._holds(change)
            except VerbBusy:
                if self.clock() >= deadline:
                    raise
                await asyncio.sleep(self.confirm_poll)
        if undo:
            self._undo.pop(user, None)
            if outcome.connected and outcome.change.undoable:
                self._undo[user] = (self.clock() + UNDO_KEEP, outcome.change)
                outcome.undo = True
        return outcome

    async def _dial_out(self, change: Change, patience: float) -> Outcome:
        """Fork feature (bridges, #229): ``_send_change``, a bridge brought back at once when the new links aren't made.
        Each link's command drops it first (``Engine.run_command``); one Asterisk took that never came up ends here.

        Once a change has linked a bridge into a hub (#277), the watcher is told (``BridgeWatch.moved``) to forget its drop
        for any other hub, and to save ``saves_again``; until then it doesn't return the bridge (``BridgeWatch.moving``).
        The links have changed by then, so a failure there is logged and the outcome, with its Undo, stands. A bridge's
        Disconnect goes the other way round (``BridgeWatch.staying_out``): its drop is forgotten first, and nothing sent if
        it can't be.

        The choices to keep a bridge in (#317) are saved first, or the drop before the dial would take it out. When the
        links aren't made they end. Those of a bridge that was moved, disconnected or taken out of a hub end where their
        link no longer reaches it, once that shows: forgotten while the bridge is still seen in, it would be dropped by
        the watcher, and so brought back.
        """
        dials = [(step.local, step.remote) for step in change.connects]
        if self.bridge_watch is None:
            return await self._send_change(change, patience)
        change.kept_before = self._kept_before(change)
        if change.stays_out:
            async with self.bridge_watch.staying_out(change.node):
                outcome = await self._send_change(change, patience)
            await self._end_choices(change)
            return outcome
        joins = list(filter(None, (self._bridge_join(Link(*dial)) for dial in dials)))
        with self.bridge_watch.moving({bridge for bridge, _hub in joins}):
            outcome = None
            try:
                with self.bridge_watch.keeping(change.keeps):
                    outcome = await self._send_change(change, patience)
            finally:
                if outcome is None or not outcome.connected:
                    if change.node in self.bridges:  # not moved after all, so the watcher isn't to bring it in either (#318)
                        self.bridge_watch.forget([keep for keep in change.keeps if keep not in change.kept_before])
                    await self.bridge_watch.end(change.keeps)
                if dials and (outcome is None or not outcome.connected):
                    await self.bridge_watch.not_dialed(dials)
            again = change.saves_again if outcome.ok else None
            if outcome.connected and (joins or again):
                try:
                    if again:  # it waits outside again, which a choice made with the move would end
                        self.bridge_watch.forget(change.ends)
                    await self.bridge_watch.moved(joins, again)
                except Exception:
                    log.exception("bridges: could not note the hub a bridge is in after: %s", change.message)
        if outcome.connected:
            await self._end_choices(change)
        return outcome

    async def _end_choices(self, change: Change) -> None:
        """End the choices to keep a bridge in that a change left without a link that reaches their bridge (#317)."""
        moved = self._bridges_of(change)
        try:
            await self.bridge_watch.end([*change.ends, *(keep for keep in self.bridge_watch.keeps()
                                                         if keep.node in moved and keep not in change.keeps)])
            if change.ends:  # a link an Undo took back isn't being dialed any more either
                await self.bridge_watch.not_dialed([(link.a, link.b) for link in change.dropped])
        except Exception:  # the links have changed by then, so the outcome stands, as after ``moved``
            log.exception("bridges: could not end what a bridge was kept in for after: %s", change.message)

    def _bridges_of(self, change: Change) -> set[str]:
        """The bridges a change moves, disconnects, or takes out of a hub."""
        joins = map(self._bridge_join, [*change.made, *change.dropped])
        return {join[0] for join in joins if join} | ({change.node} & self.bridges)

    def _kept_before(self, change: Change) -> list[BridgeKeep]:
        """The choices there are now that ``change`` may end, or whose link its Undo dials again: those for a link it
        drops, those of a bridge it moves or takes out, and all of them when it drops a link between two hubs, through
        which an outside link may reach a bridge."""
        dropped = {frozenset((link.a, link.b)) for link in change.dropped}
        moved = self._bridges_of(change)
        joins = any(map(self._joins_hubs, change.dropped))
        return [keep for keep in self.bridge_watch.keeps()
                if joins or keep.node in moved or frozenset((keep.source, keep.remote)) in dropped]

    async def _send(self, step: Step, sent: list[str]) -> Reply:
        command = step.command
        sent.append(command)
        try:
            reply = await self.run(command, step.local)
        except AmiError as exc:
            return Reply(str(exc) or "Asterisk did not answer", False if isinstance(exc, AmiNotSent) else None)
        first = reply.strip().splitlines()[0] if reply.strip() else ""
        return Reply(first[7:] or "command was rejected") if first.startswith("Error: ") else Reply()

    async def _comes_up(self, step: Step, patience: float = 0.0) -> bool | None:
        """Whether the link a connect step made is established within ``confirm_seconds``, to which ``patience`` adds
        the time its node can't be read; None when that is still so."""
        began = looked = self.clock()
        blind = 0.0
        while True:
            try:
                snapshot = await self._read(step.local)
            except AmiError:
                snapshot = None
            if is_established(_conns(snapshot).get(step.remote)):
                return True
            now = self.clock()
            silent = not (snapshot and snapshot.get("online"))
            if silent:
                blind = min(patience, blind + now - looked)
            looked = now
            if now - began - blind >= self.confirm_seconds:
                return None if silent else False
            await asyncio.sleep(self.confirm_poll)

    async def _send_change(self, change: Change, patience: float = 0.0) -> Outcome:
        sent: list[str] = []
        made: list[Step] = []

        async def take_back() -> None:
            # A permanent link keeps redialing, so take it back rather than let it land later.
            for step in made:
                await self._send(Step(step.local, step.remote, 11), sent)

        for step in change.connects:
            error, reached = await self._send(step, sent)
            if error and reached is not None:
                await take_back()
                kept = " Nothing was dropped." if change.drops else ""
                return Outcome(False, change.message, sent, f"{self.name(step.local)} refused the link: {error}.{kept}",
                               change=change, unheard=not reached)
            # With its answer lost the command may have been carried out all the same, so the links tell.
            made.append(step)
            if step.wait and not (up := await self._comes_up(step, patience)):
                await take_back()
                return Outcome(False, change.message, sent,
                               f"The link from {self.name(step.local)} to {self.name(step.remote)} did not come up "
                               f"within {self.confirm_seconds:.0f} s. It was canceled and nothing was dropped.",
                               change=change, unheard=up is None or reached is None)
        for at, step in enumerate(change.drops):
            error = (await self._send(step, sent)).error
            if error:
                kept = " The new link is up, so it is now on both." if change.connects else ""
                return Outcome(False, change.message, sent,
                               f"{self.name(step.local)} could not drop {self.name(step.remote)}: {error}.{kept}",
                               connected=True, change=self._as_far_as(change, at))
        return Outcome(True, change.message, sent, connected=True, change=change)

    def _as_far_as(self, change: Change, dropped: int) -> Change:
        """The change as it was done when only its first ``dropped`` drops were: what there is to undo."""
        kept = change.dropped[dropped:]
        still_in = {node: hubs | {end for link in kept if node in (link.a, link.b) for end in (link.a, link.b)
                                  if end in self.hubs and end != node and link.up}
                    for node, hubs in change.hubs_after.items()}
        return replace(change, dropped=change.dropped[:dropped], kept=kept, hubs_after=still_in,
                       undoable=change.undoable and bool(change.made or dropped))
