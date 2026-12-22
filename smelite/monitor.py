"""Poll AMI, keep the last-heard log, and scan favorites stats while shown.

Configured nodes are polled continuously while the last-heard log is on, so
key-ups are recorded with no browser open. With the log off, AMI is only
polled while someone is watching. Favorites activity comes from the public
AllStar stats API at up to 30 per-node requests per minute, fetched only while
some page shows favorites (Fork fix: favorites on demand).
"""

from __future__ import annotations

import asyncio
import logging
import re
import sqlite3
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable, Collection, Coroutine, Iterable  # Fork feature (scheduled link countdown, arakasi1/sm-elite#172): Coroutine; (outside links): Collection
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from functools import partial  # Fork feature (failure flags)
from typing import Any

import aiohttp

from . import access, demo
from . import repeater_health  # Fork feature (repeater health)
from . import netmap  # Fork feature (network map)
from .favorites_viewers import FavoritesViewers  # Fork fix (favorites on demand)
from .airtime import AirTimeReader  # Fork feature (air time)
from .actions import DONE, FAILED, REFUSED, ActionLog
from .commands import NODE_RE, action_command, check_command, refuses_advanced
from . import limited_view  # Fork feature (next scheduled link)
from . import bridge_tunes  # Fork feature (bridges, #228)
from . import schedule_verbs  # Fork feature (scheduled verbs)
from .message_schedule import MessageSchedules, is_message_schedule, may_schedule  # Fork feature (scheduled messages)
from .schedule import ACTIONS, VERB_ACTIONS, Job, ScheduleStore, due_minutes  # Fork feature (scheduled verbs): two more
# Fork feature (scheduled links), with their pause, alerts and run summaries.
from .end_wait import Ear, EndWait
from .gate_speaker import QUICK, GateSpeaker
from .hearers import WouldHear, refuse_outside  # Fork feature (outside links)
from .link_alert_player import AlertPlayer, OwnAsterisk, on_this_machine
from .link_alerts import AlertWords  # Fork feature (scheduled link alerts)
from .link_ends import link_ends  # Fork feature (scheduled link countdown)
from .run_summaries import RunSummaries
from .bridge_watch import BridgeWatch  # Fork feature (bridges, #224)
from .messages import Messages, MessageStore  # Fork feature (saved messages)
from .schedule_flags import ACTION, LINK, MESSAGE  # Fork feature (failure flags)
from .scheduled_links import Run, ScheduledLinkStore, next_on_hubs
from .hub_schedule import on_now, up_next  # Fork feature (hub schedule, arakasi1/sm-elite#268)
from .scheduled_links_runner import ScheduledLinkRunner
from .admin import ASTERISK_ACTIONS, AdminTools
from .dvswitch import DVSwitch
from .sounds import POLITE_WAIT, SCOPES, Sounds
from .wording import NodeWords  # Fork feature (message wording)
from .ami import AmiDown, AmiError, AmiNotSent, AmiPool, AmiRejected, apart  # Fork feature (Who can connect on several hubs, arakasi1/sm-elite#155): AmiRejected
from .astdb import NodeDirectory
from .auth import AuthStore
from .config import Settings
from .favorites import load_file
from .digital_talkers import DigitalTalkers  # Fork feature (digital talkers, #227)
from .history import LOCAL, HistoryStore, KeyTracker, Keyup  # Fork feature (link classes): LOCAL
from .keyevents import KeyEvents, KeyListener, event_hosts  # Fork feature (exact key-ups)
from .last_keyup import LastKeyups  # Fork feature (not since joining)
from .rxmeter import COMMANDS as RX_METER_COMMANDS, RxMeter  # Fork feature (RX level meter)
from .totals import DailyTotals, TotalsStore, zone
from .isp import IspLookup
from .link_class import ClassRule, LinkClasses  # Fork feature (link classes)
from . import callsigns  # Fork feature (callsign names)
from . import tones  # Fork feature (directory tones)
from . import netmap_far  # Fork feature (network map far rings)
from .shared_labels import display_labels  # Fork feature (shared labels)
from .sessions import CLASS_METRICS, SessionStore, SessionTracker, parse_allowlist
from .network import NetworkTracker, is_echo, transmissions
from .open_hubs import OpenHubWatch  # Fork feature (open hubs, #245)
from .parser import build_snapshot, describe_node, node_status, parse_voter, tx_state
from .stats import RETRY_AFTER_MAX, STATS_NODE_URL, Sample, StatsCache, StatsLimiter, parse_stats_payload
from .verbs import Verbs, refused

log = logging.getLogger("smelite")

_UPTIME_RE = re.compile(r"(\d+)")
POLITE_POLL = 0.5
POLITE_CLEAR = 1.5
# Fork feature (scheduled links): a command that links two nodes, in any mode, permanently or not.
LINKS_TO = re.compile(r"rpt cmd (\d+) ilink 1?[238] (\d+)")
# Fork feature (scheduled verbs): how long Run now waits for a play before answering that it's still waiting.
RUN_NOW_WAIT = 5.0
SEND_TIMEOUT = 2.0
LOOP_RETRY = 5.0
# Fork feature (last heard by origin): how far around a key-up to look for the
# rest of its transmission, and the poll interval repeaters get.
HEARD_CONTEXT = 300.0
# Last heard is public, so one request reads at most this many stored rows in a pass
# (its own nodes' rows and the context around them together), in at most HEARD_PASSES passes.
HEARD_ROW_BUDGET = 6000
HEARD_PASSES = 3
REPEATER_POLL = 0.4
# Fork feature (daily totals): how often measured transmitter time is saved.
TOTALS_FLUSH = 60.0
# Fork feature (connection history): how often allowlists are reread and open sessions saved.
ALLOWLIST_REFRESH = 300.0
SESSIONS_FLUSH = 60.0


