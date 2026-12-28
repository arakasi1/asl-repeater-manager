"""How the engine reaches its nodes: read one, read a voter, send a command.

``NodeIO`` is the interface, with an adapter for Asterisk's manager and one for the demo; the tests have a third
(``tests/scripted_nodes.py``). ``for_engine`` picks one, once, as the engine is built, so nothing after it asks whether
this is a demo.

What the engine tells the bridge watch and the scheduled link runner about a command stays above it, in
``Engine.send_command``, which is the one caller of ``send``: a command sent here directly would go past both.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from typing import Any, Protocol

from . import demo, demo_network
from .ami import AmiDown, AmiError, AmiPool
from .astdb import NodeDirectory
from .command_result import ERROR
from .config import NodeConfig, Settings
from .parser import build_snapshot, node_status, parse_voter, tx_state

log = logging.getLogger("asl_rm")

_UPTIME_RE = re.compile(r"(\d+)")


class NodeIO(Protocol):
    async def read(self, node_id: str) -> dict[str, Any]:
        """The node's snapshot now. One that can't be read gives an ``offline`` one: this never raises AmiError."""

    async def read_voter(self, node_id: str) -> dict[str, Any]:
        """The voter's receivers now, with an ``error`` when it can't be read."""

    async def send(self, command: str, local: str) -> str:
        """What Asterisk answered to a command that has passed ``commands.check_command``: ``Error: `` and the reason when
        it refused. Raises AmiNotSent when the command never left, and any other AmiError when no answer came, so that
        the node may have carried it out."""


def for_engine(engine: Any) -> NodeIO:
    """The adapter for the engine's settings."""
    if engine.settings.demo:
        # Asked for each time, since a test puts its own links and clock in the engine.
        return DemoNodes(lambda: engine.demo_links, lambda: engine.clock())
    return AsteriskNodes(engine.settings, engine.pool, engine.directory, engine.describe, engine.echolink)


def offline(node: str, desc: str, message: str) -> dict[str, Any]:
    """The snapshot of a node that can't be read."""
    return {
        "node": node,
        "desc": desc,
        "rx_keyed": False,
        "tx_keyed": False,
        "tx_extra": False,
        "remote_keyed": False,
        "remote_keyed_node": None,
        "uptime": None,
        "vars": {},
        "status": {},
        "conns": [],
        "direct": 0,
        "linked": 0,
        "tree": [],  # the open hub watch's (#244)
        "online": False,
        "error": message,
        "tx": "idle",
    }


class DemoNodes:
    """The demo's nodes, with the links as link commands left them."""

    def __init__(self, links: Callable[[], demo_network.LiveLinks], clock: Callable[[], float]):
        self._links = links
        self._clock = clock

    async def read(self, node_id: str) -> dict[str, Any]:
        snapshot = demo.snapshot(node_id, self._clock(), links=self._links())
        snapshot["tx"] = tx_state(snapshot)
        snapshot["status"] = node_status(snapshot["vars"])
        return snapshot

    async def read_voter(self, node_id: str) -> dict[str, Any]:
        return demo.voter(node_id)

    async def send(self, command: str, local: str) -> str:
        return demo.command_result(command, local, self._links(), self._clock())


