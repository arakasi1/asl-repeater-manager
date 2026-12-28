"""When a scheduled link ends (fork feature, #149): at a pause, not in the middle of a conversation.

From the end time the end waits for ``pause`` with no key-ups on the hub.
Without one within ``local_after`` it listens only to local traffic, so an
outside net that keeps talking can't hold our node. ``limit`` after the end
time it goes whatever is on the air, and ``CLEAR_BEFORE`` before something else
scheduled on the same nodes starts.

These times run from the end time, which is saved with the run, so a restart
doesn't begin them again. What was heard isn't saved: silence only counts from
when the dashboard began to listen, since someone may have talked before that.

Kerchunks are no traffic. But only its end tells whether a transmission is one,
so while anyone is keyed there is no pause, and a kerchunk that ends leaves the
pause as long as if it had never been there.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from .history import Keyup
from .network import STALE_AFTER
from .scheduled_links import LEAVING, LINKED, LOCAL_WAIT, WAITING, Run
from .verbs import Verbs

# The end is over this long before something else scheduled on the same nodes starts.
CLEAR_BEFORE = 60.0
# Listening begins this long before the silence that counts: the runner looks every 10 s, and the first polls take a moment.
EARLY = 30.0
# Where a run is until it is decided that its end goes ahead.
BEFORE_END = (LINKED, WAITING, LOCAL_WAIT)


class Ear:
    """The key-ups of the last ``keep`` seconds, and since when each node has been polled without a break.

    ``merge`` makes transmissions of key-ups, as the daily totals get them, and
    ``live`` gives the key-ups still going on. They are merged when someone
    asks: a relay can be stored before the kerchunk it carried.
    """

    def __init__(self, merge: Callable[[list[dict], float], list[dict]], live: Callable[[float], list[dict]], keep: float):
        self.merge = merge
        self.live = live
        self.keep = keep
        self._rows: list[dict] = []
        self._since: dict[str, float] = {}
        self._polled: dict[str, float] = {}

    def polled(self, snapshot: Mapping[str, Any], now: float) -> None:
        """A node was polled, so it is listened to from now or still is."""
        if not snapshot.get("online"):
            return
        node = str(snapshot["node"])
        if not self._hears(node, now):
            self._since[node] = now
        self._polled[node] = now

    def heard(self, finished: Iterable[Keyup], now: float) -> None:
        """Take key-ups that just ended."""
        self._rows = [row for row in self._rows if row["ended"] >= now - self.keep]
        self._rows += [keyup.as_dict(now) for keyup in finished]

    def _hears(self, node: str, now: float) -> bool:
        # Either way round: polls go on while a tick that began at ``now`` reads the links.
        return node in self._polled and abs(now - self._polled[node]) <= STALE_AFTER

    def silence(self, traffic: Traffic, now: float) -> float:
        """For how long there is known to have been none of ``traffic``; 0 while someone is keyed."""
        since = min((self._since[node] for node in traffic.heard_at if self._hears(node, now)), default=now)
        for item in self.merge([*self._rows, *self.live(now)], now):
            if item["kerchunk"] or not traffic.counts(item):
                continue
            if item["live"]:
                return 0.0
            since = max(since, item["ended"])
        return now - since


@dataclass(frozen=True)
class Traffic:
    """Key-ups an end waits out: ``where`` in words, the nodes any of which hears them all, and which ones they are."""

    where: str
    heard_at: frozenset[str]
    counts: Callable[[Mapping[str, Any]], bool]


def on_hub(run: Run, verbs: Verbs) -> Traffic:
    """The key-ups on the hub the run's node is leaving or, for a hub, on it and the hub it is linked to.

    A repeater on an outside node has no hub, so it is what the repeater hears.
    """
    at = frozenset({run.node, run.target} & set(verbs.hubs)) or frozenset({run.node})

    def counts(item: Mapping[str, Any]) -> bool:
        return bool(at.intersection(item["heard_on"])) or _own_receiver(item, run.node, verbs)

    return Traffic(" and ".join(verbs.name(node) for node in (run.node, run.target) if node in at), at, counts)


def local(run: Run, verbs: Verbs) -> Traffic | None:
    """The part of that which is the node's own people; None when all of it is.

    - A repeater: its own receiver.
    - A bridge: its digital side, which its node shows as its own receiver.
    - A hub on an outside node: everything but what comes from that node.
    - A hub and a partner hub, whichever of them was linked: everything but what comes over the link between them.
    - Two hubs of our own: everything, since our people are on both sides.
    """
    node, target = run.node, run.target
    if node in verbs.repeaters or node in verbs.bridges:
        # The hub hears it too, when the repeater itself isn't answering.
        heard_at = frozenset({node, target} & {node, *verbs.hubs})
        return Traffic(f"{verbs.name(node)}'s {'digital side' if node in verbs.bridges else 'own receiver'}", heard_at, lambda item: _own_receiver(item, node, verbs))
    if target in verbs.hubs and not {node, target} & verbs.partner_hubs:
        return None

    def counts(item: Mapping[str, Any]) -> bool:
        if node not in item["heard_on"]:
            return False
        if target not in verbs.hubs:
            return item["source"] != target
        # A partner hub is in no hub but the one at the other end of this link, so all it didn't hear itself came from there.
        return node in item["hubs"] or (node not in verbs.partner_hubs and target not in item["hubs"])

    return Traffic(f"{verbs.name(node)} other than from {verbs.name(target)}", frozenset({node}), counts)


def _own_receiver(item: Mapping[str, Any], node: str, verbs: Verbs) -> bool:
    """Whether a transmission was made on the repeater or bridge ``node``, as it heard it or, when that is missing, a hub did."""
    return (node in verbs.repeaters or node in verbs.bridges) and (item["source"] == node or (item["node"] == node and item["kind"] == "local"))


def in_words(seconds: float) -> str:
    """"2 minutes", or "15 seconds" for less than one."""
    amount, unit = (seconds, "second") if seconds < 60 else (seconds / 60, "minute")
    return f"{amount:g} {unit}{'' if amount == 1 else 's'}"


class EndWait:
    """The rules above, for any run; what it decides is the run's next phase."""

    def __init__(self, ear: Ear, verbs: Verbs, *, pause: float, local_after: float, limit: float):
        self.ear = ear
        self.verbs = verbs
        self.pause = pause
        self.local_after = local_after
        self.limit = limit

    def listens(self, runs: Iterable[Run], now: float) -> bool:
        """Whether an end is waiting, or so near that silence from now on counts for it."""
        return any(run.made and run.phase in BEFORE_END and run.ends - self.pause - EARLY <= now for run in runs)

    def is_near(self, run: Run, now: float, ahead: float) -> bool:
        """Whether the end may go ahead within ``ahead`` seconds, going by what was heard so far."""
        waited = now - run.ends
        if waited < -ahead:
            return False
        if waited + ahead >= self.limit:
            return True
        own = local(run, self.verbs) if run.phase == LOCAL_WAIT or waited + ahead >= self.local_after else None
        counted = [own] if run.phase == LOCAL_WAIT and own is not None else filter(None, [on_hub(run, self.verbs), own])
        return any(self.ear.silence(traffic, now) >= self.pause - ahead for traffic in counted)

    def judge(self, run: Run, now: float, coming: str) -> tuple[str, str]:
        """The phase a run whose end time has passed is in now, and why.

        ``coming`` says what else is about to start on its nodes, "" for nothing.
        """
        waited, locally = now - run.ends, run.phase == LOCAL_WAIT
        own = local(run, self.verbs) if locally or waited >= self.local_after else None
        traffic = own if own is not None and locally else on_hub(run, self.verbs)
        quiet = f"no key-ups on {traffic.where}"
        if self.ear.silence(traffic, now) >= self.pause:
            return LEAVING, f"{quiet} for {in_words(self.pause)}"
        if coming:
            return LEAVING, f"forced: {coming}"
        if waited >= self.limit:
            return LEAVING, f"forced: no pause came within {in_words(self.limit)}"
        if own is not None and not locally:
            return LOCAL_WAIT, (f"no pause came within {in_words(self.local_after)}, so now waiting for "
                                f"{in_words(self.pause)} with no key-ups on {own.where}")
        return (LOCAL_WAIT if locally else WAITING), f"waiting for {in_words(self.pause)} with {quiet}"
