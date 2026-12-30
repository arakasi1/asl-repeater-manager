"""The schedule line in each hub box (fork feature, #268): what is on now on each hub and what is up next.

On a site with node roles and the map on, each hub box says "On now" while a scheduled link involving the hub is under
way and "Up next" otherwise (spec #263), and the line opens the hub's agenda: every start in the next 7
days, by day (#269). Which hubs a scheduled link is on follows the Next line's rule
(``next_on_hubs``): the hub a node is brought into and the hub that dials out, so a hub-to-hub link is on both. What is
on now comes from the runs, never the clock, so a run that waits for a pause before it ends is on until it has ended.
The caller leaves out one whose node is off its target (``ScheduledLinkRunner.has_moved``, #363).

A repeater's card has a line of its own (#284): what is on now and next for the node a scheduled link
moves, where that isn't a hub (``moving``), since a hub has its box. A bridge's card has none.

``limited_view.public_hub_schedule`` and ``public_node_schedule`` make the ``hub_schedule`` message from what these find,
with only what everyone may know.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from datetime import datetime, timedelta, tzinfo
from typing import NamedTuple

from .schedule import DAY_NAMES
from .scheduled_links import ENDING, LOCAL_WAIT, STARTING, WAITING, Run, ScheduledLink
from .scheduled_links_runner import LATE_START, ON_TARGET

# How far ahead the line and the agenda look (#269).
AHEAD = 7 * 86400
# The most starts each hub's week lists: the message goes to visitors too, so its size is bounded whatever is set up
# (CODING_STANDARDS.md, "Bounded work on public endpoints"). A busy hub's week is well under it.
MAX_UPCOMING = 50
# A run whose node is on the target, the end that goes ahead included; not one still starting or undoing a failed start.
UNDER_WAY = (*ON_TARGET, ENDING)


class OnNow(NamedTuple):
    """The run under way on a hub, and whether its end waits for a pause."""

    run: Run
    waiting: bool


class Start(NamedTuple):
    """A start on a hub: when it begins and ends, and its scheduled link."""

    begins: float
    ends: float
    link: ScheduledLink


def lines_of(node: str, target: str, hubs: Collection[str], moving: bool = False) -> set[str]:
    """Whose lines a link between these is on: the hubs at either end, or with ``moving`` the node it moves, where that
    isn't a hub (#284)."""
    return {node} - set(hubs) if moving else {node, target} & set(hubs)


def on_now(runs: Iterable[Run], hubs: Collection[str], moving: bool = False) -> dict[str, OnNow]:
    """The run under way on each hub, and whether its end waits for a pause; hubs with none left out. With ``moving``,
    on each node a run moves that isn't a hub (``lines_of``).

    Of several (an event of several links), the one that ends last, then the first by name: the hub is in use until
    then. It waits while any run of that name on the hub does.
    """
    by_hub: dict[str, list[Run]] = {}
    for run in runs:
        if run.phase in UNDER_WAY:
            for hub in lines_of(run.node, run.target, hubs, moving):
                by_hub.setdefault(hub, []).append(run)
    chosen = {}
    for hub, under_way in by_hub.items():
        run = min(under_way, key=lambda item: (-item.ends, item.name))
        waiting = any(item.name == run.name and item.phase in (WAITING, LOCAL_WAIT) for item in under_way)
        chosen[hub] = OnNow(run, waiting)
    return chosen


def behind_on_now(runs: Iterable[Run], hub: str, hubs: Collection[str]) -> list[Run]:
    """Every run on ``hub`` with the name that its line says is on now, one still starting included; none when nothing is.
    What End now in the agenda is about (#361)."""
    here = [run for run in runs if hub in lines_of(run.node, run.target, hubs)]
    shown = on_now(here, hubs).get(hub)
    return [run for run in here if run.name == shown.run.name] if shown else []


def up_next(links: Iterable[ScheduledLink], runs: Iterable[Run], hubs: Collection[str], now: float,
            zone: tzinfo | None = None, moving: bool = False) -> dict[str, list[Start]]:
    """Each start on each hub within the week, soonest first; hubs with none left out. With ``moving``, on each node a
    link moves that isn't a hub (``lines_of``).

    Which hubs follows the Next line's rule (``next_on_hubs``), paused ones left out, for every start, not just the
    first. A start stays up next until its run is on the target (``on_now``), so the line says it is starting rather
    than jumping to next week: from its time while the runner has yet to make it (a hub may keep it waiting until
    ``LATE_START``, or an outside link a bridge's until its window closes, #320), and while its run is starting, paused or not, as on now follows a run. A start that fails is
    neither. An event of several links (one name at one time) is one entry, the link that ends last, so that the hub is
    in use until then; of two names at one time, the first by name first. The first ``MAX_UPCOMING`` of them.
    """
    runs = list(runs)
    hubs = set(hubs)
    # A start whose event is on already is on now, not up next as well.
    on_already = {(hub, run.name, run.started)
                  for run in runs if run.phase in UNDER_WAY for hub in {run.node, run.target}}
    by_id = {link.id: link for link in links}
    by_hub: dict[str, list[Start]] = {}

    def add(begins: float, link: ScheduledLink) -> None:
        ends = link.ends_after(begins, zone)
        for hub in lines_of(link.node, link.target, hubs, moving):
            if (hub, link.name, begins) not in on_already:
                by_hub.setdefault(hub, []).append(Start(begins, ends, link))

    for link in by_id.values():
        if link.enabled:
            # From where the runner has got to with it, as its own ticks read that, but not a start it is too late for.
            dealt_with = now if link.checked is None else min(now, link.checked)
            for begins in link.starts(max(dealt_with, now - LATE_START), now + AHEAD, zone):
                if begins != link.waits:
                    add(begins, link)
            if link.waiting and link.ends_after(link.waits, zone) > now:
                add(link.waits, link)
    for run in runs:
        if run.phase == STARTING and run.ends > now and (link := by_id.get(run.link_id)) is not None:
            add(run.started, link)
    listed = {}
    for hub, starts in by_hub.items():
        events: dict[tuple[float, str], Start] = {}
        for start in sorted(starts, key=lambda start: (start.begins, start.link.name, -start.ends)):
            events.setdefault((start.begins, start.link.name), start)  # an event's, the one that ends last
        listed[hub] = list(events.values())[:MAX_UPCOMING]
    return listed


def clock_label(stamp: float, zone: tzinfo | None = None) -> str:
    """"19:45", the page's 24-hour clock; the zone's name is left off to keep the narrow box's line short."""
    moment = datetime.fromtimestamp(stamp, zone).astimezone(zone)
    return f"{moment:%H:%M}"


def day_label(stamp: float, zone: tzinfo | None = None) -> str:
    """"Sun 19:45": within the week the day's name says which day."""
    moment = datetime.fromtimestamp(stamp, zone).astimezone(zone)
    return f"{DAY_NAMES[moment.weekday()]} {clock_label(stamp, zone)}"


def agenda_day(stamp: float, now: float, zone: tzinfo | None = None) -> str:
    """The agenda's heading for the day of ``stamp`` (#269): "Today", "Tomorrow" or "Wed Dec 23", on the
    dashboard's clock. So the message changes as the day turns, and goes out again then."""
    day = datetime.fromtimestamp(stamp, zone).date()
    today = datetime.fromtimestamp(now, zone).date()
    if day == today:
        return "Today"
    if day == today + timedelta(days=1):
        return "Tomorrow"
    return f"{DAY_NAMES[day.weekday()]} {day:%b} {day.day}"
