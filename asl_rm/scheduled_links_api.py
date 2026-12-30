"""The Scheduled links dialog's side of the server (fork feature, #148).

What is saved is checked in scheduled_links.py, and may only be what the same
person could do with Link to; scheduled_links_runner.py carries it out.

``server.create_app`` calls ``add_routes``. This module imports server.py, never
the other way round at import time.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Iterable
from datetime import date, datetime
from functools import partial
from typing import TYPE_CHECKING

from aiohttp import web

from . import link_alerts, scheduled_links
from .commands import NODE_RE
from .hub_schedule import behind_on_now
from .limited_view import public_link_name
from .schedule import TIME_RE, run_label
from .scheduled_links import ENDING, LEAVING, STARTING, WAITING, Run, ScheduledLink
from .scheduled_links_runner import END_AHEAD_HOURS, EndRefused
from .server import AUDIT_LABELS, _access_node, _json, _log, _refuse_nodes, _require, end_scheduled_link, ended_early
from .sounds import SoundError
from .verbs import VerbBusy, VerbError, listed, refused

if TYPE_CHECKING:
    from .auth import User
    from .monitor import Engine


KEEPS = " · keeps the bridge in"
OVER = "that scheduled link is over already"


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


def _may_end(engine: Engine, user: User, run: Run) -> bool:
    """Whether End now and Change end are offered on a run; the server looks again as one is used."""
    runner = engine.link_runner
    return not runner.has_moved(run) and not runner.end_refusal(run) and _may_schedule(engine, user, run.node, run.target)


def _run_payload(engine: Engine, user: User, run: Run) -> dict:
    """A run in progress for the list."""
    return {**run.as_dict(), "moved": engine.link_runner.has_moved(run), "may_end": _may_end(engine, user, run)}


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


async def _link_reply(request: web.Request, link_id: int, **more: str) -> web.Response:
    """Answer with a link that was just saved, and ``more``, once every open page has the hubs' next ones."""
    engine: Engine = request.app["engine"]
    link = _link_payload(engine, request["user"], engine.scheduled_links.get(link_id))
    await engine.publish_next_links()
    return web.json_response({"link": link, **more})


async def scheduled_links_add(request: web.Request) -> web.Response:
    link, _old, now = await _link_from_body(request)
    request.app["engine"].scheduled_links.add(link, now)
    _log(request, "add scheduled link", node=link.node, target=link.target, detail=f"{link.name} · {link.when()}" + (KEEPS if link.keep_in else ""))
    return await _link_reply(request, link.id)


async def scheduled_links_edit(request: web.Request) -> web.Response:
    """Save an edit, which leaves a run in progress alone unless the person says otherwise (#368).

    ``running`` in the request is "ask" for the question whether one ends at a new end time too, or, for yes, the ``run``
    that came with that question. Without it only the coming ones change, which is also what a no sends.
    """
    engine: Engine = request.app["engine"]
    link, old, now = await _link_from_body(request, edits=True)
    running = (await _json(request)).get("running")
    if running == "ask" and link.end != old.end:
        user = request["user"]
        for run in engine.scheduled_links.under_way():
            if run.link_id == link.id and _may_end(engine, user, run):
                return web.json_response({"ok": False, "run": run.id,
                                          "confirm": f"{run.name} is running now. End this one at {link.end} too?"})
    elif running not in (None, "ask"):
        return await _edit_running_too(request, link, running)
    engine.scheduled_links.update(link, now)
    _log_edit(request, link, old, now)
    return await _link_reply(request, link.id)


