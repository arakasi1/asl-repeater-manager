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
from .scheduled_links import clean_name
from .server import AUDIT_LABELS, _json, _log, _require


def _refusal(request: web.Request) -> web.Response | None:
    if _require(request, "admin") is None:
        return web.json_response({"error": "admin required"}, status=401)
    if request.app["engine"].web_sdr is None:  # asl-rm.ini has nothing for its address, right or wrong
        return web.json_response({"error": "this site names no Web SDR"}, status=404)
    return None


async def bookmarks_get(request: web.Request) -> web.Response:
    if (refusal := _refusal(request)) is not None:  # never by its truth: Debian's aiohttp has every response as false
        return refusal
    return _reply(_auth(request))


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
        before, after = bookmarks.edit(_auth(request), int(request.match_info["frequency"]), body, body.get("was"))
    except bookmarks.NoBookmark as exc:
        return web.json_response({"error": str(exc)}, status=404)
    except bookmarks.ListChanged as exc:
        return _changed(request, exc)
    if after != before:
        _log(request, "edit Web SDR bookmark", target=after["name"],
             detail=f"{bookmarks.described(after)} · was {before['name']}, {bookmarks.described(before)}")
    return _reply(_auth(request))


async def bookmark_delete(request: web.Request) -> web.Response:
    if (refusal := _refusal(request)) is not None:
        return refusal
    body = await _json(request)
    try:
        gone = bookmarks.delete(_auth(request), int(request.match_info["frequency"]), body.get("was"))
    except bookmarks.NoBookmark as exc:
        return web.json_response({"error": str(exc)}, status=404)
    except bookmarks.ListChanged as exc:
        return _changed(request, exc)
    _log(request, "delete Web SDR bookmark", target=gone["name"], detail=bookmarks.described(gone))
    return _reply(_auth(request))


async def bookmarks_copy(request: web.Request) -> web.Response:
    """Takes what was ticked of the Web SDR's own (#404), which the admin's browser read: the server never connects to it."""
    if (refusal := _refusal(request)) is not None:
        return refusal
    body = await _json(request)
    try:
        added, changed = bookmarks.copy(_auth(request), body.get("bookmarks"))
    except bookmarks.ListChanged as exc:
        return _changed(request, exc)
    if added or changed:
        band = body.get("band")
        counts = ", ".join(f"{len(some)} {what}" for some, what in ((added, "new"), (changed, "changed")) if some)
        # The changed ones first, since a long detail is cut off and what they were is nowhere else.
        each = [f"{_named(after)} (was {_named(before)})" for before, after in changed] + [_named(entry) for entry in added]
        _log(request, "copy Web SDR bookmarks", target=clean_name(band) if isinstance(band, str) else "", detail=f"{counts}: {'; '.join(each)}")
    return _reply(_auth(request))


def _changed(request: web.Request, exc: bookmarks.ListChanged) -> web.Response:
    """What is wrong, and the list as it is now, to look at again."""
    return web.json_response({"error": str(exc), "bookmarks": bookmarks.listed(_auth(request))}, status=409)


def _named(entry: dict) -> str:
    return f"{entry['name']}, {bookmarks.described(entry)}"


def _auth(request: web.Request) -> Any:
    return request.app["engine"].auth


def _reply(auth: Any) -> web.Response:
    return web.json_response({"bookmarks": bookmarks.listed(auth)})


def add_routes(app: web.Application) -> None:
    app.router.add_get("/api/bookmarks", bookmarks_get)
    app.router.add_post("/api/bookmarks", bookmark_add)
    app.router.add_post("/api/bookmarks/copy", bookmarks_copy)
    app.router.add_put("/api/bookmarks/{frequency:[0-9]{1,12}}", bookmark_edit)
    app.router.add_delete("/api/bookmarks/{frequency:[0-9]{1,12}}", bookmark_delete)


# What ``guard`` logs a refused or failed write by.
AUDIT_LABELS |= {
    bookmark_add: "add Web SDR bookmark",
    bookmark_edit: "edit Web SDR bookmark",
    bookmark_delete: "delete Web SDR bookmark",
    bookmarks_copy: "copy Web SDR bookmarks",
}
