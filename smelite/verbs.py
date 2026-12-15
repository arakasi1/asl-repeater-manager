"""Manager verbs (fork feature): Move, Add, Remove, Disconnect and Undo on a hub network.

Each verb is planned into a ``Change``: the links to make and the links to
drop, with the node whose AMI login sends each command. Carrying a change out
makes every new link permanently (ilink 13), waits until it is established,
and only then drops the old links (ilink 11), so a repeater is never left
alone mid-move (ADR 0002).

A Move replaces every link the node dialed out (``Verbs.dialed_out``): its hub
link and any outside node it dialed. A link an outside node dialed into it is
never touched, nor one whose direction isn't known. A node sits in at most one
of our hubs, so its hub links are replaced whichever end dialed them (ADR 0006).

Each dropped link is kept as it was: its mode, and whether it was permanent
(``read_permanence``). Undo puts every one back that way. app_rpt 3.10.9 and
older don't say whether a link is permanent, so there it comes back permanent.

Which node sends a link command depends on the repeater's ``control`` mode:
``direct`` sends it to the repeater's own login, ``hub`` has the hub dial or
drop the repeater. A link with no repeater on it is sent from the hub the verb
acts on: the hub an outside node is added to, the hub a link is removed from,
or the partner hub being moved or added. With ``hub`` nothing can reach an
outside node the repeater dialed, so a Move replaces its hub links only.

A partner hub (a hub with an ``operator`` tag, ADR 0004) moves like a
repeater: it joins a club hub, leaves it, or visits an outside node. Move and
Add send its links from its own login. Remove sends the drop from the hub it
names (the card the ✕ is on), so removing it from the club hub goes through
the club hub's login, and Undo dials the join again from there. Both hubs are
on the dashboard host's AMI, so either login can send. Its own repeater stays
in it wherever it goes, so a Move leaves that link and never asks first.

Planning reads every node fresh rather than trusting the last poll: nothing
is polled while no page is open. A successful change can be undone by the
same user for a short while; Undo is planned afresh too, and refused when a
node the change moved has been moved again since.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from .ami import AmiError
from .commands import NODE_RE, check_command, ilink
from .config import NodeInfo
from .link_class import OUTGOING
from .network import is_established

# The page offers Undo for UNDO_SECONDS; the server keeps it a little longer for slow replies.
UNDO_SECONDS = 10.0
UNDO_KEEP = UNDO_SECONDS + 5.0
CONFIRM_SECONDS = 12.0
CONFIRM_POLL = 0.5
# app_rpt's ilink codes; the permanent form is 10 more.
MODE_CODES = {"Transceive": 3, "Monitor": 2, "Local Monitor": 8}
PERMANENT = 10
# Where ``rpt lstats`` puts its RECONNECTS column in the app_rpt versions that mark permanent links: the change
# that added "(permanent)" also widened PEER from 20 to 39 characters. Earlier versions put it at 30.
MARKS_PERMANENT_AT = 49


class VerbError(ValueError):
    """The verb can't be done as asked; nothing was sent."""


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


