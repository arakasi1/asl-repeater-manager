"""Fork feature (bridges, arakasi1/sm-elite#228): what a bridge's card says about its DVSwitch side.

Each bridge (``role = bridge``) that has a ``[node N]`` section in ``dvswitch.ini`` is read from Analog_Bridge's status
as the DVSwitch panel reads it: whether it answers, its mode and the talkgroup it is on ("DMR 64999"). The engine sends
that to every page as the socket's ``bridge_tunes`` message, on change only: each poll cycle, since a bridge can be
retuned or stop answering outside the dashboard, and at once after the panel retunes it. ``limited_view`` cuts it for
someone who isn't logged in. A site with no bridge, or none set up in DVSwitch, is never sent one.

``dvswitch.py`` calls three of these: ``talkgroup`` for what the card names (never the raw tune), ``started_on`` for a
bridge nobody has retuned (the panel's too), and ``demo_start`` for where a demo bridge starts.
"""

from __future__ import annotations

import re
import time
from typing import Any

from . import dvswitch, limited_view

# A talkgroup typed by hand that a card may name as it is: anything else may hold a password or a host.
PLAIN_TALKGROUP = re.compile(r"[0-9#*A-Za-z]{1,16}")
# A DMR talkgroup number: IDs are 24 bits, so at most 8 digits.
DMR_TALKGROUP = re.compile(r"[1-9][0-9]{0,7}")


def bridges(engine: Any) -> list[str]:
    """Our bridges that have a DVSwitch side, in config order: none on a site with no network."""
    settings = engine.settings
    if not settings.has_roles():
        return []
    bridged = set(engine.dvswitch.nodes())
    return [node for node in settings.monitored_ids() if node in bridged and settings.node_info(node).role == "bridge"]


def talkgroup(layout: dvswitch.Layout, mode: str, tune: str) -> str:
    """What a bridge's card names it tuned to, which everyone sees: "64999".

    A list row by its talkgroup number, or its alias when it has none; anything else only when it is a plain talkgroup,
    since a target typed some other way may hold a password or a host. Never the raw tune.
    """
    if not tune:
        return ""
    for row in layout.talkgroups.get(mode, []):
        if row.target == tune:
            number = row.tg or row.public
            return number if PLAIN_TALKGROUP.fullmatch(number) else row.alias
    if PLAIN_TALKGROUP.fullmatch(tune) and not any(password in tune for password in layout.passwords):
        return tune
    return "(custom)"


def started_on(info: dict[str, Any], mode: str) -> str:
    """The talkgroup a DMR bridge started on (``txTg`` in Analog_Bridge.ini), from Analog_Bridge's status, or "".

    ``last_tune`` is empty until something tunes the bridge, and again after each restart; ``digital.tg`` isn't. It comes
    second because it may not follow a retune, and counts in DMR only: what it holds in other modes isn't known.
    """
    digital = info.get("digital")
    if mode != "DMR" or not isinstance(digital, dict):
        return ""
    number = str(digital.get("tg"))
    return number if DMR_TALKGROUP.fullmatch(number) else ""


def demo_start(bridge: dvswitch.Bridge, layout: dvswitch.Layout) -> dict[str, Any]:
    """Where a bridge starts in demo mode: on the first talkgroup of its first mode when dvswitch.ini lists its modes, as
    a running bridge is on one; any other untuned on DMR, as before (the stock demo's, which the file doesn't set up)."""
    rows = layout.talkgroups.get(bridge.modes[0], []) if bridge.modes else []
    if not rows:
        return {"mode": "DMR", "tune": "", "time": time.time()}
    return {"mode": bridge.modes[0], "tune": rows[0].target, "time": time.time()}


def card(status: dict[str, Any]) -> dict[str, Any]:
    """One bridge's entry, from its DVSwitch status: whether it answers, and while it does its mode and talkgroup.

    Analog_Bridge's error says where it looked on the host, so no page gets it here; the panel shows it.
    """
    if not status.get("online"):
        return {"online": False}
    return {"online": True, "mode": str(status.get("mode") or ""), "talkgroup": str(status.get("talkgroup") or "")}


def current(engine: Any) -> dict[str, dict[str, Any]]:
    """Every bridge's entry now."""
    found = {}
    for node in bridges(engine):
        try:
            found[node] = card(engine.dvswitch.status(node, talkgroup=True))
        except (dvswitch.DVSwitchError, OSError):  # the file changed under us; the next cycle reads it again
            continue
    return found


async def publish(engine: Any) -> None:
    """Send every page the bridges' entries when they changed, cut for those who may not see whether one answers."""
    tunes = current(engine)
    await engine.hub.publish_bridge_tunes(tunes, limited_view.public_bridge_tunes(tunes))
