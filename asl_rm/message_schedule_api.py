"""Scheduling a message from Announce, over HTTP (#195), on a hub or on a repeater (#372).

message_schedule.py holds the rules. The whole schedule, for admins, has the
routes it has on every site (the ``schedule_*`` handlers in server.py).

``server.create_app`` calls ``add_routes``. This module imports server.py, never
the other way round at import time.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import TYPE_CHECKING

from aiohttp import web

from .message_schedule import is_message_schedule, job_from, may_schedule
from .schedule import PRIORITY, Job, run_label
from .server import AUDIT_LABELS, UNAUDITED, _json, _log, _pause_label, _require, _schedule

if TYPE_CHECKING:
    from .auth import User
    from .monitor import Engine

# How many of the next times the form shows before saving.
SHOWN = 6


def _refuse(error: type[web.HTTPException], text: str) -> web.HTTPException:
    return error(text=json.dumps({"error": text}), content_type="application/json")


def _scheduler(request: web.Request, node: str | None) -> User:
    """The operator asking, when they may schedule messages on ``node`` (None: only whether they are one)."""
    engine: Engine = request.app["engine"]
    if engine.messages is None:
        raise _refuse(web.HTTPNotFound, "this site keeps no messages")
    _schedule(engine)
    user = _require(request, "operator")
    if user is None:
        raise _refuse(web.HTTPUnauthorized, "operator required")
    if node is not None and not may_schedule(engine.settings, user, node):
        raise _refuse(web.HTTPForbidden, "not allowed on this node")
    return user


async def message_schedules_get(request: web.Request) -> web.Response:
    """Coming up: what is scheduled of the messages on one node."""
    engine: Engine = request.app["engine"]
    node = request.query.get("node", "").strip()
    _scheduler(request, node)
    now = datetime.fromtimestamp(engine.clock()).astimezone()
    return web.json_response({
        "node": node,
        "schedules": engine.messages.schedules.on(node),
        "scheduled": engine.messages.schedules.ahead(),  # of each message, on every node, as in /api/sounds
        "timezone": now.tzname() or "",
        "now": now.strftime("%H:%M"),
        "weekday": now.weekday(),
        "today": now.strftime("%Y-%m-%d"),
        # What the page sends back once it shows this list (schedule_flags.py).
        "flags_upto": engine.schedule.flags.newest(),
    })


async def _job_from_body(request: web.Request) -> Job:
    _scheduler(request, None)
    body = await _json(request)
    node = str(body.get("node") or "").strip()
    user = _scheduler(request, node)
    engine: Engine = request.app["engine"]
    if why := await engine.refused_play(node):  # first, as nothing may change between the other checks and saving it
        raise ValueError(why)
    return job_from(engine, user, node, body)


async def message_schedule_preview(request: web.Request) -> web.Response:
    """When the schedule in the form would play, by the rule it then runs by. Nothing is saved."""
    job = await _job_from_body(request)
    runs = job.next_runs(request.app["engine"].clock(), count=SHOWN + 1)
    return web.json_response({"when": job.when(), "runs": [run_label(stamp) for stamp in runs[:SHOWN]], "more": len(runs) > SHOWN})


async def message_schedule_add(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    job = engine.schedule.add(await _job_from_body(request))
    engine.messages.tidy()  # what only schedules that are over say
    shown = engine.messages.schedules.shown(job)
    _log(request, "schedule message", node=job.node, target=job.sound,
         detail=" · ".join([job.when(), *(["Priority"] if job.mode == PRIORITY else []), *([shown["text"]] if job.words else [])]))
    return web.json_response({"schedule": shown})


def _message_job(request: web.Request) -> Job:
    """The message schedule a request names. Any other scheduled action is as good as not there."""
    engine: Engine = request.app["engine"]
    _scheduler(request, None)
    try:
        job = engine.schedule.get(int(request.match_info["id"]))
    except (ValueError, OverflowError):
        job = None
    if job is None or not is_message_schedule(engine.settings, job):
        raise _refuse(web.HTTPNotFound, "that scheduled message is gone")
    _scheduler(request, job.node)
    return job


async def message_schedule_update(request: web.Request) -> web.Response:
    """Pause or resume one."""
    engine: Engine = request.app["engine"]
    _message_job(request)  # who may is asked first
    body = await _json(request)
    job = _message_job(request)  # as it is now
    enabled = bool(body.get("enabled"))
    if enabled:
        await engine.check_reach(job)
        job = _message_job(request)  # as it is now
        if engine.messages.schedules.over(job):
            raise ValueError("it has no times left: remove it and schedule the message again")
        engine.check_message(job)
    engine.schedule.set_enabled(job.id, enabled)
    _log(request, _pause_label(body), node=job.node, target=job.sound, detail=job.when())
    return web.json_response({"schedule": engine.messages.schedules.shown(engine.schedule.get(job.id))})


async def message_schedule_delete(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    job = _message_job(request)
    engine.schedule.delete(job.id)
    _log(request, "remove schedule", node=job.node, target=job.sound, detail=job.when())
    return web.json_response({"ok": True})


def add_routes(app: web.Application) -> None:
    app.router.add_get("/api/message-schedules", message_schedules_get)
    app.router.add_post("/api/message-schedules", message_schedule_add)
    app.router.add_post("/api/message-schedules/preview", message_schedule_preview)  # before {id}
    app.router.add_post("/api/message-schedules/{id}", message_schedule_update)
    app.router.add_delete("/api/message-schedules/{id}", message_schedule_delete)


AUDIT_LABELS |= {
    message_schedule_add: "schedule message",
    message_schedule_update: _pause_label,
    message_schedule_delete: "remove schedule",
}
UNAUDITED |= {message_schedule_preview}
