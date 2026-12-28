"""Two bridges on one site (#325): each leaves, returns, moves and is kept in by itself.

Through the verb routes, the scheduled link runner and the bridge watcher, on the demo engine and the test's clock.
1988 (DMR Bridge) is linked permanently in transceive and 1980 (YSF Bridge) temporarily in monitor, so a command that
brings one back shows whose link it was. The tests go by the commands sent and the links there are. Event 1 is on its
guest's net, Event 2 and Valley Hub link out to nothing.
"""

import asyncio
import itertools
import unittest
from unittest import mock

from test_bridge_change import HubFreeMeanwhile
from test_bridge_kept import KeptCase
from test_bridge_schedule import ScheduleCase
from test_bridge_watch import BRIDGE as DMR, NET, bridge
from test_scheduled_links import EVENT_1, EVENT_2, HUB, PARTNER_HUB, STATEWIDE

from asl_rm import demo_network

YSF = "1980"
OTHER_ONE = {DMR: YSF, YSF: DMR}
# The ilink codes: a link as it was at first, and the permanent one in the same mode that a move makes.
AS_IT_WAS, MOVED = {DMR: 13, YSF: 2}, {DMR: 13, YSF: 12}
# Where the two are: both in Hub, or each in a hub of its own, apart or joined.
SAME, APART, JOINED = (HUB, HUB, False), (HUB, EVENT_2, False), (HUB, EVENT_2, True)


def leave(bridge, hub):
    return f"{bridge} ilink 11 {hub}"


def back(bridge, hub):
    return f"{bridge} ilink {AS_IT_WAS[bridge]} {hub}"


def into(bridge, hub):
    return f"{bridge} ilink {MOVED[bridge]} {hub}"


def named(bridge):
    """Its keyword in ``begin``, ``round`` and ``at``."""
    return "dmr" if bridge == DMR else "ysf"


class TwoCase(ScheduleCase, KeptCase):
    def setUp(self):
        super().setUp()
        # Only the demo network's own nodes carry out link commands and show their links.
        self.enterContext(mock.patch.object(demo_network, "NODES", demo_network.NODES | {YSF}))

    def site_nodes(self):
        return [*super().site_nodes(), bridge(YSF, "YSF Bridge")]

    async def begin(self, dmr=HUB, ysf=HUB, joined=False):
        """The network anew, with the bridges in these hubs; ``joined`` has Event 2 linked to Hub."""
        await self.again()
        self.auth.create_user("bo", "long-password", "admin")
        self.drop(DMR, HUB)
        self.dial(DMR, dmr)
        self.dial(YSF, ysf, mode="Monitor", permanent=False)
        if joined:
            self.dial(EVENT_2, HUB)
        self.home = {DMR: dmr, YSF: ysf}
        await self.watch("19:00")
        self.assertEqual((self.sent, self.where()), ([], self.home))

    def where(self):
        """The hub each bridge is in, "" for none."""
        return {bridge: " ".join(self.linked(bridge)) for bridge in (DMR, YSF)}

    async def round(self, clock, sent, **where):
        """One round of the watcher sends just this, and leaves the bridges in these hubs."""
        await self.watch(clock)
        self.assertEqual(self.sent, sent)
        self.are(**where)

    def are(self, dmr, ysf):
        self.assertEqual(self.where(), {DMR: dmr, YSF: ysf})

    def at(self, **places):
        """The hubs they began in, but for the bridges in ``places``."""
        return {named(one): places.get(named(one), home) for one, home in self.home.items()}

    async def moves(self, bridge, hub, user="ada"):
        """The bridge's own Link to, with a Yes to what it asks."""
        data = await self.answered("add", user, keep=False, node=hub, target=bridge, say_who_calls=True)
        self.assertTrue(data["ok"], data)

    async def takes_out(self, hub, target):
        """A hub's Link to with the box left alone."""
        self.assertTrue((await self.answered(node=hub, target=target, keep=False))["ok"])


