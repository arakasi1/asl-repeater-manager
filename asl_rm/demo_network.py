"""A simulated linked network for the hub demo config (``config/hub-demo``).

A hub with two event hubs and a partner's own hub on its host, three
repeaters linked into the hub, and a partner repeater that sits in the partner
hub. The partner hub joins the club hub part of the time. Outside nodes and an
app client connect to the hub, an outside station to the partner hub, one
event hub has dialed out to an outside node (a Linked node), and the other has
a visitor now and then. In the running demo (``RUNNING_LINKS``), one repeater
leaves the hub for part of each visit cycle to sit on a Linked node it dialed
itself, and a DMR bridge on the hub's host is dialed into the hub. There the visitor finds another visitor already
on its event hub, and links a second node in seconds after it arrives, so the open hub drops it; it comes back the
next cycle (fork feature: open hubs, #246). The Linked nodes have made-up nodes behind them, in their dialers'
trees and linked-node counts. At each quarter hour the other event hub has a busy session
for four minutes: a net it dialed, with over thirty nodes and app users on it.
Traffic follows a one-minute script: RF key-ups that echo across every linked
node, outside talkers, IDs, and a kerchunk. Every snapshot is a function of
the clock, so all nodes agree about the same moment.

The repeaters' simulated AMI logins are read-only, so commands sent to them
are refused the way a real read-only login refuses them. Link commands the hub
accepts change a ``LiveLinks`` (one per Engine), so a Link to shows on the page.
Each node answers ``NodeStat`` with the TX time the script gives it (air time) and the state of its time-out timer.
Each repeater's session sends the key events its bursts make (exact key-ups),
including a short tap that app_rpt's kerchunk filter keeps off the air.
"""

from __future__ import annotations

import asyncio
import json
import math
import re
import time
from collections import deque
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass
from datetime import datetime, timezone, tzinfo
from functools import cache
from typing import Any

from .airtime import format_duration
from .demo_gate import DemoGate
from .parser import describe_node

HUB, EVENT_1, EVENT_2 = "1993", "1994", "1995"
RIDGE, MESA, CANYON, PARTNER = "1990", "1991", "1992", "1996"
PARTNER_HUB = "1997"
BRIDGE = "1988"  # Fork feature (bridges, #223): a DVSwitch node on the hub's host, carrying a talkgroup into the hub
NODES = frozenset({HUB, EVENT_1, EVENT_2, PARTNER_HUB, RIDGE, MESA, CANYON, PARTNER, BRIDGE})
READ_ONLY = frozenset({RIDGE, MESA, CANYON, PARTNER})

PARTNER_STATION = "1985"
OUTSIDE, MONITOR, APP, EVENT_GUEST, VISITOR = "1981", "1982", "N0APP", "1983", "1984"
STATEWIDE = "1986"
# Fork feature (open hubs, #246): in the running demo, a visitor already on Event 2 when VISITOR dials in, and the node
# VISITOR links in after it arrives, with two behind it, so it brings 3 that count.
GUEST, VISITORS_HUB = "1976", "1977"
# Fork feature (linked wording): made-up nodes behind each Linked node, which their dialers count as linked.
# Fork feature (open hubs, #244): as node numbers, so the trees are real lists. Each has private nodes (below 1950,
# where the hub demo's private range ends), one on the Linked node's own callsign in DIRECTORY, someone else's public
# node, and EchoLink. No node is behind two of them or linked straight to ours, so a count is still their sum.
BEHIND = {
    EVENT_GUEST: ("1950", "1953", "3000002", *map(str, range(1901, 1910))),
    STATEWIDE: ("1951", "1954", "1955", "3000003", "3000004", *map(str, range(1910, 1945))),
}

# Fork feature (network map): who is on Event 2 in the running demo's busy session (``crowd``), made up like
# the rest of the demo.
NET = "1987"
BEHIND[NET] = ("1952", "1956", "3000005", *map(str, range(1873, 1900)))
BEHIND[VISITORS_HUB] = ("1978", "1979")  # Fork feature (open hubs, #246)
NO_CALL = "1973"  # no directory entry, so no callsign either
CROWD_NODES = {
    "1960": "N0XGR", "1961": "N0XAL", "1962": "N0XPM", "1963": "N0XDV", "1964": "N0XWK", "1965": "N0XBH", "1966": "N0XTC",
    "1967": "N0XMO", "1968": "N0XFE", "1969": "N0XRS", "1970": "N0XJN", "1971": "N0XCU", "1972": "N0XZB",
}
CROWD_APPS = (
    "N0XKD", "N0XAB", "N0XVN", "N0XEG", "N0XTW", "N0XLI", "N0XBE", "N0XOP", "N0XHY", "N0XSD", "N0XCA", "N0XRM", "N0XFT",
    "N0XUL", "N0XJE", "N0XPO", "N0XMI", "N0XDA", "N0XYT",
)

# What a command's answer reads for "Response: Error" with no output, which is what
# a login without the command privilege gets back.
REFUSED = "Error: command was rejected"

