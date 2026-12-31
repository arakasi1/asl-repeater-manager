"""Scheduled actions: may this user save, resume or run this one, and what is due now.

These are the actions of the one schedule (schedule.py): links, plays, and commands
from commands.ini. Scheduled links are another thing (scheduled_links_runner.py).

**Two rules, on purpose.** ``check`` is asked about whoever asks for something, before
anything is saved, changed or run for them. When an action runs, by the clock or
by Run now, its owner is asked about instead (``_barred``). On a hub network the
schedule is for admins, but what an operator added before that keeps running, unless
it is a kind that was never for operators there (``commands.refuses_advanced``).
A scheduled message is the exception to both: operators keep those, from Announce,
whose routes and ``_barred`` go by ``message_schedule.may_schedule``.

An action runs as its owner. So whoever may resume or run one lends themselves
the owner's rights, which is why ``check`` has every way in, and a new one is a
new ``Way``.

``run_due`` runs what is set for a minute. A scheduled link that ends in the same
minute goes first. On a site with node roles a play has a task of its own. A Polite
one is got ready, which can mean making its speech, and then waits until its node is
quiet. A Priority one plays at once, so it is got ready in the minute before
(``get_ready``). That decides nothing: whether it runs is still up to ``run_due``,
and what was got ready is only used if it is what the action plays by then. Either
is dropped when someone changed it meanwhile.

A result starts with "skipped" when the action wasn't to run and with "failed" when it
didn't work. Either raises the ⚠, unless someone meant it to be so.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Collection, Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import Enum, auto
from typing import TYPE_CHECKING

from . import schedule_verbs
from .actions import DONE, FAILED, REFUSED
from .ami import AmiError
from .commands import action_command, check_command, refuses_advanced, refuses_schedule
from .hearers import WouldHear
from .message_schedule import is_message_schedule, may_schedule
from .schedule import ACTIONS, PRIORITY, VERB_ACTIONS, Job, ScheduleStore, validate
from .schedule_flags import ACTION, MESSAGE
from .verbs import Verbs, refused

if TYPE_CHECKING:
    from .auth import User
    from .command_result import Result
    from .config import Settings

log = logging.getLogger("asl_rm")

# How long Run now waits for a play before answering that it's still waiting.
RUN_NOW_WAIT = 5.0
UNEXPECTED = "failed: unexpected error, see the service's log"
# The settings of a play that say what goes out, where, how and as whose. Its days and times aren't among them.
WHAT_PLAYS = ("node", "action", "sound", "scope", "owner", "words", "mode")


class Way(Enum):
    """What someone can ask to have done with a scheduled action."""

    SAVE = auto()  # as it is now given: a new one, or what an edit makes of one
    EDIT = auto()  # one that is there, whatever it becomes
    PAUSE = auto()
    RESUME = auto()
    RUN = auto()
    REMOVE = auto()


class Why(Enum):
    """Why someone is refused."""

    NOT_OPERATOR = auto()  # nor an admin, or not logged in
    ADMINS_ONLY = auto()  # an operator, on a hub network
    NODE = auto()  # a node of ours that they may not control, or that isn't ours


class Refused(Exception):
    def __init__(self, why: Why):
        super().__init__(why.name)
        self.why = why


class StayedBusy(ValueError):
    """The node wasn't unkeyed for a moment in the time there was, so nothing played."""


class ChangedByHand(Exception):
    """Somebody paused, removed or edited a scheduled play while it waited, so it doesn't play."""


@dataclass(frozen=True)
class Ready:
    """A play that is got ready, for one time: whatever takes long is done, and nothing has gone out.

    ``current()`` is whether it can still play and is still what its job says, by the wording its message has now. When
    it isn't, the job is got ready again. It raises ValueError when nothing could be: a blank was added, say. ``play()``
    plays it at once, and raises WouldHear, ValueError or AmiError.
    """

    current: Callable[[], bool]
    play: Callable[[], Awaitable[object]]


def _same_play(one: Job, other: Job) -> bool:
    return all(getattr(one, key) == getattr(other, key) for key in WHAT_PLAYS)


