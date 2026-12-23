"""Run the ASL Repeater Manager dashboard."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

from aiohttp import web

from . import archive
from .actions import ActionLog
from .astdb import NodeDirectory
from .auth import AuthStore
from .config import NodeConfig, load_settings
from .history import HistoryStore
from .messages import MessageStore  # Fork feature (saved messages)
from .monitor import Engine
from .schedule import ScheduleStore
from .scheduled_links import ScheduledLinkStore  # Fork feature (scheduled links)
from .sessions import SessionStore
from .server import create_app
from .totals import TotalsStore


def config_path(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit)
    env = os.environ.get("ASL_RM_CONFIG")
    if env:
        return Path(env)
    local = Path.cwd() / "config" / "asl-rm.ini"
    system = Path("/etc/asl-rm/asl-rm.ini")
    if local.is_file():
        return local
    if system.is_file():
        return system
    return local


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    # Fork feature (import-archive): a command of its own, with its own options.
    if argv[:1] == [archive.COMMAND]:
        return archive.main(argv[1:], config_path)
    parser = argparse.ArgumentParser(description="ASL Repeater Manager AllStar dashboard")
    parser.add_argument("--config", help="path to asl-rm.ini")
    parser.add_argument("--demo", action="store_true", help="run with synthetic nodes and no Asterisk")
    parser.add_argument("--listen", help="override the listen address (comma-separated for several)")
    parser.add_argument("--port", type=int, help="override the listen port")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    path = config_path(args.config)
    if not path.is_file():
        print(f"config not found: {path}", file=sys.stderr)
        return 2
    settings = load_settings(path)
    if args.demo:
        settings.demo = True
    if args.listen:
        settings.listen = [part.strip() for part in args.listen.split(",") if part.strip()]
    if args.port:
        settings.port = args.port
    if settings.demo and not settings.nodes:
        settings.nodes = [
            NodeConfig(node="1998", host="demo", port=0, user="demo", password="", voters=["1998"], label="Demo repeater"),
            NodeConfig(node="1999", host="demo", port=0, user="demo", password="", label="Second demo"),
        ]
    # Fork feature (import-archive): hold the stores until exit, so an import can't write while the service runs.
    # The lock lasts while its descriptor is open, so the descriptor is left open on purpose for the life of the process.
    archive.hold_for_service(settings.data_dir)
    directory = NodeDirectory(
        settings.astdb_file,
        settings.private_db,
        "" if settings.demo else settings.astdb_url,
        settings.db_refresh_minutes,
    )
    auth = AuthStore(settings.data_dir / "asl-rm.db")
    history = HistoryStore(settings.data_dir / "history.db", settings.history_days)
    actions = ActionLog(settings.data_dir / "actions.db", settings.action_days)
    schedule = ScheduleStore(settings.data_dir / "schedule.db")
    # Fork feature (daily totals): its store.
    totals = TotalsStore(settings.data_dir / "totals.db")
    # Always opened, so settings backups match between sites with it on and off; only recording is switched.
    sessions = SessionStore(settings.data_dir / "sessions.db", settings.sessions_days)
    links = ScheduledLinkStore(settings.data_dir / "scheduled_links.db")  # Fork feature (scheduled links)
    messages = MessageStore(settings.data_dir / "messages.db")  # Fork feature (saved messages)
    engine = Engine(settings, auth, directory, history, actions, schedule, totals, sessions, links, messages)
    app = create_app(engine)
    web.run_app(
        app, host=settings.listen, port=settings.port,
        access_log_format='%a (for %{X-Forwarded-For}i) "%r" %s %b "%{User-Agent}i"',
        print=lambda msg: logging.getLogger("asl_rm").info(msg),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
