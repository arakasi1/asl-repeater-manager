"""import-archive --split (fork feature, arakasi1/sm-elite#90): a node that served as repeater and hub at once.

While a repeater R stands in as hub H, one node carries both, so its stored
days (imported under R's number, or recorded live as R) hold the hub's traffic
too. ``plan_split`` shares those days out the way live recording would have
kept a repeater sitting on its hub:

- Last heard: R's own receiver (source ``local``) stays, with a copy on H from
  R. R's other rows move to H, each leaving a row on R from H. Rows from R on
  other nodes become rows from H.
- Connection history: sessions on R move to H, and sessions on other nodes with
  R at the far end take H instead. The session counts by class follow them, as
  changes to the stored counts (a day whose sessions were pruned keeps its
  counts); R's key-ups, kerchunks, talk and air time stay as stored.

Moved rows and sessions keep their stored class: a split reads no allowlists,
so classing them again would turn every Member into a Visitor, and a hub and a
repeater give a third party's far end the same class anyway. A class is worked
out only where the far end becomes R or H, both ours.

Rows a split leaves behind (R's own receiver and its rows from H) are never
moved, so a second run finds nothing to do. It runs inside import-archive's
machinery (``archive.main``) on the rename's ``Stores`` connection: a dry run
reads only, a real run commits across the stores at once. H's hub figures,
QSOs and nets are left to ``--recount``, which the report names.
"""

from __future__ import annotations

import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field, fields
from datetime import date, timedelta, tzinfo
from pathlib import Path
from typing import NamedTuple

from .archive import HISTORY_DB, SESSIONS_DB, TOTALS_DB, SplitRange, Stores, describer, open_stores, plural
from .config import Settings
from .history import LOCAL
from .link_class import ClassRule
from .recount import day_runs, days_between
from .sessions import CLASS_METRICS
from .totals import day_bounds, day_of


@dataclass
class DayChanges:
    """What one day's split moves and adds."""

    moved: int = 0
    copied: int = 0
    from_hub: int = 0
    sessions: int = 0
    far_ends: int = 0

    def __bool__(self) -> bool:
        return any(getattr(self, each.name) for each in fields(self))

    def add(self, other: DayChanges) -> None:
        """Add ``other``'s changes to these."""
        for each in fields(self):
            setattr(self, each.name, getattr(self, each.name) + getattr(other, each.name))

    def text(self, hub: str, repeater: str) -> str:
        """The report's wording of these changes, ``; `` between them."""
        parts = []
        if self.moved:
            parts.append(f"{plural(self.moved, 'key-up')} move to {hub}, each leaving one from {hub} on {repeater}")
        if self.copied:
            parts.append(f"{plural(self.copied, 'key-up')} of {repeater}'s own receiver copied to {hub} as from"
                         f" {repeater}")
        if self.from_hub:
            parts.append(f"{plural(self.from_hub, 'key-up')} from {repeater} on other nodes now from {hub}")
        if self.sessions:
            parts.append(f"{plural(self.sessions, 'session')} move to {hub}")
        if self.far_ends:
            parts.append(f"{plural(self.far_ends, 'session')} of {repeater} linked into other nodes now with {hub}")
        return "; ".join(parts)


class HeardRow(NamedTuple):
    """A Last heard row a split adds, in the order of its INSERT."""

    node: str
    source: str
    desc: str
    started: float
    ended: float
    link_class: str


class FarEnd(NamedTuple):
    """A row whose far end becomes the hub: its new desc and class, and its id (the order of its UPDATE)."""

    desc: str
    link_class: str
    key: int


