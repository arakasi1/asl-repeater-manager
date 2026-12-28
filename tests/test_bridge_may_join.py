"""Bridges (#333): whether one may go into a hub, whoever asks.

``TABLE`` has what comes of it for each of the five that ask (a person's Link to, a bridge's own scheduled link without
and with its box, an Undo, and the way home from a scheduled link), by what is in the way there and by who decided that
the bridge may be heard on the hub's outside link. Each way in is held to it by what it does, and ``BridgeWatch.may_join``,
which they all ask, to ``ANSWERS``.

The hub is where the bridge 1988 is to go. The bridge is on Event 2, or out of the hub with a drop saved.
"""

import unittest

from test_bridge_dial_first import HttpCase
from test_bridge_watch import BRIDGE
from test_scheduled_links import EVENT_1, EVENT_2, EVENT_GUEST, HUB, PARTNER_HUB, STATEWIDE, at

from asl_rm.scheduled_links import BridgeDrop, BridgeKeep
from asl_rm.verbs import Asks, KeptOut, NoBridgeWatch, Unread, VerbError, Verdict

KEEP = BridgeKeep(BRIDGE, HUB, STATEWIDE)
DROP = BridgeDrop(BRIDGE, HUB, "Monitor", False, HUB, STATEWIDE, at("19:00"))

# In the way: the hub's outside link, the bridge's drop for that hub, saved while it has no link, both, or silence.
FREE, OUT, OUT_DROP, DROPPED, SILENT = "nothing", "a link out", "a link out, and a drop", "a drop", "no answer"
# The same with the bridge on Event 2 all the same, where someone linked it: the watcher doesn't bring that one back.
OUT_DROP_AWAY, DROPPED_AWAY = "a link out, and a drop, on Event 2", "a drop, on Event 2"
SITUATIONS = FREE, OUT, OUT_DROP, DROPPED, SILENT, OUT_DROP_AWAY, DROPPED_AWAY
# Who decided that it may be heard on that link. A bridge's own scheduled link decides by asking with its box.
NOBODY, PERSON, HUBS_LINK = "nobody", "a person", "a hub's scheduled link"
LINK_TO, START, STAYS, UNDO, HOME = "Link to", "start", "start with the box", "Undo", "way home"

LINKED_OUT = f"Hub is linked out to {STATEWIDE}, so DMR Bridge can't join it until that link ends"
ON_ITS_WAY = "DMR Bridge is on its way back to Hub"
GOES_BACK = "DMR Bridge goes back to Hub"
ONCE_ENDED = f"DMR Bridge goes back to Hub once Hub is no longer linked to {STATEWIDE}"
UNTOLD = "Hub isn't answering, so whether it links out can't be told"

# What comes of it, why, and the choice that there is to keep it in for the link after that.
GOES, KEPT = ("goes", ""), ("goes", "", KEEP)
NO_LINK_OUT, NO_ON_ITS_WAY, NO_UNTOLD = ("refused", LINKED_OUT), ("refused", ON_ITS_WAY), ("refused", UNTOLD)
WAITS, WAITS_KEPT, WAITS_FOR_IT = ("waits", LINKED_OUT), ("waits", LINKED_OUT, KEEP), ("waits", ON_ITS_WAY)
WAITS_FOR_IT_KEPT = ("waits", ON_ITS_WAY, KEEP)
AGAIN = ("again", UNTOLD)  # looked at again by the next ticks, which isn't waiting
COMES, COMES_KEPT = ("later", GOES_BACK), ("later", GOES_BACK, KEEP)
LATER, LATER_ON_ITS_WAY, LATER_KEPT = ("later", ONCE_ENDED), ("later", ON_ITS_WAY), ("later", ON_ITS_WAY, KEEP)

