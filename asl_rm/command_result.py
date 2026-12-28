"""What came of a command: taken, refused and why, never sent, or no answer.

The one place that reads what Asterisk answered to a link command (``Engine.send_command``). ``node_io`` puts ``ERROR``
before a refusal's reason, and nobody else looks for it in the reply to a link command.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto

from .ami import AmiError, AmiNotSent

ERROR = "Error: "


class Kind(Enum):
    TAKEN = auto()
    REFUSED = auto()
    NOT_SENT = auto()
    NO_ANSWER = auto()  # it was lost, so the node may have carried the command out all the same: only its links tell


@dataclass(frozen=True)
class Result:
    """``answer`` is all that Asterisk said, and ``lost`` why there is no answer."""

    kind: Kind
    answer: str = ""
    lost: AmiError | None = None

    @classmethod
    def read(cls, answer: str) -> Result:
        """The result of a command that Asterisk answered so."""
        return cls(Kind.REFUSED if answer.strip().startswith(ERROR) else Kind.TAKEN, answer)

    @classmethod
    def unanswered(cls, error: AmiError) -> Result:
        """The result of a command that raised this."""
        return cls(Kind.NOT_SENT if isinstance(error, AmiNotSent) else Kind.NO_ANSWER, lost=error)

    @property
    def taken(self) -> bool:
        return self.kind is Kind.TAKEN

    @property
    def said(self) -> str:
        """The first line of the answer, a refusal's with its ``ERROR``; "OK" when there is none."""
        return (self.answer.strip().splitlines() or ["OK"])[0]

    @property
    def why(self) -> str:
        """Why it wasn't taken, in one line; "" when it was."""
        if self.lost is not None:
            return str(self.lost) or "Asterisk did not answer"
        return "" if self.taken else self.said.removeprefix(ERROR) or "command was rejected"

    @property
    def why_in_full(self) -> str:
        """``why`` with every line that Asterisk gave."""
        return self.answer.strip().removeprefix(ERROR).strip() if self.kind is Kind.REFUSED else self.why

    def text(self) -> str:
        """The answer as a raw command's comes: all of it, a refusal's too. Raises ``lost`` when there is none."""
        if self.lost is not None:
            raise self.lost
        return self.answer
