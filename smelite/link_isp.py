"""Fork feature (link ISPs, arakasi1/sm-elite#89): the session ISP behind hub rows, tiles and Last heard's app users.

Hub rows, a repeater tile's outside link and Last heard's app users (callsigns,
not node numbers) can show the ISP of the connection-history session behind
them. Who sees one is the Connections page's rule, decided for each session by
the node it is on (``sessions.shows_private``): admins every ISP, an operator
limited to some nodes those nodes' only, and nobody else any. The live socket
goes to everyone, so no ISP travels on it, nor in the startup data or Last
heard: the page asks ``GET /api/isps`` when its links or app rows change.

A link between two watched nodes is a session on one end only (``kept_on``),
holding the other end's address, so its ISP shows on that end's row only.

Each ISP goes out as ``{"name": <full>, "short": <short>}``, the short name from
``isp_names.short_name`` with the site's ``[sessions] isp_names``.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from typing import Any

from .isp_names import short_name
from .sessions import Private, SessionStore, SessionTracker, shows_private

# Last heard rows looked up per call: more than the page ever lists.
MAX_HEARD = 100
# One Last heard row asked about: node:source:started, the source an app user's callsign.
_HEARD = re.compile(r"^(\d+):([A-Za-z0-9/_-]{1,32}):(\d+(?:\.\d+)?)$")


def heard_rows(raw: str, known: Collection[str]) -> list[tuple[str, str, str, float]]:
    """The Last heard rows in ``heard`` (comma-separated) worth looking up: (key, node, source, started).

    Only the first MAX_HEARD entries are read. An entry that doesn't parse, is
    on a node that isn't configured, or whose source is a node number is skipped:
    node rows get no ISP.
    """
    rows = []
    for key in raw.split(",")[:MAX_HEARD]:
        key = key.strip()
        match = _HEARD.match(key)
        if match is None or match.group(1) not in known or match.group(2).isdigit():
            continue
        rows.append((key, match.group(1), match.group(2), float(match.group(3))))
    return rows


def found(tracker: SessionTracker, store: SessionStore, private: Private,
          heard: list[tuple[str, str, str, float]], aliases: Mapping[str, str] | None = None) -> dict[str, Any]:
    """The ISPs a user who sees ``private`` gets: ``links`` {node: {remote: isp}} for the open sessions, and
    ``heard`` {key: isp} for the Last heard rows, each from the session up when it started. Each isp is
    {"name", "short"}, the short name with the site's ``aliases``. Unknown ISPs are left out."""

    def named(isp: str) -> dict[str, str]:
        return {"name": isp, "short": short_name(isp, aliases)}

    shown = {session["id"]: key for key, session in tracker.open.items() if shows_private(private, key[0])}
    links: dict[str, dict[str, dict[str, str]]] = {}
    for session_id, isp in store.isps(shown).items():
        node, remote = shown[session_id]
        links.setdefault(node, {})[remote] = named(isp)
    rows = {}
    for key, node, source, started in heard:
        if shows_private(private, node):
            isp = store.isp_at(node, source, started)
            if isp:
                rows[key] = named(isp)
    return {"links": links, "heard": rows}