class OutsideLinkTests(TwoCase):
    async def test_it_takes_out_the_bridges_it_reaches_and_each_comes_back_to_its_own_hub(self):
        for places, hub, reached in ((SAME, HUB, (DMR, YSF)), (SAME, EVENT_2, ()),
                                     (APART, HUB, (DMR,)), (APART, EVENT_2, (YSF,)), (APART, PARTNER_HUB, ()),
                                     (JOINED, HUB, (DMR, YSF)), (JOINED, EVENT_2, (DMR, YSF))):
            with self.subTest(places=places, hub=hub):
                await self.begin(*places)
                self.dial(hub, STATEWIDE)
                gone = self.at(**{named(one): "" for one in reached})
                await self.round("19:05", [leave(one, self.home[one]) for one in reached], **gone)
                await self.round("19:10", [], **gone)
                self.drop(hub, STATEWIDE)
                await self.round("19:20", [back(one, self.home[one]) for one in reached], **self.at())
                await self.round("19:25", [], **self.at())

    async def test_a_link_out_of_each_hub_holds_its_own_bridge(self):
        await self.begin(*APART)
        self.dial(HUB, STATEWIDE)
        self.dial(EVENT_2, NET)
        await self.round("19:05", [leave(DMR, HUB), leave(YSF, EVENT_2)], dmr="", ysf="")
        self.drop(EVENT_2, NET)
        await self.round("19:10", [back(YSF, EVENT_2)], dmr="", ysf=EVENT_2)
        self.drop(HUB, STATEWIDE)
        await self.round("19:15", [back(DMR, HUB)], dmr=HUB, ysf=EVENT_2)

    async def test_hubs_that_join_and_part_while_one_links_out(self):
        await self.begin(*APART)
        self.dial(EVENT_2, NET)
        await self.round("19:05", [leave(YSF, EVENT_2)], dmr=HUB, ysf="")
        self.dial(EVENT_2, HUB)
        await self.round("19:10", [leave(DMR, HUB)], dmr="", ysf="")
        self.drop(EVENT_2, HUB)
        await self.round("19:15", [back(DMR, HUB)], dmr=HUB, ysf="")
        self.drop(EVENT_2, NET)
        await self.round("19:20", [back(YSF, EVENT_2)], dmr=HUB, ysf=EVENT_2)

    async def test_a_bridge_that_refuses_its_command_doesnt_hold_up_the_other(self):
        for refuses in (DMR, YSF):
            with self.subTest(refuses):
                await self.begin(*SAME)
                other = OTHER_ONE[refuses]
                self.on_send = lambda command, local, node=refuses: "Error: try later" if local == node else None
                self.dial(HUB, STATEWIDE)
                await self.round("19:05", [leave(DMR, HUB), leave(YSF, HUB)], **self.at(**{named(other): ""}))
                self.on_send = None
                await self.round("19:06", [leave(refuses, HUB)], dmr="", ysf="")
                self.on_send = lambda command, local, node=refuses: "Error: try later" if local == node else None
                self.drop(HUB, STATEWIDE)
                await self.round("19:10", [back(DMR, HUB), back(YSF, HUB)], **self.at(**{named(refuses): ""}))
                self.on_send = None
                await self.round("19:11", [back(refuses, HUB)], **self.at())


