"""Inbound connection allow and deny lists.

The stock ASL3 dialplan ([radio-secure] in extensions.conf) checks the
Asterisk database before accepting a node link:

    allowlist/<local>/<remote>   if the family has any keys, only these connect
    denylist/<local>/<remote>    otherwise, these are refused

<remote> is a node number, or the callsign of someone who connects with an app
([allstar-public], web transceiver mode). Both count as keys of one family.

Only incoming links are affected. Links the node starts, and connections from
127.0.0.1, are never checked.
"""

from __future__ import annotations

import re

from .commands import NODE_RE, CommandError, check_command

LISTS = ("allowlist", "denylist")
COMMENT_RE = re.compile(r"^[A-Za-z0-9 .,_/()#:+\-]{0,50}$")
# Fork fix (callsigns in the lists): an app user's callsign is a key too.
_CALL = re.compile(r"(?=[^-]*[A-Za-z])(?=[^-]*\d)[A-Za-z0-9]{3,10}(-[A-Za-z0-9]{1,3})?")
_ROW = re.compile(r"^/(allowlist|denylist)/(\d+)/([^/\s:]+)\s*:\s*(.*)$")


def _node(value: str, label: str) -> str:
    text = str(value).strip()
    if not NODE_RE.fullmatch(text):
        raise CommandError(f"{label} must be a node number")
    return text


def entry(value: str) -> str:
    """A list entry as it is stored: a node number, or a callsign in upper case, as AllStarLink has it."""
    text = str(value).strip()
    if NODE_RE.fullmatch(text):
        return text
    if not _CALL.fullmatch(text):
        raise CommandError("enter a node number or a callsign")
    return text.upper()


def _list(value: str) -> str:
    name = str(value).strip().lower()
    if name in {"allow", "deny"}:
        name += "list"
    if name not in LISTS:
        raise CommandError("list must be allow or deny")
    return name


def log_name(value: object) -> str:
    """Fork fix (a deny's disconnect, arakasi1/sm-elite#179): what the action log calls a list. Never raises, since a
    change refused for its list's name is logged too."""
    return "deny list" if str(value or "").strip().lower().startswith("deny") else "allow list"


def show_command(which: str, local: str) -> str:
    return check_command(f"database show {_list(which)}/{_node(local, 'local node')}")


def stored_comment(comment: str) -> str:
    """A comment as it is stored. Fork feature (Who can connect on several hubs): also compared with what a hub has."""
    comment = " ".join(str(comment).split())
    if not COMMENT_RE.fullmatch(comment):
        raise CommandError("comment may use letters, numbers, spaces, and . , _ / ( ) # : + - (50 max)")
    return comment or "added from SM-Elite"


def put_command(which: str, local: str, remote: str, comment: str = "") -> str:
    value = stored_comment(comment)
    return check_command(
        f'database put {_list(which)}/{_node(local, "local node")} {entry(remote)} "{value}"'
    )


def del_command(which: str, local: str, remote: str) -> str:
    entry(remote)  # Removed as it is stored: one put there by hand may be in lower case.
    return check_command(f"database del {_list(which)}/{_node(local, 'local node')} {str(remote).strip()}")


def parse_lists(raw: str, local: str) -> dict[str, list[dict[str, str]]]:
    """Read ``database show`` output into allow and deny entries for one node."""
    found: dict[str, list[dict[str, str]]] = {"allowlist": [], "denylist": []}
    for line in raw.replace("\r", "").split("\n"):
        line = line.strip()
        if line.lower().startswith("output:"):
            line = line.split(":", 1)[1].strip()
        match = _ROW.match(line)
        if not match or match.group(2) != local:
            continue
        found[match.group(1)].append({"node": match.group(3), "comment": match.group(4).strip()})
    for rows in found.values():
        rows.sort(key=lambda row: (0, int(row["node"]), "") if row["node"].isdecimal() else (1, 0, row["node"]))
    return found
