"""The Web SDR's bookmarks over HTTP (#402): admins read and change the list on the Admin page's Web SDR tab.

The list works with a bad address too, when ``limited_view.web_sdr`` gives nobody anything, so it has routes of its own.
Everyone who may have the Web SDR gets the bookmarks with the startup data. ``web_sdr_bookmarks.py`` has the rules.

``server.create_app`` calls ``add_routes``. This module imports server.py, never
the other way round at import time.
"""

from __future__ import annotations

from typing import Any

from aiohttp import web

from . import web_sdr_bookmarks as bookmarks
from .server import AUDIT_LABELS, _json, _log, _require


def _refusal(request: web.Request) -> web.Response | None:
    if _require(request, "admin") is None:
        return web.json_response({"error": "admin required"}, status=401)
    if request.app["engine"].web_sdr is None:  # asl-rm.ini has nothing for its address, right or wrong
        return web.json_response({"error": "this site names no Web SDR"}, status=404)
    return None


async def bookmarks_get(request: web.Request) -> web.Response:
    return _refusal(request) or _reply(_auth(request))


async def bookmark_add(request: web.Request) -> web.Response:
    if (refusal := _refusal(request)) is not None:
        return refusal
    added = bookmarks.add(_auth(request), await _json(request))
    _log(request, "add Web SDR bookmark", target=added["name"], detail=bookmarks.described(added))
    return _reply(_auth(request))


async def bookmark_edit(request: web.Request) -> web.Response:
    if (refusal := _refusal(request)) is not None:
        return refusal
    body = await _json(request)
    try:
        before, after = bookmarks.edit(_auth(request), int(request.match_info["frequency"]), body)
    except bookmarks.NoBookmark as exc:
        return web.json_response({"error": str(exc)}, status=404)
    if after != before:
        _log(request, "edit Web SDR bookmark", target=after["name"],
             detail=f"{bookmarks.described(after)} · was {before['name']}, {bookmarks.described(before)}")
    return _reply(_auth(request))


async def bookmark_delete(request: web.Request) -> web.Response:
    if (refusal := _refusal(request)) is not None:
        return refusal
    try:
        gone = bookmarks.delete(_auth(request), int(request.match_info["frequency"]))
    except bookmarks.NoBookmark as exc:
        return web.json_response({"error": str(exc)}, status=404)
    _log(request, "delete Web SDR bookmark", target=gone["name"], detail=bookmarks.described(gone))
    return _reply(_auth(request))


def _auth(request: web.Request) -> Any:
    return request.app["engine"].auth


def _reply(auth: Any) -> web.Response:
    return web.json_response({"bookmarks": bookmarks.listed(auth)})


def add_routes(app: web.Application) -> None:
    app.router.add_get("/api/bookmarks", bookmarks_get)
    app.router.add_post("/api/bookmarks", bookmark_add)
    app.router.add_put("/api/bookmarks/{frequency:[0-9]{1,12}}", bookmark_edit)
    app.router.add_delete("/api/bookmarks/{frequency:[0-9]{1,12}}", bookmark_delete)


# What ``guard`` logs a refused or failed write by.
AUDIT_LABELS |= {
    bookmark_add: "add Web SDR bookmark",
    bookmark_edit: "edit Web SDR bookmark",
    bookmark_delete: "delete Web SDR bookmark",
}
