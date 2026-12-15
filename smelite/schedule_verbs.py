"""Fork feature (scheduled verbs, arakasi1/sm-elite#147): Move and Remove from hub on the schedule, and links read back.

Only on sites with node roles. A scheduled Move or Remove from hub is the same
change the buttons make, planned and carried out by ``Verbs``. Nobody is there
to answer the question a button would ask, so saving the action answers it, and
the change never becomes anyone's Undo.

Every scheduled link change reads the node's links first: when they are already
as it would leave them, mode included, it sends nothing. app_rpt would announce
"already connected" on the air. Afterwards it reads them back until they are as
asked, so the result says what happened, not only that Asterisk took the command.

A result starts with "skipped" or "failed" when the change wasn't made, as
``Engine.run_scheduled`` expects.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable, Mapping

from .ami import AmiError
from .auth import User
from .commands import NODE_RE
from .network import is_established
from .schedule import VERB_ACTIONS, Job
from .verbs import VerbError, Verbs

IN_PLACE = "already in place, nothing sent"
# The mode a snapshot shows for a link each action makes. app_rpt lists a local monitor link as transceive
# (only monitor has a letter of its own), so one can't be told to be in place, or confirmed beyond being up.
MODES = {"connect": {"Transceive"}, "monitor": {"Monitor"}, "local_monitor": {"Local Monitor", "Transceive"}}


# ---- what may be scheduled, and by whom ----

def nodes_for(verbs: Verbs, action: str, nodes: Iterable[str]) -> list[str]:
    """Which of ``nodes`` a verb can be scheduled on: Move on repeaters and partner hubs, Remove on those and hubs."""
    return [node for node in nodes if node in verbs.repeaters or node in verbs.partner_hubs
            or (action == "remove" and node in verbs.hubs)]


def check(verbs: Verbs, job: Job) -> None:
    """Refuse a Move or Remove from hub that could never be made; what is linked now doesn't matter yet."""
    if job.action == "move":
        verbs.check_move(job.node, job.target)
    elif job.action == "remove":
        verbs.check_remove(*_ends(verbs, job))


def refused_node(user: User, job: Job, ours: Iterable[str]) -> str:
    """The node that keeps ``user`` from a scheduled Move or Remove, as from the buttons; "" when they may.

    Both ends count when both are ``ours``. The hubs a Move takes the node out of
    are known only when it runs, and checked then.
    """
    if job.action not in VERB_ACTIONS:
        return ""
    return next((node for node in (job.node, job.target) if node in ours and not user.can_command(node)), "")


def _ends(verbs: Verbs, job: Job) -> tuple[str, str]:
    """The hub and the node of a Remove from hub: it can be set on either, the hub's card or the repeater's tile."""
    return (job.node, job.target) if job.node in verbs.hubs else (job.target, job.node)


# ---- running one ----

async def run_verb(verbs: Verbs, job: Job, users: Iterable[User]) -> str:
    """Carry out a scheduled Move or Remove from hub, when ``users`` may act on every node it touches; the result."""
    if job.action == "move":
        async def done() -> bool:
            return await verbs.already_moved(job.node, job.target)

        plan = verbs.move
        ends = (job.node, job.target)
    else:
        hub, node = _ends(verbs, job)

        async def done() -> bool:
            return node not in await verbs.answering(hub)

        plan = verbs.remove
        ends = (hub, node)
    try:
        if await done():
            return IN_PLACE
        change = await plan(*ends)
        for user in users:
            barred = sorted(node for node in change.touches if not user.can_command(node))
            if barred:
                return f"skipped: {user.name} may not control {barred[0]}"
        outcome = await verbs.carry_out(change, job.owner, undo=False)
    except (VerbError, AmiError) as exc:
        return f"failed: {exc}"
    sent = " · ".join(outcome.commands)
    if not outcome.ok:
        return f"failed: {outcome.error} · {sent}"
    settled, why = await _settles(verbs, done)
    if not settled:
        return f"failed: sent, but reading the links back, {why or 'nothing had changed'} · {sent}"
    return f"{outcome.message} · {sent}"


async def _settles(verbs: Verbs, done: Callable[[], Awaitable[bool]]) -> tuple[bool, str]:
    """Wait up to ``confirm_seconds`` for ``done``; whether it came, and the last reason it gave when it didn't."""
    deadline = verbs.clock() + verbs.confirm_seconds
    while True:
        why = ""
        try:
            if await done():
                return True, ""
        except (VerbError, AmiError) as exc:
            why = str(exc)
        if verbs.clock() >= deadline:
            return False, why
        await asyncio.sleep(verbs.confirm_poll)


# ---- link actions, read back ----

def _unlike(verbs: Verbs, job: Job, conns: Mapping[str, Mapping]) -> str:
    """How a node's links differ from what its link action asks for; "" when they are as asked."""
    name = verbs.name(job.node)
    if job.action == "disconnect_all":
        # app_rpt's code 6 leaves app clients on: their names aren't node numbers.
        left = [verbs.name(other) for other in conns if NODE_RE.fullmatch(other)]
        return f"{name} is still linked to {' and '.join(left)}" if left else ""
    conn, target = conns.get(job.target), verbs.name(job.target)
    if job.action == "disconnect":
        return f"{name} is still linked to {target}" if conn else ""
    if not conn:
        return f"{name} isn't linked to {target}"
    if not is_established(conn):
        return f"{name} is still connecting to {target}"
    mode = conn.get("mode") or "Transceive"
    return "" if mode in MODES[job.action] else f"{name} is linked to {target}, but in {mode} mode"


async def run_link(verbs: Verbs, job: Job, command: str) -> str:
    """Send a link action's ``command`` unless its links are already as asked, and read them back; the result.

    A node whose links can't be read gets the command anyway, and the result says it wasn't checked.
    """
    async def unlike() -> str:
        return _unlike(verbs, job, await verbs.answering(job.node))

    try:
        # A local monitor link isn't told apart from a transceive one, so it's always sent.
        if job.action != "local_monitor" and not await unlike():
            return IN_PLACE
    except VerbError:
        pass
    reply = (await verbs.run(command, job.node)).strip()
    first = reply.splitlines()[0] if reply else "OK"
    if first.startswith("Error: "):
        return "failed: " + first[7:]
    why = ""

    async def done() -> bool:
        nonlocal why
        why = await unlike()
        return not why

    settled, unread = await _settles(verbs, done)
    if not settled and not unread:
        return f"failed: sent, but reading the links back, {why} · {command}"
    return f"ran {command} ({first})" + (f", but {unread}" if unread else "")
