"""Scheduled links through bad luck at random (fork feature, #148).

Each round is one scheduled link on the demo network. Links drop for a moment, nodes refuse commands, take them without
doing anything, lose their reply or fall silent, the dashboard stops anywhere and comes back, and a person moves the
node. Then all that ends, and the round checks the rule: the link the run made is gone, what it dropped is back, and
what a person did last stands.

``OutageRound`` has no refusals and nobody meddles, only nodes that can't be read, for a moment, for most of the time
there is to start, or (a hub that has nothing to do with it) all evening. Then every start has to happen as well, also of
a second scheduled link right after the first, no two hubs stay bridged, and the node ends up where it began.

``EndNowRound`` has someone end it by hand on top of that (#360), once or twice, at any moment.

``ChangeEndRound`` has someone change its end (#366), up to three times, sooner or later, at any moment.

``UnlinkRound`` has someone remove its link by hand and want only that (#362): it stays gone and nothing is put back.

``BridgeRound`` is a bridge's scheduled link (#320), with the bridge watcher running beside it and outside links that
come and go on the hub it is in and on its target. ``KeptBridgeRound`` has the box to keep it in (#321): whatever its
target links out to, the watcher never takes the bridge out of it while the run is on, and with nothing else going wrong
it is there for the whole window. ``HubKeepsRound`` has a hub's scheduled link beside it that keeps the bridge in (#319),
whenever it comes there.

The rounds run on a clock of their own that jumps to whatever is next, so the real waits (12 s for a link to come up)
take no time, and each round is the same every time. To look for more: ``CHANCE_ROUNDS=1000``, from ``CHANCE_FROM=0``.
"""

import asyncio
import contextlib
import contextvars
import logging
import os
import random
import selectors
import sqlite3
import unittest
from unittest import mock

from test_bridge_watch import BRIDGE, NET, bridge
from test_scheduled_links import CANYON, EVENT_1, EVENT_2, HUB, OTHER, OUTSIDE, PARTNER_HUB, STATEWIDE, RunnerCase, at

from asl_rm import demo_network
from asl_rm.ami import AmiError, AmiNotSent
from asl_rm.verbs import CONFIRM_POLL, CONFIRM_SECONDS, LEFT_SECONDS, VerbBusy, VerbError

ROUNDS, FROM = int(os.environ.get("CHANCE_ROUNDS", 30)), int(os.environ.get("CHANCE_FROM", 0))
BY_HAND = contextvars.ContextVar("by_hand", default=False)
# Who is linked where, and where a person may put it meanwhile. With control = hub a repeater only goes into hubs.
ROUTES = {
    "hub": [(CANYON, EVENT_1, (HUB, EVENT_2)), (EVENT_1, OUTSIDE, (OTHER, STATEWIDE)), (PARTNER_HUB, HUB, (EVENT_2, OTHER))],
    "direct": [(CANYON, EVENT_1, (HUB, EVENT_2, OTHER)), (CANYON, STATEWIDE, (HUB, EVENT_2, OTHER))],
}


class JumpingLoop(asyncio.SelectorEventLoop):
    """An event loop whose clock jumps to the next thing to do instead of waiting for it."""

    def __init__(self):
        super().__init__(selectors.SelectSelector())
        self.jumped = 0.0
        select = self._selector.select

        def jump(timeout=None):
            found = select(0)
            if not found and timeout:
                self.jumped += timeout
            return found

        self._selector.select = jump

    def time(self):
        return self.jumped


