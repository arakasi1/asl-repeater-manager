"""Who can connect on several hubs at once (fork feature, arakasi1/sm-elite#155).

``/api/access`` reads and changes one node's lists, on every site. These routes
do it on any number of the site's hubs: GET shows the lists of every hub the
account may control, and POST adds an entry, changes its comment or removes it
on the hubs picked. Each hub has its own outcome, so POST answers 200 with a
result per hub and writes the action log itself, one line per hub. What
``/api/access`` answers after its change is here too (``change_reply``).

``server.create_app`` calls ``add_routes``. This module imports server.py, never
the other way round at import time.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

from aiohttp import web

from . import access
from .actions import DONE, FAILED, REFUSED
from .ami import AmiError, AmiNotSent, AmiRejected
from .commands import NODE_RE, action_command
from .server import AUDIT_LABELS, _access_node, _access_role, _check_operators_change, _is_hub, _json, _log, _require

if TYPE_CHECKING:
    from .auth import User
    from .monitor import Engine

log = logging.getLogger("smelite")

# How long the overview waits for a hub; its Asterisk gets 8 seconds to answer everything else.
READ_WAIT = 3.0
ACTIONS = ("add", "change", "remove")
# A hub's outcome, and what the action log calls it. "already" needed nothing, "skipped" is a hub the change doesn't
# fit, "failed" a hub that said no, and "unanswered" one that didn't answer.
RESULTS = {"done": DONE, "already": DONE, "skipped": REFUSED, "refused": REFUSED, "failed": FAILED, "unanswered": FAILED}


@dataclass(frozen=True)
class Outcome:
    state: str
    why: str = ""


@dataclass(frozen=True)
class Change:
    """One entry to add, change or remove, the same on every hub."""

    action: str
    which: str  # access.LISTS
    target: str
    comment: str  # as stored; "" keeps the one an entry already there has
    agreed: frozenset[str]  # the hubs whose allow list the person agreed to turn on or off

    @property
    def list_name(self) -> str:
        return self.which.replace("list", " list")


def _hub_user(request: web.Request) -> User:
    """The operator asking; hubs don't exist without roles."""
    if not request.app["engine"].settings.has_roles():
        raise web.HTTPNotFound(text=json.dumps({"error": "no hub network is configured"}), content_type="application/json")
    user = _require(request, "operator")
    if user is None:
        raise web.HTTPUnauthorized(text=json.dumps({"error": "operator required"}), content_type="application/json")
    return user


def _site_hubs(engine: Engine) -> list[str]:
    return [node for node in engine.settings.display_order() if _is_hub(engine, node)]


def _linked(engine: Engine, hub: str) -> list[str]:
    """The nodes linked to the hub; app_rpt can't drop an app user, who shows by callsign."""
    conns = (engine.hub.snapshots.get(hub) or {}).get("conns", [])
    return [number for conn in conns if NODE_RE.fullmatch(number := str(conn.get("node")))]


async def _overview(engine: Engine, hub: str) -> dict:
    try:
        lists = await engine.access_lists(hub, strict=True)
    except (AmiError, ValueError) as exc:
        return {"node": hub, "error": str(exc)}
    return {"node": hub, "allow": lists["allowlist"], "deny": lists["denylist"], "links": _linked(engine, hub)}


# Reads that outlived their overview. asyncio keeps only weak references to tasks.
_late: set[asyncio.Task] = set()


async def access_hubs_get(request: web.Request) -> web.Response:
    """The lists of each hub the account may control; one that didn't answer in time has ``error`` instead."""
    engine: Engine = request.app["engine"]
    user = _hub_user(request)
    reads = {hub: asyncio.create_task(_overview(engine, hub)) for hub in _site_hubs(engine) if user.can_command(hub)}
    if reads:
        _done, late = await asyncio.wait(reads.values(), timeout=READ_WAIT)
        # Left to end by themselves: cancelling one would close the connection that polling shares.
        for task in late:
            _late.add(task)
            task.add_done_callback(_late.discard)
    return web.json_response({"hubs": [task.result() if task.done() else {"node": hub, "error": "no answer yet"}
                                       for hub, task in reads.items()]})