# By who asks and who decided, one for each of SITUATIONS; an Undo and the way home don't find the last two any different.
# A bridge that changes hubs ends its earlier choice (#317), so one that a person made is over by the time it goes home,
# unless its drop has it wait there: then the watcher has it back in that hub before the end asks.
TABLE = {
    (LINK_TO, NOBODY): (GOES, KEPT, KEPT, NO_ON_ITS_WAY, NO_UNTOLD, KEPT, NO_ON_ITS_WAY),
    (LINK_TO, PERSON): (GOES, KEPT, NO_ON_ITS_WAY, NO_ON_ITS_WAY, NO_UNTOLD, NO_ON_ITS_WAY, NO_ON_ITS_WAY),
    (LINK_TO, HUBS_LINK): (GOES, KEPT, KEPT, NO_ON_ITS_WAY, NO_UNTOLD, KEPT, NO_ON_ITS_WAY),
    (START, NOBODY): (GOES, WAITS, WAITS, WAITS_FOR_IT, AGAIN, WAITS, WAITS_FOR_IT),
    (START, PERSON): (GOES, WAITS_KEPT, WAITS_FOR_IT_KEPT, WAITS_FOR_IT_KEPT, AGAIN, WAITS_FOR_IT_KEPT, WAITS_FOR_IT_KEPT),
    (START, HUBS_LINK): (GOES, KEPT, COMES_KEPT, WAITS_FOR_IT, AGAIN, KEPT, WAITS_FOR_IT),
    (STAYS, NOBODY): (GOES, GOES, COMES, COMES, AGAIN, GOES, WAITS_FOR_IT),
    (STAYS, PERSON): (GOES, KEPT, COMES_KEPT, COMES, AGAIN, WAITS_FOR_IT_KEPT, WAITS_FOR_IT_KEPT),
    (STAYS, HUBS_LINK): (GOES, GOES, COMES, COMES, AGAIN, GOES, WAITS_FOR_IT),
    (UNDO, NOBODY): (GOES, NO_LINK_OUT, NO_LINK_OUT, GOES, NO_UNTOLD),
    (UNDO, PERSON): (GOES, KEPT, KEPT, GOES, NO_UNTOLD),
    (UNDO, HUBS_LINK): (GOES, NO_LINK_OUT, NO_LINK_OUT, GOES, NO_UNTOLD),
    (HOME, NOBODY): (GOES, LATER, LATER, LATER_ON_ITS_WAY, AGAIN),
    (HOME, PERSON): (GOES, LATER, KEPT, GOES, AGAIN),
    (HOME, HUBS_LINK): (GOES, KEPT, LATER_KEPT, LATER_ON_ITS_WAY, AGAIN),
}


class TableCase(HttpCase):
    async def again(self):
        """The network as a test finds it, for the next cell."""
        await self.engine.close()
        self.__dict__.pop("client", None)
        await self.asyncSetUp()

    async def prepare(self, asks, decided, situation):
        """The bridge is where whoever ``asks`` finds it, and the hub is as the ``situation`` says."""
        self.drop(BRIDGE, HUB)
        if decided == HUBS_LINK:
            self.schedule(HUB, STATEWIDE, "19:10", "22:00", name="Hub Net", keep_in=True)
            await self.tick("19:10")
            await self.watch("19:10:02")
        if asks == HOME:
            self.dial(BRIDGE, HUB)
            self.visit = self.schedule(BRIDGE, EVENT_2, "19:20", "21:00", name="Visit")
            await self.tick("19:20")
        elif asks == UNDO:
            self.dial(BRIDGE, HUB)
            await self.verb("add", node=EVENT_2, target=BRIDGE)
        elif situation not in (OUT_DROP, DROPPED):
            self.dial(BRIDGE, EVENT_2)
        self.drop(HUB, STATEWIDE)
        if situation in (OUT, OUT_DROP, OUT_DROP_AWAY):
            self.dial(HUB, STATEWIDE)
        if situation in (OUT_DROP, DROPPED, OUT_DROP_AWAY, DROPPED_AWAY):
            self.store.bridge_dropped(DROP)
        if decided == PERSON:
            self.store.keep_bridges([KEEP])
        if situation == SILENT:
            self.silence(HUB)

    async def comes_of(self, asks):
        """What comes of asking, why, and the choice there is then. What the watcher does about it isn't looked at."""
        what, why = await {LINK_TO: self.link_to, START: self.start, STAYS: self.start_with_the_box, UNDO: self.undo,
                           HOME: self.home}[asks]()
        self.assertTrue(what != "goes" or HUB in self.linked(BRIDGE))
        return what, why, *(keep for keep in self.store.bridge_keeps() if what != "refused" and why != UNTOLD)

    async def link_to(self):
        body = {"node": HUB, "target": BRIDGE}
        _, data = await self.call("/api/network/add", **body)
        if "confirm" in data:
            _, data = await self.call("/api/network/add", confirm=data["confirm"], **body)
        return ("goes", "") if data.get("ok") else ("refused", data["error"])

    async def undo(self):
        _, data = await self.call("/api/network/undo")
        return ("goes", "") if data.get("ok") else ("refused", data["error"])

    async def start(self, **more):
        link = self.schedule(BRIDGE, HUB, **more)
        await self.tick("19:45")
        link = self.store.get(link.id)
        if link.last_result:
            return ("goes", "") if link.last_result.startswith("linked until") else ("later", link.last_result)
        return "waits" if link.waiting else "again", self.engine.link_runner._waiting[link.id]

    def start_with_the_box(self):
        return self.start(keep_in=True)

    async def home(self):
        await self.tick("21:00")
        said = self.result(self.visit)
        if said == "ended, back on Hub":
            return "goes", ""
        if said.startswith("ended, and "):
            return "later", said.removeprefix("ended, and ")
        return "again", said.removeprefix("failed: ").removesuffix(". It is tried again until it works")