class Round(RunnerCase):
    """One scheduled link, with the luck of ``seed``."""

    def __init__(self, seed, control):
        super().__init__()
        self.seed, self.control, self.luck = seed, control, random.Random(f"{control} {seed}")
        self.down, self.silent = set(), set()  # links being redialed, and nodes that don't answer
        self.faults = True
        self.story = []
        self.hand, self.taken_off = None, False
        self._began = None
        self._closes = []

    def addCleanup(self, function, /, *args, **kwargs):
        self._closes.append((function, args, kwargs))  # unittest doesn't run this one, so ``close`` does it

    def close(self):
        for function, args, kwargs in reversed(self._closes):
            function(*args, **kwargs)

    # The time is the loop's.
    @property
    def now(self):
        return self._began + asyncio.get_running_loop().time()

    @now.setter
    def now(self, when):
        if self._began is None:
            self._began = when - asyncio.get_running_loop().time()

    def tell(self, what):
        self.story.append(f"{self.now - at('19:45'):6.1f} {what}")

    def start_service(self):
        super().start_service()
        self.up_since = self.now
        verbs = self.engine.verbs
        verbs.clock = asyncio.get_running_loop().time
        verbs.confirm_poll, verbs.confirm_seconds, verbs.left_seconds = CONFIRM_POLL, CONFIRM_SECONDS, LEFT_SECONDS
        poll, send = self.engine._poll_node, self.engine._run_command

        async def seen(node):
            await asyncio.sleep(0.05)
            if node in self.silent:
                return {"node": node, "online": False, "conns": []}
            snapshot = await poll(node)
            conns = []
            for conn in snapshot["conns"]:
                if frozenset({node, conn["node"]}) in self.down:
                    if conn["direction"] != "OUT":
                        continue  # only the end that dialed it shows that it is being redialed
                    conn["state"] = "CONNECTING"
                conns.append(conn)
            if self.faults and self.luck.random() < 0.02:
                conns = []
                self.tell(f"{node} says it has no links")
            return {**snapshot, "conns": conns}

        async def sent(command, local):
            await asyncio.sleep(0.05)
            if local in self.silent:
                raise AmiError("Asterisk manager is not answering")
            if " ilink " not in command:
                return await send(command, local)
            far = command.split()[-1]
            pair = frozenset({local, far})
            if pair in self.down and " ilink 11 " in command:
                if self.linked(local).get(far, ("",))[0] != "OUT":
                    return "OK"  # this end has no such link just now
                self.down.discard(pair)
            luck = self.luck.random() if self.faults else 1.0
            self.tell(f"{command.removeprefix('rpt cmd ')} {'' if luck >= 0.3 else round(luck, 2)}")
            if luck < 0.06:
                return "Error: refused"
            if luck < 0.12:
                return "OK"  # and does nothing
            if luck < 0.15:
                raise AmiError("Asterisk did not answer")
            if luck < 0.18:
                self.stop.set()
                await asyncio.sleep(3600)
            reply = await send(command, local)
            if luck < 0.21:
                raise AmiError("Asterisk did not answer")
            if luck < 0.24:
                self.stop.set()
                await asyncio.sleep(3600)
            return reply

        self.engine._poll_node, self.engine._run_command = seen, sent

    def dialed(self):
        """What the node dialed or, as it sits in one hub, is in."""
        return {far for far, (direction, *_) in self.linked(self.node).items() if far not in self.engine.verbs.repeaters
                and (direction == "OUT" or (self.node != EVENT_1 and far in self.engine.verbs.hubs))}

    def put(self, place):
        """Link the node to ``place`` only, or to nothing, as a person would."""
        for far in self.dialed():
            self.drop(self.node, far)
            self.down.discard(frozenset({self.node, far}))
        if place:
            from_hub = self.node == CANYON and self.control == "hub"
            self.dial(*((place, self.node) if from_hub else (self.node, place)))
        self.hand = place
        self.taken_off = self.taken_off or not place
        self.tell(f"by hand: {place or 'off every link'}")

    async def by_hand(self, places):
        """A person moves the node, when no other change to it is going on."""
        place = self.luck.choice(places)
        while True:
            try:
                with self.engine.verbs.hold({self.node, *({place} & set(self.engine.verbs.roles))}):
                    self.put(place)
                    return
            except VerbBusy:
                await asyncio.sleep(2)

    async def play(self):
        """Run the round, and return what is wrong at the end, "" for nothing."""
        self.node, self.target, places = self.luck.choice(ROUTES[self.control])
        self.links.connect_seconds = 1.0
        for link in list(self.links.links):
            if link.window is None and link.caller == CANYON and self.control == "hub":
                self.drop(CANYON, HUB)
                self.dial(HUB, CANYON)
        before, self.stop = self.dialed(), asyncio.Event()
        others = set(self.linked(self.node)) - before
        self.schedule(self.node, self.target, "19:45", "19:48")
        await asyncio.sleep(at("19:44:55") - self.now)
        touched = linked = False
        hands, ticks = set(), set()
        quiet_from = at("19:48") + self.luck.choice([-60, 10, 60, 240])
        meddles = self.luck.random() < 0.5
        while self.now < quiet_from + 180:
            self.faults = self.now < quiet_from
            if not self.faults:
                self.down.clear()
                self.silent.clear()
            elif self.luck.random() < 0.15 and self.linked(self.node):
                self.down ^= {frozenset({self.node, self.luck.choice(sorted(self.linked(self.node)))})}
            elif self.luck.random() < 0.1:
                self.silent ^= {self.luck.choice([self.node, self.target, HUB])} & set(self.engine.verbs.roles)
            if self.faults and meddles and self.luck.random() < 0.08:
                touched = True
                hands.add(asyncio.create_task(self.by_hand([*places, self.target, ""])))
            self.hear_silence()
            ticks.add(asyncio.create_task(self.engine.link_runner.tick(self.now)))
            linked = linked or self.target in self.linked(self.node)
            if not touched and max(quiet_from, self.up_since) + 40 < self.now < at("19:48") and self.target in (on := self.dialed()) and len(on) > 1:
                return f"it is on the target and still on {on - {self.target}}"
            try:
                await asyncio.wait_for(self.stop.wait(), 10)
            except TimeoutError:
                continue
            for task in ticks:
                task.cancel()
            await asyncio.gather(*ticks, return_exceptions=True)
            self.tell("stopped")
            ticks.clear()
            self.stop.clear()
            await self.engine.close()
            if meddles and self.luck.random() < 0.3:
                touched = True
                self.put(self.luck.choice([*places, self.target, ""]))
            await asyncio.sleep(self.luck.choice([1, 15, 100]))
            self.start_service()
        await asyncio.gather(*ticks, *hands)
        return self.wrong(before, others, touched, linked)

    def wrong(self, before, others, touched, linked):
        after = self.dialed()
        if self.store.under_way():
            return f"the run never ended: {self.store.under_way()[0]}"
        if not others <= set(self.linked(self.node)):
            return "a link someone else dialed was dropped"
        if not touched:
            if after != before:
                return f"it was on {before} and is on {after}"
            return "" if linked or self.flags() else "it was never linked, and nobody was told"
        if self.hand and self.hand != self.target:
            return "" if after == {self.hand} else f"someone put it on {self.hand}, and it is on {after}"
        if not self.hand:
            return f"someone took it off, and it is on {after}" if self.target in after or len(after) > 1 else ""
        # Put on the target by hand while the run may have had it there too, so it isn't clear whose link it is. But the
        # node is in one place, and someone is told when it is in none.
        told = not before or self.taken_off or self.flags()
        return "" if len(after) == 1 or not after and told else f"it is on {after}"