DIRECTORY = {
    HUB: {"call": "N0HUB", "desc": "Demo network hub", "location": "Ridge County"},
    EVENT_1: {"call": "N0HUB", "desc": "Event 1", "location": "Ridge County"},
    EVENT_2: {"call": "N0HUB", "desc": "Event 2", "location": "Ridge County"},
    RIDGE: {"call": "N0RDG", "desc": "Ridge Hill 146.640", "location": "Ridge County"},
    MESA: {"call": "N0MSA", "desc": "Mesa Peak 147.100", "location": "Ridge County"},
    CANYON: {"call": "N0CYN", "desc": "Canyon Point 448.725", "location": "Ridge County"},
    PARTNER: {"call": "N0VLY", "desc": "Valley Radio Association 145.290", "location": "Valley Town"},
    PARTNER_HUB: {"call": "N0VRA", "desc": "Valley Radio Association hub", "location": "Valley Town"},
    BRIDGE: {"call": "N0HUB", "desc": "DMR bridge", "location": "Ridge County"},
    PARTNER_STATION: {"call": "N0VLT", "desc": "Home station", "location": "Valley Town"},
    OUTSIDE: {"call": "N0OUT", "desc": "Home station", "location": "Elsewhere"},
    MONITOR: {"call": "N0MON", "desc": "Listening post", "location": "Far Away"},
    EVENT_GUEST: {"call": "N0NET", "desc": "Event net control", "location": "Fairgrounds"},
    VISITOR: {"call": "N0VIS", "desc": "Visiting node", "location": "Out of state"},
    GUEST: {"call": "N0XGU", "desc": "Home station", "location": "Out of state"},  # Fork feature (open hubs, #246)
    STATEWIDE: {"call": "N0SWN", "desc": "Statewide net", "location": "Elsewhere"},
    NET: {"call": "N0XRN", "desc": "Regional net", "location": "Elsewhere"},
    **{node: {"call": call, "desc": "Home station", "location": "Elsewhere"} for node, call in CROWD_NODES.items()},
    # Fork feature (open hubs, #244): the public nodes behind the Linked nodes, the first three on their own callsigns.
    "1950": {"call": "N0NET", "desc": "Net control hotspot", "location": "Fairgrounds"},
    "1951": {"call": "N0SWN", "desc": "Statewide net link", "location": "Elsewhere"},
    "1952": {"call": "N0XRN", "desc": "Regional net link", "location": "Elsewhere"},
    "1953": {"call": "N0XFA", "desc": "Home station", "location": "Fairgrounds"},
    "1954": {"call": "N0XSB", "desc": "Home station", "location": "Elsewhere"},
    "1955": {"call": "N0XSC", "desc": "Home station", "location": "Elsewhere"},
    "1956": {"call": "N0XRB", "desc": "Home station", "location": "Elsewhere"},
    # Fork feature (map while talking, #253): the made-up nodes on the station on the partner hub (ALLSTAR_ONLY).
    "1975": {"call": "N0XQV", "desc": "Home station", "location": "Valley Town"},
    "1980": {"call": "N0XQW", "desc": "Club link", "location": "Valley Town"},
}

# Fork feature (map while talking, #253): what the made-up AllStarLink stats (``allstar_stats``) say beyond the
# network. Each node behind a Linked node in BEHIND is linked straight to it, unless ALLSTAR_ON names the node it is on;
# BEHIND is the whole tree, so that is still the same tree. The station on the partner hub has public nodes on it that
# only the stats know of: the partner's tree isn't simulated, so they are in no node's linked count.
ALLSTAR_ON = {"1953": "1950"}
ALLSTAR_ONLY = {PARTNER_STATION: ("1975", "1980")}
# When each far talker's stats say it is keyed, by the second of each visit cycle: a minute or so, so the crawl, which
# asks again every two minutes, finds it keyed on some passes and not on others. Two beyond the same link overlap: 1975
# and 1980, and 1952 and 1956 behind the regional net in Event 2's busy session.
ALLSTAR_KEYED = {
    "1950": (30, 110), "1953": (100, 170), "1975": (0, 80), "1980": (50, 120), "1952": (20, 100), "1956": (70, 150),
}

IPS = {
    HUB: "192.0.2.10", RIDGE: "192.0.2.11", MESA: "192.0.2.12", CANYON: "192.0.2.13",
    PARTNER: "198.51.100.20", PARTNER_HUB: "127.0.0.1", BRIDGE: "127.0.0.1", PARTNER_STATION: "198.51.100.21", OUTSIDE: "198.51.100.30",
    MONITOR: "198.51.100.31", APP: "203.0.113.40", EVENT_GUEST: "198.51.100.32", VISITOR: "198.51.100.33",
    STATEWIDE: "198.51.100.34", NET: "198.51.100.35", GUEST: "198.51.100.36",
    **{node: f"198.51.100.{number}" for number, node in enumerate((*CROWD_NODES, NO_CALL), 100)},
    **{call: f"203.0.113.{number}" for number, call in enumerate(CROWD_APPS, 100)},
}

# Fork feature (connection history): the hub's allowlist, so the demo has Members.
ALLOWLIST = {HUB: (OUTSIDE, APP)}

# Fork feature (repeater health): the repeaters' figures in the node status updater's format, as build_snapshot keeps
# them, so their health dots show green (Ridge Hill), amber (Mesa Peak, in °F) and red (Valley, no cpu_cores, so one
# core). Canyon Point publishes none and gets no dot.
VARS = {
    HUB: {"cpu_temp": "44.8", "cpu_load": "0.21", "DISK": "27%"},
    RIDGE: {
        "cpu_temp": "52 C", "cpu_load": "Load Average: 0.42, 0.37, 0.31", "cpu_up": "Up 3 weeks, 2 days, 5 hours",
        "DISK": "Disk - 29G 33% used, 19G remains", "cpu_cores": "4",
    },
    MESA: {
        "cpu_temp": "153 F", "cpu_load": "Load Average: 0.88, 0.71, 0.66", "cpu_up": "Up 6 days, 1 hour, 40 minutes",
        "DISK": "Disk - 14G 61% used, 5.4G remains", "cpu_cores": "4",
    },
    PARTNER: {
        "cpu_temp": "58 C", "cpu_load": "Load Average: 2.31, 2.05, 1.87", "cpu_up": "Up 41 minutes",
        "DISK": "Disk - 7.1G 92% used, 0.6G remains",
    },
}