class AsteriskNodes:
    """Nodes behind Asterisk's manager. Everything goes through ``pool``, which the engine shares and closes: one locked
    connection per host, left alone for a while after a failed connect.

    ``echolink`` is the engine's too: the names found for EchoLink nodes, with when, which ``describe`` goes by."""

    def __init__(
        self, settings: Settings, pool: AmiPool, directory: NodeDirectory, describe: Callable[[str], str],
        echolink: dict[str, tuple[str, float]],
    ):
        self._settings = settings
        self._pool = pool
        self._directory = directory
        self._describe = describe
        self._echolink = echolink
        self._uptime: dict[str, int | None] = {}
        self._ticks: dict[str, int] = {}

    async def read(self, node_id: str) -> dict[str, Any]:
        cfg = self._settings.node_by_id(node_id)
        desc = self._describe(node_id)
        if cfg is None:
            return offline(node_id, desc, "node is not configured")
        self._ticks[node_id] = self._ticks.get(node_id, 0) + 1
        tick = self._ticks[node_id]

        async def ask(client):
            xstat = await client.rpt_status(node_id, "XStat")
            saw = await client.rpt_status(node_id, "SawStat")
            uptime = self._uptime.get(node_id)
            if tick % 10 == 1:
                uptime = _parse_uptime(await client.command("core show uptime seconds"))
                self._uptime[node_id] = uptime
            return xstat, saw, uptime

        try:
            xstat, saw, uptime = await self._pool.call(cfg.ami(), ask)
        except AmiError as exc:
            # The failed connect was already logged; skip the repeats while waiting to retry.
            (log.debug if isinstance(exc, AmiDown) else log.warning)("AMI poll failed for %s: %s", node_id, exc)
            return offline(node_id, desc, "Asterisk manager is not answering")
        if "response: error" in xstat.lower() and "conn:" not in xstat.lower():
            return offline(node_id, desc, "node did not return status")
        await self._remember_echolink(cfg, xstat)
        snapshot = build_snapshot(
            node_id,
            xstat,
            saw,
            desc=self._describe(node_id),
            database={**self._directory.rows},
            overrides=self._settings.overrides,
            echolink={key: value for key, (value, _stamp) in self._echolink.items()},
            uptime=uptime,
        )
        snapshot["tx"] = tx_state(snapshot)
        return snapshot

    async def _remember_echolink(self, cfg: NodeConfig, xstat: str) -> None:
        now = time.time()
        needed = []
        for line in xstat.splitlines():
            match = re.search(r"\b(3\d{6})\b", line)
            if not match:
                continue
            node = match.group(1)
            cached = self._echolink.get(node)
            if cached and now - cached[1] < 300:
                continue
            needed.append(node)
        for node in needed[:3]:
            el_id = node[-6:].lstrip("0") or "0"

            async def lookup(client, el_id=el_id):
                return await client.command(f"echolink dbget nodename {el_id}")

            try:
                raw = await self._pool.call(cfg.ami(), lookup)
            except AmiError:
                return
            name = "EchoLink"
            for row in raw.splitlines():
                if "|" in row:
                    parts = row.split("|")
                    if len(parts) > 1 and parts[1].strip():
                        name = parts[1].strip() + " · EchoLink"
                        break
            self._echolink[node] = (name, now)

    async def read_voter(self, node_id: str) -> dict[str, Any]:
        cfg = self._settings.node_by_id(node_id) or next(
            (item for item in self._settings.nodes if node_id in item.voters),
            None,
        )
        if cfg is None:
            return {"node": node_id, "voted": None, "clients": [], "error": "voter is not configured"}

        async def ask(client):
            return await client.request(["ACTION: VoterStatus", f"NODE: {node_id}"])

        try:
            raw = await self._pool.call(cfg.ami(), ask)
        except AmiError:
            return {"node": node_id, "voted": None, "clients": [], "error": "voter status unavailable"}
        payload = parse_voter(raw)
        payload["node"] = node_id
        return payload

    async def send(self, command: str, local: str) -> str:
        cfg = self._settings.node_by_id(local)
        if cfg is None:
            raise AmiError("node is not configured")

        async def ask(client):
            return await client.command(command)

        return _answer(await self._pool.call(cfg.ami(), ask))


def _answer(raw: str) -> str:
    """What the manager's reply to a command says: its output, or ``Error: `` and why."""
    lines = []
    messages = []
    for line in raw.replace("\r", "").split("\n"):
        line = line.strip()
        if line.lower().startswith("message:"):
            message = line.split(":", 1)[1].strip()
            # The Command action's header for its output, even an empty one: not a reason.
            if message.lower() != "command output follows":
                messages.append(message)
            continue
        if not line or line.lower().startswith(("response:", "actionid:", "privilege:")):
            continue
        if line.lower().startswith("output:"):
            line = line.split(":", 1)[1].strip()
        lines.append(line)
    text = "\n".join(lines).strip()
    if "response: error" in raw.lower():
        # A refusal with no output gives its reason in Message: (#54).
        return ERROR + (text or "\n".join(filter(None, messages)) or "command was rejected")
    return text or "OK"


def _parse_uptime(raw: str) -> int | None:
    for line in raw.replace("\r", "").split("\n"):
        if "uptime" not in line.lower():
            continue
        match = _UPTIME_RE.search(line)
        if match:
            return int(match.group(1))
    return None