class EndNowRound(Round):
    """The same, and someone ends it by hand, whatever it is doing just then."""

    def __init__(self, seed, control):
        super().__init__(seed, f"{control} end now")
        self.control, self.ended = control, False

    async def play(self):
        presses = asyncio.create_task(self.presses())
        try:
            return await super().play()
        finally:
            presses.cancel()

    async def presses(self):
        for moment in sorted(self.luck.uniform(at("19:45"), at("19:49")) for _ in range(self.luck.choice([1, 1, 2]))):
            await asyncio.sleep(max(0.0, moment - self.now))
            # A stop closes the store under a request that is still going on.
            with contextlib.suppress(VerbError, sqlite3.ProgrammingError):
                for run in self.store.under_way():
                    await self.engine.link_runner.end_now(run.id)
                    self.ended = True
                    self.tell("ended by hand")

    def wrong(self, before, others, touched, linked):
        return super().wrong(before, others, touched, linked or self.ended)


class ChangeEndRound(Round):
    """The same, and someone changes when it ends, whatever it is doing just then."""

    def __init__(self, seed, control):
        super().__init__(seed, f"{control} change end")
        self.control = control

    async def play(self):
        changes = asyncio.create_task(self.changes())
        try:
            return await super().play()
        finally:
            changes.cancel()

    async def changes(self):
        for moment in sorted(self.luck.uniform(at("19:45"), at("19:49")) for _ in range(self.luck.choice([1, 2, 3]))):
            await asyncio.sleep(max(0.0, moment - self.now))
            runner, clock = self.engine.link_runner, self.luck.choice(["19:46", "19:47", "19:48", "19:49"])
            # A stop closes the store under a request that is still going on.
            with contextlib.suppress(VerbError, sqlite3.ProgrammingError):
                async with runner.reserved(self.store.under_way()) as runs:
                    if runs:
                        runner.change_end(runs, runner.new_end(runs, clock=clock))
                        self.tell(f"to end at {clock}")