async def _edit_running_too(request: web.Request, link: ScheduledLink, run_id: object) -> web.Response:
    """Save an edit, and have the link's run ``run_id`` end at the new end time too: both, or neither with the reason."""
    engine: Engine = request.app["engine"]
    runner = engine.link_runner
    try:
        run = _run_for(engine, request["user"], lambda run: run.id == run_id and run.link_id == link.id)
        if run is None:
            raise VerbError(OVER)
        async with runner.reserved([run]) as [run]:
            # Checked once more, as that can take a while. From here until both are saved nothing may be awaited.
            link, old, now = await _link_from_body(request, edits=True)
            was, ends = run.ends, runner.new_end([run], clock=link.end, edited=link)
            runner.change_end([run], ends, save=partial(engine.scheduled_links.update, link, now))
    except VerbError as exc:
        raise ValueError(f"{exc}. Nothing was saved") from exc
    _log_edit(request, link, old, now)
    _log_changed_end(request, run, was)
    return await _link_reply(request, link.id, ends_label=run_label(ends, runner.zone))


def _log_edit(request: web.Request, link: ScheduledLink, old: ScheduledLink, now: float) -> None:
    _log(request, "edit scheduled link", node=link.node, target=link.target,
         detail=f"was {old.name} · {old.node} to {old.target} · {old.when()}; now {link.name} · {link.when()}"
         + (" · its waiting start was dropped" if old.waiting and not link.keeps_waiting(old, now) else "")
         + (" · alerts changed" if link.alerts != old.alerts else "")
         + ("" if link.keep_in == old.keep_in else KEEPS if link.keep_in else " · no longer keeps the bridge in"))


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


def _run_for(engine: Engine, user: User, wanted: Callable[[Run], bool]) -> Run | None:
    """The run that is ``wanted``, or None once it is over, when this user may end it or change its end: whoever may take its
    node to its target may, whoever its owner is."""
    run = next(filter(wanted, engine.scheduled_links.under_way()), None)
    if run is not None and not _may_schedule(engine, user, run.node, run.target):
        raise web.HTTPForbidden(text=json.dumps({"error": "not allowed on this node"}), content_type="application/json")
    return run


def _run_to_end(request: web.Request, user: User) -> Run:
    """The run in a request's address, for a user who may end it (``_run_for``)."""
    run = _run_for(request.app["engine"], user, lambda run: str(run.id) == request.match_info["id"])
    if run is None:
        raise web.HTTPNotFound(text=json.dumps({"error": OVER}), content_type="application/json")
    return run


async def scheduled_link_end_now(request: web.Request) -> web.Response:
    """End one run now, as its end time would (#360), after a question that the Yes carries back. The links put back aren't
    checked, as at every end."""
    user = _linker(request)
    body = await _json(request)
    runner = request.app["engine"].link_runner
    run = _run_to_end(request, user)
    question = runner.end_question(run)
    if body.get("confirm") != question:
        if why := await runner.why_not_end(run):
            raise ValueError(why)
        return web.json_response({"ok": False, "confirm": question})
    return await end_scheduled_link(request, run)


def _end_asked(body: dict) -> dict[str, int | str]:
    """The end that a request asks for, as ``new_end`` takes it: ``minutes`` to add, or the ``time`` it is to end at. Never a
    moment, since the browser may be in another zone."""
    minutes, clock = body.get("minutes"), body.get("time")
    if (minutes is None) == (clock is None):
        raise ValueError("say how many minutes to add, or a time")
    if clock is None:
        most = END_AHEAD_HOURS * 60
        if type(minutes) is not int or not 1 <= minutes <= most:
            raise ValueError(f"add 1 to {most} minutes")
        return {"minutes": minutes}
    if not isinstance(clock, str) or not TIME_RE.fullmatch(clock):
        raise ValueError("pick a time")
    return {"clock": clock}


def _log_changed_end(request: web.Request, run: Run, was: float) -> str:
    """Log that someone changed when a run ends; what the page is told of that."""
    zone = request.app["engine"].link_runner.zone
    _log(request, "change scheduled link end", node=run.node, target=run.target,
         detail=f"{run.name} · was to end {run_label(was, zone)}; now {run_label(run.ends, zone)}")
    return f"{run.name} now ends {run_label(run.ends, zone)}"


