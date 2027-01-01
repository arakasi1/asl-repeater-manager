"""HTTP and WebSocket API for the dashboard."""

from __future__ import annotations

import asyncio
import contextlib
import csv
import io
import json
import logging
import os
import re
import shutil
import socket
import time
from collections.abc import Awaitable, Callable, Iterable, Iterator, Mapping
from dataclasses import asdict
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Any  # Fork feature (manager verbs)
from urllib.parse import urlparse

from aiohttp import BodyPartReader, WSCloseCode, WSMsgType, web

from . import __version__, backup, themes
from .actions import DONE, FAILED, REFUSED, RESULTS, UNKNOWN_USERNAME
from .admin import ASTERISK_ACTIONS, POWER_ACTIONS, AdminError
from .ami import AmiError
from .astdb import search_directory
from .auth import User, setup_code, setup_code_matches
from .commands import NODE_RE, CommandError, action_command, check_command, drop_all, refuses_advanced
from .favorites import GENERAL, Favorite, add_favorite, list_files, load_file, remove_favorite, save_file
from .favorites_version import StaleFavorites, load_current, read_versioned  # Fork feature (favorites version check)
from .favorites_edit import add_heading, move_entry, remove_entry, rename_entry, show_on, target as entry_target  # Fork feature (favorites Edit list)
from .gate_messages import Gate
from .hearers import WouldHear  # Fork feature (outside links)
from .message_schedule import AskToDelete, places
from .monitor import Engine
from . import schedule_verbs  # Fork feature (scheduled verbs)
from .schedule import ACTIONS as SCHEDULE_ACTIONS, POLITE, PRIORITY, VERB_ACTIONS, Job
from .scheduled_actions import Refused, Way, Why
from .scheduled_links import Run
from .schedule_flags import ACTION, LINK, MESSAGE  # Fork feature (failure flags)
from .sessions import CLASSES as SESSION_CLASSES, PRIVATE as SESSION_PRIVATE, STATES as SESSION_STATES, public_view
from .sessions import Private as SessionPrivate
from .statspage import stats_on, stats_page
from .verbs import UNDO_SECONDS, Change, TakenOut, Verbs, refused
from . import access  # Fork fix (callsigns in the lists)
from . import action_kinds  # Fork feature (operators' Action log)
from .bridge_watch import cut_first  # Fork feature (bridges, #229)
from . import socket_messages
from . import sysinfo
from . import limited_view  # Fork feature (public limited)
from . import netmap  # Fork feature (network map)
from . import netmap_far  # Fork feature (network map far rings)
from . import link_isp  # Fork feature (link ISPs)
from . import tag_colors  # Fork feature (site tag colors)
from .shared_labels import display_labels  # Fork feature (shared labels)
from . import site_logo  # Fork feature (site logo)
from . import site_themes  # Fork feature (site themes)
from . import theme_reset  # Fork feature (theme reset)
from .isp_names import short_name as isp_short_name  # Fork feature (ISP short names)
from .limit_key import limit_key  # Fork fix (per-network limits)
from .messages import refuses_messages  # Fork feature (saved messages)
from .sounds import MAX_UPLOAD_BYTES, SCOPES
from .wording import refuse_braces  # Fork feature (messages with blanks)

log = logging.getLogger("asl_rm")

SCOPE_LABELS = {"local": "this node only", "links": "node and links"}
ADMIN_ACTION_LABELS = {
    "reload": "reload Asterisk",
    "rpt_restart": "restart app_rpt",
    "asterisk_restart": "restart Asterisk",
    "reboot": "reboot server",
    "poweroff": "shut down server",
}
COOKIE = "asl-rm"
SECURE_COOKIE = "__Secure-asl-rm"
WEB = Path(__file__).resolve().parent.parent / "web"
ICONS = {
    "favicon.svg": "image/svg+xml",
    "favicon.ico": "image/x-icon",
    "apple-touch-icon.png": "image/png",
}


def create_app(engine: Engine) -> web.Application:
    from . import access_hubs_api  # Fork feature (Who can connect on several hubs): here for the same reason
    from . import demo_web_sdr  # here for the same reason
    from . import messages_api  # Fork feature (saved messages): here for the same reason
    from . import repeater_announce_api  # here for the same reason
    from . import message_schedule_api  # Fork feature (scheduled messages): here for the same reason
    from . import scheduled_links_api  # Fork feature (scheduled links): here, since it imports this module
    from . import site_logo_api  # Fork feature (site logo): here for the same reason
    from . import web_sdr_api  # here for the same reason

    app = web.Application(middlewares=[forwarded, headers, guard])
    app["engine"] = engine
    app.on_startup.append(_start)
    app.on_shutdown.append(_close_sockets)
    app.on_cleanup.append(_stop)
    app.router.add_get("/", index)
    app.router.add_get("/api/bootstrap", bootstrap)
    app.router.add_get("/api/health", health)
    app.router.add_post("/api/setup", setup)
    app.router.add_post("/api/login", login)
    app.router.add_post("/api/logout", logout)
    app.router.add_get("/api/users", users_list)
    app.router.add_post("/api/users", users_create)
    app.router.add_post("/api/users/{name}", users_update)
    app.router.add_delete("/api/users/{name}", users_delete)
    app.router.add_post("/api/account/password", account_password)
    app.router.add_post("/api/site/theme", site_theme_set)
    app.router.add_post("/api/site/theme/reset", site_theme_reset)  # Fork feature (theme reset)
    # Fork feature (site themes): the site's own custom themes, beside the default.
    app.router.add_post("/api/site/themes", site_themes_add)
    app.router.add_post("/api/site/themes/{key}", site_themes_rename)
    app.router.add_delete("/api/site/themes/{key}", site_themes_delete)
    app.router.add_post("/api/site/disconnect-first", site_disconnect_first_set)
    app.router.add_get("/api/actions", actions_list)
    # Fork feature (action log): CSV download.
    app.router.add_get("/api/actions.csv", actions_csv)
    app.router.add_get("/api/favorites", favorites_get)
    app.router.add_post("/api/favorites", favorites_add)
    app.router.add_delete("/api/favorites", favorites_delete)
    app.router.add_patch("/api/favorites", favorites_edit)  # Fork feature (favorites Edit list)
    app.router.add_post("/api/favorites/watch", favorites_watch)
    app.router.add_get("/api/heard", heard)
    # Fork feature (daily totals).
    app.router.add_get("/api/totals", totals)
    app.router.add_get("/api/sessions", sessions_list)
    app.router.add_get("/api/sessions.csv", sessions_csv)
    app.router.add_get("/api/isps", link_isps)  # Fork feature (link ISPs)
    app.router.add_get("/api/stats", stats_page)
    app.router.add_get("/api/directory", directory_search)
    app.router.add_get("/api/access", access_get)
    app.router.add_post("/api/access", access_post)
    access_hubs_api.add_routes(app)  # Fork feature (Who can connect on several hubs)
    app.router.add_get("/api/admin", admin_info)
    app.router.add_get("/api/admin/file", admin_file_get)
    app.router.add_post("/api/admin/file", admin_file_save)
    app.router.add_get("/api/admin/log", admin_log)
    app.router.add_get("/api/admin/backups", admin_backups)
    app.router.add_get("/api/admin/backup", admin_backup_compare)
    app.router.add_post("/api/admin/restore", admin_restore)
    app.router.add_post("/api/admin/action", admin_action)
    app.router.add_post("/api/admin/settings-backup", settings_backup)
    app.router.add_post("/api/admin/settings-inspect", settings_inspect)
    app.router.add_post("/api/admin/settings-restore", settings_restore)
    app.router.add_get("/api/sounds", sounds_get)
    app.router.add_post("/api/sounds/speak", sounds_speak)
    app.router.add_post("/api/sounds/play", sounds_play)
    app.router.add_post("/api/sounds/save", sounds_save)
    app.router.add_post("/api/sounds/upload", sounds_upload)
    app.router.add_post("/api/sounds/delete", sounds_delete)
    messages_api.add_routes(app)  # Fork feature (saved messages)
    repeater_announce_api.add_routes(app)
    message_schedule_api.add_routes(app)  # Fork feature (scheduled messages)
    app.router.add_get("/api/dvswitch", dvswitch_get)
    app.router.add_post("/api/dvswitch/mode", dvswitch_mode)
    app.router.add_post("/api/dvswitch/tune", dvswitch_tune)
    app.router.add_post("/api/dvswitch/restart", dvswitch_restart)
    app.router.add_get("/api/system", system_info)
    app.router.add_get("/api/system/database", system_database)
    app.router.add_get("/api/schedule", schedule_get)
    app.router.add_post("/api/schedule", schedule_add)
    app.router.add_post("/api/schedule/seen", schedule_seen)  # Fork feature (failure flags): before {id}
    app.router.add_post("/api/schedule/{id}", schedule_update)
    app.router.add_put("/api/schedule/{id}", schedule_edit)
    app.router.add_delete("/api/schedule/{id}", schedule_delete)
    app.router.add_post("/api/schedule/{id}/run", schedule_run)
    scheduled_links_api.add_routes(app)  # Fork feature (scheduled links)
    app.router.add_get("/api/commands", commands_list)
    app.router.add_post("/api/command", command)
    # Fork feature (manager verbs).
    for path, handler in VERB_ROUTES.items():
        app.router.add_post(path, handler)
    app.router.add_get("/ws", websocket)
    demo_web_sdr.add_routes(app)
    web_sdr_api.add_routes(app)
    for name in ICONS:
        app.router.add_get(f"/{name}", icon)
    # Fork feature (site stylesheet): custom.css and its fonts.
    add_site_routes(app)
    site_logo_api.add_routes(app)  # Fork feature (site logo)
    if (WEB / "css").is_dir():
        app.router.add_static("/css", WEB / "css")
        app.router.add_static("/js", WEB / "js")
    return app


async def _start(app: web.Application) -> None:
    engine: Engine = app["engine"]
    await engine.start()
    if _setup_code_required(engine) and engine.auth.user_count() == 0:
        path = _setup_code_path(engine)
        setup_code(path)
        log.warning("No accounts yet. Create the admin account with the setup code in %s", path)


def _setup_code_path(engine: Engine) -> Path:
    return engine.settings.data_dir / "setup-code"


def _setup_code_required(engine: Engine) -> bool:
    return not engine.settings.demo


async def _close_sockets(app: web.Application) -> None:
    for client in list(app["engine"].hub.clients):
        await client.close(code=WSCloseCode.GOING_AWAY, message=b"server restarting")


async def _stop(app: web.Application) -> None:
    await app["engine"].close()


def _session_tokens(request: web.Request) -> list[str]:
    """Our cookie values, read without trusting other cookies on the host.

    Browsers send every cookie for the address regardless of port, and one
    malformed cookie from another app makes the stdlib parser drop the rest.
    """
    tokens = []
    for header in request.headers.getall("Cookie", []):
        for part in header.split(";"):
            name, _, value = part.strip().partition("=")
            if name == _cookie_name(request) and value:
                tokens.append(value.strip('"'))
    return tokens


def _session_user(engine: Engine, request: web.Request):
    for token in _session_tokens(request):
        user = engine.auth.user_for_token(token)
        if user is not None:
            request["token"] = token
            return user
    return None


@web.middleware
async def forwarded(request: web.Request, handler):
    """Use the client's scheme and address when a trusted reverse proxy relays the request.

    The last X-Forwarded-For hop is the one our proxy added; earlier hops come
    from the client and can be forged.
    """
    if request.remote in request.app["engine"].settings.trusted_proxies:
        changes = {}
        proto = request.headers.get("X-Forwarded-Proto", "").split(",")[0].strip().lower()
        if proto in {"http", "https"}:
            changes["scheme"] = proto
        joined = ",".join(request.headers.getall("X-Forwarded-For", []))
        hops = [hop.strip() for hop in joined.split(",") if hop.strip()]
        if hops:
            changes["remote"] = hops[-1]
        if changes:
            request = request.clone(**changes)
    return await handler(request)


def _cross_origin(request: web.Request) -> bool:
    """True when the browser says the request came from another site's page."""
    origin = request.headers.get("Origin")
    return bool(origin) and urlparse(origin).netloc != request.host


POLICY = "Content-Security-Policy"
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "X-Frame-Options": "SAMEORIGIN",
    POLICY: (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; media-src 'self' data: blob:; connect-src 'self'; "
        "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'self'"
    ),
}


def _security_headers(request: web.Request, reply: web.StreamResponse) -> dict[str, str]:
    """The hardening headers of one reply, for whoever asked for it.

    The policy is opened for the Web SDR (#394) only on a page, which is the one reply whose policy a browser goes by. A
    script or an icon is the same for everyone, so a cache in front of the dashboard may keep one that was sent to
    someone logged in, headers included, and hand it to someone who may not have the address.
    """
    opening = limited_view.web_sdr_opening(request) if reply.content_type == "text/html" else ""
    if not opening:
        return SECURITY_HEADERS
    policy = SECURITY_HEADERS[POLICY].replace("connect-src 'self'", f"connect-src 'self' {opening}")
    return {**SECURITY_HEADERS, POLICY: policy}


@web.middleware
async def headers(request: web.Request, handler):
    """Browser hardening headers, also when the dashboard is reached without Apache."""
    try:
        response = await handler(request)
    except web.HTTPException as exc:
        exc.headers.update({key: value for key, value in _security_headers(request, exc).items() if key not in exc.headers})
        raise
    if not response.prepared:
        for key, value in _security_headers(request, response).items():
            response.headers.setdefault(key, value)
    return response


@web.middleware
async def guard(request: web.Request, handler):
    engine: Engine = request.app["engine"]
    request["token"] = None
    request["user"] = _session_user(engine, request)
    if request.method in {"POST", "PUT", "DELETE", "PATCH"} or request.path == "/ws":
        if _cross_origin(request):
            return web.json_response({"error": "cross-origin request was rejected"}, status=403)
    if engine.settings.public == "none" and request.path.startswith("/api/"):
        open_paths = {"/api/bootstrap", "/api/health", "/api/login", "/api/setup"}
        if request.path not in open_paths and request["user"] is None:
            return web.json_response({"error": "login required"}, status=401)
    # Fork feature (public limited): connection history and favorites need a login with limited.
    if limited_view.needs_login(request):
        return web.json_response({"error": "login required"}, status=401)
    # Fork feature (action log): errors become responses here so a refused or failed write can be logged.
    try:
        response = await handler(request)
    except CommandError as exc:
        response = web.json_response({"error": str(exc)}, status=400)
    except ValueError as exc:
        response = web.json_response({"error": str(exc)}, status=400)
    except StaleFavorites as exc:  # Fork feature (favorites version check)
        response = web.json_response({"error": str(exc)}, status=409)
    except WouldHear as exc:  # Fork feature (outside links): a question, like the verbs', so it isn't logged as a refusal.
        request["logged_unfinished"] = True
        response = web.json_response({"error": str(exc), "confirm": exc.question, "nodes": exc.nodes}, status=409)
    except AskToDelete as exc:  # Fork feature (scheduled messages): a question too.
        request["logged_unfinished"] = True
        response = web.json_response({"error": str(exc), "confirm": exc.question, "schedules": exc.schedules}, status=409)
    except AmiError as exc:
        response = web.json_response({"error": f"Asterisk did not accept the request: {exc}"}, status=502)
    except web.HTTPException as exc:
        await _audit_unfinished(request, exc.status, exc)
        raise
    except Exception:
        await _audit_unfinished(request, 500, None)
        raise
    await _audit_unfinished(request, response.status, response)
    return response