TRAFFIC_CYCLE = 60.0
VISIT_CYCLE = 180.0
# Fork feature (network map): a quarter hour by the clock, and the part of it the busy session takes.
CROWD_CYCLE = 900.0
CROWD_SECONDS = 240.0


@dataclass(frozen=True)
class Link:
    """``caller`` dialed ``callee``: OUT on the caller's side, IN on the callee's."""

    caller: str
    callee: str
    mode: str = "Transceive"
    # Up only for this part of each ``cycle``; None means always up. A window that ends before it
    # starts wraps around the cycle's end.
    window: tuple[float, float] | None = None
    cycle: float = VISIT_CYCLE
    # When a link command made it (LiveLinks); None for the script's links.
    made: float | None = None
    # How long a made link shows as CONNECTING before it is established.
    connecting: float = 0.0
    # Fork feature (manager verbs): whether app_rpt redials it; ``lstats`` marks one that is.
    permanent: bool = True
    # Fork feature (open hubs, #246): a part-time link that comes back at its next window after it is dropped, as a
    # visitor dialing in again would.
    returns: bool = False

    def up(self, now: float) -> bool:
        """Whether the link is up at ``now``: always, or inside its window of each cycle."""
        if self.window is None:
            return True
        start, end = self.window
        phase = now % self.cycle
        return start <= phase < end if start < end else (phase >= start or phase < end)

    def established(self, now: float) -> bool:
        """Whether the link has finished connecting at ``now``."""
        return self.made is None or now - self.made >= self.connecting

    def elapsed(self, now: float) -> int:
        """How long the link has been up, in whole seconds, as app_rpt's link timer shows it."""
        if self.made is not None:
            return int(max(0.0, now - self.made))
        if self.window is None:
            return int(7200 + now % 86400)
        return int((now % self.cycle - self.window[0]) % self.cycle)


@dataclass(frozen=True)
class Burst:
    """One key-up in the traffic script.

    ``rf``: the repeater's receiver keys, and the audio goes out on every link.
    ``link``: ``source`` (not simulated itself) talks into ``node``'s link.
    ``id``: the repeater transmits an ID or telemetry; nothing leaves it.
    ``tap``: the repeater's receiver keys too briefly for app_rpt's kerchunk filter to pass it:
    RX only, nothing transmitted (fork feature: exact key-ups).
    """

    start: float
    seconds: float
    kind: str
    node: str
    source: str = ""


LINKS = (
    Link(RIDGE, HUB),
    Link(MESA, HUB),
    Link(CANYON, HUB),
    Link(PARTNER_HUB, PARTNER),
    Link(PARTNER_HUB, HUB, window=(0, 120)),
    Link(PARTNER_STATION, PARTNER_HUB),
    Link(OUTSIDE, HUB),
    Link(MONITOR, HUB, mode="Monitor"),
    Link(APP, HUB),
    # Fork feature (link classes): Event 1 dialed it, so it is its Linked node.
    Link(EVENT_1, EVENT_GUEST),
    Link(VISITOR, EVENT_2, window=(150, 180), returns=True),
)


def crowd() -> tuple[Link, ...]:
    """Fork feature (network map): the busy session's links, joining Event 2 one a second and leaving in another order."""
    here = (*CROWD_NODES, NO_CALL, *CROWD_APPS)
    links = [Link(EVENT_2, NET, window=(0, CROWD_SECONDS), cycle=CROWD_CYCLE)]
    for index, node in enumerate(here):
        joins = index * 7 % len(here) + 1  # nodes and app users mixed
        leaves = CROWD_SECONDS - 1 - index * 5 % len(here)
        links.append(Link(node, EVENT_2, "Monitor" if node == "1964" else "Transceive", (joins, leaves), cycle=CROWD_CYCLE))
    return tuple(links)


# Fork feature (linked wording): the running demo's links: the script's, with Canyon Point leaving the hub for
# 40 s of each visit cycle to sit on a Linked node it dialed. Kept apart from LINKS, since tests that run in real time
# need every repeater in the hub all the time. Fork feature (bridges, #223): the bridge dials into the hub here only, so
# tests that start from LINKS have it only where they dial it.
RUNNING_LINKS = (
    *(link for link in LINKS if link != Link(CANYON, HUB)),
    Link(CANYON, HUB, window=(165, 125)),
    Link(CANYON, STATEWIDE, window=(125, 165)),
    Link(BRIDGE, HUB),
    *crowd(),
    # Fork feature (open hubs, #246): the other visitor arrives well before VISITOR's arrival window and leaves after
    # it; VISITOR links its second node in 4 seconds after it arrives.
    Link(GUEST, EVENT_2, window=(100, 10)),
    Link(VISITOR, VISITORS_HUB, window=(154, 180)),
)

# Fork feature (alerts through a gate): the running demo's repeaters with a gate that speaks and plays sounds. The gate
# refuses them links, so they stay read-only here.
GATES = frozenset({RIDGE})

