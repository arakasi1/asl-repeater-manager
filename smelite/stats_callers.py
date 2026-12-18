"""Fork feature (stats redesign, arakasi1/sm-elite#238): the Stats page summary's outside callers.

How many different outside nodes and callsigns connected to the hubs (every
node, on a site without hubs) in a period, from connection history, and how
far back that history reaches. Sessions count on the moment they connected,
as the talkers list counts them, whether or not anyone talked.

Connection history keeps a session until ``keep_days`` after it ends, and
keeps open ones, so one long-lived link can be far older than everything else
it holds. Every session that connected after ``now - keep_days`` is still
there, though, so history is whole from the later of that and the oldest
session kept. An empty store holds nothing yet: history starts now.
"""

from __future__ import annotations

import time
from datetime import date, datetime
from typing import TYPE_CHECKING, Sequence

from .totals import day_bounds

if TYPE_CHECKING:
    from .monitor import Engine


def outside_callers(engine: Engine, first: date, last: date, before: tuple[date, date],
                    classes: Sequence[str]) -> dict | None:
    """``{"count", "previous", "since"}`` for ``first``-``last``; None with connection history off.

    ``previous`` (the count for ``before``) is None unless history covers all
    of it; ``since`` is the day history starts when that is after ``first``.
    """
    if engine.sessions is None:
        return None
    daily, store = engine.daily, engine.session_store
    now = time.time()
    oldest = store.earliest()
    starts = max(now if oldest is None else oldest, now - store.keep_days * 86400)
    nodes = list(daily.hubs or daily.watched)

    def window(span: tuple[date, date]) -> tuple[float, float]:
        return day_bounds(span[0].isoformat(), daily.tz)[0], day_bounds(span[1].isoformat(), daily.tz)[1]

    since, until = window((first, last))
    earlier, later = window(before)
    return {
        "count": store.callers(nodes, since, until, classes),
        "previous": store.callers(nodes, earlier, later, classes) if starts <= earlier else None,
        "since": datetime.fromtimestamp(starts, daily.tz).date().isoformat() if starts > since else None,
    }
