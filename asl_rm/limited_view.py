"""Fork feature (public limited): what someone who isn't logged in may receive.

``[server] public`` decides only what someone who isn't logged in gets:
``read`` everything a viewer sees, ``none`` nothing but the login screen, and
``limited`` the live network and its activity without the facts about running
the site (the root-helper flag, setup state, host facts) or its records
(connection history, favorites and their activity). Roles decide what
logged-in people get, the same under every value.

The RX level meter's ``rx_level`` messages are live activity, like the RX lamp,
so ``limited`` sends them to everyone (#36). Repeaters' health
dots are host facts: the socket sends them only where ``may_see_host`` allows,
like the header pill (#49). The live view's ``last_keyup``,
when each quiet hub link's node last talked on the hub, comes from Last heard,
which ``limited`` keeps open, so it goes to everyone (#73).

Link classes (``class``: Club, Partner, Linked, Member or Visitor, from
``link_class``) on the socket's snapshots and in Last heard show how the
network is used, so
``limited`` sends them to everyone too (#72). Membership isn't
a login. The site tag (``[site] site_tag`` on our own hubs and repeaters) names
the site that publishes the page, like its title, so ``limited`` keeps it
(#78). A partner's operator tag (``operator`` on its hubs and
repeaters) is how a visitor tells its repeater from ours where both share a site
name, so ``limited`` sends it to everyone too, as ``read`` does (#103).
A Linked link's count of the nodes behind it (``linked``) is live activity
like the card's own "N linked", so it goes to everyone too (#79).
The tree behind that figure, every node a hub reaches as node numbers (``tree``,
from app_rpt's LinkedNodes), is read for the open hub watch only. It names who is
behind each visitor, so the socket strips it from every snapshot, for everyone
(#244).
A repeater's frequency and tone (``frequency``, and ``tone`` when one is set)
are on the air for anyone to hear, like its label, so ``limited`` sends them to
everyone too, a partner's repeater's included (#87,
#95). Tones from AllStarLink's directory (``tone`` on our own
nodes in the startup data and on each link of the socket's snapshots) are the
same public fact, so they go to everyone too (#98).
The label a node shows when another of ours has the same one (``display_label``
in the startup data: "Ridge Hill .94") is made of its label and its frequency,
tag or number, which ``limited`` sends anyway, so everyone gets it, and a
visitor can tell the two apart as well (#168).
Today's counters (``today``, in the startup data and on the socket) are the
tiles' and hub cards' figures, each repeater's TX time among them, so
``limited`` keeps them too (#68).
QSO lengths (``qso_longest_seconds`` and ``qso_typical_seconds`` in the daily
totals, ``today`` and the Stats page, and the Stats page's ``qso_list`` of every
QSO in the period for its timeline: when each started and how long it ran) are
the hub's activity like its QSO count, and say nothing of who talked, so they go
to everyone too (#145, #234).
So are its unanswered key-ups, and those of a repeater in no hub (``unanswered``
in the same figures, and ``unanswered_uncounted_days`` beside them in the
totals): counts, saying neither when nor where the calls were made
(#146). The Stats page's ``moments`` do say when and where:
each no-reply and kerchunk on a hub's timeline, its time and the node it came
from (a repeater, the hub, or an outside node, as Last heard names them), with
``detail_from``, the first day they were kept. They are the same activity Last
heard shows everyone, drawn on the timeline, so they go to everyone too
(#235).
The Stats page's outside callers (``summary.callers``: how many different
outside nodes and callsigns connected to the hubs in the period, and from when
connection history holds them) are a count of the hubs' activity, beside the
talkers list that page already sends, so they go to everyone too; never who
or from which address (#238).
A year's ``heatmap`` (each hub's QSO minutes by weekday and hour) and the
busiest time (``summary.busiest``) are worked out from the same QSO lengths
everyone gets, so they go to everyone too (#237).
Link ISPs on hub rows, tiles and Last heard's app users are connection history's
private fields, so they never ride the socket, the startup data or Last heard:
only ``/api/isps`` carries them, to operators and admins, and with ``limited``
someone not logged in gets "login required" there (#89).
Callsign names (app users' names and places, node owners' names from
callook.info) are about people, not the network's activity, so ``limited`` never
sends them: they ride only the socket's ``names`` messages, which go only where
``may_see_names`` allows (#97).

The network map (``network_map`` in the startup data, ``netmap`` messages on
the socket) is built from the same snapshots as the hub table and carries only
what it shows: links, their classes, modes and states, which of two joined hubs
dialed the other (#161), who is keyed, since when (``since`` on a
talker, as Last heard's live row says, #163) and when each station
last keyed up (``heard``, the hub table's order, #162), with no
addresses, host vars or operator tags. The one setting in it is each of our nodes' own
time-out (``timeout``, #163), which anyone on the air
runs into, like its frequency, so it goes to everyone too, a partner's included; the
startup data leaves it out. How near a node is to it goes with it, cut by
``public_timeout``: since when it has transmitted without a break, whether it is timed out,
which everyone on the air hears, and whether that is a guess (#377). So ``limited`` sends the map to everyone who
may watch the network; with ``none``, someone who isn't logged in gets neither
(#99). Its far rings (``network_map = asl``) are
AllStarLink's public stats: node numbers, directory descriptions, link modes,
a keyed flag and which branch each node is in (``via``), with none of the stats'
server facts. A hub's Linked link also names the far node its stats show keyed
beyond it, with its description and how many are (``far_talker``,
#254): the same facts a branch shows once anyone opens it.
A talker's ``path`` (#260) names the nodes of ours its audio
crosses on its way in, which the message's ``audio`` already draws, and never a
far node.
So they ride the same message to the same people, and anyone who
gets the map may open and close a "+N" branch (``may_expand_map``): the click
only changes what is drawn, on every page alike, and the crawl it leads to
spends the one shared budget, so a visitor can't cause more requests than anyone
else (#100, #166).

A bridge (``role = bridge``, a DVSwitch node that carries a talkgroup into a
hub) is drawn in the hub it is in, which the ``network`` message says
(``bridges``, by the same links as a repeater's hubs), with its role, label and
tag in the startup data like any of our nodes. Where digital users can hear the
network is as public as where a repeater is, so ``limited`` sends all of it to
everyone who may watch the network, ``bridges`` included, as ``read`` does
(#223). What a bridge carries is as public: its mode and
talkgroup (``bridge_tunes`` messages on the socket, cut by
``public_bridge_tunes`` to ``mode`` and ``talkgroup``) go to everyone. Whether
Analog_Bridge answers (``online``) is about running the site, so only where
``may_see_bridge_status`` allows: logged-in users, for as long as the login
lasts, and with ``read`` someone who isn't logged in, as the host facts. Its status beyond that (errors, version,
when it last changed) and every control stay in the DVSwitch panel, for
operators and admins (#228).
What the site writes about a bridge in nodes.ini (``network_name``, ``carries``
and ``bridged_to`` in the startup data: the network it links to, what it carries
and what that network bridges onto it) says where digital users hear the
network, like its label, so it goes to everyone too (#285).
Who talks on a bridge's digital side goes to everyone who may watch the network too:
``talker`` and ``talker_mode`` on its key-ups in Last heard, and the same two, cut by
``digital_talker``, in the ``network_view`` message's ``talkers`` and as ``digital`` on
a talker of the map. The callsign, or the ID, is public on the air, where every digital radio shows
it (the maintainer's decision, #227). Where the bridge's log is
(``talkers`` in nodes.ini) goes to nobody, logged in or not; the startup data says
only that a bridge names its talkers (``names_talkers``).
Why the dashboard keeps a bridge out of its hub (``out`` on its ``bridges``
entry, cut by ``bridge_out``) goes to everyone who may watch the network too:
its hub, and the hub that linked out and the outside node, which the map shows
them anyway; never its mode, when it left, or whether its return failed. That a
bridge should be back but isn't is about running the site, so it is a ⚠ on its
hub for operators and admins only, laid over the failure flags by ``flags_for``,
in place of a stored one on the same hub until it goes (#230).
Which outside links someone chose to keep a bridge in for (``kept`` on the same
entry, cut by ``bridge_kept``) goes to the same people as why one is out: the hub
that linked out and the outside node, never who chose it or when (#317).
So is an open hub's ⚠ for a node it drops that keeps coming back, or for a
node of ours that doesn't answer and so holds up its watch: operators' and
admins' on hubs they may control, laid over the flags by ``open_hub_flags``
beside any other ⚠ there, never in its place (#249).
What an open hub's watch makes of who brings what (``open_hub_marks``
messages: the count behind a visitor, or its loop, and the hub's count it can't
pin on anyone) accuses its visitors and tells how to stay under the limit, so
under every public value it goes only where that hub's ⚠ goes: to operators and
admins, each hub's only to those who may control it, for as long as the login
lasts (``may_see_open_hub_marks``, ``open_hub_marks_for``,
#248).

The Web SDR (``[web_sdr]``, #394) is the site's to keep to people who are logged in, so one check,
``web_sdr``, decides who gets all there is of it: its address, its name and the site's bookmarks for it (``web_sdr`` in
the startup data) and the opening for that address in the page's security policy
(``web_sdr_opening``), which would name it as well. With ``access = everyone`` that
is everyone who may watch the network; with ``login``, or a value there isn't, only
logged-in users, and anyone else gets no sign that there is one. What is wrong with
its setup (``web_sdr_setup``) is about running the site, so only admins get it, and only they get the list of bookmarks
to edit (``web_sdr_api.py``), with an address that can't be used too. The
demo's made-up one (#396) asks the same check before it lets anyone connect, and is
wrapped by ``capped`` with a count of its own.

Site tag colors (``site_tag_colors`` in the startup data) go with the tags
they color, so ``limited`` keeps them all, a partner's included
(#101, #103).

The site's own custom themes (``site_themes`` in the startup data) are public
like the site default theme, which every page gets to paint itself before
anyone logs in: anyone may pick one in their own browser. So they go to
everyone under every value, cut by ``public_site_themes`` to what a theme is
(its key, name, colors and font), whatever the stored entries carry
(#108).

When an admin last reset everyone's theme (``theme_reset`` in the startup
data) goes to everyone under every value there is (``may_see_theme_reset``): a
visitor's browser keeps a theme pick like anyone's, and the login screen is
painted with it. It is a time and nothing else, not who did it; a new value
fails closed (#170).

The site logo (``/site/logo``, and its version as ``site_logo`` in the startup
data) names the site, like its title and theme, and the login screen shows it
too. So it goes to everyone under every value there is (``may_see_logo``); a new
one fails closed. The startup data says nothing else about it
(#156).

When a login runs out (``login_expires`` in the startup data) is a fact about
the requester's own login, not the site, so only a logged-in user gets it,
under every public value; someone who isn't logged in gets nothing new
(#107).

Whether a page shows favorites (the socket action ``favorites``) decides
whether the server asks AllStarLink about them at all (#118).
Only operators' and admins' pages show favorites, so only their reports count
(``may_watch_favorites``), under every public value: a viewer or someone who
isn't logged in can't make the server spend the stats budget, even with a
hand-written client (#124).

Failure flags (``schedule_flags`` messages, the ⚠ on a hub card or repeater tile
whose scheduled action failed) are about running the site, so under every
public value only operators and admins get them, each for the nodes they may
control (``may_see_schedule_flags``, ``schedule_flags``); a viewer or someone
who isn't logged in is sent no such message at all (#143). An
operator gets only those of scheduled links and scheduled messages, since the
whole Schedule is for admins (#195).

Which links a scheduled link made, by its name (``link_names`` messages on the
socket), tell which node a run took where, so under every public value only
logged-in users get them, for as long as the login lasts
(``may_see_scheduled_links``); for anyone else the link looks like any other.
The list itself (``/api/scheduled-links``) is for operators and admins
(#148), and so is ending a running one now (#360). When such a link ends, what
it still waits for and when it ends at the latest (``link_ends`` messages) go to
the same people by the same check, and to nobody else (#172).

The one thing told to everyone who may watch the network is each hub's next
scheduled link, so people know when to tune in: its name and start time
(``next_links`` messages on the socket, cut by ``public_next_links``), never its
id, nodes, owner, end or how its runs went. Logged-in users get the same
message. With ``none``, someone who isn't logged in gets none, nor does a socket
whose login has ended (``may_see_next_links``, #150).
With the map on, each hub box's schedule line (``hub_schedule`` messages, cut by
``public_hub_schedule``) goes to the same people by the same rule
(``may_see_hub_schedule``): the scheduled link on now, from the runs, with its
end and whether that waits for a pause, and the next start in the week, with its
end and whether it is one-time, as names and times, and the same for every other
start in the week, for the agenda behind the line (#269). Never
an id, a node beyond the hub, the owner or how its runs went (#268), nor whether
someone may end it or change its end: the agenda asks that apart, which only
operators and admins may (``/api/scheduled-links/on-now/{hub}``, #361, #367).
The same message's ``nodes`` (cut by ``public_node_schedule``) give each repeater's
card its own line (#284): the scheduled link that moves it, on now
or next, as a name and times, and the hub of ours it goes into, which the map names
anyway. An outside node it goes to is never named, nor is anything else.

What was heard during each run of a scheduled link (``runs`` on the Stats page)
says what the site had planned and who was linked where, so under every public
value only logged-in users get it (``may_see_runs``). It is in no other answer
and no socket message (#152).

The live connection's messages name their rules here in ``socket_messages`` (#329),
where one without a rule can't be defined and one for everyone says so
(``everyone``). Upstream's handlers ask the other questions here through small edits marked
``Fork feature (public limited)``. Everything is trimmed on the server: what
the page doesn't show is still published if it is sent. The live connection's
handler is wrapped by ``capped`` so one client can't tie up the hub; an IPv6
client counts per /64 (``limit_key``, #64).

A live connection opened with a login is closed within 10 seconds of that login
ending (``login_stands``, #323), so what was decided when it opened never
outlasts the login. The page connects again as someone who isn't logged in.
"""