TRAFFIC = (
    Burst(2, 5, "rf", RIDGE),
    Burst(7.5, 2, "rf", BRIDGE),  # Fork feature (bridges, #228): someone on the talkgroup, into the hub while it is there
    Burst(10, 1.1, "rf", MESA),  # a kerchunk
    Burst(20, 0.05, "tap", RIDGE),  # a tap the kerchunk filter drops: only key events see it
    Burst(15, 8, "link", HUB, OUTSIDE),
    Burst(23, 2.5, "link", PARTNER_HUB, PARTNER_STATION),  # reaches the hub only while the partner hub is joined
    Burst(26, 3, "id", CANYON),
    Burst(30, 4, "link", CANYON, STATEWIDE),  # only heard while Canyon Point is on its Linked node
    Burst(32, 4, "link", HUB, APP),
    Burst(37, 4, "link", EVENT_2, VISITOR),  # only heard while the visitor is there
    Burst(37.1, 1, "id", RIDGE),  # its transmitter has only just dropped: too short a drop for a poll to see (#377)
    Burst(40, 4, "rf", CANYON),
    Burst(43, 3, "rf", MESA),  # overlaps Canyon Point: two talkers at once
    Burst(47, 3, "link", EVENT_1, EVENT_GUEST),
    Burst(52, 3, "rf", PARTNER),  # reaches the hub only while the partner hub is joined
    Burst(57, 2, "id", RIDGE),
    # Fork feature (network map): only heard in Event 2's busy session.
    Burst(1, 6, "link", EVENT_2, "1966"),
    Burst(8, 7, "link", EVENT_2, "N0XKD"),
    Burst(16, 5, "link", EVENT_2, NET),
    Burst(22, 4, "link", EVENT_2, "N0XTW"),
    Burst(27, 4, "link", EVENT_2, "1971"),
    Burst(32, 4, "link", EVENT_2, "1962"),
    Burst(42, 6, "link", EVENT_2, "N0XBE"),
    Burst(49, 7, "link", EVENT_2, "N0XRM"),
)


# Time-outs (#377). Each repeater wants to transmit through a key-up and the courtesy tone after it, and its transmitter
# stays up through the hang time that follows. Canyon Point's is long, so it holds the transmitter up over gaps that
# restart its time-out timer.
COURTESY = 0.5
HANG = {CANYON: 4.0}
HANG_USUAL = 0.4
# The time-outs of config/hub-demo/nodes.ini, as the nodes have them: seconds long, so that the script reaches them.
# Ridge Hill's runs out each time the station on the partner hub follows the outside station, but not in the three quick
# overs that begin with its own.
TOTIME = {RIDGE: 10, CANYON: 15}
# How long a timed-out node takes to say so, and how long after the last of the traffic it is timed out still
# (app_rpt's time_out_reset_unkey_interval).
TIMEOUT_MESSAGE = 1.0
TIMEOUT_CLEARS = 4.0


def refuses(node: str | None) -> bool:
    """True when the node's simulated AMI login is read-only."""
    return node in READ_ONLY


def links_at(now: float, links: LiveLinks | None = None) -> list[Link]:
    """The links up at ``now``: the script's, or ``links`` as link commands left them."""
    return links.at(now) if links is not None else [link for link in LINKS if link.up(now)]


LINK_COMMAND = re.compile(r"^rpt cmd (\S+) ilink (\d+)(?: (\S+))?$")
LINK_MODES = {2: "Monitor", 3: "Transceive", 8: "Local Monitor"}
PLAY_COMMAND = re.compile(r"^rpt (localplay|playback) (\S+) (\S+)$")


# Fork feature (scheduled link alerts): what was played, so a test sees who heard it.
@dataclass(frozen=True)
class Play:
    """A sound ``node`` was told to play at ``at``: on itself only, or on its links too.

    ``heard_by`` is every other node it reached over the links up then, outside nodes included.
    """

    at: float
    node: str
    links: bool
    sound: str
    heard_by: frozenset[str]


