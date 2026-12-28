"""Who may do what with a scheduled action: the one table that the routes and the module behind them are both held to.

A letter for each way in, in the order of ``WAYS``: "+" it is done, or it runs; ``REFUSED`` has what a route answers for
the others, and ``SKIPPED`` what one that comes due says. The rules when it is saved and when it runs are two: an
operator's old connect on a hub network still runs, though nobody but an admin can add or resume one there.
"""

from asl_rm.config import NodeConfig, NodeInfo
from asl_rm.schedule import ACTIONS

HUB, EVENT_1, EVENT_2, CANYON = "1993", "1994", "1995", "1992"
FIRST, SECOND = "1998", "1999"
OUTSIDE = "1986"
TIME = "rpt cmd @ status 12"
SOUND, MESSAGE = "reboot", "announcements/net-tonight"

# ``edit`` saves the action again as it was, ``away`` turns it into a connect on ELSEWHERE, and ``due`` is one of theirs
# that comes due. The others are done to one that an admin added.
WAYS = ("add", "edit", "away", "pause", "resume", "run", "remove", "due")
# The same for a message on a hub, from Announce.
ANNOUNCE_WAYS = ("add", "pause", "resume", "remove")
# By name: the role, and the nodes the account is kept to: only the one the action is on, only ELSEWHERE, or None for all.
HERE, ELSEWHERE = "here", "elsewhere"
WHO = {
    "nobody": ("", None),
    "viewer": ("viewer", None),
    "operator": ("operator", None),
    "operator here": ("operator", HERE),
    "operator elsewhere": ("operator", ELSEWHERE),
    "admin": ("admin", None),
    "admin here": ("admin", HERE),
    "admin elsewhere": ("admin", ELSEWHERE),
}


# What a route answers for a letter, and what the result of one that comes due is; ``who`` owns it and ``node`` is
# one they may not control. "?" is one that nobody can have: a site without roles has no Link to or Remove from hub.
REFUSED = {
    "L": (401, "operator required"),
    "S": (403, "admin required: this is under Admin → Schedule. Use Scheduled links…, or Schedule… on a message in Announce"),
    "N": (403, "not allowed on this node"),
    "?": (400, ""),
    "0": (404, "this site keeps no messages"),
}
SKIPPED = {
    "G": "skipped: the account {who} was removed",
    "N": "skipped: {who} may not control {node}",
    "A": "skipped: only admins may schedule {label} on a hub network",
    "?": "failed: {why}",
}


def node(number, role=""):
    return NodeConfig(node=number, host="demo", port=0, user="demo", password="", network=NodeInfo(role=role, control="hub"))


class Site:
    """``first`` and ``other`` are the ends of its actions, which are all on ``first`` but Link to, on ``other``."""

    # Why a Link to and a Remove from hub that are left on a site without roles can't be made.
    impossible = {"move": f"{FIRST} is not one of the repeaters or partner hubs", "remove": f"{FIRST} is not one of the hubs"}

    def __init__(self, nodes, first, other, elsewhere, linked, rights, announce):
        self.nodes, self.elsewhere, self.rights, self.announce = nodes, elsewhere, rights, announce
        self.kinds = {
            **{action: {"node": first, "action": action, "target": OUTSIDE} for action in ("connect", "monitor", "local_monitor", "disconnect")},
            "disconnect_all": {"node": first, "action": "disconnect_all"},
            "command": {"node": first, "action": "command", "template": TIME},
            "play": {"node": first, "action": "play", "sound": SOUND},
            "message": {"node": first, "action": "play", "sound": MESSAGE, "scope": "links"},
            "move": {"node": other, "action": "move", "target": linked},
            "remove": {"node": first, "action": "remove", "target": other},
        }

    def each(self):
        """(kind of action, who, the letters of ``WAYS``) for all there are."""
        for kinds, rows in self.rights:
            for kind in kinds:
                for who, letters in rows.items():
                    yield kind, who, letters

    def kept_to(self, who, kind):
        """The nodes the account ``who`` is kept to when the action is of ``kind``; None for all."""
        return {None: None, HERE: [self.kinds[kind]["node"]], ELSEWHERE: [self.elsewhere]}[WHO[who][1]]

    def skipped(self, who, kind, letter, name):
        """The result of one that comes due and doesn't run, whose owner ``who`` is called ``name``."""
        # Kept to the node it is on, they may not control its other end.
        node = self.kinds[kind]["target" if WHO[who][1] == HERE else "node"] if letter == "N" else ""
        return SKIPPED[letter].format(who=name, node=node, label=ACTIONS[self.kinds[kind]["action"]].lower(), why=self.impossible.get(kind))

    def fields(self, kind):
        return {**self.kinds[kind], "at": "20:00", "days": [1]}

    def away(self):
        return {**self.fields("connect"), "node": self.elsewhere}


NOBODY = {"nobody": "LLLLLLLG", "viewer": "LLLLLLLN"}
# An admin kept to other nodes may still change, resume and run what another admin put on this one, unless it is a Link to
# or a Remove from hub. That is what the code does, not something that was decided.
ADMINS = {"admin": "++++++++", "admin here": "++N+++++", "admin elsewhere": "NN+++++N"}
BOTH_ENDS = {"admin": "++++++++", "admin here": "NNN+NN+N", "admin elsewhere": "NN++NN+N"}

NETWORK = Site([node(HUB, "hub"), node(EVENT_1, "hub"), node(EVENT_2, "hub"), node(CANYON, "repeater")], HUB, CANYON, EVENT_2, EVENT_1, (
    # An operator's own from before the schedule was for admins still run, but not what was never for operators here.
    (("connect", "disconnect", "play", "message"), {
        **NOBODY, "operator": "SSSSSSS+", "operator here": "SSSSSSS+", "operator elsewhere": "SSSSSSSN", **ADMINS}),
    (("monitor", "local_monitor", "disconnect_all", "command"), {
        **NOBODY, "operator": "SSSSSSSA", "operator here": "SSSSSSSA", "operator elsewhere": "SSSSSSSN", **ADMINS}),
    # These touch two of our nodes, and a kept account needs both.
    (("move", "remove"), {
        **NOBODY, "operator": "SSSSSSS+", "operator here": "SSSSSSSN", "operator elsewhere": "SSSSSSSN", **BOTH_ENDS}),
), {
    "nobody": "LLLL", "viewer": "LLLL", "operator": "++++", "operator here": "++++", "operator elsewhere": "NNNN",
    "admin": "++++", "admin here": "++++", "admin elsewhere": "NNNN",
})

STOCK = Site([node(FIRST), node(SECOND)], FIRST, FIRST, SECOND, SECOND, (
    (("connect", "disconnect", "play", "message", "monitor", "local_monitor", "disconnect_all", "command"), {
        **NOBODY, "operator": "++++++++", "operator here": "++N+++++", "operator elsewhere": "NNNNNNNN", **ADMINS}),
    # Left from when the site had roles: it can only be paused, removed or edited into something else.
    (("move", "remove"), {
        **NOBODY, "operator": "??++??+?", "operator here": "??N+??+?", "operator elsewhere": "NNNNNNNN",
        "admin": "??++??+?", "admin here": "??N+??+?", "admin elsewhere": "NN++??+N"}),
), dict.fromkeys(WHO, "0000"))
