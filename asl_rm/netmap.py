"""Fork feature (network map, #99): the near layer of the network's map.

``[site] network_map`` is ``no`` (the default), ``local`` or ``asl``. ``local``
draws our own nodes and their direct links, live. ``asl`` adds far rings from
AllStarLink's stats on top (``asl_rm/netmap_far.py``, #100).

The map is built from the snapshots the engine already publishes, so it
carries only what a hub table shows: each link's node, description, class,
mode and state, who is keyed and since when (``since``, the epoch second the
key-up started, #163), when each outside node and app user last
keyed up (``heard``, another, #162), an outside node's tone
when the snapshot has one (#98), and ``timeout`` from
``nodes.ini`` on each of our nodes that has one and is no hub, in seconds. Such a
node also has its count while it transmits (``tx_since``, ``timed_out`` and
``unread``, #377, from ``timeout_watch``), which the page's warning counts down, and
the message then has ``now``, the dashboard's clock, beside its data. A join, a link between two of
our nodes that aren't repeaters or bridges, also names the end that dialed (``dialer``),
since the map puts that one below the other (#161). Running
timers, addresses, host vars and operator tags stay out, which also keeps the
message from changing on every poll.
Pages ask for it with the socket action ``{"action": "netmap", "open": true}``
and get ``netmap`` messages, on change only, while it is open.

Audio is followed the way app_rpt carries it. A node keyed on its own
receiver is a talker (``rf``); so is an outside node one of ours hears on a
link (``link``). A link one of our nodes hears carries audio toward it, and a
node of ours that hears anything sends it on along its other links to outside
nodes, except back toward the talker and to a monitor link's far end when that
end is the one sending. Links between two of our nodes carry audio only where
the receiving node's own snapshot says so. Fork feature (map while talking,
#260): on a site with roles, a talker whose audio crosses two or
more of our nodes on its way in also has its ``path``, those nodes in steps, for
the phone's banner.
"""

from __future__ import annotations

import logging
from typing import Any

from .history import LOCAL as OWN_RECEIVER

log = logging.getLogger("asl_rm")

NO, LOCAL, ASL = "no", "local", "asl"
MODES = (NO, LOCAL, ASL)
# app_rpt's link modes as parser.MODE_NAMES names them; the map's words for them.
LINK_MODES = {"Transceive": "transceive", "Monitor": "monitor", "Connecting": "connecting"}

# Seconds two polls may differ about one key-up: app_rpt counts whole seconds since it, and a reply takes a moment.
HEARD_SLACK = 3.0
# Seconds after which a node that hasn't been read again says nothing of who is talking: polls come every second or
# less, a longer pollinterval included, but with Last heard off they stop while no page needs the node.
STALE = 10.0


def parse_mode(value: str) -> str:
    """The network_map setting: no, local or asl; anything else is a warning and no."""
    mode = (value or NO).strip().lower() or NO
    if mode not in MODES:
        log.warning("[site] network_map %r is not no, local or asl; the map is off", value)
        return NO
    return mode


def is_on(settings: Any) -> bool:
    """Whether the site draws the map at all (network_map is local or asl)."""
    return settings.network_map != NO


def times_out(info: Any) -> bool:
    """Whether a node's ``timeout`` says anything: a hub's own time-out doesn't stop audio between its links (#377)."""
    return bool(info.timeout) and info.role != "hub"


def our_nodes(settings: Any) -> list[str]:
    """Our nodes the map draws, in the page's order: the ones the startup data lists (menu nodes and their extras)."""
    found: list[str] = []
    for node in settings.nodes:
        if node.menu:
            found.extend([node.node, *node.extras])
    return sorted(dict.fromkeys(found), key=settings.display_key)


