"""import-archive --tx (fork feature, arakasi1/sm-elite#90): transmitter time from the activity logs.

Each node folder's ``TXKEY,MAIN`` to ``TXUNKEY,MAIN`` (its own transmitter, keyed for any
reason) is added up by day into ``tx_seconds``, for the days and nodes that have none stored.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from .archive import (MAIN, TOTALS_DB, Context, Event, KeyupCounts, duration, plural, span_days,
                      unwatched_lines)
from .totals import TotalsStore

TX_METRIC = "tx_seconds"


def tx_keys(events: Iterable[Event], counts: KeyupCounts) -> Iterator[tuple[str, float, float]]:
    """Each node folder's own transmitter keys as (folder, started, ended), like ``local_keyups``.

    A STARTUP drops an open key, which has no logged end. A second TXKEY while keyed keeps the first.
    """
    open_: dict[str, Event] = {}
    for event in events:
        if event.name == "STARTUP":
            if open_.pop(event.folder, None) is not None:
                counts.restarted += 1
        elif event.name == "TXKEY" and event.value == MAIN:
            if event.folder in open_:
                counts.rekeyed += 1
            else:
                open_[event.folder] = event
        elif event.name == "TXUNKEY" and event.value == MAIN:
            began = open_.pop(event.folder, None)
            if began is None:
                counts.unkeyed += 1
                continue
            yield event.folder, began.when, max(began.when, event.when)
    counts.unfinished += len(open_)


def stored_days(path: Path) -> set[tuple[str, str]]:
    """Each (day, node) with transmitter time in the totals at ``path``.

    Read only, so a dry run may run beside the service: nothing is created, chmodded or migrated, and a store from an
    older version raises ValueError.
    """
    if not path.is_file():
        return set()
    store = TotalsStore(path, readonly=True)
    try:
        return {(day, node) for day, node, metric, _value in store.rows("", "9999-12-31") if metric == TX_METRIC}
    finally:
        store.close()


@dataclass
class TxPlan:
    """Transmitter time to add, by (day, node), and the days and keys left alone."""

    path: Path
    first: str = ""
    last: str = ""
    seconds: dict[tuple[str, str], float] = field(default_factory=dict)
    keys: Counter[tuple[str, str]] = field(default_factory=Counter)
    # Each node's days left alone, by why.
    stored: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    today: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    outside: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    unwatched: Counter[str] = field(default_factory=Counter)
    counts: KeyupCounts = field(default_factory=KeyupCounts)

    def lines(self) -> list[str]:
        """The report: each node's time to add by day, then the days, nodes and keys left alone."""
        found = ["Transmitter time:"]
        nodes = sorted({node for _day, node in self.seconds})
        for node in nodes:
            days = sorted(day for day, owner in self.seconds if owner == node)
            total = sum(self.seconds[(day, node)] for day in days)
            found.append(f"  {node}: {span_days(days)}: {duration(total)}")
            found += [f"    {day}: {duration(self.seconds[(day, node)])}"
                      f" ({plural(self.keys[(day, node)], 'key-up')})" for day in days]
        held = []
        for days, why in ((self.stored, "transmitter time already stored"), (self.today, "today, which the service counts"),
                          (self.outside, f"outside {self.first}..{self.last}")):
            held += [f"  {node}: {plural(len(mine), 'day')} left alone: {why}." for node, mine in sorted(days.items())]
        found += held
        if not nodes and not held:
            found.append("  Nothing to add.")
        return found + unwatched_lines(self.unwatched, "key-up") + self.counts.lines()

    def apply(self) -> None:
        """Add the planned transmitter time to the totals."""
        if not self.seconds:
            return
        store = TotalsStore(self.path)
        try:
            store.add({(day, node, TX_METRIC): value for (day, node), value in self.seconds.items()})
        finally:
            store.close()


def plan_tx(context: Context, events: Sequence[Event], first: str, last: str) -> TxPlan:
    """Each watched node's transmitter time by day, for days with none stored (``first``/``last`` blank: open).

    A key counts whole on the day it started, as the import's key-ups do. Never today: the service counts it.
    """
    plan = TxPlan(context.settings.data_dir / TOTALS_DB, first, last)
    watched = set(context.settings.monitored_ids())
    stored = stored_days(plan.path)
    seconds: dict[tuple[str, str], float] = defaultdict(float)
    for folder, started, ended in tx_keys(events, plan.counts):
        day = context.day(started)
        node = context.numbers.resolve(folder, day)
        if node not in watched:
            plan.unwatched[node] += 1
        elif (first and day < first) or (last and day > last):
            plan.outside[node].add(day)
        elif day >= context.today:
            plan.today[node].add(day)
        elif (day, node) in stored:
            plan.stored[node].add(day)
        else:
            seconds[(day, node)] += ended - started
            plan.keys[(day, node)] += 1
    # The store keeps no zero, so a day of zero-length keys would be planned again on every run.
    plan.seconds = {key: value for key, value in seconds.items() if value}
    return plan