class UnlinkRound(Round):
    """The same, and someone removes the link it made, once or twice, and wants only that."""

    def __init__(self, seed, control):
        super().__init__(seed, f"{control} unlink")
        self.control = control
        self.unlinked = False
        self.cut_short = False  # by a stop or a lost answer, so it isn't known whether it was done

    async def play(self):
        removals = asyncio.create_task(self.removals())
        try:
            return await super().play()
        finally:
            removals.cancel()

    async def plan(self):
        verbs = self.engine.verbs
        hub, far = (self.node, self.target) if self.target not in verbs.hubs else (self.target, self.node)
        change = await (verbs.disconnect(self.node) if self.node == CANYON else verbs.remove(hub, far))
        if self.engine.link_runner.made_link_of(change) is None:
            raise VerbError("another question")
        return change

    async def removals(self):
        for moment in sorted(self.luck.uniform(at("19:45"), at("19:49")) for _ in range(self.luck.choice([1, 1, 2]))):
            await asyncio.sleep(max(0.0, moment - self.now))
            engine, self.cut_short = self.engine, True  # until it is done
            try:
                outcome = await engine.link_runner.unlink(self.plan, "ada")
            except VerbError:
                self.cut_short = False
                continue
            except sqlite3.ProgrammingError:  # a stop closed the store under it
                return
            if engine is not self.engine:
                return
            over = not self.store.under_way()
            if outcome.unsure and not over:
                return  # no node could tell either
            self.cut_short = False
            if over:
                # A drop that was taken and did nothing leaves an ordinary link when nobody could see that it did.
                unseen = self.target in self.linked(self.node) and {self.node, self.target} & self.silent
                self.hand, self.taken_off, self.unlinked = self.target if unseen else "", True, True
                self.tell("only unlinked by hand")

    def wrong(self, before, others, touched, linked):
        if self.cut_short:
            after = self.dialed()
            if self.store.under_way() or len(after) > 1 or (self.target in after and self.hand != self.target):
                return f"it was cut short, and is on {after}, with {self.store.under_way()}"
            return ""
        return super().wrong(before, others, touched or self.unlinked, linked)