class TableTests(TableCase):
    async def test_what_comes_of_it_whoever_asks(self):
        for (asks, decided), row in TABLE.items():
            for situation, expected in zip(SITUATIONS, row):
                with self.subTest(asks=asks, decided=decided, in_the_way=situation):
                    await self.again()
                    await self.prepare(asks, decided, situation)
                    self.assertEqual(await self.comes_of(asks), expected)


# What the watcher answers in the same situations, and why, with the choices to save (what hubs' scheduled links keep the
# bridge in for is handed to it). A start tells it when the bridge has no link: it is ``coming`` then.
YES, YES_KEPT = (Verdict.GOES, ""), (Verdict.GOES, "", KEEP)
WAIT = (Verdict.WAITS, LINKED_OUT)
BACK_LATER, COMING, COMING_KEPT = (Verdict.LATER, ON_ITS_WAY), (Verdict.LATER, GOES_BACK), (Verdict.LATER, GOES_BACK, KEEP)
ONCE, BACK_LATER_KEPT = (Verdict.LATER, ONCE_ENDED), (Verdict.LATER, ON_ITS_WAY, KEEP)
NO, NO_BACK = (Verdict.REFUSED, LINKED_OUT), (Verdict.REFUSED, ON_ITS_WAY)
ANSWERS = {
    (Asks.PERSON, NOBODY): (YES, YES_KEPT, YES_KEPT, NO_BACK, UNTOLD, YES_KEPT, NO_BACK),
    (Asks.PERSON, PERSON): (YES, YES_KEPT, NO_BACK, NO_BACK, UNTOLD, NO_BACK, NO_BACK),
    (Asks.START, NOBODY): (YES, WAIT, WAIT, BACK_LATER, UNTOLD, WAIT, BACK_LATER),
    (Asks.START, PERSON): (YES, WAIT, BACK_LATER, BACK_LATER, UNTOLD, BACK_LATER, BACK_LATER),
    (Asks.START, HUBS_LINK): (YES, YES_KEPT, COMING_KEPT, COMING_KEPT, UNTOLD, YES_KEPT, BACK_LATER),
    (Asks.STAYING_START, NOBODY): (YES, YES, COMING, COMING, UNTOLD, YES, BACK_LATER),
    (Asks.STAYING_START, PERSON): (YES, YES, COMING, COMING, UNTOLD, BACK_LATER, BACK_LATER),
    (Asks.UNDO, NOBODY): (YES, NO, NO, YES, UNTOLD),
    (Asks.UNDO, PERSON): (YES, YES, YES, YES, UNTOLD),
    (Asks.UNDO, HUBS_LINK): (YES_KEPT, YES_KEPT, YES_KEPT, YES_KEPT, UNTOLD),  # as one that the Undo puts back
    (Asks.WAY_HOME, NOBODY): (YES, ONCE, ONCE, BACK_LATER, UNTOLD),
    (Asks.WAY_HOME, PERSON): (YES, YES, BACK_LATER, BACK_LATER, UNTOLD),
    (Asks.WAY_HOME, HUBS_LINK): (YES_KEPT, YES_KEPT, BACK_LATER_KEPT, BACK_LATER_KEPT, UNTOLD),
}