class Hub:
    """One websocket fan-out. Status is public; commands are not on this socket."""

    def __init__(self):
        self.clients: dict[Any, set[str]] = {}
        self.transports: dict[Any, Any] = {}
        self.snapshots: dict[str, dict] = {}
        # Keyed by (watched node, voter id); a voter id need not be a node anyone subscribes to.
        self.voters: dict[tuple[str, str], dict] = {}
        self.activities: dict[str, dict] = {}
        # Fork feature (last heard by origin): live transmissions, each with the nodes that hear it.
        self.live_heard: list[dict] = []
        self.network: dict | None = None
        self.network_view: dict | None = None
        self.today: dict | None = None
        # Fork feature (public limited): sockets that get no favorites activity, live or replayed.
        self.without_activities: set[Any] = set()
        # Fork feature (repeater health): each repeater's dot, sent only to sockets that may see host figures.
        self.repeater_health: dict[str, dict] = {}
        self.host_viewers: set[Any] = set()
        # Fork feature (callsign names): names known so far, sent only to sockets that may see them.
        self.names: dict[str, dict] = {}
        self.name_viewers: set[Any] = set()
        # Fork feature (network map): sockets with the map open, and the map they were last sent.
        self.map_viewers: set[Any] = set()
        self.netmap: dict | None = None
        # When each snapshot was read, and since when each receiver keyed now was; never on the socket as they are.
        self.polled: dict[str, float] = {}
        self.rx_since: dict[str, float] = {}
        # Fork fix (favorites on demand): sockets whose page shows favorites; the stats loop runs only for them.
        self.favorites = FavoritesViewers()
        # Fork feature (failure flags): sockets that may get flags, each with what reads its user's and what it was sent.
        self.flag_viewers: dict[Any, Callable[[], dict]] = {}
        self.flags_sent: dict[Any, dict] = {}
        # Fork feature (scheduled links): the links scheduled links made, by name, and the sockets that may get them,
        # each with what says whether its user still may.
        self.link_names: dict[str, dict[str, str]] = {}
        self.link_name_viewers: dict[Any, Callable[[], bool]] = {}
        # Fork feature (scheduled link countdown, arakasi1/sm-elite#172): when those links end, for the same sockets, and
        # the dashboard's clock, which a page counts by.
        self.link_ends: dict[str, dict[str, dict]] = {}
        self.clock: Callable[[], float] = time.time
        # Fork feature (next scheduled link): each hub's, and the same for the sockets that may get it.
        self.next_links: dict[str, dict[str, str]] = {}
        self.next_link_viewers: dict[Any, Callable[[], bool]] = {}
        # Fork feature (hub schedule, arakasi1/sm-elite#268): each hub box's schedule line, and the sockets that may get it.
        self.hub_schedule: dict[str, dict[str, Any]] = {}
        self.node_schedule: dict[str, dict[str, Any]] = {}  # Fork feature (a repeater's own line, arakasi1/sm-elite#284)
        self.hub_schedule_viewers: dict[Any, Callable[[], bool]] = {}
        # Fork feature (bridges, #228): each bridge's mode and talkgroup, as everyone gets them and with whether it
        # answers, for the sockets that may know that.
        self.bridge_tunes: dict[str, dict] = {}
        self.public_bridge_tunes: dict[str, dict] = {}
        self.bridge_status_viewers: dict[Any, Callable[[], bool]] = {}
        # Fork feature (open hubs, #248): what managers see of the open hubs' links, and the sockets that may get some,
        # each with what cuts it to its user's hubs and what it was sent.
        self.open_hub_marks: dict[str, dict[str, Any]] = {}
        self.open_hub_mark_viewers: dict[Any, Callable[[dict], dict]] = {}
        self.open_hub_marks_sent: dict[Any, dict] = {}

    def add(self, ws: Any, transport: Any = None) -> None:
        self.clients[ws] = set()
        if transport is not None:
            self.transports[ws] = transport

    def hide_activities(self, ws: Any) -> None:
        """Fork feature (public limited): no favorites activity for this socket, live or replayed."""
        if ws in self.clients:
            self.without_activities.add(ws)

    def show_host(self, ws: Any) -> None:
        """Fork feature (repeater health): this socket may get repeaters' health dots (``limited_view.may_see_host``)."""
        if ws in self.clients:
            self.host_viewers.add(ws)

    def show_names(self, ws: Any) -> None:
        """Fork feature (callsign names): this socket may get names (``limited_view.may_see_names``)."""
        if ws in self.clients:
            self.name_viewers.add(ws)

    def show_flags(self, ws: Any, current: Callable[[], dict]) -> None:
        """Fork feature (failure flags): this socket may get flags; ``current`` reads the ones its user may see now."""
        if ws in self.clients:
            self.flag_viewers[ws] = current

    def show_bridge_status(self, ws: Any, allowed: Callable[[], bool]) -> None:
        """Fork feature (bridges, #228): this socket's bridge_tunes say whether each bridge answers while ``allowed`` says
        so."""
        if ws in self.clients:
            self.bridge_status_viewers[ws] = allowed

    def show_link_names(self, ws: Any, allowed: Callable[[], bool]) -> None:
        """Fork feature (scheduled links): this socket may get their names while ``allowed`` says so."""
        if ws in self.clients:
            self.link_name_viewers[ws] = allowed

    def show_next_links(self, ws: Any, allowed: Callable[[], bool]) -> None:
        """Fork feature (next scheduled link): this socket may get each hub's while ``allowed`` says so."""
        if ws in self.clients:
            self.next_link_viewers[ws] = allowed

    def show_hub_schedule(self, ws: Any, allowed: Callable[[], bool]) -> None:
        """Fork feature (hub schedule, arakasi1/sm-elite#268): this socket may get each hub's schedule line while
        ``allowed`` says so."""
        if ws in self.clients:
            self.hub_schedule_viewers[ws] = allowed

    def show_open_hub_marks(self, ws: Any, cut: Callable[[dict], dict]) -> None:
        """Fork feature (open hubs, #248): this socket may get the open hubs' marks, as ``cut`` leaves them for its user
        now."""
        if ws in self.clients:
            self.open_hub_mark_viewers[ws] = cut

    def remove(self, ws: Any) -> None:
        self.clients.pop(ws, None)
        self.transports.pop(ws, None)
        self.without_activities.discard(ws)
        self.host_viewers.discard(ws)  # Fork feature (repeater health)
        self.name_viewers.discard(ws)  # Fork feature (callsign names)
        self.map_viewers.discard(ws)  # Fork feature (network map)
        self.favorites.drop(ws)  # Fork fix (favorites on demand)
        self.flag_viewers.pop(ws, None)  # Fork feature (failure flags)
        self.flags_sent.pop(ws, None)
        self.link_name_viewers.pop(ws, None)  # Fork feature (scheduled links)
        self.next_link_viewers.pop(ws, None)  # Fork feature (next scheduled link)
        self.hub_schedule_viewers.pop(ws, None)  # Fork feature (hub schedule, arakasi1/sm-elite#268)
        self.bridge_status_viewers.pop(ws, None)  # Fork feature (bridges, #228)
        self.open_hub_mark_viewers.pop(ws, None)  # Fork feature (open hubs, #248)
        self.open_hub_marks_sent.pop(ws, None)

    def subscribe(self, ws: Any, nodes: set[str]) -> None:
        if ws in self.clients:
            self.clients[ws] = nodes

    def wanted(self) -> set[str]:
        found: set[str] = set()
        for nodes in self.clients.values():
            found |= nodes
        return found

    async def _send(self, ws: Any, payload: dict) -> bool:
        try:
            await asyncio.wait_for(ws.send_json(payload), SEND_TIMEOUT)
            return True
        except asyncio.TimeoutError:
            # A reader that stopped draining; close() would wait on the same full buffer.
            log.info("websocket: dropped a client that stopped reading")
            transport = self.transports.get(ws)
            if transport is not None:
                transport.abort()
            return False
        except (ConnectionError, RuntimeError, OSError):
            return False

    async def publish(self, payload: dict, only: str | None = None, skip: set[Any] | frozenset[Any] = frozenset()) -> None:
        # Fork feature (public limited): ``skip`` keeps favorites activity off some sockets.
        targets = [ws for ws, nodes in list(self.clients.items()) if (only is None or only in nodes) and ws not in skip]
        if not targets:
            return
        sent = await asyncio.gather(*(self._send(ws, payload) for ws in targets))
        for ws, ok in zip(targets, sent):
            if not ok:
                self.remove(ws)

    async def publish_node(self, snapshot: dict) -> None:
        # Fork fix (connection history): link IP addresses never go out on the socket, on any site.
        snapshot = _without_addresses(snapshot)
        # Fork fix (host vars): host vars stay off the socket (and the replay copy).
        snapshot = _without_host_vars(snapshot)
        # Fork feature (open hubs, #244): the tree names everyone behind each visitor; pages get only its count (linked).
        snapshot.pop("tree", None)
        self.snapshots[snapshot["node"]] = snapshot
        await self.publish({"type": "snapshot", "data": snapshot}, only=snapshot["node"])

    async def publish_voter(self, owner: str, node: str, payload: dict) -> None:
        self.voters[(owner, node)] = payload
        await self.publish({"type": "voter", "node": node, "data": payload}, only=owner)

    async def publish_stats(self, payload: dict) -> None:
        self.activities[payload["node"]] = payload
        await self.publish({"type": "stats", "data": payload}, skip=self.without_activities)

    async def publish_heard(self, done: list[dict], live: list[dict]) -> None:
        """Send finished and live transmissions to each page watching a node that heard them."""
        before = self.live_heard
        self.live_heard = live
        touched = {node for item in (*done, *live, *before) for node in item["heard_on"]}
        targets = [(ws, nodes) for ws, nodes in list(self.clients.items()) if nodes & touched]
        if not targets:
            return
        sent = await asyncio.gather(*(self._send(ws, _heard_for(nodes, done, live)) for ws, nodes in targets))
        for (ws, _nodes), ok in zip(targets, sent):
            if not ok:
                self.remove(ws)

    async def publish_network(self, payload: dict) -> None:
        """Fork feature (node roles): send every page the hubs each repeater is in."""
        self.network = payload
        await self.publish({"type": "network", "data": payload})

    async def publish_network_view(self, view: dict) -> None:
        """Fork feature (repeater strip): each hub's talkers and the repeaters needing a card, on change only."""
        if view == self.network_view:
            return
        self.network_view = view
        await self.publish({"type": "network_view", "data": view})

    async def publish_rx_level(self, node: str, level: dict | None) -> None:
        """Fork feature (RX level meter): a repeater's RX level to the pages watching it; None clears it."""
        await self.publish({"type": "rx_level", "node": node, "data": level}, only=node)

    async def publish_repeater_health(self, node: str, health: dict | None) -> None:
        """Fork feature (repeater health): a repeater's dot to the pages watching it that may see host figures, on
        change only; None clears it."""
        if self.repeater_health.get(node) == health:
            return
        if health is None:
            self.repeater_health.pop(node, None)
        else:
            self.repeater_health[node] = health
        hidden = set(self.clients) - self.host_viewers
        await self.publish({"type": "repeater_health", "node": node, "data": health}, only=node, skip=hidden)

    async def publish_names(self, names: dict) -> None:
        """Fork feature (callsign names): new names to the sockets that may see them, kept for the replay."""
        for key, name in names.items():
            self.names.pop(key, None)  # to the end, so the oldest go first
            self.names[key] = name
        for key in list(self.names)[: max(0, len(self.names) - callsigns.MAX_NAMES)]:
            del self.names[key]
        await self.publish({"type": "names", "data": names}, skip=set(self.clients) - self.name_viewers)

    async def open_map(self, ws: Any, current: dict) -> None:
        """Fork feature (network map): send this socket the map, ``current`` at once and then each change."""
        if ws not in self.clients:
            return
        self.map_viewers.add(ws)
        if current != self.netmap:
            await self.publish_netmap(current)  # every page with it open, this one among them
        elif not await self._send(ws, {"type": "netmap", "data": current}):
            self.remove(ws)

    def close_map(self, ws: Any) -> None:
        """Fork feature (network map): stop sending this socket the map."""
        self.map_viewers.discard(ws)

    async def publish_netmap(self, payload: dict) -> bool:
        """Fork feature (network map): the map to the sockets that have it open, on change only; True when it changed."""
        if payload == self.netmap:
            return False
        self.netmap = payload
        await self.publish({"type": "netmap", "data": payload}, skip=set(self.clients) - self.map_viewers)
        return True

    async def _send_flags(self, ws: Any) -> None:
        if ws not in self.flag_viewers:  # it left while others were being sent theirs
            return
        self.flags_sent[ws] = data = self.flag_viewers[ws]()
        if not await self._send(ws, {"type": "schedule_flags", "data": data}):
            self.remove(ws)

    async def publish_flags(self) -> None:
        """Fork feature (failure flags): each socket that may get flags its own user's, on change only."""
        changed = [ws for ws, current in self.flag_viewers.items() if current() != self.flags_sent.get(ws)]
        await asyncio.gather(*(self._send_flags(ws) for ws in changed))

    # Fork feature (scheduled links): ``viewers`` are the sockets that may get a message, each with what says whether its
    # user still may.

    @staticmethod
    def _may_get(viewers: dict[Any, Callable[[], bool]], ws: Any) -> bool:
        return ws in viewers and viewers[ws]()

    async def _publish_to(self, viewers: dict[Any, Callable[[], bool]], payload: dict) -> None:
        await self.publish(payload, skip={ws for ws in self.clients if not self._may_get(viewers, ws)})

    async def publish_link_names(self, names: dict[str, dict[str, str]]) -> None:
        """Fork feature (scheduled links): {node: {far end: name}} to the sockets that may see it, on change only."""
        if names == self.link_names:
            return
        self.link_names = names
        await self._publish_to(self.link_name_viewers, {"type": "link_names", "data": names})

    async def publish_link_ends(self, ends: dict[str, dict[str, dict]]) -> None:
        """Fork feature (scheduled link countdown): when those links end, to the sockets that get the names, on change only."""
        if ends == self.link_ends:
            return
        self.link_ends = ends
        await self._publish_to(self.link_name_viewers, self._link_ends_message())

    def _link_ends_message(self) -> dict:
        # ``now`` is beside the data, which would never stay the same with it.
        return {"type": "link_ends", "data": self.link_ends, "now": self.clock()}

    async def publish_next_links(self, links: dict[str, dict[str, str]]) -> None:
        """Fork feature (next scheduled link): {hub: {name, start}} to the sockets that may see it, on change only."""
        if links == self.next_links:
            return
        self.next_links = links
        await self._publish_to(self.next_link_viewers, {"type": "next_links", "data": links})

    async def publish_hub_schedule(self, schedule: dict[str, dict[str, Any]], nodes: dict[str, dict[str, Any]]) -> None:
        """Fork feature (hub schedule, arakasi1/sm-elite#268): each hub's schedule line to the sockets that may see it,
        with each repeater's own (``nodes``, arakasi1/sm-elite#284), on change only."""
        if (schedule, nodes) == (self.hub_schedule, self.node_schedule):
            return
        self.hub_schedule = schedule
        self.node_schedule = nodes
        await self._publish_to(self.hub_schedule_viewers, self._hub_schedule_message())

    def _hub_schedule_message(self) -> dict:
        # ``now`` is beside the data, which would never stay the same with it: a page counts "in 4 h" by it.
        return {"type": "hub_schedule", "data": self.hub_schedule, "nodes": self.node_schedule, "now": self.clock()}

    async def publish_bridge_tunes(self, tunes: dict, public: dict) -> None:
        """Fork feature (bridges, #228): each bridge's card line, on change only; ``public`` to the sockets that may not
        know whether it answers."""
        if tunes == self.bridge_tunes:
            return
        self.bridge_tunes, self.public_bridge_tunes = tunes, public
        viewers = {ws for ws in self.clients if self._may_get(self.bridge_status_viewers, ws)}
        await self.publish({"type": "bridge_tunes", "data": tunes}, skip=set(self.clients) - viewers)
        await self.publish({"type": "bridge_tunes", "data": public}, skip=viewers)

    async def publish_open_hub_marks(self, marks: dict[str, dict[str, Any]]) -> None:
        """Fork feature (open hubs, #248): ``open_hubs.marks`` to the sockets that may see some, each cut to its user's
        hubs, on change only."""
        if marks == self.open_hub_marks:
            return
        self.open_hub_marks = marks
        await asyncio.gather(*(self._send_open_hub_marks(ws) for ws in list(self.open_hub_mark_viewers)))

    def _open_hub_marks_message(self, ws: Any) -> dict:
        self.open_hub_marks_sent[ws] = data = self.open_hub_mark_viewers[ws](self.open_hub_marks)
        return {"type": "open_hub_marks", "data": data}

    async def _send_open_hub_marks(self, ws: Any) -> None:
        if ws not in self.open_hub_mark_viewers:  # it left while others were being sent theirs
            return
        sent = self.open_hub_marks_sent.get(ws)
        message = self._open_hub_marks_message(ws)
        if message["data"] != sent and not await self._send(ws, message):
            self.remove(ws)

    async def publish_today(self, payload: dict) -> None:
        """Fork feature (daily totals): today's counters for every node, on change only."""
        if payload == self.today:
            return
        self.today = payload
        await self.publish({"type": "today", "data": payload})

    async def replay(self, ws: Any) -> None:
        nodes = self.clients.get(ws, set())
        messages = []
        if self.network is not None:
            messages.append({"type": "network", "data": self.network})
        if self.network_view is not None:
            messages.append({"type": "network_view", "data": self.network_view})
        if self.today is not None:
            messages.append({"type": "today", "data": self.today})
        if self.bridge_tunes:  # Fork feature (bridges, #228)
            tunes = self.bridge_tunes if self._may_get(self.bridge_status_viewers, ws) else self.public_bridge_tunes
            messages.append({"type": "bridge_tunes", "data": tunes})
        heard = _heard_for(nodes, [], self.live_heard)
        if heard["live"]:
            messages.append(heard)
        for node in nodes:
            if node in self.snapshots:
                messages.append({"type": "snapshot", "data": self.snapshots[node]})
            for (owner, voter), payload in list(self.voters.items()):
                if owner == node:
                    messages.append({"type": "voter", "node": voter, "data": payload})
            if node in self.repeater_health and ws in self.host_viewers:  # Fork feature (repeater health)
                messages.append({"type": "repeater_health", "node": node, "data": self.repeater_health[node]})
        if self.names and ws in self.name_viewers:  # Fork feature (callsign names)
            messages.append({"type": "names", "data": dict(self.names)})
        if self._may_get(self.link_name_viewers, ws):  # Fork feature (scheduled links): an empty one too, so a page drops old names
            messages.append({"type": "link_names", "data": self.link_names})
            messages.append(self._link_ends_message())  # Fork feature (scheduled link countdown)
        if self._may_get(self.next_link_viewers, ws):  # Fork feature (next scheduled link): likewise
            messages.append({"type": "next_links", "data": self.next_links})
        if self._may_get(self.hub_schedule_viewers, ws):  # Fork feature (hub schedule, arakasi1/sm-elite#268): likewise
            messages.append(self._hub_schedule_message())
        if ws in self.open_hub_mark_viewers:  # Fork feature (open hubs, #248): likewise, its user's hubs only
            messages.append(self._open_hub_marks_message(ws))
        if ws not in self.without_activities:  # Fork feature (public limited)
            for payload in list(self.activities.values()):
                messages.append({"type": "stats", "data": payload})
        for message in messages:
            if not await self._send(ws, message):
                self.remove(ws)
                return
        if ws in self.flag_viewers:  # Fork feature (failure flags): read as it is sent, an empty one too, so a page drops old flags
            await self._send_flags(ws)