class LinkToTests(TwoCase):
    """A hub's Link to an outside node, or one that joins two hubs, with its box ticked or left alone."""

    async def answers(self, keep, **body):
        """The verb, answered; returns the bridges its question named."""
        _confirm, box = await self.asked(**body)
        self.assertTrue((await self.answered(keep=keep, **body))["ok"])
        return [one for one, label in ((DMR, "DMR Bridge"), (YSF, "YSF Bridge")) if label in box]

    CASES = ((SAME, HUB, [DMR, YSF]), (APART, HUB, [DMR]), (APART, EVENT_2, [YSF]), (JOINED, HUB, [DMR, YSF]))

    async def test_yes_keeps_in_every_bridge_it_named_until_that_link_ends(self):
        for places, hub, named_ones in self.CASES:
            for undone in (False, True):
                with self.subTest(places=places, hub=hub, undone=undone):
                    await self.begin(*places)
                    self.assertEqual(await self.answers(True, node=hub, target=STATEWIDE), named_ones)
                    self.assertEqual(self.sent, [f"{hub} ilink 13 {STATEWIDE}"])
                    await self.round("19:05", [], **self.at())
                    if undone:
                        await self.verb("undo")
                        self.assertEqual(self.sent, [f"{hub} ilink 11 {STATEWIDE}"])
                    else:
                        self.drop(hub, STATEWIDE)
                    await self.round("19:10", [], **self.at())
                    await self.round("19:11", [], **self.at())
                    self.dial(hub, STATEWIDE)  # by hand, so nobody chose it for this one
                    await self.round("19:15", [leave(one, self.home[one]) for one in named_ones],
                                     **self.at(**{named(one): "" for one in named_ones}))

    async def test_no_takes_them_all_out_until_that_link_ends(self):
        for places, hub, named_ones in self.CASES:
            for undone in (False, True):
                with self.subTest(places=places, hub=hub, undone=undone):
                    await self.begin(*places)
                    self.assertEqual(await self.answers(False, node=hub, target=STATEWIDE), named_ones)
                    self.assertEqual(self.sent, [*(leave(one, self.home[one]) for one in named_ones),
                                                 f"{hub} ilink 13 {STATEWIDE}"])
                    await self.round("19:05", [], **self.at(**{named(one): "" for one in named_ones}))
                    if undone:
                        await self.verb("undo")
                        self.assertEqual(self.sent, [f"{hub} ilink 11 {STATEWIDE}"])
                    else:
                        self.drop(hub, STATEWIDE)
                    await self.round("19:10", [back(one, self.home[one]) for one in named_ones], **self.at())
                    await self.round("19:15", [], **self.at())

    async def test_a_link_that_replaces_the_join_reaches_the_other_hub_only_until_then(self):
        for keep in (True, False):
            with self.subTest(keep=keep):
                await self.begin(*APART)
                self.dial(HUB, EVENT_2)
                self.assertEqual(await self.answers(keep, node=HUB, target=STATEWIDE), [DMR])
                self.assertEqual(self.sent, [*([] if keep else [leave(DMR, HUB)]), leave(YSF, EVENT_2),
                                             f"{HUB} ilink 13 {STATEWIDE}", f"{HUB} ilink 11 {EVENT_2}"])
                await self.round("19:05", [back(YSF, EVENT_2)], dmr=HUB if keep else "", ysf=EVENT_2)
                await self.verb("undo")
                await self.watch("19:10")
                await self.round("19:15", [], **self.at())
                self.assertIn(EVENT_2, self.linked(HUB))

    async def test_joining_two_hubs_of_which_one_links_out(self):
        # Event 2 links out with its bridge kept in; Hub, with the other, then joins it.
        for keep in (True, False):
            with self.subTest(keep=keep):
                await self.begin(*APART)
                await self.kept(node=EVENT_2, target=NET)
                await self.round("19:05", [], **self.at())
                self.assertEqual(await self.answers(keep, verb="add", node=EVENT_2, target=HUB), [DMR])
                self.assertEqual(self.sent, [*([] if keep else [leave(DMR, HUB)]), f"{HUB} ilink 13 {EVENT_2}"])
                await self.round("19:10", [], dmr=HUB if keep else "", ysf=EVENT_2)
                await self.verb("undo")
                self.assertEqual(self.sent, [f"{HUB} ilink 11 {EVENT_2}"])
                await self.round("19:15", [] if keep else [back(DMR, HUB)], **self.at())
                await self.round("19:20", [], **self.at())  # the other's choice is still there

    async def test_a_link_that_replaces_the_one_they_were_kept_for_and_its_undo(self):
        await self.begin(*SAME)
        await self.kept()
        await self.round("19:05", [], **self.at())
        await self.takes_out(HUB, NET)
        await self.round("19:10", [], dmr="", ysf="")
        await self.verb("undo")
        await self.watch("19:15")
        await self.round("19:20", [], **self.at())
        self.assertEqual(set(self.linked(HUB)) & {STATEWIDE, NET}, {STATEWIDE})


