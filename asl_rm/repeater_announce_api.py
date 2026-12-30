"""Announce on one repeater, over HTTP (#154): what the repeater can speak, and Speak and Play on one elsewhere.

``sounds_speak`` and ``sounds_play`` in server.py come here for a repeater that isn't on the dashboard's own Asterisk
(``elsewhere``). ``server.create_app`` calls ``add_routes``. This module imports server.py, never the other way round at
import time.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import TYPE_CHECKING

from aiohttp import web

from .actions import FAILED, REFUSED
from .ami import AmiError
from .server import SCOPE_LABELS, _access_node, _log, _waiting_note

if TYPE_CHECKING:
    from .monitor import Engine


async def elsewhere(engine: Engine, node: str) -> bool:
    """Whether ``node`` is a repeater that can play only what its own gate speaks."""
    return node in engine.verbs.repeaters and not await engine.on_own_asterisk(node)


async def repeater_get(request: web.Request) -> web.Response:
    """What Announce can do on a repeater: whether it can play only through a ``gate``, and then ``max_chars``,
    or ``why`` it can't: it may have no gate."""
    engine: Engine = request.app["engine"]
    if not engine.settings.has_roles():
        raise web.HTTPNotFound(text=json.dumps({"error": "this site has no repeaters"}), content_type="application/json")
    node = request.query.get("node", "").strip()
    _access_node(request, node, "operator")
    if node not in engine.verbs.repeaters:
        raise ValueError(f"{engine.verbs.name(node)} is no repeater")
    if not await elsewhere(engine, node):
        return web.json_response({"gate": False, "max_chars": engine.sounds.max_chars, "why": ""})
    offer = await engine.gate_speaker.speech(node, afresh=True)
    return web.json_response({"gate": True, "max_chars": offer.max_chars or 0, "why": offer.why})


async def announce_elsewhere(request: web.Request, node: str, scope: str, polite: bool, action: str, label: str,
                             finish: Callable[[int], str], told: Callable[[str], str] = str) -> web.Response:
    """Speak on a repeater elsewhere. ``finish(limit)`` gives the finished wording, and ``told`` it as the action log has it."""
    engine: Engine = request.app["engine"]
    user = request["user"]
    if scope != "local":
        raise ValueError(f"{engine.verbs.name(node)} plays on its own radio only; to reach every linked repeater, announce on the hub")
    def note(detail: str, **result: str) -> None:
        _log(request, action, node=node, target=SCOPE_LABELS[scope], detail=detail, **result)

    def not_played(exc: Exception, text: str) -> web.Response:
        # Logged here, for the words: it may have been heard all the same.
        failed = isinstance(exc, AmiError)
        note(f"{exc} · {told(text)}", result=FAILED if failed else REFUSED)
        return web.json_response({"error": str(exc)}, status=502 if failed else 400)

    try:
        most = await engine.announcer.limit(node)
    except (AmiError, ValueError) as exc:
        return not_played(exc, finish(engine.sounds.max_chars))
    text = finish(most)
    try:
        seconds, played = await engine.announcer.announce(node, text, most, user.name, polite=polite, label=label)
    except (AmiError, ValueError) as exc:
        return not_played(exc, text)
    note(_waiting_note(told(text), played))
    return web.json_response({"ok": True, "seconds": seconds, "waiting": not played})


def add_routes(app: web.Application) -> None:
    app.router.add_get("/api/sounds/repeater", repeater_get)