class ScheduledActions:
    """Decides about and runs the actions in ``store``, which is None on a site that keeps none.

    ``account`` finds a user by name, and ``barred`` says why what a user scheduled may not
    act on some nodes now. ``send`` sends a command, ``record`` writes the action log and
    ``flag`` raises the ⚠ on a node. ``make_way`` returns once a scheduled link that ends
    now is out of an action's way.

    For the plays: ``sounds`` gives the names that can be scheduled, ``sayable`` raises
    ValueError when a job's message can't be said on its node, ``ready`` gets one ready to
    play (``Ready``), or raises ValueError or AmiError, and ``clear`` returns once a node is
    quiet or raises StayedBusy. ``play`` does it all in one go, for a site without node roles.
    """

    def __init__(self, store: ScheduleStore | None, settings: Settings, verbs: Verbs, *, account: Callable[[str], User | None],
                 barred: Callable[[str, Iterable[str]], str], send: Callable[[str, str], Awaitable[Result]],
                 record: Callable[..., None], flag: Callable[..., Awaitable[None]], make_way: Callable[[Job], Awaitable[None]],
                 sounds: Callable[[], Collection[str]], sayable: Callable[[Job], None], ready: Callable[[Job], Awaitable[Ready]],
                 clear: Callable[[str], Awaitable[None]], play: Callable[[Job], Awaitable[None]],
                 clock: Callable[[], float] = lambda: time.time()):
        self.store = store
        self.settings = settings
        self.verbs = verbs
        self.account = account
        self.barred = barred
        self.send = send
        self.record = record
        self.flag = flag
        self.make_way = make_way
        self.sounds = sounds
        self.sayable = sayable
        self.ready = ready
        self.clear = clear
        self.play = play
        self.clock = clock
        # The plays that are got ready, wait for their node or play now, by job id.
        self.plays: dict[int | None, asyncio.Task[str]] = {}
        # What is got ready for the next minute, by job id, with the job as it was then. None is what couldn't be.
        self._ahead: dict[int | None, tuple[Job, asyncio.Task[Ready | None]]] = {}
        self._making: set[asyncio.Task[Ready | None]] = set()

    # ---- may this user? ----

    def check_user(self, user: User | None) -> None:
        """Raise Refused unless ``user`` may use the schedule at all."""
        if user is None or not user.allows("operator"):
            raise Refused(Why.NOT_OPERATOR)
        if refuses_schedule(self.settings, user):
            raise Refused(Why.ADMINS_ONLY)

    def check(self, user: User | None, way: Way, job: Job) -> None:
        """Raise Refused unless ``user`` may do this with ``job``, and ValueError, with what to show, when nobody can.

        One to be saved is tidied up on the way (``schedule.validate``). Whether a sound can play on its node takes asking
        where that runs, so the routes ask ``Engine.check_reach`` for SAVE and RESUME, and ``ready`` does when it is due.
        """
        self.check_user(user)
        if not user.can_command(job.node):
            raise Refused(Why.NODE)
        # An admin may still change or remove one on a node that was taken off the site since.
        if (way is Way.SAVE or not user.allows("admin")) and job.node not in self.settings.monitored_ids():
            raise Refused(Why.NODE)
        if way is Way.SAVE:
            validate(job, nodes=self.settings.monitored_ids(), commands={item.command for item in self.settings.commands},
                     sounds=set(self.sounds()), verbs=self.settings.has_roles())
        # Pausing or removing one sends nothing.
        if way in (Way.SAVE, Way.RESUME, Way.RUN) and refused(user, schedule_verbs.check(self.verbs, job)):
            raise Refused(Why.NODE)
        if way in (Way.SAVE, Way.RESUME):
            self.sayable(job)

    def _barred(self, job: Job) -> str:
        """Why the job's owner may not have it run now; "" when they may."""
        if barred := self.barred(job.owner, [job.node]):
            return f"skipped: {barred}"
        owner = self.account(job.owner)
        if is_message_schedule(self.settings, job):  # the rule they are added by
            return "" if may_schedule(self.settings, owner, job.node) else f"skipped: {job.owner} may not control {job.node}"
        # For jobs saved before roles were set. Not refuses_schedule: an operator's other actions keep running.
        if refuses_advanced(self.settings, owner, job.action):
            return f"skipped: only admins may schedule {ACTIONS.get(job.action, job.action).lower()} on a hub network"
        return ""

    # ---- what is due, and Run now ----

    async def run_due(self, moment: datetime) -> None:
        """Run every job set for this minute; a one-time job turns itself off."""
        # Materialize first so a mid-scan store error cannot leave some jobs done
        # and still retry the whole minute. The Priority plays go first: a link action can take minutes.
        jobs = sorted(self.store.jobs(), key=lambda job: not self._is_priority(job))
        for job in jobs:
            if not job.runs_at(moment):
                continue
            try:
                await self.make_way(job)
                if self._plays_apart(job):  # the other actions don't wait for it
                    self._start_play(job)
                else:
                    await self.run(job)
            except Exception:
                log.exception("schedule: job %s failed", job.id)
                await self._flag_job(job, UNEXPECTED)
            finally:
                if job.date and moment.strftime("%H:%M") == job.times[-1]:
                    try:
                        self.store.set_enabled(job.id, False)
                    except Exception:
                        log.exception("schedule: could not disable one-time job %s", job.id)

    def get_ready(self, moments: Collection[datetime]) -> None:
        """Begin to get the Priority plays ready that are set for ``moments``, the minute to come, without waiting for it.

        Meant to be called again and again, after ``run_due``: one that is there already is left as it is.
        """
        coming = [job for job in self.store.jobs() if self._is_priority(job) and any(map(job.runs_at, moments))]
        # One that was paused, say. What a play that was just started is still to take stays.
        for job_id in self._ahead.keys() - {job.id for job in coming} - self.plays.keys():
            del self._ahead[job_id]
        for job in coming:
            if job.id not in self._ahead and not self._barred(job):
                task = asyncio.create_task(self._ready_ahead(job), name=f"ready-{job.id}")
                self._ahead[job.id] = job, task
                self._making.add(task)
                task.add_done_callback(self._making.discard)

    async def _ready_ahead(self, job: Job) -> Ready | None:
        try:
            return await self.ready(job)
        except Exception as exc:  # it is tried again when it is due, and only then has it failed
            log.info("schedule: job %s could not be got ready ahead: %s", job.id, exc)
            return None

    async def _from_ahead(self, job: Job) -> Ready | None:
        """What was got ready for ``job`` ahead, which is then no longer kept: it is for one play."""
        was, task = self._ahead.pop(job.id, (None, None))
        return await task if was is not None and _same_play(was, job) else None

    def under_way(self) -> list[asyncio.Task]:
        """All that runs in the background, for whoever stops the service."""
        return [*self.plays.values(), *self._making]

    async def run_now(self, job: Job, *, by: str, peer: str) -> str:
        """``run`` for Run now, which doesn't wait out a busy node."""
        if not self._plays_apart(job):
            return await self.run(job, by=by, peer=peer)
        task = self._start_play(job, by=by, peer=peer)
        done, _ = await asyncio.wait({task}, timeout=RUN_NOW_WAIT)
        if done:
            return task.result()
        if self._is_priority(job):
            return "still making the speech; Last run will say how it went"
        return f"waiting for {self.verbs.name(job.node)} to be unkeyed; Last run will say how it went"

    async def run(self, job: Job, *, by: str = "", peer: str = "schedule") -> str:
        """Run one job as its owner, store the result, and log it. ``by`` is whoever pressed Run now."""
        stopped, expected = None, False
        try:
            result = await self._run_job(job, by)
        except WouldHear as exc:  # nothing has to be put right, so it isn't flagged
            result, expected = f"skipped: {exc}", True
        except ChangedByHand as exc:  # the same
            result, expected = str(exc), True
        except asyncio.CancelledError as exc:
            # A play may have waited for minutes, so say it never played.
            if not self.settings.has_roles():
                raise
            result, stopped = "failed: the dashboard was stopped while this ran", exc
        self.store.finished(job.id, self.clock(), result)
        what = job.target or job.sound or job.template
        log.info("schedule: job %s (%s %s on %s) %s", job.id, job.action, what, job.node, result)
        self.record(
            by or job.owner,
            f"scheduled {ACTIONS.get(job.action, job.action).lower()}",
            node=job.node,
            target=what,
            detail=" · ".join(filter(None, [job.note, result])),
            peer=peer,
            result=REFUSED if result.startswith("skipped") else FAILED if result.startswith("failed") else DONE,
        )
        if result.startswith(("skipped", "failed")) and not expected:
            await self._flag_job(job, result)
        if stopped is not None:
            raise stopped
        return result

    async def _flag_job(self, job: Job, result: str) -> None:
        """Flag the node of a job that failed or was skipped."""
        # Operators keep the messages, so they get the flags of those.
        kind = MESSAGE if is_message_schedule(self.settings, job) else ACTION
        what = " ".join(filter(None, [ACTIONS.get(job.action, job.action), job.target or job.sound or job.template]))
        await self.flag(job.node, f"{what}: {result}", kind=kind)

    async def _run_job(self, job: Job, by: str) -> str:
        if barred := self._barred(job):
            return barred
        if job.action in VERB_ACTIONS:  # checked for whoever pressed Run now too
            users = [user for name in (job.owner, by) if name and (user := self.account(name))]
            # Run now doesn't wait for another change to its nodes: whoever pressed it can press it again.
            return await schedule_verbs.run_verb(self.verbs, job, users, **({"wait": 0.0} if by else {}))
        try:
            if job.action == "play":
                return await self._play(job)
            if job.action == "command":
                if job.template not in {item.command for item in self.settings.commands}:
                    return "skipped: that command is no longer in commands.ini"
                built = action_command("custom", job.node, job.target or None, template=job.template)
            else:
                built = action_command(job.action, job.node, job.target or None, permanent=job.permanent)
            check_command(built)
            if job.action != "command" and self.settings.has_roles():
                return await schedule_verbs.run_link(self.verbs, job, built)
            result = await self.send(built, job.node)
        except (AmiError, ValueError) as exc:
            return f"failed: {exc}"
        return f"ran {built} ({result.said})" if result.taken else f"failed: {result.why}"

    # ---- plays ----

    def _plays_apart(self, job: Job) -> bool:
        """With node roles, a play gets ready and waits in a task of its own."""
        return job.action == "play" and self.settings.has_roles()

    def _is_priority(self, job: Job) -> bool:
        return self._plays_apart(job) and job.mode == PRIORITY

    def _start_play(self, job: Job, *, by: str = "", peer: str = "schedule") -> asyncio.Task[str]:
        """Run a play that waits in the background; the task holds its result.

        A play still waiting from an earlier start isn't started again.
        """
        async def run() -> str:
            try:
                return await self.run(job, by=by, peer=peer)
            except Exception:
                log.exception("schedule: job %s failed", job.id)
                await self._flag_job(job, UNEXPECTED)
                return UNEXPECTED

        task = self.plays.get(job.id)
        if task is None:
            task = self.plays[job.id] = asyncio.create_task(run(), name=f"play-{job.id}")
            task.add_done_callback(lambda _task: self.plays.pop(job.id, None))
        return task

    async def _play(self, job: Job) -> str:
        if not self._plays_apart(job):
            await self.play(job)
            return f"played {job.sound}"
        before = self.store.get(job.id)
        ready = await self._from_ahead(job) or await self.ready(job)  # first, so that it can play as soon as the node is clear
        while True:
            if not self._is_priority(job):
                try:
                    await self.clear(job.node)
                except StayedBusy as exc:  # one that isn't to play any more didn't fail
                    return self._barred_waiting(job, before) or f"failed: {exc}"
            if barred := self._barred_waiting(job, before):  # minutes may have passed
                return barred
            if ready.current():
                break
            ready = await self.ready(job)  # its message was edited, and making the new speech takes a while too
        await ready.play()
        return f"played {job.sound}"

    def _barred_waiting(self, job: Job, before: Job | None) -> str:
        """Why the job's owner may not have it played any more; raises ChangedByHand when ``_changed_waiting`` has a reason."""
        if changed := self._changed_waiting(job, before):
            raise ChangedByHand(changed)
        return self._barred(self.store.get(job.id))

    def _changed_waiting(self, job: Job, before: Job | None) -> str:
        """Why a play that waited must not go out now; "" when it still may.

        ``before`` is the job as stored when the wait began.
        """
        now = self.store.get(job.id)
        if now is None:
            return "skipped: it was removed while it waited to play"
        if not _same_play(now, job):
            return "skipped: it was edited while it waited to play"
        # A one-time job due meanwhile (Run now pressed just before) turned itself off: nobody paused it.
        over = now.date and now.next_run(self.clock()) is None
        if before is not None and before.enabled and not now.enabled and not over:
            return "skipped: it was paused while it waited to play"
        return ""