class OneKeptTests(TwoCase):
    """Both leave for a link, and one is moved in while that is up: it is kept in, the other isn't."""

    CASES = [(places, one, OTHER_ONE[one]) for places in (SAME, JOINED) for one in (DMR, YSF)]

    async def one_in(self, places, one, user="ada"):
        await self.begin(*places)
        await self.takes_out(HUB, STATEWIDE)
        await self.round("19:05", [], dmr="", ysf="")
        await self.moves(one, self.home[one], user)
        self.assertEqual(self.sent, [into(one, self.home[one])])
        await self.round("19:10", [], **self.only(one))

    def only(self, one):
        return self.at(**{named(OTHER_ONE[one]): ""})

    async def test_the_other_comes_back_when_that_link_ends(self):
        for places, one, other in self.CASES:
            with self.subTest(places=places, one=one):
                await self.one_in(places, one)
                self.drop(HUB, STATEWIDE)
                await self.round("19:20", [back(other, self.home[other])], **self.at())
                await self.round("19:25", [], **self.at())

    async def test_another_link_takes_the_one_out_too_and_brings_back_only_that_one(self):
        for places, one, other in self.CASES:
            with self.subTest(places=places, one=one):
                await self.one_in(places, one)
                self.dial(HUB, NET)
                await self.round("19:20", [leave(one, self.home[one])], dmr="", ysf="")
                self.drop(HUB, NET)
                await self.round("19:30", [into(one, self.home[one])], **self.only(one))
                self.drop(HUB, STATEWIDE)
                await self.round("19:40", [back(other, self.home[other])], **self.at())

    async def test_undo_has_both_wait_again(self):
        for places, one, _other in self.CASES:
            with self.subTest(places=places, one=one):
                await self.one_in(places, one)
                await self.verb("undo")
                self.assertEqual(self.sent, [leave(one, self.home[one])])
                await self.round("19:20", [], dmr="", ysf="")
                self.drop(HUB, STATEWIDE)
                await self.round("19:30", [back(DMR, self.home[DMR]), back(YSF, self.home[YSF])], **self.at())

    async def test_undo_of_the_link_itself_brings_back_the_other(self):
        for places, one, other in self.CASES:
            with self.subTest(places=places, one=one):
                await self.one_in(places, one, "bo")  # so the link is still ada's last change
                await self.verb("undo")
                self.assertEqual(self.sent, [f"{HUB} ilink 11 {STATEWIDE}"])
                await self.round("19:20", [back(other, self.home[other])], **self.at())

    async def test_moved_in_from_a_hub_that_link_doesnt_reach(self):
        for one in (DMR, YSF):
            for undone in (False, True):
                with self.subTest(one=one, undone=undone):
                    other = OTHER_ONE[one]
                    await self.begin(**{named(one): EVENT_2, named(other): HUB})
                    await self.takes_out(HUB, STATEWIDE)
                    self.assertEqual(self.sent, [leave(other, HUB), f"{HUB} ilink 13 {STATEWIDE}"])
                    await self.round("19:05", [], **self.only(one))
                    await self.moves(one, HUB)
                    self.assertEqual(self.sent, [into(one, HUB), leave(one, EVENT_2)])
                    now = HUB
                    if undone:
                        await self.verb("undo")
                        self.assertEqual(self.sent, [back(one, EVENT_2), leave(one, HUB)])
                        now = EVENT_2
                    await self.round("19:10", [], **{named(one): now, named(other): ""})
                    self.drop(HUB, STATEWIDE)
                    await self.round("19:20", [back(other, HUB)], **{named(one): now, named(other): HUB})