async def _audit_unfinished(request: web.Request, status: int, reply: web.StreamResponse | None) -> None:
    """Fork feature (action log): log a refused (4xx) or failed (5xx) write the handler did not log itself.

    Visitors who are not logged in are left out, so anyone on the internet
    cannot fill the log or have their address kept by poking at the API.
    A problem here is logged and never changes the response.
    """
    if status < 400 or request.method not in {"POST", "PUT", "DELETE", "PATCH"}:
        return
    try:
        await _record_unfinished(request, status, reply)
    except Exception:
        log.exception("action log: could not record a %s on %s", status, request.path)


async def _record_unfinished(request: web.Request, status: int, reply: web.StreamResponse | None) -> None:
    """Log the refusal or failure under the name the handler logs a success by (``AUDIT_LABELS``)."""
    if request.get("user") is None or request.get("logged_unfinished"):
        return
    match = request.match_info
    if match.http_exception is not None or match.handler in UNAUDITED:
        return
    body: dict = {}
    if request.content_type == "application/json":
        try:
            loaded = await request.json()
        except Exception:
            loaded = None
        body = loaded if isinstance(loaded, dict) else {}
    label = AUDIT_LABELS.get(match.handler) or getattr(match.handler, "__name__", "request").replace("_", " ")
    if callable(label):
        label = label(body)
    node = body.get("node") or ""
    target = body.get("target") or match.get("name") or (f"#{match['id']}" if "id" in match else "")
    # Fork fix (operators' Action log, #303): a favorite isn't the node something was done on.
    if match.handler in {favorites_add, favorites_delete, favorites_edit}:
        node, target = "", node
    _log(
        request, label,
        node=str(node),
        target=str(target),
        detail=_error_text(reply) or ("server error" if reply is None else f"HTTP {status}"),
        result=FAILED if status >= 500 else REFUSED,
    )


def _error_text(reply: web.StreamResponse | None) -> str:
    """The error message in a JSON error reply, or its plain text."""
    try:
        text = reply.text if reply is not None else None
    except (UnicodeDecodeError, AttributeError):
        return ""
    if not text:
        return ""
    try:
        data = json.loads(text)
    except ValueError:
        return text
    return str(data.get("error") or "") if isinstance(data, dict) else text


async def icon(request: web.Request) -> web.StreamResponse:
    name = request.path.rsplit("/", 1)[-1]
    path = WEB / name
    if name not in ICONS or not path.is_file():
        raise web.HTTPNotFound()
    return web.FileResponse(path, headers={"Content-Type": ICONS[name], "Cache-Control": "public, max-age=86400"})


# Fork feature (repeater strip): network.js and network.css hold the hub layout;
# (manager verbs) verbs.js and verbs.css its controls; (connection history) sessions.js its tab of the History page;
# (stats page) statspage.js and stats.css; (popup close) popups.js and popups.css; (link ISPs) isp.js;
# (callsign names) callsigns.js.
ASSETS = (
    "js/old-names.js", "js/theme.js", "js/popups.js", "js/network.js", "js/isp.js", "js/callsigns.js", "js/verbs.js", "js/advanced.js", "js/sessions.js", "js/statspage.js", "js/drawer.js", "js/app.js",
    "js/netmap-layout.js", "js/netmap-phone.js", "js/netmap-traffic.js", "js/netmap-crowd.js", "js/netmap.js", "js/netmap-far.js", "js/netmap-timer.js", "js/shown-report.js",  # Fork feature (network map)
    "js/history.js", "js/history-actions.js", "js/history-rows.js", "css/history.css",  # Fork feature (History page, #302)
    "js/history-phrases.js",  # Fork feature (readable log rows, #308)
    "js/talk-time.js",  # Fork feature (one talk timer, #204)
    "js/heard-panel.js", "css/heard-panel.css",  # Fork feature (Last heard scrolls back, #205)
    "js/heard-filter.js",  # Fork feature (Last heard filter, #267)
    "js/hub-link-ours.js",  # Fork feature (Link to replaces Add, #270)
    "js/repeater-card.js", "css/repeater-card.css", "js/netmap-cards.js", "css/netmap-cards.css",  # Fork feature (full repeater cards on the map, #209)
    "js/repeater-sections.js", "css/repeater-sections.css",  # Fork feature (the repeater strip goes, #210)
    "js/hub-box.js", "css/hub-box.css",  # Fork feature (stats and buttons in the hub box, #211)
    "js/hub-schedule.js", "css/hub-schedule.css",  # Fork feature (hub schedule, #268)
    "js/bridge-card.js", "css/bridge-card.css",  # Fork feature (bridges, #223)
    "js/stats-fold.js", "css/stats-fold.css",  # Fork feature (stats fold behind an arrow on phones, #215)
    "js/stats-health.js", "css/stats-health.css",  # Fork feature (stats redesign: Repeater health, #233)
    "js/stats-timeline.js", "css/stats-timeline.css",  # Fork feature (stats redesign, #234)
    "js/stats-heatmap.js", "css/stats-heatmap.css",  # Fork feature (stats redesign, #237)
    "js/stats-bands.js", "css/stats-bands.css",  # Fork feature (stats redesign, #239)
    "js/stats-timeline-marks.js", "css/stats-timeline-marks.css",  # Fork feature (stats redesign, #235)
    "js/settings.js", "css/settings.css",  # Fork feature (Settings as one popup, #304)
    "js/node-choice.js", "css/node-choice.css",  # Fork feature (node choice in Settings, #216)
    "js/hub-panels.js",  # Fork feature (joined hubs share one map, #213)
    "js/netmap-watch.js",  # Fork feature (network map)
    "js/key.js", "css/key.css",  # Fork feature (grouped key)
    "js/site-themes.js",  # Fork feature (site themes)
    "js/theme-reset.js",  # Fork feature (theme reset)
    "js/site-logo.js", "css/site-logo.css",  # Fork feature (site logo)
    "js/admin-site.js", "css/admin-site.css",  # Fork feature (Admin page, #299)
    "js/admin-maintenance.js", "css/admin-maintenance.css",  # Fork feature (Admin page: Maintenance, #301)
    "js/expiry.js",  # Fork fix (login expiry)
    "js/admin-users.js", "css/admin-users.css",  # Fork feature (Admin page's Users tab, #307)
    "js/favorites-shown.js",  # Fork fix (favorites on demand)
    "js/favorites-change.js",  # Fork feature (favorites version check)
    "js/keyed.js",  # Fork feature (Keyed column)
    "js/favorites-edit.js",  # Fork feature (favorites Edit list)
    "js/schedule-flags.js",  # Fork feature (failure flags)
    "js/schedule-verbs.js",  # Fork feature (scheduled verbs)
    "js/admin-schedule.js", "css/admin-schedule.css",  # Fork feature (Admin page, #300)
    "js/link-alerts.js",  # Fork feature (scheduled link alerts)
    "js/scheduled-links.js", "css/scheduled-links.css",  # Fork feature (scheduled links)
    "js/access-hubs.js", "css/access-hubs.css",  # Fork feature (Who can connect on several hubs)
    "js/messages.js", "css/messages.css",  # Fork feature (saved messages)
    "js/message-words.js",  # Fork feature (message wording)
    "js/repeater-announce.js",
    "js/message-blanks.js",  # Fork feature (messages with blanks)
    "js/message-schedule.js", "css/message-schedule.css",  # Fork feature (scheduled messages)
    "js/link-ends.js",  # Fork feature (scheduled link countdown, #172)
    "js/open-hub-marks.js", "css/open-hub-marks.css",  # Fork feature (open hubs, #248)
    "js/netmap-dialed.js", "css/netmap-dialed.css",  # Fork feature (map while talking, #256)
    "css/netmap-talk.css",  # Fork feature (map while talking, #255)
    "js/netmap-via.js", "css/netmap-via.css",  # Fork feature (map while talking, #254)
    "js/netmap-spine.js", "css/netmap-spine.css",  # Fork feature (map while talking, #259)
    "js/netmap-lines.js", "css/netmap-lines.css",  # Fork feature (traffic lines, #286)
    "js/netmap-banner.js", "css/netmap-banner.css",  # Fork feature (map while talking, #260)
    "js/netmap-chips.js", "css/netmap-chips.css",  # Fork feature (map while talking, #258)
    "js/netmap-key.js", "css/netmap-key.css",  # Fork feature (map while talking, #261)
    "css/app.css", "css/network.css", "css/verbs.css", "css/advanced.css", "css/stats.css", "css/popups.css", "css/drawer.css",
    "css/netmap.css",  # Fork feature (network map)
    "js/hub-tabs.js", "css/hub-tabs.css",  # Fork feature (network map on the hub cards)
    "js/netmap-details.js", "css/netmap-details.css",  # Fork feature (network map details)
    "js/netmap-only.js", "css/netmap-only.css",  # Fork feature (map-only page)
    "js/pages.js", "css/pages.css", "js/admin-status.js", "js/admin-database.js", "css/admin-database.css",  # Fork feature (Admin page, #298)
    "js/admin-web-sdr.js", "js/admin-web-sdr-copy.js", "css/admin-web-sdr.css",
    "js/web-sdr-lines.js", "js/web-sdr-band.js", "js/web-sdr-radio.js", "js/web-sdr-link.js", "js/web-sdr-when.js", "js/web-sdr-check.js",
    "js/web-sdr-modes.js", "js/web-sdr-bookmarks.js", "js/web-sdr-copy.js", "js/web-sdr-squelch.js", "js/web-sdr-sound.js",
    "js/web-sdr-call.js", "js/web-sdr-listen.js", "js/web-sdr-player.js", "js/web-sdr-picture.js", "js/web-sdr-tuner.js",
    "js/web-sdr-controls.js", "js/web-sdr-marks.js", "js/web-sdr-dock.js", "js/web-sdr-phone.js",
    "css/web-sdr.css", "css/web-sdr-phone.css",
)


def _asset_version() -> str:
    stamps = [(WEB / name).stat().st_mtime_ns for name in ASSETS if (WEB / name).is_file()]
    return format(max(stamps, default=0), "x")


def index(request: web.Request) -> web.Response:
    page = WEB / "index.html"
    if not page.is_file():
        return web.Response(text="dashboard files are missing", status=500)
    version = _asset_version()
    html = page.read_text(encoding="utf-8")
    for name in ASSETS:
        html = html.replace(f'"{name}"', f'"{name}?v={version}"')
    # Fork feature (site stylesheet): linked after the app's CSS.
    html = _with_site_stylesheet(request, html)
    return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-cache"})


# Fork feature (site stylesheet): a site's own CSS, linked after the app's when the
# file exists (no file, no change), plus fonts from a fonts/ folder beside it.
# Both are served from this origin; the CSP keeps the page from loading anything remote.
FONT_TYPES = {".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf", ".otf": "font/otf"}
FONT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}")


def add_site_routes(app: web.Application) -> None:
    """Serve the site stylesheet and its fonts."""
    app.router.add_get("/site/custom.css", site_stylesheet)
    app.router.add_get("/site/fonts/{name}", site_font)


def _site_stylesheet_path(request: web.Request) -> Path | None:
    path = getattr(request.app["engine"].settings, "stylesheet", None)
    return path if path is not None and path.is_file() else None


def _with_site_stylesheet(request: web.Request, html: str) -> str:
    path = _site_stylesheet_path(request)
    if path is None:
        return html
    link = f'  <link rel="stylesheet" href="site/custom.css?v={path.stat().st_mtime_ns:x}">\n'
    return html.replace("</head>", link + "</head>", 1)


async def site_stylesheet(request: web.Request) -> web.StreamResponse:
    """The site's own CSS, when the file exists."""
    path = _site_stylesheet_path(request)
    if path is None:
        raise web.HTTPNotFound()
    return web.FileResponse(path, headers={"Content-Type": "text/css; charset=utf-8", "Cache-Control": "no-cache"})


async def site_font(request: web.Request) -> web.StreamResponse:
    """A font from the fonts folder beside the site stylesheet; only plain font file names."""
    name = request.match_info["name"]
    stylesheet = getattr(request.app["engine"].settings, "stylesheet", None)
    kind = FONT_TYPES.get(Path(name).suffix.lower())
    if stylesheet is None or kind is None or not FONT_NAME.fullmatch(name):
        raise web.HTTPNotFound()
    path = stylesheet.parent / "fonts" / name
    if not path.is_file():
        raise web.HTTPNotFound()
    return web.FileResponse(path, headers={"Content-Type": kind, "Cache-Control": "public, max-age=86400"})


def _user_payload(user) -> dict | None:
    if user is None:
        return None
    return {
        "name": user.name,
        "role": user.role,
        "nodes": list(user.nodes) if user.nodes else None,
    }


