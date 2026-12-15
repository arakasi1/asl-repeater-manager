"""The scheduled link runner (fork feature, arakasi1/sm-elite#148): starts and ends scheduled links on time.

``tick(now)`` is the one entry point. The engine calls it every 10 s and doesn't
wait for it: a tick returns when the work it started is done, which for a link
that won't come up is 12 s or more, and a tick meanwhile leaves that work alone.

**The start** is a Move or a Link to (verbs.py): the new link is confirmed before
the old ones are dropped (ADR 0002), so a start that fails leaves the node where
it was. A node already on the target is sent nothing, and the end leaves its link.

**The end** waits for a pause in the traffic first (end_wait.py). Then, if the node
is still on the target, it goes the other way round: it drops the scheduled link
first and then makes the old ones again. Confirming them first would put the node
in two hubs at once, or bridge an outside net into the hub, for as long as an old
link takes; and one that won't come up must not keep the node on the target. So
the node is alone for a moment. That cuts nobody off from control: a repeater
with ``control = direct`` is commanded over its own AMI login, not over its links,
and a hub keeps the repeaters and callers in it. An old link that doesn't come up
is left trying (a permanent one is redialed) and reported.

**Restarts.** A run's phase and dropped links are saved before the commands they
stand for are sent, and every step first reads the links that are there. So a run
cut short between any two commands carries on from what it finds. An end that
can't be done, because a node isn't answering or refuses, is tried again each
tick for ``GIVE_UP`` seconds.

A scheduled link runs with its owner's rights as they are when it starts. The end
doesn't ask: whoever lost them since, the node still has to be put back.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Coroutine, Iterable
from dataclasses import replace
from datetime import tzinfo
from typing import Any

from .actions import DONE, FAILED, REFUSED
from .end_wait import CLEAR_BEFORE, EndWait
from .schedule import ACTIONS, LINK_ACTIONS, VERB_ACTIONS, Job, next_run, run_label
from .schedule_verbs import IN_PLACE
from .scheduled_links import (
    ENDING, LEAVING, LINKED, LOCAL_WAIT, STARTING, UNDOING, WAITING, Run, ScheduledLink, ScheduledLinkStore, seats,
)
from .verbs import Change, Link, Outcome, VerbBusy, VerbError, Verbs

log = logging.getLogger("smelite")

# A start found later than this was missed, not slow: a restart takes less.
LATE_START = 120.0
# How long the end of a run keeps being tried while a node isn't answering or refuses. Under a day, so a daily one isn't held up.
GIVE_UP = 12 * 3600.0
# How long a change waits for another one to the same nodes: several repeaters moving into one hub take turns.
BUSY_SECONDS = 120.0
# How long a scheduled action waits for an end due in the same minute on its nodes, when that one takes its time.
MAKE_WAY = 30.0
# The scheduled actions that change links. A sound or a command is no reason to cut a conversation short.
LINKING = LINK_ACTIONS | VERB_ACTIONS | {"disconnect_all"}
# The phases in which the node is still on the target.
ON_TARGET = (LINKED, WAITING, LOCAL_WAIT, LEAVING)

UNEXPECTED = "an unexpected error, see the service's log"

START, WAIT, END, RESTORE = "scheduled link start", "scheduled link wait", "scheduled link end", "scheduled link restore"


class ScheduledLinkRunner:
    """Carries out the scheduled links in ``store`` through ``verbs``.

    ``barred`` says why an owner may not act on some nodes now, ``record`` writes
    the action log and ``flag`` raises the ⚠ on a node (``Engine.owner_barred``,
    ``record`` and ``flag_failure``). ``changed`` is called whenever a run starts,
    moves on or ends, and ``dropped`` as the link a run made is dropped. ``wait``
    decides when an end goes ahead, and ``actions`` are the Schedule dialog's,
    which an end makes way for.
    """

    def __init__(self, store: ScheduledLinkStore, verbs: Verbs, *, barred: Callable[[str, Iterable[str]], str],
                 record: Callable[..., None], flag: Callable[[str, str, float], Awaitable[None]],
                 changed: Callable[[], Awaitable[None]], wait: EndWait, actions: Callable[[], Iterable[Job]],
                 dropped: Callable[[Run], None] = lambda run: None,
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
        self.zone = zone
        # Whether an end is waiting or near, so every hub and repeater must be polled, page open or not.
        self.listening = False
        # Starts ("link", id) and runs ("run", id) a tick is working on.
        self._working: set[tuple[str, int]] = set()
        # Why a start that is due hasn't happened yet, by scheduled link.
        self._waiting: dict[int, str] = {}

    async def tick(self, now: float) -> None:
        """End and start what is due at ``now``; returns when that is done."""
        under_way = self.store.runs()
        self.listening = self.wait.listens(under_way, now)
        runs = [run for run in under_way if ("run", run.id) not in self._working
                and (run.phase != LINKED or run.ends <= now)]
        ends = {run.id: self._work(("run", run.id), self._continue(run, now)) for run in runs}
        work = list(ends.values())
        try:
            for link in self.store.links():
                if not link.enabled or ("link", link.id) in self._working:
                    continue
                begins = await self._due(link, now)
                if begins is not None:
                    # Where one window ends as another starts, the start finds the links put back.
                    first = [ends[run.id] for run in runs if self._meets(run, link)]
                    work.append(self._work(("link", link.id), self._start(link, begins, now, first)))
            await asyncio.gather(*work)
        finally:
            for task in work:  # only cancelled ones are left
                task.cancel()

    def link_names(self) -> dict[str, dict[str, str]]:
        """The name of the scheduled link that made each link now up: {node that was linked: {target: name}}."""
        found: dict[str, dict[str, str]] = {}
        for run in self.store.runs():
            if run.made and run.phase in (*ON_TARGET, ENDING):
                found.setdefault(run.node, {})[run.target] = run.name
        return found

    def _work(self, key: tuple[str, int], work: Coroutine[Any, Any, None]) -> asyncio.Task[None]:
        """Run ``work`` as a task, with ``key`` kept from other ticks until it is done."""
        async def guarded() -> None:
            try:
                await work
            except Exception:
                # What is saved says how far it got, so the next tick carries on.
                log.exception("scheduled links: %s %s failed", *key)
                if key[0] == "link":
                    self._waiting[key[1]] = UNEXPECTED

        self._working.add(key)
        task = asyncio.create_task(guarded())
        task.add_done_callback(lambda _done: self._working.discard(key))
        return task

    def _meets(self, run: Run, link: ScheduledLink | Job) -> bool:
        """Whether the two share a node, or both join two of our hubs, which can close a loop."""
        hubs = set(self.verbs.hubs)
        return bool({run.node, run.target} & {link.node, link.target}) or {run.node, run.target, link.node, link.target} <= hubs

    # ---- what is due ----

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
            why = self._waiting.pop(link.id, "") or "the dashboard wasn't running at its start time"
            await self._skipped(link, now, f"{why} ({run_label(missed, self.zone)})")
        return begins if begins is not None and begins <= now else None

    def _upcoming(self, link: ScheduledLink, checked: float, now: float) -> tuple[float | None, float | None]:
        """The link's starts after ``checked``: the last one it is too late for now, and the first one it isn't."""
        missed = None
        begins = link.next_start(checked, self.zone)
        while begins is not None and begins <= now - LATE_START:
            missed = begins
            begins = link.next_start(begins, self.zone)
        return missed, begins

    def _coming(self, run: Run, now: float) -> str:
        """What else starts on the run's nodes within ``CLEAR_BEFORE``, or is due already; "" for nothing.

        Next week's start of the run's own link counts like any other.
        """
        for link in self.store.links():
            if link.enabled and self._meets(run, link):
                checked = now if link.checked is None else min(now, link.checked)
                begins = self._upcoming(link, checked, now)[1]
                if begins is not None and begins - CLEAR_BEFORE <= now:
                    return f'"{link.name}" starts {run_label(begins, self.zone)}'
        for job in self.actions():
            if job.enabled and job.action in LINKING and self._meets(run, job):
                # From a minute back, so that one due this minute is still to come.
                begins = next_run(job.days, job.date, job.at, now - 60, self.zone)
                if begins is not None and begins - CLEAR_BEFORE <= now:
                    what = " ".join(filter(None, [ACTIONS[job.action], job.target and self.verbs.name(job.target)]))
                    return f"the scheduled {what} on {self.verbs.name(job.node)} runs {run_label(begins, self.zone)}"
        return ""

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
        taken = seats(link.node, link.target, self.verbs)
        held = next((run for run in self.store.runs() if taken & seats(run.node, run.target, self.verbs)), None)
        try:
            if held:
                raise VerbError(f'"{held.name}" has not ended yet')
            await self.verbs.links_now(link.node)
            in_place = await self.verbs.already_moved(link.node, link.target)
        except VerbError as exc:
            # Not answering, or linked to the target in some other way, still connecting for one. Looked at again each
            # tick until it is too late (``_due``).
            self._waiting[link.id] = str(exc)
            return
        self._waiting.pop(link.id, None)
        run = Run(link.id, link.name, link.node, link.target, link.owner, begins, link.ends_after(begins, self.zone))
        if in_place:
            run.phase, run.made = LINKED, False
            self.store.begin(link, run)
            self._in_place(run, now)
            return
        try:
            change = await self.verbs.take(link.node, link.target)
            refusal = self.barred(link.owner, sorted(change.touches))
        except VerbError as exc:
            refusal = str(exc)
        if self._changed(link):
            return
        if refusal:
            self.store.checked(link, begins)
            await self._skipped(link, now, refusal)
            return
        run.remember(change.dropped)
        self.store.begin(link, run)
        self._working.add(("run", run.id))
        try:
            await self._take(run, now, change)
        finally:
            self._working.discard(("run", run.id))

    def _changed(self, link: ScheduledLink) -> bool:
        """Whether the link was paused, edited or removed since it was read."""
        now = self.store.get(link.id)
        return now is None or not now.enabled or now.settings() != link.settings()

    async def _take(self, run: Run, now: float, change: Change | None = None) -> None:
        """Take the node to the target: by ``change``, already planned and checked, or from wherever a stop left it.

        Every plan made here is checked against the owner's rights before anything is saved or sent, since the links
        may have changed, and with them the nodes it touches.
        """
        resumed = change is None

        async def plan() -> Change:
            if not resumed:
                run.dropped = []  # nothing was sent while this waited, so only the links there now count
            links = await self.verbs.links_now(run.node)
            if run.target not in links:
                planned = await self.verbs.take(run.node, run.target)
            elif resumed:
                # Made before the stop: only the old links are left to drop.
                if not await self.verbs.comes_up(Link(run.node, run.target)):
                    raise VerbError(f"{self.verbs.name(run.target)} did not come up")
                planned = self.verbs.plan(run.node, run.target, "", drop=[
                    item.link for item in run.dropped if item.remote in links])
            else:
                # Someone put it there meanwhile, so the end leaves it.
                await self.verbs.already_moved(run.node, run.target)
                run.made = False
                planned = self.verbs.plan(run.node, run.target, "")
            refusal = self.barred(run.owner, sorted(planned.touches))
            if refusal:
                raise VerbError(refusal)
            run.remember(planned.dropped)
            self.store.save(run)
            return planned

        try:
            outcome = await self._carry_out(run, plan, change)
        except VerbError as exc:
            outcome = Outcome(False, "", [], str(exc))
        if not outcome.ok:
            await self._failed(run, START, now, outcome.error, outcome.commands)
        if not outcome.connected:
            run.phase, run.tried = UNDOING, now
            if not resumed and not outcome.commands:
                await self._over(run, now, "")  # it never sent anything, so whatever is linked now is someone else's
                return
            # Usually nothing is left to do. But a start cut short may have dropped old links, and a new link that
            # could not be taken back would land later.
            self.store.save(run)
            await self._end(run, now)
            return
        run.phase = LINKED
        self.store.save(run)
        if outcome.ok and run.made:
            until = f"until {run_label(run.ends, self.zone)}"
            self._log(run, START, now, *outcome.commands, until)
            self.store.report(run.link_id, now, f"linked {until}")
        elif outcome.ok:
            self._in_place(run, now)
        await self.changed()

    def _in_place(self, run: Run, now: float) -> None:
        self._log(run, START, now, IN_PLACE)
        self.store.report(run.link_id, now, IN_PLACE)

    # ---- the end ----

    async def _continue(self, run: Run, now: float) -> None:
        """Carry on with a run that a stop cut short, or whose end is due."""
        try:
            if run.phase != STARTING or run.ends <= now:
                if await self._may_end(run, now):
                    await self._end(run, now)
                return
            try:
                await self.verbs.links_now(run.node)
            except VerbError:
                return  # the next tick looks again
            await self._take(run, now)
        except Exception:
            log.exception("scheduled links: %s failed", run.name)
            await self._trouble(run, now, UNEXPECTED)

    async def _may_end(self, run: Run, now: float) -> bool:
        """Whether the end goes ahead now, or waits for a pause: judged each tick, and logged once for each phase it passes."""
        if not run.made or run.phase not in (LINKED, WAITING, LOCAL_WAIT):
            return True
        try:
            if run.target not in await self.verbs.links_now(run.node):
                return True  # moved by hand, so nothing will be dropped
        except VerbError:
            pass  # not answering: it isn't known to be quiet either, so the wait goes on
        while True:
            coming = self._coming(run, now)
            phase, why = self.wait.judge(run, now, coming)
            if phase == run.phase:
                return False
            run.phase = phase
            self.store.save(run)
            if phase == LEAVING:
                self._log(run, END, now, why)
                await self._pause_came(run, now, coming)
                return True
            self._log(run, WAIT, now, why)
            self.store.report(run.link_id, now, why)

    async def _pause_came(self, run: Run, now: float, coming: str) -> None:
        """Between the wait and the drop, forced ends included: the place for a spoken warning.

        ``coming`` is what else is about to start here, so there is a minute at most; "" for nothing. A restart after
        this goes straight to the drop.
        """

    async def _end(self, run: Run, now: float) -> None:
        """End the run, or have the next ticks try again when a node isn't answering."""
        try:
            await self._let_go(run, now)
        except VerbError as exc:
            await self._trouble(run, now, str(exc))

    async def _let_go(self, run: Run, now: float) -> None:
        """Drop the scheduled link if the node is still on it, then make the links the start dropped again."""
        node, target = self.verbs.name(run.node), self.verbs.name(run.target)
        if run.phase in ON_TARGET and not run.made:
            await self._over(run, now, f"{node} was on {target} before it started, so it was left there")
            return
        links = await self.verbs.links_now(run.node)
        if run.phase in ON_TARGET and run.target not in links:
            await self._moved_by_hand(run, now, links)
            return
        if run.phase != UNDOING:
            run.phase = ENDING
            self.store.save(run)
        if run.target in links:
            link = Link(run.node, run.target)
            outcome = await self._carry_out(run, self._only(run, drop=[link]))
            error = outcome.error
            if outcome.ok and not await self.verbs.goes_away(link):
                error = f"{node} is still linked to {target}"
            if error:
                await self._trouble(run, now, error, outcome.commands)
                return
            self.dropped(run)
            self._log(run, END, now, *outcome.commands)
            links = await self.verbs.links_now(run.node)
        await self._put_back(run, now, links)

    async def _moved_by_hand(self, run: Run, now: float, links: dict[str, dict]) -> None:
        """The node left the target during the window: whoever did that decided where it is now."""
        where = " and ".join(map(self.verbs.name, self.verbs.dialed_out(run.node, links)))
        text = (f"{self.verbs.name(run.node)} had already left {self.verbs.name(run.target)}, so it was left "
                f"{f'on {where}' if where else 'with no link it dialed'}")
        if not where and run.dropped:
            # Taken off by hand, or the link was lost: either way it isn't where it was before.
            await self.flag(run.node, self._told(run.name, text), now)
        await self._over(run, now, text)

    async def _put_back(self, run: Run, now: float, links: dict[str, dict]) -> None:
        """Make each dropped link that isn't there again, as it was, without waiting for one before the next."""
        node = self.verbs.name(run.node)
        old = {item.remote for item in run.dropped}
        elsewhere = [other for other in self.verbs.dialed_out(run.node, links) if other not in old | {run.target}]
        refused, commands, trying, amiss = [], [], [], []
        for item in run.dropped:
            if item.back:
                continue
            if item.remote not in links:
                why = (f"{node} has been linked to {self.verbs.name(elsewhere[0])} since" if elsewhere
                       else await self._unwelcome(item.link))
                if why:
                    amiss.append(f"{self.verbs.name(item.remote)} was not linked again: {why}")
                    await self._failed(run, RESTORE, now, amiss[-1], target=item.remote)
                    item.back = True
                    continue
                outcome = await self._carry_out(run, self._only(run, add=[replace(item.link, up=False)]))
                if not outcome.ok:
                    refused.append(outcome.error)
                    commands += outcome.commands
                    continue
                self._log(run, RESTORE, now, *outcome.commands, target=item.remote)
            trying.append(item)
        up = await asyncio.gather(*(self.verbs.comes_up(item.link) for item in trying if item.link.up))
        for item, came in zip([item for item in trying if item.link.up], up, strict=True):
            if not came:
                tries = "It is not permanent, so it may have to be linked by hand" if item.link.permanent is False \
                    else "It is permanent, so it keeps trying"
                amiss.append(f"{self.verbs.name(item.remote)} did not come up. {tries}")
                await self._failed(run, RESTORE, now, amiss[-1], target=item.remote)
        for item in trying:
            item.back = True
        self.store.save(run)
        if refused:
            await self._trouble(run, now, "; ".join(refused), commands)
            return
        back = " and ".join(self.verbs.name(item.remote) for item in run.dropped)
        await self._over(run, now, f"ended, but {'; '.join(amiss)}" if amiss
                         else f"ended, back on {back}" if back else "ended, with no link to put back")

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

    # ---- sending and telling ----

    def _only(self, run: Run, *, add: Iterable[Link] = (), drop: Iterable[Link] = ()) -> Callable[[], Awaitable[Change]]:
        """A plan of just these links, for ``_carry_out``."""
        async def plan() -> Change:
            return self.verbs.plan(run.node, run.target, "", add=add, drop=drop)

        return plan

    async def _carry_out(self, run: Run, plan: Callable[[], Awaitable[Change]], change: Change | None = None) -> Outcome:
        """Carry out ``change`` or a new plan, waiting while another change to its nodes runs and planning again then."""
        deadline = self.verbs.clock() + BUSY_SECONDS
        while True:
            try:
                return await self.verbs.carry_out(change or await plan(), run.owner, undo=False)
            except VerbBusy as exc:
                if self.verbs.clock() >= deadline:
                    return Outcome(False, "", [], str(exc))
            change = None
            await asyncio.sleep(self.verbs.confirm_poll)

    @staticmethod
    def _told(name: str, text: str) -> str:
        return f'Scheduled link "{name}": {text}'

    def _log(self, run: Run | ScheduledLink, action: str, now: float, *parts: str, target: str = "", result: str = DONE) -> None:
        self.record(run.owner, action, node=run.node, target=target or run.target, peer="schedule", result=result,
                    detail=" · ".join([run.name, *filter(None, parts)]), now=now)

    async def _skipped(self, link: ScheduledLink, now: float, why: str) -> None:
        """A start that never sent anything: log it, raise the ⚠ and say so in the list."""
        self._log(link, START, now, f"skipped: {why}", result=REFUSED)
        self.store.report(link.id, now, f"skipped: {why}")
        await self.flag(link.node, self._told(link.name, f"skipped: {why}"), now)

    async def _failed(self, run: Run, action: str, now: float, why: str, commands: Iterable[str] = (), target: str = "") -> None:
        self._log(run, action, now, *commands, f"failed: {why}", target=target, result=FAILED)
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
            self.store.end(run)
            await self.changed()

    async def _over(self, run: Run, now: float, text: str) -> None:
        """The run is done. A start that failed has been told already."""
        self.store.end(run)
        if run.phase != UNDOING:
            self._log(run, END, now, text)
            self.store.report(run.link_id, now, text)
        await self.changed()