class LiveLinks:
    """The demo network's links as link commands change them; one per Engine.

    It starts as the script's ``LINKS`` (or ``links``). A connect (ilink 2, 3, 8 and their
    permanent forms) adds a link that shows as CONNECTING for
    ``connect_seconds``, in place of one in another mode, and does nothing when
    there is already one in that mode; a disconnect (1 or 11) drops it whichever side
    dialed, and 6 drops all of the node's links. A part-time link that is
    dropped stays dropped, unless it ``returns``: then it is back at its next window.
    Only commands to the network's nodes change anything.

    ``plays`` are the last sounds played (localplay and playback). A node in
    ``mute`` can't: it stands for one whose Asterisk is elsewhere, or whose
    gate refuses to play. A read-only one can't either. What a ``gate`` in front
    of its nodes plays (``ask_gate``) is in ``plays`` too, as its words or name.
    """

    def __init__(self, connect_seconds: float = 1.0, read_only: frozenset[str] = READ_ONLY,
                 links: tuple[Link, ...] = LINKS, mute: frozenset[str] = frozenset(),
                 gates: frozenset[str] = frozenset()):
        self.links = list(links)
        self.connect_seconds = connect_seconds
        self.read_only = read_only
        self.mute = mute
        self.gate = DemoGate(gates)
        self.plays: deque[Play] = deque(maxlen=200)
        # Fork feature (open hubs, #246): each dropped link that returns, and when it is back.
        self.away: dict[Link, float] = {}

    def refuses(self, node: str | None) -> bool:
        """Whether ``node``'s simulated AMI login is read-only."""
        return node in self.read_only

    def can_play(self, node: str | None) -> bool:
        """Whether ``node`` takes playback commands."""
        return node not in self.read_only | self.mute

    def play(self, command: str, local: str | None, now: float) -> bool:
        """Note a playback command sent through ``local``'s login; False when the node refuses it."""
        match = PLAY_COMMAND.match(" ".join(command.split()))
        if not match:
            return True
        if not self.can_play(local):
            return False
        how, node, sound = match.groups()
        if node == local:
            linked = how == "playback"
            self.plays.append(Play(now, node, linked, sound, self._hearing(node, now) if linked else frozenset()))
        return True

    def ask_gate(self, command: str, local: str, now: float) -> str:
        """The raw reply to one of a gate's own commands; what it plays stays on the node's own RF."""
        reply, sound = self.gate.answer(command, local, now)
        if sound:
            self.plays.append(Play(now, local, False, sound, frozenset()))
        return reply

    def _hearing(self, node: str, now: float) -> frozenset[str]:
        """Every node that hears what ``node`` sends to its links; outside nodes are not simulated past one hop."""
        links = self.at(now)
        found, ahead = {node}, [node]
        while ahead:
            new = set(_neighbors(ahead.pop(), links)) - found
            found |= new
            ahead += new & NODES
        return frozenset(found - {node})

    def at(self, now: float) -> list[Link]:
        """The links up at ``now``."""
        return [link for link in self.links if link.up(now) and self.away.get(link, now) <= now]

    def _drop(self, links: list[Link], now: float) -> None:
        """Fork feature (open hubs, #246): drop ``links``; one that returns is only away until its next window."""
        for link in links:
            if link.returns and link.window is not None:
                self.away[link] = now + ((link.window[0] - now) % link.cycle or link.cycle)
        self.links = [link for link in self.links if link not in links or link in self.away]

    def apply(self, command: str, local: str | None, now: float) -> None:
        """Carry out a link command sent through ``local``'s login; anything else changes nothing."""
        match = LINK_COMMAND.match(" ".join(command.split()))
        if not match or match.group(1) not in NODES or match.group(1) != local:
            return
        node, code, other = match.group(1), int(match.group(2)), match.group(3)
        between = [link for link in self.links if {link.caller, link.callee} == {node, other}]
        if code == 6:
            self._drop([link for link in self.links if node in (link.caller, link.callee)], now)
        elif code % 10 == 1 and other:
            self._drop(between, now)
        elif code % 10 in LINK_MODES and other and not any(
                link in self.at(now) and link.mode == LINK_MODES[code % 10] for link in between):
            self.links = [link for link in self.links if link not in between]
            self.links.append(Link(node, other, LINK_MODES[code % 10], made=now, connecting=self.connect_seconds,
                                   permanent=code > 10))


LSTATS_COMMAND = re.compile(r"^rpt lstats (\S+)$")


def lstats(command: str, local: str | None, now: float, links: LiveLinks) -> str | None:
    """``local``'s reply to ``rpt lstats``, laid out as by the app_rpt that marks permanent links; None for any other."""
    match = LSTATS_COMMAND.match(command)
    if not match or match.group(1) != local or local not in NODES:
        return None
    row = "{:<10}{:<39}{:<12}{:<11}{:<20}{}".format
    lines = [row("NODE", "PEER", "RECONNECTS", "DIRECTION", "CONNECT TIME", "CONNECT STATE"),
             row("----", "----", "----------", "---------", "------------", "-------------")]
    for link in links.at(now):
        if local not in (link.caller, link.callee):
            continue
        dialed = link.caller == local
        other = link.callee if dialed else link.caller
        state = "ESTABLISHED" if link.established(now) else "CONNECTING"
        # Only the end that dialed knows it is permanent.
        mark = " (permanent)" if dialed and link.permanent else ""
        lines.append(row(other, IPS.get(other, "(none)"), 0, "OUT" if dialed else "IN", _hms(link.elapsed(now)), state + mark))
    return "\n".join(lines)


def _neighbors(node: str, links: list[Link]) -> list[str]:
    found = []
    for link in links:
        if link.caller == node:
            found.append(link.callee)
        elif link.callee == node:
            found.append(link.caller)
    return found


@dataclass
class _Effect:
    rx: set[str]
    tx: set[str]
    telemetry: set[str]
    keyed: set[tuple[str, str]]  # (node, the link its audio arrives on)


def _spread(burst: Burst, at: float, live: LiveLinks | None = None) -> _Effect:
    """What one burst keys across the network, with the links up at ``at``."""
    effect = _Effect(set(), set(), set(), set())
    links = [link for link in links_at(at, live) if link.established(at)]
    if burst.kind == "tap":
        effect.rx.add(burst.node)
        return effect
    if burst.kind == "id":
        effect.tx.add(burst.node)
        effect.telemetry.add(burst.node)
        return effect
    if burst.kind == "rf":
        effect.rx.add(burst.node)
        effect.tx.add(burst.node)
        queue = deque([(burst.node, "")])
    else:
        if burst.source not in _neighbors(burst.node, links):
            return effect
        effect.keyed.add((burst.node, burst.source))
        effect.tx.add(burst.node)
        queue = deque([(burst.node, burst.source)])
    seen = {burst.node, burst.source}
    # app_rpt relays a link's audio to every other link; outside nodes are not simulated past one hop.
    while queue:
        here, came_from = queue.popleft()
        for there in _neighbors(here, links):
            if there == came_from:
                continue
            effect.keyed.add((there, here))
            if there in NODES and there not in seen:
                seen.add(there)
                effect.tx.add(there)
                queue.append((there, here))
    return effect


def _bursts(now: float) -> list[tuple[float, float, Burst]]:
    """Each burst that started in the last two cycles, as (start, end, burst)."""
    base = now - now % TRAFFIC_CYCLE
    found = []
    for cycle in (base - 2 * TRAFFIC_CYCLE, base - TRAFFIC_CYCLE, base):
        for burst in TRAFFIC:
            start = cycle + burst.start
            if start <= now:
                found.append((start, start + burst.seconds, burst))
    return found


