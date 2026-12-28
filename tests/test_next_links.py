"""The next scheduled link on each hub's card (fork feature, #150): who is told what, and when.

Through the same site as test_scheduled_links.py: its routes, its live connection and its clock.
"""

import asyncio
import tempfile
import unittest
from pathlib import Path

from aiohttp import FormData, WSServerHandshakeError, web
from aiohttp.test_utils import TestClient, TestServer

from asl_rm import backup, server, socket_messages
from asl_rm.astdb import NodeDirectory
from asl_rm.auth import AuthStore
from asl_rm.config import NodeConfig, Settings
from asl_rm.monitor import Engine
from asl_rm.schedule import run_label
from asl_rm.scheduled_links import ScheduledLink, ScheduledLinkStore
from test_scheduled_links import (
    CANYON, EVENT_1, EVENT_2, HUB, MESA, OUTSIDE, PARTNER_HUB, RIDGE, SUNDAY, SiteCase, at,
)


class NextLinkCase(SiteCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.client.app["engine"].settings.public = "limited"

    async def open(self, user=None):
        """A page's live connection, and what it is told as it opens."""
        socket = await self.client.ws_connect("/ws", headers=self.cookie(user))
        self.addAsyncCleanup(socket.close)
        await socket.send_json({"action": "subscribe", "nodes": [EVENT_1]})
        return socket, await self.told(socket)

    async def told(self, socket):
        """What the page has been told of the next scheduled links since last asked, as {hub: (name, start)}."""
        await socket.send_json({"action": "ping"})
        found = []
        while (message := await socket.receive_json(timeout=5))["type"] != "pong":
            if message["type"] == "next_links":
                found.append({hub: (item["name"], item["start"]) for hub, item in message["data"].items()})
        return found

    async def clock_at(self, clock, day=17):
        """The time is now this, and the engine's own loop comes round."""
        self.now = at(clock, day)
        self.engine.tick_scheduled_links()
        await asyncio.gather(*self.engine._link_ticks)

    @staticmethod
    def start(clock, day=17):
        return run_label(at(clock, day))


class UpdateTests(NextLinkCase):
    """The line follows every change on a page that is open already."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.page, told = await self.open()
        self.assertEqual(told, [{}])

    async def test_adding_editing_pausing_resuming_and_removing(self):
        await self.save()
        self.assertEqual(await self.told(self.page), [{EVENT_1: ("Sunday Net", self.start("19:45"))}])
        await self.call("PUT", "/1", **{**self.NET, "name": "Evening Net", "target": EVENT_2, "start": "20:15"})
        self.assertEqual(await self.told(self.page), [{EVENT_2: ("Evening Net", self.start("20:15"))}])
        await self.call("POST", "/1", enabled=False)
        self.assertEqual(await self.told(self.page), [{}])
        await self.call("POST", "/1", enabled=True)
        self.assertEqual(await self.told(self.page), [{EVENT_2: ("Evening Net", self.start("20:15"))}])
        await self.call("DELETE", "/1")
        self.assertEqual(await self.told(self.page), [{}])

    async def test_while_one_runs_the_line_shows_the_start_after_it(self):
        await self.save()
        await self.save(name="Late Net", node=MESA, start="21:30", end="22:00")
        await self.told(self.page)
        await self.clock_at("19:44")
        self.assertEqual(await self.told(self.page), [])  # nothing new to say
        await self.clock_at("19:45")
        self.assertEqual(await self.told(self.page), [{EVENT_1: ("Late Net", self.start("21:30"))}])
        await self.clock_at("21:00")
        self.assertEqual(await self.told(self.page), [])  # the end says nothing
        await self.clock_at("21:30")
        self.assertEqual(await self.told(self.page), [{EVENT_1: ("Sunday Net", self.start("19:45", day=24))}])

    async def test_a_one_time_link_is_gone_once_it_starts(self):
        await self.save(days=[], date="2027-01-17")
        await self.told(self.page)
        await self.clock_at("19:45")
        self.assertEqual(await self.told(self.page), [{}])

    async def test_a_start_that_fails_or_finds_the_node_there_already_looks_the_same(self):
        for hub, refuse in ((HUB, None), (EVENT_2, lambda command, local: "Error: refused")):
            with self.subTest(hub=hub):
                self.on_send = refuse
                self.now = at("19:00")
                await self.save(target=hub)
                await self.told(self.page)
                await self.clock_at("19:45")
                self.assertEqual(await self.told(self.page), [{hub: ("Sunday Net", self.start("19:45", day=24))}])
                await self.clock_at("21:00")
                await self.call("DELETE", f"/{self.store.links()[0].id}")
                self.assertEqual((await self.told(self.page), self.store.runs()), ([{}], []))

    async def test_restoring_a_backup(self):
        await self.save()
        blob = backup.create(self.data, {"asl-rm.db": self.auth, "scheduled_links.db": self.store}, "0", "host")
        await self.call("DELETE", "/1")
        await self.told(self.page)
        form = FormData()
        form.add_field("password", "long-password")
        form.add_field("parts", "accounts")
        form.add_field("file", blob, filename="backup.tar.gz")
        response = await self.client.post("/restore", data=form, headers=self.cookie("ada"))
        self.assertEqual(response.status, 200, await response.text())
        self.assertEqual(await self.told(self.page), [{EVENT_1: ("Sunday Net", self.start("19:45"))}])


class HubTests(NextLinkCase):
    """Which hub's card a scheduled link is on, and which one is next."""

    async def test_it_is_on_the_hub_it_brings_a_node_into_and_the_hub_that_dials_out(self):
        await self.save(target=EVENT_1)
        await self.save(name="State Net", node=EVENT_2, target=OUTSIDE, start="20:00")
        await self.clock_at("19:00")
        _, told = await self.open()
        self.assertEqual(told, [{EVENT_1: ("Sunday Net", "Sun Jan 17, 19:45 " + self.start("19:45").split()[-1]),
                                 EVENT_2: ("State Net", self.start("20:00"))}])

    async def test_a_hub_to_hub_link_is_on_both_cards_a_partners_hub_included(self):
        await self.save(node=PARTNER_HUB, target=HUB)
        _, told = await self.open()
        self.assertEqual(told, [dict.fromkeys((HUB, PARTNER_HUB), ("Sunday Net", self.start("19:45")))])

    async def test_a_repeater_out_on_an_outside_node_is_on_no_hubs_card(self):
        self.schedule(RIDGE, OUTSIDE)  # with control = hub only the store takes it
        await self.engine.publish_next_links()
        self.assertEqual((await self.open())[1], [{}])

    async def test_the_soonest_one_that_is_not_paused_is_shown(self):
        await self.save(name="Late Net", node=MESA, start="20:00")
        await self.save()
        await self.save(name="Early Net", node=RIDGE, start="19:30")
        await self.call("POST", "/3", enabled=False)
        self.assertEqual((await self.open())[1], [{EVENT_1: ("Sunday Net", self.start("19:45"))}])

    async def test_an_event_of_several_links_is_told_once(self):
        for node in (RIDGE, MESA, CANYON):
            await self.save(node=node)
        self.assertEqual((await self.open())[1], [{EVENT_1: ("Sunday Net", self.start("19:45"))}])


class WhoTests(NextLinkCase):
    """The name and the start time, to everyone who may watch the network."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.schedule(EVENT_1, OUTSIDE)
        self.expected = {"type": "next_links", "data": {EVENT_1: {"name": "Sunday Net", "start": self.start("19:45")}}}

    async def messages(self, socket):
        await socket.send_json({"action": "ping"})
        found = []
        while (message := await socket.receive_json(timeout=5))["type"] != "pong":
            found.append(message)
        return [message for message in found if message["type"] == "next_links"]

    async def test_everyone_gets_the_same_message_on_connect_and_later(self):
        for public in ("read", "limited"):
            self.engine.settings.public = public
            for user in (None, "vic", "op", "ada"):
                with self.subTest(public=public, user=user):
                    await self.engine.hub.tell(socket_messages.NEXT_LINKS, {})
                    socket, told = await self.open(user)
                    self.assertEqual(told, [{}])
                    await self.engine.publish_next_links()
                    self.assertEqual(await self.messages(socket), [self.expected])
                    await socket.send_json({"action": "subscribe", "nodes": [EVENT_1]})
                    self.assertEqual(await self.messages(socket), [self.expected])
                    await socket.close()

    async def test_with_none_it_takes_a_login_and_stops_when_that_ends(self):
        self.engine.settings.public = "none"
        with self.assertRaises(WSServerHandshakeError):
            await self.client.ws_connect("/ws")
        socket, told = await self.open("vic")
        self.assertEqual(told, [{}])
        await self.engine.publish_next_links()
        self.assertEqual(await self.messages(socket), [self.expected])
        self.auth.delete_user("vic")
        await self.engine.hub.tell(socket_messages.NEXT_LINKS, {})
        self.assertEqual(await self.messages(socket), [])

    async def test_a_public_value_this_does_not_know_tells_only_people_who_are_logged_in(self):
        self.engine.settings.public = "members"
        self.assertEqual((await self.open())[1], [])
        self.assertEqual((await self.open("vic"))[1], [{}])

    async def test_characters_that_hide_or_turn_text_are_taken_out_of_the_name(self):
        await self.save(name="  Sunday\u202e\u200b \x07Net ", target=EVENT_2)
        self.assertEqual(self.store.links()[-1].name, "Sunday Net")

    async def test_a_name_from_a_restored_backup_is_cleaned_and_cut_too(self):
        self.store.delete(1)
        self.schedule(EVENT_1, OUTSIDE, name="\u202eNet\n" + "x" * 500)
        await self.engine.publish_next_links()
        self.assertEqual((await self.open())[1], [{EVENT_1: ("Net " + "x" * 36, self.start("19:45"))}])


class NoRolesTests(unittest.IsolatedAsyncioTestCase):
    async def test_no_page_is_told_anything(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            settings = Settings(demo=True, data_dir=data)
            settings.nodes = [NodeConfig(node="1998", host="demo", port=0, user="demo", password="")]
            auth = AuthStore(data / "asl-rm.db")
            auth.create_user("ada", "long-password", "admin")
            cookie = {"Cookie": f"asl-rm={auth.create_session(auth.get_user('ada'))}"}
            store = ScheduledLinkStore(data / "scheduled_links.db")
            store.add(ScheduledLink("Sunday Net", "1998", "1999", "19:45", "21:00", [SUNDAY], "ada"), at("19:00"))
            engine = Engine(settings, auth, NodeDirectory(data / "a.txt", data / "b.txt", "", 15), scheduled_links=store)
            app = web.Application(middlewares=[server.guard])
            app["engine"] = engine
            app.router.add_get("/ws", server.websocket)
            async with TestClient(TestServer(app)) as client:
                for headers in ({}, cookie):
                    socket = await client.ws_connect("/ws", headers=headers)
                    await socket.send_json({"action": "subscribe", "nodes": ["1998"]})
                    await engine.publish_next_links()
                    await socket.send_json({"action": "ping"})
                    self.assertEqual((await socket.receive_json(timeout=5))["type"], "pong")
                    await socket.close()
            await engine.close()
            auth.close()
