"""Monthly repeats (fork feature, arakasi1/sm-elite#196): a weekday of the month, such as the 3rd Wednesday, or a day of
the month, such as the 15th, and how many days before it something plays.

``schedule.Job.runs_on`` asks a rule about each day, and knows nothing else of it. The day the rule names (the meeting)
may be in the month after the one it plays in, so the count goes forward from the day asked about.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from typing import Any

# Which of a month's Wednesdays, say. "last" is the 4th or the 5th; there is no "5th" to pick, as most months have none.
WEEKS = ("1", "2", "3", "4", "last")
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
# Four weeks. It bounds what a request can ask for.
MAX_BEFORE = 28


@dataclass(frozen=True)
class Monthly:
    """On ``weeks`` of ``weekday`` (0 is Monday), or on the day ``day`` when it is set; ``before`` days ahead of that."""

    weeks: tuple[str, ...] = ()
    weekday: int = 0
    day: int = 0
    before: int = 0

    def runs_on(self, day: date) -> bool:
        meeting = day + timedelta(days=self.before)
        if self.day:
            return meeting.day == self.day  # so a month without that day is skipped
        return meeting.weekday() == self.weekday and (
            str((meeting.day + 6) // 7) in self.weeks
            or ("last" in self.weeks and (meeting + timedelta(days=7)).month != meeting.month))

    def label(self) -> str:
        """In words: "3rd Wednesday, 1 day before"."""
        if self.day:
            words = f"{_ordinal(self.day)} of the month"
        else:
            weeks = [week if week == "last" else _ordinal(int(week)) for week in self.weeks]
            words = " and ".join(filter(None, [", ".join(weeks[:-1]), weeks[-1]])) + f" {WEEKDAYS[self.weekday]}"
        if self.before:
            words += f", {self.before} day{'' if self.before == 1 else 's'} before"
        return words[0].upper() + words[1:]

    def stored(self) -> str:
        return json.dumps(asdict(self))


def load(stored: str) -> Monthly | None:
    """The rule a job was stored with; None for '', a job that has none."""
    if not stored:
        return None
    fields = json.loads(stored)
    return Monthly(**{**fields, "weeks": tuple(fields["weeks"])})


def from_request(body: Any) -> Monthly | None:
    """The rule a request asks for: ``{"weeks": ["1", "last"], "weekday": 2, "before": 1}`` or ``{"day": 15}``.

    None when it asks for none; ValueError with a message the page can show when there is no such rule.
    """
    if body is None:
        return None
    if not isinstance(body, dict):
        raise ValueError("pick a weekday or a day of the month")
    before, day, weeks = body.get("before", 0), body.get("day"), body.get("weeks")
    if not _whole(before, 0, MAX_BEFORE):
        raise ValueError(f"pick how many days before, up to {MAX_BEFORE}")
    if day is not None:
        if weeks is not None or not _whole(day, 1, 31):
            raise ValueError("pick a day of the month")
        return Monthly(day=day, before=before)
    if not isinstance(weeks, list) or not weeks or not all(week in WEEKS for week in weeks):
        raise ValueError("pick 1st, 2nd, 3rd, 4th or last")
    if not _whole(body.get("weekday"), 0, 6):
        raise ValueError("pick a weekday")
    return Monthly(weeks=tuple(week for week in WEEKS if week in weeks), weekday=body["weekday"], before=before)


def _whole(value: Any, least: int, most: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and least <= value <= most


def _ordinal(number: int) -> str:
    ending = "th" if 11 <= number % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    return f"{number}{ending}"
