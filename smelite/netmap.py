"""Fork feature (network map, arakasi1/sm-elite#99): the near layer of the network's map.

``[site] network_map`` is ``no`` (the default), ``local`` or ``asl``. ``local``
draws our own nodes and their direct links, live. ``asl`` adds far rings from
AllStarLink's stats on top (``smelite/netmap_far.py``, arakasi1/sm-elite#100).

The map is built from the snapshots the engine already publishes, so it
carries only what a hub table shows: each link's node, description, class,
mode and state, who is keyed, when each outside node and app user last keyed up
(``heard``, an epoch second, arakasi1/sm-elite#162), and an outside node's tone
when the snapshot has one (arakasi1/sm-elite#98). A join, a link between two of
our nodes that aren't repeaters, also names the end that dialed (``dialer``),
since the map puts that one below the other (arakasi1/sm-elite#161). Running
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
the receiving node's own snapshot says so.
"""

from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger("smelite")

NO, LOCAL, ASL = "no", "local", "asl"
MODES = (NO, LOCAL, ASL)
# app_rpt's link modes as parser.MODE_NAMES names them; the map's words for them.
LINK_MODES = {"Transceive": "transceive", "Monitor": "monitor", "Connecting": "connecting"}

# Seconds two polls may differ about one key-up: app_rpt counts whole seconds since it, and a reply takes a moment.
HEARD_SLACK = 3.0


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


def our_nodes(settings: Any) -> list[str]:
    """Our nodes the map draws, in the page's order: the ones the startup data lists (menu nodes and their extras)."""
    found: list[str] = []
    for node in settings.nodes:
        if node.menu:
            found.extend([node.node, *node.extras])
    return sorted(dict.fromkeys(found), key=settings.display_key)


def build(settings: Any, snapshots: dict[str, dict], polled: dict[str, float] | None = None,
          previous: dict[str, Any] | None = None) -> dict[str, Any]:
    """The ``netmap`` message body: our nodes, the nodes linked to them, the links, the talkers and the audio's path.

    ``snapshots`` are the ones the socket sends (no addresses or host vars), by node, and ``polled`` says when each
    was read; without it nothing has a ``heard``. ``previous`` is the message before this one, for what must not
    change while nothing happens.
    """
    ours = our_nodes(settings)
    mine = set(ours)
    nodes: list[dict[str, Any]] = []
    outside: dict[str, dict[str, Any]] = {}
    links: dict[frozenset[str], dict[str, Any]] = {}
    rails = {node for node in ours if settings.node_info(node).role != "repeater"}
    dialers: dict[frozenset[str], set[str]] = {}
    heard: dict[str, float] = {}
    for node in ours:
        snapshot = snapshots.get(node)
        entry: dict[str, Any] = {"id": node, "ours": True, "online": bool(snapshot and snapshot.get("online"))}
        if snapshot is not None:
            entry["desc"] = str(snapshot.get("desc") or "")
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


# ---- The live map: the engine's hooks ----


def current(engine: Any) -> dict[str, Any]:
    """The map as it is now, from the snapshots the socket sends."""
    data = build(engine.settings, engine.hub.snapshots, engine.hub.polled, engine.hub.netmap)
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