def build(settings: Any, snapshots: dict[str, dict], polled: dict[str, float] | None = None,
          previous: dict[str, Any] | None = None, rx_since: dict[str, float] | None = None) -> dict[str, Any]:
    """The ``netmap`` message body: our nodes, the nodes linked to them, the links, the talkers and the audio's path.

    ``snapshots`` are the ones the socket sends (no addresses or host vars), by node, and ``polled`` says when each
    was read; without it nothing has a ``heard`` or a ``since``. ``previous`` is the message before this one, for what
    must not change while nothing happens. ``rx_since`` says when each of our nodes keyed on its own receiver was
    keyed, which no snapshot does.
    """
    ours = our_nodes(settings)
    mine = set(ours)
    nodes: list[dict[str, Any]] = []
    outside: dict[str, dict[str, Any]] = {}
    links: dict[frozenset[str], dict[str, Any]] = {}
    # Fork feature (bridges, #223): a bridge is a card in its hub's band, as a repeater is, never a rail.
    rails = {node for node in ours if settings.node_info(node).role not in ("repeater", "bridge")}
    dialers: dict[frozenset[str], set[str]] = {}
    heard: dict[str, float] = {}
    for node in ours:
        snapshot = snapshots.get(node)
        entry: dict[str, Any] = {"id": node, "ours": True, "online": bool(snapshot and snapshot.get("online"))}
        if snapshot is not None:
            entry["desc"] = str(snapshot.get("desc") or "")
        if times_out(info := settings.node_info(node)):
            entry["timeout"] = info.timeout
        nodes.append(entry)
        for conn in (snapshot or {}).get("conns") or []:
            other = str(conn.get("node"))
            if other not in mine and other not in outside:
                outside[other] = {"id": other, "desc": str(conn.get("desc") or "")}
                if not (other.isascii() and other.isdigit()):
                    outside[other]["app"] = True
                if conn.get("tone"):  # Fork feature (directory tones): set on the snapshot only with [database] tones on
                    outside[other]["tone"] = conn["tone"]
            since = conn.get("since_key")
            if other not in mine and since is not None and since >= 0 and node in (polled or {}):
                heard[other] = max(heard.get(other, 0.0), polled[node] - since)
            key = frozenset((node, other))
            if node in rails and other in rails and (dialer := _dialer(node, other, conn)):
                dialers.setdefault(key, set()).add(dialer)
            link = links.get(key)
            if link is None:
                links[key] = _link(node, other, conn)
            elif _mode(conn) == "connecting":
                link["mode"] = "connecting"
                link.pop("listener", None)
            elif _mode(conn) == "monitor" and link["mode"] == "transceive":
                # Either end may be the one that reports a monitor link; the other's row can read Transceive.
                link.update({key: value for key, value in _link(node, other, conn).items() if key in ("mode", "listener")})
    for key, found in dialers.items():
        if len(found) == 1:  # ends that disagree (one redialed since the other's poll) leave it unknown
            links[key]["dialer"] = found.pop()
    said = {node["id"]: node.get("heard") for node in (previous or {}).get("nodes", ())}
    for other, when in heard.items():
        before = said.get(other)
        outside[other]["heard"] = before if before is not None and abs(when - before) <= HEARD_SLACK else round(when)
    # Sorted, so a snapshot's rows reordering (by last key-up) is no change.
    order = {node: index for index, node in enumerate(ours)}
    ordered = sorted(links.values(), key=lambda link: (order[link["a"]], settings.display_key(link["b"])))
    talkers, audio = _audio(ours, snapshots, ordered)
    _stamp_since(talkers, ours, snapshots, polled or {}, previous, rx_since or {})
    if settings.has_roles():  # Fork feature (map while talking, #260): the banner is on maps with hubs only
        _stamp_path(talkers, audio, mine, rails)
    return {
        "nodes": [*nodes, *sorted(outside.values(), key=lambda item: settings.display_key(item["id"]))],
        "links": ordered,
        "talkers": talkers,
        "audio": audio,
    }


def _mode(conn: dict) -> str:
    if str(conn.get("state") or "").upper() == "CONNECTING":
        return "connecting"
    return LINK_MODES.get(str(conn.get("mode") or ""), "transceive")


def _dialer(node: str, other: str, conn: dict) -> str:
    """Which end of a link dialed the other, by ``node``'s row for it; empty when the row doesn't say."""
    return {"OUT": node, "IN": other}.get(str(conn.get("direction") or "").upper(), "")


