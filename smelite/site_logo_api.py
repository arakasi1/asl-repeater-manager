"""The site logo's side of the server (fork feature, arakasi1/sm-elite#156): an admin uploads, replaces and removes it,
and the header loads it. ``site_logo.py`` checks and keeps it; ``limited_view.py`` says who gets it.

``server.create_app`` calls ``add_routes``. This module imports server.py, never
the other way round at import time.
"""

from __future__ import annotations

from typing import Any

from aiohttp import BodyPartReader, web

from . import limited_view, site_logo
from .server import AUDIT_LABELS, _log, _require


async def site_logo_get(request: web.Request) -> web.Response:
    """The logo. Its address is outside /api/, which public = none keeps for people who are logged in."""
    found = site_logo.load(request.app["engine"].auth) if limited_view.may_see_logo(request) else None
    if found is None:
        raise web.HTTPNotFound()
    kind, data = found
    # The page asks by version, so a replaced logo has another address.
    return web.Response(body=data, content_type=kind, headers={"Cache-Control": "public, max-age=86400"})


async def site_logo_set(request: web.Request) -> web.Response:
    if _require(request, "admin") is None:
        return web.json_response({"error": "admin required"}, status=401)
    auth = request.app["engine"].auth
    name, data = await _uploaded(request)
    action = "upload site logo" if site_logo.version(auth) is None else "replace site logo"
    site_logo.save(auth, data)
    _log(request, action, detail=name)
    return _reply(auth)


async def site_logo_remove(request: web.Request) -> web.Response:
    if _require(request, "admin") is None:
        return web.json_response({"error": "admin required"}, status=401)
    auth = request.app["engine"].auth
    if site_logo.version(auth) is None:
        return web.json_response({"error": "the site has no logo"}, status=404)
    site_logo.remove(auth)
    _log(request, "remove site logo")
    return _reply(auth)


async def _uploaded(request: web.Request) -> tuple[str, bytes]:
    """The uploaded file's name, for the action log, and its content. Reading stops once it is past the limit."""
    part = await (await request.multipart()).next() if request.content_type.startswith("multipart/") else None
    if not isinstance(part, BodyPartReader) or part.name != "file":
        raise ValueError(f"choose a file to upload: {site_logo.ALLOWED}")
    data = bytearray()
    while chunk := await part.read_chunk(65536):
        data += chunk
        site_logo.check_size(len(data))
    return "".join(ch for ch in part.filename or "" if ch.isprintable())[:100], bytes(data)


def _reply(auth: Any) -> web.Response:
    return web.json_response({"site_logo": site_logo.version(auth)})


def add_routes(app: web.Application) -> None:
    app.router.add_get("/site/logo", site_logo_get)
    app.router.add_post("/api/site/logo", site_logo_set)
    app.router.add_delete("/api/site/logo", site_logo_remove)


# What ``guard`` logs a refused or failed write by.
AUDIT_LABELS |= {
    site_logo_set: "upload site logo",
    site_logo_remove: "remove site logo",
}
