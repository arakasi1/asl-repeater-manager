"""The Scheduled links dialog's side of the server (fork feature, #148).

What is saved is checked in scheduled_links.py, and may only be what the same
person could do with Link to; scheduled_links_runner.py carries it out.

``server.create_app`` calls ``add_routes``. This module imports server.py, never
the other way round at import time.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from typing import TYPE_CHECKING

from aiohttp import web

from . import link_alerts, scheduled_links
from .commands import NODE_RE
from .schedule import TIME_RE
from .scheduled_links import Run, ScheduledLink
from .server import AUDIT_LABELS, _access_node, _json, _log, _refuse_nodes, _require
from .sounds import SoundError
from .verbs import VerbError, refused

if TYPE_CHECKING:
    from .auth import User
    from .monitor import Engine


KEEPS = " · keeps the bridge in"


def _linker(request: web.Request) -> User:
    """The operator asking; scheduled links don't exist without roles."""
    engine: Engine = request.app["engine"]
    if not engine.settings.has_roles():
        raise web.HTTPNotFound(text=json.dumps({"error": "no hub network is configured"}), content_type="application/json")
    if engine.scheduled_links is None:
        raise web.HTTPServiceUnavailable(text=json.dumps({"error": "scheduling is not available"}), content_type="application/json")
    user = _require(request, "operator")
    if user is None:
        raise web.HTTPUnauthorized(text=json.dumps({"error": "operator required"}), content_type="application/json")
    return user


def _may_schedule(engine: Engine, user: User | None, node: str, target: str) -> bool:
    """Whether Link to would let this user take ``node`` to ``target``."""
    try:
        return user is not None and not refused(user, engine.verbs.allows(node, target))
    except VerbError:
        return False


def _run_payload(engine: Engine, user: User, run: Run) -> dict:
    """A run in progress for the list. ``may_end`` is whether End now is offered on it; the server looks again as it is used."""
    runner = engine.link_runner
    moved = runner.has_moved(run)
    may_end = not moved and not runner.end_refusal(run) and _may_schedule(engine, user, run.node, run.target)
    return {**run.as_dict(), "moved": moved, "may_end": may_end}


def _link_payload(engine: Engine, user: User, link: ScheduledLink) -> dict:
    return {**link.as_dict(engine.clock()), "waiting": engine.link_runner.waits_for(link), "editable": user.allows("admin") or _may_schedule(engine, user, link.node, link.target)}