async def scheduled_link_change_end(request: web.Request) -> web.Response:
    """Change when one run ends, sooner or later, for this window only (#366)."""
    user = _linker(request)
    asked = _end_asked(await _json(request))
    runner = request.app["engine"].link_runner
    async with runner.reserved([_run_to_end(request, user)]) as [run]:
        was = run.ends
        runner.change_end([run], runner.new_end([run], **asked))
    return web.json_response({"ok": True, "message": _log_changed_end(request, run, was)})


def _on_now(engine: Engine, hub: str) -> list[Run]:
    """The runs behind the On now row of this hub's agenda, which leaves out one whose node was moved by hand. In the site's
    order of the nodes, as a question names them: a net's runs are saved in whatever order its nodes were linked."""
    runs = [run for run in engine.scheduled_links.under_way() if not engine.link_runner.has_moved(run)]
    order = {node: place for place, node in enumerate(engine.settings.display_order())}
    return sorted(behind_on_now(runs, hub, engine.verbs.hubs), key=lambda run: order.get(run.node, len(order)))


def _to_end(engine: Engine, runs: list[Run]) -> list[Run]:
    """Which of these End now is about: not one that is ending already or whose node was there before the start. One that
    is still starting is, so that it isn't left behind (``end_refusal`` then says to try again)."""
    return [run for run in runs if run.phase == STARTING or not engine.link_runner.end_refusal(run)]


def _may_end_all(engine: Engine, user: User, runs: list[Run]) -> bool:
    return all(_may_schedule(engine, user, run.node, run.target) for run in runs)


async def agenda_end_get(request: web.Request) -> web.Response:
    """Whether the On now row of a hub's agenda has End now (#361) and Change end (#367) for this user, for what it shows by
    which name. Apart from the ``hub_schedule`` message, which visitors get too. ``ending`` names what is ending on the hub."""
    engine: Engine = request.app["engine"]
    user = _linker(request)
    hub = request.match_info["hub"]
    shown = _on_now(engine, hub)
    going = _to_end(engine, shown)
    may_end = bool(going) and not any(map(engine.link_runner.end_refusal, going)) and _may_end_all(engine, user, going)
    ending = {public_link_name(run.name) for run in engine.scheduled_links.under_way()
              if hub in (run.node, run.target) and run.phase in (LEAVING, ENDING)}
    return web.json_response({"name": public_link_name(shown[0].name) if shown else "", "may_end": may_end, "ending": sorted(ending)})


async def _all_to_end(request: web.Request, user: User) -> tuple[list[Run], list[Run]]:
    """The runs that End now and Change end in a hub's agenda are about, as they are now, and those left out since their node
    has just left. Refused, with the reason, when there are none or this user may not end them all, so that half a net isn't
    left unknowingly."""
    engine: Engine = request.app["engine"]
    runner = engine.link_runner
    hub = request.match_info["hub"]
    # So that none is left behind whose node was linked back since the last tick. One that can't be read stays left out.
    await runner.look_again(run for run in engine.scheduled_links.under_way() if hub in (run.node, run.target))
    shown = _on_now(engine, hub)
    if not shown:
        raise web.HTTPNotFound(text=json.dumps({"error": OVER}), content_type="application/json")
    going = _to_end(engine, shown)
    if not _may_end_all(engine, user, going or shown):
        raise web.HTTPForbidden(text=json.dumps({"error": f"not allowed on every node of {shown[0].name}"}), content_type="application/json")
    if not going:
        raise ValueError(runner.end_refusal(shown[0]))
    if starting := next((run for run in going if run.phase == STARTING), None):
        raise ValueError(runner.end_refusal(starting))
    whys = await asyncio.gather(*map(runner.why_not_end, going))
    # One whose node has just left has nothing to end, and the rest go all the same.
    if all(whys):
        raise ValueError(whys[0])
    return [run for run, why in zip(going, whys) if not why], [run for run, why in zip(going, whys) if why]