class OneChangedTests(HubFreeMeanwhile, TwoCase):
    """One is moved or disconnected while the other is out for an outside link."""

    CASES = [(one, OTHER_ONE[one], how, undone)
             for one in (DMR, YSF) for how in ("moved", "disconnected") for undone in (False, True)]

    async def changes(self, one, how):
        """Carries it out; returns the hub the bridge is in then, "" for none."""
        if how == "moved":
            await self.moves(one, PARTNER_HUB)
            return PARTNER_HUB
        await self.verb("disconnect", node=one)
        return ""

    async def test_both_out_of_one_hub(self):
        for places in (SAME, JOINED):
            for one, other, how, undone in self.CASES:
                with self.subTest(places=places, one=one, how=how, undone=undone):
                    await self.begin(*places)
                    self.dial(HUB, STATEWIDE)
                    await self.watch("19:05")
                    now = await self.changes(one, how)
                    self.assertEqual(self.sent, [into(one, PARTNER_HUB)] if now else [])
                    await self.round("19:10", [], **{named(one): now, named(other): ""})
                    if undone:
                        await self.verb("undo")
                        self.assertEqual(self.sent, [leave(one, PARTNER_HUB)] if now else [])
                        await self.round("19:15", [], dmr="", ysf="")
                    self.drop(HUB, STATEWIDE)
                    if undone:
                        await self.round("19:20", [back(DMR, self.home[DMR]), back(YSF, self.home[YSF])], **self.at())
                    else:
                        await self.round("19:20", [back(other, self.home[other])], **self.at(**{named(one): now}))
                        await self.round("19:25", [], **self.at(**{named(one): now}))

    async def test_that_link_ends_as_the_one_is_dialed_elsewhere(self):
        for one in (DMR, YSF):
            with self.subTest(one):
                other = OTHER_ONE[one]
                await self.begin(*SAME)
                self.dial(HUB, STATEWIDE)
                await self.watch("19:05")
                rounds = []

                def ends(command, _local, dial=into(one, PARTNER_HUB)):
                    if command.endswith(dial):
                        self.drop(HUB, STATEWIDE)
                        rounds.append(asyncio.create_task(self.engine.bridge_watch.tick(self.now)))

                self.on_send = ends
                await self.moves(one, PARTNER_HUB)
                await asyncio.gather(*rounds)
                self.assertEqual((len(rounds), self.sent), (1, [into(one, PARTNER_HUB), back(other, HUB)]))
                await self.round("19:10", [], **{named(one): PARTNER_HUB, named(other): HUB})

    async def test_that_link_ends_at_any_step_of_the_ones_move(self):
        for one in (DMR, YSF):
            for step in itertools.count():
                with self.subTest(one, step=step):
                    other = OTHER_ONE[one]
                    await self.begin(*SAME)
                    self.dial(HUB, STATEWIDE)
                    await self.watch("19:05")
                    rounds = self.frees_the_hub_at(step)
                    self.assertTrue((await self.engine.verbs.carry_out(lambda: self.engine.verbs.add(EVENT_2, one), "ada")).ok)
                    if not rounds:
                        break
                    await asyncio.gather(*rounds)
                    await self.watch("19:10")
                    await self.round("19:15", [], **{named(one): EVENT_2, named(other): HUB})
            self.assertGreater(step, 15)

    async def test_that_link_ends_at_any_step_of_the_ones_disconnect(self):
        for one in (DMR, YSF):
            for step in itertools.count():
                with self.subTest(one, step=step):
                    other = OTHER_ONE[one]
                    await self.begin(*SAME)
                    self.dial(HUB, STATEWIDE)
                    await self.watch("19:05")
                    rounds = self.frees_the_hub_at(step)
                    self.assertTrue((await self.engine.verbs.carry_out(lambda: self.engine.verbs.disconnect(one), "ada")).ok)
                    if not rounds:
                        break
                    await asyncio.gather(*rounds)
                    await self.watch("19:10")
                    await self.round("19:15", [], **{named(one): "", named(other): HUB})
            self.assertGreater(step, 9)

    async def test_in_a_hub_that_link_doesnt_reach(self):
        for one, other, how, undone in self.CASES:
            with self.subTest(one=one, how=how, undone=undone):
                await self.begin(**{named(one): EVENT_2, named(other): HUB})
                self.dial(HUB, STATEWIDE)
                await self.round("19:05", [leave(other, HUB)], **{named(one): EVENT_2, named(other): ""})
                now = await self.changes(one, how)
                self.assertEqual(self.sent, [*([into(one, PARTNER_HUB)] if now else []), leave(one, EVENT_2)])
                if undone:
                    await self.verb("undo")
                    self.assertEqual(self.sent, [back(one, EVENT_2), *([leave(one, PARTNER_HUB)] if now else [])])
                    now = EVENT_2
                await self.round("19:10", [], **{named(one): now, named(other): ""})
                self.drop(HUB, STATEWIDE)
                await self.round("19:20", [back(other, HUB)], **{named(one): now, named(other): HUB})

    async def test_into_the_hub_the_other_is_out_of(self):
        for one in (DMR, YSF):
            with self.subTest(one):
                other = OTHER_ONE[one]
                await self.begin(**{named(one): HUB, named(other): EVENT_2})
                self.dial(EVENT_2, NET)
                await self.watch("19:05")
                await self.moves(one, EVENT_2)
                await self.round("19:10", [], **{named(one): EVENT_2, named(other): ""})
                await self.verb("undo")
                await self.round("19:15", [], **{named(one): HUB, named(other): ""})
                self.drop(EVENT_2, NET)
                await self.round("19:20", [back(other, EVENT_2)], **self.at())

    async def test_with_a_choice_each_and_both_out_for_another_link(self):
        """Both are kept in for one link and out for a second: the other's choice has it come back while the first is up."""
        for one, other, how, undone in self.CASES:
            with self.subTest(one=one, how=how, undone=undone):
                await self.begin(*SAME)
                await self.kept()
                await self.round("19:02", [], **self.at())
                self.dial(HUB, NET)
                await self.round("19:05", [leave(DMR, HUB), leave(YSF, HUB)], dmr="", ysf="")
                now = await self.changes(one, how)
                await self.round("19:10", [], **{named(one): now, named(other): ""})
                if undone:
                    await self.verb("undo")
                    await self.round("19:15", [], dmr="", ysf="")
                self.drop(HUB, NET)
                if undone:
                    await self.round("19:20", [back(DMR, HUB), back(YSF, HUB)], **self.at())
                    await self.round("19:25", [], **self.at())
                else:
                    await self.round("19:20", [back(other, HUB)], **{named(one): now, named(other): HUB})
                    await self.round("19:25", [], **{named(one): now, named(other): HUB})

    async def test_while_the_link_the_other_is_kept_for_is_reconnecting(self):
        for one, other, how, _undone in self.CASES[::2]:
            with self.subTest(one=one, how=how):
                await self.begin(*SAME)
                await self.kept()
                await self.round("19:05", [], **self.at())
                self.drop(HUB, STATEWIDE)
                now = await self.changes(one, how)
                await self.round("19:05:10", [], **{named(one): now, named(other): HUB})
                self.dial(HUB, STATEWIDE)  # soon enough to be the same link
                await self.round("19:05:20", [], **{named(one): now, named(other): HUB})

    async def test_the_kept_one_while_the_other_is_out(self):
        for one, other, how, undone in self.CASES:
            with self.subTest(one=one, how=how, undone=undone):
                await self.begin(*SAME)
                await self.takes_out(HUB, STATEWIDE)
                await self.watch("19:02")
                await self.moves(one, HUB)
                await self.watch("19:05")
                now = await self.changes(one, how)
                self.assertEqual(self.sent, [*([into(one, PARTNER_HUB)] if now else []), leave(one, HUB)])
                await self.round("19:10", [], **{named(one): now, named(other): ""})
                if undone:
                    await self.verb("undo")
                    self.assertEqual(self.sent, [into(one, HUB), *([leave(one, PARTNER_HUB)] if now else [])])
                    now = HUB
                    await self.round("19:15", [], **{named(one): now, named(other): ""})
                self.drop(HUB, STATEWIDE)
                await self.round("19:20", [back(other, HUB)], **{named(one): now, named(other): HUB})

    async def test_the_one_that_is_out_while_the_other_is_kept_in(self):
        for one, other, how, undone in self.CASES:
            with self.subTest(one=one, how=how, undone=undone):
                await self.begin(*SAME)
                await self.takes_out(HUB, STATEWIDE)
                await self.watch("19:02")
                await self.moves(other, HUB)
                await self.watch("19:05")
                now = await self.changes(one, how)
                await self.round("19:10", [], **{named(one): now, named(other): HUB})
                if undone:
                    await self.verb("undo")
                    await self.round("19:15", [], **{named(one): "", named(other): HUB})
                self.drop(HUB, STATEWIDE)
                await self.round("19:20", [back(one, HUB)] if undone else [],
                                 **{named(one): HUB if undone else now, named(other): HUB})


