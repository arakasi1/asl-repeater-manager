"""Fork feature (operators' Action log, #303): which entries of the action log an operator sees, and how.

An operator gets the kinds in ``ALLOWED`` and no other, so a new kind is hidden until someone adds it here (ADR 0009).
``tests/test_action_kinds.py`` finds every kind the server can record and fails while one is in neither list.

``view_for`` gives what an operator sees in place of the log's table: the hidden entries, the addresses, what tells that
an account was removed or limited, and entries on nodes that aren't theirs are gone before ``ActionLog`` searches,
filters, counts or pages, so no answer hints at them.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from .auth import User

ALLOWED = frozenset({
    # Links and other node commands
    "connect", "monitor", "local monitor", "disconnect", "disconnect all", "dtmf", "command",
    # Manager verbs and Undo
    "link to", "add to hub", "remove from hub", "disconnect repeater", "undo",
    # The schedule, and what it ran
    "add schedule", "edit schedule", "pause schedule", "resume schedule", "remove schedule", "run schedule",
    "scheduled link to", "scheduled connect", "scheduled monitor", "scheduled local monitor", "scheduled disconnect",
    "scheduled remove from hub", "scheduled disconnect all", "scheduled play sound", "scheduled command",
    # Scheduled links and their alerts
    "add scheduled link", "edit scheduled link", "pause scheduled link", "resume scheduled link", "remove scheduled link",
    "end scheduled link", "change scheduled link end",
    "scheduled link start", "scheduled link start wait", "scheduled link wait", "scheduled link end", "scheduled link restore", "scheduled link alert",
    # Messages, sounds and speech
    "schedule message", "speak", "play sound", "sound not played", "save sound", "edit sound", "upload sound", "delete sound",
    # Favorites
    "add favorite", "add heading", "edit favorite", "move favorite", "remove favorite",
    # Who can connect
    "allow list add", "allow list change", "allow list remove", "deny list add", "deny list change", "deny list remove",
    # DVSwitch
    "dvswitch mode", "dvswitch tune", "dvswitch restart",
    # What the dashboard does by itself
    "bridge leave", "bridge return", "bridge move finish", "open hub drop",
})

# Names that entries from before a rename still have. Nothing records them now.
ALLOWED_OLD = frozenset({"move", "scheduled move"})  # "link to" and "scheduled link to"

# Never an operator's. Only the test reads this list: the server hides whatever isn't allowed.
FORBIDDEN = frozenset({
    # Logins and accounts
    "log in", "log out", "login failed", "login locked out", "create admin account", "change password",
    "add user", "edit user", "remove user",
    # Site settings
    "set site theme", "reset everyone's theme", "add site theme", "rename site theme", "remove site theme",
    "upload site logo", "replace site logo", "remove site logo", "set disconnect first default",
    "add Web SDR bookmark", "edit Web SDR bookmark", "delete Web SDR bookmark", "copy Web SDR bookmarks",
    # Config files, restarts and backups
    "save file", "restore file", "admin action", "reload Asterisk", "restart app_rpt", "restart Asterisk", "reboot server",
    "shut down server", "download settings backup", "restore settings backup",
})

GONE = "(hidden)"
# An address or a login inside a text: Asterisk's address when it doesn't answer, or a talkgroup typed with its server.
# A text can end in the middle of one, where the log cut it short and put "…".
_HEX = "[0-9A-Fa-f]"
_PRIVATE = re.compile("|".join((
    r"(?<=AMI connect failed for )\S+",  # AmiClient.connect and AmiPool.call, whatever the host is called
    r"(?<=AMI at )\S+",
    r"(?<![^\s@])[^\s@]+@\S+",  # password@server, user@host
    r"(?<![A-Za-z0-9_.-])(?:[A-Za-z0-9_-]+\.)+[A-Za-z]{2,}:\d\S*",  # server.example:port
    r"(?<!\d)\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?…?",  # IPv4
    r"(?<!\d)\d{1,3}\.(?:\d{1,3}\.?){0,3}…",
    # IPv6, and a MAC address: at least three colons, or two together. A time of day has two at most.
    rf"\[?(?<![0-9A-Za-z])(?:(?:{_HEX}{{0,4}}:){{3,}}{_HEX}*|{_HEX}{{0,4}}::{_HEX}+|{_HEX}{{1,4}}::)(?:\.\d+)*(?:%\w+)?(?:\](?::\d+)?)?…?",
    rf"(?<![0-9A-Za-z])(?:{_HEX}{{4}}:|(?:{_HEX}{{0,4}}:){{2}}){_HEX}*…",
)))

# Why something scheduled didn't run, where that is its owner's account: Engine.owner_barred, ScheduledActions._barred,
# run_verb, and a refused resume of a scheduled link. Whoever words one of them another way changes it here too (a test
# fails until then).
OWNER_MAY_NOT = "its owner may no longer run it"
_ACCOUNT = r"[A-Za-z0-9_.-]+"


def _cut(words: str, shortest: str) -> str:
    """A pattern for a beginning of ``words``, no less than ``shortest``, at which the log cut the text short."""
    return "(?:" + "|".join(re.escape(words[:end]) for end in range(len(words), len(shortest) - 1, -1)) + ")…$"


_OWNER = re.compile("|".join((
    rf"\bthe account (?:{_ACCOUNT} was removed|(?:{_ACCOUNT}(?: [a-z ]*)?)?…$)",
    rf"(?<![A-Za-z0-9_.-]){_ACCOUNT} (?:may not control \d+…?|{_cut('may not control ', 'may n')}"
    rf"|may no longer link these nodes|{_cut('may no longer link these nodes', 'may n')})",
    r"\bonly admins may s(?:chedule [^·]*? on a hub network|[^·]*…$)",
)))


# A search reads every detail the operator may see, and most say the same things again.
@lru_cache(maxsize=16384)
def for_operators(text: str) -> str:
    """``text`` with every address and login in it replaced by ``GONE``, and what tells of an account by ``OWNER_MAY_NOT``."""
    return _PRIVATE.sub(GONE, _OWNER.sub(OWNER_MAY_NOT, text))


def view_for(user: User) -> tuple[str, list[Any]] | None:
    """What ``user`` reads in place of the log's table, as SQL and its parameters; None for an admin, who reads the table.

    It has no ``peer``, the address an entry came from. Its ids are counted over what the user sees, since a gap in the
    stored ones would tell that something is hidden there; they keep the stored order, which is all that paging needs.
    """
    if user.allows("admin"):
        return None
    if not user.allows("operator"):
        raise PermissionError(f"{user.name} may not read the action log")
    kinds = sorted(ALLOWED | ALLOWED_OLD)
    where, params = f"action IN ({_marks(kinds)})", list(kinds)
    if user.nodes is not None:
        where += f" AND node IN ({_marks(user.nodes)})"
        params += user.nodes
    # The texts are cleaned outside the numbered rows, so that only the ones a query uses are.
    view = f"""(
        SELECT id, at, user, action, for_operators(node) AS node, for_operators(target) AS target,
               for_operators(detail) AS detail, result
        FROM (SELECT ROW_NUMBER() OVER (ORDER BY actions.id) AS id, at, user, action, node, target, detail, result
              FROM actions WHERE {where})
    )"""
    return view, params


def _marks(values: Any) -> str:
    return ", ".join("?" * len(values))
