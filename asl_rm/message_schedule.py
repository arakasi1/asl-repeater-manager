"""Scheduled messages (#195): a saved message set to play at chosen times, on a hub and its links or on one repeater (#372).

Each is a Play sound action in the one schedule (schedule.py), where admins see
it too, and runs like any other: after a quiet moment, or at its time when it is
a Priority one, and not into an outside link. A repeater behind an AMI gate speaks
it itself (gate_messages.py). What makes it a scheduled message is
what it plays and where: a saved message on a hub, or on a repeater's own radio
(``is_message_schedule``). One that goes to a repeater's links is an admin's, like
any other action. Nothing marks one, so an action an admin added in the schedule,
or an operator before that was for admins, counts as well. Operators keep these,
whoever added them, and no other scheduled action.

``may_schedule`` is the one rule for who may. The routes ask it before every
change (message_schedule_api.py), and ``ScheduledActions`` asks it about the owner
when one comes due.

A message with blanks to fill in (#197) is scheduled with the
words for them, kept in ``Job.words``. They go into whatever wording the message
has when it plays. So an edit may not add a blank that one of its schedules has
no word for (``refuse_unfilled``).

A schedule knows its message by name, and the next message may get the name of
one that is gone. So deleting a message removes its schedules (``Messages.delete``
does both), and a name something is still scheduled under is given to no other.
"""

from __future__ import annotations

import asyncio
from collections.abc import Collection
from datetime import date
from typing import TYPE_CHECKING, Any

from .messages import MISSING, PREFIX
from .monthly import from_request as monthly_from
from .schedule import DATE_RE, POLITE, TIME_RE, Job, run_label, validate
from .sounds import SoundError
from .wording import to_fill

if TYPE_CHECKING:
    from .auth import User
    from .config import Settings
    from .gate_messages import Gate
    from .monitor import Engine

# Every half hour: more than anyone needs, and it bounds what a request can ask to have worked out.
MAX_TIMES = 48


class AskToDelete(Exception):
    """A message isn't deleted yet: the page wants the question first, or it is scheduled and nobody has said yes to that.

    ``question`` is what to ask, and ``schedules`` the ids that a yes confirms, none when it isn't scheduled.
    """

    def __init__(self, title: str, jobs: list[tuple[str, str]]):
        super().__init__(f'"{title}" is scheduled' if jobs else f'nobody has said yes to deleting "{title}"')
        self.question = "\n".join([f'"{title}" is scheduled:', *(f"- {words}" for _, words in jobs),
                                   "Delete it and remove what is listed here?"]) if jobs else f'Delete "{title}"?'
        self.schedules = [job_id for job_id, _ in jobs]


def nodes(settings: Settings) -> dict[str, str]:
    """Where a message can be scheduled, and what it plays to there: a hub's links, or a repeater's own radio.

    Not on a bridge. A partner hub is a hub like any other here.
    """
    found = {}
    for node in settings.display_order():
        info = settings.node_info(node)
        if info.role == "repeater":
            found[node] = "local"
        elif info.role == "hub":
            found[node] = "links"
    return found


def is_message_schedule(settings: Settings, job: Job) -> bool:
    """The one rule for what counts: the routes, Coming up, whose may run and the kind of its ⚠ go by it."""
    scope = nodes(settings).get(job.node)
    # An admin can set a hub's to its own radio, and that counts. A repeater's to its links reaches others, so it doesn't.
    return job.action == "play" and job.sound.startswith(PREFIX) and scope is not None and (scope == "links" or job.scope == scope)


def may_schedule(settings: Settings, user: User | None, node: str) -> bool:
    """Whether ``user`` may schedule a message on ``node``, see, pause, resume and remove those there, and have theirs play."""
    return settings.has_roles() and node in settings.monitored_ids() and user is not None and user.can_command(node)


def places(settings: Settings, user: User) -> list[dict[str, str]]:
    """Where the page offers ``user`` to schedule a message, and what it plays to there. Whether a repeater can play one
    now isn't looked up for this: previewing, adding or resuming one says why it can't."""
    return [{"node": node, "scope": scope} for node, scope in nodes(settings).items() if may_schedule(settings, user, node)]