@dataclass
class SplitPlan:
    """The rows a split changes in each store, by id, and what the report says of them."""

    data_dir: Path
    hub: str
    repeater: str
    merge: bool
    today: str
    refusal: str = ""
    code: int = 0
    first: str = ""
    last: str = ""
    changes: dict[str, DayChanges] = field(default_factory=lambda: defaultdict(DayChanges))
    # Days with records of R, or of H as a split leaves them (see _survey), and every day of the range.
    held: set[str] = field(default_factory=set)
    days: list[str] = field(default_factory=list)
    existing: dict[str, int] = field(default_factory=dict)
    # Last heard: ids moving to the hub, rows to add, and rows from R on other nodes that become rows from the hub.
    moves: list[int] = field(default_factory=list)
    added: list[HeardRow] = field(default_factory=list)
    sources: list[FarEnd] = field(default_factory=list)
    # Connection history: ids moving to the hub, and far ends changing to the hub.
    session_moves: list[int] = field(default_factory=list)
    far_ends: list[FarEnd] = field(default_factory=list)
    # Session counts by class, (day, node, metric) -> change.
    counts: Counter[tuple[str, str, str]] = field(default_factory=Counter)

    @property
    def empty(self) -> bool:
        """Whether the split changes nothing."""
        return not any(self.changes.values())

    @property
    def clash(self) -> bool:
        """Whether the hub already holds records on the split's days."""
        return any(self.existing.values())

    def lines(self) -> list[str]:
        """The report: each day's changes, the days left alone, the total and the recount to run next."""
        if self.refusal:
            return []
        hub, repeater = self.hub, self.repeater
        found = [f"Splitting {repeater} into repeater {repeater} and hub {hub}"
                 + (f", {self.first} to {self.last}:" if self.first else ":")]
        if not self.first:
            return found + [f"  Nothing to split: no records of {repeater} on those days."]
        for day, change in sorted(self.changes.items()):
            if change:
                found.append(f"  {day}: {change.text(hub, repeater)}.")
        done = [day for day in self.days if day in self.held and not self.changes.get(day)]
        skipped = [day for day in self.days if day not in self.held and not self.changes.get(day)]
        if done:
            found.append(f"  Already split, nothing left to move: {day_runs(done)}.")
        if skipped:
            found.append(f"  Skipped, nothing on {repeater}: {day_runs(skipped)}.")
        if self.empty:
            found.append("  Nothing to change.")
            return found
        total = DayChanges()
        for change in self.changes.values():
            total.add(change)
        found.append(f"  Total: {total.text(hub, repeater)}.")
        found.append(f"  Session counts by class follow the sessions; {repeater}'s key-ups, kerchunks, talk and air"
                     " time are kept.")
        if self.clash:
            what = ", ".join(plural(count, name) for name, count in self.existing.items() if count)
            found.append(f"  {hub} already has records on these days: {what}.")
            if self.merge:
                found.append(f"  Merge: {repeater}'s share joins {hub}'s, and session counts are added to its own.")
        last = min(self.last, (date.fromisoformat(self.today) - timedelta(days=1)).isoformat())
        if self.first <= last:
            found.append(f"  Next: run import-archive --recount {self.first}..{last} for {hub}'s hub figures, QSOs"
                         " and nets on those days.")
        if self.last >= self.today:
            found.append("  Today is recounted by the service when it starts.")
        return found

    def apply(self) -> None:
        """Make the planned changes across the stores, in one transaction."""
        if self.empty:
            return
        stores = open_stores(self.data_dir, readonly=False)
        if stores is None:
            return
        db = stores.db
        try:
            with db:
                heard = stores.table(HISTORY_DB, "heard")
                if heard is not None:
                    db.executemany(f"UPDATE {heard} SET node = ? WHERE id = ?", [(self.hub, key) for key in self.moves])
                    db.executemany(f"INSERT INTO {heard} (node, source, desc, started, ended, class)"
                                   " VALUES (?, ?, ?, ?, ?, ?)", self.added)
                    db.executemany(f"UPDATE {heard} SET source = ?, desc = ?, class = ? WHERE id = ?",
                                   [(self.hub, *row) for row in self.sources])
                sessions = stores.table(SESSIONS_DB, "sessions")
                if sessions is not None:
                    db.executemany(f"UPDATE {sessions} SET node = ? WHERE id = ?",
                                   [(self.hub, key) for key in self.session_moves])
                    db.executemany(f"UPDATE {sessions} SET remote = ?, desc = ?, class = ? WHERE id = ?",
                                   [(self.hub, *row) for row in self.far_ends])
                daily = stores.table(TOTALS_DB, "daily")
                if daily is not None:
                    _change_counts(stores, daily, self.counts)
        finally:
            db.close()