async def scheduled_links_get(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    user = _linker(request)
    # The links of the nodes this user may control, whichever end they are; every link for an admin.
    def shown(item: ScheduledLink | Run) -> bool:
        return user.allows("admin") or user.can_command(item.node) or user.can_command(item.target)

    now = datetime.fromtimestamp(engine.clock()).astimezone()
    return web.json_response({
        "links": [_link_payload(engine, user, link) for link in engine.scheduled_links.links() if shown(link)],
        "running": [_run_payload(engine, user, run) for run in engine.scheduled_links.under_way() if shown(run)],
        "nodes": [node for node in engine.settings.display_order()
                  if user.can_command(node) and engine.settings.node_info(node).role in ("hub", "repeater", "bridge")],
        # The bridges a hub's link may keep in (#319), only on a site with one.
        **({"bridges": sorted(engine.verbs.bridges)} if engine.bridge_watch is not None else {}),
        "timezone": now.tzname() or "",
        "now": now.strftime("%H:%M"),
        "weekday": now.weekday(),
        "today": now.strftime("%Y-%m-%d"),
        # What the page sends back once it shows this list (schedule_flags.py).
        **({"flags_upto": engine.schedule.flags.newest()} if engine.schedule is not None else {}),
    })


def _scheduled_link(request: web.Request) -> ScheduledLink:
    """The scheduled link a request names, when this user could have made it. An admin may act on any."""
    engine: Engine = request.app["engine"]
    user = _linker(request)
    try:
        link = engine.scheduled_links.get(int(request.match_info["id"]))
    except OverflowError:  # more than SQLite holds (#341)
        link = None
    except ValueError as exc:
        raise ValueError("unknown scheduled link") from exc
    if link is None:
        raise web.HTTPNotFound(text=json.dumps({"error": "that scheduled link is gone"}), content_type="application/json")
    if not user.allows("admin") and not _may_schedule(engine, user, link.node, link.target):
        raise web.HTTPForbidden(text=json.dumps({"error": "not allowed on this node"}), content_type="application/json")
    return link


def _check_rights(request: web.Request, link: ScheduledLink) -> None:
    """The person asking must be able to make this link themselves, whoever its owner is, an admin kept to some nodes
    included. With the right to play on the node, as for the sounds API. A hub's that keeps bridges in could keep any bridge
    of the site by the time it runs, so it takes the right to control them all; a bridge's own keeps only that one."""
    verbs = request.app["engine"].verbs
    user = _access_node(request, link.node, "operator")
    _refuse_nodes(user, verbs.allows(link.node, link.target))
    if link.keep_in and link.node not in verbs.bridges and (bridge := refused(user, verbs.bridges)):
        raise web.HTTPForbidden(text=json.dumps({"error": f"you may not control {verbs.name(bridge)}, so you can't have it "
                                                          "kept in"}), content_type="application/json")


def _keeps_in(engine: Engine, body: dict, link: ScheduledLink, old: ScheduledLink | None) -> bool:
    """Whether the link being saved keeps bridges in: as the request says, or as the ``old`` one did when it doesn't. Not
    when that was a hub's and this is a bridge's own, or the other way round: it means something else there (#321)."""
    own = link.node in engine.verbs.bridges
    can = engine.bridge_watch is not None and (own or link.node in engine.verbs.hubs)
    if "keep_in" not in body:
        return can and old is not None and old.keep_in and own == (old.node in engine.verbs.bridges)
    if body["keep_in"] is True and not can:
        raise ValueError("only a scheduled link of a hub or of a bridge can keep a bridge in, on a site that has one")
    return body["keep_in"] is True


def _check_scheduled_link(request: web.Request, link: ScheduledLink, now: float, old: ScheduledLink | None = None) -> None:
    """Every check a link passes before it is turned on, by saving or resuming it. Cleans it, and refuses one that would
    fight another one. ``old`` is the link before an edit.

    Nothing may be awaited between this and storing the link, or another one could be saved meanwhile.
    """
    engine: Engine = request.app["engine"]
    _check_rights(request, link)
    scheduled_links.validate(
        link,
        others=[other for other in engine.scheduled_links.links() if other.id != link.id],
        runs=engine.scheduled_links.under_way(),
        verbs=engine.verbs,
        now=now,
        today=date.fromtimestamp(now),
        old=old,
    )


async def scheduled_links_alerts(request: web.Request) -> web.Response:
    """What a link with the form's name, nodes and start would say, and what its node can play."""
    engine: Engine = request.app["engine"]
    _linker(request)
    name, node, target, start = (str(request.query.get(key) or "").strip() for key in ("name", "node", "target", "start"))
    # An alert is a play, so the same right as for the sounds API.
    _access_node(request, node, "operator")
    offer = await engine.link_alerts.offer(node)
    words = engine.alert_words
    link = link_alerts.LinkForm(scheduled_links.clean_name(name), node, target if NODE_RE.fullmatch(target) else "",
                                start if TIME_RE.fullmatch(start) else "")

    def standard(which: str) -> str:
        forms = words.standard(which, link)
        return (link_alerts.fitted(forms, offer.max_chars, engine.words.said) if offer.max_chars
                else link_alerts.within(forms, words.max_chars))

    return web.json_response({
        "alerts": [{"which": which, "title": link_alerts.TITLES[which], "text": standard(which)}
                   for which in link_alerts.alerts_of(node, engine.verbs)],
        "lead_seconds": engine.settings.alert_lead_minutes * 60,
        "repeater": node in engine.verbs.repeaters,
        "why": offer.why,
        "no_speech": offer.no_speech,
        "no_sounds": offer.no_sounds,
        "sounds": [sound for sound, seconds in offer.sounds.items()
                   if seconds is not None and seconds <= link_alerts.MAX_SECONDS],
        # What the page shows someone's own words with, before they are saved (#201).
        "wording": words.page(link),
        "max_chars": min(engine.sounds.max_chars, offer.max_chars or engine.sounds.max_chars),
    })


async def _link_from_body(request: web.Request, *, edits: bool = False) -> tuple[ScheduledLink, ScheduledLink | None, float]:
    """A scheduled link from the request, owned by the user saving it, and checked at the time given with it.

    With ``edits`` it changes the one the request names, given too. Alerts, and whether to keep bridges in, stay as they
    are there when the request doesn't name them.
    """
    engine: Engine = request.app["engine"]
    user = _linker(request)
    body = await _json(request)
    old = _scheduled_link(request) if edits else None
    days = body.get("days")
    link = ScheduledLink(
        name=str(body.get("name") or ""),
        node=str(body.get("node") or "").strip(),
        target=str(body.get("target") or "").strip(),
        start=str(body.get("start") or "").strip(),
        end=str(body.get("end") or "").strip(),
        days=days if isinstance(days, list) else [],
        owner=user.name,
        date=str(body.get("date") or ""),
        id=old.id if old else None,
    )
    bridge = link.node in engine.verbs.bridges
    if "alerts" in body and not bridge:
        _check_rights(request, link)
        offer = await engine.link_alerts.offer(link.node)  # a gate can take a while to say
        old = _scheduled_link(request) if edits else None
        sounds = dict(offer.sounds)
        if old and old.node == link.node and (offer.why or offer.no_sounds):
            # Its sounds can't be listed now, so an edit of something else may leave the ones that are set.
            sounds |= {say.sound: 0.0 for say in old.alerts.values() if say.sound}
    link.keep_in = _keeps_in(engine, body, link, old)
    now = engine.clock()
    _check_scheduled_link(request, link, now, old)
    if bridge:
        link.alerts = link_alerts.none_for_a_bridge(body.get("alerts"), engine.verbs.name(link.node))
    elif "alerts" in body:
        link.alerts = link_alerts.from_page(body["alerts"], link, engine.alert_words, sounds=sounds, gate_chars=offer.max_chars)
        # Fork feature (message wording): a message that can't be said on the node is refused now, not when it is due.
        for which, say in link.alerts.items():
            if say.sound and engine.messages is not None:
                try:
                    engine.messages.on(link.node, say.sound)
                except SoundError as exc:
                    raise ValueError(f"{link_alerts.TITLES[which]}: {exc}") from exc
    elif old:
        link.alerts = old.alerts
    return link, old, now


async def _link_reply(request: web.Request, link_id: int) -> web.Response:
    """Answer with a link that was just saved, once every open page has the hubs' next ones."""
    engine: Engine = request.app["engine"]
    link = _link_payload(engine, request["user"], engine.scheduled_links.get(link_id))
    await engine.publish_next_links()
    return web.json_response({"link": link})


async def scheduled_links_add(request: web.Request) -> web.Response:
    link, _old, now = await _link_from_body(request)
    request.app["engine"].scheduled_links.add(link, now)
    _log(request, "add scheduled link", node=link.node, target=link.target, detail=f"{link.name} · {link.when()}" + (KEEPS if link.keep_in else ""))
    return await _link_reply(request, link.id)


async def scheduled_links_edit(request: web.Request) -> web.Response:
    link, old, now = await _link_from_body(request, edits=True)
    request.app["engine"].scheduled_links.update(link, now)
    _log(request, "edit scheduled link", node=link.node, target=link.target,
         detail=f"was {old.name} · {old.node} to {old.target} · {old.when()}; now {link.name} · {link.when()}"
         + (" · its waiting start was dropped" if old.waiting and not link.keeps_waiting(old, now) else "")
         + (" · alerts changed" if link.alerts != old.alerts else "")
         + ("" if link.keep_in == old.keep_in else KEEPS if link.keep_in else " · no longer keeps the bridge in"))
    return await _link_reply(request, link.id)


async def scheduled_links_pause(request: web.Request) -> web.Response:
    """Pause or resume. Resuming takes the rights to save it, and since it runs as its owner again, the owner's too.

    Pausing sends nothing, even during a run: that one still ends on time.
    """
    engine: Engine = request.app["engine"]
    _linker(request)
    body = await _json(request)
    link, now = _scheduled_link(request), engine.clock()
    enabled = bool(body.get("enabled"))
    if enabled:
        _check_scheduled_link(request, link, now)
        if not _may_schedule(engine, engine.auth.get_user(link.owner), link.node, link.target):
            raise ValueError(f"{link.owner} may no longer link these nodes. Edit it to make it yours")
    engine.scheduled_links.set_enabled(link.id, enabled, now)
    _log(request, _pause_label(body), node=link.node, target=link.target, detail=f"{link.name} · {link.when()}")
    return await _link_reply(request, link.id)


async def scheduled_links_remove(request: web.Request) -> web.Response:
    link = _scheduled_link(request)
    request.app["engine"].scheduled_links.delete(link.id)
    _log(request, "remove scheduled link", node=link.node, target=link.target, detail=f"{link.name} · {link.when()}")
    await request.app["engine"].publish_next_links()
    return web.json_response({"ok": True})


async def scheduled_link_end_now(request: web.Request) -> web.Response:
    """End one run now, as its end time would (#360), after a question that the Yes carries back. The answer doesn't wait
    for the end: pages see how it goes, and the outcome goes where every end's does.

    Whoever may take the run's node to its target may end it, whoever its owner is. The links put back aren't checked,
    as at every end.
    """
    engine: Engine = request.app["engine"]
    user = _linker(request)
    body = await _json(request)
    runner = engine.link_runner
    run = next((run for run in engine.scheduled_links.under_way() if str(run.id) == request.match_info["id"]), None)
    if run is None:
        raise web.HTTPNotFound(text=json.dumps({"error": "that scheduled link is over already"}), content_type="application/json")
    if not _may_schedule(engine, user, run.node, run.target):
        raise web.HTTPForbidden(text=json.dumps({"error": "not allowed on this node"}), content_type="application/json")
    question = runner.end_question(run)
    if body.get("confirm") != question:
        if why := await runner.why_not_end(run):
            raise ValueError(why)
        return web.json_response({"ok": False, "confirm": question})
    await runner.end_now(run.id)
    _log(request, "end scheduled link", node=run.node, target=run.target, detail=run.name)
    return web.json_response({"ok": True, "message": f"Ending {run.name} now"})


def _pause_label(body: dict) -> str:
    return "resume scheduled link" if body.get("enabled") else "pause scheduled link"


ROUTES = (
    ("GET", "/api/scheduled-links", scheduled_links_get),
    ("GET", "/api/scheduled-links/alerts", scheduled_links_alerts),
    ("POST", "/api/scheduled-links", scheduled_links_add),
    ("PUT", "/api/scheduled-links/{id}", scheduled_links_edit),
    ("POST", "/api/scheduled-links/{id}", scheduled_links_pause),
    ("DELETE", "/api/scheduled-links/{id}", scheduled_links_remove),
    ("POST", "/api/scheduled-links/running/{id}/end", scheduled_link_end_now),
)
# What ``guard`` logs a refused or failed write by: the same name the handler logs when it succeeds.
AUDIT_LABELS |= {
    scheduled_links_add: "add scheduled link",
    scheduled_links_edit: "edit scheduled link",
    scheduled_links_pause: _pause_label,
    scheduled_links_remove: "remove scheduled link",
    scheduled_link_end_now: "end scheduled link",
}


def add_routes(app: web.Application) -> None:
    """Answer the dialog's calls."""
    for method, path, handler in ROUTES:
        app.router.add_route(method, path, handler)