class OutageRound(Round):
    """One or two scheduled links of a node in a row, with nodes that can't be read."""

    NODES = {CANYON: ((EVENT_1, EVENT_2), (HUB, "")), PARTNER_HUB: ((EVENT_1, EVENT_2), (HUB, "")), EVENT_1: ((OUTSIDE, OTHER), ("1983",))}

    def start_service(self):
        super().start_service()
        self.faults = False
        poll, send = self.engine._poll_node, self.engine._run_command

        def out(node):
            return any(node in nodes and begins <= self.now < ends for nodes, begins, ends in self.outages)

        async def seen(node):
            self.reads += 1
            if out(node) or self.reads in self.missed:
                await asyncio.sleep(0.05)
                return {"node": node, "online": False, "conns": []}
            return await poll(node)

        async def sent(command, local):
            if out(local):
                await asyncio.sleep(0.05)
                raise self.luck.choice([AmiNotSent, AmiError])("Asterisk manager is not answering")
            if self.now < self.deaf_until and self.now > at("19:48") and " ilink 13 " in command and {
                    local, command.split()[-1]} == {self.node, self.home}:
                return "OK"  # and it isn't even dialed
            return await send(command, local)

        self.engine._poll_node, self.engine._run_command = seen, sent

    def __init__(self, seed, control):
        super().__init__(seed, f"{control} outage")
        self.control = control
        self.outages, self.missed, self.reads = [], set(), 0
        self.home, self.deaf_until = "", 0.0

    def be_out(self, nodes, begins, seconds):
        self.outages.append((frozenset(nodes), begins, begins + seconds))
        self.story.append(f"{begins - at('19:45'):6.1f} out for {seconds:.0f} s: {', '.join(sorted(nodes))}")

    async def play(self):
        luck, hubs = self.luck, [HUB, EVENT_1, EVENT_2, PARTNER_HUB]
        self.node = luck.choice(sorted(self.NODES))
        targets, homes = self.NODES[self.node]
        self.links.connect_seconds = luck.choice([1.0, 5.0])
        self.home = home = luck.choice(homes)
        self.drop(CANYON, HUB)
        if home and self.node != EVENT_1:
            self.dial(*(HUB, self.node) if luck.random() < 0.6 else (self.node, HUB))
        before = self.dialed()
        windows = [(targets[0], "19:45", "19:50")] + ([(targets[1], "19:50", "19:55")] if luck.random() < 0.5 else [])
        self.target = targets[0]
        for number, (target, start, end) in enumerate(windows):
            self.schedule(self.node, target, start, end, name=f"Net {number + 1}")
        # What has to answer for a start to be made at all. In hub mode a repeater's own login isn't needed.
        for target, start, _end in windows:
            kind = luck.choice(["none", "one read", "all", "one node", "home"])
            begins = at(start) + luck.choice([-20, -5, 0, luck.uniform(0, 12), luck.uniform(0, 12)])
            if kind == "all":
                self.be_out([*self.engine.verbs.roles], begins, luck.choice([1, 15, 40]))
            elif kind == "one node":
                self.be_out([luck.choice([self.node, target] if target in hubs else [self.node])], begins, luck.choice([1, 15, 40]))
            elif kind == "home" and home in hubs:
                # The hub it is in restarts: silent, and its link is down for as long.
                self.be_out([home], begins, seconds := luck.choice([15, 60, 150]))
                self.asleep = frozenset({self.node, home}), begins, begins + seconds + luck.choice([0, 20])
            elif kind == "one read":
                self.missed |= {luck.randrange(1, 400)}
        others = [hub for hub in hubs if hub not in {self.node, home, *targets}]
        if others and luck.random() < 0.4:
            self.be_out([luck.choice(others)], at("19:40"), 7200)
        if home and luck.random() < 0.3:
            # The way back doesn't work yet when it is first tried, so a second start finds an end that isn't over.
            self.deaf_until = at(luck.choice(["19:52", "19:54"]))
            self.story.append(f"can't be linked back before {self.deaf_until - at('19:45'):.0f}")
        if self.node == CANYON and self.control == "hub" and luck.random() < 0.2:
            self.be_out([CANYON], at("19:44"), luck.choice([60, 7200]))
        await asyncio.sleep(at("19:44:55") - self.now)
        reached, ticks, bridged = set(), set(), 0
        while self.now < at("20:04"):
            if sleeps := getattr(self, "asleep", None):
                pair, begins, ends = sleeps
                (self.down.add if begins <= self.now < ends else self.down.discard)(pair)
            self.hear_silence()
            ticks.add(asyncio.create_task(self.engine.link_runner.tick(self.now)))
            on = self.dialed()
            reached |= on
            bridged = bridged + 1 if len(on) > 1 and not any(node in nodes for nodes, *_ in self.outages for node in on
                                                             if self.silent_now(node)) else 0
            if bridged > 15:
                return f"it has been on {on} for {bridged * 10} s"
            await asyncio.sleep(10)
        await asyncio.gather(*ticks)
        if missed := [target for target, *_ in windows if target not in reached]:
            return f"it was never on {missed}: {list(self.flags().values())}"
        if self.store.under_way():
            return f"a run never ended: {self.store.under_way()[0]}"
        return "" if self.dialed() == before else f"it was on {before} and is on {self.dialed()}"

    def silent_now(self, node):
        return any(node in nodes and begins <= self.now < ends for nodes, begins, ends in self.outages)


