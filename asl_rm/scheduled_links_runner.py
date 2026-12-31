"""The scheduled link runner (fork feature, #148): starts and ends scheduled links on time.

``tick(now)`` does everything. The engine calls it every 10 s and doesn't
wait for it: a tick returns when the work it started is done, which for a link
that won't come up is 12 s or more, and a tick meanwhile leaves that work alone.
The Schedule dialog's actions only wait for it (``make_way``), and pages are told
what it linked (``link_names``).

**The start** is a Link to (verbs.py): the new link is confirmed before
the old ones are dropped (ADR 0002), so a start that fails leaves the node where
it was. A node already on the target is sent nothing, and the end leaves its link.
An old link that can't be dropped is tried again each tick for as long as the
node is on the target, since meanwhile it bridges two hubs.

What fails only because a node couldn't be read, or the command never reached
it, is tried again each tick until ``LATE_START``. Nothing is saved until the
first command is about to be sent.

**A silent hub** never costs a start, and never leaves a bridge behind. While the
node shows no hub it is in, it may be in one that isn't answering. That hub is
waited for up to ``SILENT_WAIT`` seconds, unless it didn't have the node when it
was last read. Then the start goes ahead and the run keeps the hub
(``Run.unread``). Once that hub answers and has the node, its link is an old one
that is still to be dropped, unless someone made it on the dashboard since.

**A start on a node whose earlier run isn't over** takes that one's place when its
scheduled link has gone: the links it still had to make come back at the end of
the new run, unless someone has moved the node since. When the earlier target is a
hub that isn't answering, it may still have the node. The new run keeps that hub
too, and goes on watching it after its own end (``WATCHING``) until the link is
gone, for ``GIVE_UP`` seconds at most. That holds up no other start.

**The end** waits for a pause in the traffic first (end_wait.py). Then, if the node
is still on the target, it goes the other way round: it drops the scheduled link
first and then makes the old ones again. Confirming them first would put the node
in two hubs at once, or bridge an outside net into the hub, for as long as an old
link takes; and one that won't come up must not keep the node on the target. So
the node is alone for a moment. That cuts nobody off from control: a repeater
with ``control = direct`` is commanded over its own AMI login, not over its links,
and a hub keeps the repeaters and callers in it. An old link that doesn't come up
is left trying (a permanent one is redialed) and reported. ADR 0006 says why.

**An end by hand** (``end_now``, #360) is that same end begun early. It moves the run's end time to now and saves that it
goes ahead, in place of the wait; from there on every step is the one above, so whatever goes by the end time or the
phase needs no case for it, and a restart carries on.

**An end moved by hand** (``change_end``, #366), sooner or later, is saved in the run too, never in the scheduled link. The
run is linked until then, whatever wait had begun, and all that goes by its end time follows, the limit included. It can't
be moved past what would have forced it (``_forcing``), so nothing that is set up is kept from starting.

**Only unlink** (``unlink``, #362) is someone's Remove or Disconnect of the link a run made, who was asked and wants nothing put
back. Before its drop is sent, the run is saved as one that is ending with no old links and no alerts, so a restart finishes
just that; once the link has gone the run is over, and a drop that failed leaves it as it was.

**What a person did stands.** Each link the run drops is noted as gone once it was
seen gone, the scheduled one too, so one that is there after that is someone
else's and isn't dropped. A node that someone moved elsewhere is left there. A
link has left only when every read for a few seconds says so, from both of its
ends (``Verbs.has_left``).

**Bridges** leave a hub that links out (bridge_watch.py) unless the run keeps them
in (#319): the start then saves a choice for each one its link would take out, or
keeps out already, that the owner may choose for. The watcher ends it with the link.
One that comes into a hub the link reaches while that run is in progress, by its own
scheduled link or going home from one, gets the choice then, saved before it dials:
the run keeps what outside links it brought there (``Run.brings``, ``_kept_by_hubs``).

**A bridge** goes into one of our hubs only (#320), and into one that links out
only when someone chose that (ADR 0007), a hub's run that keeps bridges in included.
So with a target that does, its start waits (``KeptOut``): the bridge stays where it
is, the start is saved as waiting (``ScheduledLink.waits``), and it isn't too late
until its window closes. An edit that leaves that start in place leaves it waiting.
When someone has put the bridge on the target meanwhile, the end leaves it there. One
that leaves the target for an outside link during the window wasn't moved by hand: the
watcher has its drop and brings it back, and the end forgets that drop and sends it
home all the same. Home is the hub it was in, or was to go back to. While that one
links out, going home is a saved drop too, and the watcher brings it there.

**A bridge's run can keep it in** (#321): it joins a target that links out, and stays there
for whatever outside link reaches it, until the end drops it. No choice is saved for that:
the run itself says so (``ScheduledLinkStore.window_hubs``), and it is saved before the bridge
dials. When the bridge is out of the target itself, the start is over with the run saved:
the watcher then brings it back, and the end leaves it there, by the usual rule.

**Restarts.** A run's phase and dropped links are saved before the commands they
stand for are sent, and every step first reads the links that are there. So a run
cut short between any two commands carries on from what it finds. An end that
can't be done, because a node isn't answering or refuses, is tried again each
tick for ``GIVE_UP`` seconds.

A scheduled link runs with its owner's rights as they are when it starts. The end
doesn't ask: whoever lost them since, the node still has to be put back.

**Alerts** (link_alerts.py, link_alert_player.py) never decide whether a link is
made or dropped. The warning before a start is work of its own, which is over
before the start or isn't played. At the end only two things wait for one, at
most ``END_ALERT`` seconds and its length: the drop, for a repeater's warning,
and putting a hub's old links back, for its confirmation, as they may lead to an
outside node. A repeater's confirmation waits apart. What was played isn't
played again after a restart: a warning is saved before it is sent, and those of
the end only follow a step that is done once.
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Coroutine, Iterable, Iterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import tzinfo
from typing import Any, NamedTuple

from .actions import DONE, FAILED, REFUSED
from .ami import AmiError
from .end_wait import BEFORE_END, CLEAR_BEFORE, EndWait
from .link_alert_player import AHEAD, LINKS, LOCAL, Alert, AlertPlayer, Broken, Skip, wanted
from .link_alerts import AFTER, ALERTS, BEFORE, GOING_BACK, OFF, STANDARD, TEXT, TITLES, AlertWords, Say, alerts_of
from .schedule import ACTIONS, LINK_ACTIONS, VERB_ACTIONS, Job, local_minute, next_shown, run_label
from .schedule_verbs import IN_PLACE
from .scheduled_links import (
    ENDING, LEAVING, LINKED, STARTING, UNDOING, WAITING, WATCHING, BridgeDrop, BridgeKeep, Dropped, Run, ScheduledLink,
    ScheduledLinkStore, seats, starts_during,
)
from .network import is_established
from .sounds import SoundError
from .verbs import (
    BUSY_SECONDS, Answer, Asks, Change, KeptOut, Link, Outcome, TakenOut, Unread, VerbBusy, VerbError, Verbs, Verdict,
    listed,
)

log = logging.getLogger("asl_rm")

# A start found later than this was missed, not slow: a restart takes less.
LATE_START = 120.0
# How long a start waits for a hub that the node may be in. Well under LATE_START, so that it can still be tried again.
SILENT_WAIT = 90.0
# How long such a hub has to answer without showing the node before it is taken not to have it: one that has just
# started may still be about to dial.
HUB_SETTLES = 60.0
# How long, and how often at least, an old link that was taken but isn't even being dialed is made again, before someone
# has to look at it.
UNDIALED = 5 * 60.0
UNDIALED_TRIES = 5
# How long the end of a run keeps being tried while a node isn't answering or refuses. Under a day, so a daily one isn't held up.
GIVE_UP = 12 * 3600.0
# How long End now and Change end wait for a tick that is working on the run just then.
END_NOW_WAIT = 10.0
# How far ahead a run's end can be moved: enough for a net that runs late, and not for a typing mistake to hold a hub a day.
END_AHEAD_HOURS = 12
# How long a scheduled action waits for an end due in the same minute on its nodes, when that one takes its time.
MAKE_WAY = 30.0
# How long the end of a run waits for an alert to be ready and its node unkeyed, so that a drop isn't held up for long.
END_ALERT = 30.0
# How long an old link that is made again is waited for while its node can't be read.
END_PATIENCE = 30.0
# How long a repeater's confirmation waits for that after its links were put back. Later than this it is no news.
AFTER_ALERT = 60.0
# How long before whatever starts next on its nodes an alert at the end is over: what is left to drop and make takes a while.
END_ROOM = 30.0
# The longest that a warning waits for its node to be unkeyed, however early it was due.
WARNING_WAIT = 300.0
# How often it is asked whether an alert that keeps a scheduled message waiting still applies: that reads several nodes.
ASK_AGAIN = 10.0
# The scheduled actions that change links. A sound or a command is no reason to cut a conversation short.
LINKING = LINK_ACTIONS | VERB_ACTIONS | {"disconnect_all"}
# The phases in which the node is still on the target.
ON_TARGET = (LINKED, WAITING, LEAVING)

UNEXPECTED = "an unexpected error, see the service's log"

START, WAIT, END, RESTORE = "scheduled link start", "scheduled link wait", "scheduled link end", "scheduled link restore"
ALERT, START_WAIT = "scheduled link alert", "scheduled link start wait"


class _Telling:
    """An alert that is to play now, ``of`` a scheduled link or its run, until it is over or given up.

    It may wait for minutes for its node to be unkeyed, and only then does ``AlertPlayer`` ask whether it still applies.
    Meanwhile it is ``moot`` when it doesn't, as when somebody has linked the node already, and keeps no message waiting.
    It still plays if that changes in its time. That is only looked into while a message is ``kept`` waiting.
    """

    def __init__(self, of: ScheduledLink | Run):
        self.of = of
        self.moot = False
        self.kept = asyncio.Event()

    async def watch(self, still: Callable[[], Awaitable[str]]) -> None:
        """Keep ``moot`` true to what ``still`` says (``AlertPlayer.play``) for as long as messages ask."""
        try:
            while True:
                await self.kept.wait()
                self.kept.clear()
                self.moot = bool(await still())
                await asyncio.sleep(ASK_AGAIN)
                self.moot = self.moot and self.kept.is_set()  # nobody asked, so it is out of date when the next one does
        except Exception:
            self.moot = False
            log.exception("scheduled links: could not tell whether an alert of %s applies", self.of.name)


class _LeftAlone(Exception):
    """A link isn't made or dropped after all, because of what someone else did; says what."""


class _NotYet(Exception):
    """A start can't be made now, but perhaps in a moment; says why."""


class _BackLater(Exception):
    """A bridge isn't dialed home now: an outside link keeps it out of that hub, so the bridge watcher returns it.

    ``drop`` is what the watcher does that by, still to be saved, or None when it has one. ``keeps`` are the choices it
    then finds the bridge kept in for, to be saved with it."""

    def __init__(self, why: str, drop: BridgeDrop | None, keeps: Collection[BridgeKeep]):
        super().__init__(why)
        self.drop = drop
        self.keeps = keeps


