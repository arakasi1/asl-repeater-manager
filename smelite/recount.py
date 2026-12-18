"""import-archive --recount (fork feature): past days' QSOs, hub figures and moments, counted again from Last heard.

Days counted before QSO lengths were kept have none to show, days from before
unanswered key-ups were counted have no figure for them, days from before
moments were kept have no marks on the Stats page's timeline, days counted while
kerchunks still kept a QSO going hold that older count, and days filled by
import-archive have node figures but no hub figures. ``plan_recount`` counts
each past day that still has Last heard rows again, the way the service
recounts today at startup (``DailyTotals.recount``), and replaces only the hub
and QSO figures, each QSO's length, the unanswered key-ups among them (those
of repeaters in no hub too) and the moments of those and of kerchunks
(arakasi1/sm-elite#236), noting the day as counted with them. A hub's key-ups and kerchunks are
hub figures: every transmission it heard directly. Node figures
(``NODE_METRICS`` on any other node, and a hub's own talk time; import-archive
took them from the full activity logs, which may hold more than Last heard),
transmitter time and sessions by class stay as stored, and so do the records of
nodes no longer in ``nodes.ini``. A day with no rows, or one ``[history] keep_days`` may have cut short, is left alone.

It runs inside import-archive's machinery (``archive.main``): the owner check,
and the data-folder lock, which a dry run takes shared so it may run beside
the service. Today is left to the service.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta, tzinfo
from pathlib import Path

from .archive import HISTORY_DB, TOTALS_DB, first_days, plural
from .config import Settings
from .history import HistoryStore
from .network import NetworkTracker
from .qsos import KERCHUNK, NO_REPLY, UNANSWERED, Lengths, Moment
from .shared_labels import display_labels
from .totals import (KEPT_ON_REBUILD, NODE_METRICS, DailyTotals, DayCount, TotalsStore, day_bounds, day_of, keeps,
                     rounded)

# Never replaced, but for a hub's key-ups and kerchunks (``totals.keeps``): the node figures, transmitter time and
# sessions by class.
KEPT = tuple(dict.fromkeys((*NODE_METRICS, *KEPT_ON_REBUILD)))

Values = dict[tuple[str, str], float]


@dataclass
class DayChange:
    """One day's new hub and QSO figures and moments, and the report's line for it."""

    day: str
    values: Values
    lengths: Lengths
    moments: frozenset[Moment]
    line: str


@dataclass
class RecountPlan:
    """The days recounted, those that change, and those left alone."""

    data_dir: Path
    hubs: list[str]
    # Judged on their own while in no hub, so a site without hubs still has their unanswered key-ups to recount.
    repeaters: list[str]
    watched: list[str]
    keep_days: int
    first: str = ""
    last: str = ""
    recounted: int = 0
    changes: list[DayChange] = field(default_factory=list)
    # Days with no Last heard rows, and days [history] keep_days may have cut short.
    empty: list[str] = field(default_factory=list)
    cut: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        report = ["Recount of QSOs, hub figures and timeline marks from Last heard:"]
        if not self.hubs and not self.repeaters:
            return report + ["  No hubs (no role = hub in nodes.ini), so there are no QSOs or hub figures to recount:"
                             " nothing changes."]
        if not self.first:
            return report + ["  No past days with Last heard rows: nothing changes."]
        report.append(f"  {self.first} to {self.last}; node figures, transmitter time and sessions by class are kept.")
        report += [f"  {change.line}" for change in self.changes]
        if not self.changes:
            report.append("  Nothing to change.")
        if self.empty:
            report.append(f"  Skipped, no Last heard rows (left as stored): {day_runs(self.empty)}.")
        if self.cut:
            report.append(f"  Skipped, may be cut short by [history] keep_days ({self.keep_days}) (left as stored):"
                          f" {day_runs(self.cut)}.")
        report.append(f"  {plural(self.recounted, 'day')} recounted, {plural(len(self.changes), 'day')} changed.")
        return report

    def apply(self) -> None:
        if not self.changes:
            return
        store = TotalsStore(self.data_dir / TOTALS_DB)
        try:
            for change in self.changes:
                store.replace_day(change.day, change.values, keep=KEPT, lengths=change.lengths, nodes=self.watched,
                                  hubs=self.hubs, unanswered=True, moments=change.moments)
        finally:
            store.close()


def plan_recount(settings: Settings, tz: tzinfo | None, first: str, last: str, now: float) -> RecountPlan:
    """Recount the past days from ``first`` to ``last`` (blank: every day Last heard holds, up to yesterday), reading
    the stores only."""
    network = NetworkTracker({node: settings.node_info(node) for node in settings.monitored_ids()})
    watched = settings.display_order()
    plan = RecountPlan(settings.data_dir, list(network.hubs), list(network.repeaters), watched, settings.history_days)
    heard = [day for node, day in first_days(settings.data_dir / HISTORY_DB, "heard", "started", tz).items()
             if node in watched]
    if not (plan.hubs or plan.repeaters) or not heard:
        return plan
    yesterday = (date.fromisoformat(day_of(now, tz)) - timedelta(days=1)).isoformat()
    low, high = first or min(heard), min(last or yesterday, yesterday)
    if low > high:
        return plan
    plan.first, plan.last = low, high
    days = days_between(low, high)
    # Pruning removes the rows older than keep_days, so a day starting before that may have lost its morning.
    horizon = now - settings.history_days * 86400
    plan.cut = [day for day in days if day_bounds(day, tz)[0] < horizon]
    days = [day for day in days if day not in plan.cut]
    if not days:
        return plan
    # Read only: no file, table or column is created (a dry run beside the service).
    history = HistoryStore(settings.data_dir / HISTORY_DB, settings.history_days, readonly=True)
    path = settings.data_dir / TOTALS_DB
    store = None
    try:
        if path.is_file():
            store = TotalsStore(path, readonly=True)
        totals = DailyTotals(
            store, watched, plan.hubs, tz, settings.kerchunk_seconds,
            repeaters=list(network.repeaters) if network.active else None,
            qso_quiet=settings.qso_quiet_seconds,
        )
        counted = totals.recount(history, days[0], days[-1])
        # A day from before unanswered key-ups were counted changes even when it turns out to have none.
        known = store.unanswered_days(days[0], days[-1]) if store is not None else set()
        # Likewise a day from before moments were kept: it gains its timeline marks, even none.
        with_moments = store.moment_days(days[0], days[-1]) if store is not None else set()
        for day in days:
            if day not in counted:
                plan.empty.append(day)
                continue
            plan.recounted += 1
            after = counted[day]
            before = _stored(store, day) if store is not None else DayCount({}, {})
            moments_kept = day in with_moments
            moments_change = not moments_kept or _mine(before.moments, watched) != _mine(after.moments, watched)
            if day not in known or moments_change or (_figures(before.values, before.lengths, watched, plan.hubs)
                                                       != _figures(after.values, after.lengths, watched, plan.hubs)):
                line = _line(settings, plan, day, before, after, day in known, moments_kept, moments_change)
                plan.changes.append(DayChange(day, after.values, after.lengths, after.moments, line))
    finally:
        history.close()
        if store is not None:
            store.close()
    return plan


def run_recount(plan: RecountPlan, dry_run: bool) -> int:
    """Print the plan, then stop (a dry run) or apply it; the exit code."""
    print("\n".join(plan.lines()))
    if dry_run:
        print("Dry run: nothing written.")
        return 0
    plan.apply()
    print("Recounted." if plan.changes else "Nothing changed.")
    return 0


def days_between(first: str, last: str) -> list[str]:
    """Every ISO day from ``first`` to ``last``, both included."""
    start, end = date.fromisoformat(first), date.fromisoformat(last)
    return [(start + timedelta(days=offset)).isoformat() for offset in range((end - start).days + 1)]


def day_runs(days: Sequence[str]) -> str:
    """Days as runs: ``2026-12-01 to 2026-12-03, 2026-12-05``."""
    runs: list[list[str]] = []
    for day in sorted(days):
        if runs and date.fromisoformat(day) - date.fromisoformat(runs[-1][-1]) == timedelta(days=1):
            runs[-1].append(day)
        else:
            runs.append([day])
    return ", ".join(run[0] if len(run) == 1 else f"{run[0]} to {run[-1]}" for run in runs)


def _stored(store: TotalsStore, day: str) -> DayCount:
    values: Values = {}
    for _day, node, metric, value in store.rows(day, day):
        values[(node, metric)] = value
    return DayCount(values, store.lengths(day), store.day_moments(day))


def _figures(values: Values, lengths: Lengths, watched: Sequence[str], hubs: Sequence[str]) -> tuple[dict, dict]:
    """What a recount replaces, rounded as the totals are read: the same figures counted twice compare equal."""
    mine = set(watched)
    daily = {key: rounded(key[1], value) for key, value in values.items()
             if key[0] in mine and not keeps(*key, KEPT, hubs)}
    return ({key: value for key, value in daily.items() if value},
            {key: round(seconds, 1) for key, seconds in lengths.items() if key[1] in mine and key[3] in mine})


def _mine(moments: frozenset[Moment], watched: Sequence[str]) -> frozenset[Moment]:
    """The moments a recount replaces (``TotalsStore.replace_day`` with ``nodes``): on a watched hub, or a watched
    repeater's in no hub."""
    mine = set(watched)
    return frozenset(moment for moment in moments if moment.hub in mine or (not moment.hub and moment.node in mine))


