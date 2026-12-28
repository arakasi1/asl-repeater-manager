"""The live connection's messages (#329): each is defined once, and the hub keeps, sends, replays and forgets it."""

import unittest

from live_page import PageRequest, site

from asl_rm import socket_messages
from asl_rm.auth import User
from asl_rm.limited_view import everyone
from asl_rm.monitor import Hub
from asl_rm.socket_messages import SocketMessage, unless_empty


class FakeSocket:
    """A page on the live connection: what it was sent since it was last read."""

    def __init__(self):
        self.sent = []
        self.gone = False

    async def send_json(self, payload):
        if self.gone:
            raise ConnectionError
        self.sent.append(payload)

    def read(self):
        sent, self.sent = self.sent, []
        return sent


def invited(request):
    """A made-up rule: the page's request says whether it may get the message now."""
    return request["invited"]


class HubCase(unittest.IsolatedAsyncioTestCase):
    def hub(self, *messages):
        hub = Hub(messages)
        hub.clock = lambda: 100.0
        return hub

    def page(self, hub, nodes=(), **request):
        socket = FakeSocket()
        hub.add(socket, request={"invited": True, **request})
        hub.subscribe(socket, set(nodes))
        return socket

    async def replayed(self, hub, socket):
        socket.read()
        await hub.replay(socket)
        return socket.read()


class DefinitionTests(HubCase):
    def test_leaving_out_who_may_get_it_is_an_error(self):
        with self.assertRaises(TypeError):
            SocketMessage("secret")

    async def test_one_the_hub_doesnt_know_cant_be_sent(self):
        hub = self.hub()
        page = self.page(hub)
        with self.assertRaises(KeyError):
            await hub.tell(SocketMessage("stray", may_get=everyone), {"a": 1})
        self.assertEqual(page.sent, [])


class GatedTests(HubCase):
    """A message for some: sent on change, replayed and forgotten, with nothing but its definition."""

    async def asyncSetUp(self):
        self.plan = SocketMessage("plan", may_get=invited)
        self.site = self.hub(self.plan)

    async def test_it_goes_to_the_pages_its_rule_lets_have_it_and_only_on_change(self):
        guest, other = self.page(self.site), self.page(self.site, invited=False)
        bare = FakeSocket()
        self.site.add(bare, request={"invited": False})
        for data in ({"a": 1}, {"a": 1}, {"a": 2}, {}):
            await self.site.tell(self.plan, data)
        self.assertEqual(guest.read(), [{"type": "plan", "data": data} for data in ({"a": 1}, {"a": 2}, {})])
        self.assertEqual((other.read(), bare.read()), ([], []))
        for socket in (other, bare):
            self.assertEqual(await self.replayed(self.site, socket), [])

    async def test_a_page_that_comes_later_is_replayed_it_an_empty_one_too(self):
        page = self.page(self.site)
        self.assertEqual(await self.replayed(self.site, page), [{"type": "plan", "data": {}}])  # so it drops an old one
        await self.site.tell(self.plan, {"a": 1})
        self.assertEqual(await self.replayed(self.site, self.page(self.site)), [{"type": "plan", "data": {"a": 1}}])

    async def test_the_rule_is_asked_each_time_but_lets_nobody_in_later(self):
        request = {"invited": True}
        page, late = FakeSocket(), {"invited": False}
        self.site.add(page, request=request)
        other = FakeSocket()
        self.site.add(other, request=late)
        request["invited"], late["invited"] = False, True
        await self.site.tell(self.plan, {"a": 1})
        self.assertEqual((await self.replayed(self.site, page), await self.replayed(self.site, other)), ([], []))
        request["invited"] = True
        await self.site.tell(self.plan, {"a": 2})
        self.assertEqual((page.read(), other.read()), ([{"type": "plan", "data": {"a": 2}}], []))

    async def test_a_rule_asked_once_holds_for_as_long_as_the_page_is_connected(self):
        once = SocketMessage("plan", may_get=invited, once=True)
        hub, request, page = self.hub(once), {"invited": True}, FakeSocket()
        hub.add(page, request=request)
        request["invited"] = False
        await hub.tell(once, {"a": 1})
        self.assertEqual(page.read(), [{"type": "plan", "data": {"a": 1}}])

    async def test_a_page_that_left_is_forgotten_and_gets_nothing_more(self):
        asked = []

        def rule(request):
            asked.append(request["name"])
            return True

        plan = SocketMessage("plan", may_get=rule)
        hub = self.hub(plan)
        left, gone, there = (self.page(hub, name=name) for name in ("left", "gone", "there"))
        hub.remove(left)
        gone.gone = True  # its connection broke: the next message finds out
        await hub.tell(plan, {"a": 1})
        asked.clear()
        await hub.tell(plan, {"a": 2})
        self.assertEqual((asked, left.sent, len(there.sent)), (["there"], [], 2))