class HandOverRound(OutageRound):
    """Two or three nets in a row on one node, with hubs that are away over the end of one or more, and perhaps a person
    who moves the node between the nets. It ends up where it began or where it was put, on that alone."""

    async def play(self):
        luck, hubs = self.luck, [HUB, EVENT_1, EVENT_2, PARTNER_HUB]
        self.node = luck.choice([CANYON, CANYON, PARTNER_HUB, EVENT_1])
        targets, places = {
            CANYON: ([EVENT_1, EVENT_2, EVENT_1], [PARTNER_HUB, HUB, EVENT_2]),
            PARTNER_HUB: ([EVENT_1, EVENT_2, EVENT_1], [HUB, OTHER, EVENT_2]),
            EVENT_1: ([OUTSIDE, OTHER, STATEWIDE], ["1234", "1983"]),
        }[self.node]
        self.home = home = "1983" if self.node == EVENT_1 else HUB
        if self.node != EVENT_1:
            self.drop(CANYON, HUB)
            self.dial(*(HUB, self.node) if luck.random() < 0.6 else (self.node, HUB))
        expected = self.dialed()
        windows = [("19:45", "19:50"), ("19:54", "19:58"), ("20:02", "20:06")][:luck.choice([2, 2, 3])]
        for number, (target, (start, end)) in enumerate(zip(targets, windows), 1):
            self.schedule(self.node, target, start, end, name=f"Net {number}")
        self.target, asleep, spoiled = targets[0], [], set()
        over = at(windows[-1][1])
        for _ in range(luck.choice([1, 1, 2])):
            # A hub goes away during a net, and with it its link to the node, and comes back who knows when.
            hub = luck.choice([hub for hub in sorted({home, *targets}) if hub in hubs] or [HUB])
            begins = luck.uniform(at("19:46"), over - 30)
            seconds = luck.choice([60, 200, over + 120 - begins, luck.uniform(60, 1000)])
            self.be_out([hub], begins, seconds)
            asleep.append((frozenset({self.node, hub}), begins, begins + seconds + luck.choice([0, 20])))
            # With the hubs making the links, one to a hub that is away can't be made at all.
            spoiled |= {number for number, (target, (start, end)) in enumerate(zip(targets, windows))
                        if target == hub and begins < at(start) + 120 and begins + seconds > at(start)}
        moved_at = luck.uniform(at("19:50:20"), at("19:53:30")) if luck.random() < 0.5 else None
        hand, blind = None, False
        await asyncio.sleep(at("19:44:55") - self.now)
        reached, ticks, put = {}, set(), set()
        while self.now < over + 1500:
            self.down -= {pair for pair, *_ in asleep}
            self.down |= {pair for pair, begins, ends in asleep if begins <= self.now < ends}
            self.hear_silence()
            ticks.add(asyncio.create_task(self.engine.link_runner.tick(self.now)))
            for number, (start, end) in enumerate(windows):
                if at(start) < self.now < at(end):
                    reached.setdefault(number, set()).update(self.dialed())
            if moved_at is not None and self.now >= moved_at:
                moved_at = None
                place = luck.choice([place for place in places if not self.silent_now(place)])
                verbs = self.engine.verbs

                async def by_hand(place=place):
                    nonlocal hand, blind
                    for _ in range(20):
                        try:
                            move = verbs.link if self.node == EVENT_1 else verbs.move
                            # What a Link to can't see or drop, as that hub is away, is still there when it comes back.
                            blind = place != home and self.silent_now(home) and home in self.dialed()
                            if (outcome := await verbs.carry_out(lambda: move(self.node, place), "ada", wait=30)).connected:
                                hand = place
                                blind = blind or not outcome.ok
                                self.tell(f"by hand: {place}{' blindly' if blind else ''}")
                                return
                        except VerbError as exc:
                            if "already linked" in str(exc):
                                hand = hand or ""  # it was there, and nobody did anything
                                return
                        await asyncio.sleep(1)

                put.add(asyncio.create_task(by_hand()))
            await asyncio.sleep(10)
        await asyncio.gather(*ticks, *put)
        if missed := [number + 1 for number in range(len(windows))
                      if number not in spoiled and targets[number] not in reached.get(number, ())]:
            return f"net {missed} never happened: {list(self.flags().values())}"
        if self.store.runs():
            return f"a run never ended: {self.store.runs()[0]}"
        expected = {hand} if hand else expected
        # After a Link to that couldn't see where the node was, either may be meant, but it has to be somewhere.
        return "" if self.dialed() == expected or blind and self.dialed() and self.dialed() <= {hand, home} else f"it should be on {expected} and is on {self.dialed()}"