async def bootstrap(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    settings = engine.settings
    files = list_files(settings.favorites_dir)
    nodes = []
    for node in settings.nodes:
        if not node.menu:
            continue
        # Fork feature (node roles): each node's role, label and operator, and config order once roles are set.
        nodes.append({"id": node.node, "system": node.system, "voters": node.voters, "extras": node.extras})
        for extra in node.extras:
            nodes.append({"id": extra, "system": node.system, "voters": [], "extras": []})
    shared = display_labels(settings)  # Fork feature (shared labels): only a node that shares its label carries the key
    for item in nodes:
        item.update(asdict(settings.node_info(item["id"])))
        item["tone"] = engine.tone_of(item["id"])  # Fork feature (directory tones): nodes.ini's, else AllStarLink's
        if not item["tone"]:
            del item["tone"]  # Fork feature (repeater tone): only a node with a tone carries the key
        del item["timeout"]  # Fork feature (network map): it goes with the map, which alone uses it
        del item["max_behind"]  # Fork feature (open hubs, #245): it would show how to stay under it
        del item["behind_exempt"]  # Fork feature (open hubs, #250): nor whom it never drops
        for key in ("network_name", "carries", "bridged_to"):  # Fork feature (what a bridge carries, #285)
            if not item[key]:
                del item[key]  # only a bridge that sets one carries the key
        # Fork feature (digital talkers, #227): whether a bridge names its talkers, never where their log is.
        if item.pop("talkers"):
            item["names_talkers"] = True
        # Fork feature (site tag): our own hubs, repeaters and bridges (a role, no operator tag) carry the site's tag.
        if settings.site_tag and item["role"] and not item["operator"]:
            item["site_tag"] = settings.site_tag
        if item["id"] in shared:
            item["display_label"] = shared[item["id"]]
    nodes.sort(key=lambda item: settings.display_key(item["id"]))
    reply = {
        "title": settings.title,
        "callsign": settings.callsign,
        "location": settings.location,
        "welcome": settings.welcome,
        "demo": settings.demo,
        "public": settings.public,
        "needs_setup": engine.auth.user_count() == 0,
        "setup_code_file": (
            str(_setup_code_path(engine)) if _setup_code_required(engine) and engine.auth.user_count() == 0 else None
        ),
        "admin_tools": engine.admin.enabled,
        "dvswitch": [node for node in engine.dvswitch.nodes() if node in settings.monitored_ids()],
        "user": _user_payload(request["user"]),
        "nodes": nodes,
        # Fork feature (node roles): whether the hub layout is on.
        "network": settings.has_roles(),
        "sessions": engine.sessions is not None,
        "stats_page": engine.daily is not None and stats_on(settings),
        "groups": [
            # Fork feature (node roles): config order once roles are set.
            {"name": group.name, "nodes": sorted(group.nodes, key=settings.display_key), "system": group.system}
            for group in settings.groups
        ],
        "favorites": files,
        # Fork fix (command templates): raw templates go to operator accounts and admins only.
        "commands": _command_items(settings) if _require(request, "operator") else [],
        "site_theme": _site_theme(engine),
        "disconnect_first_default": _disconnect_first_default(engine),
    }
    # Fork feature (repeater tile figures): today's counters, as the socket sends them, so tiles show them at once.
    today = engine.today_counters(time.time()) if limited_view.may_see_activity(request) else None
    if today is not None:
        reply["today"] = today
    # Fork feature (site tag colors): the colors of the tags on the page's nodes, on hub networks; absent when none.
    colors = tag_colors.carried(settings.site_tag_colors, nodes) if settings.has_roles() else {}
    if colors:
        reply["site_tag_colors"] = colors
    listed = site_themes.listed(engine.auth)  # Fork feature (site themes): absent when the site has none
    if listed:
        reply["site_themes"] = limited_view.public_site_themes(listed)
    # Fork feature (theme reset): when an admin last reset everyone's theme; absent until the first time.
    reset_at = theme_reset.last(engine.auth) if limited_view.may_see_theme_reset(request) else None
    if reset_at is not None:
        reply["theme_reset"] = reset_at
    # Fork feature (site logo): the version to load it by; absent when the site has none.
    logo = site_logo.version(engine.auth) if limited_view.may_see_logo(request) else None
    if logo is not None:
        reply["site_logo"] = logo
    # Fork fix (login expiry): when a logged-in user's login runs out, so the page can say so; absent otherwise.
    expires = limited_view.login_expires(request)
    if expires is not None:
        reply["login_expires"] = expires
    network_map = limited_view.network_map(request)  # Fork feature (network map): absent when off
    if network_map is not None:
        reply["network_map"] = network_map
    sdr = limited_view.public_web_sdr(request)  # absent without one, and for whoever may not have it
    if sdr is not None:
        reply["web_sdr"] = sdr
    sdr_setup = limited_view.web_sdr_setup(request)
    if sdr_setup is not None:
        reply["web_sdr_setup"] = sdr_setup
    # Fork feature (public limited): with limited, someone who isn't logged in gets no setup facts.
    return web.json_response(limited_view.trim_bootstrap(request, reply))


def _site_theme(engine: Engine) -> dict | None:
    # Fork feature (site themes): with its list entry's key, so the page knows which of the site's themes it is.
    return site_themes.default(engine.auth)


def _disconnect_first_default(engine: Engine) -> bool:
    raw = (engine.auth.get_setting("disconnect_first") or "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


async def site_theme_set(request: web.Request) -> web.Response:
    if _require(request, "admin") is None:
        return web.json_response({"error": "admin required"}, status=401)
    engine: Engine = request.app["engine"]
    body = await _json(request)
    # Fork feature (site themes): the outgoing custom default stays in the site's themes, and a new one joins them.
    theme = site_themes.set_default(engine.auth, body.get("theme"))
    _log(request, "set site theme", detail=themes.label(theme))
    return web.json_response(site_themes.reply(engine.auth))


async def site_theme_reset(request: web.Request) -> web.Response:
    """Fork feature (theme reset): have every browser drop its theme pick once, on its next page load."""
    if _require(request, "admin") is None:
        return web.json_response({"error": "admin required"}, status=401)
    engine: Engine = request.app["engine"]
    at = theme_reset.reset(engine.auth)
    _log(request, "reset everyone's theme", detail=f"to the site default, {themes.label(site_themes.default(engine.auth))}")
    return web.json_response({**site_themes.reply(engine.auth), "theme_reset": at})


# Fork feature (site themes): admins add, rename and remove the site's own custom themes; site_themes.py does the work.

def _site_themes_route(action: str, change: Callable[..., str]) -> Handler:
    """An admin's change to the site's themes, logged as ``action`` with the detail ``change`` returns."""

    async def handler(request: web.Request) -> web.Response:
        if _require(request, "admin") is None:
            return web.json_response({"error": "admin required"}, status=401)
        engine: Engine = request.app["engine"]
        body = await _json(request) if request.body_exists else {}
        try:
            detail = change(engine.auth, request.match_info.get("key", ""), body)
        except site_themes.UnknownTheme:
            return web.json_response({"error": site_themes.NOT_FOUND}, status=404)
        _log(request, action, detail=detail)
        return web.json_response(site_themes.reply(engine.auth))

    return handler


site_themes_add = _site_themes_route("add site theme", site_themes.add_request)
site_themes_rename = _site_themes_route("rename site theme", site_themes.rename_request)
site_themes_delete = _site_themes_route("remove site theme", site_themes.remove_request)


async def site_disconnect_first_set(request: web.Request) -> web.Response:
    if _require(request, "admin") is None:
        return web.json_response({"error": "admin required"}, status=401)
    engine: Engine = request.app["engine"]
    body = await _json(request)
    enabled = bool(body.get("enabled"))
    engine.auth.set_setting("disconnect_first", "yes" if enabled else "no")
    _log(request, "set disconnect first default", detail="on" if enabled else "off")
    return web.json_response({"disconnect_first_default": enabled})


def _host_facts() -> dict:
    """Vitals for the dashboard host (the top-bar pill), not remote AllStar nodes.

    Temp uses the same hwmon/thermal_zone0 path as the node-status updater so a
    single-box install does not show two different sensors. Disk percent is an
    integer like ``df`` Use%% on ``/``.
    """
    facts: dict = {}
    load_path = Path("/proc/loadavg")
    if load_path.is_file():
        facts["load"] = load_path.read_text(encoding="utf-8").split()[:3]
    temp_c = sysinfo.cpu_temp_c()
    if temp_c is not None:
        facts["temp_c"] = temp_c
    usage = shutil.disk_usage("/")
    facts["disk_free_gb"] = round(usage.free / 1024**3, 1)
    facts["disk_pct"] = round(100 * usage.used / usage.total) if usage.total else None
    # Fork fix (machine stats in the header pill): uptime and levels for the pill's detail.
    uptime = Path("/proc/uptime")
    if uptime.is_file():
        facts["uptime"] = float(uptime.read_text(encoding="utf-8").split()[0])
    facts["cores"] = os.cpu_count() or 1
    facts["levels"] = sysinfo.health_levels(facts)
    return facts


async def health(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    reply = {
        "ok": True,
        "demo": engine.settings.demo,
        "watching": sorted(engine.hub.wanted()),
    }
    # Fork fix (public none): the login screen needs ok/demo/watching, not the machine's vitals.
    # Fork feature (public limited): nor does someone who isn't logged in with limited.
    if limited_view.may_see_host(request):
        reply["host"] = _host_facts()
    return web.json_response(reply)


FAILURE_WINDOW = 300
FAILURE_LIMIT = 8
# Fork feature (action log): the most of a typed login name kept, the longest name USERNAME_RE accepts.
TYPED_NAME_LIMIT = 32


def _recent_failures(engine: Engine, peer: str, now: float) -> list[float]:
    """Failed attempts from ``peer`` in the last five minutes; stale peers are dropped."""
    failures = engine.login_failures
    for other in [key for key, stamps in failures.items() if not stamps or now - stamps[-1] >= FAILURE_WINDOW]:
        failures.pop(other, None)
    return [stamp for stamp in failures.get(peer, []) if now - stamp < FAILURE_WINDOW]


def _reserve_attempt(engine: Engine, peer: str, now: float) -> bool:
    """Count an attempt as failed before checking it, or refuse when the peer is at the limit.

    The check and the write happen with no await between them, so requests
    that verify at the same time each take their own slot. A right password
    gives its own slot back with _release_attempt.
    """
    recent = _recent_failures(engine, peer, now)
    if len(recent) >= FAILURE_LIMIT:
        return False
    engine.login_failures[peer] = recent + [now]
    return True


def _release_attempt(engine: Engine, peer: str, now: float) -> None:
    """Give back a slot taken by _reserve_attempt once the password proved right."""
    stamps = engine.login_failures.get(peer)
    if stamps and now in stamps:
        stamps.remove(now)


def _new_lockout(engine: Engine, peer: str, now: float) -> bool:
    """Fork feature (action log): whether a refused login starts a new lockout, so each one is logged once.

    While ``peer`` is locked out no attempt is let through, so a lockout already
    logged after its newest attempt is the same one.
    """
    logged = engine.login_lockouts
    for other in [key for key, stamp in logged.items() if now - stamp >= FAILURE_WINDOW]:
        logged.pop(other)
    newest = max(engine.login_failures.get(peer, []), default=0.0)
    if peer in logged and logged[peer] >= newest:
        return False
    logged[peer] = now
    return True


def _cookie_name(request: web.Request) -> str:
    """HTTPS and plain HTTP on the same host keep separate sessions.

    Cookies ignore the port, and a browser will not let an http:// page
    replace a Secure cookie, so a shared name breaks login on one of them.
    """
    return SECURE_COOKIE if request.secure else COOKIE


def _set_cookie(response: web.Response, request: web.Request, token: str, max_age: int = 12 * 3600) -> None:
    response.set_cookie(
        _cookie_name(request), token, max_age=max_age, httponly=True, samesite="Lax", secure=request.secure, path="/",
    )


async def setup(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    if engine.auth.user_count() != 0:
        return web.json_response({"error": "setup is already complete"}, status=409)
    body = await _json(request)
    if _setup_code_required(engine):
        # Fork fix (per-network limits): attempts count per IPv6 /64 (#64).
        peer = limit_key(request.remote or "local")
        now = time.time()
        recent = _recent_failures(engine, peer, now)
        if len(recent) >= FAILURE_LIMIT:
            return web.json_response({"error": "too many attempts; wait a few minutes"}, status=429)
        if not setup_code_matches(_setup_code_path(engine), str(body.get("code") or "")):
            engine.login_failures[peer] = recent + [now]
            return web.json_response({"error": "that setup code is not right"}, status=403)
    name = str(body.get("username") or "").strip()
    password = str(body.get("password") or "")
    engine.auth.create_user(name, password, "admin")
    _setup_code_path(engine).unlink(missing_ok=True)
    log.warning("setup: created admin account %s", name)
    _log(request, "create admin account", user=name)
    user = engine.auth.get_user(name)
    token = engine.auth.create_session(user)
    response = web.json_response({"user": _user_payload(user)})
    _set_cookie(response, request, token)
    return response


async def login(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    # Fork fix (per-network limits): attempts count per IPv6 /64; the action log keeps the full address.
    peer = limit_key(request.remote or "local")
    now = time.time()
    if not _reserve_attempt(engine, peer, now):
        # Fork feature (action log): a lockout is logged with the address, once rather than per request.
        if _new_lockout(engine, peer, now):
            _log(request, "login locked out", detail="too many login attempts", result=REFUSED)
        return web.json_response({"error": "too many login attempts"}, status=429)
    body = await _json(request)
    name = str(body.get("username") or "").strip()
    account = engine.auth.login_name(name)  # Fork feature (usernames in any case)
    user = await engine.auth.verify_async(account, str(body.get("password") or ""))
    if user is None:
        known = engine.auth.get_user(account) is not None
        # Fork feature (action log): a failed login is logged as failed, with the name as typed (no longer than a
        # real one), known or not.
        _log(request, "login failed", user=name[:TYPED_NAME_LIMIT], detail="" if known else UNKNOWN_USERNAME,
             result=FAILED)
        return web.json_response({"error": "login failed"}, status=401)
    _release_attempt(engine, peer, now)
    _log(request, "log in", user=user.name)
    token = engine.auth.create_session(user)
    response = web.json_response({"user": _user_payload(user)})
    _set_cookie(response, request, token)
    return response


async def logout(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    if request["user"] is not None:
        _log(request, "log out")
    engine.auth.drop_session(request["token"])
    response = web.json_response({"ok": True})
    # Not del_cookie: Debian 12's aiohttp (3.8.4) can't make it Secure, and over HTTPS a browser ignores it without that.
    _set_cookie(response, request, "", max_age=0)
    return response


def _log(request: web.Request, action: str, *, user: str | None = None, result: str = DONE, **fields: str) -> None:
    """Record an action from a handler. Pass ``result=REFUSED`` or ``FAILED`` when it did not happen.

    Fork feature (action log): the result. Handlers that return or raise an error without calling this get a refused
    or failed row from ``guard`` instead.
    """
    if user is None:
        user = request["user"].name if request["user"] is not None else ""
    if result != DONE:
        request["logged_unfinished"] = True
    request.app["engine"].record(user, action, peer=request.remote or "", result=result, **fields)


def _require(request: web.Request, role: str):
    user = request["user"]
    if user is None or not user.allows(role):
        return None
    return user


# Fork feature (action log): filters, choices for the page's lists, and CSV.

def _hours_since(request: web.Request) -> float | None:
    """The time ``hours`` in the query string reaches back to, or None when it is not given."""
    query = request.query
    if not query.get("hours"):
        return None
    try:
        hours = float(query["hours"])
    except ValueError as exc:
        raise ValueError("hours must be a number") from exc
    if not 0 < hours < 1e6:
        raise ValueError("hours must be above zero")
    return time.time() - hours * 3600


def _action_filters(request: web.Request) -> dict:
    """The action log filters in the query string: hours back, user, action, node, result, and search words."""
    query = request.query
    filters: dict = {"query": query.get("q", "")[:200]}
    if query.get("hours"):
        filters["since"] = _hours_since(request)
    for key in ("user", "action", "node", "result"):
        if key in query:
            filters[key] = query[key]
    if filters.get("result") not in (None, *RESULTS):
        raise ValueError(f"result must be one of {', '.join(RESULTS)}")
    return filters


async def actions_list(request: web.Request) -> web.Response:
    # Fork feature (operators' Action log, #303): operators read it too, as action_kinds.py lets them.
    user = _require(request, "operator")
    if user is None:
        return web.json_response({"error": "operator required"}, status=401)
    engine: Engine = request.app["engine"]
    if engine.actions is None:
        return web.json_response({"items": [], "keep_days": 0, "choices": {"users": [], "actions": [], "nodes": []}})
    # Fork feature (action log): filters, and the choices for the page's lists.
    try:
        limit = int(request.query.get("limit", "200"))
        before = float(request.query["before"]) if request.query.get("before") else None
        before_id = int(request.query["before_id"]) if request.query.get("before_id") else None
    except ValueError as exc:
        raise ValueError("limit, before and before_id must be numbers") from exc
    if before_id is not None and not 0 <= before_id < 2**63:  # Fork fix (#303): more than SQLite can hold
        raise ValueError("before_id must be an entry's id")
    filters = _action_filters(request)
    view = action_kinds.view_for(user)
    items = engine.actions.recent(limit, before, before_id, view=view, **filters)
    return web.json_response({
        "items": items,
        "keep_days": engine.actions.keep_days,
        "choices": engine.actions.choices(filters.get("since"), view=view),
    })


CSV_COLUMNS = ("time", "user", "action", "result", "node", "target", "detail", "from")


def _csv_cell(value: str) -> str:
    """Text a spreadsheet will show as typed rather than run as a formula."""
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


async def actions_csv(request: web.Request) -> web.Response:
    """The action log entries matching the page's filters, as CSV; an operator's as ``actions_list`` gives them."""
    user = _require(request, "operator")
    if user is None:
        return web.json_response({"error": "operator required"}, status=401)
    engine: Engine = request.app["engine"]
    filters = _action_filters(request)
    out = io.StringIO()
    writer = csv.writer(out)
    view = action_kinds.view_for(user)
    # Fork feature (operators' Action log): "from", the address, is the last column, and only an admin's.
    writer.writerow(CSV_COLUMNS if view is None else CSV_COLUMNS[:-1])
    for row in engine.actions.export(view=view, **filters) if engine.actions is not None else []:
        when = datetime.fromtimestamp(row["at"]).astimezone().isoformat(timespec="seconds")
        fields = (row["user"], row["action"], row["result"], row["node"], row["target"], row["detail"],
                  *([row["peer"]] if view is None else []))
        writer.writerow([when, *(_csv_cell(value) for value in fields)])
    name = f"asl-rm-action-log-{time.strftime('%Y%m%d-%H%M')}.csv"
    return web.Response(
        text=out.getvalue(),
        content_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"},
    )


async def users_list(request: web.Request) -> web.Response:
    if _require(request, "admin") is None:
        return web.json_response({"error": "admin required"}, status=401)
    engine: Engine = request.app["engine"]
    # Fork feature (Users tab, #307): the nodes to limit an account to, and each one's last login, when
    # there is an action log to read it from.
    reply = {"users": engine.auth.list_users(), "nodes": engine.settings.display_order()}
    if engine.actions is not None:
        logins = engine.actions.last_logins()
        for user in reply["users"]:
            user["last_login"] = logins.get(user["name"])
        reply["login_days"] = engine.actions.keep_days
    return web.json_response(reply)


async def users_create(request: web.Request) -> web.Response:
    if _require(request, "admin") is None:
        return web.json_response({"error": "admin required"}, status=401)
    body = await _json(request)
    nodes = _nodes_field(body)
    name = str(body.get("username") or "").strip()
    role = str(body.get("role") or "operator")
    request.app["engine"].auth.create_user(name, str(body.get("password") or ""), role, nodes or None)
    _log(request, "add user", target=name, detail=f"{role}, {'nodes ' + ', '.join(map(str, nodes)) if nodes else 'all nodes'}")
    return web.json_response({"ok": True})


def _nodes_field(body: dict) -> list[str] | None:
    nodes = body.get("nodes")
    if isinstance(nodes, str):
        nodes = [part.strip() for part in nodes.split(",") if part.strip()]
    if nodes is not None and not isinstance(nodes, list):
        raise ValueError("node limit must be a list of node numbers")
    return nodes or None


async def users_update(request: web.Request) -> web.Response:
    if _require(request, "admin") is None:
        return web.json_response({"error": "admin required"}, status=401)
    engine: Engine = request.app["engine"]
    name = request.match_info["name"]
    current = engine.auth.get_user(name)
    if current is None:
        return web.json_response({"error": "user was not found"}, status=404)
    body = await _json(request)
    role = str(body.get("role") or current.role)
    nodes = _nodes_field(body) if "nodes" in body else list(current.nodes or []) or None
    admins = [item for item in engine.auth.list_users() if item["role"] == "admin"]
    if current.role == "admin" and role != "admin" and len(admins) == 1:
        return web.json_response({"error": "the last admin must stay an admin"}, status=400)
    password = str(body.get("password") or "")
    keep_token = request["token"] if name == request["user"].name else None
    engine.auth.update_user(name, role, nodes, password, keep_token=keep_token)
    changes = [role, f"nodes {', '.join(map(str, nodes))}" if nodes else "all nodes"]
    if password:
        changes.append("password reset")
    _log(request, "edit user", target=name, detail=", ".join(changes))
    return web.json_response({"ok": True})


async def account_password(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    user = request["user"]
    if user is None:
        return web.json_response({"error": "login required"}, status=401)
    peer = limit_key(request.remote or "local")  # Fork fix (per-network limits)
    now = time.time()
    if not _reserve_attempt(engine, peer, now):
        return web.json_response({"error": "too many attempts; wait a few minutes"}, status=429)
    body = await _json(request)
    if await engine.auth.verify_async(user.name, str(body.get("current") or "")) is None:
        return web.json_response({"error": "your current password is not right"}, status=403)
    _release_attempt(engine, peer, now)
    engine.auth.set_password(user.name, str(body.get("password") or ""), keep_token=request["token"])
    _log(request, "change password")
    return web.json_response({"ok": True})


async def users_delete(request: web.Request) -> web.Response:
    actor = _require(request, "admin")
    if actor is None:
        return web.json_response({"error": "admin required"}, status=401)
    engine: Engine = request.app["engine"]
    name = request.match_info["name"]
    users = engine.auth.list_users()
    admins = [item for item in users if item["role"] == "admin"]
    if len(admins) == 1 and admins[0]["name"] == name:
        return web.json_response({"error": "the last admin cannot be removed"}, status=400)
    engine.auth.delete_user(name)
    _log(request, "remove user", target=name)
    return web.json_response({"ok": True})


def _favorite_view(engine: Engine, item: Favorite) -> dict:
    row = engine.directory.rows.get(item.node or "", {})
    return {
        "label": item.label,
        "node": item.node,
        "header": item.header,
        "only": None if item.section == GENERAL else item.section,  # Fork feature (favorites Edit list)
        "call": row.get("call", ""),
        "detail": row.get("desc", ""),
        "location": row.get("location", ""),
    }


async def favorites_get(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    if engine.settings.public == "none" and request["user"] is None:
        return web.json_response({"error": "login required"}, status=401)
    name = request.query.get("file") or engine.favorite_file
    try:
        items, version = read_versioned(engine.settings.favorites_dir, name)  # Fork feature (favorites version check)
    except FileNotFoundError:
        return web.json_response({"error": "favorites file was not found"}, status=404)
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)
    activities = engine.hub.kept[socket_messages.STATS]
    return web.json_response({
        "file": name,
        "version": version,  # Fork feature (favorites version check)
        "items": [_favorites_mark_locked(request, _favorite_view(engine, item), item) for item in items],
        "stats": {item.node: activities[item.node] for item in items if item.node and item.node in activities},
    })


async def favorites_add(request: web.Request) -> web.Response:
    if _require(request, "operator") is None:
        return web.json_response({"error": "operator required"}, status=401)
    engine: Engine = request.app["engine"]
    body = await _json(request)
    name = str(body.get("file") or engine.favorite_file)
    section = _favorites_section(request, body)  # Fork feature (per-node favorites): [general] or one of our nodes
    # Fork feature (favorites version check): refused with a 409 when the file changed since the page loaded it.
    items = load_current(engine.settings.favorites_dir, name, body.get("version"), missing_ok=True)
    node = str(body.get("node") or "").strip()
    if "heading" in body:  # Fork feature (favorites Edit list): Add heading
        items, heading = add_heading(items, body.get("heading"), section)
        target = heading.label
    else:
        items = add_favorite(items, node, str(body.get("label") or ""), section)
        target = node
    try:
        save_file(engine.settings.favorites_dir, name, items)
    except OSError as exc:
        return web.json_response({"error": f"could not save {name}: {exc.strerror or exc}"}, status=500)
    _log(request, _favorites_add_label(body), target=target, detail=name)
    return web.json_response({"ok": True})


def _favorites_section(request: web.Request, body: dict) -> str:
    """Fork feature (per-node favorites): the section an Add or Add heading writes to, ``[general]`` by default, or
    Edit list's Show on moves an entry to.

    "Show on" one node is for a site with node roles, and only for one of our nodes the user may control (the same
    gate as the node's other controls).
    """
    section = str(body.get("section") or GENERAL).strip()
    if section == GENERAL:
        return GENERAL
    if not request.app["engine"].settings.has_roles():
        raise ValueError("a favorite can be shown on one node only on a site with node roles")
    _access_node(request, section, "operator")
    return section


def _favorites_entry_gate(request: web.Request, section: object) -> None:
    """Fork feature (per-node favorites): an entry in one of our nodes' sections is changed only by someone who may
    control that node, the same gate as adding there. ``[general]`` and a section for a node that isn't ours (left
    over from a Supermon file, so it can still be cleaned up) are open to every operator. A site without node roles
    has no "Show on", so its sections have no gate."""
    if _favorites_gated(request, section):
        _access_node(request, section, "operator")


def _favorites_gated(request: web.Request, section: object) -> bool:
    """Fork feature (per-node favorites): whether ``section`` is one of our nodes' on a site with node roles."""
    settings = request.app["engine"].settings
    return isinstance(section, str) and settings.has_roles() and section in settings.monitored_ids()


def _favorites_mark_locked(request: web.Request, view: dict, item: Favorite) -> dict:
    """Fork fix (favorites follow-ups, #135): ``locked`` on an entry an operator may not change, by
    ``_favorites_entry_gate``'s rule, so the page needn't know every node (it isn't told about ``menu = no`` ones).
    Absent for everyone and everything else."""
    user = _require(request, "operator")
    if user is not None and _favorites_gated(request, item.section) and not user.can_command(item.section):
        view["locked"] = True
    return view


async def favorites_delete(request: web.Request) -> web.Response:
    if _require(request, "operator") is None:
        return web.json_response({"error": "operator required"}, status=401)
    engine: Engine = request.app["engine"]
    body = await _json(request)
    name = str(body.get("file") or engine.favorite_file)
    try:
        # Fork feature (favorites version check): refused with a 409 when the file changed since the page loaded it.
        items = load_current(engine.settings.favorites_dir, name, body.get("version"))
    except FileNotFoundError:
        return web.json_response({"error": "favorites file was not found"}, status=404)
    node = str(body.get("node") or "").strip()
    if "at" in body:  # Fork feature (favorites Edit list): one entry by its place, so a Heading can go too
        _favorites_entry_gate(request, body.get("section"))  # Fork feature (per-node favorites)
        items, entry = remove_entry(items, body.get("section"), body.get("at"))
        node = entry_target(entry)
    else:
        for item in items:  # Fork feature (per-node favorites): by node, the gate of the section it is in
            if item.node == node:
                _favorites_entry_gate(request, item.section)
        items = remove_favorite(items, node)
    try:  # Fork feature (favorites Edit list): a clean error, as Add and Edit give
        save_file(engine.settings.favorites_dir, name, items)
    except OSError as exc:
        return web.json_response({"error": f"could not save {name}: {exc.strerror or exc}"}, status=500)
    _log(request, "remove favorite", target=node, detail=name)
    return web.json_response({"ok": True})


async def favorites_edit(request: web.Request) -> web.Response:
    """Fork feature (favorites Edit list): rename an entry (``label``), move it up or down its section (``move``), or,
    on a site with node roles, move it to the end of another section (``to``: ``general`` or one of our nodes).

    The entry is named by ``section`` and its place ``at`` in it, which the version check makes safe. A move at the
    section's end, or to the section it is in, changes nothing and isn't logged.
    """
    if _require(request, "operator") is None:
        return web.json_response({"error": "operator required"}, status=401)
    engine: Engine = request.app["engine"]
    body = await _json(request)
    name = str(body.get("file") or engine.favorite_file)
    _favorites_entry_gate(request, body.get("section"))  # Fork feature (per-node favorites)
    to = _favorites_show_on_to(request, body) if "to" in body else None  # Fork feature (per-node favorites): Show on
    # Read, check and save with no await in between, so no other change can land between the check and the write.
    try:
        current = load_current(engine.settings.favorites_dir, name, body.get("version"))
    except FileNotFoundError:
        return web.json_response({"error": "favorites file was not found"}, status=404)
    if "move" in body:
        items, entry = move_entry(current, body.get("section"), body.get("at"), body.get("move"))
    elif to is not None:
        items, entry = show_on(current, body.get("section"), body.get("at"), to)
    elif "label" in body:
        items, entry = rename_entry(current, body.get("section"), body.get("at"), body.get("label"))
    else:
        raise ValueError("nothing to change")
    if items is current:
        return web.json_response({"ok": True})
    try:
        save_file(engine.settings.favorites_dir, name, items)
    except OSError as exc:
        return web.json_response({"error": f"could not save {name}: {exc.strerror or exc}"}, status=500)
    detail = name if to is None else f"{name}, [{entry.section}] to [{to}]"  # Fork feature (per-node favorites)
    _log(request, _favorites_edit_label(body), target=entry_target(entry), detail=detail)
    return web.json_response({"ok": True})


def _favorites_show_on_to(request: web.Request, body: dict) -> str:
    """Fork feature (per-node favorites, #136): the section Edit list's Show on moves an entry to. Only
    on a site with node roles, even to ``[general]``, and only to a node the user may control (``_favorites_section``);
    the entry's own section has passed ``_favorites_entry_gate``."""
    if not request.app["engine"].settings.has_roles():
        raise ValueError("a favorite can be shown on one node only on a site with node roles")
    return _favorites_section(request, {"section": body.get("to")})


async def favorites_watch(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    if engine.settings.public == "none" and request["user"] is None:
        return web.json_response({"error": "login required"}, status=401)
    body = await _json(request)
    name = str(body.get("file") or "favorites.ini")
    # Validate the name before the scanner follows it.
    try:
        load_file(engine.settings.favorites_dir, name)
    except FileNotFoundError:
        return web.json_response({"error": "favorites file was not found"}, status=404)
    # The scanner is shared by every browser, so only operators may move it.
    if _require(request, "operator") is not None:
        engine.favorite_file = name
    return web.json_response({"ok": True, "file": name, "watching": engine.favorite_file})


async def heard(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    known = set(engine.settings.monitored_ids())
    asked = [part.strip() for part in request.query.get("nodes", "").split(",") if part.strip()]
    nodes = [node for node in asked if node in known] if asked else sorted(known)
    try:
        limit = int(request.query.get("limit", "50"))
    except ValueError as exc:
        raise ValueError("limit must be a number") from exc
    kerchunks = request.query.get("kerchunks", "yes").strip().lower() not in {"no", "false", "0"}
    # Fork feature (Last heard filter, #267): only what started on these nodes; it only narrows.
    origin = request.query.get("origin", "no").strip().lower() in {"yes", "true", "1"}
    return web.json_response(engine.heard(nodes, limit, kerchunks=kerchunks, origin=origin))


async def totals(request: web.Request) -> web.Response:
    """Fork feature (daily totals): sums by day, week, month or year; ``from``/``to`` default to today."""
    engine: Engine = request.app["engine"]
    if engine.daily is None or not engine.settings.history_enabled:
        return web.json_response({"enabled": False})
    today = engine.daily.day(time.time())
    known = engine.settings.display_order()
    asked = [part.strip() for part in request.query.get("nodes", "").split(",") if part.strip()]
    unknown = [node for node in asked if node not in known]
    if unknown:
        raise ValueError(f"unknown node {unknown[0][:20]}")
    found = engine.daily.range(
        request.query.get("from", today),
        request.query.get("to", request.query.get("from", today)),
        request.query.get("by", "day"),
        [node for node in known if node in asked] if asked else known,
    )
    return web.json_response({"enabled": True, "timezone": engine.settings.timezone or _local_zone(), "today": today, **found})


# Fork feature (connection history): public like Last heard, but only operators and admins get IP addresses
# and ISPs, and an operator limited to some nodes only on those nodes' sessions.

SESSION_COLUMNS = (
    "connected", "disconnected", "seconds", "on", "node", "description", "class", "direction", "keyups",
    "talk_seconds", "drop_reason",  # Fork feature (open hubs, #251): limited_view cuts it where it doesn't go
)


def _session_filters(request: web.Request) -> dict:
    """The connection history filters: hours back, node it's on, class, active or ended, and search words."""
    engine: Engine = request.app["engine"]
    query = request.query
    filters: dict = {"query": query.get("q", "")[:200], "private": _sees_private(request)}
    if query.get("hours"):
        filters["since"] = _hours_since(request)
    if query.get("node"):
        if query["node"] not in engine.settings.monitored_ids():
            raise ValueError(f"unknown node {query['node'][:20]}")
        filters["node"] = query["node"]
    if query.get("class"):
        if query["class"] not in SESSION_CLASSES:
            raise ValueError(f"class must be one of {', '.join(SESSION_CLASSES)}")
        filters["cls"] = query["class"]
    if query.get("state"):
        if query["state"] not in SESSION_STATES:
            raise ValueError(f"state must be one of {', '.join(SESSION_STATES)}")
        filters["state"] = query["state"]
    return filters


def _sees_private(request: web.Request) -> SessionPrivate:
    """Whose IP and ISP the user sees: every session's, those on the nodes they may command, or none."""
    user = _require(request, "operator")
    if user is None:
        return False
    if user.allows("admin") or user.nodes is None:
        return True
    return frozenset(user.nodes)


async def sessions_list(request: web.Request) -> web.Response:
    """Fork feature (connection history): matching sessions, with IP addresses only for those who may see them."""
    engine: Engine = request.app["engine"]
    if engine.sessions is None:
        return web.json_response({"enabled": False, "items": []})
    try:
        limit = int(request.query.get("limit", "500"))
    except ValueError as exc:
        raise ValueError("limit must be a number") from exc
    filters = _session_filters(request)
    private = filters["private"]
    store = engine.session_store
    payload = {
        "enabled": True,
        "keep_days": store.keep_days,
        "private": bool(private),
        "total": store.count(**filters),
        "items": [public_view(item, private) for item in store.find(limit, **filters)],
    }
    limited_view.trim_drop_reasons(request, payload["items"])  # Fork feature (open hubs, #251)
    # Fork feature (ISP short names): the page shows the short name, with the full one as its tooltip. Only where
    # the ISP itself is sent; the CSV keeps the full name.
    for item in payload["items"]:
        if "isp" in item:
            item["isp_short"] = isp_short_name(item["isp"], engine.settings.isp_names)
    if private:
        # Fork feature (ISP lookup): whether there is a database, for the ISP column and DB-IP's credit.
        isp = engine.sessions.isp
        payload["isp"] = isp is not None and isp.available()
    return web.json_response(payload)


async def sessions_csv(request: web.Request) -> web.Response:
    """Fork feature (connection history): every matching session as CSV, private fields as for the list."""
    engine: Engine = request.app["engine"]
    if engine.sessions is None:
        return web.json_response({"error": "connection history is off"}, status=404)
    filters = _session_filters(request)
    private = filters["private"]
    out = io.StringIO()
    writer = csv.writer(out)
    columns = limited_view.trim_drop_reason_column(request, SESSION_COLUMNS)  # Fork feature (open hubs, #251)
    writer.writerow(columns + (SESSION_PRIVATE if private else ()))

    def stamp(value: float | None) -> str:
        return "Active" if value is None else datetime.fromtimestamp(value).astimezone().isoformat(timespec="seconds")

    for item in engine.session_store.export(**filters):
        item = public_view(item, private)
        texts = (item["node"], item["remote"], item["desc"], item["class"], item["direction"])
        row = [stamp(item["connected"]), stamp(item["disconnected"]), item["seconds"], *(_csv_cell(text) for text in texts),
               item["keyups"], item["talk_seconds"]]
        row += [_csv_cell(item.get("drop_reason") or "")] if "drop_reason" in columns else []  # #251
        writer.writerow(row + [_csv_cell(item.get(key) or "") for key in SESSION_PRIVATE if private])
    name = f"asl-rm-connections-{time.strftime('%Y%m%d-%H%M')}.csv"
    return web.Response(
        text=out.getvalue(),
        content_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"},
    )


async def link_isps(request: web.Request) -> web.Response:
    """Fork feature (link ISPs): the session ISPs of open links and Last heard app users, per session as for the list."""
    private = _sees_private(request)
    if not private:
        # The same answer whether or not history is on or anything is known.
        return web.json_response({"error": "operator login required"}, status=403)
    engine: Engine = request.app["engine"]
    if engine.sessions is None:
        return web.json_response({"enabled": False})
    heard = link_isp.heard_rows(request.query.get("heard", ""), engine.settings.monitored_ids())
    found = link_isp.found(engine.sessions, engine.session_store, private, heard, engine.settings.isp_names)
    return web.json_response({"enabled": True, **found})


def _local_zone() -> str:
    return datetime.now().astimezone().tzname() or ""


async def directory_search(request: web.Request) -> web.Response:
    if _require(request, "viewer") is None:
        raise web.HTTPUnauthorized(
            text=json.dumps({"error": "login required"}),
            content_type="application/json",
        )
    engine: Engine = request.app["engine"]
    query = request.query.get("q", "").strip()[:64]
    try:
        limit = max(1, min(int(request.query.get("limit", "25")), 100))
    except ValueError as exc:
        raise ValueError("limit must be a number") from exc
    if len(query) < 2:
        return web.json_response({"query": query, "items": [], "total": 0})
    rows = engine.directory.rows
    items, total = search_directory(rows, query, limit)
    for item in items:
        override = engine.settings.overrides.get(item["node"])
        if override:
            item["desc"] = override
    if len(query) >= 4 and NODE_RE.fullmatch(query) and query not in rows:
        items.insert(0, {"node": query, "call": "", "desc": engine.describe(query), "location": ""})
        total += 1
    return web.json_response({"query": query, "items": items, "total": total})


def _access_node(request: web.Request, local: str, role: str):
    """The user, when they hold ``role`` and may control ``local``."""
    engine: Engine = request.app["engine"]
    user = _require(request, role)
    if user is None:
        raise web.HTTPUnauthorized(text=json.dumps({"error": f"{role} required"}), content_type="application/json")
    if local not in engine.settings.monitored_ids() or not user.can_command(local):
        raise web.HTTPForbidden(text=json.dumps({"error": "not allowed on this node"}), content_type="application/json")
    return user


async def access_get(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    local = request.query.get("node", "").strip()
    # Fork feature (operators' allow list): on a hub network a repeater's lists are an admin's.
    _access_node(request, local, "operator" if not engine.settings.has_roles() or _is_hub(engine, local) else "admin")
    lists = await engine.access_lists(local)
    return web.json_response({"node": local, "allow": lists["allowlist"], "deny": lists["denylist"]})


def _is_hub(engine: Engine, node: str) -> bool:
    return node in engine.settings.monitored_ids() and engine.settings.node_info(node).role == "hub"


def _access_role(engine: Engine, local: str, which: str) -> str:
    """Fork feature (operators' allow list): operators keep a hub's allow list; its deny list is an admin's, and so are
    both lists of any other node."""
    return "operator" if _is_hub(engine, local) and which.strip().lower() in {"allow", "allowlist"} else "admin"


async def _check_operators_change(engine: Engine, local: str, remote: str, add: bool, lists: dict | None = None) -> None:
    """Fork feature (operators' allow list): answer 403 to a change that is an admin's.

    Those are removing one of the site's own nodes, which couldn't dial the hub
    any more, and turning the allow list on or off. The first entry shuts out every other node, the site's own repeaters
    included, and without the last one anybody may connect. A list that can't
    be read counts as empty, so nothing is changed blindly. ``lists`` are the node's lists when the caller, who holds
    its lock, has just read them.
    """
    if not add and remote in engine.settings.monitored_ids():
        raise web.HTTPForbidden(text=json.dumps({"error": "admin required: this is one of the site's own nodes"}),
                                content_type="application/json")
    listed = {row["node"] for row in (lists or await engine.access_lists(local))["allowlist"]}
    if add and not listed:
        error = "admin required: the allow list is empty, and its first entry would shut out every other node"
    elif not add and listed <= {remote}:
        error = "admin required: without its last entry the allow list is off, and any node can connect"
    else:
        return
    raise web.HTTPForbidden(text=json.dumps({"error": error}), content_type="application/json")


async def access_post(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    body = await _json(request)
    local = str(body.get("node") or "").strip()
    remote = str(body.get("target") or "").strip()
    which = str(body.get("list") or "")
    add = str(body.get("action") or "add") == "add"
    user = _access_node(request, local, _access_role(engine, local, which))  # Fork feature (operators' allow list)
    if add:
        remote = access.entry(remote)  # Fork fix (callsigns in the lists): logged as it is stored
    if add and remote == local:
        raise ValueError("a node cannot be listed against itself")
    which = access._list(which)  # Fork fix (a deny's disconnect, #179): one spelling from here on
    comment = str(body.get("comment") or "")
    # One change to a node's lists at a time, an admin's too, so the list an operator's was checked against still stands.
    async with engine.access_locks[local]:
        if not user.allows("admin"):
            await _check_operators_change(engine, local, remote, add)
        await engine.access_change(local, which, remote, comment, add)
    # Fork feature (action log): the same name a refusal is logged by.
    _log(request, _access_label(body), node=local, target=remote, detail=comment if add else "")
    # Fork fix (a deny's disconnect, #179): the change is made, so nothing after it is raised.
    from .access_hubs_api import change_reply  # Here, since it imports this module.
    drop = add and which == "denylist" and bool(body.get("disconnect"))
    return web.json_response(await change_reply(request, local, remote, drop))


async def sounds_get(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    user = _require(request, "operator")
    if user is None:
        raise web.HTTPUnauthorized(text=json.dumps({"error": "operator required"}), content_type="application/json")
    may_manage = not refuses_messages(engine, user)  # Fork feature (saved messages)
    # Fork feature (Advanced drawer): built up, so a hub can say the root helper is off.
    reply = {
        "tts": engine.sounds.tts_ready(),
        "voices": engine.sounds.voices(),
        **_sound_lists(engine),
        "max_chars": engine.sounds.max_chars,
        "can_save": may_manage,
        "can_upload": may_manage and engine.sounds.upload_ready(),
        "max_upload_mb": MAX_UPLOAD_BYTES // (1024 * 1024),
    }
    if engine.settings.has_roles():
        # Fork feature (Advanced drawer): a hub may run without the root helper
        # ([admin] enabled = no), so the hub menu's Announce offers only what plays.
        # [sounds] uploads = yes offers saving and uploading with the admin tools off.
        helper = may_manage and await engine.admin.check()
        reply.update(helper=helper, can_save=helper, can_upload=helper and reply["can_upload"])
        # Fork feature (message wording): for the preview, on the nodes this user may play on.
        reply["wording"] = engine.words.page(node for node in engine.settings.monitored_ids() if user.can_command(node))
    if engine.messages is not None:
        reply["schedule_on"] = places(engine.settings, user)
    return web.json_response(reply)


def _message_manager(request: web.Request) -> User:
    """Fork feature (saved messages): the user, when they may save, upload, edit and delete sounds (``messages.py``)."""
    if refused := refuses_messages(request.app["engine"], request["user"]):
        raise web.HTTPForbidden(text=json.dumps({"error": refused}), content_type="application/json")
    return request["user"]


def _message_node(request: web.Request, body: dict[str, Any]) -> str:
    """Fork feature (message wording): the node a message is saved for, whose club name and callsign it says; "" for none."""
    node = str(body.get("node") or "").strip()
    if node:
        _access_node(request, node, "operator")
    return node


def _sound_lists(engine: Engine) -> dict[str, Any]:
    """The sounds there are. Fork feature (saved messages): with node roles, also each one's title and wording, and what is
    scheduled of it, on every node: whoever edits or deletes a message changes that too."""
    if engine.messages is None:
        return {"library": engine.sounds.library()}
    return {"library": engine.sounds.library(), "messages": engine.messages.listing(), "scheduled": engine.messages.schedules.ahead()}


async def _wording_warnings(request: web.Request, name: str) -> dict[str, Any]:
    """What an answer adds once the message ``name`` was saved with other wording: where it is scheduled and can't be said
    now. Asked last, with the change made and logged, since a repeater's gate may take seconds not to answer."""
    engine: Engine = request.app["engine"]
    return await engine.messages.schedules.warnings(request["user"], name) if engine.messages is not None else {}


async def sounds_speak(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    body = await _json(request)
    local = str(body.get("node") or "").strip()
    user = _access_node(request, local, "operator")
    scope = str(body.get("scope") or "local")
    if scope not in SCOPES:
        raise ValueError("pick where to play it")
    text = str(body.get("text") or "")
    polite = _polite(body)
    said = ""
    if engine.settings.has_roles():  # this node's club name and callsign filled in
        refuse_braces(text)
        if await engine.elsewhere(local):
            from . import repeater_announce_api as repeaters  # Here, since it imports this module.
            return await repeaters.announce_elsewhere(request, local, scope, polite, "speak", "speech",
                                                      lambda most: engine.words.finish(text, local, most, body.get("words")))
        text = engine.words.finish(text, local, engine.sounds.max_chars, body.get("words"))
        said = engine.words.said(text)
    confirmed = _confirmed(body)  # Fork feature (outside links): asked before the speech is made, which takes a while.
    await engine.refuse_outside(local, scope, confirmed)
    path, seconds = await engine.sounds.speak(text, str(body.get("voice") or ""), said, speed=str(body.get("speed") or ""))
    played = await engine.play_sound(local, path, scope, user.name, polite=polite, label="speech", confirmed=confirmed)
    _log(request, "speak", node=local, target=SCOPE_LABELS.get(scope, scope), detail=_waiting_note(text, played))
    return web.json_response({"ok": True, "seconds": seconds, "waiting": not played})


def _polite(body: dict) -> bool:
    mode = str(body.get("mode") or "priority")
    if mode not in ("polite", "priority"):
        raise ValueError("pick polite or priority")
    return mode == "polite"


def _confirmed(body: dict) -> list[str]:
    """Fork feature (outside links): the nodes, or schedules, the question named that this person said yes to; see
    hearers.WouldHear and message_schedule.AskToDelete."""
    nodes = body.get("confirmed")
    return [str(node) for node in nodes] if isinstance(nodes, list) else []


def _waiting_note(detail: str, played: bool) -> str:
    return detail if played else f"{detail} · waiting for the node to clear"


async def sounds_play(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    body = await _json(request)
    local = str(body.get("node") or "").strip()
    user = _access_node(request, local, "operator")
    name = str(body.get("name") or "")
    scope = str(body.get("scope") or "local")
    polite = _polite(body)
    confirmed = _confirmed(body)
    if engine.messages is not None:
        if await engine.elsewhere(local):
            from . import repeater_announce_api as repeaters  # Here, since it imports this module.
            return await repeaters.announce_elsewhere(request, local, scope, polite, "play sound", name,
                                                      lambda most: engine.messages.wording(local, name, most, body.get("words")),
                                                      told=lambda text: f"{name} · {text}")
    # The sound as this node plays it. Outside links are asked about before speech is made.
    words, told = body.get("words"), name
    if engine.messages is not None and engine.messages.asks(name):  # Fork feature (messages with blanks): logged as it was said.
        told = f"{name} · {engine.messages.on(local, name, words).text}"
    path, _ = await engine.saved_sound(name, local, before=lambda: engine.refuse_outside(local, scope, confirmed), words=words, once=True)
    played = await engine.play_sound(local, path, scope, user.name, polite=polite, label=name, confirmed=confirmed)
    _log(request, "play sound", node=local, target=SCOPE_LABELS.get(scope, scope), detail=_waiting_note(told, played))
    return web.json_response({"ok": True, "waiting": not played})


async def sounds_save(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    _message_manager(request)  # Fork feature (saved messages)
    body = await _json(request)
    name, text, voice = str(body.get("name") or "").strip(), str(body.get("text") or ""), str(body.get("voice") or "")
    speed = str(body.get("speed") or "")  # Fork feature (speech speed)
    if engine.messages is not None:  # Fork feature (saved messages)
        entry = await engine.messages.save(str(body.get("title") or ""), text, voice, name, _message_node(request, body), speed)
    else:
        entry = await engine.sounds.save(name, text, voice, speed=speed)
    log.warning("sound: %s saved %s", request["user"].name, entry["name"])
    _log(request, "save sound", target=entry["name"], detail=str(body.get("text") or ""))
    told = await _wording_warnings(request, entry["name"])
    return web.json_response({"saved": entry, **_sound_lists(engine), **told})


async def sounds_upload(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    _message_manager(request)  # Fork feature (saved messages)
    if not request.content_type.startswith("multipart/"):
        raise ValueError("send the sound as a file upload")
    reader = await request.multipart()
    name, title, filename, data = "", "", "", b""
    while (part := await reader.next()) is not None:
        if not isinstance(part, BodyPartReader):
            continue
        limit = MAX_UPLOAD_BYTES if part.name == "file" else 256
        chunks, size = [], 0
        while chunk := await part.read_chunk(65536):
            size += len(chunk)
            if size > limit:
                raise ValueError(f"keep uploads under {MAX_UPLOAD_BYTES // (1024 * 1024)} MB" if part.name == "file" else "form field is too long")
            chunks.append(chunk)
        if part.name == "file":
            filename, data = part.filename or "", b"".join(chunks)
        elif part.name == "name":
            name = b"".join(chunks).decode("utf-8", errors="replace").strip().lower()
        elif part.name == "title":  # Fork feature (saved messages)
            title = b"".join(chunks).decode("utf-8", errors="replace")
    if engine.messages is not None:  # Fork feature (saved messages)
        entry = await engine.messages.upload(title, filename, data, name)
    else:
        entry = await engine.sounds.upload(name, filename, data)
    original = "".join(ch for ch in filename if ch.isprintable())[:100]
    log.warning("sound: %s uploaded %s", request["user"].name, entry["name"])
    _log(request, "upload sound", target=entry["name"], detail=original)
    told = await _wording_warnings(request, entry["name"])
    return web.json_response({"saved": entry, **_sound_lists(engine), **told})


async def sounds_delete(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    _message_manager(request)  # Fork feature (saved messages)
    body = await _json(request)
    name = str(body.get("name") or "")
    if engine.messages is not None:  # Fork feature (saved messages), with what is scheduled of it
        unscheduled = await engine.messages.delete(name, _confirmed(body), ask=bool(body.get("ask")))
    else:
        unscheduled = await engine.sounds.delete(name)
    log.warning("sound: %s deleted %s", request["user"].name, name)
    _log(request, "delete sound", target=name, detail=f"removed from the schedule: {'; '.join(unscheduled)}" if unscheduled else "")
    return web.json_response(_sound_lists(engine))


async def dvswitch_get(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    local = request.query.get("node", "").strip()
    user = _access_node(request, local, "operator")
    view = engine.dvswitch.view(local)
    view["can_restart"] = user.allows("admin") and _may_restart_bridges(engine)
    view["can_tune"] = user.allows(engine.dvswitch.tuning_role(local))  # Fork feature (bridges, #225)
    return web.json_response(view)


def _dvswitch_tuner(request: web.Request, local: str):
    """Fork feature (bridges, #225): the user, when they may switch ``local``'s mode and tune it."""
    engine: Engine = request.app["engine"]
    user = _access_node(request, local, "operator")
    if not user.allows(engine.dvswitch.tuning_role(local)):
        raise web.HTTPForbidden(text=json.dumps({"error": "only an admin can change this bridge's mode or talkgroup"}),
                                content_type="application/json")
    return user


def _may_restart_bridges(engine: Engine) -> bool:
    """Fork feature (bridges, #226): the full root helper, or [dvswitch] restart = yes for the narrow sudoers rule.

    The setting is kept apart from ``admin.enabled``, which would also open the admin tools and every other helper action.
    """
    return engine.admin.enabled or engine.settings.dvswitch_restart


async def dvswitch_mode(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    body = await _json(request)
    local = str(body.get("node") or "").strip()
    user = _dvswitch_tuner(request, local)  # Fork feature (bridges, #225)
    mode = str(body.get("mode") or "")
    status = await engine.dvswitch.set_mode(local, mode, user.name)
    _log(request, "dvswitch mode", node=local, target=mode)
    await engine.publish_bridge_tunes()  # Fork feature (bridges, #228): its card, on every page
    return web.json_response({"status": status})


async def dvswitch_tune(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    body = await _json(request)
    local = str(body.get("node") or "").strip()
    user = _dvswitch_tuner(request, local)  # Fork feature (bridges, #225)
    index = body.get("id")
    if index is not None and (isinstance(index, bool) or not isinstance(index, int)):
        raise ValueError("pick a talkgroup from the list")
    mode = str(body.get("mode") or "")
    status = await engine.dvswitch.tune(local, mode, user.name, index=index, custom=str(body.get("custom") or ""))
    _log(request, "dvswitch tune", node=local, target=str(status.get("tune") or body.get("custom") or ""), detail=mode)
    await engine.publish_bridge_tunes()  # Fork feature (bridges, #228): its card, on every page
    return web.json_response({"status": status})


async def dvswitch_restart(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    body = await _json(request)
    local = str(body.get("node") or "").strip()
    user = _access_node(request, local, "admin")
    if not _may_restart_bridges(engine):
        raise web.HTTPForbidden(text=json.dumps({"error": "admin tools are turned off"}), content_type="application/json")
    log.warning("dvswitch: %s restarted the bridge services", user.name)
    if engine.settings.demo:
        detail = "demo: bridge restart skipped"
    else:
        detail = await engine.admin.run_helper(["bridge-restart"])
    _log(request, "dvswitch restart", node=local, detail=detail)
    return web.json_response({"detail": detail})


async def system_info(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    if _require(request, "admin") is None:  # Fork feature (Admin page, #298): operators had it in the System popup
        raise web.HTTPUnauthorized(text=json.dumps({"error": "admin required"}), content_type="application/json")
    nodes = engine.settings.monitored_ids()

    async def asterisk(command: str) -> str:
        if not nodes:
            return ""
        try:
            return await engine.run_command(command, nodes[0])
        except AmiError as exc:
            return f"unavailable: {exc}"

    addresses, services, packages, version, uptime = await asyncio.gather(
        sysinfo.addresses(),
        sysinfo.services(engine.settings.system_services),
        sysinfo.packages(),
        asterisk("core show version"),
        asterisk("core show uptime"),
    )
    return web.json_response({
        **sysinfo.host_facts(),
        "addresses": addresses,
        "services": services,
        "packages": packages,
        "asterisk": {"version": version, "uptime": uptime},
    })


async def system_database(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    local = request.query.get("node", "").strip()
    _access_node(request, local, "admin")
    if engine.settings.demo:
        raw = "/denylist/1998/12345 : added from ASL Repeater Manager\n/allowlist/1999/2000 : club hub\n/1998/lastconnect : 27339\n3 results found."
    else:
        raw = await engine.run_command("database show", local)
    rows = sysinfo.parse_database(raw)
    # Fork feature (Admin page, #298): the nodes to choose from, which came with the server information before.
    return web.json_response({"node": local, "rows": rows, "nodes": engine.settings.monitored_ids()})


def _admin(request: web.Request):
    engine: Engine = request.app["engine"]
    user = _require(request, "admin")
    if user is None:
        error = web.HTTPForbidden if request["user"] else web.HTTPUnauthorized
        raise error(text=json.dumps({"error": "admin required"}), content_type="application/json")
    if not engine.admin.enabled:
        raise web.HTTPForbidden(
            text=json.dumps({"error": "admin tools are off; set [admin] enabled = yes in asl-rm.ini"}),
            content_type="application/json",
        )
    return user


async def _confirm_password(request: web.Request, user, body: dict) -> None:
    engine: Engine = request.app["engine"]
    peer = limit_key(request.remote or "local")  # Fork fix (per-network limits)
    now = time.time()
    if not _reserve_attempt(engine, peer, now):
        raise web.HTTPTooManyRequests(
            text=json.dumps({"error": "too many attempts; wait a few minutes"}), content_type="application/json",
        )
    confirmed = await engine.auth.verify_async(user.name, str(body.get("password") or ""))
    if confirmed is None:
        raise web.HTTPForbidden(text=json.dumps({"error": "password is incorrect"}), content_type="application/json")
    _release_attempt(engine, peer, now)
    # verify_async returns the account as it is now; it may have been demoted meanwhile.
    if not confirmed.allows("admin"):
        raise web.HTTPForbidden(text=json.dumps({"error": "admin required"}), content_type="application/json")


async def admin_info(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    _admin(request)
    helper_ok = await engine.admin.check()
    return web.json_response({
        "files": engine.admin.files(),
        "helper_ok": helper_ok,
        "helper_paths": {key: str(path) for key, path in (engine.admin.helper_paths or {}).items()},
        "path_problems": engine.admin.path_problems(engine.settings.sounds_dir) if helper_ok else [],
        "log_file": str(engine.admin.log_file),
        "nodes": engine.settings.monitored_ids(),
    })


async def admin_file_get(request: web.Request) -> web.Response:
    _admin(request)
    try:
        return web.json_response(request.app["engine"].admin.read(request.query.get("name", "")))
    except OSError as exc:
        raise ValueError(f"cannot read that file: {exc.strerror}") from exc


async def admin_file_save(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    user = _admin(request)
    body = await _json(request)
    await _confirm_password(request, user, body)
    name = str(body.get("name") or "")
    backup = await engine.admin.write(name, str(body.get("text") or ""), str(body.get("sha256") or ""), user.name)
    _log(request, "save file", target=name, detail=f"backup {backup}")
    return web.json_response({**engine.admin.read(name), "backup": backup, "applied": await _apply_file(engine, name)})


async def _apply_file(engine: Engine, name: str) -> str:
    """Put an ASL Repeater Manager file into effect; the Asterisk files wait for a reload."""
    if name == "asdb.txt":
        if not engine.settings.demo:
            engine.directory.load_files()
        return "Node names are updated."
    if name == "node_info.ini":
        try:
            await engine.admin.node_status()
        except AdminError as exc:
            return f"The status block will update on the next timer run ({exc})."
        return "The status block updates in a few seconds."
    return ""


async def admin_backups(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    _admin(request)
    name = request.query.get("name", "")
    return web.json_response({"name": name, "backups": await engine.admin.backups(name)})


async def admin_backup_compare(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    _admin(request)
    return web.json_response(await engine.admin.backup_compare(request.query.get("name", ""), request.query.get("stamp", "")))


async def admin_restore(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    user = _admin(request)
    body = await _json(request)
    await _confirm_password(request, user, body)
    name = str(body.get("name") or "")
    stamp = str(body.get("stamp") or "")
    backup = await engine.admin.restore(name, stamp, str(body.get("sha256") or ""), user.name)
    _log(request, "restore file", target=name, detail=f"from backup {stamp}")
    return web.json_response({
        **engine.admin.read(name),
        "backup": backup,
        "backups": await engine.admin.backups(name),
        "applied": await _apply_file(engine, name),
    })


async def admin_log(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    _admin(request)
    try:
        lines = int(request.query.get("lines", "300"))
    except ValueError as exc:
        raise ValueError("lines must be a number") from exc
    return web.json_response({"file": str(engine.admin.log_file), "text": engine.admin.tail_log(lines)})


async def admin_action(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    user = _admin(request)
    body = await _json(request)
    await _confirm_password(request, user, body)
    action = str(body.get("action") or "")
    if action in POWER_ACTIONS:
        _log(request, ADMIN_ACTION_LABELS[action])
        detail = await engine.admin.power(action, user.name)
    elif action in ASTERISK_ACTIONS:
        local = str(body.get("node") or "").strip() or (engine.settings.monitored_ids() or [""])[0]
        if engine.settings.node_by_id(local) is None:
            raise ValueError("pick a configured node")
        detail = await engine.asterisk_action(action, local, user.name)
        _log(request, ADMIN_ACTION_LABELS[action], node=local)
    else:
        raise ValueError("unknown admin action")
    return web.json_response({"ok": True, "detail": detail})


def _stores(engine: Engine) -> dict:
    found = {
        "asl-rm.db": engine.auth,
        "schedule.db": engine.schedule,
        "scheduled_links.db": engine.scheduled_links,  # Fork feature (scheduled links)
        "messages.db": engine.message_store,  # Fork feature (saved messages)
        "history.db": engine.history,
        "actions.db": engine.actions,
        # Fork feature (daily totals): in the history part.
        "totals.db": engine.totals,
        "sessions.db": engine.session_store,
    }
    return {name: store for name, store in found.items() if store is not None}


async def settings_backup(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    user = _admin(request)
    body = await _json(request)
    await _confirm_password(request, user, body)
    host = socket.gethostname()
    blob = backup.create(engine.settings.config_dir, _stores(engine), __version__, host)
    _log(request, "download settings backup", detail=f"{len(blob)} bytes")
    name = f"asl-rm-settings-{re.sub(r'[^A-Za-z0-9.-]', '-', host)}-{time.strftime('%Y%m%d-%H%M')}.tar.gz"
    return web.Response(
        body=blob,
        content_type="application/gzip",
        headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"},
    )


async def _backup_upload(request: web.Request) -> tuple[dict, bytes]:
    if not request.content_type.startswith("multipart/"):
        raise ValueError("send the backup as a file upload")
    reader = await request.multipart()
    fields: dict[str, str] = {}
    blob = None
    while (part := await reader.next()) is not None:
        if not isinstance(part, BodyPartReader):
            continue
        limit = backup.MAX_ARCHIVE_BYTES if part.name == "file" else 4096
        chunks, size = [], 0
        while chunk := await part.read_chunk(65536):
            size += len(chunk)
            if size > limit:
                raise ValueError("that file is larger than any settings backup" if part.name == "file" else "form field is too long")
            chunks.append(chunk)
        if part.name == "file":
            blob = b"".join(chunks)
        elif part.name in ("password", "parts"):
            fields[part.name] = b"".join(chunks).decode("utf-8", errors="replace")
    if not blob:
        raise ValueError("choose a backup file")
    return fields, blob


def _tables(engine: Engine) -> dict:
    return {name: store.tables for name, store in _stores(engine).items()}


async def settings_inspect(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    _admin(request)
    _fields, blob = await _backup_upload(request)
    with backup.read(blob, _tables(engine)) as archive:
        return web.json_response(archive.summary())


async def settings_restore(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    user = _admin(request)
    fields, blob = await _backup_upload(request)
    await _confirm_password(request, user, fields)
    wanted = {part for part in fields.get("parts", "").split(",") if part}
    if not wanted:
        raise ValueError("pick what to restore")
    if wanted - set(backup.GROUPS):
        raise ValueError("unknown part of a backup")
    stores = _stores(engine)
    restored = []
    with backup.read(blob, _tables(engine)) as archive:
        missing = [backup.GROUPS[group].lower() for group in sorted(wanted - set(archive.groups()))]
        if missing:
            raise ValueError(f"that backup has no {' or '.join(missing)}")
        if "config" in wanted:
            for name, data in sorted(archive.config.items()):
                await engine.admin.write_config(name, data, user.name)
            restored.append(f"{len(archive.config)} config files")
        for name, path in archive.data.items():
            if backup.DATABASES[name] in wanted and name in stores:
                stores[name].restore_from(path)
        if "accounts" in wanted:
            # Fork feature (scheduled links): named only when there are any, so other sites read as before.
            linked = f" and {archive.links} scheduled links" if archive.links else ""
            linked += f" and {archive.messages} saved messages" if archive.messages else ""  # Fork feature (saved messages)
            restored.append(f"{archive.users} users and {archive.jobs} scheduled actions{linked}")
            await engine.publish_next_links()  # Fork feature (next scheduled link)
        if "history" in wanted:
            # Fork feature (daily totals, connection history): recount and reload after a restore.
            restored.append("last heard, daily totals, connection history and the action log")
            await engine.rebuild_totals()
            engine.reload_sessions()
            engine.last_keyups.clear()  # Fork feature (not since joining)
        source = f"{archive.manifest.get('host') or 'unknown host'}, {archive.manifest.get('created') or 'unknown date'}"
    _log(request, "restore settings backup", detail=f"from {source}: {', '.join(restored)}")
    restart = await engine.admin.restart_dashboard(user.name) if "config" in wanted else ""
    return web.json_response({
        "ok": True,
        "restored": restored,
        "restart": restart,
        "logged_out": "accounts" in wanted,
    })


def _schedule(engine: Engine):
    if engine.schedule is None:
        raise web.HTTPServiceUnavailable(text=json.dumps({"error": "scheduling is not available"}), content_type="application/json")
    return engine.schedule


async def schedule_get(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    with _refusals():
        engine.scheduled_actions.check_user(request["user"])
    user = request["user"]
    # Fork feature (node roles): config order once roles are set.
    nodes = [node for node in engine.settings.display_order() if user.can_command(node)]
    refused_plays = {node: why for node in nodes if (why := await engine.refused_play(node))}
    now = datetime.now().astimezone()
    return web.json_response({
        # An admin also gets those on a node since taken off the site.
        "jobs": [job.as_dict() for job in _schedule(engine).jobs()
                 if job.node in nodes or (user.allows("admin") and user.can_command(job.node))],
        "nodes": nodes,
        "actions": [
            {"id": key, "label": label,
             # Fork feature (scheduled verbs): the nodes Link to and Remove from hub can be set on.
             **({"nodes": schedule_verbs.nodes_for(engine.verbs, key, nodes)} if key in VERB_ACTIONS else {}),
             # The nodes that can't play the dashboard's sounds, and why. They speak what is in "speakable" (#374).
             **({"refused": refused_plays} if key == "play" and refused_plays else {})}
            for key, label in SCHEDULE_ACTIONS.items()
            if key not in VERB_ACTIONS or engine.settings.has_roles()
        ],
        "commands": [{"label": item.label, "command": item.command} for item in engine.settings.commands],
        "sounds": engine.schedulable_sounds(),
        **({"speakable": engine.messages.speakable() if engine.messages is not None else []} if refused_plays else {}),
        "timezone": now.tzname() or "",
        "now": now.strftime("%H:%M"),
        "weekday": now.weekday(),
        "today": now.strftime("%Y-%m-%d"),
        # Fork feature (failure flags): what the page sends back once it shows this list.
        **({"flags_upto": engine.schedule.flags.newest()} if engine.settings.has_roles() else {}),
    })


async def schedule_seen(request: web.Request) -> web.Response:
    """Fork feature (failure flags): this user has the schedule, or the scheduled links, open, so the failures they were
    flagged are no longer flagged to them."""
    engine: Engine = request.app["engine"]
    user = _require(request, "operator")
    if user is None:
        raise web.HTTPUnauthorized(text=json.dumps({"error": "operator required"}), content_type="application/json")
    if not engine.settings.has_roles():
        raise web.HTTPNotFound(text=json.dumps({"error": "no hub network is configured"}), content_type="application/json")
    body = await _json(request)
    upto, node = body.get("upto"), body.get("node")
    if type(upto) is not int or not 0 <= upto < 2**63:
        raise ValueError("upto must be a flag number from the schedule")
    # Fork feature (scheduled messages): Announce shows those of one node, and says which. Scheduled links shows none of
    # them, so an operator's stay flagged then. An admin's whole schedule shows everything. Fork feature (Admin page,
    # #300): with a node picked it shows that node's messages and other actions, and says so by "actions".
    nodes, kinds = limited_view.flagged_nodes(engine, user), limited_view.flagged_kinds(user)
    if node is not None:
        listed = (ACTION, MESSAGE) if body.get("actions") is True else (MESSAGE,)
        nodes, kinds = [item for item in nodes if item == node], [kind for kind in kinds if kind in listed]
    elif not user.allows("admin"):
        kinds = (LINK,)
    _schedule(engine).flags.see(user.name, nodes, upto, kinds)
    await engine.hub.cut_again(socket_messages.SCHEDULE_FLAGS)
    return web.json_response({"ok": True})


async def _job_from_body(request: web.Request, mode: str = POLITE) -> tuple[Job, Gate | None]:
    """The job a request describes, owned by the user asking, who may save it, and what the gate of a repeater that is to
    speak it said. ``mode`` is for a page that doesn't send one."""
    _refuse_operators(request)
    body = await _json(request)
    user = request["user"]
    days = body.get("days")
    job = Job(
        node=str(body.get("node") or "").strip(),
        action=str(body.get("action") or ""),
        at=str(body.get("at") or "").strip(),
        days=days if isinstance(days, list) else [],
        owner=user.name if user is not None else "",
        target=str(body.get("target") or ""),
        permanent=bool(body.get("permanent")),
        sound=str(body.get("sound") or ""),
        scope=str(body.get("scope") or "local"),
        template=str(body.get("template") or ""),
        note=str(body.get("note") or ""),
        date=str(body.get("date") or ""),
        mode=str(body.get("mode") or mode),
    )
    engine: Engine = request.app["engine"]
    _may(request, Way.PAUSE, job)  # which needs the least: no gate is asked for someone who may not act there
    # Before the other checks, as nothing may change between those and saving it.
    gate = await engine.gate_for(job)
    _may(request, Way.SAVE, job, partial(engine.check_message, gate=gate))
    return job, gate


def _job_summary(job: Job) -> str:
    when = f"{job.as_dict()['days_label']} {job.at}" if job.plain else job.when()
    return f"{when} {SCHEDULE_ACTIONS.get(job.action, job.action).lower()}{' (Priority)' if job.mode == PRIORITY else ''}"


async def schedule_add(request: web.Request) -> web.Response:
    store = _schedule(request.app["engine"])
    job, gate = await _job_from_body(request)
    store.add(job)
    _log(request, "add schedule", node=job.node, target=job.target or job.sound or job.template, detail=_job_summary(job))
    return web.json_response({"job": job.as_dict(), **unchecked(gate)})


async def schedule_edit(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    job, gate = await _job_from_body(request, _editable_job(request).mode)
    old = _editable_job(request)  # as it is now
    job.id = old.id
    engine.schedule.update(job)
    _log(request, "edit schedule", node=job.node, target=f"#{job.id}",
         detail=f"was {old.node} {_job_summary(old)}; now {_job_summary(job)}")
    return web.json_response({"job": engine.schedule.get(job.id).as_dict(), **unchecked(gate)})


def _editable_job(request: web.Request) -> Job:
    job = _schedule_job(request, Way.EDIT)
    if not job.plain:  # the form would lose its other times, its last date or what was filled in
        raise ValueError("this form can't hold all that is set for it: remove it, and schedule the message again in Announce")
    return job


def _schedule_job(request: web.Request, way: Way, sayable: Callable[[Job], None] | None = None) -> Job:
    """The job a request names, which the user asking may do this with. ``sayable`` is as in ``ScheduledActions.check``."""
    _refuse_operators(request)
    engine: Engine = request.app["engine"]
    try:
        job_id = int(request.match_info["id"])
    except ValueError as exc:
        raise ValueError("unknown scheduled action") from exc
    try:
        job = _schedule(engine).get(job_id)
    except OverflowError:  # more than SQLite holds (#341)
        job = None
    if job is None:
        raise web.HTTPNotFound(text=json.dumps({"error": "that scheduled action is gone"}), content_type="application/json")
    _may(request, way, job, sayable)
    return job


async def schedule_update(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    job = _schedule_job(request, Way.PAUSE)  # which needs the least
    body = await _json(request)
    enabled, gate = bool(body.get("enabled")), None
    if enabled:
        gate = await engine.gate_for(job)
        job = _schedule_job(request, Way.RESUME, partial(engine.check_message, gate=gate))  # as it is now
    engine.schedule.set_enabled(job.id, enabled)
    # The same name a refusal is logged by, and in words when its days and one time can't say it all.
    _log(request, _pause_label(body), node=job.node, target=f"#{job.id}",
         detail=f"{job.as_dict()['days_label']} {job.at}" if job.plain else job.when())
    return web.json_response({"job": engine.schedule.get(job.id).as_dict(), **unchecked(gate)})


def unchecked(gate: Gate | None) -> dict[str, str]:
    """What an answer tells when a repeater's gate was to say whether a message can play there, and didn't answer."""
    return {"unchecked": gate.unchecked} if gate is not None and gate.unchecked else {}


async def schedule_delete(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    job = _schedule_job(request, Way.REMOVE)
    engine.schedule.delete(job.id)
    _log(request, "remove schedule", node=job.node, target=f"#{job.id}",
         detail=_job_summary(job))
    return web.json_response({"ok": True})


async def schedule_run(request: web.Request) -> web.Response:
    engine: Engine = request.app["engine"]
    job = _schedule_job(request, Way.RUN)
    result = await engine.scheduled_actions.run_now(job, by=request["user"].name, peer=request.remote or "")
    return web.json_response({"result": result, "job": engine.schedule.get(job.id).as_dict()})


def _command_items(settings) -> list[dict]:
    return [{"label": item.label, "command": item.command} for item in settings.commands]


async def commands_list(request: web.Request) -> web.Response:
    # Fork fix (command templates): not for someone who isn't logged in, or a viewer.
    if _require(request, "operator") is None:
        return web.json_response({"error": "operator required"}, status=401)
    engine: Engine = request.app["engine"]
    return web.json_response({"commands": _command_items(engine.settings)})


async def command(request: web.Request) -> web.Response:
    user = _require(request, "operator")
    if user is None:
        return web.json_response({"error": "operator required"}, status=401)
    engine: Engine = request.app["engine"]
    body = await _json(request)
    local = str(body.get("node") or "").strip()
    if local not in engine.settings.monitored_ids() or not user.can_command(local):
        return web.json_response({"error": "not allowed on this node"}, status=403)
    action = str(body.get("action") or "").strip().lower()
    target = str(body.get("target") or "").strip() or None
    # Fork feature (Advanced drawer): admin-only actions on a hub network.
    if refuses_advanced(engine.settings, user, action, disconnect_first=bool(body.get("disconnect_first"))):
        return web.json_response({"error": ADVANCED_REFUSED}, status=403)
    if action == "custom":
        configured = {item.command for item in engine.settings.commands}
        if str(body.get("template") or "") not in configured:
            return web.json_response({"error": "that command is not in commands.ini"}, status=403)
    built = action_command(
        action,
        local,
        target,
        permanent=bool(body.get("permanent")),
        digits=str(body.get("digits") or ""),
        template=str(body.get("template") or "") or None,
    )
    check_command(built)
    if body.get("disconnect_first") and action in {"connect", "monitor", "local_monitor"}:
        current = engine.hub.snapshots.get(local) or {}
        if current.get("conns"):
            drop = drop_all(local)
            # ilink 6 would cut the hub's bridge too (#229), so it leaves first and comes back.
            not_cut = await cut_first(engine.bridge_watch, local, target)
            emptied = await engine.send_command(drop, local)
            refusal = emptied.text().strip()
            # Linking anyway would stack the new link on the old ones (#54).
            if not emptied.taken:
                await not_cut()
                extra = "permanent" if body.get("permanent") else ""
                _log(request, _command_label(body), node=local, target=target or "",
                     detail=" · ".join(filter(None, [extra, drop, emptied.said])), result=FAILED)
                detail = f"{refusal}\nDisconnect all was refused, so the old links are still up and {target} was not linked."
                return web.json_response({"ok": True, "command": built, "detail": detail[:4000]})
            _log(request, "disconnect all", node=local, detail=f"before {action.replace('_', ' ')} {target}")
            await asyncio.sleep(0.5)
    result = await engine.send_command(built, local)
    detail = result.text()  # raises when there was no answer
    # The same name a refusal is logged by, and a rejected command logged as failed.
    label = _command_label(body)
    extra = "permanent" if body.get("permanent") and action in {"connect", "monitor", "local_monitor"} else ""
    _log(request, label, node=local, target=target or "",
         detail=" · ".join(filter(None, [extra, built, not result.taken and result.said])),
         result=DONE if result.taken else FAILED)
    return web.json_response({"ok": True, "command": built, "detail": detail[:4000]})


# Fork feature (Advanced controls): commands.refuses_advanced decides; this is what a refusal says.
ADVANCED_REFUSED = "admin required: this is under Advanced controls…, in an admin's menu"

# ScheduledActions decides; this is what a refusal answers.
SCHEDULE_REFUSALS = {
    Why.NOT_OPERATOR: (web.HTTPUnauthorized, "operator required"),
    Why.ADMINS_ONLY: (web.HTTPForbidden,
                      "admin required: this is under Admin → Schedule. Use Scheduled links…, or Schedule… on a message in Announce"),
    Why.NODE: (web.HTTPForbidden, "not allowed on this node"),
}


@contextlib.contextmanager
def _refusals() -> Iterator[None]:
    """Answer what ScheduledActions refuses."""
    try:
        yield
    except Refused as refusal:
        error, text = SCHEDULE_REFUSALS[refusal.why]
        raise error(text=json.dumps({"error": text}), content_type="application/json") from refusal


def _may(request: web.Request, way: Way, job: Job, sayable: Callable[[Job], None] | None = None) -> None:
    with _refusals():
        request.app["engine"].scheduled_actions.check(request["user"], way, job, sayable)


def _refuse_operators(request: web.Request) -> None:
    """Answer an operator on a hub network, where the schedule is for admins, before looking at what they ask for. Someone
    who isn't even an operator hears so once it was looked at (``_may``)."""
    if _require(request, "operator") is not None:
        with _refusals():
            request.app["engine"].scheduled_actions.check_user(request["user"])


# Fork feature (manager verbs): Link to, Add, Remove, Disconnect and Undo, only
# when nodes have roles. The planning and the link commands live in verbs.py.

def _verb_user(request: web.Request, node: str) -> User:
    """The operator acting on ``node``; the verbs don't exist without roles."""
    if not request.app["engine"].settings.has_roles():
        raise web.HTTPNotFound(text=json.dumps({"error": "no hub network is configured"}), content_type="application/json")
    return _access_node(request, node, "operator")


def _refuse_nodes(user: User, nodes: Iterable[str]) -> None:
    """Answer 403 unless the user may act on every one of our nodes a change touches."""
    if refused(user, nodes):
        raise web.HTTPForbidden(text=json.dumps({"error": "not allowed on this node"}), content_type="application/json")


class _Question(Exception):
    """A change asks something that the request doesn't answer. ``keep`` is what its box says of keeping bridges in, "" for
    no box, and ``end`` the name of the scheduled link that it offers to end instead, "" for none."""

    def __init__(self, confirm: str, *, keep: str, end: str):
        super().__init__(confirm)
        self.confirm = confirm
        self.keep = keep
        self.end = end


class _EndInstead(Exception):
    """Whoever was asked wants this run ended, and not its link removed (#362)."""

    def __init__(self, run: Run):
        super().__init__(run.name)
        self.run = run


def _may_keep(user: User, taken: TakenOut) -> bool:
    """Whether the user may have this bridge kept in: they may control it, its hub and each hub that links out."""
    return not refused(user, taken.controls)


def ended_early(request: web.Request, run: Run) -> str:
    """Log that a run was ended by hand; what the page is told of that."""
    _log(request, "end scheduled link", node=run.node, target=run.target, detail=run.name)
    return f"Ending {run.name} now"


async def end_scheduled_link(request: web.Request, run: Run) -> web.Response:
    """End a run now (#360). The answer doesn't wait for the end: pages see how it goes, and the outcome goes where every
    end's does."""
    await request.app["engine"].link_runner.end_now(run.id)
    return web.json_response({"ok": True, "message": ended_early(request, run)})


async def _run_change(request: web.Request, action: str, user: User, plan: Callable[[], Awaitable[Change]],
                      body: Mapping[str, Any], *, unlinks: bool = False) -> web.Response:
    """Check the user may act on every node the change touches, ask the change's question first, then do it.

    ``confirm`` in ``body`` is the question the user said yes to, in full: when the links changed since, the change asks
    another one. ``keep`` is whether to keep in the bridges it would take out of their hubs (#317), and ``keep_asked``
    what the question said of them, which has to be so still. A request without the two takes the bridges out.

    With ``unlinks`` a change that would drop the link of a running scheduled link says so in its question (#362). ``end`` in
    ``body`` then has that one ended in place of the change; without it only the link goes, and the scheduled link is over.
    Whoever may make the change may end it: it touches the run's node, and its target where that is ours.
    """
    engine: Engine = request.app["engine"]
    keep = body.get("keep") is True
    ends = unlinks and body.get("end") is True
    runner = engine.link_runner if unlinks else None

    async def agreed() -> Change:
        change = await plan()
        _refuse_nodes(user, change.touches)
        offered = [taken for taken in change.takes_out if _may_keep(user, taken)]
        box = engine.verbs.keep_question(offered)
        told = body.get("keep_asked", "" if keep else box)
        run = runner.made_link_of(change) if runner else None
        question = f"{change.confirm} {runner.unlink_question(run)}" if run else change.confirm
        if question and (question != body.get("confirm") or told != box or (ends and not run)):
            raise _Question(question, keep=box, end=run.name if run else "")
        if ends:
            raise _EndInstead(run)
        if keep and offered:
            change.keeps = [choice for taken in offered for choice in taken.keeps]
        return change

    try:
        outcome = await (runner.unlink if runner else engine.verbs.carry_out)(agreed, user.name)
    except _Question as question:
        return web.json_response({"ok": False, "confirm": question.confirm, **({"keep": question.keep} if question.keep else {}),
                                  **({"end": question.end} if question.end else {})})
    except _EndInstead as instead:
        return await end_scheduled_link(request, instead.run)
    kept = engine.verbs.kept_in(outcome.change.keeps) if outcome.connected else []
    # Why it failed comes first, so that the log cuts a long detail in the commands (#356).
    _log(request, action, node=outcome.change.node, target=outcome.change.target,
         detail=" · ".join(filter(None, [outcome.error, *outcome.commands, *kept])), result=DONE if outcome.ok else FAILED)
    return web.json_response({
        "ok": outcome.ok,
        "message": outcome.message,
        "error": outcome.error,
        "commands": outcome.commands,
        "undo": UNDO_SECONDS if outcome.undo else 0,
    })


Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]


def _verb_route(action: str, plan: Callable[[Verbs, dict], Awaitable[Change]], unlinks: bool) -> Handler:
    """A POST handler that plans one verb from the request body and carries it out, logged as ``action``. ``unlinks`` is
    ``_run_change``'s."""

    async def handler(request: web.Request) -> web.Response:
        engine: Engine = request.app["engine"]
        body = await _json(request)
        user = _verb_user(request, str(body.get("node") or "").strip())
        return await _run_change(request, action, user, lambda: plan(engine.verbs, body), body, unlinks=unlinks)

    return handler


UNDO = "undo"


async def network_undo(request: web.Request) -> web.Response:
    """Undo the user's last change, after asking when it would leave a repeater in no hub."""
    engine: Engine = request.app["engine"]
    user = _require(request, "operator")
    if not engine.settings.has_roles():
        raise web.HTTPNotFound(text=json.dumps({"error": "no hub network is configured"}), content_type="application/json")
    if user is None:
        raise web.HTTPUnauthorized(text=json.dumps({"error": "operator required"}), content_type="application/json")
    body = await _json(request) if request.body_exists else {}
    last = engine.verbs.last_change(user.name)
    return await _run_change(request, UNDO, user, lambda: engine.verbs.undo(user.name, last), body)


# Each verb by route: its name in the action log, and how it is planned from the request body.
# The page has one Link to: ``move`` is the one of a repeater or partner hub. Rows logged as "move" before that stay so.
VERBS: dict[str, tuple[str, Callable[[Verbs, dict], Awaitable[Change]]]] = {
    "move": ("link to", lambda verbs, body: verbs.move(body.get("node"), body.get("target"))),
    "link": ("link to", lambda verbs, body: verbs.link(body.get("node"), body.get("target"))),
    # Fork feature (Link to replaces Add, #270): a hub's Link to asks for the question that says who calls.
    "add": ("add to hub", lambda verbs, body: verbs.add(body.get("node"), body.get("target"),
                                                       say_who_calls=body.get("say_who_calls") is True)),
    "remove": ("remove from hub", lambda verbs, body: verbs.remove(body.get("node"), body.get("target"))),
    "disconnect": ("disconnect repeater", lambda verbs, body: verbs.disconnect(body.get("node"))),
}
# The verbs that only drop links, and so ask about a scheduled link that made one (#362). Any other move by hand leaves its run be.
UNLINKING = {"remove", "disconnect"}
VERB_ROUTES: dict[str, Handler] = {
    **{f"/api/network/{name}": _verb_route(action, plan, name in UNLINKING) for name, (action, plan) in VERBS.items()},
    "/api/network/undo": network_undo,
}
# The same names for guard, which logs a refused verb under the name a success would have.
VERB_LABELS: dict[Handler, str] = {
    **{VERB_ROUTES[f"/api/network/{name}"]: action for name, (action, _plan) in VERBS.items()},
    network_undo: UNDO,
}

@limited_view.capped  # Fork feature (public limited): live connections per address for someone not logged in.
async def websocket(request: web.Request) -> web.WebSocketResponse:
    engine: Engine = request.app["engine"]
    if engine.settings.public == "none" and request["user"] is None:
        raise web.HTTPUnauthorized(text="login required")
    socket = web.WebSocketResponse(heartbeat=20)
    await socket.prepare(request)
    engine.hub.add(socket, request.transport, request=request)  # who gets which message: the rules in socket_messages
    if request["user"] is not None:
        engine.hub.close_with_login(socket, lambda: limited_view.login_stands(request))
    clicks = netmap_far.Clicks()  # Fork feature (network map far rings): this socket's "+N" clicks, throttled
    try:
        async for message in socket:
            if message.type != WSMsgType.TEXT:
                if message.type == WSMsgType.ERROR:
                    break
                continue
            try:
                payload = json.loads(message.data)
            except json.JSONDecodeError:
                continue
            if not isinstance(payload, dict):
                continue
            action = payload.get("action")
            if action == "ping":
                await socket.send_json({"type": "pong"})
            elif action == "subscribe":
                known = set(engine.settings.monitored_ids())
                nodes = payload.get("nodes")
                requested = {str(node) for node in nodes if str(node) in known} if isinstance(nodes, list) else set()
                engine.hub.subscribe(socket, requested)
                await engine.hub.replay(socket)
            # Fork feature (network map): the page opened or closed the map; limited_view decides who may.
            elif action == "netmap" and limited_view.may_see_map(request):
                await netmap.open_map(engine, socket, payload.get("open") is True)
            # Fork feature (network map far rings): a "+N" opened or closed; limited_view decides who may.
            elif action == "netmap-more" and limited_view.may_expand_map(request):
                await netmap_far.expand_map(engine, socket, str(payload.get("node") or ""), payload.get("open") is not False, clicks)
            # Fork fix (favorites on demand): whether this page shows favorites; limited_view decides whose count.
            elif action == "favorites" and limited_view.may_watch_favorites(request):
                engine.hub.favorites.show(socket, payload.get("showing") is True)
    finally:
        engine.hub.remove(socket)
    return socket


async def _json(request: web.Request) -> dict:
    try:
        body = await request.json()
    except json.JSONDecodeError as exc:
        raise ValueError("request body must be JSON") from exc
    if not isinstance(body, dict):
        raise ValueError("request body must be an object")
    return body


# Fork feature (action log): the names handlers log their actions by, shared with AUDIT_LABELS.

def _access_label(body: dict) -> str:
    list_name = access.log_name(body.get("list"))  # Fork fix (a deny's disconnect, #179): in any case
    return f"{list_name} {'add' if str(body.get('action') or 'add') == 'add' else 'remove'}"


COMMAND_LABELS = {name: name.replace("_", " ") for name in ("connect", "monitor", "local_monitor", "disconnect", "disconnect_all", "dtmf")}


def _command_label(body: dict) -> str:
    # Fork fix (operators' Action log, #303): only the control bar's own actions go by name, or a refused
    # one could pass for any kind.
    return COMMAND_LABELS.get(str(body.get("action") or "").strip().lower(), "command")


def _favorites_add_label(body: dict) -> str:
    return "add heading" if "heading" in body else "add favorite"  # Fork feature (favorites Edit list)


def _favorites_edit_label(body: dict) -> str:
    # Fork feature (favorites Edit list): Show on's change of section (per-node favorites) is a move too.
    return "move favorite" if "move" in body or "to" in body else "edit favorite"


def _pause_label(body: dict) -> str:
    return "resume schedule" if body.get("enabled") else "pause schedule"


# What a refused or failed write is called in the action log: the same name
# the handler logs when it succeeds, so the action filter finds both. Routes
# not listed fall back to their handler's name.
AUDIT_LABELS = {
    users_create: "add user",
    users_update: "edit user",
    users_delete: "remove user",
    account_password: "change password",
    site_theme_set: "set site theme",
    site_theme_reset: "reset everyone's theme",  # Fork feature (theme reset)
    # Fork feature (site themes)
    site_themes_add: "add site theme",
    site_themes_rename: "rename site theme",
    site_themes_delete: "remove site theme",
    site_disconnect_first_set: "set disconnect first default",
    favorites_add: _favorites_add_label,  # Fork feature (favorites Edit list): or "add heading"
    favorites_delete: "remove favorite",
    favorites_edit: _favorites_edit_label,  # Fork feature (favorites Edit list)
    access_post: _access_label,
    admin_file_save: "save file",
    admin_restore: "restore file",
    admin_action: lambda body: ADMIN_ACTION_LABELS.get(str(body.get("action") or ""), "admin action"),
    settings_backup: "download settings backup",
    settings_restore: "restore settings backup",
    sounds_speak: "speak",
    sounds_play: "play sound",
    sounds_save: "save sound",
    sounds_upload: "upload sound",
    sounds_delete: "delete sound",
    dvswitch_mode: "dvswitch mode",
    dvswitch_tune: "dvswitch tune",
    dvswitch_restart: "dvswitch restart",
    schedule_add: "add schedule",
    schedule_edit: "edit schedule",
    schedule_update: _pause_label,
    schedule_delete: "remove schedule",
    schedule_run: "run schedule",
    command: _command_label,
    **VERB_LABELS,
}
# Logins log themselves; the rest are not actions.
UNAUDITED = {login, logout, setup, favorites_watch, settings_inspect, schedule_seen}