def job_from(engine: Engine, user: User, node: str, body: dict[str, Any], gate: Gate | None = None) -> Job:
    """The job a request describes, owned by ``user``; ValueError with what to show when it can't be, or would never play.
    ``gate`` is as in ``Engine.check_message``."""
    if (scope := nodes(engine.settings).get(node)) is None:
        raise ValueError("messages can only be scheduled on a hub or a repeater")
    # One with wording can be spoken from it, so it needs no file.
    saved = {entry["name"] for entry in engine.messages.listing() if entry["saved"] and (entry["text"] or entry["audio"] != MISSING)}
    if (name := str(body.get("name") or "")) not in saved:
        raise ValueError("pick a saved message")
    times, days = body.get("times"), body.get("days")
    if not isinstance(times, list) or not times or not all(isinstance(at, str) and TIME_RE.fullmatch(at) for at in times):
        raise ValueError("pick a time")
    first, *more = sorted(set(times))
    if len(more) >= MAX_TIMES:
        raise ValueError(f"pick at most {MAX_TIMES} times a day")
    today = date.fromtimestamp(engine.clock())
    job = Job(node=node, action="play", at=first, more_times=more, days=days if isinstance(days, list) else [], owner=user.name,
              sound=name, scope=scope, date=str(body.get("date") or ""), monthly=monthly_from(body.get("monthly")),
              mode=str(body.get("mode") or POLITE))
    validate(job, nodes=[node], commands=set(), sounds=saved, today=today, verbs=True)
    if not job.date:
        job.until = _last_date(str(body.get("until") or ""), today)
    job.words = engine.messages.fill(name, body.get("words"))
    engine.check_message(job, gate)
    if job.next_run(engine.clock()) is None:
        raise ValueError("none of those times is still to come")
    return job


def _last_date(until: str, today: date) -> str:
    if not until:
        return ""
    try:
        last = date.fromisoformat(until) if DATE_RE.fullmatch(until) else None
    except ValueError:
        last = None
    if last is None:
        raise ValueError("pick a last date, or leave it empty")
    if last < today:
        raise ValueError("the last date has already passed")
    return until