class BridgeRound(Round):
    """A bridge's scheduled link into a hub, while its hubs link out now and then (ADR 0007)."""

    keep_in, bad_luck = False, True

    def site_nodes(self):
        return [*super().site_nodes(), bridge()]

    async def play(self):
        luck = self.luck
        self.node, self.target = BRIDGE, EVENT_2
        self.links.connect_seconds = 1.0
        home, permanent = luck.choice([HUB, HUB, HUB, ""]), luck.random() < 0.8
        if home:
            mode = luck.choice(["Transceive", "Monitor"])
            self.dial(*(BRIDGE, HUB) if luck.random() < 0.7 else (HUB, BRIDGE), mode=mode, permanent=permanent)
        self.stop, expected = asyncio.Event(), {home} - {""}
        self.schedule(BRIDGE, EVENT_2, "19:45", "19:52", keep_in=self.keep_in)
        outside = {HUB: STATEWIDE, EVENT_2: NET}
        self.another(outside)
        ticks, moved = set(), False
        quiet_from = at("19:52") + luck.choice([-200, -60, 10, 60, 240])
        meddles, rounds = luck.random() < 0.3, 0
        await asyncio.sleep(at("19:44") - self.now)
        while self.now < max(quiet_from, at("19:52")) + 240:
            early, rounds = self.now < quiet_from, rounds + 1
            self.faults = early and self.bad_luck
            if wrong := self.wrong_now(moved):
                return wrong
            if not early:
                self.down.clear()
                self.silent.clear()
                for hub, far in outside.items():
                    self.drop(hub, far)
            elif luck.random() < 0.03:
                hub = luck.choice(list(outside))
                up = outside[hub] in self.linked(hub)
                self.drop(hub, outside[hub]) if up else self.dial(hub, outside[hub])
                self.tell(f"{hub} {'leaves' if up else 'dials'} {outside[hub]}")
            elif self.bad_luck and luck.random() < 0.01:
                self.silent ^= {luck.choice([BRIDGE, EVENT_2, HUB])}
            elif meddles and luck.random() < 0.005:
                with contextlib.suppress(VerbBusy), self.engine.verbs.hold({BRIDGE, PARTNER_HUB}):
                    self.put(PARTNER_HUB)
                    moved = True
            ticks.add(asyncio.create_task(self.engine.bridge_watch.tick(self.now)))
            if rounds % 5 == 0:
                self.hear_silence()
                ticks.add(asyncio.create_task(self.engine.link_runner.tick(self.now)))
            try:
                async with asyncio.timeout(2):
                    await self.stop.wait()
            except TimeoutError:
                continue
            for task in ticks:
                task.cancel()
            await asyncio.gather(*ticks, return_exceptions=True)
            self.tell("stopped")
            ticks.clear()
            self.stop.clear()
            await self.engine.close()
            self.start_service()
        await asyncio.gather(*ticks)
        on = self.dialed()
        if self.store.under_way():
            return f"the run never ended: {self.store.under_way()[0]}"
        if self.store.bridge_drops():
            return f"a drop is left: {self.store.bridge_drops()}"
        if not on and not permanent and self.flags():
            return ""  # a link that isn't permanent is dialed home once, and someone is told when that comes to nothing
        return "" if on == ({PARTNER_HUB} if moved else expected) else f"it should be on {expected} and is on {on}"

    def another(self, outside):
        """A scheduled link beside it, if any. ``outside`` is what each hub links out to now and then, for it to change."""

    def wrong_now(self, moved):
        """What is wrong in the middle of the round, "" for nothing."""
        return ""


