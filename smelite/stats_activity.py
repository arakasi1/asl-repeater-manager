"""Fork feature (stats redesign, arakasi1/sm-elite#237): when the hubs talk, from the length kept for each QSO.

A year's heatmap is each hub's QSO minutes by weekday and hour, and the
summary line's busiest time is the weekday and part of the day with the most
QSO minutes over all the hubs. Both go by the site's clock: a QSO counts each
minute in the hour (and on the weekday) the wall clock showed then, so one that
runs past an hour or past midnight is split across them, and the hour the
clocks go back holds that hour twice over. A QSO counts from when it started,
so its minutes after the period's end are left out with the next period's.
"""

from __future__ import annotations

from datetime import datetime, tzinfo
from typing import Iterable

# Parts of the day by the hour each starts, on the site's clock.
PARTS = (("night", 0), ("morning", 6), ("afternoon", 12), ("evening", 18))

Heatmap = list[list[float]]


def heatmap(qsos: Iterable[tuple[float, float]], tz: tzinfo | None, until: float) -> Heatmap:
    """Minutes of ``qsos`` (when each started, seconds) by weekday (Monday first) and hour, up to ``until``.

    ``tz`` None is the system's zone.
    """
    minutes = [[0.0] * 24 for _ in range(7)]
    for opened, seconds in qsos:
        at, end = opened, min(opened + seconds, until)
        while at < end:
            wall = datetime.fromtimestamp(at, tz)
            # The next hour on the wall clock; stepping in epoch seconds keeps DST and the system zone right.
            into = wall.minute * 60 + wall.second + wall.microsecond / 1e6
            step = min(end, max(at - into + 3600, at + 1e-3))
            minutes[wall.weekday()][wall.hour] += (step - at) / 60
            at = step
    return minutes


def rounded(minutes: Heatmap) -> Heatmap:
    """The heatmap as the API sends it, to a tenth of a minute."""
    return [[round(value, 1) for value in hours] for hours in minutes]


def busiest(maps: Iterable[Heatmap]) -> dict | None:
    """``{"weekday", "part"}`` with the most minutes over all ``maps``, or None with none.

    A tie goes to the earlier weekday, then the earlier part of the day.
    """
    maps = list(maps)
    best, found = 0.0, None
    for weekday in range(7):
        for index, (part, first) in enumerate(PARTS):
            last = PARTS[index + 1][1] if index + 1 < len(PARTS) else 24
            total = sum(sum(grid[weekday][first:last]) for grid in maps)
            if total > best:
                best, found = total, {"weekday": weekday, "part": part}
    return found