def _link(node: str, other: str, conn: dict) -> dict[str, Any]:
    """A link as ``node`` reports it. On a monitor link the node that dialed listens (app_rpt's ilink 2)."""
    link: dict[str, Any] = {"a": node, "b": other, "mode": _mode(conn)}
    if link["mode"] == "monitor" and (dialer := _dialer(node, other, conn)):
        link["listener"] = dialer
    if conn.get("class"):
        link["class"] = conn["class"]
    return link


def _audio(ours: list[str], snapshots: dict[str, dict],
           links: list[dict[str, Any]]) -> tuple[list[dict[str, str]], list[list[str]]]:
    """Who is talking, and each link the audio crosses as [from, to], in the links' order."""
    mine = set(ours)
    keyed: list[str] = []
    hears: dict[str, list[str]] = {}
    for node in ours:
        snapshot = snapshots.get(node)
        if not snapshot or not snapshot.get("online"):
            continue
        if snapshot.get("rx_keyed"):
            keyed.append(node)
        heard = [str(conn.get("node")) for conn in snapshot.get("conns") or [] if conn.get("ptt")]
        if heard:
            hears[node] = heard
    carrying = set(keyed) | set(hears)
    talkers = [{"node": node, "kind": "rf"} for node in keyed]
    for node in ours:
        for other in hears.get(node, []):
            # One of ours that hears nothing itself (its poll hasn't caught up) is where the audio starts, as far as we know.
            if (other not in mine or other not in carrying) and all(item["node"] != other for item in talkers):
                talkers.append({"node": other, "kind": "link"})
    flows = {(other, node) for node, heard in hears.items() for other in heard}
    for link in links:
        for start, end in ((link["a"], link["b"]), (link["b"], link["a"])):
            if start not in carrying or end in mine or end in hears.get(start, []) or link["mode"] == "connecting":
                continue
            if link["mode"] == "monitor" and link.get("listener") != end:
                continue
            flows.add((start, end))
    audio = [[start, end] for link in links
             for start, end in ((link["a"], link["b"]), (link["b"], link["a"])) if (start, end) in flows]
    return talkers, audio


def _stamp_path(talkers: list[dict[str, Any]], audio: list[list[str]], mine: set[str], rails: set[str]) -> None:
    """Fork feature (map while talking, #260): give a talker its ``path``, the nodes of ours its audio
    crosses on its way in, as the drawn path runs, for the phone's banner.

    It is in steps: the nodes of ours the talker is heard on (for one of ours, the hubs it sends to), then each hub
    those send it on to, and so on, never back. Repeaters and bridges past the first step are where it ends up, not
    where it passes through, so they are left out. Sent only where it holds two nodes or more: one alone is the hub
    whose map it is on.
    """
    for talker in talkers:
        seen, step, path = {talker["node"]}, [talker["node"]], []
        while step:
            onto = [end for start, end in audio if start in step and end in mine and end not in seen
                    and (end in rails or (not path and talker["node"] not in mine))]
            step = list(dict.fromkeys(onto))
            seen.update(step)
            if step:
                path.append(step)
        if sum(map(len, path)) >= 2:
            talker["path"] = path


def _stamp_since(talkers: list[dict[str, Any]], ours: list[str], snapshots: dict[str, dict], polled: dict[str, float],
                 previous: dict[str, Any] | None, rx_since: dict[str, float]) -> None:
    """Give each talker its ``since``: the epoch second its key-up started, the same one for as long as it lasts.

    A key-up nothing times counts from the poll that showed it. A talker is known by its node alone: one of ours is
    named a link until its own poll catches up.
    """
    before = {talker["node"]: talker for talker in (previous or {}).get("talkers", ()) if "since" in talker}
    for talker in talkers:
        node = talker["node"]
        was = before.get(node)
        if talker["kind"] == "rf":
            seen, start = polled.get(node), rx_since.get(node)
        else:
            rows = [(polled[owner], conn) for owner in ours
                    if owner in polled and (snapshots.get(owner) or {}).get("online")
                    for conn in snapshots[owner].get("conns") or [] if str(conn.get("node")) == node and conn.get("ptt")]
            seen, start = min((when for when, _conn in rows), default=None), _link_start(rows, was)
        if was is not None and (start is None or abs(start - was["since"]) <= HEARD_SLACK):
            talker["since"] = was["since"]
        elif (since := start if start is not None else seen) is not None:
            talker["since"] = round(since)


