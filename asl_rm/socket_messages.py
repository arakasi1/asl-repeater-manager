"""The live connection's messages, each defined once: its name, who may get it, and how it is cut for one user.

``Hub`` (``monitor.py``) does the rest for every one of them: it keeps the value, sends it on change, replays it to a
page that connects, and forgets a page that left. A new message takes three things:

1. its rule in ``limited_view``, or ``everyone`` from there, said out loud;
2. its definition here, in ``MESSAGES``, where the replay goes in this order;
3. ``hub.tell(IT, value)`` where the value is made.

``snapshot``, ``voter``, ``heard``, ``rx_level`` and ``netmap`` aren't here: the hub has a method for each, since they go
by which nodes a page watches, or whether it has the map open, and share too little with these. Everyone on the live
connection may get them, the map where ``limited_view.may_see_map`` says so.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import KW_ONLY, dataclass, field
from typing import Any

from . import callsigns, limited_view


def always(kept: Any) -> Iterable[Any]:
    """Replay what is kept, an empty value too, so that a page drops what it had."""
    return [kept]


def unless_empty(kept: Any) -> Iterable[Any]:
    """Replay what is kept if there is any."""
    return [kept] if kept else []


@dataclass(frozen=True, eq=False)
class SocketMessage:
    """One kind of message on the live connection. Most need only a name and ``may_get``."""

    name: str
    _: KW_ONLY

    # Who may get it: a rule from limited_view, asked with the page's request as it connects and again at each send. It
    # has no default, so leaving it out is an error. A page it turned down as it connected gets the message only by
    # connecting again.
    may_get: Callable[[Any], bool]
    # Ask that rule only as the page connects: for one that can't change until the login ends, which closes the connection
    # (#323), and for one with a ``cut``, which has to go on after the rule fails to empty what the page shows.
    once: bool = False
    # What one user gets of it, from the page's request and what is kept: sent only when that part changed.
    cut: Callable[[Any, Any], Any] | None = None
    # What the pages that may not get it are sent in its place, from what is kept. This goes to everyone.
    others: Callable[[Any], Any] | None = None

    # What is kept before the first value; None for nothing to replay yet.
    start: Any = field(default_factory=dict)
    # A value is only what's new: what is kept once it is added to what was.
    add: Callable[[Any, Any], Any] | None = None
    # Send each value, changed or not.
    repeats: bool = False
    # The data of each message a replay sends, from what is kept.
    replay: Callable[[Any], Iterable[Any]] = always
    # Replay it ahead of the watched nodes' own messages.
    ahead: bool = False
    # Each value is one node's, for the pages watching it; None clears it.
    by_node: bool = False
    # Fields that go beside ``data``, each {} at first.
    beside: tuple[str, ...] = ()
    # Send the dashboard's clock with it as ``now``, which a page counts by. A change of that alone is none.
    timed: bool = False


def _add_names(kept: dict[str, dict], new: dict[str, dict]) -> dict[str, dict]:
    """The newest ``MAX_NAMES``: a name told again counts as new."""
    names = {**{key: name for key, name in kept.items() if key not in new}, **new}
    return dict(list(names.items())[-callsigns.MAX_NAMES:])


# The hubs each repeater is in.
NETWORK = SocketMessage("network", may_get=limited_view.everyone, start=None, repeats=True, ahead=True)
# Each hub's talkers and the repeaters needing a card.
NETWORK_VIEW = SocketMessage("network_view", may_get=limited_view.everyone, start=None, ahead=True)
# Today's counters for every node.
TODAY = SocketMessage("today", may_get=limited_view.everyone, start=None, ahead=True)
# Each bridge's mode and talkgroup (#228), and whether it answers for those who may know that.
BRIDGE_TUNES = SocketMessage("bridge_tunes", may_get=limited_view.may_see_bridge_status, others=limited_view.public_bridge_tunes,
                             replay=unless_empty, ahead=True)
# Each repeater's health dot.
REPEATER_HEALTH = SocketMessage("repeater_health", may_get=limited_view.may_see_host, once=True, by_node=True)
# Callsign names found so far.
NAMES = SocketMessage("names", may_get=limited_view.may_see_names, once=True, add=_add_names, repeats=True, replay=unless_empty)
# The links scheduled links made, {node: {far end: name}}, and when those end (#172).
LINK_NAMES = SocketMessage("link_names", may_get=limited_view.may_see_scheduled_links)
LINK_ENDS = SocketMessage("link_ends", may_get=limited_view.may_see_scheduled_links, timed=True)
# Each hub's next scheduled link, {hub: {name, start}}.
NEXT_LINKS = SocketMessage("next_links", may_get=limited_view.may_see_next_links)
# Each hub box's schedule line (#268), with each repeater's own beside it (#284).
HUB_SCHEDULE = SocketMessage("hub_schedule", may_get=limited_view.may_see_hub_schedule, beside=("nodes",), timed=True)
# What the open hubs' managers see of who brings what (#248).
OPEN_HUB_MARKS = SocketMessage("open_hub_marks", may_get=limited_view.may_see_open_hub_marks, once=True,
                               cut=limited_view.open_hub_marks_for)
# Each favorite's activity.
STATS = SocketMessage("stats", may_get=limited_view.may_see_favorites_activity, once=True, repeats=True,
                      add=lambda kept, new: {**kept, new["node"]: new}, replay=lambda kept: list(kept.values()))
# Failure flags (#143). Nothing is kept: the cut reads them, so ``Hub.cut_again`` sends them.
SCHEDULE_FLAGS = SocketMessage("schedule_flags", may_get=limited_view.may_see_schedule_flags, once=True,
                               cut=lambda request, _kept: limited_view.schedule_flags(request))

MESSAGES = (NETWORK, NETWORK_VIEW, TODAY, BRIDGE_TUNES, REPEATER_HEALTH, NAMES, LINK_NAMES, LINK_ENDS, NEXT_LINKS, HUB_SCHEDULE,
            OPEN_HUB_MARKS, STATS, SCHEDULE_FLAGS)