async def agenda_end_now(request: web.Request) -> web.Response:
    """End every run behind the On now row of a hub's agenda (#361), each as ``scheduled_link_end_now`` does, after one
    question that names every node that goes back."""
    engine: Engine = request.app["engine"]
    user = _linker(request)
    body = await _json(request)
    runner = engine.link_runner
    going, _left = await _all_to_end(request, user)
    question = runner.end_question(*going)
    if body.get("confirm") != question:
        return web.json_response({"ok": False, "confirm": question})
    # Side by side, so that one that is being worked on doesn't hold up the others.
    results = await asyncio.gather(*(runner.end_now(run.id) for run in going), return_exceptions=True)
    failed = {run.id: result for run, result in zip(going, results) if result is not None}
    said = [ended_early(request, run) for run in going if run.id not in failed]
    if why := next((why for why in failed.values() if len(failed) == len(going) or not isinstance(why, VerbError)), None):
        raise why
    # What someone else ended just then, or moved, is no failure while the rest go.
    if left := [run for run in going if isinstance(failed.get(run.id), VerbBusy)]:
        raise VerbBusy(f"{said[0]}, but not yet for {listed(engine.verbs.name(run.node) for run in left)}. Try again in a moment")
    return web.json_response({"ok": True, "message": said[0]})


def _ends_of(runs: Iterable[Run]) -> list[list[float]]:
    """Which runs these are and when each ends: what Change end in the agenda is an answer to."""
    return sorted([run.id, run.ends] for run in runs)


async def agenda_change_end(request: web.Request) -> web.Response:
    """Change when every run behind the On now row of a hub's agenda ends (#367): all to one new end, or none of them.

    ``now`` in an answer is what the form has to say, and its ``shown`` comes back with what the person picked. Nothing is
    changed, and the page has to ask (again), when that didn't come or is no longer so: a run came or went, or someone else
    changed an end, which would make two people's +30 an hour.
    """
    engine: Engine = request.app["engine"]
    user = _linker(request)
    body = await _json(request)
    runner = engine.link_runner
    asked = _end_asked(body) if "shown" in body else None
    going, left = await _all_to_end(request, user)
    if asked:
        looked_at = {run.id for run in going + left}
        try:
            async with runner.reserved(going) as held:  # that can take a while, so look again at what is on
                on_now = {run.id for run in _to_end(engine, _on_now(engine, request.match_info["hub"]))}
                if body["shown"] == _ends_of(held) and on_now <= looked_at:
                    was = {run.id: run.ends for run in held}
                    runner.change_end(held, runner.new_end(held, **asked))
                    said = [_log_changed_end(request, run, was[run.id]) for run in held]
                    return web.json_response({"ok": True, "message": said[0]})
        except EndRefused as exc:  # its words don't say which of them it is about
            raise ValueError(f"{engine.verbs.name(exc.run.node)}: {exc}") from exc
        going, _left = await _all_to_end(request, user)
    last = max(going, key=lambda run: run.ends)  # the one that minutes count from
    return web.json_response({"ok": False, "now": {"name": last.name, "ends_label": run_label(last.ends, runner.zone),
                                                   "waiting": last.phase == WAITING, "shown": _ends_of(going)}})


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
    ("POST", "/api/scheduled-links/running/{id}/change-end", scheduled_link_change_end),
    ("GET", "/api/scheduled-links/on-now/{hub}", agenda_end_get),
    ("POST", "/api/scheduled-links/on-now/{hub}/end", agenda_end_now),
    ("POST", "/api/scheduled-links/on-now/{hub}/change-end", agenda_change_end),
)
# What ``guard`` logs a refused or failed write by: the same name the handler logs when it succeeds.
AUDIT_LABELS |= {
    scheduled_links_add: "add scheduled link",
    scheduled_links_edit: "edit scheduled link",
    scheduled_links_pause: _pause_label,
    scheduled_links_remove: "remove scheduled link",
    scheduled_link_end_now: "end scheduled link",
    scheduled_link_change_end: "change scheduled link end",
    agenda_end_now: "end scheduled link",
    agenda_change_end: "change scheduled link end",
}


def add_routes(app: web.Application) -> None:
    """Answer the dialog's calls."""
    for method, path, handler in ROUTES:
        app.router.add_route(method, path, handler)
