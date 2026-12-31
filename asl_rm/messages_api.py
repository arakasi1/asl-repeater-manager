"""Announce's saved messages over HTTP (fork feature, #192): editing one.

Saving, uploading, deleting and playing keep the routes they have on every site
(the ``sounds_*`` handlers in server.py). messages.py holds the rules.

``server.create_app`` calls ``add_routes``. This module imports server.py, never
the other way round at import time.
"""

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING

from aiohttp import web

from .messages import Message, MessageGone
from .server import AUDIT_LABELS, _json, _log, _message_manager, _message_node, _sound_lists, _wording_warnings

if TYPE_CHECKING:
    from .monitor import Engine

log = logging.getLogger("asl_rm")


def _changes(before: Message, after: Message) -> str:
    """What an edit changed, for the action log."""
    return " · ".join(filter(None, [
        f'was "{before.title}", now "{after.title}"' if after.title != before.title else "",
        f"voice {after.voice}" if after.voice != before.voice else "",
        f"speed {after.speed or 'normal'}" if after.speed != before.speed else "",
        after.text if after.text != before.text else "",
    ]))


async def message_edit(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    if engine.messages is None:
        raise web.HTTPNotFound(text=json.dumps({"error": "this site keeps no messages"}), content_type="application/json")
    user = _message_manager(request)
    body = await _json(request)
    name, title, text, voice, speed = (str(body.get(key) or "") for key in ("name", "title", "text", "voice", "speed"))
    try:
        before, after = await engine.messages.edit(name, title, text, voice, _message_node(request, body), speed)
    except MessageGone as exc:
        raise web.HTTPNotFound(text=json.dumps({"error": str(exc)}), content_type="application/json") from exc
    log.warning("sound: %s edited %s", user.name, name)
    _log(request, "edit sound", target=name, detail=_changes(before, after))
    told = await _wording_warnings(request, after.name) if after.text != before.text else {}
    return web.json_response({"ok": True, **_sound_lists(engine), **told})


def add_routes(app: web.Application) -> None:
    app.router.add_post("/api/sounds/edit", message_edit)


AUDIT_LABELS |= {message_edit: "edit sound"}
