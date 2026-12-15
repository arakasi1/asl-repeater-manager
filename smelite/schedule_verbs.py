"""Fork feature (scheduled verbs, arakasi1/sm-elite#147): Link to and Remove from hub on the schedule, and links read back.

Only on sites with node roles. A scheduled Link to (``move``) or Remove from hub is the same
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
from .verbs import BUSY_SECONDS, Change, VerbError, Verbs, refused

IN_PLACE = "already in place, nothing sent"
# The mode a snapshot shows for a link each action makes. app_rpt lists a local monitor link as transceive
# (only monitor has a letter of its own), so one can't be told to be in place, or confirmed beyond being up.
MODES = {"connect": {"Transceive"}, "monitor": {"Monitor"}, "local_monitor": {"Local Monitor", "Transceive"}}


# ---- what may be scheduled, and by whom ----

def nodes_for(verbs: Verbs, action: str, nodes: Iterable[str]) -> list[str]:
    """Which of ``nodes`` a verb can be scheduled on: Link to on repeaters and partner hubs, Remove on those and hubs."""
    return [node for node in nodes if node in verbs.repeaters or node in verbs.partner_hubs
            or (action == "remove" and node in verbs.hubs)]


def check(verbs: Verbs, job: Job) -> set[str]:
    """Our nodes that a Link to or Remove from hub acts on, for the permission check when one is scheduled or run.

    Refuses one that could never be made; what is linked now doesn't matter
    yet. The hubs a Link to takes the node out of are known only when it runs, and
    checked then. None for any other action.
    """
    if job.action not in VERB_ACTIONS:
        return set()
    ends = verbs.check_move(job.node, job.target) if job.action == "move" else verbs.check_remove(*_ends(verbs, job))
    return set(ends) & set(verbs.roles)


def _ends(verbs: Verbs, job: Job) -> tuple[str, str]:
    """The hub and the node of a Remove from hub: it can be set on either, the hub's card or the repeater's tile."""
    return (job.node, job.target) if job.node in verbs.hubs else (job.target, job.node)


# ---- running one ----

class _Settled(Exception):
    """Nothing is to be sent, with the result that says why."""


async def run_verb(verbs: Verbs, job: Job, users: Iterable[User], wait: float = BUSY_SECONDS) -> str:
    """Carry out a scheduled Link to or Remove from hub, when ``users`` may act on every node it touches; the result.

    While another change to one of those nodes runs, it waits its turn for up to
    ``wait`` seconds, and then goes by the links there are.
    """
    if job.action == "move":
        async def done() -> bool:
            return await verbs.already_moved(job.node, job.target)

        plan = verbs.move
        ends = (job.node, job.target)
    else:
        hub, node = _ends(verbs, job)

        async def done() -> bool:
            return await verbs.are_apart(hub, node)

        plan = verbs.remove
        ends = (hub, node)

    def check_users(nodes: Iterable[str]) -> None:
        for user in users:
            if barred := refused(user, nodes):
                raise _Settled(f"skipped: {user.name} may not control {barred}")

    async def agreed() -> Change:
        check_users(check(verbs, job))
        if await done():
            raise _Settled(IN_PLACE)
        change = await plan(*ends)
        check_users(change.touches)
        return change

    try:
        outcome = await verbs.carry_out(agreed, job.owner, undo=False, wait=wait)
    except _Settled as settled:
        return str(settled)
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