class UndoneAtOnceTests(TwoCase):
    async def test_a_move_undone_while_the_other_moves_goes_back_to_its_hub_alone(self):
        """Its hub is free again just as it is about to leave the hub it was moved to, its drop saved, and the other's move
        has rounds of its own (#342)."""
        for one, other in OTHER_ONE.items():
            with self.subTest(one=one):
                await self.begin(**{named(one): HUB, named(other): EVENT_2})
                await self.takes_out(HUB, STATEWIDE)
                await self.moves(one, PARTNER_HUB)
                verbs, send, moving = self.engine.verbs, self.scripted.send, []

                async def sends(command, local):
                    if command.endswith(leave(one, PARTNER_HUB)):
                        self.scripted.send = send
                        self.drop(HUB, STATEWIDE)
                        moving.append(asyncio.create_task(verbs.carry_out(lambda: verbs.add(EVENT_1, other), "bo")))
                        for _ in range(200):
                            await asyncio.sleep(0)
                    return await send(command, local)

                self.scripted.send = sends
                self.sent.clear()
                await self.verb("undo")
                self.assertTrue((await moving[0]).ok)
                self.assertEqual([command for command in self.sent if command.startswith(one)],
                                 [leave(one, PARTNER_HUB), back(one, HUB)])
                await self.round("19:20", [], **{named(one): HUB, named(other): EVENT_1})


