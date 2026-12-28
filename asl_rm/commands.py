"""Build and check app_rpt commands.

Link codes match app_rpt function_ilink: 1/11 disconnect, 2/12 monitor,
3/13 transceive, 6 disconnect all, 8/18 local monitor. The permanent form
is the base code plus 10. Disconnect always uses 11 so a permanent link
actually drops; code 1 is ignored on a permanent link.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # Fork feature (Advanced drawer): refuses_advanced's types only.
    from .auth import User
    from .config import Settings

NODE_RE = re.compile(r"^[0-9]{1,8}$")
DTMF_RE = re.compile(r"^[0-9*#A-Da-d]+$")
# How ``rpt cmd N ilink`` makes a link in each mode a snapshot shows; the permanent form is 10 more.
MODE_CODES = {"Transceive": 3, "Monitor": 2, "Local Monitor": 8}
PERMANENT = 10
# A raw command that links two nodes, in any mode, permanently or not.
LINKS_TO = re.compile(r"rpt cmd (\d+) ilink 1?[238] (\d+)")
# The names of the link commands.
LINK, DROP, DROP_ALL = "link", "drop", "drop all"
ALLOWED_PREFIXES = ("rpt ", "voter ", "database ", "iax2 ", "core show ", "susb ", "radio ")
_FORBIDDEN = set(";|&\n\r`$")


class CommandError(ValueError):
    """The command is not safe to send."""


def _node(value: str, label: str) -> str:
    text = str(value).strip()
    if not NODE_RE.fullmatch(text):
        raise CommandError(f"{label} must be a node number")
    return text


def check_command(command: str) -> str:
    """Return the command when it is a single allowlisted manager command."""
    if any(ch in command for ch in _FORBIDDEN):
        raise CommandError("command contains a forbidden character")
    text = " ".join(command.strip().split())
    if not text or len(text) > 256:
        raise CommandError("command length is invalid")
    if any(ch in text for ch in _FORBIDDEN):
        raise CommandError("command contains a forbidden character")
    lowered = text.lower()
    if not lowered.startswith(ALLOWED_PREFIXES):
        raise CommandError("command is not in the allowlist")
    return text


def expand_template(template: str, local: str, remote: str | None) -> str:
    """Replace ``@`` with the local node and ``%`` with the selected remote."""
    local = _node(local, "local node")
    text = template.replace("@", local)
    if "%" in text:
        if not remote:
            raise CommandError("this command needs a selected node")
        text = text.replace("%", _node(remote, "target node"))
    return check_command(text)


class LinkCommand(str):
    """The text of a link command, which also knows its ``name`` (LINK, DROP or DROP_ALL), the node ``local`` whose AMI
    login sends it and the one at the far end, ``remote`` ("" for DROP_ALL). ``link``, ``drop`` and ``drop_all`` make one."""

    name: str
    local: str
    remote: str

    def __new__(cls, name: str, local: str, code: int, remote: str = "") -> LinkCommand:
        command = super().__new__(cls, check_command(f"rpt cmd {local} ilink {code} {remote}"))
        command.name, command.local, command.remote = name, local, remote
        return command


def _far_end(value: str | None) -> str:
    if not value:
        raise CommandError("target node is required")
    return _node(value, "target node")


def link(local: str, remote: str | None, mode: str = "Transceive", permanent: bool | None = None) -> LinkCommand:
    """Link ``local`` to ``remote``. One not known to be permanent or not is made so: it is then redialed after an outage."""
    code = MODE_CODES.get(mode, MODE_CODES["Transceive"]) + (0 if permanent is False else PERMANENT)
    return LinkCommand(LINK, _node(local, "local node"), code, _far_end(remote))


def drop(local: str, remote: str | None) -> LinkCommand:
    """Drop ``local``'s link to ``remote``, a permanent one too."""
    return LinkCommand(DROP, _node(local, "local node"), 11, _far_end(remote))


def drop_all(local: str) -> LinkCommand:
    """Drop every link of ``local``."""
    return LinkCommand(DROP_ALL, _node(local, "local node"), 6)


def dialed(command: str) -> tuple[str, str] | None:
    """The two nodes a command links, the one that dials first; None for any other. A raw one is known by its text."""
    if isinstance(command, LinkCommand):
        return (command.local, command.remote) if command.name == LINK else None
    made = LINKS_TO.fullmatch(" ".join(command.split()))
    return (made[1], made[2]) if made else None


def dtmf(local: str, digits: str) -> str:
    local = _node(local, "local node")
    digits = digits.strip().upper()
    if not digits or not DTMF_RE.fullmatch(digits) or len(digits) > 32:
        raise CommandError("DTMF must be 0-9, *, #, or A-D")
    return check_command(f"rpt fun {local} {digits}")


def action_command(
    action: str,
    local: str,
    target: str | None = None,
    *,
    permanent: bool = False,
    digits: str | None = None,
    template: str | None = None,
) -> str:
    """Map a dashboard action onto one manager command: a ``LinkCommand``, but for "dtmf" and "custom"."""
    name = action.strip().lower()
    if name == "connect":
        return link(local, target, "Transceive", bool(permanent))
    if name == "monitor":
        return link(local, target, "Monitor", bool(permanent))
    if name == "local_monitor":
        return link(local, target, "Local Monitor", bool(permanent))
    if name == "disconnect":
        return drop(local, target)
    if name == "disconnect_all":
        return drop_all(local)
    if name == "dtmf":
        return dtmf(local, digits or "")
    if name == "custom":
        if not template:
            raise CommandError("missing command")
        return expand_template(template, local, target)
    raise CommandError("unknown action")


# Fork feature (Advanced drawer): with node roles, managers use the verbs and
# only admins get the old control bar. Disconnect all takes every link down at
# once, DTMF and commands.ini commands reach the node's own functions, and
# Monitor and Local monitor make links the verbs don't, so all of them are
# admin-only on such a site, from the control bar and the scheduler alike.
# "custom" is the control bar's commands.ini action, "command" the scheduler's.
ADVANCED_ACTIONS = frozenset({"disconnect_all", "dtmf", "monitor", "local_monitor", "custom", "command"})
LINKING_ACTIONS = frozenset({"connect", "monitor", "local_monitor"})


def refuses_advanced(settings: Settings, user: User, action: str, *, disconnect_first: bool = False) -> bool:
    """Whether ``user`` is refused ``action`` because it is admin-only on a hub network.

    A link with Disconnect first counts too: it sends a Disconnect all before
    linking. Every path that sends a command for a user (the control bar, and
    the scheduler when a job comes due) asks this first.
    """
    name = action.strip().lower()
    if name not in ADVANCED_ACTIONS and not (disconnect_first and name in LINKING_ACTIONS):
        return False
    return settings.has_roles() and not user.allows("admin")


def refuses_schedule(settings: Settings, user: User) -> bool:
    """Fork feature (scheduled links): whether ``user`` may not use the schedule, which is for admins on a hub network.

    Operators have scheduled links there, which put the node back, and schedule
    messages from Announce (``message_schedule.may_schedule``). Not asked when an
    action comes due: one an operator added earlier keeps running.
    """
    return settings.has_roles() and not user.allows("admin")