class CutTests(HubCase):
    """A message each user gets a part of."""

    async def asyncSetUp(self):
        self.marks = SocketMessage("marks", may_get=invited, once=True,
                                   cut=lambda request, kept: {node: kept[node] for node in request["controls"] if node in kept})
        self.site = self.hub(self.marks)

    def told(self, *parts):
        return [{"type": "marks", "data": part} for part in parts]

    async def test_each_user_gets_their_part_only_when_that_part_changed(self):
        one, two = self.page(self.site, controls=["1994"]), self.page(self.site, controls=["1995"])
        other = self.page(self.site, invited=False, controls=["1994"])
        await self.site.tell(self.marks, {"1994": 1})
        self.assertEqual((one.read(), two.read()), (self.told({"1994": 1}), self.told({})))
        await self.site.tell(self.marks, {"1994": 1, "1995": 1})
        self.assertEqual((one.read(), two.read()), ([], self.told({"1995": 1})))
        await self.site.tell(self.marks, {})
        self.assertEqual((one.read(), two.read()), (self.told({}), self.told({})))
        self.assertEqual((other.sent, await self.replayed(self.site, other)), ([], []))

    async def test_the_replay_sends_it_changed_or_not_and_counts_as_sent(self):
        await self.site.tell(self.marks, {"1994": 1})
        page = self.page(self.site, controls=["1994"])
        for _ in range(2):
            self.assertEqual(await self.replayed(self.site, page), self.told({"1994": 1}))
        await self.site.tell(self.marks, {"1994": 1, "1995": 1})
        self.assertEqual(page.read(), [])

    async def test_a_change_to_the_user_is_told_by_cutting_it_again(self):
        await self.site.tell(self.marks, {"1994": 1, "1995": 2})
        request, page = {"invited": True, "controls": ["1994"]}, FakeSocket()
        self.site.add(page, request=request)
        await self.replayed(self.site, page)
        await self.site.cut_again(self.marks)
        self.assertEqual(page.read(), [])
        request["controls"] = ["1995"]
        await self.site.cut_again(self.marks)
        self.assertEqual(page.read(), self.told({"1995": 2}))

    async def test_a_part_is_cut_as_the_replay_gets_to_it(self):
        """Not as the replay starts: what changed meanwhile would be undone on the page."""
        first = SocketMessage("first", may_get=everyone)
        hub, request = self.hub(first, self.marks), {"invited": True, "controls": ["1994"]}

        class Slow(FakeSocket):
            async def send_json(self, payload):
                await super().send_json(payload)
                if payload["type"] == "first":
                    await hub.tell(marks, {"1994": 2})

        marks, page = self.marks, Slow()
        await hub.tell(marks, {"1994": 1})
        hub.add(page, request=request)
        self.assertEqual(await self.replayed(hub, page), [{"type": "first", "data": {}}, *self.told({"1994": 2}, {"1994": 2})])

    async def test_the_others_get_what_is_left_of_it_whenever_it_changed(self):
        tunes = SocketMessage("tunes", may_get=invited, others=lambda kept: {"mode": kept["mode"]}, replay=unless_empty)
        hub, request = self.hub(tunes), {"invited": True}
        page, other, bare = FakeSocket(), self.page(hub, invited=False), FakeSocket()
        hub.add(page, request=request)
        hub.add(bare, request={"invited": False})
        self.assertEqual(await self.replayed(hub, other), [])
        for online in (True, False):
            await hub.tell(tunes, {"mode": "DMR", "online": online})
        whole = [{"type": "tunes", "data": {"mode": "DMR", "online": online}} for online in (True, False)]
        less = {"type": "tunes", "data": {"mode": "DMR"}}
        self.assertEqual((page.read(), other.read(), bare.read()), (whole, [less, less], [less, less]))
        self.assertEqual((await self.replayed(hub, page), await self.replayed(hub, other)), ([whole[1]], [less]))
        request["invited"] = False
        self.assertEqual(await self.replayed(hub, page), [less])


