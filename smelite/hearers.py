"""Who hears what a node plays to its links (fork feature, arakasi1/sm-elite#193).

What a hub plays goes to everything linked to it, through our other hubs too.
``hearers`` reads the links afresh, from the node on through every node of ours
they lead to. An outside node that one of those dialed, or may have dialed, must
not hear us unasked. Whoever dialed in is that hub's own user.

A scheduled link's alert asks ``hearers`` itself (link_alert_player.py), and
isn't played for an outside link still connecting either. Every other sound goes
through ``refuse_outside``, which leaves out links still connecting, since nobody
hears us over those. A sound nobody is there to answer for isn't
played, and a person is asked, and ``confirmed`` holds the nodes they were shown
and said yes to.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field

from .ami import AmiError
from .network import is_established
from .verbs import VerbError, Verbs


@dataclass(frozen=True)
class Hearers:
    """Who hears a sound: ``ours``, and by node number why each of the ``outside`` nodes would hear it, and why it isn't
    known who hears it through one of our ``unread`` ones."""

    ours: set[str] = field(default_factory=set)
    outside: dict[str, str] = field(default_factory=dict)
    unread: dict[str, str] = field(default_factory=dict)

    @property
    def doubts(self) -> dict[str, str]:
        """Everything that speaks against playing it, by node number; empty when only our own users hear it."""
        return self.outside | self.unread


async def hearers(verbs: Verbs, start: str, up_only: bool = False) -> Hearers:
    """Who hears what ``start`` plays to its links, by the links there are now; with ``up_only``, without those still connecting."""
    reached = {start: True}  # and whether a link that is up leads there
    outside: dict[str, str] = {}
    unread: dict[str, str] = {}
    ahead = [start]
    while ahead:
        node = ahead.pop()
        try:
            links = await verbs.answering(node)
        except (VerbError, AmiError) as exc:
            unread[node] = f"who would hear it isn't known: {exc}"
            continue
        for other, conn in links.items():
            if up_only and str(conn.get("state") or "").upper() == "CONNECTING":
                continue  # only a link known to be connecting: one whose state can't be told may carry the sound
            if other in verbs.roles:
                if other not in reached:
                    ahead.append(other)
                reached[other] = reached.get(other, False) or up_only or is_established(conn)
            elif (dialed := str(conn.get("direction") or "").upper()) != "IN":
                outside.setdefault(other, f"{other} would hear it: {verbs.name(node)} " + (
                    "is linked to it" if dialed == "OUT" else "has a link to it, and who dialed isn't known"))
    # A link still trying to reach a node that is down carries nothing.
    return Hearers(set(reached), outside, {node: why for node, why in unread.items() if reached[node]})


class WouldHear(Exception):
    """A sound isn't played: an outside node would hear it, or it can't be told who would, and nobody has said yes to that.

    It says why for the nodes not yet ``confirmed``. ``question`` is what to ask about all of them, and ``nodes`` those
    that a yes confirms.
    """

    def __init__(self, doubts: Mapping[str, str], confirmed: Collection[str] = ()):
        super().__init__("; ".join(why for node, why in doubts.items() if node not in confirmed))
        self.nodes = list(doubts)
        self.question = " ".join(f"{why[0].upper()}{why[1:]}." for why in doubts.values()) + " Play it anyway?"


async def refuse_outside(verbs: Verbs, node: str, confirmed: Collection[str] = ()) -> None:
    """Raise WouldHear unless everyone who hears what ``node`` plays to its links is our own user or ``confirmed``."""
    doubts = (await hearers(verbs, node, up_only=True)).doubts
    if doubts.keys() - set(confirmed):
        raise WouldHear(doubts, confirmed)