class OwnScheduledLinkTests(TwoCase):
    """The DMR bridge's own scheduled link into Event 2, Sunday 19:45 to 21:00."""

    GOES, COMES_HOME = [into(DMR, EVENT_2), leave(DMR, HUB)], [leave(DMR, EVENT_2), back(DMR, HUB)]

    async def runs(self, clock, sent, **where):
        """One round of the runner sends just this, and leaves the bridges in these hubs; the watcher's adds nothing."""
        await self.tick(clock)
        self.assertEqual(self.sent, sent)
        self.are(**where)
        await self.round(f"{clock}:02", [], **where)

    async def test_with_the_other_in_the_target_or_in_the_hub_it_leaves(self):
        for keep_in in (False, True):
            for ysf in (EVENT_2, HUB):
                with self.subTest(keep_in=keep_in, ysf=ysf):
                    await self.begin(ysf=ysf)
                    self.schedule(DMR, EVENT_2, keep_in=keep_in)
                    await self.runs("19:45", self.GOES, dmr=EVENT_2, ysf=ysf)
                    await self.runs("21:00", self.COMES_HOME, dmr=HUB, ysf=ysf)

    async def test_with_the_other_out_of_a_hub_elsewhere(self):
        await self.begin(ysf=PARTNER_HUB)
        self.dial(PARTNER_HUB, STATEWIDE)
        await self.watch("19:05")
        self.schedule(DMR, EVENT_2)
        await self.runs("19:45", self.GOES, dmr=EVENT_2, ysf="")
        await self.runs("21:00", self.COMES_HOME, dmr=HUB, ysf="")
        self.drop(PARTNER_HUB, STATEWIDE)
        await self.round("21:10", [back(YSF, PARTNER_HUB)], dmr=HUB, ysf=PARTNER_HUB)

    async def test_with_the_other_out_of_the_target(self):
        await self.begin(ysf=EVENT_2)
        self.dial(EVENT_2, NET)
        await self.watch("19:05")
        self.schedule(DMR, EVENT_2)
        await self.runs("19:45", [], dmr=HUB, ysf="")  # it waits for the net to end
        self.drop(EVENT_2, NET)
        await self.round("20:00", [back(YSF, EVENT_2)], dmr=HUB, ysf=EVENT_2)
        await self.runs("20:01", self.GOES, dmr=EVENT_2, ysf=EVENT_2)
        await self.runs("21:00", self.COMES_HOME, dmr=HUB, ysf=EVENT_2)

    async def test_kept_in_for_its_window_with_the_other_out_of_the_target(self):
        await self.begin(ysf=EVENT_2)
        self.dial(EVENT_2, NET)
        await self.watch("19:05")
        self.schedule(DMR, EVENT_2, keep_in=True)
        await self.runs("19:45", self.GOES, dmr=EVENT_2, ysf="")
        await self.runs("21:00", self.COMES_HOME, dmr=HUB, ysf="")
        self.drop(EVENT_2, NET)
        await self.round("21:10", [back(YSF, EVENT_2)], dmr=HUB, ysf=EVENT_2)

    async def test_with_both_out_of_the_hub_it_leaves(self):
        for ends_first in (True, False):
            with self.subTest(ends_first=ends_first):
                await self.begin()
                self.dial(HUB, STATEWIDE)
                await self.watch("19:05")
                self.schedule(DMR, EVENT_2)
                await self.runs("19:45", [into(DMR, EVENT_2)], dmr=EVENT_2, ysf="")
                if ends_first:
                    self.drop(HUB, STATEWIDE)
                    await self.round("20:00", [back(YSF, HUB)], dmr=EVENT_2, ysf=HUB)
                    await self.runs("21:00", self.COMES_HOME, dmr=HUB, ysf=HUB)
                else:
                    await self.runs("21:00", [leave(DMR, EVENT_2)], dmr="", ysf="")
                    self.drop(HUB, STATEWIDE)
                    await self.round("21:10", [back(DMR, HUB), back(YSF, HUB)], dmr=HUB, ysf=HUB)

    async def test_the_target_links_out_during_the_window_with_both_in_it(self):
        for ends_first in (True, False):
            with self.subTest(ends_first=ends_first):
                await self.begin(ysf=EVENT_2)
                self.schedule(DMR, EVENT_2)
                await self.runs("19:45", self.GOES, dmr=EVENT_2, ysf=EVENT_2)
                self.dial(EVENT_2, NET)
                await self.round("20:00", [leave(DMR, EVENT_2), leave(YSF, EVENT_2)], dmr="", ysf="")
                if ends_first:
                    self.drop(EVENT_2, NET)
                    await self.round("20:10", [into(DMR, EVENT_2), back(YSF, EVENT_2)], dmr=EVENT_2, ysf=EVENT_2)
                    await self.runs("21:00", self.COMES_HOME, dmr=HUB, ysf=EVENT_2)
                else:
                    await self.runs("21:00", [back(DMR, HUB)], dmr=HUB, ysf="")
                    self.drop(EVENT_2, NET)
                    await self.round("21:10", [back(YSF, EVENT_2)], dmr=HUB, ysf=EVENT_2)

    async def test_the_one_whose_window_keeps_it_in_stays_and_the_other_leaves(self):
        await self.begin(ysf=EVENT_2)
        self.schedule(DMR, EVENT_2, keep_in=True)
        await self.runs("19:45", self.GOES, dmr=EVENT_2, ysf=EVENT_2)
        self.dial(EVENT_2, NET)
        await self.round("20:00", [leave(YSF, EVENT_2)], dmr=EVENT_2, ysf="")
        await self.runs("21:00", self.COMES_HOME, dmr=HUB, ysf="")
        self.drop(EVENT_2, NET)
        await self.round("21:10", [back(YSF, EVENT_2)], dmr=HUB, ysf=EVENT_2)

    async def test_each_with_one_at_the_same_time_they_change_places(self):
        await self.begin(ysf=EVENT_2)
        self.schedule(DMR, EVENT_2)
        self.schedule(YSF, HUB, name="YSF Net")
        for clock, sent, where in (
                ("19:45", [*self.GOES, into(YSF, HUB), leave(YSF, EVENT_2)], {"dmr": EVENT_2, "ysf": HUB}),
                ("21:00", [*self.COMES_HOME, leave(YSF, HUB), back(YSF, EVENT_2)], {"dmr": HUB, "ysf": EVENT_2})):
            await self.tick(clock)
            for one in (DMR, YSF):  # either may go first
                self.assertEqual([command for command in self.sent if command.startswith(one)],
                                 [command for command in sent if command.startswith(one)])
            self.assertEqual(len(self.sent), len(sent))
            await self.round(f"{clock}:02", [], **where)


