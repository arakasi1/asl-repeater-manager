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
is dropped when someone changed it meanwhile. When its new time comes, or someone runs
it, before the dropped one has found out, that is a play of its own (``_Start``).

Behind an AMI gate (#373) what stops a play may pass: the gate is silent, or busy with another text. There a play is
tried again, and all of it, getting ready and waiting too, has ``LATEST`` seconds from its set time
(``_play_in_time``). Nothing is sent after that. Everywhere else a play is tried once, and a Polite one waits
for as long in all, however often its message is edited meanwhile.

On a repeater scheduled messages take turns, with the alerts of scheduled links too (turns.py, #375). One that has to wait for its turn
has those ``LATEST`` seconds on the dashboard's own Asterisk as well. Its message is looked at again after that wait.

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
from functools import partial
from typing import TYPE_CHECKING, TypeVar

from . import schedule_verbs
from .actions import DONE, FAILED, REFUSED
from .ami import AmiError
from .commands import action_command, check_command, refuses_advanced, refuses_schedule
from .hearers import WouldHear
from .message_schedule import is_message_schedule, may_schedule
from .schedule import ACTIONS, PRIORITY, VERB_ACTIONS, Job, ScheduleStore, validate
from .schedule_flags import ACTION, MESSAGE
from .turns import MESSAGE_ON, Turns
from .verbs import Verbs, refused

if TYPE_CHECKING:
    from .auth import User
    from .command_result import Result
    from .config import Settings

log = logging.getLogger("asl_rm")
T = TypeVar("T")

# How long Run now waits for a play before answering that it's still waiting.
RUN_NOW_WAIT = 5.0
UNEXPECTED = "failed: unexpected error, see the service's log"
# How long after its set time a play may still go out where it is tried again, and how long after each try.
LATEST = 300.0
AGAIN = 10.0
# How often the clock is looked at meanwhile. It may jump, as after a machine slept.
LOOK = 1.0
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


class TryAgain(ValueError):
    """The play couldn't be got ready, or didn't go out, for a reason that may pass."""


class _TooLate(Exception):
    """The time a play has is over; the text is why it didn't play, when that is known here."""


class _Barred(Exception):
    """The owner may not have it played any more; the text is the result."""


class _Outdated(Exception):
    """What is ready isn't what the play says any more."""


class _NotItsTurn(Exception):
    """Something else came first after all."""


@dataclass(frozen=True)
class Ready:
    """A play that is got ready, for one time: whatever takes long is done, and nothing has gone out.

    ``current()`` is whether it can still play and is still what its job says, by the wording its message has now. When
    it isn't, the job is got ready again. It raises ValueError when nothing could be: a blank was added, say. ``play()``
    plays it at once, and raises WouldHear, ValueError or AmiError.

    Behind a gate ``play`` gets a function to call as the order leaves, with no wait in between: it raises when the play
    isn't to go out after all. TryAgain means that nothing did, and ``current()`` tells whether this can be played again.
    ``seconds`` is how long it takes, for the turns on a repeater.
    """

    current: Callable[[], bool]
    play: Callable[..., Awaitable[object]]
    seconds: float = 0.0


def _same_play(one: Job, other: Job | None) -> bool:
    return other is not None and all(getattr(one, key) == getattr(other, key) for key in WHAT_PLAYS)


@dataclass(eq=False)
class _Start:
    """A play that was started, until it is over: ``job`` as it was then, and the time it is ``due``.

    ``before`` is the job as stored when it began, and ``held`` what it waits for while it isn't its turn. It is
    ``replaced`` once the job was edited and started anew, and then never plays, whatever the job is made to be after that.
    """

    job: Job
    due: float
    task: asyncio.Task[str] | None = None
    before: Job | None = None
    held: str = ""
    replaced: bool = False


class ScheduledActions:
    """Decides about and runs the actions in ``store``, which is None on a site that keeps none.

    ``account`` finds a user by name, and ``barred`` says why what a user scheduled may not
    act on some nodes now. ``send`` sends a command, ``record`` writes the action log and
    ``flag`` raises the ⚠ on a node. ``make_way`` returns once a scheduled link that ends
    now is out of an action's way.

    For the plays: ``sounds`` gives the names that can be scheduled, ``sayable`` raises
    ValueError when a job's message can't be said on its node, ``ready`` gets one ready to
    play (``Ready``), or raises ValueError or AmiError, and ``clear`` returns once a node is
    quiet or raises StayedBusy; it takes how long to wait, and by which clock and sleep.
    ``gated`` tells whether a node plays through a gate, and ``words`` what a play says,
    for the log. ``turns`` are those on the repeaters.
    """

    def __init__(self, store: ScheduleStore | None, settings: Settings, verbs: Verbs, *, account: Callable[[str], User | None],
                 barred: Callable[[str, Iterable[str]], str], send: Callable[[str, str], Awaitable[Result]],
                 record: Callable[..., None], flag: Callable[..., Awaitable[None]], make_way: Callable[[Job], Awaitable[None]],
                 sounds: Callable[[], Collection[str]], sayable: Callable[[Job], None], ready: Callable[[Job], Awaitable[Ready]],
                 clear: Callable[..., Awaitable[None]],
                 gated: Callable[[str], Awaitable[bool]] | None = None, words: Callable[[Job], str] = lambda job: "",
                 turns: Turns | None = None, clock: Callable[[], float] = lambda: time.time()):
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
        self.gated = gated
        self.words = words
        self.turns = turns or Turns()
        self.clock = clock
        # The last start of each job, by its id, while that is got ready, waits for its node or plays now.
        self._starts: dict[int | None, _Start] = {}
        # Those and the replaced ones, which still have to find out that they don't play.
        self._playing: set[asyncio.Task[str]] = set()
        # What is got ready for the next minute, by job id, with the job as it was then. None is what couldn't be.
        self._ahead: dict[int | None, tuple[Job, asyncio.Task[Ready | None]]] = {}
        self._making: set[asyncio.Task[Ready | None]] = set()

    @property
    def plays(self) -> dict[int | None, asyncio.Task[str]]:
        """The plays under way, by job id: of one that was edited and started anew, the new one."""
        return {job_id: start.task for job_id, start in self._starts.items()}

    # ---- may this user? ----

    def check_user(self, user: User | None) -> None:
        """Raise Refused unless ``user`` may use the schedule at all."""
        if user is None or not user.allows("operator"):
            raise Refused(Why.NOT_OPERATOR)
        if refuses_schedule(self.settings, user):
            raise Refused(Why.ADMINS_ONLY)

    def check(self, user: User | None, way: Way, job: Job, sayable: Callable[[Job], None] | None = None) -> None:
        """Raise Refused unless ``user`` may do this with ``job``, and ValueError, with what to show, when nobody can.

        One to be saved is tidied up on the way (``schedule.validate``). Whether a sound can play on its node takes asking
        where that runs, so the routes ask ``Engine.gate_for`` before SAVE and RESUME, and ``ready`` does when it is due.
        ``sayable`` is for a route that has asked: it goes by the answer.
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
            (sayable or self.sayable)(job)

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
                    self._start_play(job, moment.timestamp())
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
        for job_id in self._ahead.keys() - {job.id for job in coming} - self._starts.keys():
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

    def _from_ahead(self, job: Job) -> asyncio.Task[Ready | None] | None:
        """What was got ready for ``job`` ahead, or still is, which is then no longer kept: it is for one play."""
        was, task = self._ahead.pop(job.id, (None, None))
        return task if was is not None and _same_play(was, job) else None

    def under_way(self) -> list[asyncio.Task]:
        """All that runs in the background, for whoever stops the service."""
        return [*self._playing, *self._making]

    async def run_now(self, job: Job, *, by: str, peer: str) -> str:
        """``run`` for Run now, which doesn't wait out a busy node."""
        if not self._plays_apart(job):
            return await self.run(job, by=by, peer=peer)
        start = self._start_play(job, self.clock(), by=by, peer=peer)
        done, _ = await asyncio.wait({start.task}, timeout=RUN_NOW_WAIT)
        if done:
            return start.task.result()
        if start.held:
            return f"not played yet: {start.held}; Last run will say how it went"
        if await self._is_gated(job):
            return f"not played yet: it is tried for {LATEST / 60:g} minutes, and Last run will say how it went"
        if self._is_priority(job):
            return "still making the speech; Last run will say how it went"
        return f"waiting for {self.verbs.name(job.node)} to be unkeyed; Last run will say how it went"

    async def run(self, job: Job, *, by: str = "", peer: str = "schedule", start: _Start | None = None) -> str:
        """Run one job as its owner, store the result, and log it. ``by`` is whoever pressed Run now, and ``start`` the play
        this is, when it was started in the background."""
        stopped, expected = None, False
        try:
            result = await self._run_job(job, by, start or _Start(job, self.clock()))
        except WouldHear as exc:  # nothing has to be put right, so it isn't flagged
            result, expected = f"skipped: {exc}", True
        except ChangedByHand as exc:  # the same
            result, expected = str(exc), True
        except asyncio.CancelledError as exc:
            # A play may have waited for minutes, so say it never played.
            if not self.settings.has_roles():
                raise
            result, stopped = "failed: the dashboard was stopped while this ran", exc
        if start is None or not start.replaced:  # its last run is the one that took its place
            self.store.finished(job.id, self.clock(), result)
        what = job.target or job.sound or job.template
        log.info("schedule: job %s (%s %s on %s) %s", job.id, job.action, what, job.node, result)
        self.record(
            by or job.owner,
            f"scheduled {ACTIONS.get(job.action, job.action).lower()}",
            node=job.node,
            target=what,
            detail=" · ".join(filter(None, [job.note, result, self.words(job)])),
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

    async def _run_job(self, job: Job, by: str, start: _Start) -> str:
        if barred := self._barred(job):
            return barred
        if job.action in VERB_ACTIONS:  # checked for whoever pressed Run now too
            users = [user for name in (job.owner, by) if name and (user := self.account(name))]
            # Run now doesn't wait for another change to its nodes: whoever pressed it can press it again.
            return await schedule_verbs.run_verb(self.verbs, job, users, **({"wait": 0.0} if by else {}))
        try:
            if job.action == "play":
                return await self._play(job, start)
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

    async def _is_gated(self, job: Job) -> bool:
        return self.gated is not None and await self.gated(job.node)

    def _start_play(self, job: Job, due: float, *, by: str = "", peer: str = "schedule") -> _Start:
        """Run a play that waits in the background; its task holds the result. ``due`` is the time it is set for.

        One still waiting from an earlier start isn't started again: it is for this time then. But one that was edited
        since won't play, so this takes its place.
        """
        async def run() -> str:
            try:
                return await self.run(job, by=by, peer=peer, start=start)
            except Exception:
                log.exception("schedule: job %s failed", job.id)
                await self._flag_job(job, UNEXPECTED)
                return UNEXPECTED

        def over(task: asyncio.Task[str]) -> None:
            self._playing.discard(task)
            if self._starts.get(job.id) is start:
                del self._starts[job.id]

        # Not later than now: a time that the clocks skip runs as they jump, and would be up to an hour from now.
        due = min(due, self.clock())
        if waiting := self._starts.get(job.id):
            # ``job`` may be the older one: run_due has read it before it waited for a scheduled link to end.
            if _same_play(waiting.job, job) or _same_play(waiting.job, self.store.get(job.id)):
                waiting.due = due
                return waiting
            waiting.replaced = True
        start = self._starts[job.id] = _Start(job, due)
        start.task = asyncio.create_task(run(), name=f"play-{job.id}")
        self._playing.add(start.task)
        start.task.add_done_callback(over)
        return start

    async def _play(self, job: Job, start: _Start) -> str:
        if not self._plays_apart(job):
            await (await self.ready(job)).play()
            return f"played {job.sound}"
        # Behind a gate the steps are in another order (_play_in_time). Here whether it is its turn is asked last, after the
        # wait for a gap, since nothing looks again as the order leaves.
        start.before = self.store.get(job.id)
        gated = await self._is_gated(job)
        if barred := self._barred_waiting(start):  # so it doesn't take what is ready for the job as it is now
            return barred
        if gated:
            return await self._play_in_time(job, start)
        due, waited, since = start.due, "", None  # ``since`` is when its first wait for a gap began, which has those minutes too
        turns = self.turns if is_message_schedule(self.settings, job) else Turns()  # an admin's other sounds take none
        try:
            ahead = self._from_ahead(job)
            ready = ahead and await ahead or await self.ready(job)  # first, so that it can play as soon as the node is clear
            while True:
                if not self._is_priority(job):
                    if since is None:
                        since = self.clock()
                        await self.clear(job.node)
                    elif waited:
                        await self.clear(job.node, self._left(due), self.clock, asyncio.sleep)
                    else:  # what is left of them
                        await self.clear(job.node, self._left(since))
                if barred := self._barred_waiting(start):  # minutes may have passed
                    return barred
                if not ready.current():
                    ready = await self.ready(job)  # its message was edited, and making the new speech takes a while too
                elif turns.in_the_way(job.node, ready.seconds):
                    waited = await self._its_turn(start, ready, partial(self._left, due))
                else:
                    if waited:
                        self._left(due)
                    break
        except _TooLate as exc:
            changed = f"it couldn't play within {LATEST / 60:g} minutes: its wording was changed while it waited"
            return self._barred_waiting(start) or f"failed: {str(exc) or waited or changed}"
        except (AmiError, ValueError) as exc:  # one that isn't to play any more didn't fail
            return self._barred_waiting(start) or f"failed: {exc}"
        with turns.order(job.node, ready.seconds, MESSAGE_ON) as leaves:
            leaves()
            await ready.play()
        return f"played {job.sound}"

    def _left(self, due: float) -> float:
        """How many seconds a play set for ``due`` has until it is too late."""
        seconds = due + LATEST - self.clock()
        if seconds <= 0:
            raise _TooLate
        return seconds

    async def _its_turn(self, start: _Start, ready: Ready, left: Callable[[], float]) -> str:
        """Return once nothing is in the way of it on its node, with what was, as a reason for having no time after that."""
        why = ""
        try:
            while held := self.turns.in_the_way(start.job.node, ready.seconds):
                start.held, why = held, f"it couldn't play within {LATEST / 60:g} minutes of its time: {held}"
                await asyncio.sleep(min(left(), LOOK))
        except _TooLate:
            raise _TooLate(why) from None
        finally:
            start.held = ""
        return why

    async def _play_in_time(self, job: Job, start: _Start) -> str:
        """``_play`` behind a gate: again after whatever may pass, and all of it within ``LATEST`` of the time it is for.

        An order to play that got no answer raises AmiError and isn't given again: it may have been heard.

        The steps are in another order than in ``_play``: it waits for its turn before it waits for a gap, since all of it is
        looked at once more as the order leaves (``last_look``). ``_play`` has no such look, so it asks about its turn last.
        """
        ready, why = None, ""

        def left() -> float:
            return self._left(start.due)

        def refuse_barred() -> None:
            if barred := self._barred_waiting(start):
                raise _Barred(barred)

        def last_look(leaves: Callable[[], None]) -> None:
            refuse_barred()
            left()
            if not ready.current():
                raise _Outdated
            if self.turns.in_the_way(job.node, ready.seconds):
                raise _NotItsTurn
            leaves()

        try:
            if ahead := self._from_ahead(job):
                ready = await self._within(left, ahead)
            while True:
                try:
                    if ready is None or not ready.current():
                        refuse_barred()  # before the gate gives one of its few places to a text for nothing
                        ready = await self._within(left, self.ready(job))
                        why = ""
                    why = await self._its_turn(start, ready, left) or why
                    if not self._is_priority(job):
                        await self.clear(job.node, left(), self.clock, asyncio.sleep)
                    with self.turns.order(job.node, ready.seconds, MESSAGE_ON) as leaves:
                        await ready.play(partial(last_look, leaves))
                    return f"played {job.sound}"
                except (_Outdated, _NotItsTurn):
                    continue
                except StayedBusy as exc:
                    why = str(exc)
                    left()  # there is more when the play is for its next time by now
                except TryAgain as exc:
                    why = f"{exc} (tried until {LATEST / 60:g} minutes after its time)"
                    await self._within(left, asyncio.sleep(AGAIN))
        except _Barred as exc:
            return str(exc)
        except _TooLate as exc:
            failed = str(exc) or why or f"it couldn't play within {LATEST / 60:g} minutes of its time"
        except ValueError as exc:
            failed = str(exc)
        return self._barred_waiting(start) or f"failed: {failed}"  # one that isn't to play any more didn't fail

    async def _within(self, left: Callable[[], float], work: Awaitable[T]) -> T:
        """What ``work`` gives, stopping it once ``left`` raises _TooLate."""
        task = asyncio.ensure_future(work)
        try:
            while not task.done():
                await asyncio.wait({task}, timeout=min(left(), LOOK))
            return task.result()
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    def _barred_waiting(self, start: _Start) -> str:
        """Why the job's owner may not have it played any more; raises ChangedByHand when ``_changed_waiting`` has a reason."""
        if changed := self._changed_waiting(start):
            raise ChangedByHand(changed)
        return self._barred(self.store.get(start.job.id))

    def _changed_waiting(self, start: _Start) -> str:
        """Why a play that waited must not go out now; "" when it still may."""
        now, before = self.store.get(start.job.id), start.before
        if now is None:
            return "skipped: it was removed while it waited to play"
        if start.replaced or not _same_play(now, start.job):
            return "skipped: it was edited while it waited to play"
        # A one-time job due meanwhile (Run now pressed just before) turned itself off: nobody paused it.
        over = now.date and now.next_run(self.clock()) is None
        if before is not None and before.enabled and not now.enabled and not over:
            return "skipped: it was paused while it waited to play"
        return ""