@dataclass
class _Transmission:
    """One stretch a node transmits without a break: when its time-out timer starts, when it ran out if it did, when
    nothing wants the transmitter (or the time-out clears), and when the transmitter drops."""

    start: float
    timed_out: float | None
    over: float
    drop: float


def _transmissions(node: str, bursts: list[tuple[float, float, Burst]], live: LiveLinks | None = None) -> list[_Transmission]:
    """What ``node`` transmits of these bursts, as (start, end, burst), one key-up running into the next where the
    courtesy tone leaves no gap."""
    wanted: list[list[float]] = []
    for start, end, burst in sorted(bursts, key=lambda item: item[0]):
        if node not in _spread(burst, start, live).tx:
            continue
        end += COURTESY if burst.kind != "id" else 0
        if wanted and start <= wanted[-1][1]:
            wanted[-1][1] = max(wanted[-1][1], end)
        else:
            wanted.append([start, end])
    found = []
    for start, end in wanted:
        limit = TOTIME.get(node)
        if limit is not None and end - start > limit:
            found.append(_Transmission(start, start + limit, end + TIMEOUT_CLEARS, start + limit + TIMEOUT_MESSAGE))
        else:
            found.append(_Transmission(start, None, end, end + HANG.get(node, HANG_USUAL)))
    return found


def snapshot(node: str, now: float, links: LiveLinks | None = None) -> dict[str, Any]:
    """One of the network's nodes at ``now``, as ``build_snapshot`` would give it."""
    rx = telemetry = False
    bursts = _bursts(now)
    tx = any(sent.start <= now < sent.drop for sent in _transmissions(node, bursts, links))
    keyed: set[str] = set()
    since_key: dict[str, float] = {}
    since_unkey: dict[str, float] = {}
    for start, end, burst in bursts:
        effect = _spread(burst, start, links)
        live = now < end
        if live:
            rx = rx or node in effect.rx
            telemetry = telemetry or node in effect.telemetry
        for owner, source in effect.keyed:
            if owner != node:
                continue
            since_key[source] = min(since_key.get(source, now - start), now - start)
            if live:
                keyed.add(source)
            else:
                since_unkey[source] = min(since_unkey.get(source, now - end), now - end)
    conns = []
    up = links_at(now, links)
    for link in up:
        if node not in (link.caller, link.callee):
            continue
        other = link.callee if link.caller == node else link.caller
        up_for = link.elapsed(now)
        conns.append({
            "node": other,
            "desc": describe_node(other, DIRECTORY),
            "ip": IPS.get(other),
            "reconnects": 0,
            "direction": "OUT" if link.caller == node else "IN",
            "elapsed": _hms(up_for),
            "state": "ESTABLISHED" if link.established(now) else "CONNECTING",
            "mode": link.mode,
            "ptt": other in keyed,
            "since_key": _heard(since_key.get(other), up_for),
            "since_unkey": _heard(since_unkey.get(other), up_for),
        })
    # Most recently keyed first, as the AMI parser orders them.
    conns.sort(key=lambda row: (1, 0, row["node"]) if row["since_key"] < 0 else (0, row["since_key"], row["node"]))
    remote = next((row["node"] for row in conns if row["ptt"]), None)
    tree = _tree(node, up)
    return {
        "node": node,
        "desc": describe_node(node, DIRECTORY),
        "rx_keyed": rx,
        "tx_keyed": tx,
        "tx_extra": telemetry,
        "remote_keyed": remote is not None,
        "remote_keyed_node": remote,
        "uptime": 86400 + int(now) % 40000,
        "vars": dict(VARS.get(node, {})),
        "conns": conns,
        "direct": len(conns),
        "linked": len(tree),
        "tree": tree,  # Fork feature (open hubs, #244)
        "online": True,
        "error": None,
    }


def key_events(nodes: set[str] | frozenset[str], after: float, until: float,
               links: LiveLinks | None = None) -> list[tuple[float, str, str, int]]:
    """The key events ``nodes`` send in (``after``, ``until``], as (time, node, event, value), in order. No more than
    two traffic cycles apart, which is as far back as the script is read."""
    found = []
    base = after - after % TRAFFIC_CYCLE
    while base <= until:
        for burst in TRAFFIC:
            if burst.node not in nodes or burst.kind not in ("rf", "tap"):
                continue
            start, end = base + burst.start, base + burst.start + burst.seconds
            found += [(start, burst.node, "RPT_RXKEYED", 1), (end, burst.node, "RPT_RXKEYED", 0)]
        base += TRAFFIC_CYCLE
    bursts = _bursts(until)
    for node in nodes:
        up = None
        for sent in _transmissions(node, bursts, links):
            if up is not None and sent.start > up:
                found.append((up, node, "RPT_TXKEYED", 0))
            if up is None or sent.start > up:
                found.append((sent.start, node, "RPT_TXKEYED", 1))
            up = sent.drop
        if up is not None:
            found.append((up, node, "RPT_TXKEYED", 0))
    return sorted(event for event in found if after < event[0] <= until)


# Fork feature (digital talkers, #227): who talks on the bridge's digital side, one each traffic cycle in turn, all made up;
# the last is an ID the bridge has no callsign for.
DIGITAL_TALKERS = ("N0CALL", "N0XDM", "1234567")