def _change_counts(stores: Stores, daily: str, counts: Counter[tuple[str, str, str]]) -> None:
    """Add each change to the stored count; a count that reaches 0 or below goes, so none is ever negative."""
    for (day, node, metric), change in sorted(counts.items()):
        if change > 0:
            stores.db.execute(f"INSERT INTO {daily} (day, node, metric, value) VALUES (?, ?, ?, ?)"
                              " ON CONFLICT (day, node, metric) DO UPDATE SET value = value + excluded.value",
                              (day, node, metric, change))
        elif change < 0:
            stores.db.execute(f"UPDATE {daily} SET value = value + ? WHERE day = ? AND node = ? AND metric = ?",
                              (change, day, node, metric))
            stores.db.execute(f"DELETE FROM {daily} WHERE day = ? AND node = ? AND metric = ? AND value <= 0",
                              (day, node, metric))


def plan_split(settings: Settings, tz: tzinfo | None, rule: SplitRange, merge: bool, now: float) -> SplitPlan:
    """What a split of ``rule``'s days would move and add, reading the stores only."""
    hub, repeater = rule.hub, rule.repeater
    plan = SplitPlan(settings.data_dir, hub, repeater, merge, day_of(now, tz))
    if not rule.first and not rule.last:
        plan.refusal, plan.code = ("--split H=R,FROM..TO: give the days (a split of every day would empty the"
                                   " repeater)"), 2
        return plan
    roles = settings.node_info(hub).role, settings.node_info(repeater).role
    if roles != ("hub", "repeater"):
        plan.refusal, plan.code = (
            f"--split {hub}={repeater} takes the hub first: {hub} must have role = hub and {repeater} role = repeater"
            f" in nodes.ini ({hub} has {roles[0] or 'no role'}, {repeater} {roles[1] or 'no role'})"), 1
        return plan
    stores = open_stores(settings.data_dir, readonly=True)
    if stores is None:
        return plan
    try:
        _survey(stores, plan, settings, tz, rule)
    finally:
        stores.db.close()
    return plan