class AnswerTests(TableCase):
    async def asked(self, asks, kept=(), **more):
        return await self.engine.bridge_watch.may_join(BRIDGE, HUB, asks, kept, **more)

    async def test_the_answer_whoever_asks(self):
        for (asks, decided), row in ANSWERS.items():
            for situation, expected in zip(SITUATIONS, row):
                with self.subTest(asks=asks, decided=decided, in_the_way=situation):
                    await self.again()
                    await self.prepare(None, NOBODY if decided == HUBS_LINK else decided, situation)
                    kept = [KEEP] if decided == HUBS_LINK else []
                    starts = asks in (Asks.START, Asks.STAYING_START)
                    before = self.store.bridge_drops(), self.store.bridge_keeps()
                    self.sent.clear()
                    try:
                        coming = {"coming": True} if starts and situation in (OUT_DROP, DROPPED) else {}
                        answer = await self.asked(asks, kept, **coming)
                        self.assertEqual(await self.asked(asks, kept, **coming), answer)
                        found = answer.verdict, answer.why, *answer.keeps
                    except Unread as exc:
                        found = str(exc)
                    self.assertEqual(found, expected)
                    self.assertEqual((self.sent, (self.store.bridge_drops(), self.store.bridge_keeps())), ([], before))

    async def test_it_names_each_link_it_would_be_heard_on_and_who_needs_the_hubs_that_dialed_them(self):
        self.dial(HUB, STATEWIDE)
        self.dial(EVENT_1, HUB)  # which is on its guest's net
        self.store.keep_bridges([KEEP])
        joined = BridgeKeep(BRIDGE, EVENT_1, EVENT_GUEST)
        for asks in Asks:
            with self.subTest(asks=asks):
                answer = await self.asked(asks)
                self.assertEqual((answer.heard_on, answer.against), ((KEEP, joined), (joined,)))
                self.assertEqual(answer.controls, {HUB, EVENT_1} if asks in (Asks.PERSON, Asks.STAYING_START) else set())

    async def test_the_way_home_has_a_drop_to_save_only_when_there_is_none(self):
        self.dial(HUB, STATEWIDE)
        self.assertEqual((await self.asked(Asks.WAY_HOME)).drop_for, KEEP)
        self.store.bridge_dropped(DROP)
        self.assertIsNone((await self.asked(Asks.WAY_HOME)).drop_for)

    async def test_only_what_ends_by_itself_is_waited_for(self):
        for asks, situation, error in ((Asks.PERSON, DROPPED_AWAY, VerbError), (Asks.UNDO, OUT, VerbError),
                                       (Asks.START, OUT, KeptOut), (Asks.START, DROPPED_AWAY, KeptOut)):
            with self.subTest(asks=asks):
                await self.again()
                await self.prepare(None, NOBODY, situation)
                with self.assertRaises(error) as raised:
                    (await self.asked(asks)).or_raise()
                self.assertIs(type(raised.exception), error)

    async def test_without_a_watcher_a_bridge_is_only_put_back(self):
        watch = NoBridgeWatch(self.engine.verbs.name)
        for asks in Asks:
            with self.subTest(asks=asks):
                if asks in (Asks.UNDO, Asks.WAY_HOME):
                    self.assertIs((await watch.may_join(BRIDGE, HUB, asks)).verdict, Verdict.GOES)
                else:
                    with self.assertRaisesRegex(VerbError, "^DMR Bridge is a bridge. It links itself into its hub$"):
                        await watch.may_join(BRIDGE, HUB, asks)


class StartOrderTests(TableCase):
    """What a bridge's own scheduled start says when more than one thing is in its way."""

    async def begins(self, *silent, keep=False):
        """The hub links out, and the bridge on Event 2 is to go there; ``keep``: a choice from before has it kept in for that."""
        await self.again()
        await self.prepare(START, PERSON if keep else NOBODY, OUT)
        self.silence(*silent)
        return await self.start()

    async def test_an_outside_link_nobody_chose_for_is_told_before_a_silent_hub_that_may_have_it(self):
        self.assertEqual(await self.begins(PARTNER_HUB), ("waits", LINKED_OUT))

    async def test_one_kept_in_for_by_an_earlier_choice_is_told_after_it(self):
        self.assertEqual(await self.begins(PARTNER_HUB, keep=True),
                         ("again", "Valley Hub isn't answering, so it can't be told whether DMR Bridge is linked to it"))
        self.assertEqual(await self.begins(keep=True), ("waits", LINKED_OUT))

    async def test_of_two_links_the_one_without_a_choice_is_told(self):
        await self.prepare(START, PERSON, OUT)
        self.dial(EVENT_1, HUB)  # which is on its guest's net
        self.assertEqual(await self.start(), ("waits", f"Hub is joined to Event 1, which is linked out to {EVENT_GUEST}, so DMR "
                                                       "Bridge can't join it until that link ends"))


if __name__ == "__main__":
    unittest.main()