class TalkerLines:
    """What the bridge's MMDVM_Bridge would log for the script's key-ups, a line as each starts and ends, in place of
    its file. ``read`` is digital_talkers.TalkerLog's."""

    def __init__(self, node: str) -> None:
        self.node = node
        self.after: float | None = None

    def read(self, now: float) -> list[str]:
        """The lines since the last call; at first, those of the last cycle."""
        after, self.after = now - TRAFFIC_CYCLE if self.after is None else self.after, now
        found = []
        for start, end, burst in _bursts(now):
            if burst.node != self.node or burst.kind != "rf":
                continue
            talker = DIGITAL_TALKERS[int(start // TRAFFIC_CYCLE) % len(DIGITAL_TALKERS)]
            found += [(start, f"received network voice header from {talker} to TG 64999"),
                      (end, f"received network end of voice transmission, {end - start:.1f} seconds, 0% packet loss, BER: 0.0%")]
        return [f"M: {datetime.fromtimestamp(at, timezone.utc):%Y-%m-%d %H:%M:%S.%f}"[:-3] + f" DMR Slot 2, {said}"
                for at, said in sorted(found) if after < at <= now]


def event_frame(node: str, event: str, value: int) -> str:
    """An event as app_rpt sends it to a login with ``read = call``."""
    return (f"Event: {event}\r\nPrivilege: call,all\r\nNode: {node}\r\nChannel: Radio/usb_{node}\r\n"
            f"EventValue: {value}\r\n\r\n")


class EventSession:
    """A repeater's demo AMI session with events on: the script's key events, sent as they happen."""

    def __init__(self, nodes: list[str], links: LiveLinks | None = None) -> None:
        self.nodes = frozenset(nodes) & READ_ONLY
        self.links = links
        self.after = time.time()
        self.queue: deque[tuple[float, str, str, int]] = deque()
        self.pong = False

    async def read(self, timeout: float) -> str:
        """The next event as it happens, a Pong after a ping, or TimeoutError after ``timeout`` of quiet."""
        if self.pong:
            self.pong = False
            return "Response: Success\r\nPing: Pong\r\n\r\n"
        if not self.queue:
            until = self.after + timeout
            self.queue.extend(key_events(self.nodes, self.after, until, self.links))
            self.after = until
            if not self.queue:
                await asyncio.sleep(max(0.0, until - time.time()))
                raise TimeoutError
        when, node, event, value = self.queue.popleft()
        await asyncio.sleep(max(0.0, when - time.time()))
        return event_frame(node, event, value)

    async def ping(self) -> None:
        """Answer on the next read, as Asterisk does."""
        self.pong = True

    def close(self) -> None:
        """Log off: nothing more is sent."""
        self.queue.clear()


async def connect_events(_login: dict[str, Any], nodes: list[str], links: LiveLinks | None = None) -> EventSession:
    """Log in to the demo's repeaters with events on."""
    return EventSession(nodes, links)


# When the demo's app_rpt "started", for TxTimeSinceSystemInitialization: fixed, so it never drops.
STARTED = datetime(2026, 1, 1).timestamp()


@cache
def _tx_spans(node: str) -> tuple[tuple[float, float], ...]:
    """When ``node``'s transmitter is keyed in one VISIT_CYCLE by the script's links, merged."""
    bursts = [(base + burst.start, base + burst.start + burst.seconds, burst)
              for base in range(0, int(VISIT_CYCLE), int(TRAFFIC_CYCLE)) for burst in TRAFFIC]
    merged: list[tuple[float, float]] = []
    for start, end in ((sent.start, sent.drop) for sent in _transmissions(node, bursts)):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return tuple(merged)


def _tx_until(node: str, when: float) -> tuple[float, int]:
    """TX seconds and key-ups from the epoch to ``when``, by whole visit cycles plus the part one."""
    spans = _tx_spans(node)
    cycles, into = divmod(when, VISIT_CYCLE)
    seconds = cycles * sum(end - start for start, end in spans)
    seconds += sum(max(0.0, min(end, into) - start) for start, end in spans)
    keyups = int(cycles) * len(spans) + sum(1 for start, _end in spans if start <= into)
    return seconds, keyups


# Fork feature (RX level meter): each repeater's talker, as (average power, peak) in dBFS, and the carrier under
# it (CTCSS tone and noise, which the driver measures too), the quietest frame. Ridge Hill's talker is hot and
# clips; Mesa Peak's barely rises above its carrier. The demo's repeaters run usbradio, so a simpleusb command
# finds no driver.
RX_LEVELS = {RIDGE: (-7.0, -0.1), MESA: (-31.0, -14.0), CANYON: (-18.0, -5.0), PARTNER: (-15.0, -4.0)}
RX_CARRIER = {RIDGE: -30.0, MESA: -33.0, CANYON: -28.0, PARTNER: -27.0}
# How far a talker's loudest 20 ms frame stands above its average power, in dB.
RX_LOUDEST_OVER_AVG = 6.0


def rx_stats(node: str, command: str, now: float) -> str:
    """``node``'s reply to an RxAudioStats command at ``now``: its talker's level while RX is keyed, else silence."""
    if not command.startswith("radio "):
        word = command.split()[0]
        return (f"Response: Success\r\nOutput: No such command '{command}' "
                f"(type 'core show help {word}' for other possible commands)\r\n\r\n")
    avg, peak = RX_LEVELS.get(node, (-96.0, -96.0))
    carrier = RX_CARRIER.get(node, -96.0)
    if not snapshot(node, now).get("rx_keyed"):
        avg, peak, carrier = -96.0, -96.0, -96.0
    # Speech: a slow swing of a few dB, the same for everyone who reads it at that moment.
    swing = 3.0 * math.sin(now * 2.1) + 1.5 * math.sin(now * 5.3)
    avg = min(0.0, avg + swing) if avg > -96 else avg
    peak = min(0.0, peak + swing / 2) if peak > -96 else peak
    clips = 12 if peak >= -0.5 else 0
    line = (f"RxAudioStats: Pk {peak:5.1f}  Avg Pwr {avg:3.0f}  Min {min(carrier, avg):3.0f}  "
            f"Max {min(0.0, avg + RX_LOUDEST_OVER_AVG):3.0f}  dBFS  ClipCnt {clips}")
    return f"Response: Success\r\nOutput: {line}\r\n\r\n"


def nodestat(node: str, now: float, tz: tzinfo | None = None, links: LiveLinks | None = None) -> str:
    """``node``'s NodeStat reply at ``now``: TX time from the script, today in ``tz`` and since STARTED, and the state of
    its time-out timer.

    Link commands don't change its counts, which follow the script's links; the timer follows ``links``.
    """
    if node not in NODES:
        return "Response: Error\r\nMessage: RptStatus unknown or missing node\r\n\r\n"
    day = datetime.fromtimestamp(now, tz)
    midnight = datetime(day.year, day.month, day.day, tzinfo=tz).timestamp()
    total, keyups = _tx_until(node, now)
    at_midnight, keyups_before = _tx_until(node, midnight)
    at_start, keyups_at_start = _tx_until(node, STARTED)
    lines = {
        "Response": "Success",
        "IsRemoteBase": "NO",
        "NodeState": "0",
        "SignalOnInput": "NO",
        "TransmitterKeyed": "NO",
        "TimeOutTimerState": _timer_state(node, now, links),
        "KeyupsToday": keyups - keyups_before,
        "KeyupsSinceSystemInitialization": keyups - keyups_at_start,
        "TxTimeToday": format_duration(total - at_midnight),
        "TxTimeSinceSystemInitialization": format_duration(total - at_start),
    }
    return "".join(f"{key}: {value}\r\n" for key, value in lines.items()) + "\r\n"


def _timer_state(node: str, now: float, links: LiveLinks | None) -> str:
    """The state of ``node``'s time-out timer at ``now``, as NodeStat words it."""
    for sent in _transmissions(node, _bursts(now), links):
        if sent.start < now < sent.over:
            return "TIMED OUT!" if sent.timed_out is not None and now >= sent.timed_out else "ARMED"
    return "RESET"


def _tree(node: str, links: list[Link]) -> list[str]:
    """Every node ``node`` reaches, as app_rpt's LinkedNodes lists them: the network's, and those behind Linked nodes."""
    seen = {node}
    queue = deque([node])
    while queue:
        here = queue.popleft()
        for there in _neighbors(here, links):
            if there not in seen:
                seen.add(there)
                queue.append(there)
    return sorted([*(seen - {node}), *(behind for there in seen for behind in BEHIND.get(there, ()))])


def _heard(since: float | None, up_for: int) -> float:
    """A link timer, or -1 (never) when the key-up came before the link was made."""
    if since is None or since > up_for:
        return -1
    return round(since, 1)


def _hms(seconds: int) -> str:
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


# Fork feature (map while talking, #253): AllStarLink's stats for the hub demo, so the far rings (network_map = asl)
# have something to read in demo mode without asking the internet.
def allstar_stats(node: str, now: float, links: LiveLinks | None = None) -> dict[str, Any] | None:
    """``node``'s /api/stats answer at ``now``, in the shape AllStarLink serves; None where it would have none.

    Its links are those up at ``now`` (``links`` as link commands left them) and the made-up ones beyond: BEHIND, as
    ALLSTAR_ON hangs it, and ALLSTAR_ONLY. A link's letter is T, R on the end that dialed to listen only, and C while it
    connects. Only nodes in the demo's directory have stats.
    """
    if node not in DIRECTORY:
        return None
    letters: dict[str, str] = {}
    for link in links_at(now, links):
        if node in (link.caller, link.callee):
            other = link.callee if link.caller == node else link.caller
            listens = link.caller == node and link.mode in ("Monitor", "Local Monitor")
            letters[other] = "C" if not link.established(now) else "R" if listens else "T"
    trees = [(ALLSTAR_ON.get(far, net), far) for net, behind in BEHIND.items() for far in behind]
    trees += [(near, far) for near, behind in ALLSTAR_ONLY.items() for far in behind]
    for a, b in trees:
        if node in (a, b):
            letters.setdefault(b if a == node else a, "T")
    start, end = ALLSTAR_KEYED.get(node, (0, 0))
    data = {
        "keyed": start <= now % VISIT_CYCLE < end,
        "time": str(int(now)),
        "links": list(letters),
        "nodes": ",".join(f"{letter}{other}" for other, letter in letters.items()),
    }
    return {"stats": {"node": node, "data": data}, "node": {"name": node, "User_ID": DIRECTORY[node]["call"]}}


async def allstar_answer(node: str, now: float, links: LiveLinks | None = None) -> tuple[int, None, bytes]:
    """``allstar_stats`` as the far rings' fetch hook takes an HTTP answer: status, response (none) and body."""
    payload = allstar_stats(node, now, links)
    if payload is None:
        return 404, None, b'{"error": "not found"}'
    return 200, None, json.dumps(payload).encode()


def allstar_fetch(nodes: Collection[str], links: Callable[[], LiveLinks]
                  ) -> Callable[[str, float], Awaitable[tuple[int, None, bytes]]] | None:
    """The far rings' fetch hook for a demo watching ``nodes``: ``allstar_answer`` on its links as they are when it
    asks (``links()``), or None outside the hub demo, whose stock demo has no stats and so never crawls."""
    if not NODES.intersection(nodes):
        return None
    return lambda node, now: allstar_answer(node, now, links())