from __future__ import annotations

import functools
from collections import Counter
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping
from datetime import tzinfo
from typing import Any

from aiohttp import web

from . import web_sdr_bookmarks
from .limit_key import limit_key
from .netmap import is_on as map_is_on
from .schedule_flags import KINDS, LINK, MESSAGE
from .schedule import run_label
from .scheduled_links import MAX_NAME, BridgeDrop, ScheduledLink, clean_name
from .hub_schedule import OnNow, Start, agenda_day, clock_label, day_label
from .web_sdr import EVERYONE, WebSdr

# Bootstrap keys about how the site is set up, not about the network.
SITE_KEYS = ("admin_tools", "needs_setup", "setup_code_file")
# Connection history (link ISPs among it) and favorites: refused, not trimmed, so the answer can't tell whether they exist.
LOGIN_PATHS = frozenset({"/api/sessions", "/api/sessions.csv", "/api/isps", "/api/favorites", "/api/favorites/watch"})

# Live connections one client (an IPv4 address or IPv6 /64) may hold without logging in: a few tabs, not a hub's
# worth of polling.
SOCKETS_PER_ADDRESS = 10


def applies(request: web.Request) -> bool:
    """True when this request gets the limited view: public = limited and nobody is logged in."""
    return request.app["engine"].settings.public == "limited" and request["user"] is None