def _link_start(rows: list[tuple[float, dict]], was: dict[str, Any] | None) -> float | None:
    """When a link talker's key-up started, by the (polled, link row) of each of our nodes that hears it; None when they
    don't say, or say nothing that moves the start it had (``was``)."""
    starts, unkeys = ([when - conn[timer] for when, conn in rows if conn.get(timer) is not None and conn[timer] >= 0]
                      for timer in ("since_key", "since_unkey"))
    if not starts or was is None:
        return min(starts, default=None)
    start = min(starts)  # heard on two of our hubs, it has talked since the first of them heard it
    if start > was["since"]:
        # A link made or redialed mid-transmission starts its key timer then, so a later start is a new key-up only
        # where the talker was also heard to unkey.
        return start if any(when >= was["since"] - HEARD_SLACK for when in unkeys) else None
    # A repeater's link can have been keyed since before the receiver was: what its receiver said goes.
    return start if was["kind"] == "link" else None


# ---- The live map: the engine's hooks ----


def note_poll(engine: Any, snapshot: dict) -> None:
    """Note when a node was read, and since when its polls have seen its receiver keyed, whether or not the map is open."""
    hub, node, now = engine.hub, snapshot["node"], engine.clock()
    last = hub.polled.get(node)
    hub.polled[node] = now
    if not (snapshot.get("online") and snapshot.get("rx_keyed")):
        hub.rx_since.pop(node, None)
    elif last is None or now - last > STALE:
        hub.rx_since[node] = now
    else:
        hub.rx_since.setdefault(node, now)


def _rx_since(engine: Any) -> dict[str, float]:
    """When each receiver keyed now was keyed: by its key events or Last heard's polls while it records, else by ours."""
    if not engine._recording():
        return engine.hub.rx_since
    tracked = {node: keyup.started for (node, source), keyup in engine.keys.open.items() if source == OWN_RECEIVER}
    return {**engine.hub.rx_since, **tracked}


def _read_lately(engine: Any) -> dict[str, dict]:
    """The snapshots, with nobody keyed in those read more than STALE seconds ago."""
    hub, oldest = engine.hub, engine.clock() - STALE
    return {node: snapshot if hub.polled.get(node, oldest) >= oldest
            else {**snapshot, "rx_keyed": False, "conns": [{**conn, "ptt": False} for conn in snapshot.get("conns") or []]}
            for node, snapshot in hub.snapshots.items()}


def current(engine: Any) -> dict[str, Any]:
    """The map as it is now, from the snapshots the socket sends."""
    hub = engine.hub
    # With no page looking, the last map sent can be from any time ago: a talker in it may have keyed up again since.
    previous = hub.netmap if hub.map_viewers else None
    data = build(engine.settings, _read_lately(engine), hub.polled, previous, _rx_since(engine))
    for talker in data["talkers"]:  # Fork feature (digital talkers, #227): who that is on a bridge, where known
        if digital := engine.network.talkers.get(talker["node"]):
            talker["digital"] = digital
    if engine.timeouts is not None:  # how near each node is to its time-out (#377)
        for node in data["nodes"]:
            node.update(engine.timeouts.on_map(node["id"]))
    # Fork feature (network map far rings): with asl, the network beyond our links from AllStarLink's stats.
    return engine.far.extend(data) if engine.far is not None else data


async def publish(engine: Any) -> None:
    """After a poll, the map to the pages that have it open, on change only; nothing while no page has it open."""
    if is_on(engine.settings) and engine.hub.map_viewers:
        changed = await engine.hub.publish_netmap(current(engine))
        if changed and engine.far is not None:  # a new link may be due a crawl; an unchanged map has none
            engine.far.wake()


async def open_map(engine: Any, ws: Any, open_: bool) -> None:
    """A page opened or closed the map (the socket action ``netmap``); ignored with the map off."""
    if not is_on(engine.settings):
        return
    if open_:
        if engine.far is not None and not engine.hub.map_viewers:
            engine.far.forget()  # the first page since none had it open starts with no branch open
        await engine.hub.open_map(ws, current(engine))
        if engine.far is not None:
            engine.far.wake()
    else:
        engine.hub.close_map(ws)