class EndRefused(VerbError):
    """This ``run`` can't have its end changed, or not to that time; says why, without naming the run's node."""

    def __init__(self, run: Run, why: str):
        super().__init__(why)
        self.run = run


class Upcoming(NamedTuple):
    """Something that starts ``at`` a time, or has to be over by then, and ``what`` in words. ``starts`` are the words
    without the time, to begin a sentence with, and ``link`` the scheduled link that it is, if it is one."""

    at: float = math.inf
    what: str = ""
    starts: str = ""
    link: ScheduledLink | None = None


class ScheduledLinkRunner:
    """Carries out the scheduled links in ``store`` through ``verbs``.

    ``barred`` says why an owner may not act on some nodes now, ``record`` writes
    the action log and ``flag`` raises the ⚠ on a node (``Engine.owner_barred``,
    ``record`` and ``flag_failure``). ``changed`` is called whenever a run starts,
    moves on or ends, and ``dropped`` as the link a run made is dropped. ``waited`` is
    called as a run's end begins to wait or goes ahead, or was moved. ``wait``
    decides when an end goes ahead, and ``actions`` are the Schedule dialog's,
    which an end makes way for. ``alerts`` plays what it says on the air, the
    warning of a start ``lead`` seconds before it, and ``words`` puts it in words.
    ``apart`` starts work that nobody waits for: an end by hand.
    """

    def __init__(self, store: ScheduledLinkStore, verbs: Verbs, *, barred: Callable[[str, Iterable[str]], str],
                 record: Callable[..., None], flag: Callable[[str, str, float], Awaitable[None]],
                 changed: Callable[[], Awaitable[None]], wait: EndWait, actions: Callable[[], Iterable[Job]],
                 alerts: AlertPlayer, words: AlertWords, lead: float,
                 dropped: Callable[[Run], None] = lambda run: None,
                 waited: Callable[[], None] = lambda: None,
                 apart: Callable[[Coroutine[Any, Any, None]], None],
                 zone: tzinfo | None = None):
        self.store = store
        self.verbs = verbs
        self.barred = barred
        self.record = record
        self.flag = flag
        self.changed = changed
        self.wait = wait
        self.actions = actions
        self.dropped = dropped
        self.waited = waited
        self.apart = apart
        self.alerts = alerts
        self.words = words
        self.lead = lead
        self.zone = zone
        # Whether an end is waiting or near, so every hub and repeater must be polled, page open or not.
        self.listening = False
        # Starts ("link", id) and runs ("run", id) a tick is working on.
        self._working: set[tuple[str, int]] = set()
        # The ends by hand that are going on, by run.
        self._by_hand: dict[int, tuple[Run, asyncio.Task[None]]] = {}
        # Why a start that is due hasn't happened yet, by scheduled link.
        self._waiting: dict[int, str] = {}
        # When each run's link was dropped, and the confirmations that its tick waits for after everything else.
        self._left: dict[int, float] = {}
        self._confirming: list[asyncio.Task[None]] = []
        # The alerts that are to play now, by what they are of (``Alert.of``), until they are over or given up.
        self._telling: dict[tuple[str, int, str], _Telling] = {}
        # What has been told already and stays true until someone does something about it.
        self._told_once: set[tuple[str, int]] = set()
        # Since when a hub that a run couldn't read answers without showing its node, by run and hub.
        self._since: dict[tuple[int, str], float] = {}
        # When an old link was made again without even being dialed, by run and far end.
        self._undialed: dict[tuple[int, str], list[float]] = {}
        # The runs whose node was off its target when that was last looked at (``look_for_moved``).
        self._off: set[int] = set()

    async def tick(self, now: float) -> None:
        """End and start what is due at ``now``; returns when that is done."""
        under_way = self.store.runs()
        for run in under_way:
            if run.broken and self._first_time("run", run.id):
                log.error("scheduled links: the saved run of %s: %s", run.name, run.broken)
                await self._failed(run, END, now, run.broken)
        self.listening = self.wait.listens(under_way, now)
        try:
            self._prepare_ends(under_way, now)
        except Exception:  # never a reason not to end one
            log.exception("scheduled links: could not prepare the alerts")
        runs = [run for run in under_way if ("run", run.id) not in self._working
                and (run.phase != LINKED or run.ends <= now or run.unread or _undropped(run))]
        ends = {run.id: self._work(("run", run.id), self._continue(run, now)) for run in runs}
        work = list(ends.values())
        try:
            for link in self.store.links():
                try:
                    # As it is now: while an earlier one was dealt with, someone may have changed it.
                    if (link := self.store.get(link.id)) is None:
                        continue
                    if link.broken:
                        await self._put_aside(link, now)
                    if not link.enabled:
                        continue
                    if (soon := self._to_warn(link, now)) is not None:
                        work.append(self._work(("warning", link.id), self._warn(link, soon)))
                    if ("link", link.id) in self._working:
                        continue
                    begins = await self._due(link, now)
                    if begins is not None:
                        # Where one window ends as another starts, the start finds the links put back.
                        first = [ends[run.id] for run in runs if self._meets(run, link)]
                        first += [end for run, end in self._by_hand.values() if self._meets(run, link)]
                        work.append(self._work(("link", link.id), self._start(link, begins, now, first)))
                except Exception:  # never a reason to hold up the others
                    log.exception("scheduled links: could not look at %s", link.name)
                    if self._first_time("link", link.id):
                        await self.flag(link.node, self._told(link.name, f"failed: {UNEXPECTED}"), now)
            await self._see_out(work)
        finally:
            for task in work:  # only canceled ones are left
                task.cancel()

    async def _see_out(self, work: list[asyncio.Task[None]]) -> None:
        """Wait for ``work`` and the confirmations that come of it; canceled, it takes them along."""
        try:
            await asyncio.gather(*work)
            while self._confirming:
                confirming, self._confirming = self._confirming, []
                work += confirming
                await asyncio.gather(*confirming)
        finally:
            for task in [*work, *self._confirming]:
                task.cancel()

    def link_names(self) -> dict[str, dict[str, str]]:
        """The name of the scheduled link that made each link now up: {node that was linked: {target: name}}."""
        found: dict[str, dict[str, str]] = {}
        for run in self.named_runs():
            found.setdefault(run.node, {})[run.target] = run.name
        return found

    def named_runs(self) -> list[Run]:
        """The runs whose link is up and was made by them, so that pages name it."""
        return [run for run in self.store.runs() if run.made and run.phase in (*ON_TARGET, ENDING)]

    async def look_for_moved(self) -> bool:
        """Look which runs have their node off the target now, for ``has_moved``; returns whether that changed.

        Apart from ``tick``, so that it holds up nothing: a node that is gone is read for a few seconds.
        """
        before = set(self._off)
        runs = [run for run in self.store.runs() if run.phase in ON_TARGET]
        self._off &= {run.id for run in runs}
        await asyncio.gather(*(self._work(("look", run.id), self._look(run)) for run in runs if ("look", run.id) not in self._working))
        return self._off != before

    async def _look(self, run: Run) -> None:
        try:
            off = await self.is_off(run)
        except VerbError:
            return  # nobody can tell now, so what was seen last stands
        if off:
            self._off.add(run.id)
        else:
            self._off.discard(run.id)

    async def look_again(self, runs: Iterable[Run]) -> None:
        """Look now at those of these runs that ``has_moved``: someone may have linked a node back since the last tick."""
        await asyncio.gather(*(self._look(run) for run in runs if self.has_moved(run)))

    def has_moved(self, run: Run) -> bool:
        """Whether the run's node was off its target when last looked at. Not once the run's own end takes it off."""
        return run.phase in ON_TARGET and run.id in self._off

    def latest_end(self, run: Run, now: float) -> float:
        """When the run's end goes ahead whatever is on the air, as things are set up now (``_may_end`` decides)."""
        return max(run.ends, min(run.ends + self.wait.limit, self._forcing(run, now).at - CLEAR_BEFORE))

    def _forcing(self, run: Run, now: float, edited: ScheduledLink | None = None) -> Upcoming:
        """What the run's end has to make way for, as things are set up now, or will be once ``edited`` is saved."""
        return min(self._from_end(run, now, edited), key=lambda start: start.at, default=Upcoming())

    def _from_end(self, run: Run, now: float, edited: ScheduledLink | None) -> Iterator[Upcoming]:
        """What starts on the run's nodes at its end or later, or from now on once that has passed."""
        # Before the end time, as it will be then: what starts before that has started by then, and forces nothing.
        starts = self._starts(lambda item: self._meets(run, item), max(now, run.ends), edited)
        return (start for start in starts if now >= run.ends or start.at >= run.ends)

    def _in_the_way(self, run: Run, now: float, edited: ScheduledLink | None) -> Upcoming:
        """What the run's end can't be moved past: what starts from its end on or, when someone moved that sooner, from the
        end of its window on, so that it can go back. Also a scheduled link saved since that couldn't have been with that end."""
        window = replace(run, ends=max(run.ends, run.window_ends or 0.0))
        since = (start for start in self._from_end(run, now, edited)
                 if start.link is not None and starts_during(start.link, start.at, window, self.verbs))
        return min([self._forcing(window, now, edited), *since], key=lambda start: start.at)

    def _work(self, key: tuple[str, int], work: Coroutine[Any, Any, None]) -> asyncio.Task[None]:
        """Run ``work`` as a task, with ``key`` kept from other ticks until it is done."""
        began = False

        async def guarded() -> None:
            nonlocal began
            began = True
            try:
                await work
            except Exception:
                # What is saved says how far it got, so the next tick carries on.
                log.exception("scheduled links: %s %s failed", *key)
                if key[0] == "link":
                    self._waiting[key[1]] = UNEXPECTED
            finally:
                self._working.discard(key)  # at once, as whoever waits for this may take the key

        def over(_done: asyncio.Task[None]) -> None:
            if not began:  # canceled before that
                self._working.discard(key)

        self._working.add(key)
        task = asyncio.create_task(guarded())
        task.add_done_callback(over)
        return task

    def _first_time(self, *what: str | int) -> bool:
        """Whether this is told for the first time since the dashboard started."""
        if what in self._told_once:
            return False
        self._told_once.add(what)
        return True

    def _meets(self, run: Run, link: ScheduledLink | Job) -> bool:
        """Whether the two share a node, or both join two of our hubs, which can close a loop."""
        hubs = set(self.verbs.hubs)
        return bool({run.node, run.target} & {link.node, link.target}) or {run.node, run.target, link.node, link.target} <= hubs

    # ---- what is due ----

    async def _put_aside(self, link: ScheduledLink, now: float) -> None:
        """Turn off a link whose saved settings can't be read, and say so: its starts won't come."""
        log.error("scheduled links: %s can't be read, so it was paused", link.name)
        self.store.set_enabled(link.id, False, now)
        await self._skipped(link, now, "its saved settings can't be read, so it was paused. Edit it or remove it")

    async def _due(self, link: ScheduledLink, now: float) -> float | None:
        """The start to make now, or None; starts too late to make are noted and passed over."""
        if link.checked is None or link.checked > now + 3600:
            if link.checked is not None:
                log.warning("scheduled links: the clock went back; carrying on from now with %s", link.name)
            self.store.set_enabled(link.id, True, now)
            return None
        missed, begins = self._upcoming(link, link.checked, now)
        if missed is not None:
            self.store.checked(link, missed)
            why = self._waiting.pop(link.id, "")
            if missed == link.waits:
                why = why or f"an outside link kept {self.verbs.name(link.node)} out of {self.verbs.name(link.target)}"
                why += ". Its window closed first"
            why = why or "the dashboard wasn't running at its start time"
            await self._skipped(link, now, f"{why} ({run_label(missed, self.zone)})")
        return begins if begins is not None and begins <= now else None

    def _upcoming(self, link: ScheduledLink, checked: float, now: float) -> tuple[float | None, float | None]:
        """The link's starts after ``checked``: the last one it is too late for now, and the first one it isn't."""
        def too_late(begins: float) -> bool:
            return (link.ends_after(begins, self.zone) if begins == link.waits else begins + LATE_START) <= now

        missed = None
        begins = link.next_start(checked, self.zone)
        while begins is not None and too_late(begins):
            missed = begins
            begins = link.next_start(begins, self.zone)
        return missed, begins

    def _coming(self, run: Run, now: float) -> str:
        """What else starts on the run's nodes within ``CLEAR_BEFORE``, or is due already; "" for nothing.

        Next week's start of the run's own link counts like any other.
        """
        coming = self._next_after(run, now)
        return coming.what if coming.at - CLEAR_BEFORE <= now else ""

    def _next_after(self, run: Run, now: float) -> Upcoming:
        """What starts next on the run's nodes."""
        return self._next_start(lambda item: self._meets(run, item), now)

    def _next_start(self, meets: Callable[[ScheduledLink | Job], bool], now: float) -> Upcoming:
        """The next start that ``meets``, or one that is due already; never is infinity."""
        return min(self._starts(meets, now), key=lambda start: start.at, default=Upcoming())

    def _starts(self, meets: Callable[[ScheduledLink | Job], bool], now: float,
                edited: ScheduledLink | None = None) -> Iterator[Upcoming]:
        """The next start of each that ``meets``. ``edited`` stands in for the scheduled link that it was."""
        for link in self.store.links():
            if edited is not None and link.id == edited.id:
                link = edited
            if link.enabled and meets(link):
                checked = now if link.checked is None else min(now, link.checked)
                begins = self._upcoming(link, checked, now)[1]
                if begins is not None and begins == link.waits:
                    begins = link.next_start(begins, self.zone)  # nobody knows when that one comes, so no end is forced for it
                if begins is not None:
                    yield Upcoming(begins, f'"{link.name}" starts {run_label(begins, self.zone)}', f"{link.name} starts", link)
        for job in self._link_actions():
            if meets(job):
                # From a minute back, so that one due this minute is still to come.
                try:
                    begins = job.next_run(now - 60, self.zone)
                except ValueError:
                    continue  # saved with a time that is none, so it never runs
                if begins is not None:
                    what = " ".join(filter(None, [ACTIONS[job.action], job.target and self.verbs.name(job.target)]))
                    runs = f"scheduled {what} on {self.verbs.name(job.node)} runs"
                    yield Upcoming(begins, f"the {runs} {run_label(begins, self.zone)}", f"The {runs}")

    def _link_actions(self) -> list[Job]:
        """The Schedule dialog's actions that are on and change links; none when they can't be read."""
        try:
            return [job for job in self.actions() if job.enabled and job.action in LINKING]
        except Exception:  # never a reason not to end a run
            if self._first_time("actions"):
                log.exception("scheduled links: could not read the scheduled actions")
            return []

    async def make_way(self, job: Job, now: float) -> None:
        """Return once no run whose end has come is still on the nodes of a scheduled action that is due, or ``MAKE_WAY`` passed.

        The tick of the same minute ends such a run without waiting for a pause (``_coming``). One whose end has
        failed already isn't waited for: that can take hours.
        """
        if job.action not in LINKING:
            return
        deadline = self.verbs.clock() + MAKE_WAY
        while self.verbs.clock() < deadline and any(
                run.ends <= now and run.tried is None and self._meets(run, job) for run in self.store.runs()):
            await asyncio.sleep(self.verbs.confirm_poll)

    # ---- the start ----

    async def _start(self, link: ScheduledLink, begins: float, now: float, first: Iterable[asyncio.Future]) -> None:
        await asyncio.gather(*first)
        if self._changed(link):
            return
        try:
            refusal = self.barred(link.owner, self.verbs.allows(link.node, link.target))
        except VerbError as exc:
            refusal = str(exc)
        if refusal:
            self.store.checked(link, begins)
            await self._skipped(link, now, refusal)
            return
        run = Run(link.id, link.name, link.node, link.target, link.owner, begins, link.ends_after(begins, self.zone),
                  alerts=dict(link.alerts), start=link.start, keep_in=link.keep_in)
        earlier = None
        try:
            earlier, kept = await self._make_room(link, run)
            if earlier is not None:
                self._working.add(("run", earlier.id))  # its own end leaves it alone meanwhile
            await self._take(run, now, link, earlier, kept)
            self._waiting.pop(link.id, None)
        except KeptOut as exc:
            self._waiting[link.id] = str(exc)
            if link.waits != begins:
                self.store.waits(link.id, begins)  # so it isn't too late until its window closes
                self._log(link, START_WAIT, now, str(exc))
        except (_NotYet, Unread, VerbBusy, AmiError) as exc:
            # Looked at again each tick until it is too late (``_due``).
            self._waiting[link.id] = str(exc)
        except VerbError as exc:
            self._waiting.pop(link.id, None)
            self.store.checked(link, begins)
            await self._skipped(link, now, str(exc))
        finally:
            if earlier is not None:
                self._working.discard(("run", earlier.id))

    def waits_for(self, link: ScheduledLink) -> str:
        """Since when and for what a start of the link waits, for the list; "" when none does."""
        if not link.waiting:
            return ""
        why = self._waiting.get(link.id) or "an outside link has to end first"  # just started, so no tick has looked
        return f"Waiting since {run_label(link.waits, self.zone)}: {why}"

    async def _make_room(self, link: ScheduledLink, run: Run) -> tuple[Run | None, list[Dropped]]:
        """The earlier run on the node that this start takes the place of, and the links that one still had to make."""
        taken = seats(link.node, link.target, self.verbs)
        for held in self.store.runs():
            if not taken & seats(held.node, held.target, self.verbs):
                continue
            unfinished = f'"{held.name}" has not ended yet'
            if held.node != link.node:
                if held.gone:
                    continue  # only its own node's links are left to make, or to watch
                raise _NotYet(unfinished)
            if ("run", held.id) in self._working or held.ends > self.alerts.clock():
                raise _NotYet(unfinished)
            if not held.gone:
                try:
                    if held.target in await self.verbs.links_now(held.node, link.target) or not await self.verbs.has_left(held.node, held.target):
                        raise _NotYet(unfinished)
                except Unread:
                    self._wait_for(held.node, {held.target}, run)
                    run.unread[held.target] = False  # to be dropped if it is there, but not to come back
            inherited = dict.fromkeys(held.unread, False) if held.phase == WATCHING else held.unread
            run.unread = {hub: back for hub, back in (inherited | run.unread).items() if hub != link.target}
            return held, [replace(item, gone=True) for item in held.unrestored]
        return None, []

    def _wait_for(self, node: str, silent: Iterable[str], run: Run) -> None:
        """Raise _NotYet while there is time to wait for a hub that may have the node and can't tell."""
        unknown = [hub for hub in sorted(silent) if self.verbs.had(hub, node) is not False]
        if unknown and self.alerts.clock() - run.started < SILENT_WAIT:
            raise _NotYet(f"{self._names(unknown)} isn't answering, so it can't be told whether {self.verbs.name(node)} "
                          "is linked there")

    def _changed(self, link: ScheduledLink) -> bool:
        """Whether the link was paused, edited or removed since it was read."""
        now = self.store.get(link.id)
        return now is None or not now.enabled or now.settings() != link.settings()

    async def _take(self, run: Run, now: float, link: ScheduledLink | None = None, earlier: Run | None = None,
                    kept: Iterable[Dropped] = ()) -> None:
        """Take the node to the target: for the start of ``link``, or from wherever a stop left it when there is none.

        Every plan is checked against the owner's rights before anything is saved or sent, since the links
        may have changed, and with them the nodes it touches. A start that nothing came of raises, and leaves
        nothing behind. ``kept`` are the links that the ``earlier`` run had to make again.
        """
        resumed = link is None
        unread, working = dict(run.unread), None
        # What the earlier run knew the node to be on. On anything else, or on its target again, someone put it there.
        known = {item.remote for item in earlier.dropped} | (set() if earlier.gone else {earlier.target}) if earlier else set()
        # What scheduled links that are over left behind: dropped with the rest, but not to come back.
        leftover = {hub for hub, comes_back in unread.items() if not comes_back}
        owed = list(kept)
        seen: set[str] = set()
        notes: list[str] = []

        async def plan() -> Change:
            nonlocal owed, notes
            if not resumed:
                # Nothing was sent yet, so only the links there now count.
                run.made, run.dropped = True, []
            planned, silent, answer = await self._plan_start(run, resumed)
            heard_on = await self._window_links(run, planned, resumed, answer)
            if earlier is not None and run.target in earlier.unread and (
                    earlier.phase == WATCHING or not earlier.unread[run.target]):
                run.made = True  # what it found there is left from a scheduled link that is over, so this one's to end
            replaced = {link.b for link in planned.dropped}
            if earlier is not None and run.made:
                owed = [] if replaced - known - leftover else list(kept)
                run.dropped = [replace(item) for item in owed]
            for remote in seen - replaced:
                # There a moment ago, so one that this plan missed would stay, unrecorded.
                if not await self.verbs.has_left(run.node, remote):
                    raise _NotYet(f"{self.verbs.name(run.node)}'s links kept changing")
            seen.update(replaced)
            # The links an earlier run dropped count as if they were there: had it finished, this start would replace them.
            nodes = {item.remote for item in run.dropped} & set(self.verbs.roles) if earlier is not None else set()
            refusal = self.barred(run.owner, sorted(planned.touches | nodes))
            if refusal:
                raise VerbError(refusal)
            leaving = {join[1] for join in map(self.verbs.bridge_join, planned.leaving) if join}
            run.remember((link for link in planned.dropped if link.b not in leftover), leaving)
            self._remember_home(run, planned, known)
            # A hub that the node goes back to isn't one that has to let go of it.
            home = {item.remote for item in run.dropped}
            run.unread = {hub: back or hub in home for hub, back in ({hub: True for hub in sorted(silent)} | unread).items()
                          if run.made or not back}
            notes = await self._keep_in(run, planned, heard_on)
            return planned

        def sending() -> None:
            nonlocal working
            if resumed:
                self.store.save(run)
            elif self._changed(link):
                raise _NotYet("it was changed as it started")
            else:
                run.phase = STARTING if run.made else LINKED
                self.store.begin(link, run, earlier)
                working = ("run", run.id)
                self._working.add(working)

        try:
            try:
                outcome = await self.verbs.carry_out(plan, run.owner, undo=False, wait=BUSY_SECONDS, sending=sending)
            except _LeftAlone as moved:
                await self._skipped(run, now, str(moved))
                await self._over(run, now, "", tell=False)
                return
            except (_NotYet, KeptOut, Unread, VerbBusy, AmiError):
                if resumed:
                    return  # the next tick looks again
                raise
            except VerbError as exc:
                if working is not None:  # begun, but nothing was sent: which bridge to keep in couldn't be saved
                    self.store.defer(link, run, earlier)
                    raise _NotYet(str(exc)) from exc
                if not resumed:
                    raise
                outcome = Outcome(False, "", [], str(exc))
            if outcome.unheard and await self._came_to_nothing(run):
                if not resumed:
                    self.store.defer(link, run, earlier)
                    raise _NotYet(outcome.error)
                return
            if earlier is not None:
                self._log(earlier, END, now, f"ended as {run.name} starts" + (
                    f", which puts {self._names(item.remote for item in owed)} back at its end" if owed
                    else f". {self._names(item.remote for item in kept)} was not linked again: someone has linked "
                         f"{self.verbs.name(run.node)} elsewhere since" if kept and run.made else ""))
                self._left.pop(earlier.id, None)
            await self._taken(run, now, outcome, resumed, notes)
        finally:
            self._working.discard(working)

    async def _window_links(self, run: Run, planned: Change, resumed: bool, answer: Answer | None) -> Collection[BridgeKeep]:
        """The outside links that a bridge's own run keeps it in for as it starts (#321), for the log; none for other runs.

        The change saves no choices for them, since the run is what keeps the bridge in and they could outlast it. But it
        is a choice for each, so the owner needs the hubs that dialed them, as for its Link to. The same wherever the
        bridge is by then: to be moved, in the target already or to go back there. Raises Unread when one of those hubs
        can't tell. A start that was cut short isn't judged by that again. ``answer`` is ``_plan_start``'s."""
        if not run.keep_in or run.node not in self.verbs.bridges:
            return []
        if not resumed:
            if answer is None or answer.verdict is Verdict.GOES:  # the bridge's own links were read since
                answer = await self.verbs.bridge_watch.may_join(run.node, run.target, Asks.STAYING_START)
            planned.touches |= answer.controls
        return answer.heard_on if answer else []

    async def _keep_in(self, run: Run, planned: Change, heard_on: Iterable[BridgeKeep]) -> list[str]:
        """Have the change save a choice for each bridge its link would take out, or keep out, of a hub (#319), when the
        run keeps bridges in. Returns what the action log is to say of it besides: those that the owner may no longer choose
        it for, and why, or what a bridge's own run keeps it in for (``_window_links``)."""
        watch, not_kept = self.verbs.bridge_watch, []
        if not run.keep_in:
            return not_kept
        if run.node in self.verbs.bridges:
            return [*self.verbs.kept_in(heard_on), f"{self.verbs.name(run.node)} kept in for the whole window"]
        for taken in await watch.would_take_out(run.node, run.target, planned.dropped, also_out=True):
            if barred := self.barred(run.owner, taken.controls):
                not_kept.append(f"{self.verbs.name(taken.bridge)} not kept in: {barred}")
            else:
                planned.keeps += taken.keeps
        run.brings = await watch.brings(run.node, run.target)
        return not_kept

    async def _kept_by_hubs(self, bridge: str, hub: str) -> list[BridgeKeep]:
        """The choices that hubs' runs in progress make for a bridge coming into ``hub`` (#319): one for each outside link
        that such a run brought there and keeps bridges in for, when its owner may choose that for this one, as at the
        start for a bridge that is there."""
        found = await self.verbs.bridge_watch.brought_by_runs(bridge, hub)
        return [keep for keep, owners in found.items()
                if any(not self.barred(owner, TakenOut(bridge, hub, (keep,)).controls) for owner in owners)]

    @staticmethod
    def _remember_home(run: Run, planned: Change, known: Collection[str]) -> None:
        """A bridge that is out of its hub for an outside link goes back to that hub at the end: its move forgets the
        saved drop. Not when an earlier run took it there (``known``), which has its own links to make again, nor to the
        target, which it was in only by this start, cut short."""
        out_of = planned.out_of
        if out_of is not None and out_of.hub not in {run.target, *known, *(item.remote for item in run.dropped)}:
            run.dropped.append(Dropped(Link(run.node, out_of.hub, out_of.mode, out_of.permanent), gone=True))

    async def _plan_start(self, run: Run, resumed: bool) -> tuple[Change, set[str], Answer | None]:
        """What takes the node to the target, the silent hubs that it may be in, and what the bridge watcher said of a bridge
        that goes there and stays, or that it brings there itself."""
        for _ in range(5):
            await self.verbs.bridge_watch.settled(run.node)  # what is about to go is neither in place nor to be put back (#344)
            coming = self.verbs.bridge_watch.coming_home(run.node)
            links, silent = await self.verbs.placed(run.node, run.target)
            silent -= {run.target}
            if run.target in links:
                return await self._plan_there(run, resumed, links), silent, None
            bridge = run.node in self.verbs.bridges
            kept = await self._kept_by_hubs(run.node, run.target) if bridge and not run.keep_in else []
            saved = self._saved_drop(run) if (run.keep_in or kept) and not resumed and not links else None
            if saved is not None and saved.hub == run.target:
                asks = Asks.STAYING_START if run.keep_in else Asks.START
                answer = await self.verbs.bridge_watch.may_join(run.node, run.target, asks, kept, coming=True)
                if answer.verdict is Verdict.LATER:
                    run.made, run.dropped = False, []  # it belongs there, and the watcher brings it back once the run is saved
                    planned = self.verbs.plan(run.node, run.target, answer.why)
                    planned.keeps = list(answer.keeps)
                    return planned, silent, answer
            answer = None
            if not resumed and not any(hub in links for hub in self.verbs.hubs):
                self._wait_for(run.node, silent, run)
            try:
                if not bridge:
                    planned = await self.verbs.take(run.node, run.target)
                elif run.keep_in:
                    planned, answer = await self.verbs.take_to_stay(run.node, run.target)
                else:
                    planned = await self.verbs.take(run.node, run.target, kept)
            except Unread:
                raise
            except VerbError:
                if run.target in await self.verbs.links_now(run.node, run.target):
                    continue  # linked just now
                raise
            # Two reads have to agree on which links it replaces: one it misses would stay, unrecorded.
            replaces = set(self.verbs.dialed_out(run.node, links))
            if bridge:
                replaces &= set(self.verbs.hubs)  # its Link to leaves any other link it has
                if coming is not None:
                    replaces.add(coming.hub)  # and drops the one home that a round has just dialed, which may not show yet
            if {link.b for link in planned.dropped} == replaces:
                if resumed:
                    self._leave_if_moved(run, planned.dropped)
                return planned, silent, answer
        raise _NotYet(f"{self.verbs.name(run.node)}'s links kept changing")

    async def _plan_there(self, run: Run, resumed: bool, links: dict[str, dict]) -> Change:
        """The same for a node that is linked to the target already."""
        if resumed:
            # Made before the stop: only the old links are left to drop.
            if not await self.verbs.comes_up(Link(run.node, run.target), BUSY_SECONDS):
                raise VerbError(f"{self.verbs.name(run.target)} did not come up")
            return self.verbs.plan(run.node, run.target, "", drop=await self._to_drop(run, run.dropped, links))
        # It was there before, or someone put it there meanwhile, so the end leaves it.
        try:
            there = await self.verbs.already_moved(run.node, run.target)
        except VerbError as exc:
            raise _NotYet(str(exc)) from exc  # linked in some other way, still connecting for one
        if not there:
            raise _NotYet(f"{self.verbs.name(run.node)}'s links kept changing")
        run.made, run.dropped = False, []
        return self.verbs.plan(run.node, run.target, "")

    async def _came_to_nothing(self, run: Run) -> bool:
        """Whether a start that failed as a node couldn't be asked left no new link behind, so that it can be made again."""
        deadline = self.verbs.clock() + BUSY_SECONDS
        while self.verbs.clock() < deadline:
            try:
                return await self.verbs.has_left(run.node, run.target, self.verbs.confirm_seconds)
            except Unread:
                continue  # still out
        return False

    async def _taken(self, run: Run, now: float, outcome: Outcome, resumed: bool, notes: Iterable[str]) -> None:
        """Go on from what came of the start's commands. ``notes`` is what the log says of bridges (``_keep_in``)."""
        if not outcome.connected:
            await self._failed(run, START, now, outcome.error, outcome.commands)
            run.phase, run.tried = UNDOING, now
            if not resumed:
                # Nothing is dropped before the new link is up, so only what an earlier run dropped has to be put back.
                run.dropped = [item for item in run.dropped if item.gone]
            # Usually nothing is left to do. But a start cut short may have dropped old links, and a new link that
            # could not be taken back would land later.
            self.store.save(run)
            await self._end(run, now)
            return
        run.phase = LINKED
        self.store.save(run)
        await self.changed()
        bridges = [*self.verbs.kept_in(outcome.change.keeps), *notes]
        if not run.made:
            self._in_place(run, now, outcome.message or IN_PLACE, bridges)
            return
        if run.unread:
            hubs = " or ".join(map(self.verbs.name, run.unread))
            self._log(run, START, now, f"it couldn't be told whether {self.verbs.name(run.node)} was linked to {hubs}, as not "
                                       "every node answered. If it was, that link is dropped")
        if outcome.ok and not (still := await self._look_for_undropped(run, self.verbs.confirm_seconds)):
            until = f"until {run_label(run.ends, self.zone)}"
            self._log(run, START, now, *outcome.commands, *bridges, until)
            self.store.report(run.link_id, now, f"linked {until}")
            return
        why = outcome.error if not outcome.ok else f"{self._also_on(run, still)}."
        # The error of a bridge's move says already that its old link is still to go.
        why = why.rstrip(".") if outcome.finished_later else f"{why} Dropping that is tried again until it works"
        self._first_time("undropped", run.id)
        await self._failed(run, START, now, why, [*outcome.commands, *bridges])

    def _leave_if_moved(self, run: Run, replaced: Iterable[Link]) -> None:
        """Raise _LeftAlone when someone moved the node while a start was cut short: it isn't on the target, nor on
        any link it had as it started, but on another one it dialed. On a hub that couldn't be read then, it may have been
        all along, unless it had other links, which are gone."""
        now_on = {link.b for link in replaced}
        had = {item.remote for item in run.dropped} or set(run.unread)
        if now_on and not now_on & had:
            raise _LeftAlone(f"{self.verbs.name(run.node)} was moved while the dashboard was stopped, so it was left "
                             f"on {self._names(sorted(now_on))}")

    # ---- old links that the start could not drop ----

    async def _to_drop(self, run: Run, items: Iterable[Dropped], links: dict[str, dict]) -> list[Link]:
        """Those of these old links that are among the node's ``links``. A bridge's as the end that dialed each has it,
        since that one has to drop it."""
        there = [item.link for item in items if item.remote in links]
        if run.node in self.verbs.bridges:
            return await self.verbs.as_dialed(run.node, {link.b: links[link.b] for link in there})
        return there

    async def _look_for_undropped(self, run: Run, wait: float = 0.0, *, sent: bool = True) -> list[str]:
        """The far ends of the old links still to drop; the others are noted as gone. They get ``wait`` seconds to go.

        Unless their drops were ``sent`` and taken, the node itself has to say that they are gone: it may be redialing
        one, which nobody else sees.
        """
        left = _undropped(run)
        if not sent:
            try:
                await self.verbs.answering(run.node)
            except VerbError:
                return [item.remote for item in left]
        for item, went in zip(left, await asyncio.gather(*(self._has_gone(run, item, wait) for item in left)), strict=True):
            item.gone = went
        self.store.save(run)
        return [item.remote for item in _undropped(run)]

    async def _has_gone(self, run: Run, item: Dropped, wait: float = 0.0) -> bool:
        """``Verbs.has_left`` for an old link; False as long as it can't be told."""
        try:
            return await self.verbs.has_left(run.node, item.remote, wait)
        except VerbError:
            return False

    async def _watch_unread(self, run: Run, now: float, only: Collection[str] | None = None) -> bool:
        """Look whether a hub that was silent at the start answers now, and has the node. True when that ended the run."""
        for hub, comes_back in [item for item in run.unread.items() if only is None or item[0] in only]:
            if not comes_back or run.phase == WATCHING:
                if await self._leftover_gone(run, hub, now):
                    self.store.hub_read(hub, run=run)
                    del run.unread[hub]
                continue
            key = (run.id, hub)
            try:
                with self.verbs.hold({run.node, hub}):
                    found = await self.verbs.found_in(hub, run.node)
                    if found and run.target not in await self.verbs.links_now(run.node, run.target):
                        continue  # taken off the target meanwhile, so this may be its only link
                    if not self._still_unread(run, hub):
                        del run.unread[hub]  # someone linked the two since, so that stays
                        continue
                    refusal = self.barred(run.owner, [run.node, hub]) if found else ""
                    if found and not refusal:
                        run.remember([found])
                        self.store.save(run)
            except VerbError:
                self._since.pop(key, None)  # still silent, or someone is changing its links
                continue
            if not found and not self._settled(key):
                continue
            self._since.pop(key, None)
            self.store.hub_read(hub, run=run)
            del run.unread[hub]
            if refusal:
                # The start would have been refused, so that is where this ends up.
                name = self.verbs.name(run.node)
                await self._failed(run, START, now, f"{name} turns out to be linked to {self.verbs.name(hub)} too, and "
                                                    f"{refusal}. So it leaves {self.verbs.name(run.target)} again")
                run.phase, run.tried = UNDOING, now
                self.store.save(run)
                await self._end(run, now)
                return True
            if found:
                self._log(run, START, now, f"{self.verbs.name(run.node)} turns out to be linked to "
                                           f"{self.verbs.name(hub)} too, so that link is dropped")
        return False

    def _still_unread(self, run: Run, hub: str) -> bool:
        """Whether nobody linked the run's node and the hub on the dashboard since."""
        return any(saved.id == run.id and hub in saved.unread for saved in self.store.runs())

    def _settled(self, key: tuple[int, str]) -> bool:
        """Whether a hub has answered without showing the node for long enough."""
        return self.verbs.clock() - self._since.setdefault(key, self.verbs.clock()) >= HUB_SETTLES

    async def _leftover_gone(self, run: Run, hub: str, now: float) -> bool:
        """Drop what an earlier scheduled link left at its target, a hub that was silent at its end; True once that is gone.

        Like every end it asks nobody, and it goes even when it is the node's only link.
        """
        key = (run.id, hub)

        async def plan() -> Change:
            found = await self.verbs.found_in(hub, run.node)
            if not self._still_unread(run, hub):
                raise _LeftAlone("someone linked the two since")
            return self.verbs.plan(run.node, hub, "", drop=[found] if found else [])

        try:
            outcome = await self.verbs.carry_out(plan, run.owner, undo=False)
            if not outcome.commands:
                return self._settled(key)
            self._since.pop(key, None)
            error = outcome.error
            if outcome.ok and not await self.verbs.has_left(run.node, hub, self.verbs.confirm_seconds):
                error = f"{self.verbs.name(run.node)} is still linked to {self.verbs.name(hub)}"
        except _LeftAlone:
            return True
        except (VerbError, AmiError):
            self._since.pop(key, None)  # silent, or someone is changing its links
            return False
        if not error:
            self._log(run, END, now, *outcome.commands, f"{self.verbs.name(hub)} still had {self.verbs.name(run.node)}, "
                                                        "which had to leave it while it didn't answer", target=hub)
            return True
        if self._first_time("leftover", run.id):
            await self._failed(run, END, now, f"{error.rstrip('.')}. It is tried again until it works", outcome.commands, hub)
        return False

    async def _keep_watch(self, run: Run, now: float) -> None:
        """Go on with a run that is over but for the hubs that may still have its node."""
        await self._watch_unread(run, now)
        if run.unread and now - (run.tried or now) >= GIVE_UP:
            # Nothing says that a hub that was silent from the start ever had the node, so only the others are told.
            if left := sorted(_leftovers(run)):
                hubs = self._names(left)
                await self._failed(run, END, now, f"{hubs} never answered, or kept the link, so {self.verbs.name(run.node)} may "
                                                  "still be linked there too. Look at it by hand", target=left[0])
            run.unread = {}
        if not run.unread:
            self.store.end(run)

    def linked_by_hand(self, node: str, other: str) -> None:
        """A link was made on the dashboard, whoever did: one between a run's node and a hub it couldn't read stays."""
        for a, b in ((node, other), (other, node)):
            if b in self.verbs.hubs:
                self.store.hub_read(b, node=a)

    async def _drop_old(self, run: Run, now: float) -> None:
        """Try again to drop the old links that were never seen gone, while the node is on the target.

        One that was seen gone and is there again was made by someone, and stays.
        """
        async def plan() -> Change:
            await self.verbs.bridge_watch.settled(run.node, run.target)
            links = await self.verbs.links_now(run.node, run.target)
            if not is_established(links.get(run.target)):
                raise _LeftAlone("it isn't on the target now, and one of these may be its only link")
            return self.verbs.plan(run.node, run.target, "", drop=await self._to_drop(run, _undropped(run), links))

        if not (before := _undropped(run)):
            return
        try:
            outcome = await self._carry_out(run, plan)
        except _LeftAlone:
            return
        still = await self._look_for_undropped(run, self.verbs.confirm_seconds if outcome.commands else 0.0,
                                               sent=outcome.ok and bool(outcome.commands))
        if not still:
            left = f"{self.verbs.name(run.node)} left {self._names(item.remote for item in before)} after all"
            self._log(run, START, now, *outcome.commands, left)
            self.store.report(run.link_id, now, f"linked until {run_label(run.ends, self.zone)}")
        elif self._first_time("undropped", run.id):
            why = outcome.error or self._also_on(run, still)
            await self._failed(run, START, now, f"{why.rstrip('.')}. Dropping that is tried again until it works", outcome.commands)

    def _also_on(self, run: Run, others: Iterable[str]) -> str:
        return f"{self.verbs.name(run.node)} is linked to {self.verbs.name(run.target)}, but still to {self._names(others)} too"

    def _in_place(self, run: Run, now: float, what: str, bridges: Iterable[str]) -> None:
        self._log(run, START, now, what, *bridges)
        self.store.report(run.link_id, now, what)

    # ---- the end ----

    def end_refusal(self, run: Run) -> str:
        """Why End now can't end this run, by where it is: what the page needs to offer it. "" when it can, unless the node
        has left the target (``why_not_end``)."""
        if run.phase == STARTING:
            return f"{run.name} is still starting. Try again in a moment"
        if run.phase not in ON_TARGET:
            return f"{run.name} is already ending" if run.phase == ENDING else f"{run.name} is over already"
        if not run.made:
            return (f"{self.verbs.name(run.node)} was on {self.verbs.name(run.target)} without {run.name}, so there is nothing "
                    "to put back")
        return f"{run.name} is already ending" if run.phase == LEAVING else ""

    async def why_not_end(self, run: Run) -> str:
        """``end_refusal``, and whether its node is off the target. "" also when that can't be told: the end is then tried
        until the node answers, as at its end time."""
        if why := self.end_refusal(run):
            return why
        try:
            off = await self.is_off(run)
        except (VerbError, AmiError):
            return ""
        if not off:
            self._off.discard(run.id)  # back on the target since that was last looked at
        return f"{self.verbs.name(run.node)} has left {self.verbs.name(run.target)}, so there is nothing to end" if off else ""

    def end_question(self, *runs: Run) -> str:
        """What End now asks first, for one run or for several of one name."""
        back = "goes back to where it was" if len(runs) == 1 else "go back to where they were"
        return f"End {runs[0].name} now? {listed(self.verbs.name(run.node) for run in runs)} {back}."

    async def end_now(self, run_id: int) -> None:
        """End a run by hand, without the wait for a pause (#360): return once that is saved, and do it apart.

        Raises VerbError when it can't be ended (``why_not_end``), with nothing changed. Whether the person may is the
        caller's to check.
        """
        key, run = ("run", run_id), await self._reserve(run_id)  # so that no tick changes the run while its links are read
        try:
            if why := await self.why_not_end(run):
                raise VerbError(why)
            now = self.alerts.clock()
            run.phase, run.ends = LEAVING, now
            self.store.save(run)
            self._off.discard(run_id)  # back on the target since that was last looked at
        except BaseException:
            self._working.discard(key)
            raise
        self._log(run, END, now, "ended early by hand")
        end = self._work(key, self._continue(run, now, warn=True))
        self._by_hand[run_id] = run, end
        end.add_done_callback(lambda _done: self._by_hand.pop(run_id, None))
        self.apart(self._see_out([end]))
        self.waited()

    async def _reserve(self, run_id: int) -> Run:
        """Keep every tick off a run that can be ended, as soon as none is working on it, until its key is discarded from
        ``_working``. Returns the run as it is then. Raises VerbError when it can't be ended (any more)."""
        key, deadline = ("run", run_id), self.verbs.clock() + END_NOW_WAIT
        while True:
            run = next((run for run in self.store.runs() if run.id == run_id), None)
            if why := "that scheduled link is over already" if run is None else self.end_refusal(run):
                raise VerbError(why)
            if key not in self._working:
                self._working.add(key)
                return run
            if self.verbs.clock() >= deadline:
                raise VerbBusy(f"{run.name} is being worked on just now. Try again in a moment")
            await asyncio.sleep(self.verbs.confirm_poll)

    @asynccontextmanager
    async def reserved(self, runs: Iterable[Run]) -> AsyncIterator[list[Run]]:
        """Keep every tick, and everyone else's change, off these runs while their ends are changed (``new_end``, then
        ``change_end``). Gives them as they are then, by id.

        Raises EndRefused, with none of them kept, when one can't be ended now (``why_not_end``): its end can't be changed
        either. Whether the person may is the caller's to check.
        """
        held: list[Run] = []
        try:
            for run in sorted(runs, key=lambda run: run.id):  # in one order, so that no two people wait for each other
                try:
                    held.append(await self._reserve(run.id))
                except VerbError as exc:
                    raise EndRefused(run, str(exc)) from exc
            for run, why in zip(held, await asyncio.gather(*map(self.why_not_end, held)), strict=True):
                if why:
                    raise EndRefused(run, why)
            yield held
        finally:
            for run in held:
                self._working.discard(("run", run.id))

    def new_end(self, runs: Collection[Run], *, minutes: int = 0, clock: str = "", edited: ScheduledLink | None = None) -> float:
        """The one moment that ``reserved`` runs are all to end at: when the dashboard's clock next shows ``clock`` (HH:MM),
        or else ``minutes`` after the latest of their ends, or after now once that has passed. ``edited`` is an edited
        scheduled link that is saved together with it (#368), and counts as it will be then.

        Raises VerbError when that has passed or is too far ahead, and EndRefused when one would have to make way for
        something then: about the one that has to first, with the times that work for all.
        """
        now, most = self.alerts.clock(), END_AHEAD_HOURS * 3600.0
        if clock:
            ends = next_shown(clock, now, most, self.zone)
            if ends is None:
                raise VerbError(f"{clock} has passed, or is more than {END_AHEAD_HOURS} hours ahead. Pick a time within the "
                                f"next {END_AHEAD_HOURS} hours")
        else:
            ends = max(now, *(run.ends for run in runs)) + minutes * 60
            if ends > now + most:
                raise VerbError(f"that is more than {END_AHEAD_HOURS} hours ahead. Pick a time within the next "
                                f"{END_AHEAD_HOURS} hours")
        self._check_clear(runs, ends, now, now + most, edited and self.store.edited(edited, now))
        return ends

    def _check_clear(self, runs: Collection[Run], ends: float, now: float, most: float, edited: ScheduledLink | None) -> None:
        """Raise EndRefused when one of these runs would have to make way for something if they all ended at ``ends``, with
        the last time before that which works for all of them, and the first one after it, up to ``most``."""
        # What is in the way of every later end. What starts before that will have come by then, and is in the way only of an
        # end that it would force.
        ahead = [(run, self._in_the_way(run, now, edited)) for run in runs]

        def first_in_the_way(moment: float) -> tuple[Run, Upcoming] | None:
            then = [(run, self._forcing(replace(run, ends=moment), now, edited)) for run in runs]
            return min((found for found in ahead + then if found[1].at - CLEAR_BEFORE < moment), key=lambda found: found[1].at,
                       default=None)

        if (first := first_in_the_way(ends)) is None:
            return
        run, coming = first
        before, after = coming.at - CLEAR_BEFORE, coming.at + 60
        while before > now and (found := first_in_the_way(before)):
            before = found[1].at - CLEAR_BEFORE
        most = min(most, *(start.at - CLEAR_BEFORE for _, start in ahead))
        while after <= most and (found := first_in_the_way(after)):
            after = found[1].at + 60
        sooner, later = f"{local_minute(before, self.zone):%H:%M}", f"{local_minute(after, self.zone):%H:%M}"
        if after > most:
            can = f"this can run until {sooner} at the latest" if before > now else "it is too late to change when this ends"
        else:
            can = f"this can end by {sooner}, or from {later} on" if before > now else f"this can end from {later} on"
        raise EndRefused(run, f"{coming.starts} at {local_minute(coming.at, self.zone):%H:%M}, so {can}")

    def change_end(self, runs: Collection[Run], ends: float, *, save: Callable[..., None] | None = None) -> None:
        """Have ``reserved`` runs end at ``ends``, in this window only: all of them or none. Nothing may be awaited between
        ``new_end``, which gave that time, and this, or something could be set up or begin meanwhile. ``save`` takes the
        runs, and saves something else in the same step (#368)."""
        now = self.alerts.clock()
        # An old link that is still to be dropped is what the list says of a run, as long as no wait replaced that.
        told = [run for run in runs if run.phase == WAITING or not _undropped(run)]
        for run in runs:
            if run.window_ends is None:
                run.window_ends = run.ends
            run.phase, run.ends, run.tried = LINKED, ends, None
        (save or self.store.save)(*runs)
        for run in told:
            self.store.report(run.link_id, now, f"linked until {run_label(ends, self.zone)}")
        self.waited()

    def made_link_of(self, change: Change) -> Run | None:
        """The run that made a link this change drops, when End now could end it (#362). Also that of a bridge which is out of
        its target for an outside link, when the change has it stay out."""
        ends = [{link.a, link.b} for link in change.dropped]
        if change.out_of is not None:
            ends.append({change.out_of.node, change.out_of.hub})
        return next((run for run in self.store.runs() if {run.node, run.target} in ends and not self.end_refusal(run)), None)

    def unlink_question(self, run: Run) -> str:
        """What the question before a run's link is dropped by hand says besides."""
        node, ends = self.verbs.name(run.node), run_label(run.ends, self.zone)
        linked = f"{run.name} has {node} on {self.verbs.name(run.target)}"
        linked += f" until {ends}." if run.phase == LINKED else f". It was to end at {ends} and waits for a pause."
        return f"{linked} Ending it also puts {node} back where it was."

    async def unlink(self, plan: Callable[[], Awaitable[Change]], user: str) -> Outcome:
        """``Verbs.carry_out`` for a Remove or Disconnect by ``user``, which also ends the run whose link it drops, with
        nothing put back (#362). ``plan`` raises unless the person has said yes to dropping that run's link."""
        run: Run | None = None
        held: set[int] = set()
        saved = False

        async def planned() -> Change:
            nonlocal run
            while True:
                change = await plan()
                run = self.made_link_of(change)
                if run is None or run.id in held:
                    return change
                try:
                    await self._reserve(run.id)
                except VerbBusy:
                    raise
                except VerbError:
                    continue  # it is ending or over by now, so the person is asked again
                held.add(run.id)

        def sending() -> None:
            nonlocal saved
            if run is not None:
                # With no alerts, as a restart would finish it by the usual end, which plays them.
                silent = {which: Say(OFF) for which in ALERTS}
                self.store.save(replace(run, phase=ENDING, ends=self.alerts.clock(), dropped=[], alerts=silent))
                saved = True

        async def sent(outcome: Outcome) -> None:
            if run is None:
                return
            if not await self._has_unlinked(run, outcome):
                self.store.save(run)
                return
            now = self.alerts.clock()
            if any({link.a, link.b} == {run.node, run.target} for link in outcome.change.dropped):
                self.dropped(run)
            run.phase, run.dropped, run.gone = ENDING, [], True
            await self._over(run, now, f"{self.verbs.name(run.node)} was unlinked from {self.verbs.name(run.target)} by hand, so "
                                       "nothing was put back")

        try:
            return await self.verbs.carry_out(planned, user, sending=sending, sent=sent)
        except VerbError:
            if saved:  # what had to be saved before the drop couldn't be, so nothing was sent
                self.store.save(run)
            raise
        finally:
            for run_id in held:
                self._working.discard(("run", run_id))

    async def _has_unlinked(self, run: Run, outcome: Outcome) -> bool:
        """Whether a change by hand has dropped the run's link. The links tell, as at every end: a run whose drop was taken
        and did nothing goes on. While they can't be read it is over if its drop was taken, and not if the answer was lost.

        Waiting for that also has a run that keeps bridges in do so until no round sees its link any more."""
        ends, out_of = {run.node, run.target}, outcome.change.out_of
        # A bridge that was out of the target won't go back there once that is forgotten, whatever came of its other links.
        stays_out = out_of is not None and {out_of.node, out_of.hub} == ends and self._saved_drop(run) is None
        taken = outcome.ok or stays_out or any({link.a, link.b} == ends for link in outcome.change.dropped)
        if not taken and not outcome.unsure:
            return False
        try:
            return await self.verbs.has_left(run.node, run.target, self.verbs.confirm_seconds)
        except VerbError:
            return taken

    async def _continue(self, run: Run, now: float, warn: bool = False) -> None:
        """Carry on with a run that a stop cut short, whose end is due, or that has old links left to drop. With ``warn``
        the end is one by hand, which no wait came before."""
        try:
            if run.phase == WATCHING:
                await self._keep_watch(run, now)
            elif run.phase == STARTING and run.ends > now:
                await self._take(run, now)
            elif run.phase in BEFORE_END and run.ends > now or not await self._may_end(run, now):
                if not await self._watch_unread(run, now):
                    await self._drop_old(run, now)
            else:
                if warn:
                    self._prepare_end(run)
                    await self._pause_came(run)
                await self._end(run, max(now, self.alerts.clock()))  # its warning took a moment
        except Exception:
            log.exception("scheduled links: %s failed", run.name)
            await self._trouble(run, now, UNEXPECTED)

    async def _may_end(self, run: Run, now: float) -> bool:
        """Whether the end goes ahead now, or waits for a pause: judged each tick, logged as the wait begins and ends."""
        if not run.made or run.phase not in BEFORE_END:
            return True
        try:
            if await self.verbs.has_left(run.node, run.target):
                return True  # moved by hand, so nothing will be dropped
        except VerbError:
            pass  # not answering: it isn't known to be quiet either, so the wait goes on
        phase, why = self.wait.judge(run, now, self._coming(run, now))
        if phase == run.phase:
            return False
        run.phase = phase
        self.store.save(run)
        self.waited()
        if phase == LEAVING:
            self._log(run, END, now, why)
            await self._pause_came(run)
            return True
        self._log(run, WAIT, now, why)
        self.store.report(run.link_id, now, why)
        return False

    async def _pause_came(self, run: Run) -> None:
        """Between the wait and the drop, forced ends included: a repeater's warning. A restart after this goes straight
        to the drop."""
        if run.node in self.verbs.repeaters:
            await self._tell_end(run, GOING_BACK, self._before_next(run), END_ALERT)

    async def _end(self, run: Run, now: float) -> None:
        """End the run, or have the next ticks try again when a node isn't answering."""
        try:
            await self._let_go(run, now)
        except VerbError as exc:
            await self._trouble(run, now, str(exc))

    async def _let_go(self, run: Run, now: float) -> None:
        """Drop the scheduled link if the node is still on it, then make the links the start dropped again."""
        if run.phase in ON_TARGET:
            if not run.made:
                # A bridge can have got there while its start waited, by hand or brought back by the watcher.
                how = "without this scheduled link" if run.node in self.verbs.bridges else "before it started"
                await self._over(run, now, f"{self.verbs.name(run.node)} was on {self.verbs.name(run.target)} {how}, so it "
                                           "was left there")
                return
            if await self.verbs.has_left(run.node, run.target) and not await self._out_for_a_link(run):
                await self._moved_by_hand(run, now)
                return
        if run.phase == STARTING and await self.verbs.has_left(run.node, run.target) and not await self._out_for_a_link(run):
            await self._failed(run, START, now, "the dashboard was stopped as it started, and it was not linked before its end")
            run.phase, run.tried = UNDOING, now
        if not run.gone:
            if run.phase != UNDOING:
                run.phase = ENDING
                self.store.save(run)
            if not await self._drop_scheduled(run, now):
                return
            now = max(now, self.alerts.clock())
        await self._put_back(run, now)

    async def _out_for_a_link(self, run: Run) -> bool:
        """Whether the run's node is a bridge that left the target for an outside link and is to go back there: still on
        its scheduled link, unless someone linked it somewhere else since."""
        saved = self._saved_drop(run)
        return saved is not None and saved.hub == run.target and not self._elsewhere(
            run, await self.verbs.links_now(run.node, run.target))

    async def is_off(self, run: Run) -> bool:
        """Whether the link the run made is gone and isn't coming back by itself. Raises Unread when it can't be told."""
        return run.made and await self.verbs.has_left(run.node, run.target) and not await self._out_for_a_link(run)

    def _saved_drop(self, run: Run) -> BridgeDrop | None:
        return self.verbs.bridge_watch.saved_drop(run.node) if run.node in self.verbs.bridges else None

    async def _drop_scheduled(self, run: Run, now: float) -> bool:
        """Drop the link the run made, unless a stop came just after that; False when it is still there, which is told."""
        link, commands = Link(run.node, run.target), []

        async def plan() -> Change:
            return self.verbs.plan(run.node, run.target, "",
                                   drop=[] if await self.verbs.has_left(run.node, run.target) else [link])

        async def take_out() -> bool:
            outcome = await self._carry_out(run, plan)
            error = outcome.error
            if outcome.ok and not await self.verbs.has_left(run.node, run.target, self.verbs.confirm_seconds):
                error = f"{self.verbs.name(run.node)} is still linked to {self.verbs.name(run.target)}"
            if error:
                await self._trouble(run, now, error, outcome.commands)
                return False
            commands.extend(outcome.commands)
            return True

        if not await self.verbs.bridge_watch.leaves_for_good(run.node, run.target, take_out):
            return False
        run.gone = True
        self.store.save(run)
        if commands:
            self.dropped(run)
            self._log(run, END, now, *commands)
            if run.phase == ENDING:
                self._left[run.id] = self.alerts.clock()
                if run.node not in self.verbs.repeaters:
                    # Before an old link can lead to an outside node again.
                    await self._tell_end(run, AFTER, self._before_next(run), END_ALERT)
        return True

    async def _moved_by_hand(self, run: Run, now: float) -> None:
        """The node left the target during the window: whoever did that decided where it is now."""
        where = self._names(self.verbs.dialed_out(run.node, await self.verbs.links_now(run.node, run.target)))
        if not where and (saved := self._saved_drop(run)) is not None:
            where = self.verbs.name(saved.hub)  # out of it for an outside link just now
        text = (f"{self.verbs.name(run.node)} had already left {self.verbs.name(run.target)}, so it was left "
                f"{f'on {where}' if where else 'with no link it dialed'}")
        if not where and run.dropped:
            # Taken off by hand, or the link was lost: either way it isn't where it was before.
            await self.flag(run.node, self._told(run.name, text), now)
        await self._over(run, now, text)

    def _elsewhere(self, run: Run, links: dict[str, dict]) -> list[str]:
        """What the node dialed that the run knows nothing of, so that someone else did."""
        known = {run.target, *(item.remote for item in run.dropped), *_leftovers(run)}
        return [other for other in self.verbs.dialed_out(run.node, links) if other not in known]

    def _names(self, nodes: Iterable[str]) -> str:
        return " and ".join(map(self.verbs.name, nodes))

    async def _put_back(self, run: Run, now: float) -> None:
        """Make each dropped link that isn't there again, as it was, without waiting for one before the next."""
        node, target = self.verbs.name(run.node), self.verbs.name(run.target)

        def again(item: Dropped) -> Callable[[], Awaitable[Change]]:
            async def plan() -> Change:
                await self.verbs.bridge_watch.settled(run.node, item.remote)  # one that is about to go isn't back
                links, silent = await self.verbs.placed(run.node, run.target)
                # What an unfinished move was to drop and the start couldn't either goes once the bridge is back (#344).
                old = await self._to_drop(run, [other for other in run.dropped if other.leaving and not other.gone], links)
                if item.remote not in links and not self._elsewhere(run, links):
                    # Someone may have put it into a hub that went silent since: that one is waited for while its last
                    # read is recent. Otherwise only the old link's hub has to answer.
                    if had := [hub for hub in self._elsewhere(run, dict.fromkeys(sorted(silent), {})) if self.verbs.had(hub, run.node)]:
                        raise Unread(f"{self._names(had)} isn't answering, and had {node} when it last did")
                    links = await self.verbs.links_now(run.node, run.target, item.remote)
                if item.remote in links:
                    return self.verbs.plan(run.node, run.target, "", drop=old if is_established(links[item.remote]) else [])
                if run.target in links:
                    raise _LeftAlone(f"{node} has been linked to {target} again since")
                if elsewhere := self._elsewhere(run, links):
                    raise _LeftAlone(f"{node} has been linked to {self.verbs.name(elsewhere[0])} since")
                if why := await self._unwelcome(item.link):
                    raise _LeftAlone(why)
                keeps = await self._refuse_kept_out(run, item, now)
                change = self.verbs.plan(run.node, run.target, "", add=[replace(item.link, up=bool(old))], drop=old)
                change.keeps = keeps
                return change

            return plan

        await self._watch_unread(run, now, only=_leftovers(run))
        if run.target in await self.verbs.links_now(run.node, run.target):
            # Dropped and seen gone, so someone has linked it since, while an old link could not be made.
            await self._over(run, now, f"{node} has been linked to {target} again since, so it was left there", tell=True)
            return
        refused, commands, trying, amiss, later = [], [], [], [], []
        for item in run.dropped:
            if item.back or item.leaving:
                continue
            try:
                outcome = await self._carry_out(run, again(item))
            except _LeftAlone as why:
                amiss.append(f"{self.verbs.name(item.remote)} was not linked again: {why}")
                await self._failed(run, RESTORE, now, amiss[-1], target=item.remote)
                item.back = True
                continue
            except _BackLater as why:
                await self.verbs.bridge_watch.comes_later(why.drop, why.keeps)
                later.append(str(why))
                item.back = True
                continue
            if not outcome.ok:
                refused.append(outcome.error)
                commands += outcome.commands
                continue
            if outcome.commands:
                self._log(run, RESTORE, now, *outcome.commands, *self.verbs.kept_in(outcome.change.keeps), target=item.remote)
            trying.append(item)
        # One that was still connecting when it was dropped isn't expected to come up now either, only to be dialed.
        up = await asyncio.gather(*(self.verbs.comes_up(item.link, END_PATIENCE) for item in trying if item.link.up))
        came_up = [item for item, came in zip([item for item in trying if item.link.up], up, strict=True) if came]
        for item in [item for item in trying if item not in came_up]:
            try:
                undialed = item.link.permanent is not False and await self.verbs.has_left(run.node, item.remote)
            except VerbError as exc:
                undialed = str(exc)
            # Taken, but it isn't even being dialed, or that can't be told. Made again for a while.
            tries = self._undialed.setdefault((run.id, item.remote), [])
            if undialed is True:
                tries.append(now)
            if undialed and (isinstance(undialed, str) or now - tries[0] < UNDIALED or len(tries) < UNDIALED_TRIES):
                refused.append(undialed if isinstance(undialed, str) else f"{self.verbs.name(item.remote)} did not come up")
                trying.remove(item)
            elif undialed or item.link.up:
                then = f"{node} doesn't even keep dialing it, so link it by hand" if undialed \
                    else "It is not permanent, so it may have to be linked by hand" if item.link.permanent is False \
                    else "It is permanent, so it keeps trying"
                amiss.append(f"{self.verbs.name(item.remote)} did not come up. {then}")
                await self._failed(run, RESTORE, now, amiss[-1], target=item.remote)
        for item in trying:
            item.back = True
        self.store.save(run)
        if refused:
            await self._trouble(run, now, "; ".join(refused), commands)
            return
        try:
            here = await self.verbs.links_now(run.node, run.target)
        except Unread:
            here = {item.remote: {} for item in run.dropped}  # each came up, or was told otherwise
        back = self._names(item.remote for item in run.dropped if item.remote in here)
        left = self._left.pop(run.id, -math.inf)
        if run.node in self.verbs.repeaters and self.alerts.clock() - left <= AFTER_ALERT:
            confirming = self._work(("confirmation", run.id), self._tell_end(run, AFTER, self._next_after(run, now), AFTER_ALERT))
            self._confirming.append(confirming)
            if wanted(run.alerts[AFTER]):
                self._telling[("run", run.id, AFTER)] = _Telling(run)  # from now on: the run itself is over before that has begun
                confirming.add_done_callback(lambda _done: self._telling.pop(("run", run.id, AFTER), None))
        await self._over(run, now, f"ended, but {'; '.join(amiss)}" if amiss
                         else f"ended, and {'; '.join(later)}" if later
                         else f"ended, back on {back}" if back else "ended, with no link to put back",
                         in_a_hub=any(item.remote in here for item in run.dropped if item.remote in self.verbs.hubs))

    async def _refuse_kept_out(self, run: Run, item: Dropped, now: float) -> list[BridgeKeep]:
        """Raise _BackLater when an old link is a bridge's to a hub that the watcher is to bring it to, as it can't join that
        one now. Returns the choices to make it with: what hubs' runs keep it in for."""
        if run.node not in self.verbs.bridges or item.remote not in self.verbs.hubs:
            return []
        keeps = await self._kept_by_hubs(run.node, item.remote)
        answer = await self.verbs.bridge_watch.may_join(run.node, item.remote, Asks.WAY_HOME, keeps)
        if answer.verdict is Verdict.LATER:
            cause = answer.drop_for
            raise _BackLater(answer.why, cause and BridgeDrop(run.node, item.remote, item.link.mode, item.link.permanent,
                                                              cause.source, cause.remote, now), keeps)
        return keeps

    async def _unwelcome(self, link: Link) -> str:
        """Why an old link must not be made again as the links are now; "" when it may."""
        hubs = self.verbs.hubs
        if link.a not in hubs or link.b not in hubs:
            return ""
        if link.b in self.verbs.partner_hubs:
            theirs = await self.verbs.links_now(link.b)
            joined = [hub for hub in hubs if hub in theirs]
            if joined:
                return f"it is in {self.verbs.name(joined[0])} now"
        try:
            self.verbs.refuse_loop([link], await self.verbs.hub_links())
        except VerbError as exc:
            return str(exc)
        return ""

    # ---- the alerts ----

    def _alert(self, item: ScheduledLink | Run, which: str, of: tuple[str, int, str]) -> Alert | None:
        """One alert of a link or of its run, with its words; None when it is off or ``item`` has none such.

        Never raises, since an end goes by it: words that can't be said are for ``AlertPlayer`` to refuse.
        """
        say = item.alerts[which]
        if which not in alerts_of(item.node, self.verbs) or not wanted(say):
            return None
        forms, unsayable = ("",), ""
        try:
            if say.play == STANDARD:
                forms = self.words.standard(which, item)
            elif say.play == TEXT:
                forms = (self.words.own(say.text, item),)
        except SoundError as exc:
            unsayable = str(exc)
        return Alert(of, item.node, LOCAL if item.node in self.verbs.repeaters else LINKS, item.owner, say, forms[0],
                     forms[1:], unsayable)

    def _to_warn(self, link: ScheduledLink, now: float) -> float | None:
        """The start whose warning is to be got ready now, if there is one."""
        begins = None if ("warning", link.id) in self._working else self._unwarned(link, now)
        return begins if begins is not None and begins <= now + self.lead + AHEAD else None

    def _unwarned(self, link: ScheduledLink, now: float) -> float | None:
        """The next start, if it has a warning that is still to come."""
        if link.checked is None or BEFORE not in alerts_of(link.node, self.verbs) or not wanted(link.alerts[BEFORE]):
            return None
        begins = self._upcoming(link, link.checked, now)[1]
        return begins if begins is not None and begins > now and begins != link.warned else None

    def alert_due(self, node: str) -> float:
        """When the next alert on a repeater may be due, at the soonest: ``Turns`` goes by it. The past while one is to play,
        infinity when none is known of. One that no longer applies isn't due, though its own wait may still go on.

        Asking has an alert that waits looked at again, whether it applies (``_Telling``)."""
        now = self.alerts.clock()

        def plays(items: Iterable[ScheduledLink | Run]) -> Iterator[Any]:
            return (item for item in items if item.node == node and not self.barred(item.owner, [node]))

        moot = set()
        for of, telling in self._telling.items():
            if telling.of.node == node:
                telling.kept.set()
                if telling.moot:
                    moot.add(of)
        due = [now for item in plays(telling.of for of, telling in self._telling.items() if of not in moot)
               if not (self._changed(item) if isinstance(item, ScheduledLink) else self.has_moved(item))]
        due += [begins - self.lead for link in plays(self.store.links()) if link.enabled and not link.broken
                and ("link", link.id, BEFORE) not in moot and (begins := self._unwarned(link, now)) is not None]
        # When the warning before it goes back doesn't apply, the end has nothing to tell either.
        due += [self._end_alert_due(run, now) for run in plays(self.store.runs())
                if run.made and not run.broken and ("run", run.id, GOING_BACK) not in moot]
        return min(due, default=math.inf)

    def _end_alert_due(self, run: Run, now: float) -> float:
        """When the first alert of the run's end that is still to come may be due. While it plays, or waits to, it is in
        ``_telling``."""
        confirms = wanted(run.alerts[AFTER])
        if run.gone:
            return now if confirms and now - self._left.get(run.id, -math.inf) <= AFTER_ALERT else math.inf
        if run.tried is not None or self.has_moved(run):
            return math.inf  # it can be hours until it works, or there is nothing to tell
        if run.phase in BEFORE_END:
            if not confirms and not wanted(run.alerts[GOING_BACK]):
                return math.inf
            return max(run.ends, min(self.wait.soonest(run, now), self.latest_end(run, now)))
        return now if confirms and run.phase in (LEAVING, ENDING) else math.inf

    async def _warn(self, link: ScheduledLink, begins: float) -> None:
        """Get the warning of a start ready, and play it when it is due."""
        alert = self._alert(link, BEFORE, ("link", link.id, BEFORE))
        self.alerts.prepare(alert)
        await self.alerts.sleep(max(0.0, begins - self.lead - self.alerts.clock()))
        if self._changed(link):
            return  # the next tick looks at it as it is now

        async def still() -> str:
            if self._changed(link):
                return "it was paused, changed or removed meanwhile"
            return self.barred(link.owner, [link.node]) or await self._wont_start(link)

        def dealt_with() -> None:
            if not self._changed(link):
                self.store.warned(link.id, begins)

        await self._tell(link, BEFORE, alert, Upcoming(begins, "the start"), WARNING_WAIT, still, dealt_with)

    async def _wont_start(self, link: ScheduledLink) -> str:
        """Why the start would change nothing as things are now; "" when it goes ahead."""
        try:
            await self.verbs.links_now(link.node, link.target)
            if await self.verbs.already_moved(link.node, link.target):
                return f"{self.verbs.name(link.node)} is on {self.verbs.name(link.target)} already"
            change = await self.verbs.take(link.node, link.target)
        except VerbError as exc:
            return str(exc)
        return self.barred(link.owner, sorted(change.touches | self.verbs.allows(link.node, link.target)))

    def _prepare_ends(self, runs: Iterable[Run], now: float) -> None:
        """Have the alerts of an end ready when its pause comes, not all the time that it waits for one."""
        for run in runs:
            if run.made and run.phase in BEFORE_END and (self.wait.is_near(run, now, AHEAD) or run.ends - AHEAD <= now and (
                    self._next_after(run, now).at - CLEAR_BEFORE - AHEAD <= now)):
                self._prepare_end(run)

    def _prepare_end(self, run: Run) -> None:
        for which in (GOING_BACK, AFTER):
            if alert := self._alert(run, which, ("run", run.id, which)):
                self.alerts.prepare(alert)

    def _before_next(self, run: Run) -> Upcoming:
        """When an alert between the steps of an end has to be over, and what for."""
        coming = self._next_after(run, self.alerts.clock())
        return coming._replace(at=coming.at - END_ROOM)

    async def _tell_end(self, run: Run, which: str, by: Upcoming, wait: float) -> None:
        alert = self._alert(run, which, ("run", run.id, which))
        if alert is None:
            return
        node, target = self.verbs.name(run.node), self.verbs.name(run.target)

        async def still() -> str:
            if barred := self.barred(run.owner, [run.node]):
                return barred
            try:
                linked = run.target in await self.verbs.links_now(run.node, run.target)
            except VerbError as exc:
                return str(exc)
            if linked == (which == GOING_BACK):
                return ""
            return f"{node} is linked to {target} again" if linked else f"{node} had already left {target}"

        await self._tell(run, which, alert, by, wait, still)

    async def _tell(self, item: ScheduledLink | Run, which: str, alert: Alert, by: Upcoming, wait: float,
                    still: Callable[[], Awaitable[str]], dealt_with: Callable[[], None] = lambda: None) -> None:
        """Play an alert or log why not. Nothing that goes wrong with it gets any further: the links matter more."""
        clock, title = self.alerts.clock, TITLES[which]
        telling = self._telling[alert.of] = _Telling(item)
        watching = asyncio.create_task(telling.watch(still), name="scheduled link alert watch")

        def starts(nodes: set[str], until: float) -> str:
            coming = self._next_start(lambda other: bool({other.node, other.target} & nodes), clock())
            return coming.what if coming.at < until else ""

        def played(what: str) -> None:
            self._log(item, ALERT, clock(), f"{title}: played {what}")

        try:
            await self.alerts.play(alert, by=by.at, before=by.what, wait=wait, still=still, starts=starts,
                                   sending=dealt_with, played=played)
        except Skip as exc:
            dealt_with()
            self._log(item, ALERT, clock(), f"{title}: skipped: {exc}", result=REFUSED)
        except Exception as exc:
            if not isinstance(exc, Broken):
                log.exception("scheduled links: %s: %s failed", item.name, title)
            why = f"{title}: failed: {exc if isinstance(exc, Broken) else UNEXPECTED}"
            dealt_with()
            self._log(item, ALERT, clock(), why, result=FAILED)
            await self.flag(item.node, self._told(item.name, why), clock())
        finally:
            watching.cancel()
            self._telling.pop(alert.of, None)

    # ---- sending and telling ----

    async def _carry_out(self, run: Run, plan: Callable[[], Awaitable[Change]]) -> Outcome:
        """``Verbs.carry_out`` for the run, waiting its turn. A plan that can't be made is a change that failed."""
        try:
            return await self.verbs.carry_out(plan, run.owner, undo=False, wait=BUSY_SECONDS)
        except VerbError as exc:
            return Outcome(False, "", [], str(exc))

    @staticmethod
    def _told(name: str, text: str) -> str:
        return f'Scheduled link "{name}": {text}'

    def _log(self, run: Run | ScheduledLink, action: str, now: float, *parts: str, target: str = "", result: str = DONE) -> None:
        self.record(run.owner, action, node=run.node, target=target or run.target, peer="schedule", result=result,
                    detail=" · ".join([run.name, *filter(None, parts)]), now=now)

    async def _skipped(self, item: ScheduledLink | Run, now: float, why: str) -> None:
        """A start that isn't made, or isn't carried on with: log it, raise the ⚠ and say so in the list."""
        self._log(item, START, now, f"skipped: {why}", result=REFUSED)
        self.store.report(item.link_id if isinstance(item, Run) else item.id, now, f"skipped: {why}")
        await self.flag(item.node, self._told(item.name, f"skipped: {why}"), now)

    async def _failed(self, run: Run, action: str, now: float, why: str, commands: Iterable[str] = (), target: str = "") -> None:
        self._log(run, action, now, f"failed: {why}", *commands, target=target, result=FAILED)
        self.store.report(run.link_id, now, f"failed: {why}")
        await self.flag(run.node, self._told(run.name, f"failed: {why}"), now)

    async def _trouble(self, run: Run, now: float, why: str, commands: Iterable[str] = ()) -> None:
        """The end can't be done now. Told once, then tried again each tick until it works or ``GIVE_UP`` has passed."""
        why = why.rstrip(".")
        if run.tried is None:
            run.tried = now
            self.store.save(run)
            await self._failed(run, END, now, f"{why}. It is tried again until it works", commands)
        elif now - run.tried >= GIVE_UP:
            await self._failed(run, END, now, f"{why}. It was given up; put {self.verbs.name(run.node)} back by hand", commands)
            self._close(run, now)
            await self.changed()

    async def _over(self, run: Run, now: float, text: str, tell: bool | None = None, *,
                    in_a_hub: bool = False) -> None:
        """The run is done. That is told, but a start that failed has been told already unless ``tell`` is True.
        ``in_a_hub`` is whether the node was put back into one."""
        tell = run.phase != UNDOING if tell is None else tell
        self._close(run, now, in_a_hub=in_a_hub)
        self._left.pop(run.id, None)
        if tell:
            self._log(run, END, now, text)
            self.store.report(run.link_id, now, text)
        await self.changed()

    def _close(self, run: Run, now: float, *, in_a_hub: bool = False) -> None:
        """The run is over, and is kept only to watch the silent hubs that may still have its node.

        That is wrong when it is from a scheduled link, and when the node was put back into another hub. Who may not
        take it from that hub leaves it there.
        """
        home = {item.remote for item in run.dropped}
        left = {hub: comes_back for hub, comes_back in run.unread.items() if hub not in home and self._still_unread(run, hub) and (
            not comes_back or in_a_hub and not self.barred(run.owner, [run.node, hub]))}
        if not left or run.phase == WATCHING:
            self.store.end(run)
            return
        for hub in run.unread.keys() - left.keys():
            self.store.hub_read(hub, run=run)
        run.phase, run.tried, run.gone, run.dropped, run.unread = WATCHING, now, True, [], left
        self.store.save(run)


def _leftovers(run: Run) -> set[str]:
    """The silent hubs that may still have the run's node from a scheduled link that is over."""
    return {hub for hub, comes_back in run.unread.items() if not comes_back}


def _undropped(run: Run) -> list[Dropped]:
    """The old links that the start was to drop and that were never seen gone."""
    return [item for item in run.dropped if not item.gone] if run.made else []
