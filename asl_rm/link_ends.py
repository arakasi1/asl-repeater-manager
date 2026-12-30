"""When running scheduled links end, as pages count down to it (fork feature, #172).

Times go out as moments and in words on the dashboard's clock, since a browser may be in another zone. How long is
left isn't in it: that changes all the time, and pages are only told of changes, so they count by themselves.
"""

from __future__ import annotations

import math
from datetime import datetime, tzinfo
from typing import TYPE_CHECKING, Any

from .end_wait import EndWait, in_words, local
from .scheduled_links import ENDING, LEAVING, Run

if TYPE_CHECKING:
    from .scheduled_links_runner import ScheduledLinkRunner


def link_ends(runner: ScheduledLinkRunner, now: float) -> dict[str, dict[str, dict[str, Any]]]:
    """{node that was linked: {target: when that ends}}, for the links that ``link_names`` names."""
    found: dict[str, dict[str, dict[str, Any]]] = {}
    for run in runner.named_runs():
        latest = runner.latest_end(run, now)
        found.setdefault(run.node, {})[run.target] = {
            # The page has one word for the end going ahead, up to the link being gone.
            "phase": LEAVING if run.phase == ENDING else run.phase,
            "ends": run.ends,
            "ends_label": _clock(run.ends, runner.zone),
            "latest": latest,
            "latest_label": _clock(_whole_minute(latest), runner.zone, name_zone=False),
            "rule": _rule(run, latest, runner.wait, runner.zone),
        }
    return found


def _rule(run: Run, latest: float, wait: EndWait, zone: tzinfo | None) -> str:
    """What lets this run end, with the site's own settings."""
    if run.phase in (LEAVING, ENDING):
        return "Ending now, whatever is on the air."  # its pause has come, or someone ended it (#360)
    whatever = f"at {_clock(_whole_minute(latest), zone)} whatever is on the air."
    if latest <= run.ends:
        return f"Ends {whatever}"  # something else starts right then, so it waits for nothing
    parts = [f"Ends after {in_words(wait.pause)} with nobody keyed up"]
    if run.ends + wait.local_after < latest and local(run, wait.verbs) is not None:
        parts.append(f"after {in_words(wait.local_after)} only local key-ups count")
    return "; ".join([*parts, whatever])


def _whole_minute(stamp: float) -> float:
    """The latest end as a minute that isn't before it: the limit may be a fraction of one."""
    return math.ceil(stamp / 60) * 60.0


def _clock(stamp: float, zone: tzinfo | None, *, name_zone: bool = True) -> str:
    """"21:05 MST", as ``schedule.run_label`` says it without the day."""
    moment = datetime.fromtimestamp(stamp, zone).astimezone(zone)
    return f"{moment:%H:%M} {name_zone and moment.tzname() or ''}".rstrip()
