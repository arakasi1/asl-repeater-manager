"""The AMI gate in front of some of the demo network's repeaters (fork feature, arakasi1/sm-elite#153).

It answers ``allstar-ami-gate``'s speak and play commands as that does, so the demo and the tests go the same way as a
real site; ``gate_speaker.py`` has the commands. A node that isn't in ``nodes`` has no gate, and its Asterisk knows none
of them.
"""

from __future__ import annotations

from collections.abc import Iterable

EXPIRES = 600.0
MOST_WAITING = 5


class DemoGate:
    """One gate for all of ``nodes``. No ``max_chars`` turns speech off, and ``sounds`` set to None saved sounds."""

    def __init__(self, nodes: Iterable[str] = ()):
        self.nodes = set(nodes)
        self.max_chars = 300
        self.sounds: list[str] | None = ["back-home", "net-soon"]
        # Texts made and not spoken yet, by id: the node, the words, and until when.
        self._waiting: dict[str, tuple[str, str, float]] = {}
        self._made = 0

    def answer(self, command: str, local: str, now: float) -> tuple[str, str]:
        """The raw AMI reply to a command sent over ``local``'s login, and what that has the node play, "" for nothing."""
        if local not in self.nodes:
            return _refuse(f"No such command '{command}' (type 'core show help gate' for other possible commands)"), ""
        verb, node, rest = (command.split(" ", 3)[1:] + ["", ""])[:3]
        if verb == "features":
            nodes = ",".join(sorted(self.nodes))
            return _reply(*([f"speak nodes={nodes} max_chars={self.max_chars}"] if self.max_chars else []),
                          *([f"play nodes={nodes}"] if self.sounds is not None else [])), ""
        if not self.max_chars if verb in ("render", "speak") else self.sounds is None:
            return _refuse(f"{'speak' if verb in ('render', 'speak') else 'play'} is not enabled"), ""
        if node not in self.nodes:
            return _refuse(f"{node} is not a local node"), ""
        if verb == "render":
            return self._render(node, rest, now), ""
        if verb == "speak":
            if rest not in self._waiting or self._waiting[rest][0] != node or self._waiting[rest][2] <= now:
                return _refuse("no text with that id is waiting; it may have been spoken already or expired"), ""
            return _reply(), self._waiting.pop(rest)[1]
        if verb == "sounds":
            return _reply(*sorted(self.sounds)), ""
        return (_reply(), rest) if rest in self.sounds else (_refuse(f"no sound named {rest}"), "")

    def _render(self, node: str, text: str, now: float) -> str:
        if len(text) > self.max_chars:
            return _refuse(f"the text is longer than {self.max_chars} characters")
        self._waiting = {ident: made for ident, made in self._waiting.items() if made[2] > now}
        if sum(made[0] == node for made in self._waiting.values()) >= MOST_WAITING:
            return _refuse(f"{node} already has {MOST_WAITING} rendered texts waiting; speak one, or wait until they expire")
        self._made += 1
        ident = f"{self._made:016x}"
        self._waiting[ident] = node, text, now + EXPIRES
        return _reply(f"id={ident} seconds={len(text) / 14:.1f} expires={EXPIRES:g}")


def _reply(*lines: str) -> str:
    return "".join(f"{line}\r\n" for line in ("Response: Success", "Message: Command output follows",
                                              *(f"Output: {line}" for line in lines), ""))


def _refuse(reason: str) -> str:
    return f"Response: Error\r\nMessage: {reason}\r\nOutput: {reason}\r\n\r\n"