def _numbers(value: object, what: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) and NODE_RE.fullmatch(item) for item in value):
        raise ValueError(f"{what} must be a list of node numbers")
    return list(dict.fromkeys(value))


def _read_change(body: dict) -> Change:
    action = str(body.get("action") or "add")
    if action not in ACTIONS:
        raise ValueError("action must be add, change or remove")
    comment = str(body.get("comment") or "")
    stored = access.stored_comment(comment)
    # A removal names the entry as it is stored, which by hand may be in lower case.
    target = str(body.get("target") or "").strip()
    entry = access.entry(target)
    return Change(
        action=action,
        which=access._list(body.get("list") or ""),
        target=target if action == "remove" else entry,
        comment=stored if comment.strip() or action == "change" else "",
        agreed=frozenset(_numbers(body.get("agreed") or [], "agreed")),
    )


def _comment_on(lists: dict, change: Change) -> str | None:
    """The entry's comment on a hub with these lists, or None when it isn't on the list."""
    return next((row["comment"] for row in lists[change.which] if row["node"] == change.target), None)


async def _write(engine: Engine, hub: str, change: Change) -> None:
    """Make the change, and raise AmiError unless the hub's list shows it afterwards."""
    adds = change.action != "remove"
    lost: AmiError | None = None
    try:
        await engine.access_change(hub, change.which, change.target, change.comment, adds)
    except (AmiNotSent, AmiRejected):
        raise
    except AmiError as exc:
        lost = exc  # It may have been carried out all the same.
    try:
        now = _comment_on(await engine.access_lists(hub, strict=True), change)
    except AmiError:
        if lost is None:
            return  # The hub said yes.
        raise AmiError(f"{lost}; the change may or may not have been made") from lost
    if now != (access.stored_comment(change.comment) if adds else None):
        raise lost or AmiRejected("the hub said yes, but its list doesn't show the change")


async def _change_hub(request: web.Request, hub: str, change: Change) -> Outcome:
    """Make the change on one hub, under its lock from the check to the write."""
    engine: Engine = request.app["engine"]
    if not _is_hub(engine, hub):
        return Outcome("refused", "not one of this site's hubs")
    user = _access_node(request, hub, _access_role(engine, hub, change.which))
    if change.action == "add" and change.target == hub:
        return Outcome("skipped", "a node cannot be listed against itself")
    async with engine.access_locks[hub]:
        lists = await engine.access_lists(hub, strict=True)
        has = _comment_on(lists, change)
        if change.action == "remove" and has is None:
            return Outcome("already", f"it was not on this hub's {change.list_name}")
        if change.action == "change" and has is None:  # Never added by a change: that would let it in, or shut others out.
            return Outcome("skipped", f"it is not on this hub's {change.list_name}")
        if change.action != "remove" and has is not None and change.comment in {"", has}:
            return Outcome("already")
        if change.action != "change" and not user.allows("admin"):
            await _check_operators_change(engine, hub, change.target, change.action == "add", lists)
        if hub not in change.agreed and (turned := _turns(lists, change)):
            return Outcome("refused", turned)
        await _write(engine, hub, change)
    return Outcome("done")


def _turns(lists: dict, change: Change) -> str:
    """Why the person has to agree first: the change turns the hub's allow list on or off. "" when it doesn't."""
    if change.which != "allowlist":
        return ""
    if change.action == "add" and not lists["allowlist"]:
        return "its allow list is empty, so this first entry would shut out every other node; nothing was changed"
    if change.action == "remove" and len(lists["allowlist"]) == 1:
        return "this is its allow list's last entry, and without it any node can connect; nothing was changed"
    return ""


async def _outcome(request: web.Request, hub: str, change: Change) -> Outcome:
    """``_change_hub``, with whatever stops it told as the hub's outcome, so the other hubs still get theirs."""
    try:
        return await _change_hub(request, hub, change)
    except web.HTTPException as exc:
        return Outcome("refused", str(json.loads(exc.text or "{}").get("error") or exc.reason))
    except AmiRejected as exc:
        return Outcome("failed", str(exc).removeprefix("Error:").strip())
    except AmiError as exc:
        return Outcome("unanswered", str(exc))
    except ValueError as exc:
        return Outcome("refused", str(exc))
    except Exception:
        log.exception("access lists: could not change %s", hub)
        return Outcome("failed", "server error")