def everyone(_request: web.Request) -> bool:
    """The rule of a socket message that goes to whoever has a live connection (``socket_messages``). With public = none
    that is only logged-in users."""
    return True


def login_stands(request: web.Request) -> bool:
    """Whether the login this live connection was opened with still stands, under every public value (#323).

    It is read again each time, so it ends with a logout, its end time, a changed password or the user's removal. A
    changed role or list of nodes doesn't end it.
    """
    return request.app["engine"].auth.user_for_token(request["token"]) is not None


def needs_login(request: web.Request) -> bool:
    """True when the limited view refuses this call with "login required": connection history and favorites."""
    return request.path in LOGIN_PATHS and applies(request)


def may_see_drop_reasons(request: web.Request) -> bool:
    """Whether connection history may say why the open hub watch dropped a session (#251).

    Only for someone logged in, even with public = read: the public view accuses nobody of bringing too many nodes.
    """
    return request["user"] is not None


def trim_drop_reasons(request: web.Request, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Connection history's sessions without why the open hub watch dropped them (#251), unless
    ``may_see_drop_reasons``."""
    if not may_see_drop_reasons(request):
        for item in items:
            item.pop("drop_reason", None)
    return items


def trim_drop_reason_column(request: web.Request, columns: tuple[str, ...]) -> tuple[str, ...]:
    """Connection history's CSV columns without the drop reason (#251) unless
    ``may_see_drop_reasons``, as ``trim_drop_reasons`` cuts it from the list; and on a site with no open hub, whose CSV
    stays as it was."""
    if may_see_drop_reasons(request) and getattr(request.app["engine"], "open_hubs", None) is not None:
        return columns
    return tuple(column for column in columns if column != "drop_reason")


def may_see_open_hub_marks(request: web.Request) -> bool:
    """Whether this socket may carry what the open hub watch makes of who brings what (``open_hub_marks`` messages,
    #248): on a site with an open hub, an operator's or admin's who may control some node, under every
    public value. Which hubs' marks it gets is ``open_hub_marks_for``'s, each time one is sent."""
    engine = request.app["engine"]
    user = engine.auth.user_for_token(request["token"]) if request["user"] is not None else None
    return getattr(engine, "open_hubs", None) is not None and user is not None and bool(flagged_nodes(engine, user))


def open_hub_marks_for(request: web.Request, marks: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The open hubs' ``marks`` (#248) this socket's user may see now: those of the hubs they may
    control, as with the open hub's ⚠ (``open_hub_flags``), so none for a viewer.

    The login is read again each time: a change to the account doesn't close the socket, and a login's end does only
    within 10 seconds (#323).
    """
    engine = request.app["engine"]
    user = engine.auth.user_for_token(request["token"])
    nodes = set(flagged_nodes(engine, user)) if user is not None else set()
    return {hub: mark for hub, mark in marks.items() if hub in nodes}


def may_see_host(request: web.Request) -> bool:
    """Whether the health check may carry the host's facts (load, temperature, disk, uptime).

    Logged-in users always may; someone who isn't logged in only with public = read.
    """
    return request["user"] is not None or request.app["engine"].settings.public == "read"


def may_see_names(request: web.Request) -> bool:
    """Whether the socket may carry callsign names (``names`` messages).

    The host facts' rule: logged-in users always may; someone who isn't logged in only with public = read, so a new
    value fails closed.
    """
    return may_see_host(request)


def may_see_bridge_status(request: web.Request) -> bool:
    """Whether the socket's ``bridge_tunes`` messages may say whether each bridge answers (#228).

    On a site with node roles, the only sites with bridges, the host facts' rule: logged-in users always may; someone
    who isn't logged in only with public = read, so a new value fails closed. The login is read again each time, since
    a socket is only closed within 10 seconds of its login's end (#323).
    """
    engine = request.app["engine"]
    logged_in = request["user"] is not None and engine.auth.user_for_token(request.get("token")) is not None
    return engine.settings.has_roles() and (logged_in or engine.settings.public == "read")


def public_bridge_tunes(tunes: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Each bridge's ``bridge_tunes`` entry as everyone gets it: its mode and talkgroup, and nothing else. One that
    doesn't answer has neither (#228)."""
    return {node: {key: entry[key] for key in ("mode", "talkgroup") if key in entry} for node, entry in tunes.items()}


def digital_talker(talker: str, mode: str) -> dict[str, str]:
    """Who talks on a bridge's digital side as everyone gets it (#227): a callsign or an ID, and the mode
    it came by; never when it was logged, its talkgroup, or anything else the log says."""
    return {"talker": talker, "talker_mode": mode} if talker else {}


def public_timeout(count: Mapping[str, Any]) -> dict[str, Any]:
    """What the map tells everyone of a node's count toward its time-out (#377): since when, whether it is timed out,
    and whether NodeStat can't be read, so the page has to guess; never why it can't."""
    return {key: count[key] for key in ("tx_since", "timed_out", "unread") if key in count}


def bridge_out(drop: BridgeDrop, held: bool) -> dict[str, str]:
    """What every page is told of a bridge the dashboard keeps out of its hub (the ``network`` message's ``out``,
    #230): its hub, and while ``held`` the hub that linked out and the outside node, which the map shows
    everyone anyway. Never its mode, when it left, or whether its return failed."""
    return {"hub": drop.hub, "source": drop.source, "remote": drop.remote} if held else {"hub": drop.hub}


def bridge_kept(links: Iterable[tuple[str, str]]) -> list[dict[str, str]]:
    """What every page is told of a bridge someone chose to keep in while its hub links out (the ``network`` message's
    ``kept``, #317): each such link, as the hub that dialed and the outside node, which the map shows everyone anyway.
    Never who chose it, or when."""
    return [{"source": source, "remote": remote} for source, remote in links]


def may_see_favorites_activity(request: web.Request) -> bool:
    """Whether this socket may carry favorites activity (``stats`` messages): the host facts' rule, so
    with limited not someone's who isn't logged in, whose page shows no favorites, and a new value fails closed."""
    return may_see_host(request)


def may_watch_favorites(request: web.Request) -> bool:
    """Whether this socket's "shows favorites" report counts, starting the favorites loop (#118).

    Only an operator's or admin's, the people whose page shows favorites, under
    every public value (#124). A viewer, someone who isn't logged
    in, or a role added later never counts; what each of them is sent is unchanged.
    """
    user = request["user"]
    return user is not None and user.allows("operator")


def may_see_schedule_flags(request: web.Request) -> bool:
    """Whether this socket may carry failure flags (``schedule_flags`` messages): an operator's or admin's, on a site
    with node roles, under every public value (#143)."""
    user = request["user"]
    engine = request.app["engine"]
    return user is not None and user.allows("operator") and engine.settings.has_roles() and engine.schedule is not None


def flagged_nodes(engine: Any, user: Any) -> list[str]:
    """The nodes whose failure flags this user gets, and clears by opening the schedule: those they may control."""
    return [node for node in engine.settings.monitored_ids() if user.can_command(node)]


def flagged_kinds(user: Any) -> tuple[str, ...]:
    """What may have failed for this user to get its flag: only admins have the schedule on a site with node roles,
    which are the only sites with flags (``commands.refuses_schedule``), and operators schedule messages and links there."""
    return KINDS if user.allows("admin") else (LINK, MESSAGE)


def schedule_flags(request: web.Request) -> dict[str, dict[str, Any]]:
    """The failure flags this socket's user may see now and hasn't: only on nodes they may control.

    The login is read again each time: a change to the account doesn't close the socket, and a login's end does only
    within 10 seconds (#323).
    """
    engine = request.app["engine"]
    user = engine.auth.user_for_token(request["token"])
    if user is None:
        return {}
    return flags_for(engine, user)


def flags_for(engine: Any, user: Any) -> dict[str, dict[str, Any]]:
    """The failure flags ``user`` gets now, by node. Fork feature (bridges, #230): with, ahead of them,
    the ⚠ of a hub whose bridge should be back but isn't, on hubs they may control. That one is no failure seen once:
    it lasts as long as the bridge is out, so opening the schedule leaves it, and it goes when the bridge is back.

    A hub shows one ⚠, so on a hub with a stored failure too the bridge's shows in its place. The stored one isn't seen
    by that: it shows again once the bridge's goes, unless the schedule, which lists that failure, was opened meanwhile.
    An open hub's own ⚠s come with whichever that is (``open_hub_flags``).
    """
    nodes = flagged_nodes(engine, user)
    flags = engine.schedule.flags.unseen(user.name, nodes, flagged_kinds(user))
    watch = getattr(engine, "bridge_watch", None)
    overdue = watch.overdue if watch is not None else {}
    return open_hub_flags(engine, nodes, {**flags, **{hub: dict(flag) for hub, flag in overdue.items() if hub in nodes}})


def open_hub_flags(engine: Any, nodes: Collection[str], flags: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Fork feature (open hubs, #249): ``flags`` with each open hub's own ⚠s (a node that keeps coming
    back after each drop, or a loop through a node it never drops, #250) on the hubs in ``nodes``. They hide no other
    flag and none hides them: on a hub with another flag they go in that flag's ``also``; otherwise the first is the
    hub's flag, with the rest in its ``also``. Each goes by itself once its cause has, as the watch keeps them only in
    memory."""
    watch = getattr(engine, "open_hubs", None)
    for hub, warnings in (watch.warnings.items() if watch is not None else ()):
        if hub not in nodes or not warnings:
            continue
        more = [dict(warning) for warning in warnings]
        flag = flags[hub] if hub in flags else more.pop(0)
        flags[hub] = {**flag, "also": more} if more else flag
    return flags


def may_see_scheduled_links(request: web.Request) -> bool:
    """Whether this socket may carry scheduled links' names (``link_names`` messages) and when those end (``link_ends``,
    #172): a logged-in user's, on a site with node roles, under every public value (#148).

    The login is read again each time, since a socket is only closed within 10 seconds of its login's end (#323).
    """
    engine = request.app["engine"]
    return (request["user"] is not None and engine.settings.has_roles() and engine.link_runner is not None
            and engine.auth.user_for_token(request["token"]) is not None)


def may_see_next_links(request: web.Request) -> bool:
    """Whether this socket may carry each hub's next scheduled link (``next_links`` messages), on a site with node roles:
    a logged-in user's, and anyone's who may see the network's activity without logging in (#150).

    The login is read again each time, since a socket is only closed within 10 seconds of its login's end (#323).
    A new public value fails closed.
    """
    engine = request.app["engine"]
    return (engine.settings.has_roles() and engine.scheduled_links is not None
            and (engine.settings.public in ("read", "limited") or engine.auth.user_for_token(request["token"]) is not None))


def public_next_links(found: Mapping[str, tuple[float, ScheduledLink]], zone: tzinfo | None = None) -> dict[str, dict[str, str]]:
    """Each hub's next scheduled link as everyone gets it: its name and start time, in words, and nothing else.

    The name is cleaned and cut here too: a restored backup's names were never checked.
    """
    return {hub: {"name": public_link_name(link.name), "start": run_label(begins, zone)}
            for hub, (begins, link) in sorted(found.items())}


def public_link_name(name: str) -> str:
    """A scheduled link's name as everyone gets it: cleaned and cut here too, since a restored backup's names were never
    checked."""
    return clean_name(name)[:MAX_NAME]


def may_see_hub_schedule(request: web.Request) -> bool:
    """Whether this socket may carry each hub's schedule line (``hub_schedule`` messages, #268): as
    ``next_links``, on a site with node roles and the map on, whose hub boxes show it.

    The login is read again each time, since a socket is only closed within 10 seconds of its login's end (#323).
    A new public value fails closed.
    """
    return may_see_next_links(request) and map_is_on(request.app["engine"].settings)


def public_hub_schedule(under_way: Mapping[str, OnNow], upcoming: Mapping[str, list[Start]], clock: float,
                        zone: tzinfo | None = None) -> dict[str, dict[str, Any]]:
    """Each hub's schedule line and week as everyone gets them: names, times and whether it is one-off; never an id, a
    node, the owner or how its runs went. ``clock`` is now, which says which day is Today (#269). The
    names as ``public_link_name`` leaves them."""
    def now_entry(on: OnNow) -> dict[str, Any]:
        return {"name": public_link_name(on.run.name), "ends": on.run.ends, "ends_label": clock_label(on.run.ends, zone),
                "waiting": on.waiting}

    def start_entry(start: Start) -> dict[str, Any]:
        return {"name": public_link_name(start.link.name), "start": start.begins,
                "start_label": day_label(start.begins, zone), "day": agenda_day(start.begins, clock, zone),
                "start_clock": clock_label(start.begins, zone), "ends": start.ends,
                "ends_label": clock_label(start.ends, zone), "once": bool(start.link.date)}

    return {hub: {"now": now_entry(under_way[hub]) if hub in under_way else None,
                  "upcoming": [start_entry(start) for start in upcoming.get(hub, [])]}
            for hub in sorted({*under_way, *upcoming})}


def public_node_schedule(under_way: Mapping[str, OnNow], upcoming: Mapping[str, list[Start]], hubs: Collection[str],
                         zone: tzinfo | None = None, *, bridges: Collection[str] = ()) -> dict[str, dict[str, Any]]:
    """Each repeater's own line (#284) as everyone gets it: what moves it on now, or next, as a name,
    times and the hub it goes into, which is one of ``hubs``, or None for an outside node, which isn't told. The node
    itself is the key: one of ours, on the map. The names as ``public_link_name`` leaves them. Nothing for ``bridges``
    (#320): their cards have no such line, and the line of the hub each goes into says it."""
    def into(target: str) -> str | None:
        return target if target in hubs else None

    def now_entry(on: OnNow) -> dict[str, Any]:
        return {"name": public_link_name(on.run.name), "into": into(on.run.target), "ends": on.run.ends,
                "ends_label": clock_label(on.run.ends, zone), "waiting": on.waiting}

    def next_entry(start: Start) -> dict[str, Any]:
        return {"name": public_link_name(start.link.name), "into": into(start.link.target), "start": start.begins,
                "start_label": day_label(start.begins, zone)}

    return {node: {"now": now_entry(under_way[node]) if node in under_way else None,
                   "next": next_entry(upcoming[node][0]) if upcoming.get(node) else None}
            for node in sorted({*under_way, *upcoming} - set(bridges))}


def may_see_runs(request: web.Request) -> bool:
    """Whether the Stats page may list the runs of scheduled links: for a logged-in user, under every public value, on a
    site that keeps them (with node roles and Last heard; #152)."""
    return request.app["engine"].run_summaries is not None and request["user"] is not None


def may_see_activity(request: web.Request) -> bool:
    """Whether the startup data may carry the network's activity (today's counters).

    Logged-in users always may. With public = none, someone who isn't logged in
    reads the startup data only for the login screen, so never; with read or
    limited, yes, as the socket sends it. Any other value is never, so a new
    one fails closed until it is added here.
    """
    return request["user"] is not None or request.app["engine"].settings.public in ("read", "limited")


def network_map(request: web.Request) -> str | None:
    """The network map's setting for this request's startup data, or None to leave the key out.

    None when the map is off, and for someone who isn't logged in wherever the
    startup data carries no activity (``may_see_activity``: public = none).
    """
    settings = request.app["engine"].settings
    if not map_is_on(settings) or not may_see_activity(request):
        return None
    return settings.network_map


def may_see_map(request: web.Request) -> bool:
    """Whether this socket may open the network map: whoever gets its setting in the startup data.

    So someone who isn't logged in may with read or limited, and a new public value fails closed.
    """
    return network_map(request) is not None


def may_expand_map(request: web.Request) -> bool:
    """Whether this socket may open and close "+N" branches on the network map: whoever may see the map.

    With limited, someone who isn't logged in may too (the data is public and the
    budget is shared); with none they have no socket at all. A new public value
    fails closed through ``may_see_activity``.
    """
    return may_see_map(request)


def may_see_logo(request: web.Request) -> bool:
    """Whether this request may load the site logo and learn its version: anyone, under every public value there is.

    With none, someone who isn't logged in gets it for the login screen. A new public value fails closed.
    """
    return request["user"] is not None or request.app["engine"].settings.public in ("read", "limited", "none")


def may_see_theme_reset(request: web.Request) -> bool:
    """Whether this request learns when everyone's theme was last reset: anyone, under every public value there is.

    A browser that isn't logged in may hold a theme pick to drop too. A new public value fails closed.
    """
    return request["user"] is not None or request.app["engine"].settings.public in ("read", "limited", "none")


def web_sdr(request: web.Request) -> WebSdr | None:
    """The site's Web SDR if this request's person may have it, else None: the one check for all of it (#394).

    Anyone logged in may, under every public value. Someone who isn't may only with ``access = everyone``, on a site that
    lets them watch the network; a new public or access value fails closed.
    """
    found = getattr(request.app["engine"], "web_sdr", None)
    if found is None or not found.url:
        return None
    if request.get("user") is not None:
        return found
    return found if found.access == EVERYONE and request.app["engine"].settings.public in ("read", "limited") else None


def web_sdr_opening(request: web.Request) -> str:
    """What the page's security policy adds to ``connect-src`` for this person, or ""."""
    found = web_sdr(request)
    return found.opening if found is not None else ""


def public_web_sdr(request: web.Request) -> dict[str, Any] | None:
    """The Web SDR as the startup data has it for whoever may have it: its address, the name the site gave it ("" for its
    own) and the site's bookmarks (each one's name, frequency and mode; no key without any), and nothing of how it is set up.
    None to leave the key out."""
    found = web_sdr(request)
    if found is None:
        return None
    bookmarks = web_sdr_bookmarks.listed(request.app["engine"].auth)
    return {"url": found.url, "name": found.name, **({"bookmarks": bookmarks} if bookmarks else {})}


def web_sdr_setup(request: web.Request) -> dict[str, Any] | None:
    """For the Admin page's Web SDR tab: the address in use ("" when it is bad) and what is wrong with the setup. Only
    for admins, under every public and access value, and only on a site whose ``url`` has anything in it; else None, to
    leave the key out."""
    found = getattr(request.app["engine"], "web_sdr", None)
    if found is None or request["user"] is None or not request["user"].allows("admin"):
        return None
    return {"url": found.url, "problems": list(found.problems)}


def login_expires(request: web.Request) -> int | None:
    """When this request's login runs out (Unix seconds), for the startup data's ``login_expires``, or None.

    Only a logged-in user gets it, under every public value: it tells them about
    their own login and nothing about the site, and someone who isn't logged in
    gets nothing new (#107).
    """
    if request["user"] is None:
        return None
    return request.app["engine"].auth.session_expires(request.get("token"))


def trim_bootstrap(request: web.Request, reply: dict[str, Any]) -> dict[str, Any]:
    """The page's startup data in the limited view: no setup facts, history off, no favorites files, and an
    ``operator`` key only on a partner's nodes."""
    if not applies(request):
        return reply
    for key in SITE_KEYS:
        reply.pop(key, None)
    for node in reply.get("nodes", []):
        if not node.get("operator"):  # a node with no partner tag carries the key no more than it did before #103
            node.pop("operator", None)
    reply["sessions"] = False
    reply["favorites"] = []
    return reply


def public_site_themes(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The site's themes as the startup data carries them, to everyone: each one's key, name, colors and font."""
    return [
        {"key": item["key"], "label": item["label"], "colors": dict(item["colors"]), **({"font": item["font"]} if item.get("font") else {})}
        for item in entries
    ]


def _held_sockets(engine: Any, count: str) -> Counter[str]:
    """Live connections held per client (``limit_key``) by people who aren't logged in, kept on the engine so each app
    counts its own."""
    held = getattr(engine, count, None)
    if held is None:
        held = Counter()
        setattr(engine, count, held)
    return held


def capped(
    handler: Callable[[web.Request], Awaitable[web.StreamResponse]], count: str = "limited_sockets",
) -> Callable[[web.Request], Awaitable[web.StreamResponse]]:
    """Wrap the live connection's handler: in the limited view, each client holds at most SOCKETS_PER_ADDRESS. Handlers
    with another ``count`` don't share it.

    The client is the address after trusted-proxy handling, counted by
    ``limit_key``: an IPv6 address by its /64. A connection past the cap gets a
    429 before the upgrade, so nothing is logged as an error. The slot is taken
    before the upgrade and freed however the handler ends.
    """
    @functools.wraps(handler)
    async def wrapper(request: web.Request) -> web.StreamResponse:
        if not applies(request):
            return await handler(request)
        held = _held_sockets(request.app["engine"], count)
        client = limit_key(request.remote or "")
        if held[client] >= SOCKETS_PER_ADDRESS:
            return web.json_response({"error": "too many live connections from this address; log in for more"}, status=429)
        held[client] += 1
        try:
            return await handler(request)
        finally:
            held[client] -= 1
            if held[client] <= 0:
                del held[client]
    return wrapper