def _survey(stores: Stores, plan: SplitPlan, settings: Settings, tz: tzinfo | None, rule: SplitRange) -> None:
    hub, repeater = plan.hub, plan.repeater
    low = day_bounds(rule.first, tz)[0] if rule.first else float("-inf")
    high = day_bounds(rule.last, tz)[1] if rule.last else float("inf")
    db = stores.db
    heard = stores.table(HISTORY_DB, "heard")
    sessions = stores.table(SESSIONS_DB, "sessions")

    def rows(table: str | None, query: str, *params: str | float) -> list[tuple]:
        """``query``'s rows, ``{}`` standing for ``table``; none when the store has no such table."""
        return db.execute(query.format(table), params).fetchall() if table else []

    on_repeater = rows(heard, "SELECT id, source, desc, started, ended, class FROM {}"
                       " WHERE node = ? AND started >= ? AND started < ?", repeater, low, high)
    elsewhere = rows(heard, "SELECT id, node, started FROM {} WHERE source = ? AND node NOT IN (?, ?)"
                     " AND started >= ? AND started < ?", repeater, repeater, hub, low, high)
    linked = rows(sessions, "SELECT id, remote, class, connected FROM {}"
                  " WHERE node = ? AND connected >= ? AND connected < ?", repeater, low, high)
    into = rows(sessions, "SELECT id, node, class, direction, connected FROM {}"
                " WHERE remote = ? AND node NOT IN (?, ?) AND connected >= ? AND connected < ?",
                repeater, repeater, hub, low, high)
    when = ([row[3] for row in on_repeater] + [row[2] for row in elsewhere] + [row[3] for row in linked]
            + [row[4] for row in into])
    if not when and not (rule.first and rule.last):
        return
    plan.first = rule.first or day_of(min(when), tz)
    plan.last = rule.last or day_of(max(when), tz)
    plan.days = days_between(plan.first, plan.last)
    # From here on, the days the plan covers (an open end now stops at R's first or last record).
    low = day_bounds(plan.first, tz)[0]
    high = day_bounds(plan.last, tz)[1]
    rule_for = ClassRule.for_site(settings)
    describe = describer(settings)
    hub_desc, repeater_desc = describe(hub), describe(repeater)
    copied = set(rows(heard, "SELECT started, ended FROM {} WHERE node = ? AND source = ? AND started >= ?"
                      " AND started < ?", hub, repeater, low, high))
    for key, source, _desc, started, ended, _class in on_repeater:
        day = day_of(started, tz)
        plan.held.add(day)
        if source == hub:
            continue  # left by a split already
        if source == LOCAL:
            if (started, ended) not in copied:
                plan.added.append(HeardRow(hub, repeater, repeater_desc, started, ended,
                                           rule_for.classify(hub, repeater, "")))
                plan.changes[day].copied += 1
            continue
        plan.moves.append(key)
        plan.added.append(HeardRow(repeater, hub, hub_desc, started, ended, rule_for.classify(repeater, hub, "")))
        plan.changes[day].moved += 1
    for key, node, started in elsewhere:
        plan.sources.append(FarEnd(hub_desc, rule_for.classify(node, hub, ""), key))
        plan.changes[day_of(started, tz)].from_hub += 1
    for key, remote, cls, connected in linked:
        day = day_of(connected, tz)
        plan.held.add(day)
        if remote == hub:
            continue  # the link between the two stays where it is
        plan.session_moves.append(key)
        plan.changes[day].sessions += 1
        metric = CLASS_METRICS.get(cls)
        if metric:
            plan.counts[(day, repeater, metric)] -= 1
            plan.counts[(day, hub, metric)] += 1
    for key, node, cls, direction, connected in into:
        day = day_of(connected, tz)
        now_class = rule_for.classify(node, hub, direction)
        plan.far_ends.append(FarEnd(hub_desc, now_class, key))
        plan.changes[day].far_ends += 1
        if now_class != cls:
            for name, change in ((cls, -1), (now_class, 1)):
                if name in CLASS_METRICS:
                    plan.counts[(day, node, CLASS_METRICS[name])] += change
    # A day with nothing left to change is already split when it holds R's records (above) or what a split leaves of
    # H: rows from H on other nodes, sessions with H at the far end, and sessions on H. H's own live records look the
    # same, so a day H recorded with nothing of R's is named already split too.
    traces = (rows(heard, "SELECT started FROM {} WHERE source = ? AND node <> ? AND started >= ? AND started < ?",
                   hub, repeater, low, high)
              + rows(sessions, "SELECT connected FROM {} WHERE (node = ? OR remote = ?) AND connected >= ?"
                     " AND connected < ?", hub, hub, low, high))
    plan.held.update(day_of(started, tz) for (started,) in traces)
    # What the hub already holds on those days, for the clash check.
    if heard:
        plan.existing["key-up"] = stores.count(heard, "node = ? AND started >= ? AND started < ?", hub, low, high)
    if sessions:
        plan.existing["session"] = stores.count(sessions, "node = ? AND connected >= ? AND connected < ?",
                                                hub, low, high)
    daily = stores.table(TOTALS_DB, "daily")
    if daily:
        plan.existing["daily value"] = stores.count(daily, "node = ? AND day >= ? AND day <= ?",
                                                    hub, plan.first, plan.last)


def run_split(plan: SplitPlan, dry_run: bool) -> int:
    """Print the plan, then refuse, stop (a dry run) or apply it; the exit code."""
    if plan.refusal:
        print(plan.refusal, file=sys.stderr)
        return plan.code
    print("\n".join(plan.lines()))
    if plan.empty:
        return 0
    if plan.clash and not plan.merge:
        print(f"{plan.hub} already has records on those days: give --merge to add {plan.repeater}'s share to them",
              file=sys.stderr)
        return 1
    if dry_run:
        print("Dry run: nothing written.")
        return 0
    plan.apply()
    print("Split.")
    return 0