class MessageSchedules:
    """What is scheduled of each message, on every node."""

    def __init__(self, engine: Engine):
        self._engine = engine

    def _jobs(self) -> list[Job]:
        """Every action that plays a saved message, a repeater's too, node by node as the page shows them."""
        schedule, key = self._engine.schedule, self._engine.settings.display_key
        found = schedule.jobs() if schedule is not None else []
        return sorted((job for job in found if job.action == "play" and job.sound.startswith(PREFIX)), key=lambda job: key(job.node))

    def names(self) -> set[str]:
        """The names something is scheduled under, over or not."""
        return {job.sound for job in self._jobs()}

    def over(self, job: Job) -> bool:
        """Whether it has no run left, paused or not."""
        return job.next_run(self._engine.clock()) is None

    def ahead(self) -> dict[str, list[dict[str, Any]]]:
        """By message, what is scheduled of it that isn't over."""
        found: dict[str, list[dict[str, Any]]] = {}
        for job in self._jobs():
            if not self.over(job):
                found.setdefault(job.sound, []).append({
                    "id": job.id, "node": job.node, "where": self._engine.verbs.name(job.node), "when": job.when(), "enabled": job.enabled,
                    "words": job.words})
        return found

    def on(self, node: str, gate: Gate | None = None) -> list[dict[str, Any]]:
        """What Coming up lists for ``node``: the next to play first, then the paused ones and those that are over. ``gate``
        is what is known of the gate that speaks there (``GateMessages.known``)."""
        messages = {item["name"]: item for item in self._engine.messages.listing()}
        jobs = [job for job in self._jobs() if job.node == node and is_message_schedule(self._engine.settings, job)]
        shown = [self._shown(job, messages.get(job.sound), gate) for job in jobs]
        return sorted(shown, key=lambda item: (item["over"], item["next_run"] is None, item["next_run"] or 0.0))

    def shown(self, job: Job, gate: Gate | None = None) -> dict[str, Any]:
        return self._shown(job, next((item for item in self._engine.messages.listing() if item["name"] == job.sound), None), gate)

    def _shown(self, job: Job, message: dict[str, Any] | None, gate: Gate | None) -> dict[str, Any]:
        row = job.as_dict(self._engine.clock())
        text, problem = message["text"] if message else "", ""
        try:
            if gate is not None:
                text = self._engine.gate_messages.wording(job, gate.limit)
            elif (speech := self._engine.messages.on(job.node, job.sound, job.words)) is not None:
                text = speech.text
        except SoundError as exc:  # its wording or the node's settings have changed since
            problem = str(exc)
        return {**{key: row[key] for key in ("id", "node", "owner", "enabled", "last_result", "next_run", "next_run_label")},
                # In words, as a browser's own would follow its language.
                "last_run_label": "" if job.last_run is None else run_label(job.last_run),
                "name": job.sound, "title": self.title(job, message), "text": text, "problem": problem,
                "when": job.when(), "mode": job.mode, "over": self.over(job)}

    @staticmethod
    def title(job: Job, message: dict[str, Any] | None) -> str:
        return message["title"] if message else job.sound.removeprefix(PREFIX)

    def ask_first(self, name: str, title: str, confirmed: Collection[str], ask: bool) -> None:
        """Raise AskToDelete unless every schedule of the message that isn't over is ``confirmed``; with ``ask``, always."""
        ahead = self.ahead().get(name, [])
        if ask or {str(item["id"]) for item in ahead} - set(confirmed):
            raise AskToDelete(title, [(str(item["id"]), self.line(item)) for item in ahead])

    def filled_in(self, name: str) -> list[tuple[str, dict[str, str]]]:
        """Where a message is still to play, and the words each schedule has for its blanks."""
        return [(item["node"], item["words"]) for item in self.ahead().get(name, [])]

    def refuse_unfilled(self, name: str, before: str, after: str) -> None:
        """Raise SoundError when wording ``after`` has a blank that ``before`` had not and that a schedule has no word for."""
        added = [blank for blank in to_fill(after) if blank not in to_fill(before)]
        for item in self.ahead().get(name, []):
            if empty := [f"{{{blank}}}" for blank in added if blank not in item["words"]]:
                raise SoundError(f"it is scheduled with nothing filled in for {' and '.join(empty)} ({self.line(item)}): "
                                 f"remove that from the schedule first, or leave {' and '.join(empty)} out")

    async def warnings(self, user: User, name: str) -> dict[str, Any]:
        """What to tell ``user``, who has given the message other wording, about the repeaters they may control where it is
        still to play: ``unsayable`` says why it can't be said there, and ``unchecked`` whose gate didn't answer.

        For after it is saved: it is, whatever this finds. The page itself warns about a hub, whose limit it knows.
        """
        settings = self._engine.settings

        def playing() -> list[Job]:
            return [job for job in self._jobs() if job.sound == name and nodes(settings).get(job.node) == "local"
                    and is_message_schedule(settings, job) and may_schedule(settings, user, job.node) and not self.over(job)]

        async def ask(node: str) -> tuple[Gate | None, str]:
            try:
                return await self._engine.gate_at(node), ""
            except ValueError as exc:  # it answered, and can say nothing at all
                return None, str(exc)

        where = list(dict.fromkeys(job.node for job in playing()))
        asked = dict(zip(where, await asyncio.gather(*map(ask, where))))  # all at once, as a silent one takes seconds
        unsayable: dict[str, str] = {}  # each reason once, and the node it is about
        for job in playing():  # as it is by now
            if job.node not in asked:
                continue
            gate, why = asked[job.node]
            if not why:
                try:
                    self._engine.check_message(job, gate)
                    continue
                except SoundError as exc:
                    why = str(exc)
            label = self._engine.verbs.name(job.node)
            unsayable[why if label in why else f"{label}: {why}"] = job.node
        unchecked = [gate.unchecked for node, (gate, _) in asked.items()
                     if gate is not None and gate.unchecked and node not in unsayable.values()]
        return {**({"unsayable": list(unsayable)} if unsayable else {}), **({"unchecked": ". ".join(unchecked)} if unchecked else {})}

    @staticmethod
    def line(item: dict[str, Any]) -> str:
        """Where and when one of ``ahead`` plays, in words."""
        return f"{item['where']}: {item['when']}{'' if item['enabled'] else ' (paused)'}"

    def remove(self, name: str) -> list[str]:
        """Remove all that is scheduled of a message, and say what that was, leaving out what was over."""
        told = [self.line(item) for item in self.ahead().get(name, [])]
        for job in self._jobs():
            if job.sound == name:
                self._engine.schedule.delete(job.id)
        return told