def _without_addresses(snapshot: dict) -> dict:
    """A copy of a snapshot without the links' IP addresses: the page never shows them, and anyone may watch.

    Fork feature (connection history): operators read addresses from the sessions API instead.
    """
    conns = snapshot.get("conns")
    if not conns:
        return snapshot
    return {**snapshot, "conns": [{key: value for key, value in conn.items() if key != "ip"} for conn in conns]}


def _without_host_vars(snapshot: dict) -> dict:
    """A copy of a snapshot without the host's vars, and with ``status`` cut to the alert and weather the page shows.

    Fork fix (host vars): the rest (temperature, load, disk, uptime) stays on the server.
    """
    trimmed = {key: value for key, value in snapshot.items() if key != "vars"}
    if "status" in trimmed:
        trimmed["status"] = {key: value for key, value in trimmed["status"].items() if key in ("alert", "wx")}
    return trimmed


def _heard_for(nodes: set[str], done: list[dict], live: list[dict]) -> dict:
    """The ``heard`` message for one page: transmissions heard on any node it watches."""

    def pick(items: list[dict]) -> list[dict]:
        return [item for item in items if nodes.intersection(item["heard_on"])]

    return {"type": "heard", "done": pick(done), "live": pick(live)}


def _offline(node: str, desc: str, message: str) -> dict:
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
        "tree": [],  # Fork feature (open hubs, #244)
        "online": False,
        "error": message,
        "tx": "idle",
    }


def _parse_uptime(raw: str) -> int | None:
    for line in raw.replace("\r", "").split("\n"):
        if "uptime" not in line.lower():
            continue
        match = _UPTIME_RE.search(line)
        if match:
            return int(match.group(1))
    return None


class StayedBusy(ValueError):
    """Fork feature (scheduled verbs): the node wasn't unkeyed for a moment within POLITE_WAIT, so nothing played."""


class ChangedByHand(Exception):
    """Fork feature (scheduled messages): somebody paused, removed or edited a scheduled play while it waited, so it doesn't play."""


def _keyed(snapshot: dict) -> bool:
    """Fork feature (scheduled verbs): whether someone is talking on the node, on its own receiver or on a link."""
    return bool(snapshot.get("rx_keyed") or snapshot.get("remote_keyed"))