class RestartTests(TwoCase):
    """The dashboard restarts between a drop and a return."""

    async def test_both_out_for_one_link(self):
        for places in (SAME, JOINED):
            with self.subTest(places):
                await self.begin(*places)
                self.dial(HUB, STATEWIDE)
                await self.watch("19:05")
                await self.restart()
                await self.round("19:10", [], dmr="", ysf="")
                self.drop(HUB, STATEWIDE)
                await self.round("19:15", [back(DMR, self.home[DMR]), back(YSF, self.home[YSF])], **self.at())
                await self.round("19:20", [], **self.at())

    async def test_that_link_ends_while_it_is_stopped(self):
        await self.begin(*APART)
        self.dial(HUB, STATEWIDE)
        self.dial(EVENT_2, NET)
        await self.watch("19:05")
        self.drop(EVENT_2, NET)
        await self.restart()
        await self.round("19:10", [back(YSF, EVENT_2)], dmr="", ysf=EVENT_2)
        await self.restart()
        self.drop(HUB, STATEWIDE)
        await self.round("19:15", [back(DMR, HUB)], dmr=HUB, ysf=EVENT_2)

    async def test_one_kept_in_and_the_other_out(self):
        for one in (DMR, YSF):
            with self.subTest(one):
                other = OTHER_ONE[one]
                await self.begin(*SAME)
                await self.takes_out(HUB, STATEWIDE)
                await self.watch("19:02")
                await self.moves(one, HUB)
                await self.watch("19:05")
                await self.restart()
                await self.round("19:10", [], **self.at(**{named(other): ""}))
                self.dial(HUB, NET)
                await self.round("19:15", [leave(one, HUB)], dmr="", ysf="")
                await self.restart()
                self.drop(HUB, NET)
                await self.round("19:20", [into(one, HUB)], **self.at(**{named(other): ""}))
                self.drop(HUB, STATEWIDE)
                await self.round("19:25", [back(other, HUB)], **self.at())

    async def test_one_moved_or_disconnected_while_both_were_out(self):
        for one in (DMR, YSF):
            for hub in (PARTNER_HUB, ""):
                with self.subTest(one=one, hub=hub):
                    other = OTHER_ONE[one]
                    await self.begin(*SAME)
                    self.dial(HUB, STATEWIDE)
                    await self.watch("19:05")
                    if hub:
                        await self.moves(one, hub)
                    else:
                        await self.verb("disconnect", node=one)
                    await self.restart()
                    self.drop(HUB, STATEWIDE)
                    await self.round("19:10", [back(other, HUB)], **self.at(**{named(one): hub}))


if __name__ == "__main__":
    unittest.main()