@dataclass
class Change:
    """What a verb will do. ``confirm`` is the question to ask first: always for Remove and
    Disconnect, and for the others when it would leave a repeater in no hub.

    ``made`` and ``dropped`` are the links it makes and drops, and ``hubs_after``
    the hubs each repeater or partner hub it touches will be in: what Undo
    checks and reverses. ``cleared`` is set when it leaves ``node`` with no
    dialed-out link but those made: Undo is then refused if it has dialed
    another since. An Undo is itself not ``undoable``.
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
    cleared: bool = False
    undoable: bool = True


@dataclass
class Outcome:
    """How carrying out a change went: the commands sent, and the error when it stopped short."""

    ok: bool
    message: str
    commands: list[str]
    error: str = ""


def _number(value: Any, what: str) -> str:
    text = str(value or "").strip()
    if not NODE_RE.fullmatch(text):
        raise VerbError(f"{what} must be a node number")
    return text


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


class Verbs:
    """Plans and carries out the verbs for the nodes in ``roles`` (every monitored node, in config order).

    ``run(command, local)`` sends one command through ``local``'s AMI login and
    returns Asterisk's answer; ``read(node)`` polls one node's snapshot now.
    """

    def __init__(
        self,
        roles: Mapping[str, NodeInfo],
        run: Callable[[str, str], Awaitable[str]],
        read: Callable[[str], Awaitable[dict]],
        clock: Callable[[], float] = time.monotonic,
    ):
        self.roles = dict(roles)
        self.hubs = [node for node, info in roles.items() if info.role == "hub"]
        self.repeaters = {node: info for node, info in roles.items() if info.role == "repeater"}
        self.partner_hubs = {node for node in self.hubs if roles[node].operator}
        self.run = run
        self.read = read
        self.clock = clock
        self.confirm_seconds = CONFIRM_SECONDS
        self.confirm_poll = CONFIRM_POLL
        self._undo: dict[str, tuple[float, Change]] = {}
        self._busy: set[str] = set()

    # ---- names and checks ----

    def name(self, node: str) -> str:
        """A node's label, or its number when it has none."""
        info = self.roles.get(node)
        return info.label if info and info.label else node

    def _repeater(self, value: Any) -> str:
        node = _number(value, "the repeater")
        if node not in self.repeaters:
            raise VerbError(f"{node} is not one of the repeaters")
        return node

    def _moves(self, node: str) -> bool:
        """Whether Move applies to the node: one of our repeaters or a partner hub."""
        return node in self.repeaters or node in self.partner_hubs

    def _movable(self, value: Any) -> str:
        node = _number(value, "the node to move")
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
        if repeater is None:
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

    async def _links(self, node: str) -> dict[str, dict]:
        """A node's links now; for a repeater that can't be read, the hubs that hold it."""
        own = _conns(await self.read(node))
        if own or node not in self.repeaters:
            return own
        found = {}
        for hub in self.hubs:
            conn = _conns(await self.read(hub)).get(node)
            if conn is not None:
                # The hub's side of the link: what it dialed, the repeater received.
                found[hub] = {**conn, "direction": {"OUT": "IN", "IN": "OUT"}.get(_direction(conn), "")}
        return found

    def _hubs_in(self, links: dict[str, dict]) -> list[str]:
        return [hub for hub in self.hubs if is_established(links.get(hub))]

    def dialed_out(self, node: str, links: Mapping[str, dict]) -> dict[str, dict]:
        """Which of a node's ``links`` (``_links``) it dialed out: what a Move replaces, hubs first (ADR 0006).

        For a repeater or partner hub its links to our hubs count whichever end
        dialed them, since it sits in one hub; with ``control = hub`` they are
        all that count, since only the hubs can drop its links. A link to one of
        our repeaters never counts: the repeater is in that hub. Nor does an
        outside link whose direction isn't known: someone may have dialed in.
        """
        movable = self._moves(node)
        hubs_only = node in self.repeaters and self.repeaters[node].control == "hub"
        found = {hub: links[hub] for hub in self.hubs if hub in links
                 and (movable or _direction(links[hub]) == OUTGOING)}
        if hubs_only:
            return found
        return found | {
            other: conn for other, conn in sorted(links.items())
            if other not in self.hubs and other not in self.repeaters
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
        for end, other in ((link.a, link.b), (link.b, link.a)):
            if end in self.roles and other in await self._links(end):
                return True
        return False

    # ---- the verbs ----

    async def move(self, node: Any, target: Any) -> Change:
        """Put a repeater or a partner hub into a hub or onto an outside node, replacing every link it dialed out."""
        node = self._movable(node)
        target = _number(target, "where to move it")
        if target == node or target in self.repeaters:
            raise VerbError("pick a hub or a node outside the network")
        links = await self._links(node)
        if target in links:
            raise VerbError(f"{self.name(node)} is already linked to {self.name(target)}")
        hubs = self._hubs_in(links)
        replaced = await self.as_they_are(node, self.dialed_out(node, links))
        verb = "Moved"
        confirm = ""
        if node in self.partner_hubs:
            # Its repeater stays in it wherever it goes, so nothing is stranded.
            verb = "Moved" if replaced else "Added"
        elif hubs and target not in self.hubs:
            confirm = f"{self.name(node)} will be in no hub. Move it to {target}?"
        change = self._change(node, target, f"{verb} {self.name(node)} to {self.name(target)}",
                              [Link(node, target)], replaced, confirm, {node: hubs})
        change.cleared = True
        return change

    async def add(self, hub: Any, node: Any) -> Change:
        """Link a node into a hub. One of our repeaters, or a partner hub joining a hub, is moved there instead."""
        hub = self._hub(hub)
        node = _number(node, "the node to add")
        if node == hub:
            raise VerbError("a hub can't be added to itself")
        if self._moves(node):
            return await self.move(node, hub)
        if hub in self.partner_hubs and node in self.hubs:
            return await self.move(hub, node)
        if node in _conns(await self.read(hub)):
            raise VerbError(f"{self.name(node)} is already connected to {self.name(hub)}")
        return self._change(hub, node, f"Added {self.name(node)} to {self.name(hub)}", [Link(hub, node)], [])

    async def remove(self, hub: Any, node: Any) -> Change:
        """Drop one connection from a hub, always asking first (arakasi1/sm-elite#110)."""
        hub = self._hub(hub)
        node = _number(node, "the node to remove")
        conn = _conns(await self.read(hub)).get(node)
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

    async def disconnect(self, repeater: Any) -> Change:
        """Drop all of a repeater's links: every one with ``direct`` control, its hubs with ``hub``. Always asks first."""
        repeater = self._repeater(repeater)
        links = await self._links(repeater)
        direct = self.repeaters[repeater].control == "direct"
        reach = {other: conn for other, conn in links.items()
                 if NODE_RE.fullmatch(other) and (direct or other in self.hubs)}
        if not reach:
            raise VerbError(f"{self.name(repeater)} has no links to drop")
        dropped = await self.as_they_are(repeater, reach)
        hubs = self._hubs_in(links)
        # Always one question (arakasi1/sm-elite#110); the stranding one when it leaves a hub.
        confirm = (f"Disconnect {self.name(repeater)}? It will be in no hub." if hubs
                   else f"Disconnect {self.name(repeater)} from every link?")
        change = self._change(repeater, "", f"Disconnected {self.name(repeater)}", [], dropped, confirm, {repeater: hubs})
        change.cleared = True
        return change

    async def undo(self, user: str) -> Change:
        """Undo the user's last change while it is fresh, planned against the links now.

        Refused when a repeater or partner hub the change moved is no longer in
        the hubs it left it in, or has dialed another node: someone has moved
        it since. Links it made that are gone are not dropped again, nor
        dropped links that are back made again.
        Asks first when it would leave a repeater in no hub. Carrying it out
        uses it up.
        """
        kept = self._undo.get(user)
        if kept is None or self.clock() > kept[0]:
            raise VerbError("there is nothing to undo")
        done = kept[1]
        hubs_now = {}
        for moved, expected in done.hubs_after.items():
            links = await self._links(moved)
            hubs_now[moved] = self._hubs_in(links)
            known = {link.b for link in (*done.made, *done.dropped)}
            elsewhere = [other for other in self.dialed_out(moved, links)
                         if done.cleared and moved == done.node and other not in known]
            if set(hubs_now[moved]) != expected or elsewhere:
                where = ", ".join(self.name(other) for other in dict.fromkeys([*hubs_now[moved], *elsewhere])) or "no hub"
                raise VerbError(f"{self.name(moved)} has changed since (now in {where}), so it was not undone")
        add = [link for link in done.dropped if not await self._linked(link)]
        drop = [link for link in done.made if await self._linked(link)]
        if not add and not drop:
            raise VerbError("there is nothing left to undo")
        message = f"Undid: {done.message[0].lower()}{done.message[1:]}"
        change = self._change(done.node, done.target, message, add, drop, hubs_before=hubs_now)
        stranded = [repeater for repeater, hubs in hubs_now.items()
                    if repeater in self.repeaters and hubs and not change.hubs_after.get(repeater, hubs)]
        if stranded:
            change.confirm = f"Undo leaves {self.name(stranded[0])} in no hub. Undo anyway?"
        change.touches |= done.touches
        change.undoable = False
        return change

    # ---- carrying a change out ----

    async def carry_out(self, change: Change, user: str) -> Outcome:
        """Send a planned change for ``user``; a success becomes that user's Undo, replacing the last.

        Raises VerbError while another change to one of its nodes is still running.
        """
        busy = sorted(self._busy & change.touches, key=list(self.roles).index)
        if busy:
            raise VerbError(f"a change to {self.name(busy[0])} is still running")
        self._busy |= change.touches
        try:
            outcome = await self._send_change(change)
        finally:
            self._busy -= change.touches
        self._undo.pop(user, None)
        if outcome.ok and change.undoable:
            self._undo[user] = (self.clock() + UNDO_KEEP, change)
        return outcome

    async def _send(self, step: Step, sent: list[str]) -> str:
        """Asterisk's error for the command, or "" when it was accepted."""
        command = step.command
        sent.append(command)
        try:
            reply = await self.run(command, step.local)
        except AmiError as exc:
            return str(exc) or "Asterisk did not answer"
        first = reply.strip().splitlines()[0] if reply.strip() else ""
        return first[7:] or "command was rejected" if first.startswith("Error: ") else ""

    async def _comes_up(self, step: Step) -> bool:
        """Whether the link a connect step made is established within ``confirm_seconds``."""
        deadline = self.clock() + self.confirm_seconds
        while True:
            try:
                if is_established(_conns(await self.read(step.local)).get(step.remote)):
                    return True
            except AmiError:
                pass
            if self.clock() >= deadline:
                return False
            await asyncio.sleep(self.confirm_poll)

    async def _send_change(self, change: Change) -> Outcome:
        sent: list[str] = []
        made: list[Step] = []

        async def take_back() -> None:
            # A permanent link keeps redialing, so take it back rather than let it land later.
            for step in made:
                await self._send(Step(step.local, step.remote, 11), sent)

        for step in change.connects:
            error = await self._send(step, sent)
            if error:
                await take_back()
                return Outcome(False, change.message, sent, f"{self.name(step.local)} refused the link: {error}. Nothing was dropped.")
            made.append(step)
            if step.wait and not await self._comes_up(step):
                await take_back()
                return Outcome(False, change.message, sent,
                               f"The link from {self.name(step.local)} to {self.name(step.remote)} did not come up "
                               f"within {self.confirm_seconds:.0f} s. It was cancelled and nothing was dropped.")
        for step in change.drops:
            error = await self._send(step, sent)
            if error:
                kept = " The new link is up, so it is now on both." if change.connects else ""
                return Outcome(False, change.message, sent,
                               f"{self.name(step.local)} could not drop {self.name(step.remote)}: {error}.{kept}")
        return Outcome(True, change.message, sent)