class KeepingTests(HubCase):
    """What is kept of a message for the pages that come later."""

    async def test_one_with_no_value_yet_is_not_replayed_and_an_empty_value_is(self):
        network = SocketMessage("network", may_get=everyone, start=None)
        hub = self.hub(network)
        page = self.page(hub)
        self.assertEqual(await self.replayed(hub, page), [])
        await hub.tell(network, {})
        self.assertEqual(page.read(), [{"type": "network", "data": {}}])
        self.assertEqual(await self.replayed(hub, page), [{"type": "network", "data": {}}])

    async def test_one_that_repeats_is_sent_changed_or_not(self):
        network = SocketMessage("network", may_get=everyone, repeats=True)
        hub = self.hub(network)
        page = self.page(hub)
        for _ in range(2):
            await hub.tell(network, {"a": 1})
        self.assertEqual(page.read(), [{"type": "network", "data": {"a": 1}}] * 2)

    async def test_news_is_sent_alone_and_replayed_with_what_was_there(self):
        names = SocketMessage("names", may_get=everyone, add=lambda kept, new: {**kept, **new}, repeats=True)
        each = SocketMessage("each", may_get=everyone, add=lambda kept, new: {**kept, new["node"]: new}, repeats=True,
                             replay=lambda kept: kept.values())
        hub = self.hub(names, each)
        page = self.page(hub)
        for number in ("1950", "1951"):
            await hub.tell(names, {number: "x"})
            await hub.tell(each, {"node": number})
        self.assertEqual(page.read(), [{"type": "names", "data": {"1950": "x"}}, {"type": "each", "data": {"node": "1950"}},
                                       {"type": "names", "data": {"1951": "x"}}, {"type": "each", "data": {"node": "1951"}}])
        self.assertEqual(await self.replayed(hub, page),
                         [{"type": "names", "data": {"1950": "x", "1951": "x"}}, {"type": "each", "data": {"node": "1950"}},
                          {"type": "each", "data": {"node": "1951"}}])

    async def test_one_kept_by_node_goes_to_the_pages_watching_it_until_it_is_cleared(self):
        dot = SocketMessage("dot", may_get=invited, by_node=True)
        hub = self.hub(dot)
        watching, elsewhere, other = self.page(hub, ["1990"]), self.page(hub, ["1991"]), self.page(hub, ["1990"], invited=False)
        for data in ({"a": 1}, {"a": 1}, {"a": 2}):
            await hub.tell(dot, data, node="1990")
        self.assertEqual(watching.read(), [{"type": "dot", "node": "1990", "data": {"a": 1}}, {"type": "dot", "node": "1990", "data": {"a": 2}}])
        self.assertEqual(await self.replayed(hub, watching), [{"type": "dot", "node": "1990", "data": {"a": 2}}])
        for _ in range(2):
            await hub.tell(dot, None, node="1990")
        self.assertEqual(watching.read(), [{"type": "dot", "node": "1990", "data": None}])
        self.assertEqual(await self.replayed(hub, watching), [])
        self.assertEqual((elsewhere.sent, other.sent), ([], []))

    async def test_what_rides_beside_the_data_counts_as_a_change_and_now_never_does(self):
        plan = SocketMessage("plan", may_get=everyone, beside=("nodes",), timed=True)
        hub = self.hub(plan)
        page = self.page(hub)
        self.assertEqual(await self.replayed(hub, page), [{"type": "plan", "data": {}, "nodes": {}, "now": 100.0}])
        await hub.tell(plan, {"a": 1}, nodes={})
        hub.clock = lambda: 200.0
        await hub.tell(plan, {"a": 1}, nodes={})
        await hub.tell(plan, {"a": 1}, nodes={"b": 1})
        self.assertEqual(page.read(), [{"type": "plan", "data": {"a": 1}, "nodes": {}, "now": 100.0},
                                       {"type": "plan", "data": {"a": 1}, "nodes": {"b": 1}, "now": 200.0}])
        self.assertEqual(await self.replayed(hub, page), [{"type": "plan", "data": {"a": 1}, "nodes": {"b": 1}, "now": 200.0}])