class HubKeepsRound(BridgeRound):
    """The same with a scheduled link to an outside node beside it, on the hub it visits or on its home, that keeps the
    bridge in (#319), from before it starts, at the same time or later. Unless something doesn't answer, the bridge is
    never out for that link, whether it was there first or came later."""

    FAR = "1957"  # nothing on the demo network is linked to it

    def __init__(self, seed, control):
        super().__init__(seed, f"{control} hub keeps")
        self.control, self.bad_luck = control, seed % 2 == 0

    def another(self, outside):
        hub = self.luck.choice([HUB, EVENT_2])
        del outside[hub]  # its end would put that back, and it is made and dropped by hand
        start, end = self.luck.choice(["19:44", "19:45", "19:46", "19:48"]), self.luck.choice(["19:50", "19:52", "19:54"])
        self.schedule(hub, self.FAR, start, end, name=self.luck.choice(["A Net", "Z Net"]), keep_in=True)
        self.tell(f"{hub} to {self.FAR}, {start} to {end}")

    def wrong_now(self, moved):
        out = [drop for drop in self.store.bridge_drops() if drop.remote == self.FAR]
        return f"it is out for the link it is kept in for: {out[0]}" if out and not moved and not self.bad_luck else ""


class KeptBridgeRound(BridgeRound):
    """The same with the box to keep the bridge in, for half of the rounds with nothing going wrong."""

    keep_in = True

    def __init__(self, seed, control):
        super().__init__(seed, f"{control} kept")
        self.control, self.bad_luck, self.taken_out = control, seed % 2 == 0, ""

    def start_service(self):
        super().start_service()
        send = self.engine._run_command

        async def sent(command, local):
            # Only the watcher drops it from there while the run is on: the runner's own drop comes after that, or takes
            # back a link that didn't come up.
            phases = ("linked", "waiting", *(() if self.bad_luck else ("starting",)))
            on = [run for run in self.store.runs() if run.phase in phases]
            if command == f"rpt cmd {BRIDGE} ilink 11 {EVENT_2}" and on:
                self.taken_out = f"it was taken out of its target while {on[0].phase}"
            return await send(command, local)

        self.engine._run_command = sent

    def wrong_now(self, moved):
        if not self.bad_luck and not moved and at("19:45:30") < self.now < at("19:52") and EVENT_2 not in self.linked(BRIDGE):
            return "it isn't on its target"
        return "" if moved else self.taken_out


class ChanceTests(unittest.TestCase):
    def rounds(self, control, kind=Round):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        for name, value in (("TRAFFIC", []), ("TRAFFIC_CYCLE", 1e9)):
            patch = mock.patch.object(demo_network, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        for seed in range(FROM, FROM + ROUNDS):
            one = kind(seed, control)
            with self.subTest(seed=seed), asyncio.Runner(loop_factory=JumpingLoop) as runner:
                async def play():
                    await one.asyncSetUp()
                    try:
                        return await one.play()
                    finally:
                        await one.asyncTearDown()

                try:
                    wrong = runner.run(play())
                finally:
                    one.close()
                self.assertEqual(wrong, "", "\n".join([f"{control} {seed}: {one.node} to {one.target}", *one.story]))

    def test_with_links_made_from_the_hubs(self):
        self.rounds("hub")

    def test_with_repeaters_that_dial_for_themselves(self):
        self.rounds("direct")

    def test_one_that_someone_ends_by_hand(self):
        for control in ("hub", "direct"):
            self.rounds(control, EndNowRound)

    def test_one_whose_end_someone_changes(self):
        for control in ("hub", "direct"):
            self.rounds(control, ChangeEndRound)

    def test_one_whose_link_someone_removes(self):
        for control in ("hub", "direct"):
            self.rounds(control, UnlinkRound)

    def test_a_bridge_whose_hubs_link_out_now_and_then(self):
        self.rounds("hub", BridgeRound)

    def test_one_that_is_kept_in_for_its_window(self):
        self.rounds("hub", KeptBridgeRound)

    def test_one_that_a_hubs_link_keeps_in_as_it_comes_and_goes(self):
        self.rounds("hub", HubKeepsRound)

    def test_every_start_happens_through_an_outage(self):
        for control in ("hub", "direct"):
            self.rounds(control, OutageRound)

    def test_one_net_after_another_with_hubs_away_and_moves_by_hand(self):
        for control in ("hub", "direct"):
            self.rounds(control, HandOverRound)


if __name__ == "__main__":
    unittest.main()