@dataclass(frozen=True)
class Dropped:
    """What came of disconnecting a denied node."""

    answer: str = ""  # Asterisk's, when it did it
    why: str = ""  # the reason when it didn't

    @property
    def result(self) -> str:
        return FAILED if self.why else DONE

    def told(self) -> dict[str, str]:
        """How it went, as both routes answer it."""
        return {"disconnect": self.result, "disconnect_why": self.why}


async def drop_denied(request: web.Request, local: str, target: str) -> Dropped | None:
    """Disconnect a node just denied, and log how that went; None when it isn't linked.

    The deny stands whatever comes of it, so nothing is raised for a command that is refused or gets no answer.
    """
    engine: Engine = request.app["engine"]
    if target not in _linked(engine, local):
        return None
    try:
        answer = await engine.run_command(action_command("disconnect", local, target), local)
        dropped = Dropped(why=answer[6:].strip()) if answer.startswith("Error:") else Dropped(answer)
    except (AmiError, ValueError) as exc:
        dropped = Dropped(why=str(exc) or "no answer")
    detail = " · ".join(filter(None, ["denied while linked", dropped.why]))
    _log(request, "disconnect", node=local, target=target, detail=detail, result=dropped.result)
    return dropped


async def change_reply(request: web.Request, local: str, target: str, drop: bool) -> dict:
    """What ``/api/access`` answers once its change is made and logged; ``drop`` disconnects the node just denied.

    Lists that can't be read again are left out, not shown as empty, and the answer says that the change is saved. They
    are read first: an Asterisk that doesn't answer the disconnect wouldn't answer that either.
    """
    reply: dict = {"node": local}
    try:
        lists = await request.app["engine"].access_lists(local, strict=True)
        reply |= {"allow": lists["allowlist"], "deny": lists["denylist"]}
    except (AmiError, ValueError) as exc:
        reply |= {"saved": True, "lists_why": str(exc)}
    dropped = await drop_denied(request, local, target) if drop else None
    reply["detail"] = dropped.answer if dropped else ""
    if dropped and (dropped.why or "saved" in reply):  # one that worked answers as it always has
        reply |= dropped.told()
    return reply


async def access_hubs_post(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    _hub_user(request)
    body = await _json(request)
    hubs = _numbers(body.get("nodes"), "nodes")
    # Each one gets a line in the action log, so no more than the site has nodes.
    if not 1 <= len(hubs) <= len(engine.settings.monitored_ids()):
        raise ValueError("pick one or more of this site's hubs")
    change = _read_change(body)
    results = []
    # One after the other: never two hubs' locks at once. Nothing is raised past here, or guard would log a line too.
    for hub in hubs:
        outcome = await _outcome(request, hub, change)
        said = change.comment if change.action != "remove" else ""
        _log(request, _label(body), node=hub, target=change.target,
             detail=said if outcome.state == "done" else outcome.why or "already listed", result=RESULTS[outcome.state])
        row = {"node": hub, "state": outcome.state, "why": outcome.why}
        if change.action == "add" and change.which == "denylist" and body.get("disconnect") and RESULTS[outcome.state] == DONE:
            if dropped := await drop_denied(request, hub, change.target):
                row |= dropped.told()
        results.append(row)
    return web.json_response({"results": results})


def _label(body: dict) -> str:
    """The action's name in the log; ``/api/access`` has the same for add and remove."""
    action = str(body.get("action") or "add")
    return f"{access.log_name(body.get('list'))} {action if action in ACTIONS else 'change'}"


# What ``guard`` logs a request it refused as a whole by.
AUDIT_LABELS |= {access_hubs_post: _label}


def add_routes(app: web.Application) -> None:
    """Answer the dialog's calls."""
    app.router.add_get("/api/access/hubs", access_hubs_get)
    app.router.add_post("/api/access/hubs", access_hubs_post)