class SiteMessageTests(unittest.IsolatedAsyncioTestCase):
    """The site's own messages: who gets which on connecting, in order, and later."""

    EVERYONE = ["network", "network_view", "today", "bridge_tunes", "heard", "snapshot", "voter"]
    VISITOR = [*EVERYONE, "next_links", "hub_schedule"]
    READER = [*EVERYONE, "repeater_health", "names", "next_links", "hub_schedule", "stats"]
    LOGGED_IN = [*EVERYONE, "repeater_health", "names", "link_names", "link_ends", "next_links", "hub_schedule", "stats"]
    CONTROL = [*LOGGED_IN[:-1], "open_hub_marks", "stats", "schedule_flags"]

    def gets(self, public, role):
        if role is None:  # a value added later fails closed
            return {"limited": self.VISITOR, "read": self.READER, "someday": self.EVERYONE}[public]
        return self.LOGGED_IN if role == "viewer" else self.CONTROL

    def request(self, public, role):
        user = role and User(role, role, None)
        return PageRequest(site(public, user), user, role)

    async def tell_all(self, hub, count):
        """A new value for everything."""
        await hub.publish_node({"node": "1995", "count": count})
        await hub.publish_voter("1995", "2001", {"count": count})
        await hub.publish_heard([], [{"id": count, "heard_on": ["1995"]}])
        for message in socket_messages.MESSAGES:
            if message is socket_messages.SCHEDULE_FLAGS:
                await hub.cut_again(message)
            elif message is socket_messages.HUB_SCHEDULE:
                await hub.tell(message, {"1995": {"count": count}}, nodes={})
            elif message is socket_messages.STATS:
                await hub.tell(message, {"node": "1950", "count": count})
            else:
                await hub.tell(message, {"1995": {"count": count}} if not message.by_node else {"count": count},
                               **({"node": "1995"} if message.by_node else {}))

    async def test_who_gets_which_message_and_in_what_order(self):
        visitors = [("limited", None), ("read", None), ("someday", None)]
        users = [(public, role) for public in ("none", "limited", "read") for role in ("viewer", "operator", "admin")]
        for public, role in visitors + users:
            with self.subTest(public=public, role=role):
                hub, page, expected = Hub(), FakeSocket(), self.gets(public, role)
                await self.tell_all(hub, 1)
                hub.add(page, request=self.request(public, role))
                hub.subscribe(page, {"1995"})
                await hub.replay(page)
                self.assertEqual([message["type"] for message in page.read()], expected)
                await self.tell_all(hub, 2)
                later = set(expected) - {"schedule_flags"}  # unchanged since the replay
                self.assertEqual({message["type"] for message in page.read()}, later)

    async def test_only_who_may_know_it_is_told_whether_a_bridge_answers(self):
        for public, role, told in (("limited", None, {}), ("read", None, {"online": True}), ("limited", "viewer", {"online": True})):
            hub, page = Hub(), FakeSocket()
            hub.add(page, request=self.request(public, role))
            await hub.tell(socket_messages.BRIDGE_TUNES, {"1988": {"online": True, "mode": "DMR"}})
            self.assertEqual(page.sent, [{"type": "bridge_tunes", "data": {"1988": {"mode": "DMR", **told}}}], (public, role))


if __name__ == "__main__":
    unittest.main()