class Engine:
    def __init__(
        self,
        settings: Settings,
        auth: AuthStore,
        directory: NodeDirectory,
        history: HistoryStore | None = None,
        actions: ActionLog | None = None,
        schedule: ScheduleStore | None = None,
        # Fork feature (daily totals): its store.
        totals: TotalsStore | None = None,
        sessions: SessionStore | None = None,
        # Fork feature (scheduled links): its store.
        scheduled_links: ScheduledLinkStore | None = None,
        messages: MessageStore | None = None,  # Fork feature (saved messages): their store.
    ):
        self.settings = settings
        # Fork feature (scheduled links): the time scheduled links, and what pages show of scheduled messages, go by, and the demo network with them, so a test can
        # set both at once. Everything else keeps the real one.
        self.clock: Callable[[], float] = time.time
        self.auth = auth
        self.directory = directory
        self.history = history
        self.actions = actions
        self.schedule = schedule
        self.keys = KeyTracker()
        # Fork feature (last heard by origin): key-ups that ended in the last HEARD_CONTEXT seconds,
        # to place the echoes of a transmission.
        self._heard_recent: list[dict] = []
        # Fork fix (missed relays, arakasi1/sm-elite#137): the nodes each of those transmissions was sent with,
        # and the hubs it was counted for.
        self._heard_sent: dict[int, tuple[set[str], set[str]]] = {}
        # Fork feature (not since joining): each hub link's last key-up, for its row on the hub card.
        self.last_keyups = LastKeyups(history)
        self.network = NetworkTracker({node: settings.node_info(node) for node in settings.monitored_ids()})
        self.talkers = DigitalTalkers.for_engine(self)  # Fork feature (digital talkers, #227): None unless a bridge asks
        self._pruned_at = 0.0
        # Fork feature (daily totals): counts per day, kept forever.
        self.totals = totals
        self.daily = self._daily(totals)
        self._flushed_at = 0.0
        # Fork feature (air time): repeaters' TX time from app_rpt, read beside the polls.
        self.air_time = None if self.daily is None else AirTimeReader(
            self.daily.observe_air,
            demo=(lambda node, when: demo.demo_network.nodestat(node, when, self.daily.tz)) if settings.demo else None,
        )
        # Fork feature (exact key-ups): repeaters' local key-ups from app_rpt's AMI key events.
        hosts = event_hosts(settings, self.network.repeaters)
        self.key_listener = KeyListener(
            KeyEvents(self.keys, [node for _login, nodes in hosts for node in nodes]), hosts, self._keyups_done,
            connect=demo.demo_network.connect_events if settings.demo else None, after_poll=True,
        )
        # Fork feature (link classes): one class rule for sessions, hub rows and Last heard.
        self.class_rule = ClassRule.for_site(settings)
        self.session_store = sessions
        self.sessions = self._session_tracker(sessions) if settings.sessions_enabled else None
        # Fork feature (link classes): each live link's class by direction, with roles only.
        self.link_classes = LinkClasses(self.class_rule) if self.network.active else None
        self._allowlists: dict[str, set[str]] = {}
        self.admin = AdminTools(
            settings.admin_enabled or settings.demo,
            settings.admin_config_dir,
            settings.admin_log_file,
            settings.admin_helper,
            demo=settings.demo,
            smelite_dir=settings.config_dir,
        )
        self.sounds = Sounds(
            settings,
            self.admin.run_helper,
            demo=settings.demo,
            check_folder=lambda: self.admin.require_folder("sounds", settings.sounds_dir, "[sounds] directory"),
        )
        # Fork feature (saved messages): the store is open on every site, for the settings backup.
        self.message_store = messages
        # Fork feature (message wording): what {club} and {callsign} are on each node.
        self.words = NodeWords(settings.on_air, lambda node: self.verbs.name(node))
        self.dvswitch = DVSwitch(settings.dvswitch_file, demo=settings.demo)
        self._demo_access: dict[tuple[str, str], dict[str, str]] = {}
        # Fork feature (operators' allow list): held from checking a node's lists until they are changed.
        self.access_locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        # Fork feature (manager verbs): the hub demo's links, changed by the link commands it accepts.
        # Fork feature (linked wording): with a repeater that leaves the hub for a Linked node now and then.
        self.demo_links = demo.demo_network.LiveLinks(links=demo.demo_network.RUNNING_LINKS, gates=demo.demo_network.GATES)
        self.verbs = Verbs(
            {node: settings.node_info(node) for node in settings.monitored_ids()},
            run=lambda command, local: self.run_command(command, local),
            read=lambda node: self._poll_node(node),
            display=display_labels(settings),  # Fork feature (shared labels)
        )
        # Fork feature (saved messages): only with node roles, and after the verbs, whose names for the nodes are in what can't be said.
        self.messages = Messages(messages, self.sounds, MessageSchedules(self), self.words) if messages is not None and settings.has_roles() else None
        self.hub = Hub()
        self.hub.clock = lambda: self.clock()  # Fork feature (scheduled link countdown)
        # Fork feature (scheduled links): it has a loop of its own, and each tick is a task of its own.
        self.scheduled_links = scheduled_links
        pause = settings.end_pause_minutes * 60
        self.ear = Ear(self._transmissions, self._live_rows, keep=pause + 60)
        # Fork feature (scheduled link alerts).
        self.alert_words = AlertWords(self.words, self.verbs, self.sounds.max_chars)
        self.link_alerts = AlertPlayer(
            [OwnAsterisk(self.sounds, here=self.on_own_asterisk, play=self._play, name=self.verbs.name, said=self.words.said,
                         saved=self.saved_sound, unfiled=lambda: self.messages.unfiled() if self.messages is not None else {}),
             GateSpeaker(self._ask_gate, login=self._gate_login, repeaters=self.verbs.repeaters, name=self.verbs.name,
                         said=self.words.said)],
            self.verbs, clock=lambda: self.clock(), clear=self.wait_until_clear)
        self.link_runner = None if scheduled_links is None else ScheduledLinkRunner(
            scheduled_links, self.verbs, barred=self.owner_barred, record=self.record, flag=partial(self.flag_failure, kind=LINK),
            changed=self._runs_changed, dropped=self._run_dropped,
            waited=self._end_waited,  # Fork feature (scheduled link countdown)
            alerts=self.link_alerts, words=self.alert_words, lead=settings.alert_lead_minutes * 60,
            actions=lambda: schedule.jobs() if schedule is not None else (),
            wait=EndWait(self.ear, self.verbs, pause=pause, local_after=settings.end_local_minutes * 60,
                         limit=settings.end_limit_minutes * 60))
        self.run_summaries = self._summaries()  # Fork feature (run summaries)
        # Fork feature (bridges, #224): drops a bridge from its hub while the hub links out; None without a bridge.
        self.bridge_watch = BridgeWatch.for_engine(self)
        self.verbs.bridge_watch = self.bridge_watch  # #229: the verbs drop it before they dial out
        # Fork feature (open hubs, #245): drops a visitor that brings too many; None without a hub with max_behind.
        self.open_hubs = OpenHubWatch.for_engine(self)
        self._link_ticks: set[asyncio.Task] = set()
        self._hub_schedule_failing = False  # Fork feature (hub schedule, #268): logged once until it works
        # Fork feature (callsign names): off unless [database] callsign_lookup is set.
        self.callsigns = callsigns.CallsignNames.for_site(
            settings, self.hub.publish_names, lambda key: callsigns.directory_call(self.directory, key))
        # Fork feature (directory tones): off unless [database] tones is set.
        self.tones = tones.ToneDirectory.for_site(settings)
        self.pool = AmiPool()
        # Fork feature (RX level meter): repeaters' RxAudioStats while keyed, on connections of its own.
        self.rx_meter = RxMeter(self.hub.publish_rx_level, ask=self._demo_rx_stats if settings.demo else None)
        self.stats = StatsCache()
        self.stats_limit = StatsLimiter(gap=settings.stats_gap)
        # Fork feature (network map far rings): off unless network_map = asl; shares the stats limiter.
        # Fork feature (map while talking, #253): in the hub demo its made-up stats answer instead of AllStarLink.
        self.far = netmap_far.for_engine(self, fetch=demo.demo_network.allstar_fetch(
            settings.monitored_ids(), lambda: self.demo_links) if settings.demo else None)
        self.http: aiohttp.ClientSession | None = None
        self.favorite_file = "favorites.ini"
        self.stop = asyncio.Event()
        self._uptime: dict[str, int | None] = {}
        self._ticks: dict[str, int] = {}
        self._echolink: dict[str, tuple[str, float]] = {}
        self._tasks: list[asyncio.Task] = []
        self._held: dict[tuple[str, ...], float] = {}
        self._polite: dict[str, asyncio.Task] = {}
        self._plays: dict[int | None, asyncio.Task[str]] = {}  # Fork feature (scheduled verbs): waiting, by job id
        self.login_failures: dict[str, list[float]] = {}
        # Fork feature (action log): when each address's current login lockout was logged.
        self.login_lockouts: dict[str, float] = {}

    def describe(self, node: str) -> str:
        names = {key: value for key, (value, _stamp) in self._echolink.items()}
        rows = dict(self.directory.rows)
        if self.settings.demo:
            # Fork feature (hub demo network): the configured demo nodes' names.
            rows = {**demo.directory(self.settings.monitored_ids()), **rows}
        return describe_node(node, rows, self.settings.overrides, names)

    def _daily(self, store: TotalsStore | None) -> DailyTotals | None:
        """Fork feature (daily totals): the counter, in the configured time zone."""
        if store is None:
            return None
        try:
            tz = zone(self.settings.timezone)
        except ValueError as exc:
            log.warning("daily totals: %s; using the system's time zone", exc)
            tz = None
        return DailyTotals(
            store, self.settings.display_order(), self.network.hubs, tz, self.settings.kerchunk_seconds,
            repeaters=list(self.network.repeaters) if self.network.active else None,
            # Fork feature (air time): repeaters' TX time comes from app_rpt.
            air_nodes=list(self.network.repeaters),
            # Fork feature (QSOs).
            qso_quiet=self.settings.qso_quiet_seconds,
        )

    def _summaries(self) -> RunSummaries | None:
        """Fork feature (run summaries): what is heard during scheduled links, worked out from Last heard."""
        if self.link_runner is None or self.daily is None or not self._recording() or not self.settings.has_roles():
            return None
        return RunSummaries(
            self.totals.run_summaries, self.daily, self.history, runs=self.scheduled_links.under_way,
            linked=lambda a, b: self.network.linked(a, b, time.time()),
            live=lambda: [keyup.started for keyup in self.keys.open.values()],
        )

    async def start(self) -> None:
        # Fork feature (daily totals): recount today from Last heard.
        await self.rebuild_totals()
        # Read the allowlists before the first poll, so the links already up get the right class.
        await self.refresh_members()
        timeout = aiohttp.ClientTimeout(total=20)
        self.http = aiohttp.ClientSession(timeout=timeout)
        if self.settings.demo:
            # Fork feature (hub demo network): the configured demo nodes' names.
            self.directory.rows.update(demo.directory(self.settings.monitored_ids()))
        else:
            self.directory.load_files()
            try:
                await self.directory.refresh(self.http)
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as exc:
                log.warning("node directory refresh failed: %s", exc)
        if self.tones is not None:  # Fork feature (directory tones): the last copy now; the directory loop fetches
            await self.tones.load()
        self._tasks = [
            asyncio.create_task(self._poll_loop(), name="poll"),
            asyncio.create_task(self._stats_loop(), name="stats"),
            asyncio.create_task(self._directory_loop(), name="directory"),
            asyncio.create_task(self._schedule_loop(), name="schedule"),
        ]
        if self.link_runner is not None:  # Fork feature (scheduled links)
            self._tasks.append(asyncio.create_task(self._scheduled_links_loop(), name="scheduled links"))
        if self.bridge_watch is not None:  # Fork feature (bridges, #224): its reads keep the hubs watched, page open or not
            self._tasks.append(asyncio.create_task(self.bridge_watch.run(self.stop, lambda: self.clock()), name="bridges"))
        if self.open_hubs is not None:  # Fork feature (open hubs, #245): watched page open or not
            self._tasks.append(asyncio.create_task(self.open_hubs.run(self.stop, lambda: self.clock()), name="open hubs"))
        # Fork feature (connection history): allowlists, saving and pruning.
        if self.sessions is not None:
            self._tasks.append(asyncio.create_task(self._sessions_loop(), name="sessions"))
        for task in self._tasks:
            task.add_done_callback(self._task_done)
        # Fork feature (exact key-ups): key events only feed Last heard.
        if self._recording():
            self.key_listener.start()
        await self.start_callsign_names()  # Fork feature (callsign names)
        await self.publish_link_names()  # Fork feature (scheduled links): of the runs a restart left in progress
        await self.publish_next_links()  # Fork feature (next scheduled link)
        if self.far is not None:  # Fork feature (network map far rings)
            await self.far.start()

    async def start_callsign_names(self) -> None:
        """Fork feature (callsign names): start the lookups, with the sources most recently in Last heard."""
        if self.callsigns is not None:
            nodes = self.settings.display_order()
            heard = self.history.recent_sources(nodes, callsigns.HEARD_SEED) if self._recording() else ()
            await self.callsigns.start(heard)

    async def refresh_tones(self, now: float | None = None) -> None:
        """Fork feature (directory tones): read the last mapData download, and fetch a new one once a day."""
        if self.tones is not None:
            await self.tones.update(self.http, now)

    def tone_of(self, node: str) -> str:
        """Fork feature (directory tones): a node's tone, nodes.ini's before AllStarLink's directory's; "" for none."""
        return tones.tone_of(self.settings, self.tones, node)

    def _task_done(self, task: asyncio.Task) -> None:
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            log.error("background task %s stopped: %s", task.get_name(), exc, exc_info=exc)
        elif not self.stop.is_set():
            log.error("background task %s stopped unexpectedly", task.get_name())

    async def close(self) -> None:
        self.stop.set()
        # Fork feature (scheduled links): a change cut short here is taken up again at the next start.
        waiting = [*self._polite.values(), *self._plays.values(), *self._link_ticks]
        for task in [*self._tasks, *waiting]:
            task.cancel()
        await asyncio.gather(*self._tasks, *waiting, return_exceptions=True)
        await self.link_alerts.close()  # Fork feature (scheduled link alerts)
        # Fork feature (exact key-ups): before Last heard closes.
        await self.key_listener.close()
        await self.rx_meter.close()  # Fork feature (RX level meter)
        if self.callsigns is not None:  # Fork feature (callsign names)
            await self.callsigns.close()
        if self.far is not None:  # Fork feature (network map far rings)
            await self.far.close()
        await self.pool.close()
        # Fork feature (air time): stop NodeStat reads before the totals are saved.
        if self.air_time is not None:
            await self.air_time.close()
        if self.http is not None:
            await self.http.close()
        # Fork feature (daily totals): save the TX time measured so far.
        if self.daily is not None:
            await self._flush_totals(force=True)
        if self.history is not None:
            self.history.close()
        # Fork feature (daily totals).
        if self.totals is not None:
            self.totals.close()
        if self.session_store is not None:
            self._flush_sessions()
            self.session_store.close()
        if self.actions is not None:
            self.actions.close()
        if self.schedule is not None:
            self.schedule.close()
        if self.scheduled_links is not None:  # Fork feature (scheduled links)
            self.scheduled_links.close()
        if self.message_store is not None:  # Fork feature (saved messages)
            self.message_store.close()

    def record(self, user: str, action: str, **fields: str) -> None:
        if self.actions is None:
            return
        try:
            self.actions.add(user, action, **fields)
        except sqlite3.Error as exc:
            log.warning("action log: could not record %s: %s", action, exc)

    def _recording(self) -> bool:
        return self.history is not None and self.settings.history_enabled

    async def _poll_loop(self) -> None:
        while not self.stop.is_set():
            interval = 1.0
            try:
                watched = self.hub.wanted()
                # Fork feature (node roles, connection history): the nodes that must be polled, watched or not.
                polled = self._polled(watched)
                if not polled:
                    await asyncio.sleep(1)
                    continue
                # Fork feature (last heard by origin): repeaters set the pace (REPEATER_POLL).
                interval = self._poll_interval(polled)
                # Hosts are polled side by side; nodes on one host still go in order.
                # Each host contains its own failure, so one host failing never cancels
                # another mid-request; the task group still awaits them all on shutdown.
                groups = self._host_groups(polled)
                # Forget hold-offs for groups that changed shape when the watched set did.
                self._held = {key: until for key, until in self._held.items() if list(key) in groups}
                async with asyncio.TaskGroup() as group_tasks:
                    for group in groups:
                        group_tasks.create_task(self._poll_group_guarded(group, watched))
                self._prune()
                await self.publish_bridge_tunes()  # Fork feature (bridges, #228): retuned or silent outside the dashboard
                # Fork feature (daily totals): save TX time once a minute.
                await self._flush_totals()
            except Exception:
                log.exception("poll: cycle failed; retrying in %.0f seconds", LOOP_RETRY)
                interval = LOOP_RETRY
            await asyncio.sleep(interval)

    def _polled(self, watched: set[str]) -> set[str]:
        polled = set(watched)
        # Fork feature (connection history): sessions are recorded with no page open, like Last heard.
        # Fork feature (network map): and while a page has the map open, so it shows every node of ours.
        if self._recording() or self.sessions is not None or self.hub.map_viewers:
            polled |= set(self.settings.monitored_ids())
        elif watched:
            # Hub membership needs every hub and repeater, whichever of them the page shows.
            polled |= set(self.network.nodes())
        # Fork feature (scheduled links): an end that waits for a pause has to hear the key-ups, page open or not.
        if self.link_runner is not None and self.link_runner.listening:
            polled |= set(self.network.nodes())
        return polled

    def _poll_interval(self, polled: set[str]) -> float:
        interval = 1.0
        for node_id in polled:
            # Fork feature (last heard by origin): a repeater's receiver has no timer, so poll it fast.
            if node_id in self.network.repeaters:
                interval = min(interval, REPEATER_POLL)
                continue
            cfg = self.settings.node_by_id(node_id)
            if cfg is not None:
                interval = min(interval, max(0.4, cfg.poll_interval))
        return interval

    def _host_groups(self, nodes: set[str]) -> list[list[str]]:
        groups: dict[Any, list[str]] = {}
        for node_id in sorted(nodes):
            cfg = self.settings.node_by_id(node_id)
            key = AmiPool.key(cfg.ami()) if cfg is not None and not self.settings.demo else ("node", node_id)
            groups.setdefault(key, []).append(node_id)
        return list(groups.values())

    async def _poll_group_guarded(self, nodes: list[str], watched: set[str]) -> None:
        """Poll one host group; after a failure, hold just that group off for LOOP_RETRY."""
        key = tuple(nodes)
        if time.monotonic() < self._held.get(key, 0.0):
            return
        try:
            await self._poll_group(nodes, watched)
        except Exception:
            log.exception("poll: %s failed; retrying in %.0f seconds", ", ".join(nodes), LOOP_RETRY)
            self._held[key] = time.monotonic() + LOOP_RETRY
        else:
            self._held.pop(key, None)

    async def _poll_group(self, nodes: list[str], watched: set[str]) -> None:
        for node_id in nodes:
            cfg = self.settings.node_by_id(node_id)
            snapshot = await self._poll_node(node_id)
            netmap.note_poll(self, snapshot)  # Fork feature (network map): its timers count back from here
            self.verbs.note(snapshot)  # Fork feature (scheduled links): what a hub had, should it fall silent
            # Fork feature (link classes): the class on each link, before anyone sees it.
            if self.link_classes is not None:
                snapshot = self.link_classes.observe(snapshot)
            if self.tones is not None:  # Fork feature (directory tones)
                self.tones.stamp(snapshot, self.tone_of)
            await self.hub.publish_node(snapshot)
            if self.callsigns is not None:  # Fork feature (callsign names): who is on the page
                await self.callsigns.observe(str(conn.get("node", "")) for conn in snapshot.get("conns") or [])
            await netmap.publish(self)  # Fork feature (network map)
            # Fork feature (repeater health): the dot, from the vars the socket never carries.
            await self._publish_health(snapshot)
            # Fork feature (node roles): hub membership.
            if self.network.observe(snapshot, time.time()):
                await self.hub.publish_network(self.network.payload())
            if self.network.active and node_id in self.network.nodes():
                # Fork feature (not since joining): forget links that left; last key-ups only while Last heard records them.
                self.last_keyups.seen(snapshot)
                last_keyup = self.last_keyups.lookup if self._recording() else None
                await self.hub.publish_network_view(self.network.live_view(time.time(), last_keyup))
            await self._record(snapshot)
            # Fork feature (air time): app_rpt's TX time, every nodestat_seconds.
            self._read_air_time(snapshot)
            # Fork feature (RX level meter).
            self._meter_rx(snapshot, watched)
            # Fork feature (connection history).
            self._track_sessions(snapshot)
            if cfg is not None and node_id == cfg.node and node_id in watched:
                for voter_node in cfg.voters:
                    payload = await self._poll_voter(voter_node)
                    await self.hub.publish_voter(node_id, voter_node, payload)

    def _listen(self, snapshot: dict) -> None:
        """Fork feature (scheduled links): tell the ear a node was polled, and its key-ups while Last heard records none."""
        if self.link_runner is None or not self.network.active:
            return
        if self._recording():
            self.ear.polled(snapshot, time.time())
        elif self.link_runner.listening:
            now = self.clock()
            self.ear.polled(snapshot, now)
            finished, _changed = self.keys.observe(snapshot, now)
            self.ear.heard(finished, now)

    async def _record(self, snapshot: dict) -> None:
        self._listen(snapshot)
        if not self._recording():
            return
        now = time.time()
        if self.talkers is not None:  # Fork feature (digital talkers, #227): a bridge's log, up to this poll
            await self.talkers.read(str(snapshot["node"]), now)
        # Fork feature (exact key-ups): handovers between the key event listener and polls come first.
        early = self.key_listener.events.before_poll(snapshot, now)
        finished, changed = self.keys.observe(snapshot, now)
        self._stamp_classes([*self.keys.open.values(), *finished])  # Fork feature (link classes)
        # Fork feature (digital talkers, #227): who it is, before the key-up is stored or sent.
        corrected: list[Keyup] = []
        if self.talkers is not None:
            named, corrected = self.talkers.name(snapshot, now)
            changed = changed or named
            self.network.talkers = self.talkers.now()
        # Fork feature (daily totals): TX time from every poll.
        if self.daily is not None:
            self.daily.observe_tx(snapshot, now)
        await self._keyups_done([*early, *finished], changed or bool(early), now)
        await self._talkers_corrected(corrected, now)

    async def _talkers_corrected(self, keyups: list[Keyup], now: float) -> None:
        """Fork feature (digital talkers, #227): stored key-ups whose talker the log named late, saved and sent again."""
        rows = {keyup.id: keyup.as_dict(now) for keyup in keyups}
        if not rows:
            return
        try:
            for keyup in keyups:
                self.history.set_talker(keyup)
        except sqlite3.Error as exc:
            log.warning("last heard: could not save who talked on %s: %s", keyup.node, exc)
        self._heard_recent = [rows.get(row["id"], row) for row in self._heard_recent]
        merged = self._transmissions([*self._heard_recent, *self._live_rows(now)], now)
        await self.hub.publish_heard([item for item in merged if item["id"] in rows], [item for item in merged if item["live"]])

    def _stamp_classes(self, keyups: list[Keyup]) -> None:
        """Fork feature (link classes): a link key-up keeps the class its link had when it started."""
        if self.link_classes is None:
            return
        for keyup in keyups:
            if not keyup.link_class and keyup.source != LOCAL:
                keyup.link_class = self.link_classes.of(keyup.node, keyup.source)
                # Fork feature (linked wording): and a Linked link's count of the nodes behind it.
                keyup.linked = self.link_classes.behind_of(keyup.node, keyup.source)

    # Fork feature (exact key-ups): store, publish and count finished key-ups, polled or from key events.
    async def _keyups_done(self, finished: list[Keyup], changed: bool, now: float) -> None:
        if not changed or not self._recording():
            return
        self.ear.heard(finished, now)  # Fork feature (scheduled links)
        # Fork feature (last heard by origin): the stored ids, to publish whole transmissions.
        stored = set()
        for keyup in finished:
            try:
                stored.add(self.history.add(keyup).id)
            except sqlite3.Error as exc:
                log.warning("last heard: could not store a key-up on %s: %s", keyup.node, exc)
        self.last_keyups.stored(keyup for keyup in finished if keyup.id in stored)  # Fork feature (not since joining)
        recent = [row for row in self._heard_recent if row["ended"] >= now - HEARD_CONTEXT]
        self._heard_recent = recent + [keyup.as_dict(now) for keyup in finished]
        merged = self._transmissions([*self._heard_recent, *self._live_rows(now)], now)
        done = [item for item in merged if item["id"] is not None and item["id"] in stored]
        grown, gained = self._heard_grown(merged, stored, now)  # Fork fix (missed relays)
        live = [item for item in merged if item["live"]]
        await self.hub.publish_heard([*done, *grown], live)
        if self.daily is not None:
            self.daily.hearing(live)  # Fork feature (unanswered key-ups): one may be the answer another waits for
            await self._count_totals([keyup.as_dict(now) for keyup in finished if keyup.id in stored], [*done, *gained], now)

    def _heard_grown(self, merged: list[dict], stored: set, now: float) -> tuple[list[dict], list[dict]]:
        """Fork fix (missed relays): sent transmissions heard on more nodes since, as they are now and as hubs gained.

        Echoes that start after their origin ended (a relay a hub missed, folded into the RF key-up it
        passed on) join a transmission already sent. Once one of them has ended it is sent again, and
        counted again only for the hubs it gained, so the live counts match a rebuild.
        """
        if not self.network.hubs:
            return [], []
        current = {item["id"]: item for item in merged if item["id"] is not None and not item["live"]}
        for key in stored.intersection(current):
            self._heard_sent[key] = (set(current[key]["heard_on"]), set(current[key]["hubs"]))
        grown, gained = [], []
        # Only ended echoes decide what a transmission gained: a live one can still turn out not to be its own.
        # Live RF key-ups stay in, so a relay goes to the same key-up here as in the rows sent.
        live_rf = [row for row in self._live_rows(now) if row["kind"] == "local"]
        # A hub hearing a link right now has a row of its own for it, which counts when it ends: it missed no relay.
        hearing = {row["node"] for row in self._live_rows(now) if row["kind"] != "local"}
        for item in self._transmissions([*self._heard_recent, *live_rf], now) if stored else ():
            now_item = current.get(item["id"])
            before = self._heard_sent.get(item["id"])
            if now_item is None or before is None or item["id"] in stored:
                continue
            heard, hubs = before
            if not set(item["heard_on"]) <= heard:
                grown.append(now_item)
                heard = heard | set(now_item["heard_on"])
            new = [hub for hub in item["hubs"] if hub not in hubs and hub not in hearing]
            if new:
                gained.append({**now_item, "hubs": new})
            self._heard_sent[item["id"]] = (heard, hubs | set(new))
        # Kept while the key-up it started with is among the recent ones, whether or not it is a transmission now.
        recent = {row["id"] for row in self._heard_recent}
        self._heard_sent = {key: value for key, value in self._heard_sent.items() if key in recent}
        return grown, gained

    def _live_rows(self, now: float) -> list[dict]:
        return [keyup.as_dict(now) for keyup in self.keys.open.values()]

    def _transmissions(self, rows: list[dict], now: float) -> list[dict]:
        return transmissions(
            rows,
            self.settings.display_order(),
            self.network.hubs,
            now=now,
            kerchunk_seconds=self.settings.kerchunk_seconds,
            repeaters=list(self.network.repeaters) if self.network.active else None,
        )

    # Fork feature (daily totals): count what Last heard stores; pages with roles get today's counters.

    async def _count_totals(self, finished: list[dict], done: list[dict], now: float) -> None:
        try:
            counted = self.daily.count(finished, done)
        except sqlite3.Error as exc:
            log.warning("daily totals: could not count key-ups: %s", exc)
            return
        if counted:
            await self._publish_today(now)

    async def _flush_totals(self, force: bool = False) -> None:
        """Save transmitter time now and then, and move pages to a new day at midnight."""
        now = time.time()
        if self.daily is None:
            return
        # Fork feature (unanswered key-ups): nothing is heard as the time to answer one runs out, so each round asks.
        due = self.daily.stopped_waiting(now)
        if not force and now - self._flushed_at < TOTALS_FLUSH:
            if due:
                await self._publish_today(now)
            return
        self._flushed_at = now
        try:
            self.daily.flush(now)
        except sqlite3.Error as exc:
            log.warning("daily totals: could not save transmitter time: %s", exc)
            return
        await self._publish_today(now)

    # Fork feature (air time): start a repeater's NodeStat read when due (airtime.AirTimeReader); never waits.
    def _read_air_time(self, snapshot: dict) -> None:
        node_id = str(snapshot.get("node"))
        if self.air_time is None or not self._recording() or node_id not in self.network.repeaters:
            return
        if snapshot.get("online"):
            cfg = self.settings.node_by_id(node_id)
            login = cfg.ami() if cfg is not None else None
            self.air_time.ask(node_id, login, time.time(), self.settings.nodestat_seconds)

    # Fork feature (repeater health): a repeater's health dot from its own published machine stats.
    async def _publish_health(self, snapshot: dict) -> None:
        node_id = str(snapshot.get("node"))
        if node_id in self.network.repeaters:
            await self.hub.publish_repeater_health(node_id, repeater_health.summary(snapshot.get("vars") or {}))

    # Fork feature (RX level meter): read a metered repeater's RX level while its RX is keyed and a page watches it.
    def _meter_rx(self, snapshot: dict, watched: set[str]) -> None:
        node_id = str(snapshot.get("node"))
        if node_id not in self.network.repeaters:
            return
        driver = self.settings.node_info(node_id).rx_meter
        if not driver:
            return
        cfg = self.settings.node_by_id(node_id)
        keyed = bool(snapshot.get("online") and snapshot.get("rx_keyed")) and node_id in watched
        self.rx_meter.update(node_id, cfg.ami() if cfg is not None else None, RX_METER_COMMANDS[driver], keyed)

    # Fork feature (RX level meter): the hub demo answers the meter from its traffic script.
    @staticmethod
    async def _demo_rx_stats(node: str, _login: dict | None, command: str) -> str:
        return demo.demo_network.rx_stats(node, command, time.time())

    async def rebuild_totals(self) -> None:
        """Recount today from Last heard: at startup, and after a settings restore."""
        if self.daily is None or not self._recording():
            return
        try:
            self.daily.rebuild(self.history, time.time())
        except sqlite3.Error as exc:
            log.warning("daily totals: could not recount today: %s", exc)
            return
        await self._publish_today(time.time())

    async def _publish_today(self, now: float) -> None:
        payload = self.today_counters(now)
        if payload is not None:
            await self.hub.publish_today(payload)

    # Fork feature (repeater tile figures): shared with the startup data, so tiles show the counters at once.
    def today_counters(self, now: float) -> dict | None:
        """Today's counters as the socket's ``today`` message carries them, or None where the page shows none."""
        # The counters show only in the hub layout, so pages without roles get no new message.
        if self.daily is None or not self.network.active:
            return None
        try:
            return self.daily.today(now)
        except sqlite3.Error as exc:
            log.warning("daily totals: could not read today's counters: %s", exc)
            return None

    # Fork feature (connection history): sessions per link, their class, and counts by class in the daily totals.

    def _session_tracker(self, store: SessionStore | None) -> SessionTracker | None:
        if store is None:
            return None
        return SessionTracker(
            # Fork feature (link classes): the engine's class rule.
            store, self.settings.display_order(), self.network.hubs, self.class_rule,
            isp=IspLookup(self.settings.isp_database),
        )

    def _partners(self) -> set[str]:
        """Fork feature (partner hub model, ADR 0004): every hub and repeater with an operator tag."""
        return set(self.class_rule.partners)  # Fork feature (link classes): as the class rule has them

    def _track_sessions(self, snapshot: dict) -> None:
        if self.sessions is None:
            return
        try:
            opened = self.sessions.observe(snapshot, time.time())
        except sqlite3.Error as exc:
            log.warning("connection history: could not record links on %s: %s", snapshot.get("node"), exc)
            return
        if not opened or self.daily is None:
            return
        counts: dict[tuple[str, str, str], float] = {}
        for item in opened:
            key = (self.daily.day(item["connected"]), item["node"], CLASS_METRICS[item["class"]])
            counts[key] = counts.get(key, 0) + 1
        try:
            self.daily.store.add(counts)
        except sqlite3.Error as exc:
            log.warning("daily totals: could not count sessions: %s", exc)

    def _member_nodes(self) -> list[str]:
        """Whose allowlists make a Member: the hubs', or with no hubs every node's; never a partner's."""
        # Fork feature (partner hub model, ADR 0004): a partner's allowlist makes no Members.
        partners = self._partners()
        return [node for node in self.network.hubs or self.settings.monitored_ids() if node not in partners]

    async def refresh_members(self) -> None:
        """Reread the allowlists; a node that can't be read keeps its last list."""
        if self.sessions is None:
            return
        for node in self._member_nodes():
            if self.settings.demo:
                listed = {*demo.demo_network.ALLOWLIST.get(node, ()), *self._demo_access.get(("allowlist", node), {})}
                self._allowlists[node] = {entry.upper() for entry in listed}
                continue
            try:
                raw = await self.run_command(access.show_command("allow", node), node)
            except (AmiError, ValueError) as exc:
                log.warning("connection history: could not read allowlist/%s: %s", node, exc)
                continue
            if raw.startswith("Error:"):
                log.warning("connection history: could not read allowlist/%s: %s", node, raw[7:])
                continue
            self._allowlists[node] = parse_allowlist(raw, node)
        # Fork feature (link classes): one rule, so the same Members in sessions, on hub rows and in Last heard.
        self.class_rule.set_members(set().union(*(self._allowlists.get(node, set()) for node in self._member_nodes())))

    def _flush_sessions(self) -> None:
        if self.sessions is None:
            return
        try:
            self.sessions.flush()
        except sqlite3.Error as exc:
            log.warning("connection history: could not save open sessions: %s", exc)

    def reload_sessions(self) -> None:
        """Pick up the open sessions from the store again, after a settings restore replaced it."""
        if self.sessions is not None:
            self.sessions.reload()

    async def _sessions_loop(self) -> None:
        read_at = time.monotonic()
        flushed_at = pruned_at = 0.0
        while not self.stop.is_set():
            now = time.monotonic()
            try:
                if now - read_at >= ALLOWLIST_REFRESH:
                    read_at = now
                    await self.refresh_members()
                if now - flushed_at >= SESSIONS_FLUSH:
                    flushed_at = now
                    self._flush_sessions()
                if now - pruned_at >= 3600:
                    pruned_at = now
                    removed = self.session_store.prune()
                    if removed:
                        log.info("connection history: removed %d sessions older than %d days", removed, self.session_store.keep_days)
            except Exception:
                log.exception("connection history: upkeep failed; retrying")
            await asyncio.sleep(5)

    def _prune(self) -> None:
        now = time.time()
        if not self._recording() or now - self._pruned_at < 3600:
            return
        self._pruned_at = now
        try:
            # Fork feature (run summaries): nothing a scheduled link's run is still to be counted from goes.
            needed = None if self.run_summaries is None else self.run_summaries.needed_since()
            removed = self.history.prune(now if needed is None else min(now, needed + self.history.keep_days * 86400))
        except sqlite3.Error as exc:
            log.warning("last heard: could not remove old entries: %s", exc)
            return
        if removed:
            log.info("last heard: removed %d entries older than %d days", removed, self.history.keep_days)

    def heard(self, nodes: list[str], limit: int, kerchunks: bool = True, origin: bool = False) -> dict:
        """Last heard for these nodes: one row per transmission heard on any of them (ADR 0001).

        Fork feature (last heard by origin): transmissions, not one row per node.
        Fork feature (Last heard filter, arakasi1/sm-elite#267): with ``origin``, only those that started on one of
        them (its own receiver, or a link from a node not watched), not those it heard from another of ours.
        """
        if not self._recording():
            return {"enabled": False, "items": [], "live": []}
        now = time.time()
        limit = max(1, min(limit, 500))
        # One transmission is a row on each node that heard it, and hidden kerchunks
        # use up rows too, so read more until the limit is met, the log runs out, or the budget is spent.
        most = HEARD_ROW_BUDGET // 2
        wanted = min(limit * max(1, len(self.settings.display_order())), most)
        for _ in range(HEARD_PASSES):
            own = self.history.recent(nodes, wanted)
            merged = self._heard_from(own, nodes, kerchunks, now, HEARD_ROW_BUDGET - len(own), origin)
            done = [item for item in merged if not item["live"]]
            if len(done) >= limit or len(own) < wanted or wanted >= most:
                break
            wanted = min(wanted * 4, most)
        return {"enabled": True, "items": done[:limit], "live": [item for item in merged if item["live"]]}

    def _heard_from(self, own: list[dict], nodes: list[str], kerchunks: bool, now: float, room: int,
                    origin: bool = False) -> list[dict]:
        """The transmissions heard on ``nodes`` among these stored rows of theirs, live ones included.

        ``room`` is how many more stored rows may be read for the context around them.
        """
        watched = self.settings.display_order()
        rows = {row["id"]: row for row in own}
        if own and (self.network.active or any(row["source"] in watched for row in own)):
            # The origins and echoes around these rows on every node, back to the oldest row here,
            # so an echo near the cut-off still finds its origin.
            since = min(row["started"] for row in own) - HEARD_CONTEXT
            context = self.history.since(watched, since, limit=max(1, room))
            rows.update((row["id"], row) for row in context)
            if len(context) >= room:
                # The budget cut the context short: rows older than it would lose their origins.
                floor = min(row["started"] for row in context)
                rows = {key: row for key, row in rows.items() if row["started"] >= floor}
        merged = self._transmissions([*rows.values(), *self._live_rows(now)], now)
        wanted = set(nodes)
        merged = [item for item in merged if wanted.intersection(item["heard_on"])]
        if origin:  # Fork feature (Last heard filter)
            ours = set(watched)
            merged = [item for item in merged if str(item["node"]) in wanted and not is_echo(item, ours)]
        if not kerchunks:
            merged = [item for item in merged if not item["kerchunk"]]
        return merged

    async def _poll_node(self, node_id: str) -> dict:
        if self.settings.demo:
            # Fork feature (manager verbs): the demo's links, as link commands left them.
            snapshot = demo.snapshot(node_id, self.clock(), links=self.demo_links)
            snapshot["tx"] = tx_state(snapshot)
            snapshot["status"] = node_status(snapshot["vars"])
            return snapshot
        cfg = self.settings.node_by_id(node_id)
        desc = self.describe(node_id)
        if cfg is None:
            return _offline(node_id, desc, "node is not configured")
        self._ticks[node_id] = self._ticks.get(node_id, 0) + 1
        tick = self._ticks[node_id]

        async def read(client):
            xstat = await client.rpt_status(node_id, "XStat")
            saw = await client.rpt_status(node_id, "SawStat")
            uptime = self._uptime.get(node_id)
            if tick % 10 == 1:
                uptime = _parse_uptime(await client.command("core show uptime seconds"))
                self._uptime[node_id] = uptime
            return xstat, saw, uptime

        try:
            xstat, saw, uptime = await self.pool.call(cfg.ami(), read)
        except AmiError as exc:
            # The failed connect was already logged; skip the repeats while waiting to retry.
            (log.debug if isinstance(exc, AmiDown) else log.warning)("AMI poll failed for %s: %s", node_id, exc)
            return _offline(node_id, desc, "Asterisk manager is not answering")
        if "response: error" in xstat.lower() and "conn:" not in xstat.lower():
            return _offline(node_id, desc, "node did not return status")
        await self._remember_echolink(cfg, xstat)
        snapshot = build_snapshot(
            node_id,
            xstat,
            saw,
            desc=self.describe(node_id),
            database={**self.directory.rows},
            overrides=self.settings.overrides,
            echolink={key: value for key, (value, _stamp) in self._echolink.items()},
            uptime=uptime,
        )
        snapshot["tx"] = tx_state(snapshot)
        return snapshot

    async def _remember_echolink(self, cfg, xstat: str) -> None:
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
                raw = await self.pool.call(cfg.ami(), lookup)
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

    async def _poll_voter(self, node_id: str) -> dict:
        if self.settings.demo:
            return demo.voter(node_id)
        cfg = self.settings.node_by_id(node_id) or next(
            (item for item in self.settings.nodes if node_id in item.voters),
            None,
        )
        if cfg is None:
            return {"node": node_id, "voted": None, "clients": [], "error": "voter is not configured"}

        async def read(client):
            return await client.request(["ACTION: VoterStatus", f"NODE: {node_id}"])

        try:
            raw = await self.pool.call(cfg.ami(), read)
        except AmiError:
            return {"node": node_id, "voted": None, "clients": [], "error": "voter status unavailable"}
        payload = parse_voter(raw)
        payload["node"] = node_id
        return payload

    async def _stats_loop(self) -> None:
        while not self.stop.is_set():
            if not self.settings.stats_enabled:
                await asyncio.sleep(2)
                continue
            # Fork fix (favorites on demand): ask about favorites only while some page shows them.
            if not self.hub.favorites:
                await self.hub.favorites.wait()
                # A figure from before the pause, blended with its first sample, would still read busy.
                self.stats.memory.clear()
                continue
            nodes = self.stats.stale_first(self._favorite_nodes())
            if not nodes:
                await asyncio.sleep(2)
                continue
            node = nodes[0]
            try:
                # Demo fetches never await, so the limiter is also what yields to the loop.
                await self.stats_limit.wait()
                if not self.hub.favorites:  # Fork fix (favorites on demand): the last page hid them while we waited
                    continue
                activity = await self._fetch_stats(node)
                await self.hub.publish_stats(activity.as_dict())
            except Exception:
                log.exception("stats: update for %s failed; retrying in %.0f seconds", node, LOOP_RETRY)
                await asyncio.sleep(LOOP_RETRY)

    def _favorite_nodes(self) -> list[str]:
        try:
            items = load_file(self.settings.favorites_dir, self.favorite_file)
        except (OSError, ValueError, FileNotFoundError):
            return []
        found = []
        for item in items:
            if not item.node or not item.node.isdigit():
                continue
            number = int(item.node)
            if self.settings.demo or 2000 <= number < 2_000_000:
                found.append(item.node)
        return found

    def _retry_after(self, response: aiohttp.ClientResponse) -> float:
        raw = (response.headers.get("Retry-After") or "").strip()
        seconds = 15.0
        parsed = not raw  # a missing header is the normal default, not worth echoing
        if raw.isascii() and raw.isdigit():
            seconds, parsed = float(raw), True
        elif raw:
            try:
                when = parsedate_to_datetime(raw)
            except (TypeError, ValueError):
                when = None
            if when is not None and when.tzinfo is not None:
                seconds, parsed = (when - datetime.now(timezone.utc)).total_seconds(), True
        clamped = min(max(seconds, 0.0), RETRY_AFTER_MAX)
        if parsed and clamped == seconds:
            log.warning("stats: rate limited, backing off %.0f seconds", clamped)
        else:
            log.warning("stats: rate limited, backing off %.0f seconds (Retry-After %.80r)", clamped, raw)
        return clamped

    async def _fetch_stats(self, node: str):
        now = time.time()
        if self.settings.demo:
            return self.stats.remember(demo.stats_for(node, now))
        if self.http is None:
            return self.stats.observe(Sample(node=node, error="stats client is not ready", at=now), now)
        url = STATS_NODE_URL.format(node=node)
        try:
            async with self.http.get(url) as response:
                if response.status == 429:
                    await self.stats_limit.backoff(self._retry_after(response))
                    return self.stats.observe(Sample(node=node, error="stats rate limit", at=now), now)
                if response.status != 200:
                    return self.stats.observe(Sample(node=node, error=f"stats HTTP {response.status}", at=now), now)
                payload = await response.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError):
            return self.stats.observe(Sample(node=node, error="stats unavailable", at=now), now)
        try:
            sample = parse_stats_payload(node, payload, now)
        except (AttributeError, TypeError, ValueError):
            sample = Sample(node=node, error="stats unparseable", at=now)
        return self.stats.observe(sample, now)

    async def _directory_loop(self) -> None:
        while not self.stop.is_set():
            if not self.settings.demo and self.directory.needs_refresh() and self.http is not None:
                try:
                    await self.directory.refresh(self.http)
                except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as exc:
                    log.warning("node directory refresh failed: %s", exc)
                except Exception:
                    log.exception("node directory refresh failed")
            try:
                await self.refresh_tones()  # Fork feature (directory tones): a no-op until the copy is a day old
            except Exception:
                log.exception("directory tones refresh failed")
            await asyncio.sleep(30)

    async def _schedule_loop(self) -> None:
        last = time.time()
        while not self.stop.is_set():
            await asyncio.sleep(10)
            try:
                now = time.time()
                if now < last - 3600:
                    log.warning("schedule: the clock went back %.0f seconds; carrying on from now", last - now)
                    last = now
                minutes = due_minutes(last, now)
                # Advance last after each successful minute so a later failure
                # does not replay earlier minutes. After the final minute in a
                # batch, jump to ``now`` so the current wall-clock minute is not
                # reconsidered on the next tick (due_minutes starts after last).
                # Minutes older than CATCH_UP_MINUTES are dropped by design.
                done = max(last, now)
                if self.schedule is None or not minutes:
                    last = done
                    continue
                for index, moment in enumerate(minutes):
                    await self.run_due(moment)
                    last = done if index + 1 == len(minutes) else moment.timestamp()
            except Exception:
                log.exception("schedule: cycle failed; retrying")

    async def _scheduled_links_loop(self) -> None:
        """Fork feature (scheduled links): apart from the schedule's loop, which waits for each action it runs."""
        while not self.stop.is_set():
            await asyncio.sleep(10)
            self.tick_scheduled_links()

    def tick_scheduled_links(self) -> None:
        """Fork feature (scheduled links): let the runner do what is due, without waiting for it."""
        if self.link_runner is None:
            return
        self._summarize_runs()
        # Fork feature (next scheduled link): apart from the runner's tick, so neither waits for or fails with the other.
        # Fork feature (scheduled link countdown): something else that was scheduled, changed or removed can move a latest end.
        for work in (self.link_runner.tick(self.clock()), self.publish_next_links(), self.publish_link_ends()):
            self._start_link_work(work)

    def _start_link_work(self, work: Coroutine[Any, Any, None]) -> None:
        """Fork feature (scheduled link countdown, arakasi1/sm-elite#172): ``work`` in a task of its own, which nobody waits for."""
        tick = asyncio.create_task(work, name="scheduled links")
        self._link_ticks.add(tick)
        tick.add_done_callback(self._link_tick_done)

    def _link_tick_done(self, tick: asyncio.Task) -> None:
        self._link_ticks.discard(tick)
        if not tick.cancelled() and tick.exception() is not None:
            log.error("scheduled links: tick failed; retrying", exc_info=tick.exception())

    def _end_waited(self) -> None:
        """Fork feature (scheduled link countdown): an end began to wait, waits for something else or goes ahead."""
        self._start_link_work(self.publish_link_ends())
        self._start_link_work(self.publish_hub_schedule())  # Fork feature (hub schedule, arakasi1/sm-elite#268)

    async def _runs_changed(self) -> None:
        """Fork feature (scheduled links): a run started, moved on or ended."""
        self._summarize_runs()
        await self.publish_link_names()
        await self.publish_hub_schedule()  # Fork feature (hub schedule, arakasi1/sm-elite#268)

    # Fork feature (run summaries): a summary that can't be written must never hold up the links themselves.

    def _summarize_runs(self) -> None:
        if self.run_summaries is not None:
            try:
                self.run_summaries.tick(self.clock())
            except Exception:
                log.exception("scheduled links: could not summarize the runs; retrying")

    def _run_dropped(self, run: Run) -> None:
        if self.run_summaries is not None:
            try:
                self.run_summaries.dropped(run, self.clock())
            except Exception:
                log.exception("scheduled links: could not note the end of %s for its summary", run.name)

    async def publish_link_names(self) -> None:
        """Fork feature (scheduled links): tell pages which links a scheduled link made, where limited_view allows it."""
        if self.link_runner is not None:
            await self.hub.publish_link_names(self.link_runner.link_names())
            await self.publish_link_ends()  # Fork feature (scheduled link countdown)

    async def publish_link_ends(self) -> None:
        """Fork feature (scheduled link countdown, arakasi1/sm-elite#172): tell the same pages when those links end."""
        if self.link_runner is None:
            return
        try:
            ends = link_ends(self.link_runner, self.clock())
        except Exception:  # never a reason to hold up the links themselves
            log.exception("scheduled links: could not tell when they end; retrying")
            return
        await self.hub.publish_link_ends(ends)

    async def publish_bridge_tunes(self) -> None:
        """Fork feature (bridges, #228): tell pages each bridge's mode and talkgroup when they changed."""
        await bridge_tunes.publish(self)

    async def publish_next_links(self) -> None:
        """Fork feature (next scheduled link): tell pages each hub's, as limited_view cuts it: after a change, and each
        tick, since the next one changes as a start passes."""
        if self.scheduled_links is None or not self.settings.has_roles():
            return
        found = next_on_hubs(self.scheduled_links.links(), self.verbs.hubs, self.clock())
        await self.hub.publish_next_links(limited_view.public_next_links(found))
        await self.publish_hub_schedule()  # Fork feature (hub schedule, arakasi1/sm-elite#268): at the same moments

    async def publish_hub_schedule(self) -> None:
        """Fork feature (hub schedule, arakasi1/sm-elite#268): tell pages each hub's schedule line, as limited_view cuts
        it, on a site with the map on: after a change to what is set up, as a run starts, moves on or ends, and each tick,
        which tells them as the day turns and a start comes within the week (arakasi1/sm-elite#269)."""
        if self.scheduled_links is None or not self.settings.has_roles() or not netmap.is_on(self.settings):
            return
        try:
            now = self.clock()
            hubs = self.verbs.hubs
            runs = self.scheduled_links.runs()
            links = self.scheduled_links.links()
            schedule = limited_view.public_hub_schedule(on_now(runs, hubs), up_next(links, runs, hubs, now), now)
            # Fork feature (a repeater's own line, arakasi1/sm-elite#284): by the node each link moves.
            nodes = limited_view.public_node_schedule(on_now(runs, hubs, moving=True),
                                                      up_next(links, runs, hubs, now, moving=True), hubs)
        except Exception:  # never a reason to hold up the links themselves
            # Each tick tries again: once in the log until it works, not a stack trace every 10 seconds.
            if not self._hub_schedule_failing:
                log.exception("scheduled links: could not tell the hubs' schedule; retrying")
            self._hub_schedule_failing = True
            return
        self._hub_schedule_failing = False
        await self.hub.publish_hub_schedule(schedule, nodes)

    async def run_due(self, moment: datetime) -> None:
        """Run every job set for this minute; a one-time job turns itself off."""
        # Materialize first so a mid-scan store error cannot leave some jobs done
        # and still retry the whole minute.
        jobs = list(self.schedule.jobs())
        for job in jobs:
            if not job.runs_at(moment):
                continue
            try:
                if self.link_runner is not None:  # Fork feature (scheduled links): one that ends now goes first.
                    await self.link_runner.make_way(job, self.clock())
                if self._plays_when_clear(job):  # Fork feature (scheduled verbs): the other actions don't wait for it.
                    self.start_play(job)
                else:
                    await self.run_scheduled(job)
            except Exception:
                log.exception("schedule: job %s failed", job.id)
                await self._flag_job(job, "failed: unexpected error, see the service's log")  # Fork feature (failure flags)
            finally:
                if job.date and moment.strftime("%H:%M") == job.times[-1]:  # Fork feature (scheduled messages): the last of its times
                    try:
                        self.schedule.set_enabled(job.id, False)
                    except Exception:
                        log.exception("schedule: could not disable one-time job %s", job.id)

    def _plays_when_clear(self, job: Job) -> bool:
        """Fork feature (scheduled verbs): with node roles, a scheduled play waits until its node is unkeyed."""
        return job.action == "play" and self.settings.has_roles()

    def start_play(self, job: Job, *, by: str = "", peer: str = "schedule") -> asyncio.Task[str]:
        """Fork feature (scheduled verbs): run a play that waits in the background; the task holds its result.

        A play still waiting from an earlier start isn't started again.
        """
        async def run() -> str:
            try:
                return await self.run_scheduled(job, by=by, peer=peer)
            except Exception:
                log.exception("schedule: job %s failed", job.id)
                result = "failed: unexpected error, see the service's log"
                await self._flag_job(job, result)
                return result

        task = self._plays.get(job.id)
        if task is None:
            task = self._plays[job.id] = asyncio.create_task(run(), name=f"play-{job.id}")
            task.add_done_callback(lambda _task: self._plays.pop(job.id, None))
        return task

    async def run_now(self, job: Job, *, by: str, peer: str) -> str:
        """Fork feature (scheduled verbs): ``run_scheduled`` for Run now, which doesn't wait out a busy node."""
        if not self._plays_when_clear(job):
            return await self.run_scheduled(job, by=by, peer=peer)
        task = self.start_play(job, by=by, peer=peer)
        done, _ = await asyncio.wait({task}, timeout=RUN_NOW_WAIT)
        if done:
            return task.result()
        return f"waiting for {self.verbs.name(job.node)} to be unkeyed; Last run will say how it went"

    async def run_scheduled(self, job: Job, *, by: str = "", peer: str = "schedule") -> str:
        """Run one job as its owner, store the result, and log it."""
        stopped, expected = None, False
        try:
            result = await self._run_job(job, by)
        except WouldHear as exc:  # Fork feature (outside links): nothing has to be put right, so it isn't flagged.
            result, expected = f"skipped: {exc}", True
        except ChangedByHand as exc:  # Fork feature (scheduled messages): the same.
            result, expected = str(exc), True
        except asyncio.CancelledError as exc:
            # Fork feature (scheduled verbs): a play may have waited for minutes, so say it never played.
            if not self.settings.has_roles():
                raise
            result, stopped = "failed: the dashboard was stopped while this ran", exc
        self.schedule.finished(job.id, time.time(), result)
        what = job.target or job.sound or job.template
        log.info("schedule: job %s (%s %s on %s) %s", job.id, job.action, what, job.node, result)
        self.record(
            by or job.owner,
            f"scheduled {ACTIONS.get(job.action, job.action).lower()}",
            node=job.node,
            target=what,
            detail=" · ".join(filter(None, [job.note, result])),
            peer=peer,
            # Fork feature (action log): a skipped job is refused, one Asterisk rejected failed.
            result=REFUSED if result.startswith("skipped") else FAILED if result.startswith("failed") else DONE,
        )
        if result.startswith(("skipped", "failed")) and not expected:
            await self._flag_job(job, result)  # Fork feature (failure flags)
        if stopped is not None:
            raise stopped
        return result

    async def _flag_job(self, job: Job, result: str) -> None:
        """Fork feature (failure flags): flag the node of a job that failed or was skipped."""
        # Fork feature (scheduled messages): operators keep these, so they get their flags.
        kind = MESSAGE if is_message_schedule(self.settings, job) else ACTION
        what = " ".join(filter(None, [ACTIONS.get(job.action, job.action), job.target or job.sound or job.template]))
        await self.flag_failure(job.node, f"{what}: {result}", kind=kind)

    async def flag_failure(self, node: str, reason: str, when: float | None = None, kind: str = ACTION) -> None:
        """Fork feature (failure flags): something scheduled on ``node`` failed or was skipped, with the reason to show.

        ``kind`` is what: an action of the Schedule dialog, a scheduled message or a scheduled link. Any scheduler may call it. Only sites with node roles have a card or tile to flag.
        """
        if self.schedule is None or not self.settings.has_roles():
            return
        try:
            self.schedule.flags.add(node, reason, time.time() if when is None else when, kind)
            await self.hub.publish_flags()
        except sqlite3.Error as exc:
            log.warning("schedule: could not flag %s: %s", node, exc)

    def owner_barred(self, name: str, nodes: Iterable[str]) -> str:
        """Fork feature (scheduled links): why what ``name`` scheduled may not act on our ``nodes`` now; "" when it may."""
        owner = self.auth.get_user(name)
        if owner is None:
            return f"the account {name} was removed"
        nodes, ours = list(nodes), self.settings.monitored_ids()
        barred = next((node for node in nodes if node not in ours), "") or refused(owner, nodes)
        return f"{name} may not control {barred}" if barred else ""

    def _barred(self, job: Job) -> str:
        """Why the job's owner may not run it now; "" when they may."""
        if barred := self.owner_barred(job.owner, [job.node]):
            return f"skipped: {barred}"
        owner = self.auth.get_user(job.owner)
        if is_message_schedule(self.settings, job):  # Fork feature (scheduled messages): the rule they are added by.
            return "" if may_schedule(self.settings, owner, job.node) else f"skipped: {job.owner} may not control {job.node}"
        # Fork feature (Advanced drawer): rechecked when it runs, for jobs saved before roles were set. Not
        # refuses_schedule: an operator's other actions keep running.
        if refuses_advanced(self.settings, owner, job.action):
            return f"skipped: only admins may schedule {ACTIONS.get(job.action, job.action).lower()} on a hub network"
        return ""

    def _changed_waiting(self, job: Job, before: Job | None) -> str:
        """Fork feature (scheduled verbs): why a play that waited must not go out now; "" when it still may.

        ``before`` is the job as stored when the wait began.
        """
        now = self.schedule.get(job.id)
        if now is None:
            return "skipped: it was removed while it waited to play"
        if any(getattr(now, key) != getattr(job, key) for key in ("node", "action", "sound", "scope", "owner", "words")):
            return "skipped: it was edited while it waited to play"
        # A one-time job due meanwhile (Run now pressed just before) turned itself off: nobody paused it.
        over = now.date and now.next_run(time.time()) is None
        if before is not None and before.enabled and not now.enabled and not over:
            return "skipped: it was paused while it waited to play"
        return ""

    def _barred_waiting(self, job: Job, before: Job | None) -> str:
        """Fork feature (scheduled messages): why the job's owner may not play it any more; raises ChangedByHand when
        ``_changed_waiting`` has a reason."""
        if changed := self._changed_waiting(job, before):
            raise ChangedByHand(changed)
        return self._barred(self.schedule.get(job.id))

    async def _run_job(self, job: Job, by: str = "") -> str:
        if barred := self._barred(job):
            return barred
        if job.action in VERB_ACTIONS:  # Fork feature (scheduled verbs): checked for whoever pressed Run now too.
            users = [user for name in (job.owner, by) if name and (user := self.auth.get_user(name))]
            # Run now doesn't wait for another change to its nodes: whoever pressed it can press it again.
            return await schedule_verbs.run_verb(self.verbs, job, users, **({"wait": 0.0} if by else {}))
        try:
            if job.action == "play":
                if self._plays_when_clear(job):  # Fork feature (scheduled verbs): minutes may pass, so check again.
                    before = self.schedule.get(job.id)
                    # Fork feature (message wording): spoken now, so it is ready once the node is clear, and asked for
                    # again then, as the message may have been edited meanwhile.
                    await self.saved_sound(job.sound, job.node, words=job.words)
                    await self.wait_until_clear(job.node)
                    if changed := self._barred_waiting(job, before):
                        return changed
                path, _ = await self.saved_sound(job.sound, job.node, words=job.words)  # Fork feature (message wording)
                await self.play_sound(job.node, path, job.scope, job.owner)
                return f"played {job.sound}"
            if job.action == "command":
                if job.template not in {item.command for item in self.settings.commands}:
                    return "skipped: that command is no longer in commands.ini"
                built = action_command("custom", job.node, job.target or None, template=job.template)
            else:
                built = action_command(job.action, job.node, job.target or None, permanent=job.permanent)
            check_command(built)
            if job.action != "command" and self.settings.has_roles():  # Fork feature (scheduled verbs): read back.
                return await schedule_verbs.run_link(self.verbs, job, built)
            output = await self.run_command(built, job.node)
        except StayedBusy as exc:  # Fork feature (scheduled messages): one that isn't to play any more didn't fail.
            return self._barred_waiting(job, before) or f"failed: {exc}"
        except (AmiError, ValueError) as exc:
            return f"failed: {exc}"
        first = output.strip().splitlines()[0] if output.strip() else "OK"
        return "failed: " + first[7:] if first.startswith("Error: ") else f"ran {built} ({first})"

    async def access_lists(self, local: str, strict: bool = False) -> dict:
        """The node's allow and deny lists.

        Fork feature (Who can connect on several hubs): ``strict`` raises AmiRejected when Asterisk refuses to show
        one, where it otherwise reads as empty.
        """
        if self.settings.demo:
            lists = {
                name: [{"node": node, "comment": comment} for node, comment in sorted(self._demo_access.get((name, local), {}).items())]
                for name in access.LISTS
            }
        else:
            raw = []
            for name in access.LISTS:
                raw.append(await self.run_command(access.show_command(name, local), local))
                if strict and raw[-1].startswith("Error:"):
                    raise AmiRejected(raw[-1][6:].strip())
            lists = access.parse_lists("\n".join(raw), local)
        for rows in lists.values():
            for row in rows:
                # Fork fix (callsigns in the lists): a callsign is its own name.
                row["desc"] = self.describe(row["node"]) if NODE_RE.fullmatch(row["node"]) else ""
        return lists

    async def access_change(self, local: str, which: str, remote: str, comment: str, add: bool) -> None:
        command = access.put_command(which, local, remote, comment) if add else access.del_command(which, local, remote)
        if self.settings.demo:
            # Fork feature (hub demo network): a read-only login refuses list changes.
            if demo.refuses(local):
                raise AmiError(demo.command_result(command, local))
            name = access._list(which)
            bucket = self._demo_access.setdefault((name, local), {})
            if add:
                bucket[remote] = comment or "added from SM-Elite"
            else:
                bucket.pop(remote, None)
            return
        result = await self.run_command(command, local)
        lowered = result.lower()
        if lowered.startswith("error") or "fail" in lowered:
            raise AmiRejected(result)  # Fork feature (Who can connect on several hubs): told from no answer

    async def on_own_asterisk(self, node: str) -> bool:
        """Fork feature (scheduled link alerts): whether the node runs on the Asterisk on this machine, which can play its files."""
        if self.settings.demo:
            return self.demo_links.can_play(node)
        cfg = self.settings.node_by_id(node)
        return cfg is not None and await on_this_machine(cfg.host)

    async def _ask_gate(self, command: str, local: str, seconds: float) -> str:
        """Fork feature (alerts through a gate): the raw answer to one of the gate's own commands; see GateSpeaker."""
        if self.settings.demo:
            return self.demo_links.ask_gate(command, local, self.clock())
        cfg = self.settings.node_by_id(local)
        if cfg is None:
            raise AmiError("node is not configured")

        async def send(client):
            return await client.command(command, seconds)

        return await (self.pool.call(cfg.ami(), send) if seconds <= QUICK else apart(cfg.ami(), send, seconds))

    def _gate_login(self, local: str) -> tuple:
        """Fork feature (alerts through a gate): nodes with the same login have the same gate. The demo's have their own."""
        cfg = self.settings.node_by_id(local)
        return AmiPool.key(cfg.ami()) if cfg is not None and not self.settings.demo else ("node", local)

    def node_busy(self, local: str) -> bool:
        return _keyed(self.hub.snapshots.get(local) or {})

    async def wait_until_clear(self, local: str, wait: float | None = None, *timing: Callable[..., Any]) -> None:
        """Fork feature (scheduled verbs): return once the node has been unkeyed for a moment.

        It reads the node itself, since nothing polls it while no page is open, so
        ``node_busy`` can't be trusted then. Raises StayedBusy after ``wait``
        seconds (POLITE_WAIT). ``timing`` is the clock and the sleep to go by.
        """
        amount = "5 minutes" if wait is None else f"{round(wait)} seconds" if wait < 120 else f"{round(wait / 60)} minutes"
        silent = False

        async def busy() -> bool:
            nonlocal silent
            snapshot = await self._poll_node(local)
            silent = not snapshot.get("online")
            return silent or _keyed(snapshot)

        if not await self._clears(busy, wait, *timing):
            name = self.verbs.name(local)
            raise StayedBusy(f"{name} isn't answering, so it can't be told whether it is busy" if silent
                             else f"{name} stayed busy for {amount}")

    async def refuse_outside(self, local: str, scope: str, confirmed: Collection[str] = ()) -> None:
        """Fork feature (outside links): raise WouldHear when a sound played there would reach an outside node that one
        of our nodes dialed and that isn't ``confirmed``. A sound on the node's own radio reaches nobody else, and a site
        without node roles has no outside nodes."""
        if self.settings.has_roles() and scope == "links":
            await refuse_outside(self.verbs, local, confirmed)

    async def saved_sound(
        self, name: str, node: str, before: Callable[[], Awaitable[None]] | None = None, words: object = None, once: bool = False,
    ) -> tuple[str, float | None]:
        """Fork feature (message wording): what Asterisk plays on ``node`` for the saved sound ``name``: its path, and its
        length when that isn't the one in the library. Every play of a saved sound gets it here.

        A message that says the node's club name or callsign is spoken for that node, once, and so is one whose file isn't
        the audio of its wording; SoundError says why it can't be. ``before`` is awaited ahead of making that speech, which takes a while.

        ``words`` are what someone filled in for the message's blanks, and SoundError names one left empty. With ``once``
        they are for this play alone, so speech made of them isn't kept.
        """
        speech = self.messages.on(node, name, words) if self.messages is not None else None
        if speech is None:
            return self.sounds.resolve(name), None
        if before is not None and not self.messages.speeches.kept(speech):
            await before()
        return await self.messages.speeches.play_file(speech, keep=not (once and self.messages.asks(name)))

    def check_message(self, job: Job) -> None:
        """Fork feature (message wording): raise SoundError when the message ``job`` plays can't be said on its node: a
        setting is missing there, a blank isn't filled in, or speech that has to be made can't be. Asked whenever one is added or resumed."""
        if job.action == "play" and self.messages is not None:
            self.messages.on(job.node, job.sound, job.words)

    async def play_sound(
        self, local: str, path: str, scope: str, actor: str, polite: bool = False, label: str = "",
        confirmed: Collection[str] = (),
    ) -> bool:
        """Play now and return True, or with ``polite`` on a busy node, wait in the background and return False.

        Fork feature (outside links): raises WouldHear when an outside node not ``confirmed`` would hear it.
        """
        verb = SCOPES.get(scope)
        if verb is None:
            raise ValueError("pick where to play it")
        await self.refuse_outside(local, scope, confirmed)
        if polite and self.node_busy(local):
            if local in self._polite:
                raise ValueError(f"an announcement is already waiting for {local} to clear")
            task = asyncio.create_task(
                self._play_when_clear(local, path, scope, actor, label or path, confirmed), name=f"polite-{local}",
            )
            self._polite[local] = task
            task.add_done_callback(lambda _task: self._polite.pop(local, None))
            return False
        await self._play(local, path, scope, actor)
        return True

    async def _play(self, local: str, path: str, scope: str, actor: str) -> None:
        log.info("sound: %s played %s on %s (%s)", actor, path, local, scope)
        result = await self.run_command(check_command(f"rpt {SCOPES[scope]} {local} {path}"), local)
        if result.lower().startswith("error"):
            raise AmiError(result)

    async def _clears(self, busy: Callable[[], Awaitable[bool]], wait: float | None = None,
                      clock: Callable[[], float] = time.monotonic,
                      sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> bool:
        """Fork feature (scheduled verbs): wait for ``busy`` to stay False for POLITE_CLEAR; False when it doesn't within
        ``wait`` seconds (POLITE_WAIT)."""
        deadline = clock() + (POLITE_WAIT if wait is None else wait)
        clear_since = None
        while clock() < deadline:
            await sleep(POLITE_POLL)
            if await busy():
                clear_since = None
            elif clear_since is None:
                clear_since = clock()
            elif clock() - clear_since >= POLITE_CLEAR:
                return True
        return False

    async def _play_when_clear(self, local: str, path: str, scope: str, actor: str, name: str,
                               confirmed: Collection[str] = ()) -> None:
        async def busy() -> bool:
            return self.node_busy(local)

        if not await self._clears(busy):  # Fork feature (scheduled verbs): the loop is shared.
            log.warning("sound: %s on %s not played, the node stayed busy", name, local)
            self.record(actor, "sound not played", node=local, target=name, detail="the node stayed busy for 5 minutes")
            return
        try:
            await self.refuse_outside(local, scope, confirmed)
            await self._play(local, path, scope, actor)
        except WouldHear as exc:  # Fork feature (outside links): nobody is there to ask any more.
            log.info("sound: %s on %s not played: %s", name, local, exc)
            self.record(actor, "sound not played", node=local, target=name, detail=str(exc), result=REFUSED)
        except (AmiError, OSError, ValueError) as exc:
            log.warning("sound: %s on %s failed after waiting: %s", name, local, exc)
            self.record(actor, "sound not played", node=local, target=name, detail=str(exc))

    async def asterisk_action(self, action: str, local: str, actor: str) -> str:
        command, done = ASTERISK_ACTIONS[action]
        log.warning("admin: %s ran %r via node %s", actor, command, local)
        try:
            result = await self.run_command(command, local)
        except AmiNotSent:
            # No connection, so nothing restarted; say so instead of reporting success.
            raise
        except AmiError:
            # A restart drops the manager connection as it takes effect.
            if action != "asterisk_restart":
                raise
            return done
        if result.lower().startswith("error"):
            raise AmiError(result)
        return done

    async def run_command(self, command: str, local: str) -> str:
        """Fork feature (scheduled links): ``_run_command``, and the runner told of each link someone makes.

        Fork feature (bridges, #229): every command the dashboard sends comes here, so a link one of our hubs dials drops
        the bridge it would take out of its hub first, and a refused one brings it back (``BridgeWatch.dialing``).
        """
        made = LINKS_TO.fullmatch(" ".join(command.split()))
        watch = self.bridge_watch if made else None
        if watch is not None:
            await watch.dialing([made.groups()])
        try:
            reply = await self._run_command(command, local)
        except Exception:
            if watch is not None:
                await watch.not_dialed([made.groups()])
            raise
        if watch is not None and reply.startswith("Error: "):
            await watch.not_dialed([made.groups()])
        if made and self.link_runner is not None and not reply.startswith("Error: "):
            self.link_runner.linked_by_hand(*made.groups())
        return reply

    async def _run_command(self, command: str, local: str) -> str:
        if self.settings.demo:
            # Fork feature (manager verbs): link commands change the demo's links.
            return demo.command_result(command, local, self.demo_links, self.clock())
        cfg = self.settings.node_by_id(local)
        if cfg is None:
            raise AmiError("node is not configured")

        async def send(client):
            return await client.command(command)

        raw = await self.pool.call(cfg.ami(), send)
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
            # Fork fix (arakasi1/sm-elite#54): a refusal with no output gives its reason in Message:.
            return "Error: " + (text or "\n".join(filter(None, messages)) or "command was rejected")
        return text or "OK"