def _moment_counts(moments: frozenset[Moment]) -> str:
    """``2 no-replies, 1 kerchunk``."""
    replies = sum(1 for moment in moments if moment.kind == NO_REPLY)
    kerchunks = sum(1 for moment in moments if moment.kind == KERCHUNK)
    return f"{replies} {'no-reply' if replies == 1 else 'no-replies'}, {plural(kerchunks, 'kerchunk')}"


def _count(values: Values, node: str, metric: str) -> int:
    return int(round(values.get((node, metric), 0)))


def _summary(values: Values, hub: str, known: bool) -> str:
    """A hub's key-ups, kerchunks, QSOs and, where they were counted (``known``), unanswered key-ups."""
    figures = (("keyups", "key-up"), ("kerchunks", "kerchunk"), ("qsos", "QSO"))
    found = ", ".join(plural(_count(values, hub, metric), noun) for metric, noun in figures)
    return f"{found}, {_count(values, hub, UNANSWERED)} unanswered" if known else found


def _line(settings: Settings, plan: RecountPlan, day: str, before: DayCount, after: DayCount, known: bool,
          moments_kept: bool, moments_change: bool) -> str:
    """The report's line for a changed day. ``moments_kept``: whether the day was counted with its moments (its
    timeline marks) before; ``moments_change``: whether they change, always so for a day without them."""
    parts, shared = [], display_labels(settings)

    def name(node: str) -> str:
        return shared.get(node) or settings.node_info(node).label or node

    for hub in plan.hubs:
        was, now = _summary(before.values, hub, known), _summary(after.values, hub, True)
        if was != now:
            parts.append(f"{name(hub)}: {was} → {now}")
    for repeater in plan.repeaters:
        alone = _count(after.values, repeater, UNANSWERED)
        if alone != _count(before.values, repeater, UNANSWERED):
            parts.append(f"{name(repeater)}: {alone} unanswered in no hub")
    if moments_change:
        was, now = (_moment_counts(_mine(count.moments, plan.watched)) for count in (before, after))
        if not moments_kept:
            parts.append(f"timeline marks: none kept → {now}")
        elif was != now:
            parts.append(f"timeline marks: {was} → {now}")
        else:
            parts.append(f"timeline marks: {now}, at other times or from other nodes")
    if not parts:
        parts.append("QSO lengths, outside talkers or repeaters' QSOs change" if known else "0 unanswered key-ups")
    return f"{day} {'; '.join(parts)}"
