"""public = limited (fork feature): what someone who isn't logged in receives, through the HTTP app."""

import asyncio
import csv
import io
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from aiohttp import WSMsgType, WSServerHandshakeError, web
from aiohttp.test_utils import AioHTTPTestCase

from asl_rm import (
    demo_web_sdr, message_schedule_api, messages_api, netmap_far, repeater_announce_api, server, site_logo, site_logo_api, socket_messages, web_sdr, web_sdr_api,
    web_sdr_bookmarks, wording,
)
from asl_rm.airtime import TxCounters
from asl_rm.astdb import NodeDirectory
from asl_rm.auth import SESSION_TTL, AuthStore
from asl_rm.bridge_watch import BACK_WITHIN, BridgeWatch
from asl_rm.config import GroupConfig, NodeConfig, NodeInfo, load_settings
from asl_rm.dvswitch import DVSwitch
from asl_rm.history import HistoryStore, Keyup
from asl_rm.limited_view import SOCKETS_PER_ADDRESS
from asl_rm.message_schedule import MessageSchedules
from asl_rm.messages import Message, Messages, MessageStore
from asl_rm.monitor import Engine
from asl_rm.monthly import Monthly
from asl_rm.netmap_far import Entry
from asl_rm.timeout_watch import TimeoutWatch
from asl_rm.run_summaries import COUNTED, Keyed, Summary
from asl_rm.schedule import Job, ScheduleStore
from asl_rm.schedule_flags import LINK, MESSAGE
from asl_rm.scheduled_links import LINKED, BridgeDrop, BridgeKeep, Run, ScheduledLink, ScheduledLinkStore
from asl_rm.server import bootstrap, forwarded, guard, headers, health, heard, websocket
from asl_rm.scheduled_links_api import (
    agenda_change_end, agenda_end_get, agenda_end_now, scheduled_link_change_end, scheduled_link_end_now, scheduled_links_alerts,
    scheduled_links_edit, scheduled_links_get,
)
from asl_rm.server import favorites_get, favorites_watch, link_isps, sessions_csv, sessions_list
from asl_rm.sessions import SessionStore
from asl_rm.statspage import stats_page
from asl_rm.totals import TotalsStore

HUB_DEMO = Path(__file__).resolve().parent.parent / "config" / "hub-demo" / "asl-rm.ini"
STOCK = Path(__file__).resolve().parent.parent / "config" / "asl-rm.ini"
PARTNER_HUB = "1997"  # the hub demo's made-up partner hub, the one node with an operator tag
LOGO = bytes.fromhex(  # a 2 by 3 pixel PNG
    "89504e470d0a1a0a0000000d4948445200000002000000030802000000368849d60000001449444154789c63ac883ac1c0c0c0c4c0c080"
    "a0001e7201a0a9e83f8e0000000049454e44ae426082")
LEFT_OUT = {"admin_tools", "needs_setup", "setup_code_file"}


def without_clock(messages) -> str:
    """Messages as text, without their clock values: one such as 1798446273.731981 can have a node number's digits in it.
    A node number is never sent as a float, so one that is told of stays."""
    return json.dumps(json.loads(json.dumps(messages), parse_float=lambda figure: "a time"))


class PublicSettingTests(unittest.TestCase):
    def load(self, value):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "asl-rm.ini"
            path.write_text(f"[server]\npublic = {value}\n", encoding="utf-8")
            return load_settings(path).public

    def test_limited_is_accepted_and_unknown_values_still_fall_back_to_read(self):
        self.assertEqual(self.load("limited"), "limited")
        self.assertEqual(self.load(" Limited "), "limited")
        self.assertEqual(self.load("none"), "none")
        self.assertEqual(self.load("bogus"), "read")


class SiteApp:
    """The real middlewares and handlers on a real site (not demo mode), asked as each client under each public value."""

    def settings(self):
        return load_settings(HUB_DEMO)

    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        data = Path(self.tmp.name)
        settings = self.settings()
        settings.demo = False
        settings.data_dir = data
        settings.sessions_enabled = False
        self.auth = AuthStore(data / "asl-rm.db")
        self.engine = Engine(settings, auth=self.auth, directory=NodeDirectory(data / "astdb.txt", data / "private.txt", "", 15))
        # The real middlewares and handlers; create_app would also start polling.
        app = web.Application(middlewares=[forwarded, headers, guard])
        app["engine"] = self.engine
        app.router.add_get("/api/bootstrap", bootstrap)
        app.router.add_get("/api/health", health)
        app.router.add_get("/api/heard", heard)
        site_logo_api.add_routes(app)
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.auth.close()
        self.tmp.cleanup()

    def log_in(self, role):
        self.auth.create_user(role, "long-password", role)
        return self.auth.create_session(self.auth.get_user(role))

    async def ask(self, path, public, token=None):
        self.engine.settings.public = public
        response = await self.client.get(path, headers={"Cookie": f"asl-rm={token}"} if token else {})
        return response.status, await response.json()


class LimitedAppTests(SiteApp, AioHTTPTestCase):
    """The hub demo's nodes, with the partner hub's operator tag."""

    async def test_not_logged_in_gets_no_setup_and_helper_facts(self):
        status, reply = await self.ask("/api/bootstrap", "limited")
        self.assertEqual(status, 200)
        self.assertFalse(LEFT_OUT & set(reply), reply.keys())
        # What the page needs for cards, the network strip, Last heard and Stats stays.
        self.assertIn(PARTNER_HUB, [node["id"] for node in reply["nodes"]])
        self.assertTrue(all({"id", "label", "role"} <= set(node) for node in reply["nodes"]))
        self.assertEqual((reply["public"], reply["network"], reply["user"]), ("limited", True, None))

    async def test_not_logged_in_gets_the_partners_operator_tags_with_limited(self):
        # #103: a partner's tag tells two repeaters with the same site name apart, as under read.
        _, limited = await self.ask("/api/bootstrap", "limited")
        _, read = await self.ask("/api/bootstrap", "read")
        tags = {node["id"]: node["operator"] for node in limited["nodes"] if node.get("operator")}
        self.assertEqual(tags, {PARTNER_HUB: "VRA", "1996": "VRA"})
        self.assertEqual([node.get("operator", "") for node in limited["nodes"]], [node["operator"] for node in read["nodes"]])

    async def test_read_still_gives_the_same_to_someone_not_logged_in(self):
        status, reply = await self.ask("/api/bootstrap", "read")
        self.assertEqual(status, 200)
        self.assertEqual(set(reply), {
            "title", "callsign", "location", "welcome", "demo", "public", "needs_setup", "setup_code_file",
            "admin_tools", "dvswitch", "user", "nodes", "network", "sessions", "stats_page", "groups",
            "favorites", "commands", "site_theme", "disconnect_first_default",
            "network_map",  # the hub demo turns the map on
            "site_tag_colors",  # and colors its site tag
        })
        self.assertEqual(reply["needs_setup"], True)
        self.assertEqual(reply["setup_code_file"], str(Path(self.tmp.name) / "setup-code"))
        self.assertIs(reply["admin_tools"], False)
        tags = {node["id"]: node["operator"] for node in reply["nodes"]}
        self.assertEqual(tags[PARTNER_HUB], "VRA")
        self.assertEqual(set(tags.values()), {"", "VRA"})

    async def test_not_logged_in_gets_ok_without_host_facts(self):
        status, reply = await self.ask("/api/health", "limited")
        self.assertEqual(status, 200)
        self.assertNotIn("host", reply)
        self.assertEqual((reply["ok"], reply["demo"]), (True, False))
        self.assertIn("watching", reply)
        status, reply = await self.ask("/api/health", "read")
        self.assertIn("host", reply)

    async def test_logged_in_users_get_what_read_gives_them(self):
        for role in ("viewer", "operator", "admin"):
            token = self.log_in(role)
            _, limited = await self.ask("/api/bootstrap", "limited", token)
            _, read = await self.ask("/api/bootstrap", "read", token)
            self.assertEqual(limited.pop("public"), "limited")
            read.pop("public")
            self.assertEqual(limited, read, role)
            self.assertEqual(limited["user"]["role"], role)
            self.assertTrue(LEFT_OUT <= set(limited), role)
            self.assertIn((PARTNER_HUB, "VRA"), [(node["id"], node["operator"]) for node in limited["nodes"]])
            _, reply = await self.ask("/api/health", "limited", token)
            self.assertIn("host", reply, role)

    async def test_nobody_is_told_an_open_hubs_limit(self):
        # #245: Event 2's max_behind would show how to stay under it; not even an admin's page needs it.
        self.assertEqual(self.engine.settings.node_info("1995").max_behind, 2)
        # #250: nor whom it never drops.
        self.engine.settings.node_info("1995").behind_exempt = ("1986",)
        tokens = [None, *(self.log_in(role) for role in ("viewer", "operator", "admin"))]
        for public in ("read", "limited", "none"):
            for token in tokens:
                status, reply = await self.ask("/api/bootstrap", public, token)
                if status == 200:
                    self.assertEqual([node["id"] for node in reply["nodes"] if "max_behind" in node], [], (public, token))
                    self.assertEqual([node["id"] for node in reply["nodes"] if "behind_exempt" in node], [],
                                     (public, token))

    async def test_only_a_logged_in_user_gets_when_their_login_runs_out(self):
        # #107: someone who isn't logged in gets nothing new under any public value.
        for public in ("read", "limited", "none"):
            _, reply = await self.ask("/api/bootstrap", public)
            self.assertNotIn("login_expires", reply, public)
        token = self.log_in("viewer")
        for public in ("read", "limited", "none"):
            _, reply = await self.ask("/api/bootstrap", public, token)
            self.assertGreater(reply["login_expires"], time.time(), public)

    async def test_limited_keeps_the_live_apis_open_like_read(self):
        status, _ = await self.ask("/api/heard", "limited")
        self.assertEqual(status, 200)
        status, _ = await self.ask("/api/heard", "none")
        self.assertEqual(status, 401)


class WebSdrTests(SiteApp, AioHTTPTestCase):
    """#394: who gets the Web SDR's address and name, the opening for it in the page's security policy, and what is wrong
    with its setup."""

    ADDRESS = "sdr.example"
    ROLES = ("viewer", "operator", "admin")

    async def get_application(self):
        app = await super().get_application()
        app.router.add_get("/", server.index)
        web_sdr_api.add_routes(app)
        self.tokens = {role: self.log_in(role) for role in self.ROLES}
        return app

    def set_up(self, access, url=f"https://{ADDRESS}"):
        settings = self.engine.settings
        settings.web_sdr_url, settings.web_sdr_name, settings.web_sdr_access = url, "Hilltop", access
        with mock.patch.object(web_sdr.log, "warning"):  # what is logged is test_web_sdr.py's
            self.engine.web_sdr = web_sdr.for_site(settings)

    async def given(self, public, token=None):
        """The Web SDR in the startup data, whether the page's policy opens for it, and its setup; and that nothing else
        this person is sent names it."""
        _, startup = await self.ask("/api/bootstrap", public, token)
        cookie = {"Cookie": f"asl-rm={token}"} if token else {}
        page = await self.client.get("/", headers=cookie)
        policy = page.headers["Content-Security-Policy"]
        sdr, setup = startup.pop("web_sdr", None), startup.pop("web_sdr_setup", None)
        self.assertNotIn(self.ADDRESS, json.dumps(startup) + await page.text())
        if sdr is None and setup is None:
            for path in ("/", "/api/bootstrap", "/api/heard", "/nothing"):
                reply = await self.client.get(path, headers=cookie)
                self.assertNotIn(self.ADDRESS, str(reply.headers) + await reply.text(), path)
        return sdr, self.ADDRESS in policy, setup

    async def test_one_check_decides_who_gets_all_of_it(self):
        for access, public, anyone in (
            ("everyone", "read", True), ("everyone", "limited", True), ("everyone", "none", False), ("everyone", "members", False),
            ("login", "read", False), ("login", "limited", False), ("login", "none", False), ("login", "members", False),
            ("members", "read", False), ("members", "limited", False), ("members", "none", False), ("members", "members", False),
        ):
            self.set_up(access)
            for role in (None, *self.ROLES):
                with self.subTest(access=access, public=public, role=role):
                    may = anyone or role is not None
                    sdr, opened, _ = await self.given(public, self.tokens.get(role))
                    self.assertEqual(sdr, {"url": f"https://{self.ADDRESS}/", "name": "Hilltop"} if may else None)
                    self.assertIs(opened, may)

    async def test_the_bookmarks_go_only_to_whoever_gets_the_address(self):
        """And the list to edit only to admins, also where the address is bad and nobody gets the Web SDR (#402)."""
        kept = [{"name": "Foxhunt", "frequency": 146_565_000, "mode": "nfm"}, {"name": "Net on sideband", "frequency": 146_600_000, "mode": "usb"}]
        for entry in kept:
            web_sdr_bookmarks.add(self.auth, entry)
        for access, url in (("everyone", "https://sdr.example"), ("login", "https://sdr.example"), ("members", "https://sdr.example"), ("everyone", "sdr.example")):
            self.set_up(access, url)
            for public in ("read", "limited", "none", "members"):
                for role in (None, *self.ROLES):
                    with self.subTest(access=access, url=url, public=public, role=role):
                        may = url.startswith("https") and (role is not None or (access == "everyone" and public in ("read", "limited")))
                        _, startup = await self.ask("/api/bootstrap", public, self.tokens.get(role))
                        self.assertEqual(startup.pop("web_sdr", {}).get("bookmarks"), kept if may else None)
                        self.assertNotIn("Foxhunt", json.dumps(startup))
                        status, reply = await self.ask("/api/bookmarks", public, self.tokens.get(role))
                        self.assertEqual((status, reply.get("bookmarks")), (200, kept) if role == "admin" else (401, None))

    async def test_only_admins_get_its_setup(self):
        for url, address in ((f"https://{self.ADDRESS}", f"https://{self.ADDRESS}/"), (f"https://{self.ADDRESS}:0", "")):
            self.set_up("everyone", url)
            for public in ("read", "limited", "none", "members"):
                for role in (None, *self.ROLES):
                    with self.subTest(url=url, public=public, role=role):
                        sdr, _, setup = await self.given(public, self.tokens.get(role))
                        if not address:
                            self.assertIsNone(sdr)
                        if role == "admin":
                            self.assertEqual((setup["url"], len(setup["problems"])), (address, 0 if address else 1))
                        else:
                            self.assertIsNone(setup)

    async def test_an_ended_login_gets_what_anyone_gets(self):
        self.set_up("login")
        token = self.tokens["viewer"]
        self.assertEqual((await self.given("read", token))[:2], ({"url": f"https://{self.ADDRESS}/", "name": "Hilltop"}, True))
        self.auth.drop_session(token)
        self.assertEqual(await self.given("read", token), (None, False, None))


class DemoWebSdrSocketTests(SiteApp, AioHTTPTestCase):
    """#396: who may connect to the demo's made-up Web SDR, by the same check as who gets its address."""

    ROLES = ("viewer", "operator", "admin")

    async def get_application(self):
        app = await super().get_application()
        self.engine.settings.demo = True
        self.engine.settings.web_sdr_url = web_sdr.DEMO
        self.allow("everyone")
        demo_web_sdr.add_routes(app)
        self.tokens = {role: self.log_in(role) for role in self.ROLES}
        return app

    def allow(self, access):
        self.engine.settings.web_sdr_access = access
        with mock.patch.object(web_sdr.log, "warning"):
            self.engine.web_sdr = web_sdr.for_site(self.engine.settings)

    async def connect(self, public, token=None):
        """101 when this person gets a connection that answers, else the status it is refused with."""
        self.engine.settings.public = public
        try:
            socket = await self.client.ws_connect(f"/{web_sdr.DEMO_URL}ws/", headers={"Cookie": f"asl-rm={token}"} if token else {})
        except WSServerHandshakeError as exc:
            return exc.status
        self.addAsyncCleanup(socket.close)
        await socket.send_str("SERVER DE CLIENT client=test type=receiver")
        self.assertIn("CLIENT DE SERVER", await socket.receive_str(timeout=5))
        return 101

    async def test_whoever_gets_its_address_may_connect_and_nobody_else(self):
        for access in ("everyone", "login", "members"):
            self.allow(access)
            for public in ("read", "limited", "none", "members"):
                for role in (None, *self.ROLES):
                    with self.subTest(access=access, public=public, role=role), mock.patch.object(demo_web_sdr, "SOCKETS", 1000):
                        may = role is not None or (access == "everyone" and public in ("read", "limited"))
                        self.assertEqual(await self.connect(public, self.tokens.get(role)), 101 if may else 404)
                        _, startup = await self.ask("/api/bootstrap", public, self.tokens.get(role))
                        self.assertIs("web_sdr" in startup, may)

    async def test_its_own_page_and_buttons_are_for_the_same_people(self):
        for access in ("everyone", "login", "members"):
            self.allow(access)
            for public in ("read", "limited", "none", "members"):
                self.engine.settings.public = public
                for role in (None, *self.ROLES):
                    may = role is not None or (access == "everyone" and public in ("read", "limited"))
                    cookie = {"Cookie": f"asl-rm={self.tokens[role]}"} if role else {}
                    for method, path in (("GET", ""), ("POST", "start"), ("POST", ""), ("GET", "start"), ("POST", "nothing")):
                        with self.subTest(access=access, public=public, role=role, method=method, path=path):
                            reply = await self.client.request(method, f"/{web_sdr.DEMO_URL}{path}", headers=cookie)
                            if not may:
                                nowhere = await self.client.request(method, "/nothing/", headers=cookie)
                                self.assertEqual((reply.status, await reply.text()), (404, await nowhere.text()))
                            elif (method, path) in (("GET", ""), ("POST", "start")):
                                self.assertEqual(reply.status, 200)
                            else:
                                self.assertEqual(reply.status, 404 if path == "nothing" else 405)

    async def test_an_address_that_is_not_logged_in_holds_few_of_its_places(self):
        for _ in range(SOCKETS_PER_ADDRESS):
            self.assertEqual(await self.connect("limited"), 101)
        self.assertEqual(await self.connect("limited"), 429)
        self.assertEqual(await self.connect("limited", self.tokens["viewer"]), 101)


class HistoryApp(SiteApp):
    """The hub demo with connection history on and its favorites file, plus the live connection."""

    NODE = "1990"

    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        data = Path(self.tmp.name)
        settings = self.settings()
        settings.demo = False
        settings.data_dir = data
        settings.sessions_enabled = True
        self.auth = AuthStore(data / "asl-rm.db")
        self.store = SessionStore(data / "sessions.db")
        self.engine = Engine(
            settings, auth=self.auth, directory=NodeDirectory(data / "astdb.txt", data / "private.txt", "", 15), sessions=self.store,
            scheduled_links=ScheduledLinkStore(data / "scheduled_links.db"),
        )
        app = web.Application(middlewares=[forwarded, headers, guard])
        app["engine"] = self.engine
        app.router.add_get("/api/bootstrap", bootstrap)
        app.router.add_get("/api/sessions", sessions_list)
        app.router.add_get("/api/sessions.csv", sessions_csv)
        app.router.add_get("/api/favorites", favorites_get)
        app.router.add_post("/api/favorites/watch", favorites_watch)
        app.router.add_get("/ws", websocket)
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.store.close()

    async def call(self, method, path, body, public, token=None):
        """Status and body text, so the CSV compares like the JSON answers."""
        self.engine.settings.public = public
        response = await self.client.request(method, path, json=body, headers={"Cookie": f"asl-rm={token}"} if token else {})
        return response.status, await response.text()

    async def open(self, public, token=None):
        """A subscribed socket and every message of its replay. The replay is sent before the pong."""
        self.engine.settings.public = public
        socket = await self.client.ws_connect("/ws", headers={"Cookie": f"asl-rm={token}"} if token else {})
        await socket.send_json({"action": "subscribe", "nodes": [self.NODE]})
        await socket.send_json({"action": "ping"})
        return socket, await self.read_until(socket, {"type": "pong"})

    async def read_until(self, socket, last):
        types = []
        while True:
            message = await socket.receive_json(timeout=5)
            types.append(message["type"])
            if message == last:
                return types


class HistoryAndFavoritesTests(HistoryApp, AioHTTPTestCase):
    """What limited keeps from someone not logged in over HTTP: connection history and favorites."""

    LOGIN_ONLY = (
        ("GET", "/api/sessions", None),
        ("GET", "/api/sessions.csv", None),
        ("GET", "/api/favorites", None),
        ("POST", "/api/favorites/watch", {"file": "favorites.ini"}),
    )

    async def test_not_logged_in_is_refused_history_and_favorites_with_limited(self):
        for method, path, body in self.LOGIN_ONLY:
            status, _ = await self.call(method, path, body, "read")
            self.assertEqual(status, 200, path)
            status, text = await self.call(method, path, body, "limited")
            self.assertEqual(status, 401, path)
            self.assertEqual(json.loads(text), {"error": "login required"}, path)
        # Writing favorites already needed an operator account; with limited the refusal comes first.
        # PATCH is Edit list's rename and move (#131), on the same path.
        for method in ("POST", "DELETE", "PATCH"):
            status, text = await self.call(method, "/api/favorites", {"node": "1990"}, "limited")
            self.assertEqual((status, json.loads(text)), (401, {"error": "login required"}), method)

    async def test_refusal_does_not_tell_whether_history_is_on_or_a_file_exists(self):
        self.engine.sessions = None
        for method, path, body in (("GET", "/api/sessions", None), ("GET", "/api/sessions.csv", None),
                                   ("GET", "/api/favorites?file=missing.ini", None),
                                   ("POST", "/api/favorites/watch", {"file": "missing.ini"})):
            status, text = await self.call(method, path, body, "limited")
            self.assertEqual((status, json.loads(text)), (401, {"error": "login required"}), path)

    async def test_startup_data_has_history_off_and_no_favorites_files_with_limited(self):
        _, read = await self.ask("/api/bootstrap", "read")
        self.assertEqual((read["sessions"], read["favorites"]), (True, ["favorites.ini"]))
        _, limited = await self.ask("/api/bootstrap", "limited")
        self.assertEqual((limited["sessions"], limited["favorites"]), (False, []))

    async def test_a_drop_reason_is_for_logged_in_users_even_with_read(self):
        # #251: history is public with read, but it accuses nobody of bringing too many nodes.
        session = self.store.insert("1990", "1984", "", None, "visitor", "IN", 1000.0, 1100.0)
        self.store.set_drop_reason("1990", "1984", "5 behind")
        self.store.close_session(session, 1100.0)
        _, text = await self.call("GET", "/api/sessions", None, "read")
        [item] = json.loads(text)["items"]
        self.assertNotIn("drop_reason", item)
        self.assertNotIn("behind", text)
        _, text = await self.call("GET", "/api/sessions", None, "read", self.log_in("viewer"))
        [item] = json.loads(text)["items"]
        self.assertEqual(item["drop_reason"], "5 behind")

    async def test_the_csv_carries_a_drop_reason_for_logged_in_users_only(self):
        # #251: the download is cut as the list is, header and all.
        session = self.store.insert("1990", "1984", "", None, "visitor", "IN", 1000.0, 1100.0)
        self.store.set_drop_reason("1990", "1984", "5 behind")
        self.store.close_session(session, 1100.0)
        _, text = await self.call("GET", "/api/sessions.csv", None, "read")
        self.assertNotIn("drop_reason", text)
        self.assertNotIn("behind", text)
        _, text = await self.call("GET", "/api/sessions.csv", None, "read", self.log_in("viewer"))
        [row] = csv.DictReader(io.StringIO(text))
        self.assertEqual(row["drop_reason"], "5 behind")

    async def test_logged_in_users_get_history_and_favorites_as_with_read(self):
        for role in ("viewer", "operator"):
            token = self.log_in(role)
            for method, path, body in self.LOGIN_ONLY:
                limited = await self.call(method, path, body, "limited", token)
                read = await self.call(method, path, body, "read", token)
                self.assertEqual(limited[0], 200, (role, path))
                if path.endswith(".csv"):
                    # The download's name carries the time; the rows are what matter.
                    self.assertEqual(limited[1], read[1], (role, path))
                else:
                    self.assertEqual(json.loads(limited[1]), json.loads(read[1]), (role, path))
            _, reply = await self.ask("/api/bootstrap", "limited", token)
            self.assertEqual((reply["sessions"], reply["favorites"]), (True, ["favorites.ini"]), role)


class LiveFavoritesActivityTests(HistoryApp, AioHTTPTestCase):
    """Favorites activity (the socket's ``stats`` messages) on connect and later, for each kind of socket."""

    async def live(self, sockets):
        """The types each socket got from a favorites activity sample, up to a counters update everyone gets."""
        await self.engine.hub.tell(socket_messages.STATS, {"node": "1991", "busy_pct": 12, "links": 3})
        today = {"type": "today", "data": {"day": "sample"}}
        await self.engine.hub.tell(socket_messages.TODAY, today["data"])
        return [await self.read_until(socket, today) for socket in sockets]

    async def test_not_logged_in_gets_no_favorites_activity_with_limited_on_connect_or_later(self):
        await self.engine.hub.tell(socket_messages.STATS, {"node": self.NODE, "busy_pct": 5, "links": 1})
        anonymous, replayed = await self.open("limited")
        viewer, viewer_replayed = await self.open("limited", self.log_in("viewer"))
        self.assertNotIn("stats", replayed)
        self.assertIn("stats", viewer_replayed)
        live, viewer_live = await self.live([anonymous, viewer])
        self.assertEqual(live, ["today"])
        self.assertEqual(viewer_live, ["stats", "today"])
        for socket in (anonymous, viewer):
            await socket.close()

    async def test_read_and_logged_in_sockets_get_favorites_activity_as_before(self):
        await self.engine.hub.tell(socket_messages.STATS, {"node": self.NODE, "busy_pct": 5, "links": 1})
        sockets = []
        for public, token in (("read", None), ("read", self.log_in("viewer")), ("limited", self.log_in("operator"))):
            socket, replayed = await self.open(public, token)
            self.assertIn("stats", replayed, (public, token))
            sockets.append(socket)
        self.assertEqual(await self.live(sockets), [["stats", "today"]] * 3)
        for socket in sockets:
            await socket.close()

    async def showing(self, public, token=None):
        """Whether a socket reporting that its page shows favorites counts as a viewer (#118)."""
        socket, _ = await self.open(public, token)
        await socket.send_json({"action": "favorites", "showing": True})
        await socket.send_json({"action": "ping"})
        await self.read_until(socket, {"type": "pong"})
        counted = bool(self.engine.hub.favorites)
        await socket.send_json({"action": "favorites", "showing": False})
        await socket.send_json({"action": "ping"})
        await self.read_until(socket, {"type": "pong"})
        await socket.close()
        return counted

    async def test_only_operators_and_admins_count_as_showing_favorites(self):
        # Only they see favorites on the page, so only their reports count, under every value (#124).
        viewer, operator, admin = self.log_in("viewer"), self.log_in("operator"), self.log_in("admin")
        for public in ("read", "limited", "someday"):  # a value added later fails closed
            self.assertFalse(await self.showing(public), public)
            self.assertFalse(await self.showing(public, viewer), public)
            self.assertTrue(await self.showing(public, operator), public)
            self.assertTrue(await self.showing(public, admin), public)


class LoginEndTests(HistoryApp, AioHTTPTestCase):
    """A live connection opened with a login is closed once that login has ended (#323), under every public value. The
    page then connects again as anyone does. The tests run the engine's check themselves."""

    PUBLIC = ("read", "limited", "none")

    async def get_application(self):
        app = await super().get_application()
        app.router.add_post("/api/account/password", server.account_password)
        app.router.add_post("/api/users/{name}", server.users_update)
        app.router.add_delete("/api/users/{name}", server.users_delete)
        return app

    def log_in_as(self, name):
        self.auth.create_user(name, "long-password", "viewer")
        return self.auth.create_session(self.auth.get_user(name))

    async def end(self, method, path, body, token):
        status, text = await self.call(method, path, body, self.engine.settings.public, token)
        self.assertEqual(status, 200, text)

    async def pong(self, socket):
        """The messages up to the answer to a ping: the connection is still there."""
        await socket.send_json({"action": "ping"})
        return await self.read_until(socket, {"type": "pong"})

    async def assert_closed(self, socket):
        self.assertEqual((await socket.receive(timeout=5)).type, WSMsgType.CLOSE)

    async def test_it_closes_however_the_login_ended(self):
        admin = self.log_in("admin")
        self.auth.create_user("vic", "long-password", "viewer")

        async def log_out(token):
            self.auth.drop_session(token)  # as the route does

        async def change_password(_token):
            other = self.auth.create_session(self.auth.get_user("vic"))
            await self.end("POST", "/api/account/password", {"current": "long-password", "password": "long-password"}, other)

        async def reset_password(_token):
            await self.end("POST", "/api/users/vic", {"password": "long-password"}, admin)

        async def remove_user(_token):
            await self.end("DELETE", "/api/users/vic", None, admin)
            self.auth.create_user("vic", "long-password", "viewer")

        for public in self.PUBLIC:
            for way in (log_out, change_password, reset_password, remove_user):
                with self.subTest(public=public, way=way.__name__):
                    token = self.auth.create_session(self.auth.get_user("vic"))
                    socket, _ = await self.open(public, token)
                    await self.engine.hub.close_ended_logins()
                    await self.pong(socket)
                    await way(token)
                    await self.engine.hub.close_ended_logins()
                    await self.assert_closed(socket)


    async def test_it_closes_when_the_login_runs_out(self):
        socket, _ = await self.open("limited", self.log_in("viewer"))
        ends = time.time() + SESSION_TTL
        with mock.patch("asl_rm.auth.time.time", return_value=ends - 60):
            await self.engine.hub.close_ended_logins()
            await self.pong(socket)
        with mock.patch("asl_rm.auth.time.time", return_value=ends + 60):
            await self.engine.hub.close_ended_logins()
            await self.assert_closed(socket)

    async def test_one_opened_without_a_login_stays_open(self):
        for public in ("read", "limited"):
            with self.subTest(public):
                socket, _ = await self.open(public)
                stale, _ = await self.open(public, "a-cookie-from-an-ended-login")
                await self.engine.hub.close_ended_logins()
                await self.engine.hub.tell(socket_messages.TODAY, {"public": public})
                self.assertEqual(await self.pong(socket), ["today", "pong"])
                self.assertEqual(await self.pong(stale), ["today", "pong"])
                await socket.close()
                await stale.close()

    async def test_a_changed_role_or_list_of_nodes_keeps_it_open(self):
        admin, token = self.log_in("admin"), self.log_in("operator")
        socket, _ = await self.open("limited", token)
        for change in ({"nodes": ["1991"]}, {"role": "viewer"}):
            await self.end("POST", "/api/users/operator", change, admin)
            await self.engine.hub.close_ended_logins()
            await self.pong(socket)
        await socket.close()

    async def test_nothing_is_sent_to_it_after_the_check(self):
        for public in self.PUBLIC:
            with self.subTest(public):
                token = self.log_in_as(f"viewer-{public}")
                other, _ = await self.open(public, self.log_in_as(f"other-{public}"))
                socket, _ = await self.open(public, token)
                hub = self.engine.hub
                self.auth.drop_session(token)
                # A message on its way to every socket as the check runs, and one after it.
                await asyncio.gather(hub.close_ended_logins(), hub.tell(socket_messages.NAMES, {"N0CALL": {"name": public}}))
                await hub.tell(socket_messages.STATS, {"node": "1950", "keyed": 1})
                await self.assert_closed(socket)
                self.assertEqual(await self.pong(other), ["names", "stats", "pong"])
                await other.close()

    async def test_the_page_that_comes_back_counts_toward_the_cap(self):
        token = self.log_in("viewer")
        socket, _ = await self.open("limited", token)
        visitors = [(await self.open("limited"))[0] for _ in range(SOCKETS_PER_ADDRESS - 1)]
        self.auth.drop_session(token)
        await self.engine.hub.close_ended_logins()
        await self.assert_closed(socket)
        visitors.append((await self.open("limited", token))[0])
        with self.assertRaises(WSServerHandshakeError) as refused:
            await self.open("limited", token)
        self.assertEqual(refused.exception.status, 429)
        for visitor in visitors:
            await visitor.close()

    async def test_with_none_the_page_that_comes_back_is_refused(self):
        token = self.log_in("viewer")
        socket, _ = await self.open("none", token)
        self.auth.delete_user("viewer")
        await self.engine.hub.close_ended_logins()
        await self.assert_closed(socket)
        with self.assertRaises(WSServerHandshakeError) as refused:
            await self.open("none", token)
        self.assertEqual(refused.exception.status, 401)


class LiveRxLevelTests(HistoryApp, AioHTTPTestCase):
    """The RX level meter (#36) is live activity: limited sends it to everyone, like read."""

    async def test_every_socket_watching_the_repeater_gets_its_rx_level(self):
        sockets = []
        for public, token in (("limited", None), ("read", None), ("limited", self.log_in("viewer"))):
            socket, _replayed = await self.open(public, token)
            sockets.append(socket)
        level = {"type": "rx_level", "node": self.NODE, "data": {"peak": -2.1, "avg": -32.0, "min": -60.0, "max": -12.0, "clips": 0,
                                                                    "floor": -60.0}}
        await self.engine.hub.publish_rx_level(self.NODE, level["data"])
        cleared = {"type": "rx_level", "node": self.NODE, "data": None}
        await self.engine.hub.publish_rx_level(self.NODE, None)
        for socket in sockets:
            self.assertEqual(await socket.receive_json(timeout=5), level)
            self.assertEqual(await socket.receive_json(timeout=5), cleared)
            await socket.close()


class LiveRepeaterHealthTests(HistoryApp, AioHTTPTestCase):
    """Repeaters' health dots (#49) follow the header pill: only pages that may see host figures."""

    HEALTH = {"temp_c": 67.2, "load": [0.88, 0.71, 0.66], "cores": 4, "disk_pct": 61, "uptime": "6 days",
              "levels": {"temp": "warn", "load": "ok", "disk": "ok", "level": "warn"}}

    async def live(self, sockets):
        """The types each socket got from a health dot change, up to a counters update everyone gets."""
        await self.engine.hub.tell(socket_messages.REPEATER_HEALTH, {**self.HEALTH, "disk_pct": 62}, node=self.NODE)
        today = {"type": "today", "data": {"day": "sample"}}
        await self.engine.hub.tell(socket_messages.TODAY, today["data"])
        return [await self.read_until(socket, today) for socket in sockets]

    async def test_not_logged_in_gets_no_dot_with_limited_on_connect_or_later(self):
        await self.engine.hub.tell(socket_messages.REPEATER_HEALTH, self.HEALTH, node=self.NODE)
        anonymous, replayed = await self.open("limited")
        self.assertNotIn("repeater_health", replayed)
        self.assertEqual(await self.live([anonymous]), [["today"]])
        await anonymous.close()
        _, startup = await self.ask("/api/bootstrap", "limited")
        self.assertNotIn("67.2", json.dumps(startup))

    async def test_read_and_logged_in_sockets_get_the_dot(self):
        await self.engine.hub.tell(socket_messages.REPEATER_HEALTH, self.HEALTH, node=self.NODE)
        sockets = []
        for public, token in (("read", None), ("limited", self.log_in("viewer")), ("read", self.log_in("operator"))):
            socket, replayed = await self.open(public, token)
            self.assertIn("repeater_health", replayed, (public, token))
            sockets.append(socket)
        self.assertEqual(await self.live(sockets), [["repeater_health", "today"]] * 3)
        for socket in sockets:
            await socket.close()

    async def test_the_dot_carries_the_summary_only(self):
        await self.engine.hub.tell(socket_messages.REPEATER_HEALTH, self.HEALTH, node=self.NODE)
        self.engine.settings.public = "read"
        socket = await self.client.ws_connect("/ws")
        await socket.send_json({"action": "subscribe", "nodes": [self.NODE]})
        while (message := await socket.receive_json(timeout=5))["type"] != "repeater_health":
            pass
        self.assertEqual(message, {"type": "repeater_health", "node": self.NODE, "data": self.HEALTH})
        await socket.close()


class ScheduleFlagTests(HistoryApp, AioHTTPTestCase):
    """Failure flags (#143) are about running the site: only for those who may control the node."""

    async def get_application(self):
        app = await super().get_application()
        self.engine.schedule = ScheduleStore(Path(self.tmp.name) / "schedule.db")
        self.addCleanup(self.engine.schedule.close)
        return app

    async def live(self, socket, reason):
        """The types the socket got from a new flag, up to a counters update everyone gets."""
        await self.engine.flag_failure(self.NODE, reason, kind=LINK)
        today = {"type": "today", "data": {"day": reason}}
        await self.engine.hub.tell(socket_messages.TODAY, today["data"])
        return await self.read_until(socket, today)

    async def test_only_operators_and_admins_get_flags_on_connect_and_later(self):
        tokens = {role: self.log_in(role) for role in ("viewer", "operator", "admin")}
        await self.engine.flag_failure(self.NODE, "failed", kind=LINK)
        for public in ("read", "limited", "none"):
            for role, token in (("", None), *tokens.items()):
                if public == "none" and token is None:
                    continue  # no live connection at all
                with self.subTest(public=public, role=role):
                    socket, replayed = await self.open(public, token)
                    told = role in ("operator", "admin")
                    self.assertEqual("schedule_flags" in replayed, told)
                    self.assertEqual("schedule_flags" in await self.live(socket, f"{public} {role}"), told)
                    await socket.close()
        _, startup = await self.ask("/api/bootstrap", "limited")
        self.assertNotIn("flags", json.dumps(startup))


class ScheduledLinkNameTests(HistoryApp, AioHTTPTestCase):
    """Scheduled links (#148): which link each one made goes to logged-in users only."""

    async def get_application(self):
        app = await super().get_application()
        app.router.add_get("/api/scheduled-links", scheduled_links_get)
        app.router.add_get("/api/scheduled-links/alerts", scheduled_links_alerts)
        app.router.add_put("/api/scheduled-links/{id}", scheduled_links_edit)
        app.router.add_post("/api/scheduled-links/running/{id}/end", scheduled_link_end_now)
        app.router.add_post("/api/scheduled-links/running/{id}/change-end", scheduled_link_change_end)
        app.router.add_get("/api/scheduled-links/on-now/{hub}", agenda_end_get)
        app.router.add_post("/api/scheduled-links/on-now/{hub}/end", agenda_end_now)
        app.router.add_post("/api/scheduled-links/on-now/{hub}/change-end", agenda_change_end)
        return app

    async def test_only_logged_in_users_get_the_names_on_connect_and_later(self):
        tokens = {role: self.log_in(role) for role in ("viewer", "operator", "admin")}
        for public in ("read", "limited", "none"):
            for role, token in (("", None), *tokens.items()):
                if public == "none" and token is None:
                    continue  # no live connection at all
                with self.subTest(public=public, role=role):
                    socket, replayed = await self.open(public, token)
                    self.assertEqual("link_names" in replayed, token is not None)
                    await self.engine.hub.tell(socket_messages.LINK_NAMES, {self.NODE: {"1981": f"{public} {role}"}})
                    await socket.send_json({"action": "ping"})
                    self.assertEqual("link_names" in await self.read_until(socket, {"type": "pong"}), token is not None)
                    await socket.close()
        _, startup = await self.ask("/api/bootstrap", "limited")
        self.assertNotIn("link", "".join(startup))

    async def test_only_logged_in_users_get_when_they_end_for_as_long_as_the_login_lasts(self):
        # #172: the end, the phase and the latest end ride one message, and no other names them.
        def ends(phase):
            return {self.NODE: {"1981": {"phase": phase, "ends": 1800000000.0, "latest": 1800003600.0}}}

        tokens = {role: self.log_in(role) for role in ("viewer", "operator", "admin")}
        for public in ("read", "limited", "none"):
            for role, token in (("", None), *tokens.items()):
                if public == "none" and token is None:
                    continue  # no live connection at all
                with self.subTest(public=public, role=role):
                    await self.engine.hub.tell(socket_messages.LINK_ENDS, ends("linked"))
                    socket, replayed = await self.open(public, token)
                    self.assertEqual("link_ends" in replayed, token is not None)
                    await self.engine.hub.tell(socket_messages.LINK_ENDS, ends("waiting"))
                    await socket.send_json({"action": "ping"})
                    self.assertEqual(await self.read_until(socket, {"type": "pong"}),
                                     ["link_ends", "pong"] if token else ["pong"])
                    await socket.close()
        for public in ("read", "limited", "none"):
            with self.subTest("the login ends", public=public):
                token = self.auth.create_session(self.auth.get_user("viewer"))
                socket, replayed = await self.open(public, token)
                self.assertIn("link_ends", replayed)
                self.auth.drop_session(token)
                await self.engine.hub.tell(socket_messages.LINK_ENDS, ends(f"leaving {public}"))
                await socket.send_json({"action": "subscribe", "nodes": [self.NODE]})
                await socket.send_json({"action": "ping"})
                self.assertNotIn("link_ends", await self.read_until(socket, {"type": "pong"}))
                await socket.close()

    async def test_with_none_someone_not_logged_in_has_no_live_connection_to_get_them_on(self):
        self.engine.settings.public = "none"
        with self.assertRaises(WSServerHandshakeError):
            await self.client.ws_connect("/ws")

    async def test_the_list_is_for_operators_and_admins(self):
        tokens = {"": None, **{role: self.log_in(role) for role in ("viewer", "operator", "admin")}}
        for public in ("read", "limited", "none"):
            for role, expected in (("", 401), ("viewer", 401), ("operator", 200), ("admin", 200)):
                status, _ = await self.ask("/api/scheduled-links", public, tokens[role])
                self.assertEqual(status, expected, (public, role))

    async def test_ending_one_now_is_for_operators_and_admins(self):  # #360
        run = Run(1, "Sunday Net", self.NODE, "1994", "admin", 1.0, 2.0, LINKED)
        self.engine.scheduled_links.save(run)
        tokens = {"": None, **{role: self.log_in(role) for role in ("viewer", "operator", "admin")}}
        for public in ("read", "limited", "none"):
            self.engine.settings.public = public
            for role, expected in (("", 401), ("viewer", 401), ("operator", 200), ("admin", 200)):
                response = await self.client.post(f"/api/scheduled-links/running/{run.id}/end", json={},
                                                  headers={"Cookie": f"asl-rm={tokens[role]}"} if tokens[role] else {})
                said = await response.text()
                self.assertEqual((response.status, "Sunday Net" in said), (expected, expected == 200), (public, role, said))

    async def test_changing_when_one_ends_is_for_operators_and_admins(self):  # #366
        run = Run(1, "Sunday Net", self.NODE, "1994", "admin", 1.0, 2.0, LINKED)
        self.engine.scheduled_links.save(run)
        tokens = {"": None, **{role: self.log_in(role) for role in ("viewer", "operator", "admin")}}
        for public in ("read", "limited", "none"):
            self.engine.settings.public = public
            for role, expected in (("", 401), ("viewer", 401), ("operator", 200), ("admin", 200)):
                before = self.engine.scheduled_links.runs()[0].ends
                response = await self.client.post(f"/api/scheduled-links/running/{run.id}/change-end", json={"minutes": 15},
                                                  headers={"Cookie": f"asl-rm={tokens[role]}"} if tokens[role] else {})
                said, changed = await response.text(), self.engine.scheduled_links.runs()[0].ends != before
                self.assertEqual((response.status, "Sunday Net" in said, changed), (expected, expected == 200, expected == 200),
                                 (public, role, said))

    async def test_whether_one_is_running_is_asked_of_operators_only_as_they_edit_it(self):  # #368
        store = self.engine.scheduled_links
        net = {"name": "Sunday Net", "node": self.NODE, "target": "1994", "start": "19:45", "days": [6]}
        store.add(ScheduledLink(**net, end="21:00", owner="admin"), time.time())
        store.save(Run(1, "Sunday Net", self.NODE, "1994", "admin", 1.0, 2.0, LINKED))
        tokens = {"": None, **{role: self.log_in(role) for role in ("viewer", "operator", "admin")}}
        for public in ("read", "limited", "none"):
            self.engine.settings.public = public
            for role, expected in (("", 401), ("viewer", 401), ("operator", 200), ("admin", 200)):
                for running in ("ask", 1):
                    if running == 1 and expected == 200:
                        continue  # that one saves it
                    response = await self.client.put("/api/scheduled-links/1", json={**net, "end": "20:30", "running": running},
                                                     headers={"Cookie": f"asl-rm={tokens[role]}"} if tokens[role] else {})
                    said = await response.text()
                    self.assertEqual((response.status, "is running now" in said), (expected, expected == 200), (public, role, said))
                    self.assertEqual((store.get(1).end, store.runs()[0].ends), ("21:00", 2.0))

    async def test_whether_the_agenda_offers_end_now_and_its_use_are_for_operators_and_admins(self):  # #361
        self.engine.scheduled_links.save(Run(1, "Sunday Net", self.NODE, "1994", "admin", 1.0, 2.0, LINKED))
        [hub] = {self.NODE, "1994"} & set(self.engine.verbs.hubs)
        tokens = {"": None, **{role: self.log_in(role) for role in ("viewer", "operator", "admin")}}
        for public in ("read", "limited", "none"):
            self.engine.settings.public = public
            for role, expected in (("", 401), ("viewer", 401), ("operator", 200), ("admin", 200)):
                cookie = {"Cookie": f"asl-rm={tokens[role]}"} if tokens[role] else {}
                path = f"/api/scheduled-links/on-now/{hub}"
                for response in (await self.client.get(path, headers=cookie),
                                 await self.client.post(f"{path}/end", json={}, headers=cookie)):
                    said = await response.text()
                    self.assertEqual((response.status, "Sunday Net" in said), (expected, expected == 200), (public, role, said))

    async def test_changing_when_what_is_on_now_ends_is_for_operators_and_admins(self):  # #367
        run = Run(1, "Sunday Net", self.NODE, "1994", "admin", 1.0, 2.0, LINKED)
        self.engine.scheduled_links.save(run)
        [hub] = {self.NODE, "1994"} & set(self.engine.verbs.hubs)
        tokens = {"": None, **{role: self.log_in(role) for role in ("viewer", "operator", "admin")}}
        for public in ("read", "limited", "none"):
            self.engine.settings.public = public
            for role, expected in (("", 401), ("viewer", 401), ("operator", 200), ("admin", 200)):
                before = self.engine.scheduled_links.runs()[0].ends
                for body in ({}, {"minutes": 15, "shown": [[run.id, before]]}):  # what the form is to say, then a pick
                    response = await self.client.post(f"/api/scheduled-links/on-now/{hub}/change-end", json=body,
                                                      headers={"Cookie": f"asl-rm={tokens[role]}"} if tokens[role] else {})
                    said, changed = await response.text(), self.engine.scheduled_links.runs()[0].ends != before
                    self.assertEqual((response.status, "Sunday Net" in said, changed),
                                     (expected, expected == 200, expected == 200 and "shown" in body), (public, role, said))

    async def test_what_the_alerts_say_is_for_who_may_play_on_the_node(self):  # #201
        self.engine.settings.on_air[self.NODE] = wording.OnAir("Made-up Club", "N0MUC")
        tokens = {"": None, **{role: self.log_in(role) for role in ("viewer", "operator", "admin")}}
        for public in ("read", "limited", "none"):
            for role, expected in (("", 401), ("viewer", 401), ("operator", 200), ("admin", 200)):
                status, data = await self.ask(f"/api/scheduled-links/alerts?node={self.NODE}", public, tokens[role])
                self.assertEqual((status, "N0MUC" in json.dumps(data)), (expected, expected == 200), (public, role))
        for public in ("read", "limited"):
            _, startup = await self.ask("/api/bootstrap", public)
            self.assertNotIn("N0MUC", json.dumps(startup))


class NextScheduledLinkTests(HistoryApp, AioHTTPTestCase):
    """Each hub's next scheduled link (#150): its name and start time are for everyone who may watch the
    network, and nothing else about it leaves the site."""

    HUB = "1994"
    ROUTES = ("/api/bootstrap", "/api/health", "/api/heard", "/api/stats", "/api/scheduled-links")
    # What tells of the link below beyond its name and start: its owner, target and end, and how its last run went.
    SECRETS = ("netcontrol", "1981", "21:07", "linked until")

    async def get_application(self):
        app = await super().get_application()
        app.router.add_get("/api/scheduled-links", scheduled_links_get)
        app.router.add_get("/api/health", health)
        app.router.add_get("/api/heard", heard)
        app.router.add_get("/api/stats", stats_page)
        store = self.engine.scheduled_links
        now = time.time()
        store.add(ScheduledLink("Evening Net", self.HUB, "1981", "19:45", "21:07", list(range(7)), "netcontrol"), now)
        store.report(1, now, "linked until 21:07")
        await self.engine.publish_next_links()
        return app

    async def replayed(self, public, token=None):
        """Every message a page gets as it opens, and after a start passes."""
        self.engine.settings.public = public
        socket = await self.client.ws_connect("/ws", headers={"Cookie": f"asl-rm={token}"} if token else {})
        await socket.send_json({"action": "subscribe", "nodes": [self.HUB]})
        messages = await self.messages(socket)
        tomorrow = time.time() + 86400
        with mock.patch.object(self.engine, "clock", lambda: tomorrow):
            await self.engine.publish_next_links()
        await self.engine.publish_next_links()
        messages += await self.messages(socket)
        await socket.close()
        return messages

    async def messages(self, socket):
        await socket.send_json({"action": "ping"})
        found = []
        while (message := await socket.receive_json(timeout=5))["type"] != "pong":
            found.append(message)
        return found

    async def test_not_logged_in_gets_the_name_and_start_time_and_nothing_else(self):
        tokens = {"": None, "viewer": self.log_in("viewer")}  # a viewer's message is the same one
        for public in ("read", "limited"):
            for role, token in tokens.items():
                with self.subTest(public=public, role=role):
                    messages = await self.replayed(public, token)
                    told = [message["data"] for message in messages if message["type"] == "next_links"]
                    self.assertEqual(len(told), 3)  # as it opens, and after each change
                    for data in told:
                        self.assertEqual(list(data), [self.HUB])
                        self.assertEqual(set(data[self.HUB]), {"name", "start"})
                        self.assertEqual(data[self.HUB]["name"], "Evening Net")
                        self.assertRegex(data[self.HUB]["start"], r"^\w{3} \w{3} \d+, 19:45( \S+)?$")
                    # hub_schedule tells the end time (#268), which "21:07" now reads the same as; its own test checks the rest
                    others = [message for message in messages if message["type"] != "hub_schedule"]
                    for secret in self.SECRETS:
                        self.assertNotIn(secret, without_clock(others))

    async def test_no_route_tells_someone_not_logged_in_of_any(self):
        # Made-up figures: the machine's own, such as an uptime of 519813.44 s, can have a secret's digits in them.
        figures = mock.patch.object(server, "_host_facts", return_value={"uptime": 3600.0, "cores": 4})
        for public in ("read", "limited", "none"):
            for path in self.ROUTES:
                with self.subTest(public=public, path=path), figures:
                    _, text = await self.call("GET", path, None, public)
                    for secret in ("Evening Net", *self.SECRETS):
                        self.assertNotIn(secret, text)

    async def test_with_none_someone_not_logged_in_has_no_live_connection(self):
        self.engine.settings.public = "none"
        with self.assertRaises(WSServerHandshakeError):
            await self.client.ws_connect("/ws")


class HubScheduleTests(HistoryApp, AioHTTPTestCase):
    """Each hub box's schedule line (#268) and its week's agenda (#269): what is on now
    and every start in the week, names and times only, for everyone who may watch the network; never who set it up, its
    id, its nodes beyond the hub or how its runs went."""

    HUB = "1994"
    NOW = {"name", "ends", "ends_label", "waiting"}
    ENTRY = {"name", "start", "start_label", "day", "start_clock", "ends", "ends_label", "once"}
    SECRETS = ("netcontrol", "linked until", "latest", "rule", "owner", "target", "node", "link")

    async def get_application(self):
        app = await super().get_application()
        store = self.engine.scheduled_links
        now = time.time()
        store.add(ScheduledLink("Evening Net", self.HUB, "1981", "19:45", "21:07", list(range(7)), "netcontrol"), now)
        store.report(1, now, "linked until 21:07")
        joining = store.add(ScheduledLink("Ridge Net", "1990", self.HUB, "00:00", "23:59", list(range(7)), "netcontrol"), now)
        store.begin(joining, Run(joining.id, "Ridge Net", "1990", self.HUB, "netcontrol", now, now + 3600, phase=LINKED))
        store.set_enabled(joining.id, False, now)  # its run goes on; only Evening Net is up next, whatever the time
        # A repeater's own line (#284) to an outside node, which the store takes as a restore would.
        store.add(ScheduledLink("Mesa Net", "1991", "1981", "06:00", "06:30", list(range(7)), "netcontrol"), now)
        await self.engine.publish_next_links()
        return app

    async def told(self, public, token=None):
        """Every ``hub_schedule`` message a page gets as it opens, and after a change."""
        self.engine.settings.public = public
        socket = await self.client.ws_connect("/ws", headers={"Cookie": f"asl-rm={token}"} if token else {})
        await socket.send_json({"action": "subscribe", "nodes": [self.HUB]})
        messages = await self.messages(socket)
        self.engine.scheduled_links.set_enabled(1, False, time.time())
        await self.engine.publish_next_links()
        self.engine.scheduled_links.set_enabled(1, True, time.time())
        await self.engine.publish_next_links()
        messages += await self.messages(socket)
        await socket.close()
        return [message for message in messages if message["type"] == "hub_schedule"]

    async def messages(self, socket):
        await socket.send_json({"action": "ping"})
        found = []
        while (message := await socket.receive_json(timeout=5))["type"] != "pong":
            found.append(message)
        return found

    async def test_everyone_who_may_watch_gets_names_and_times_and_nothing_else(self):
        tokens = {"": None, "viewer": self.log_in("viewer")}  # a viewer's message is the same one
        for public in ("read", "limited"):
            for role, token in tokens.items():
                with self.subTest(public=public, role=role):
                    told = await self.told(public, token)
                    self.assertEqual(len(told), 3)  # as it opens, and after each change
                    for message in told:
                        self.assertEqual(list(message["data"]), [self.HUB])  # no node beyond the hub
                        line = message["data"][self.HUB]
                        self.assertEqual((set(line["now"]), line["now"]["name"]), (self.NOW, "Ridge Net"))
                        for entry in line["upcoming"]:
                            self.assertEqual(set(entry), self.ENTRY)
                        for secret in self.SECRETS:
                            self.assertNotIn(secret, json.dumps(line["now"]) + json.dumps(line["upcoming"]))
                    # The week's, a day each (7 of them, give or take an hour the clocks change), paused in between.
                    days = [[entry["day"] for entry in message["data"][self.HUB]["upcoming"]] for message in told]
                    self.assertEqual([len(week) > 5 and len(set(week)) == len(week) for week in days], [True, False, True])
                    self.assertEqual({entry["name"] for message in told for entry in message["data"][self.HUB]["upcoming"]},
                                     {"Evening Net"})

    async def test_a_repeaters_own_line_tells_names_times_and_the_hub_it_goes_into_never_an_outside_node(self):
        tokens = {"": None, "viewer": self.log_in("viewer")}
        for public in ("read", "limited"):
            for role, token in tokens.items():
                with self.subTest(public=public, role=role):
                    told = await self.told(public, token)
                    self.assertEqual(len(told), 3)
                    for message in told:
                        nodes = message["nodes"]
                        self.assertEqual(sorted(nodes), ["1990", "1991"])  # the nodes each link moves, never the hub's
                        self.assertEqual(set(nodes["1990"]["now"]), {"name", "into", "ends", "ends_label", "waiting"})
                        self.assertEqual((nodes["1990"]["now"]["name"], nodes["1990"]["now"]["into"], nodes["1990"]["next"]),
                                         ("Ridge Net", self.HUB, None))
                        self.assertEqual((nodes["1991"]["now"], set(nodes["1991"]["next"])),
                                         (None, {"name", "into", "start", "start_label"}))
                        self.assertEqual((nodes["1991"]["next"]["name"], nodes["1991"]["next"]["into"]), ("Mesa Net", None))
                        for secret in (*self.SECRETS, "1981"):
                            self.assertNotIn(secret, without_clock(nodes))

    async def test_a_bridges_scheduled_link_is_on_the_line_of_the_hub_it_goes_into_without_the_bridge(self):
        bridge = "1988"  # the hub demo's, whose nodes this site has (#320)
        self.engine.scheduled_links.add(ScheduledLink("Bridge Net", bridge, self.HUB, "19:45", "21:07", list(range(7)),
                                                      "netcontrol"), time.time())
        for public, token in (("read", None), ("limited", None), ("limited", self.log_in("viewer"))):
            with self.subTest(public=public, logged_in=bool(token)):
                message = (await self.told(public, token))[-1]
                self.assertIn("Bridge Net", {entry["name"] for entry in message["data"][self.HUB]["upcoming"]})
                self.assertEqual(sorted(message["nodes"]), ["1990", "1991"])
                self.assertNotIn(bridge, without_clock(message))

    async def test_with_none_it_takes_a_login(self):
        with self.assertRaises(WSServerHandshakeError):
            await self.told("none")
        self.assertEqual(len(await self.told("none", self.log_in("viewer"))), 3)

    async def test_a_public_value_this_does_not_know_tells_only_people_who_are_logged_in(self):
        self.assertEqual(await self.told("members"), [])
        self.assertEqual(len(await self.told("members", self.log_in("viewer"))), 3)

    async def test_with_the_map_off_nobody_gets_it(self):
        self.engine.settings.network_map = "no"
        for public in ("read", "limited"):
            self.assertEqual(await self.told(public), [], public)


class RunSummaryTests(HistoryApp, AioHTTPTestCase):
    """What was heard during a scheduled link's runs (#152) is for logged-in users only, wherever the
    rest of the Stats page is open."""

    NAME = "Members' Net"

    async def get_application(self):
        app = await super().get_application()
        data = Path(self.tmp.name)
        self.engine.history = HistoryStore(data / "history.db")
        self.engine.totals = TotalsStore(data / "totals.db")
        self.addCleanup(self.engine.history.close)
        self.addCleanup(self.engine.totals.close)
        self.engine.daily = self.engine._daily(self.engine.totals)
        self.engine.run_summaries = self.engine._summaries()
        now = time.time()
        self.engine.totals.run_summaries.save(Summary(
            1, 1, self.NAME, "1993", "1981", now - 60, now, now - 60, now, now, COUNTED, repeaters={self.NODE: Keyed(3, 1, 20.0)}))
        # Every page and every answer the site has.
        known = {route.resource.canonical for route in app.router.routes()}
        self.paths = []
        for route in server.create_app(self.engine).router.routes():
            path = route.resource.canonical
            if route.method == "GET" and path.startswith("/api/") and "{" not in path:
                self.paths.append(path)
                if path not in known:
                    app.router.add_get(path, route.handler)
        return app

    async def test_only_logged_in_users_get_the_runs(self):
        tokens = {"": None, **{role: self.log_in(role) for role in ("viewer", "operator", "admin")}}
        for public in ("read", "limited", "none"):
            for role, token in tokens.items():
                with self.subTest(public=public, role=role):
                    status, body = await self.ask("/api/stats?period=day", public, token)
                    self.assertEqual(status, 401 if public == "none" and not role else 200)
                    if role:
                        self.assertEqual([(run["name"], run["repeaters"][0]["keyups"]) for run in body["runs"]], [(self.NAME, 3)])
                    else:
                        self.assertNotIn("runs", body)

    async def test_no_answer_says_anything_of_them_to_someone_not_logged_in(self):
        self.assertIn("/api/stats", self.paths)
        for public in ("read", "limited", "none"):
            for path in self.paths:
                status, body = await self.call("GET", path, None, public)
                self.assertNotIn(self.NAME, body, (public, path, status))
                self.assertNotIn("run_summ", body, (public, path, status))

    async def test_no_socket_message_says_anything_of_them_to_anyone(self):
        for public, token in (("read", None), ("limited", None), ("limited", self.log_in("admin"))):
            with self.subTest(public=public, logged_in=token is not None):
                before, _ = await self.open(public, token)
                # A run ends with the page open, and another page opens after it.
                self.engine.totals.run_summaries.save(Summary(2, 1, self.NAME, "1993", "1981", 1, 2, 1, 2))
                await self.engine._runs_changed()
                await self.engine._publish_today(time.time())
                after, _ = await self.open(public, token)
                for socket in (before, after):
                    await socket.send_json({"action": "subscribe", "nodes": [self.NODE]})
                    await socket.send_json({"action": "ping"})
                    while (message := await socket.receive_json(timeout=5))["type"] != "pong":
                        self.assertNotIn(self.NAME, json.dumps(message))
                        self.assertNotIn("runs", message["data"] if isinstance(message.get("data"), dict) else {})
                    await socket.close()


class SavedMessageTests(HistoryApp, AioHTTPTestCase):
    """Saved messages and their wording (#192): for operators and admins, under every public value."""

    WORDING = "The net is at eight."

    async def get_application(self):
        app = await super().get_application()
        self.messages = MessageStore(Path(self.tmp.name) / "messages.db")
        self.messages.put(Message("announcements/net", "Net tonight", self.WORDING, "en_US-amy-low"))
        self.engine.message_store, self.engine.messages = self.messages, Messages(
            self.messages, self.engine.sounds, MessageSchedules(self.engine))
        self.engine.settings.sounds_uploads = True
        app.router.add_get("/api/sounds", server.sounds_get)
        app.router.add_post("/api/sounds/save", server.sounds_save)
        app.router.add_post("/api/sounds/upload", server.sounds_upload)
        app.router.add_post("/api/sounds/delete", server.sounds_delete)
        app.router.add_post("/api/sounds/play", server.sounds_play)
        app.router.add_post("/api/sounds/speak", server.sounds_speak)
        messages_api.add_routes(app)
        repeater_announce_api.add_routes(app)
        message_schedule_api.add_routes(app)  # #195
        self.engine.schedule = ScheduleStore(Path(self.tmp.name) / "schedule.db")
        self.job = self.engine.schedule.add(Job(node="1993", action="play", at="19:00", days=[2], owner="op", sound="announcements/net"))
        self.monthly = self.engine.schedule.add(Job(node="1993", action="play", at="19:00", days=[], monthly=Monthly(day=15), owner="op",
                                                    sound="announcements/net"))
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.messages.close()

    async def test_only_operators_and_admins_get_them_and_may_change_them(self):
        for role in ("operator", "admin"):
            status, body = await self.call("GET", "/api/sounds", None, "limited", self.log_in(role))
            self.assertEqual((status, self.WORDING in body), (200, True), role)
        for public, token in (("read", None), ("limited", None), ("none", None), ("limited", self.log_in("viewer"))):
            with self.subTest(public=public, logged_in=token is not None):
                for method, path, body in (("GET", "/api/sounds", None), ("GET", "/api/bootstrap", None),
                                           ("GET", "/api/sounds/repeater?node=1990", None),  # #154
                                           ("POST", "/api/sounds/edit", {"name": "announcements/net", "title": "x"}),
                                           ("POST", "/api/sounds/save", {"title": "x", "text": "x"}), ("POST", "/api/sounds/upload", {}),
                                           ("POST", "/api/sounds/delete", {"name": "announcements/net"}), *self.schedule_calls()):
                    status, answer = await self.call(method, path, body, public, token)
                    self.assertIn(status, (200,) if path == "/api/bootstrap" else (401, 403), path)
                    for told in (self.WORDING, "Net tonight", "messages", "Wed at 19:00", "15th of the month", "schedules"):
                        self.assertNotIn(told, answer, path)
        self.assertEqual([message.title for message in self.messages.messages()], ["Net tonight"])
        self.assertEqual([(job.id, job.enabled) for job in self.engine.schedule.jobs()], [(self.job.id, True), (self.monthly.id, True)])

    def schedule_calls(self):
        when = {"node": "1993", "name": "announcements/net", "times": ["19:00"], "days": [2]}
        monthly = {**when, "days": [], "monthly": {"day": 15, "before": 1}}  # #196
        return (("GET", "/api/message-schedules?node=1993", None), ("POST", "/api/message-schedules", when),
                ("POST", "/api/message-schedules/preview", when), ("POST", "/api/message-schedules", monthly),
                ("POST", "/api/message-schedules/preview", monthly), ("POST", f"/api/message-schedules/{self.job.id}", {"enabled": False}),
                ("DELETE", f"/api/message-schedules/{self.job.id}", None))

    async def test_only_operators_and_admins_get_coming_up_and_the_flag_of_one_that_failed(self):
        failed = {"1993": "late"}
        await self.engine.flag_failure("1993", "late", kind=MESSAGE)
        tokens = {role: self.log_in(role) for role in ("operator", "admin", "viewer")}
        for role in ("operator", "admin"):
            status, body = await self.call("GET", "/api/message-schedules?node=1993", None, "limited", tokens[role])
            self.assertEqual((status, "Wed at 19:00" in body, "15th of the month at 19:00" in body), (200, True, True), role)
        for public, role, got in (("limited", "operator", [failed]), ("limited", "viewer", []), ("limited", None, []), ("read", None, [])):
            self.engine.settings.public = public
            socket = await self.client.ws_connect("/ws", headers={"Cookie": f"asl-rm={tokens[role]}"} if role else {})
            await socket.send_json({"action": "subscribe", "nodes": ["1993"]})
            await socket.send_json({"action": "ping"})
            flags = []
            while (message := await socket.receive_json(timeout=5))["type"] != "pong":
                if message["type"] == "schedule_flags":
                    flags.append({node: flag["reason"] for node, flag in message["data"].items()})
            self.assertEqual(flags, got, (public, role))
            await socket.close()

    async def test_only_operators_and_admins_get_a_message_with_blanks_and_what_was_filled_in(self):
        # #197
        name, words, hidden = "announcements/event", {"event": "Club meeting"}, ("{event}", "Club meeting", "announcements/event")
        self.messages.put(Message(name, "Event", "{event} is tonight.", "en_US-amy-low"))
        job = self.engine.schedule.add(Job(node="1993", action="play", at="19:00", days=[2], owner="op", sound=name, words=words))
        await self.engine.flag_failure("1993", "Play sound announcements/event: failed", kind=MESSAGE)
        status, told = await self.call("GET", "/api/sounds", None, "limited", self.log_in("operator"))
        self.assertEqual((status, all(value in told for value in hidden)), (200, True), told)
        calls = (("GET", "/api/bootstrap", None), ("GET", "/api/sounds", None), ("GET", "/api/message-schedules?node=1993", None),
                 ("POST", "/api/sounds/play", {"node": "1993", "name": name, "words": words}),
                 ("POST", "/api/sounds/speak", {"node": "1993", "text": "{event}", "words": words}),
                 ("POST", f"/api/message-schedules/{job.id}", {"enabled": True}))
        for public, token in (("read", None), ("limited", None), ("none", None), ("limited", self.log_in("viewer"))):
            answers = []
            for method, path, body in calls:
                status, answer = await self.call(method, path, body, public, token)
                self.assertIn(status, (200,) if path == "/api/bootstrap" else (401, 403), (public, path))
                answers.append(answer)
            if public != "none":
                socket, replay = await self.open(public, token)
                await socket.close()
                answers.append(json.dumps(replay))
            for value in hidden:
                for answer in answers:
                    self.assertNotIn(value, answer, public)

    async def test_only_operators_and_admins_get_the_nodes_club_names_callsigns_and_templates(self):
        # #194. They aren't in NodeInfo, all of which the startup data sends to everyone.
        self.engine.settings.on_air["1993"] = wording.OnAir("A Club Name", "N0CLB", "This is {callsign}.")
        hidden = ("A Club Name", "N0CLB", "This is {callsign}.", "wording")
        _, told = await self.call("GET", "/api/sounds", None, "limited", self.log_in("operator"))
        self.assertTrue(all(value in told for value in hidden), told)
        for public, token in (("read", None), ("limited", None), ("none", None), ("limited", self.log_in("viewer"))):
            answers = [(await self.call("GET", path, None, public, token))[1] for path in ("/api/bootstrap", "/api/sounds")]
            if public != "none":
                socket, replay = await self.open(public, token)
                await socket.close()
                answers.append(json.dumps(replay))
            for value in hidden:
                for answer in answers:
                    self.assertNotIn(value, answer, public)


class CallsignNameTests(HistoryApp, AioHTTPTestCase):
    """Callsign names (#97) are about people: limited never sends them to someone not logged in, on
    connect or later, and they never ride the startup data or Last heard. The names here come from the cache."""

    HUB, APP, OUTSIDE = "1993", "N0APP", "1981"
    NODE = HUB
    NAME = {"name": "Jane Q Doe", "place": "Ridge Town UT"}

    def settings(self):
        settings = super().settings()
        settings.callsign_lookup = "callook"
        return settings

    async def get_application(self):
        # Nothing is asked of callook here, and if it were, nothing answers.
        with mock.patch("asl_rm.callsigns.CALLOOK_URL", "http://127.0.0.1:9/{call}/json"):
            app = await super().get_application()
        self.engine.callsigns.cache.put(self.APP, self.NAME["name"], self.NAME["place"], time.time())
        self.engine.directory.rows = {self.OUTSIDE: {"call": self.APP, "desc": "", "location": ""}}
        quiet = {"node": "", "desc": "", "state": "ESTABLISHED", "ptt": False, "since_key": -1, "since_unkey": -1}
        self.links = [self.APP]

        async def answer(node_id):
            conns = [{**quiet, "node": link} for link in self.links] if node_id == self.HUB else []
            return {"node": node_id, "online": True, "rx_keyed": False, "conns": conns}

        self.engine._poll_node = answer
        await self.engine.start_callsign_names()
        app.router.add_get("/api/heard", heard)
        return app

    async def asyncTearDown(self):
        await self.engine.callsigns.close()
        await super().asyncTearDown()

    async def names(self, socket):
        while (message := await socket.receive_json(timeout=5))["type"] != "names":
            pass
        return message["data"]

    async def test_not_logged_in_gets_no_names_with_limited_on_connect_or_later(self):
        reader, _ = await self.open("read")
        await self.engine._poll_group([self.HUB], {self.HUB})
        self.assertEqual(await self.names(reader), {self.APP: self.NAME})
        anonymous, replayed = await self.open("limited")
        self.assertNotIn("names", replayed)
        # A node whose owner has the same call: a name published later.
        self.links = [self.APP, self.OUTSIDE]
        await self.engine._poll_group([self.HUB], {self.HUB})
        self.assertEqual(await self.names(reader), {self.OUTSIDE: self.NAME})
        await anonymous.send_json({"action": "ping"})
        self.assertNotIn("names", await self.read_until(anonymous, {"type": "pong"}))
        for path in ("/api/bootstrap", f"/api/heard?nodes={self.HUB}"):
            self.assertNotIn("Doe", (await self.call("GET", path, None, "limited"))[1], path)
        for socket in (reader, anonymous):
            await socket.close()

    async def test_names_looked_up_at_start_from_last_heard_stay_hidden_too(self):
        history = HistoryStore(Path(self.tmp.name) / "history.db")
        self.addCleanup(history.close)
        now = time.time()
        history.add(Keyup(node=self.HUB, source=self.APP, desc="", started=now - 60, ended=now - 50))
        self.engine.history = history
        self.engine.settings.history_enabled = True
        reader, _ = await self.open("read")
        anonymous, _ = await self.open("limited")
        await self.engine.start_callsign_names()
        self.assertEqual(await self.names(reader), {self.APP: self.NAME})
        await anonymous.send_json({"action": "ping"})
        self.assertNotIn("names", await self.read_until(anonymous, {"type": "pong"}))
        late, replayed = await self.open("limited")
        self.assertNotIn("names", replayed)
        for socket in (reader, anonymous, late):
            await socket.close()

    async def test_read_and_logged_in_sockets_get_the_names(self):
        await self.engine._poll_group([self.HUB], {self.HUB})
        for _ in range(500):
            if self.engine.hub.names:
                break
            await asyncio.sleep(0.01)
        for public, token in (("read", None), ("limited", self.log_in("viewer")), ("limited", self.log_in("operator"))):
            socket, replayed = await self.open(public, token)
            self.assertIn("names", replayed, (public, token))
            await socket.close()


class LiveLastOverTests(SiteApp, AioHTTPTestCase):
    """A hub link's last key-up (#73) is live activity, as open as Last heard: limited sends it to everyone."""

    HUB, OUTSIDE = "1993", "1981"

    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        data = Path(self.tmp.name)
        settings = self.settings()
        settings.demo = False
        settings.data_dir = data
        settings.sessions_enabled = False
        self.auth = AuthStore(data / "asl-rm.db")
        self.history = HistoryStore(data / "history.db")
        self.engine = Engine(settings, auth=self.auth, directory=NodeDirectory(data / "astdb.txt", data / "private.txt", "", 15),
                             history=self.history)
        quiet = {"node": self.OUTSIDE, "desc": "", "state": "ESTABLISHED", "ptt": False, "since_key": -1, "since_unkey": -1}

        async def answer(node_id):
            return {"node": node_id, "online": True, "rx_keyed": False, "conns": [quiet] if node_id == self.HUB else []}

        self.engine._poll_node = answer
        app = web.Application(middlewares=[forwarded, headers, guard])
        app["engine"] = self.engine
        app.router.add_get("/ws", websocket)
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.history.close()

    async def test_not_logged_in_gets_the_last_key_up_with_limited(self):
        self.history.add(Keyup(node=self.HUB, source=self.OUTSIDE, desc="", started=5996.0, ended=6000.0))
        await self.engine._poll_group([self.HUB], {self.HUB})
        for public in ("limited", "read"):
            self.engine.settings.public = public
            socket = await self.client.ws_connect("/ws")
            await socket.send_json({"action": "subscribe", "nodes": [self.HUB]})
            while (message := await socket.receive_json(timeout=5))["type"] != "network_view":
                pass
            self.assertEqual(message["data"]["last_keyup"][self.HUB], {self.OUTSIDE: 6000.0}, public)
            await socket.close()


class OnAirTests(SiteApp, AioHTTPTestCase):
    """Each repeater's TX time on its tile (#68) is live activity: limited sends it to everyone."""

    REPEATER = "1990"

    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        data = Path(self.tmp.name)
        settings = self.settings()
        settings.demo = False
        settings.data_dir = data
        settings.sessions_enabled = False
        self.auth = AuthStore(data / "asl-rm.db")
        self.totals = TotalsStore(data / "totals.db")
        self.engine = Engine(settings, auth=self.auth, directory=NodeDirectory(data / "astdb.txt", data / "private.txt", "", 15),
                             totals=self.totals)
        app = web.Application(middlewares=[forwarded, headers, guard])
        app["engine"] = self.engine
        app.router.add_get("/api/bootstrap", bootstrap)
        app.router.add_get("/ws", websocket)
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.totals.close()

    async def air(self, *readings):
        """app_rpt readings of the repeater's TX time today, a second apart up to now, then the minute's flush."""
        now = time.time()
        for index, seconds in enumerate(readings):
            self.engine.daily.observe_air(self.REPEATER, TxCounters(seconds, seconds), now - (len(readings) - 1 - index))
        await self.engine._flush_totals(force=True)

    async def test_not_logged_in_gets_on_air_with_limited_in_startup_data_on_connect_and_later(self):
        await self.air(600.0, 642.5)
        _, startup = await self.ask("/api/bootstrap", "limited")
        self.assertEqual(startup["today"]["nodes"][self.REPEATER]["tx_seconds"], 42.5)
        self.engine.settings.public = "limited"
        socket = await self.client.ws_connect("/ws")
        await socket.send_json({"action": "subscribe", "nodes": [self.REPEATER]})
        while (message := await socket.receive_json(timeout=5))["type"] != "today":
            pass
        self.assertEqual(message["data"]["nodes"][self.REPEATER]["tx_seconds"], 42.5)
        await self.air(652.5)
        while (message := await socket.receive_json(timeout=5))["type"] != "today":
            pass
        self.assertEqual(message["data"]["nodes"][self.REPEATER]["tx_seconds"], 52.5)
        await socket.close()


class QsoLengthTests(SiteApp, AioHTTPTestCase):
    """QSO lengths (#145) are a hub's activity like its QSO count: limited sends them to everyone."""

    HUB, RIDGE = "1993", "1990"

    async def get_application(self):
        app = await super().get_application()
        self.totals = TotalsStore(Path(self.tmp.name) / "totals.db")
        self.engine.settings.timezone = "UTC"
        self.engine.daily = self.engine._daily(self.totals)
        app.router.add_get("/api/stats", stats_page)
        app.router.add_get("/ws", websocket)
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.totals.close()

    async def test_not_logged_in_gets_the_qso_lengths_with_limited(self):
        # Midday UTC, the totals' zone here; the hub demo's QSOs end after 15 s of quiet.
        now = (time.time() // 86400) * 86400 + 12 * 3600
        start = now - 41 * 60
        keyups = [Keyup(node=self.RIDGE, source="local", desc="", started=start + offset, ended=start + offset + 5).as_dict()
                  for offset in range(0, 40 * 60, 10)]
        self.engine.daily.count([], [{**item, "hubs": [self.HUB], "kerchunk": False} for item in keyups])
        await self.engine._publish_today(now)
        with mock.patch("time.time", return_value=now):
            status, reply = await self.ask("/api/stats?period=day", "limited")
        self.assertEqual(status, 200, reply)
        lengths = {"qsos": 1, "qso_longest_seconds": 2395, "qso_typical_seconds": 2395}
        self.assertEqual({key: reply["current"]["total"][self.HUB][key] for key in lengths}, lengths)
        # Every QSO for the timeline (#234): when each started and how long it ran, nothing about who
        # talked, under read as under limited.
        with mock.patch("time.time", return_value=now):
            _, read = await self.ask("/api/stats?period=day", "read")
        for body in (reply, read):
            self.assertEqual([(set(item), item["seconds"]) for item in body["qso_list"][self.HUB]],
                             [({"started", "seconds"}, 2395)])
            self.assertIs(body["qso_list_cut"], False)
        with mock.patch("time.time", return_value=now):
            _, startup = await self.ask("/api/bootstrap", "limited")
        self.assertEqual({key: startup["today"]["nodes"][self.HUB][key] for key in lengths}, lengths)
        socket = await self.client.ws_connect("/ws")
        await socket.send_json({"action": "subscribe", "nodes": [self.HUB]})
        while (message := await socket.receive_json(timeout=5))["type"] != "today":
            pass
        self.assertEqual({key: message["data"]["nodes"][self.HUB][key] for key in lengths}, lengths)
        await socket.close()

    async def test_not_logged_in_gets_the_year_heatmap_and_the_busiest_time_with_limited(self):
        # #237: QSO minutes by weekday and hour, and when the hubs were busiest, under read as under
        # limited. Half an hour of QSO from 11 AM today, UTC here.
        now = (time.time() // 86400) * 86400 + 12 * 3600
        start = now - 3600
        keyups = [Keyup(node=self.RIDGE, source="local", desc="", started=start + offset, ended=start + offset + 5).as_dict()
                  for offset in range(0, 30 * 60, 10)]
        self.engine.daily.count([], [{**item, "hubs": [self.HUB], "kerchunk": False} for item in keyups])
        weekday = time.gmtime(now).tm_wday
        for public in ("limited", "read"):
            with mock.patch("time.time", return_value=now):
                _, year = await self.ask("/api/stats?period=year", public)
                _, day = await self.ask("/api/stats?period=day", public)
            self.assertEqual(year["heatmap"][self.HUB][weekday][11], 29.9, public)
            self.assertEqual(sum(map(sum, year["heatmap"][self.HUB])), 29.9, public)
            for reply in (year, day):
                self.assertEqual(reply["summary"]["busiest"], {"weekday": weekday, "part": "morning"}, public)

    async def test_not_logged_in_gets_a_hubs_key_ups_and_kerchunks_apart_with_limited(self):
        # #141: activity like the rest of today's counters, under the names every node's have.
        now = (time.time() // 86400) * 86400 + 12 * 3600
        for offset, seconds in ((0, 5.0), (10, 1.0), (20, 4.0)):
            item = Keyup(node=self.RIDGE, source="local", desc="", started=now - 60 + offset, ended=now - 60 + offset + seconds).as_dict()
            self.engine.daily.count([item], [{**item, "hubs": [self.HUB], "kerchunk": seconds < 1.5}])
        with mock.patch("time.time", return_value=now):
            _, stats = await self.ask("/api/stats?period=day", "limited")
            _, startup = await self.ask("/api/bootstrap", "limited")
        for nodes in (stats["current"]["total"], startup["today"]["nodes"]):
            for node in (self.HUB, self.RIDGE):
                self.assertEqual((nodes[node]["keyups"], nodes[node]["kerchunks"]), (2, 1))
            self.assertFalse({"transmissions", "transmission_kerchunks"} & set(nodes[self.HUB]))

    async def test_not_logged_in_gets_unanswered_key_ups_wherever_the_daily_figures_are_open(self):
        # #146: a hub's activity like its QSO count, and a repeater's while it is in no hub.
        now = (time.time() // 86400) * 86400 + 12 * 3600
        for hubs in ([self.HUB], []):
            item = Keyup(node=self.RIDGE, source="local", desc="", started=now - 3600, ended=now - 3595).as_dict()
            self.engine.daily.count([], [{**item, "hubs": hubs, "kerchunk": False}])
            now += 600
        with mock.patch("time.time", return_value=now):
            await self.engine._publish_today(now)
            _, stats = await self.ask("/api/stats?period=day", "limited")
            _, startup = await self.ask("/api/bootstrap", "limited")
        socket = await self.client.ws_connect("/ws")
        await socket.send_json({"action": "subscribe", "nodes": [self.HUB]})
        while (message := await socket.receive_json(timeout=5))["type"] != "today":
            pass
        await socket.close()
        for nodes in (stats["current"]["total"], startup["today"]["nodes"], message["data"]["nodes"]):
            self.assertEqual([nodes[node]["unanswered"] for node in (self.HUB, self.RIDGE)], [1, 1])
        # A count, and nothing of when or on which repeater.
        self.assertEqual(stats["current"]["unanswered_uncounted_days"], 0)
        self.assertNotIn("today", (await self.ask("/api/bootstrap", "none"))[1])

    async def test_not_logged_in_gets_the_timelines_no_replies_and_kerchunks(self):
        # #235: when each happened and where from, as Last heard shows them, under limited and read.
        now = (time.time() // 86400) * 86400 + 12 * 3600
        for offset, seconds in ((-3600, 5.0), (-1800, 1.0)):
            item = Keyup(node=self.RIDGE, source="local", desc="", started=now + offset, ended=now + offset + seconds).as_dict()
            self.engine.daily.count([item], [{**item, "hubs": [self.HUB], "kerchunk": seconds < 1.5}])
        for public in ("limited", "read"):
            with mock.patch("time.time", return_value=now):
                status, reply = await self.ask("/api/stats?period=day", public)
            self.assertEqual(status, 200, reply)
            self.assertEqual([(item["node"], item["kind"]) for item in reply["moments"][self.HUB]],
                             [(self.RIDGE, "no_reply"), (self.RIDGE, "kerchunk")])
            self.assertEqual(reply["detail_from"], time.strftime("%Y-%m-%d", time.gmtime(now)))
            self.assertNotIn("runs", reply)


class OutsideCallerTests(SiteApp, AioHTTPTestCase):
    """The Stats page's outside callers (#238) are a count, like the hubs' activity: limited sends it
    to everyone, and never an address."""

    HUB = "1993"

    async def get_application(self):
        app = await super().get_application()
        self.totals = TotalsStore(Path(self.tmp.name) / "totals.db")
        self.engine.session_store = SessionStore(Path(self.tmp.name) / "sessions.db")
        self.engine.sessions = object()  # connection history on
        self.engine.settings.timezone = "UTC"
        self.engine.daily = self.engine._daily(self.totals)
        app.router.add_get("/api/stats", stats_page)
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.totals.close()
        self.engine.session_store.close()

    async def test_not_logged_in_gets_the_count_and_no_address(self):
        now = (time.time() // 86400) * 86400 + 12 * 3600
        for remote, ip in (("1981", "198.51.100.40"), ("N0XXX", "198.51.100.41")):
            found = self.engine.session_store.insert(self.HUB, remote, "Somewhere", ip, "visitor", "IN", now - 3600,
                                                     now - 3600, isp="Example Telecom")
            self.engine.session_store.close_session(found, now - 600)
        for public in ("limited", "read"):
            with mock.patch("time.time", return_value=now):
                status, reply = await self.ask("/api/stats?period=day", public)
            self.assertEqual(status, 200, reply)
            self.assertEqual(reply["summary"]["callers"]["count"], 2, public)
            text = json.dumps(reply)
            self.assertNotIn("198.51.100", text)
            self.assertNotIn("Example Telecom", text)


class LinkIspTests(HistoryApp, AioHTTPTestCase):
    """Link ISPs (#89) follow the Connections tab's rule: someone not logged in gets none with
    limited, in the startup data, on the socket, in Last heard or from /api/isps, which answers "login required"."""

    HUB, OUTSIDE, APP = "1993", "1981", "N0APP"
    ISPS = {"44.1.0.81": "Example Telecom", "44.1.0.40": "Example Mobile"}

    async def get_application(self):
        app = await super().get_application()
        self.history = HistoryStore(Path(self.tmp.name) / "history.db")
        self.engine.history = self.history
        self.engine.settings.history_enabled = True
        self.engine.sessions.isp = mock.Mock(available=lambda: True, lookup=self.ISPS.get)
        keyed = {"on": False}

        def conn(node, ip, ptt=False):
            return {"node": node, "desc": "", "ip": ip, "direction": "IN", "elapsed": "00:01:00", "state": "ESTABLISHED",
                    "mode": "Transceive", "ptt": ptt, "since_key": 1 if ptt else -1, "since_unkey": -1}

        async def answer(node):
            conns = [conn(self.OUTSIDE, "44.1.0.81"), conn(self.APP, "44.1.0.40", keyed["on"])] if node == self.HUB else []
            return {"node": node, "online": True, "rx_keyed": False, "conns": conns}

        self.keyed = keyed
        self.engine._poll_node = answer
        app.router.add_get("/api/heard", heard)
        app.router.add_get("/api/isps", link_isps)
        return app

    async def asyncTearDown(self):
        self.history.close()
        await super().asyncTearDown()

    async def test_not_logged_in_gets_no_isp_with_limited(self):
        await self.engine._poll_group([self.HUB], {self.HUB})
        self.history.add(Keyup(node=self.HUB, source=self.APP, desc="", started=time.time() - 10, ended=time.time() - 6))
        _, admin = await self.call("GET", "/api/isps", None, "limited", self.log_in("admin"))
        self.assertEqual(json.loads(admin)["links"], {self.HUB: {
            self.OUTSIDE: {"name": "Example Telecom", "short": "Example Telecom"},
            self.APP: {"name": "Example Mobile", "short": "Example Mobile"}}})
        status, text = await self.call("GET", "/api/isps", None, "limited")
        self.assertEqual((status, json.loads(text)), (401, {"error": "login required"}))
        self.engine.settings.public = "limited"
        socket = await self.client.ws_connect("/ws")
        await socket.send_json({"action": "subscribe", "nodes": [self.HUB]})
        await socket.send_json({"action": "ping"})
        texts = []
        while (message := await socket.receive_str(timeout=5)) != '{"type": "pong"}':
            texts.append(message)
        for keyed in (True, False):
            self.keyed["on"] = keyed
            await self.engine._poll_group([self.HUB], {self.HUB})
        await socket.send_json({"action": "ping"})
        while (message := await socket.receive_str(timeout=5)) != '{"type": "pong"}':
            texts.append(message)
        await socket.close()
        self.assertLessEqual({"snapshot", "heard"}, {json.loads(text)["type"] for text in texts})
        texts.append((await self.call("GET", "/api/bootstrap", None, "limited"))[1])
        texts.append((await self.call("GET", f"/api/heard?nodes={self.HUB}", None, "limited"))[1])
        self.assertIn(self.APP, texts[-1])
        for text in texts:
            self.assertNotIn("Example", text)


class NetworkMapTests(SiteApp, AioHTTPTestCase):
    """The network map (#99) carries what the hub table shows: limited sends it to everyone."""

    HUB, OUTSIDE, RIDGE, PARTNER = "1993", "1981", "1990", "1996"

    def settings(self):
        settings = load_settings(HUB_DEMO)
        settings.network_map = "local"
        for node in settings.nodes:
            node.network.timeout = {self.RIDGE: 180, self.PARTNER: 120}.get(node.node)
            for info in node.extra_info.values():
                info.timeout = None
        return settings

    async def get_application(self):
        app = await super().get_application()
        self.engine.clock = lambda: 5000.0  # the station's key timer says 1 s
        link = {"node": self.OUTSIDE, "desc": "Station", "ip": "192.0.2.7", "reconnects": 0, "direction": "IN",
                "elapsed": "00:10:00", "state": "ESTABLISHED", "mode": "Transceive", "ptt": True, "since_key": 1,
                "since_unkey": -1}
        partner = {**link, "node": PARTNER_HUB, "ptt": False}

        async def answer(node_id):
            return {"node": node_id, "desc": "Hub", "online": True, "rx_keyed": False, "tx_keyed": True,
                    "vars": {"cpu_temp": "50"}, "conns": [link, partner] if node_id == self.HUB else []}

        self.engine._poll_node = answer
        app.router.add_get("/ws", websocket)
        app.router.add_get("/", server.index)
        return app

    async def live_map(self, public, token=None):
        self.engine.settings.public = public
        socket = await self.client.ws_connect("/ws", headers={"Cookie": f"asl-rm={token}"} if token else {})
        await socket.send_json({"action": "netmap", "open": True})
        await self.engine._poll_group([self.HUB], set())
        while (message := await socket.receive_json(timeout=5))["type"] != "netmap" or not message["data"]["links"]:
            pass
        await socket.close()
        return message["data"]

    async def test_not_logged_in_gets_the_map_with_limited_and_it_holds_nothing_the_hub_table_hides(self):
        _, startup = await self.ask("/api/bootstrap", "limited")
        self.assertEqual(startup["network_map"], "local")
        limited = await self.live_map("limited")
        self.assertEqual(limited, await self.live_map("read"))
        # When the talker's key-up started (#163) is the one "since" in it, and it holds still; the link
        # timers count on with every poll and stay out.
        self.assertEqual(limited["talkers"], [{"node": self.OUTSIDE, "kind": "link", "since": 4999}])
        del limited["talkers"][0]["since"]
        text = json.dumps(limited)
        for hidden in ("192.0.2.7", "\"ip\"", "VRA", "\"operator\"", "cpu_temp", "elapsed", "since"):
            self.assertNotIn(hidden, text)

    async def test_not_logged_in_gets_our_nodes_time_outs_with_the_map_and_nowhere_else(self):
        # A node's time-out, a partner's included, is heard on the air, like its frequency.
        viewer = self.log_in("viewer")
        for public, token in (("limited", None), ("read", None), ("none", viewer)):
            nodes = (await self.live_map(public, token))["nodes"]
            self.assertEqual({node["id"]: node["timeout"] for node in nodes if "timeout" in node}, {self.RIDGE: 180, self.PARTNER: 120})
            _, startup = await self.ask("/api/bootstrap", public, token)
            self.assertNotIn("timeout", json.dumps(startup["nodes"]), public)

    async def test_not_logged_in_gets_how_near_each_node_is_to_its_time_out_and_nothing_more_of_it(self):
        # Everyone on the air hears a repeater time out; why its NodeStat can't be read is about running the site (#377).
        self.engine.clock = time.time  # a socket's poll of its own may read it too
        for state, expected in (("ARMED", {"timeout", "tx_since"}), ("TIMED OUT!", {"timeout", "timed_out"}),
                                ("", {"timeout", "tx_since", "unread"})):
            watch = self.engine.timeouts = TimeoutWatch.for_engine(self.engine, demo=lambda node, now: f"TimeOutTimerState: {state}\r\n")
            await self.engine._poll_group([self.RIDGE], set())
            await watch.settled()
            for public in ("limited", "read"):
                (ridge,) = [node for node in (await self.live_map(public))["nodes"] if node["id"] == self.RIDGE]
                self.assertEqual(set(ridge) - {"id", "ours", "online", "desc"}, expected, (state, public))
            await watch.close()

    async def test_not_logged_in_gets_which_hub_dialed_a_join(self):
        # Each hub's snapshot already tells them the link's direction; the map puts the hub that dialed below the other.
        join = next(link for link in (await self.live_map("limited"))["links"] if link["b"] == PARTNER_HUB)
        self.assertEqual(join["dialer"], PARTNER_HUB)

    async def test_not_logged_in_gets_the_way_a_talker_s_audio_comes_in_and_it_names_only_nodes_on_the_map(self):
        # Fork feature (map while talking, #260): the phone's banner says it, as the drawn path shows.
        station = {"node": "1985", "desc": "Station", "ip": "192.0.2.7", "reconnects": 0, "direction": "IN",
                   "elapsed": "00:10:00", "state": "ESTABLISHED", "mode": "Transceive", "ptt": True, "since_key": 1,
                   "since_unkey": -1}

        async def answer(node_id):
            joined = {**station, "node": self.HUB if node_id == PARTNER_HUB else PARTNER_HUB, "ptt": node_id == self.HUB}
            return {"node": node_id, "desc": "Hub", "online": True, "rx_keyed": False, "tx_keyed": True,
                    "vars": {"cpu_temp": "50"}, "conns": [joined, *([station] if node_id == PARTNER_HUB else [])]}

        self.engine._poll_node = answer
        found = {}
        for public in ("limited", "read"):
            self.engine.settings.public = public
            socket = await self.client.ws_connect("/ws")
            await socket.send_json({"action": "netmap", "open": True})
            await self.engine._poll_group([self.HUB, PARTNER_HUB], set())
            while (message := await socket.receive_json(timeout=5))["type"] != "netmap" or not any(
                    "path" in talker for talker in message["data"]["talkers"]):
                pass
            await socket.close()
            found[public] = message["data"]
        self.assertEqual(found["limited"], found["read"])
        (talker,) = found["limited"]["talkers"]
        self.assertEqual(talker["path"], [[PARTNER_HUB], [self.HUB]])
        on_map = {node["id"] for node in found["limited"]["nodes"]}
        self.assertLessEqual({node for step in talker["path"] for node in step}, on_map)

    async def test_not_logged_in_gets_when_a_station_was_last_heard_as_in_the_hub_table(self):
        for public, token in (("limited", None), ("none", self.log_in("viewer"))):
            nodes = (await self.live_map(public, token))["nodes"]
            self.assertEqual({node["id"]: node["heard"] for node in nodes if "heard" in node}, {self.OUTSIDE: 4999})

    async def test_a_public_value_this_view_does_not_know_opens_no_map_without_a_login(self):
        # limited_view decides who may open the map, and a new public value fails closed.
        self.engine.settings.public = "members"
        socket = await self.client.ws_connect("/ws")
        await socket.send_json({"action": "netmap", "open": True})
        await self.engine._poll_group([self.HUB], set())
        await socket.send_json({"action": "ping"})
        kinds = []
        while (message := await socket.receive_json(timeout=5))["type"] != "pong":
            kinds.append(message["type"])
        await socket.close()
        self.assertNotIn("netmap", kinds)

    async def test_with_none_only_a_logged_in_user_gets_the_map_setting(self):
        _, startup = await self.ask("/api/bootstrap", "none")
        self.assertNotIn("network_map", startup)
        _, startup = await self.ask("/api/bootstrap", "none", self.log_in("viewer"))
        self.assertEqual(startup["network_map"], "local")


    # The map-only page (/?view=map, #165) is the same page: the query changes nothing the server
    # sends, so the startup data and the socket give exactly what the normal page gets, under every public value.
    async def page(self, path, public, token=None):
        self.engine.settings.public = public
        response = await self.client.get(path, headers={"Cookie": f"asl-rm={token}"} if token else {})
        return response.status, await response.text()

    async def test_the_map_only_page_is_the_normal_page_with_every_public_value(self):
        viewer = self.log_in("viewer")
        for public in ("none", "limited", "read"):
            for token in (None, viewer):
                self.assertEqual(await self.page("/?view=map&hub=1993&hide=apps", public, token), await self.page("/", public, token), public)

    async def test_the_startup_data_does_not_depend_on_the_page_asked_for(self):
        # The page reads it from /api/bootstrap, which no query on / reaches: none gives a logged-out visitor no
        # map setting, limited gives them the one read does.
        await self.page("/?view=map", "none")
        _, none = await self.ask("/api/bootstrap", "none")
        self.assertNotIn("network_map", none)
        await self.page("/?view=map", "limited")
        _, limited = await self.ask("/api/bootstrap", "limited")
        _, read = await self.ask("/api/bootstrap", "read")
        self.assertEqual(limited["network_map"], "local")
        self.assertEqual([node["id"] for node in limited["nodes"]], [node["id"] for node in read["nodes"]])

    async def test_the_socket_gives_the_map_to_whom_the_normal_page_gets_it(self):
        await self.page("/?view=map", "limited")
        self.assertEqual(await self.live_map("limited"), await self.live_map("read"))
        self.engine.settings.public = "none"
        with self.assertRaises(WSServerHandshakeError):
            await self.client.ws_connect("/ws")
        token = self.log_in("viewer")
        self.assertEqual((await self.live_map("none", token))["links"], (await self.live_map("read"))["links"])


class FarRingsTests(SiteApp, AioHTTPTestCase):
    """The map's far rings (#100) are AllStarLink's public stats: limited sends them to everyone,
    and someone who isn't logged in may open and close a "+N" branch, which only changes what is drawn."""

    HUB, OUTSIDE, FAR, BEYOND = "1993", "1981", "1801", "1802"

    def settings(self):
        settings = load_settings(HUB_DEMO)
        settings.network_map = "asl"
        return settings

    async def get_application(self):
        app = await super().get_application()
        far = self.engine.far
        far.url = "http://127.0.0.1:9/{node}"  # never asked here: the answers are already in the cache
        far.public_from = 1000  # the made-up nodes are below AllStarLink's public range
        far.cache[self.OUTSIDE] = Entry(time.time(), {self.HUB: "T", self.FAR: "T"})
        far.cache[self.FAR] = Entry(time.time(), {self.OUTSIDE: "T", self.BEYOND: "R"}, keyed=True)
        link = {"node": self.OUTSIDE, "desc": "Station", "ip": "192.0.2.7", "reconnects": 0, "direction": "IN",
                "elapsed": "00:10:00", "state": "ESTABLISHED", "mode": "Transceive", "ptt": False, "since_key": -1,
                "since_unkey": -1}

        async def answer(node_id):
            return {"node": node_id, "desc": "Hub", "online": True, "rx_keyed": False, "tx_keyed": False,
                    "conns": [link] if node_id == self.HUB else []}

        self.engine._poll_node = answer
        app.router.add_get("/ws", websocket)
        return app

    async def far_map(self, public, *clicks, token=None):
        """The map a socket gets, after these clicks: a node to open its "+N" branch, or (node, False) to close it."""
        self.engine.settings.public = public
        self.engine.far.forget()
        socket = await self.client.ws_connect("/ws", headers={"Cookie": f"asl-rm={token}"} if token else {})
        await socket.send_json({"action": "netmap", "open": True})
        await self.engine._poll_group([self.HUB], set())
        latest = None
        with mock.patch.object(netmap_far, "MORE_GAP", 0):  # as if each click came a second after the last
            for click in clicks:
                node, open_ = click if isinstance(click, tuple) else (click, True)
                await socket.send_json({"action": "netmap-more", "node": node, "open": open_})
            await socket.send_json({"action": "ping"})
            while (message := await socket.receive_json(timeout=5))["type"] != "pong":
                if message["type"] == "netmap":
                    latest = message["data"]
        await socket.close()
        await asyncio.sleep(0)
        return latest

    def far_nodes(self, data):
        return [node for node in data["nodes"] if node.get("far")]

    async def test_not_logged_in_gets_the_far_rings_with_limited_and_may_open_and_close_a_branch(self):
        limited = await self.far_map("limited")
        self.assertEqual(limited, await self.far_map("read", token=self.log_in("viewer")))
        self.assertEqual(self.far_nodes(limited), [])
        self.assertEqual({node["id"]: node["more"] for node in limited["nodes"] if node.get("more")}, {self.OUTSIDE: 1})
        (far,) = self.far_nodes(await self.far_map("limited", self.OUTSIDE))
        # With its directory description and tone, where known, all that people who aren't logged in get about it.
        self.assertEqual(set(far), {"id", "far", "via", "asof", "keyed", "more"})
        self.assertEqual((far["id"], far["via"], far["more"]), (self.FAR, self.OUTSIDE, 1))
        opened = self.far_nodes(await self.far_map("limited", self.OUTSIDE, self.FAR))
        self.assertEqual([(node["id"], node["via"]) for node in opened], [(self.FAR, self.OUTSIDE), (self.BEYOND, self.FAR)])
        self.assertEqual(self.far_nodes(await self.far_map("limited", self.OUTSIDE, (self.OUTSIDE, False))), [])

    async def test_not_logged_in_gets_who_is_keyed_beyond_a_node_the_hub_dialed_out_to_as_anyone_does(self):
        # #254: the far node keyed beyond a hub's Linked link rides on the link, from the same public
        # stats as a branch's nodes, which anyone who gets the map may open.
        dialed = {"node": self.OUTSIDE, "desc": "Station", "ip": "192.0.2.7", "reconnects": 0, "direction": "OUT",
                  "elapsed": "00:10:00", "state": "ESTABLISHED", "mode": "Transceive", "ptt": False, "since_key": -1,
                  "since_unkey": -1}

        async def answer(node_id):
            return {"node": node_id, "desc": "Hub", "online": True, "rx_keyed": False, "tx_keyed": False,
                    "conns": [dialed] if node_id == self.HUB else []}

        self.engine._poll_node = answer
        limited = await self.far_map("limited")
        self.assertEqual(limited, await self.far_map("read", token=self.log_in("viewer")))
        (link,) = limited["links"]
        self.assertEqual(set(link["far_talker"]), {"id", "asof", "count"})
        self.assertEqual((link["class"], link["far_talker"]["id"], link["far_talker"]["count"]), ("linked", self.FAR, 1))
        self.assertEqual(self.far_nodes(limited), [])

    async def test_with_none_a_logged_in_user_may_open_a_branch(self):
        opened = self.far_nodes(await self.far_map("none", self.OUTSIDE, token=self.log_in("viewer")))
        self.assertEqual([node["id"] for node in opened], [self.FAR])


class NoRolesHistoryTests(HistoryApp, AioHTTPTestCase):
    """A site with no role keys: read still shares history and favorites; limited keeps them the same way."""

    NODE = "1998"

    def settings(self):
        return NoRolesSiteTests.settings(self)

    async def test_read_is_unchanged_and_limited_keeps_history_and_favorites(self):
        await self.engine.hub.tell(socket_messages.STATS, {"node": "1998", "busy_pct": 5, "links": 1})
        _, read = await self.ask("/api/bootstrap", "read")
        self.assertEqual((read["sessions"], read["favorites"]), (True, ["favorites.ini"]))
        _, limited = await self.ask("/api/bootstrap", "limited")
        self.assertEqual((limited["sessions"], limited["favorites"]), (False, []))
        for method, path, body in HistoryAndFavoritesTests.LOGIN_ONLY:
            self.assertEqual((await self.call(method, path, body, "read"))[0], 200, path)
            self.assertEqual((await self.call(method, path, body, "limited"))[0], 401, path)
        sockets = []
        for public, expected in (("read", True), ("limited", False)):
            socket, replayed = await self.open(public)
            self.assertEqual("stats" in replayed, expected, public)
            sockets.append(socket)
        for socket in sockets:
            await socket.close()


class BridgeTests(SiteApp, AioHTTPTestCase):
    """A bridge's place and tag (#223) are where digital users hear the network, as public as where a
    repeater is: limited sends them to everyone, and nothing else about the bridge."""

    HUB, BRIDGE, TAGGED = "1993", "1988", "1980"

    def settings(self):
        settings = load_settings(HUB_DEMO)
        settings.site_tag = "HDC"
        host = settings.nodes[0]
        host.extras.append(self.TAGGED)
        host.extra_info[self.TAGGED] = NodeInfo(label="Valley Bridge", role="bridge", operator="VRA")
        return settings

    async def get_application(self):
        app = await super().get_application()
        links = {self.HUB: [self.BRIDGE, self.TAGGED], self.BRIDGE: [self.HUB], self.TAGGED: [self.HUB]}

        async def answer(node_id):
            conns = [{"node": other, "desc": "", "state": "ESTABLISHED", "direction": "OUT" if node_id != self.HUB else "IN",
                      "ptt": False, "since_key": -1, "since_unkey": -1} for other in links.get(node_id, [])]
            return {"node": node_id, "online": True, "rx_keyed": False, "conns": conns}

        self.engine._poll_node = answer
        app.router.add_get("/ws", websocket)
        return app

    async def bridges(self):
        socket = await self.client.ws_connect("/ws")
        await socket.send_json({"action": "subscribe", "nodes": [self.HUB]})
        try:
            while (message := await socket.receive_json(timeout=5))["type"] != "network":
                pass
            return message["data"]
        finally:
            await socket.close()

    async def test_not_logged_in_gets_each_bridges_place_and_tag_with_limited(self):
        for node in (self.HUB, self.BRIDGE, self.TAGGED):
            await self.engine._poll_group([node], {node})
        _, limited = await self.ask("/api/bootstrap", "limited")
        _, read = await self.ask("/api/bootstrap", "read")
        entry = {node["id"]: node for node in limited["nodes"]}
        self.assertEqual((entry[self.BRIDGE]["role"], entry[self.BRIDGE]["label"], entry[self.BRIDGE]["site_tag"]),
                         ("bridge", "DMR Bridge", "HDC"))
        self.assertNotIn("operator", entry[self.BRIDGE])
        self.assertEqual((entry[self.TAGGED]["role"], entry[self.TAGGED]["operator"]), ("bridge", "VRA"))
        self.assertNotIn("site_tag", entry[self.TAGGED])
        # The same as a viewer's, but the empty operator key limited leaves out on every node of ours.
        seen = {node["id"]: node for node in read["nodes"]}
        self.assertEqual(entry[self.BRIDGE], {key: value for key, value in seen[self.BRIDGE].items() if key != "operator"})
        self.assertEqual(entry[self.TAGGED], seen[self.TAGGED])
        self.engine.settings.public = "limited"
        limited_network = await self.bridges()
        self.assertEqual(limited_network["bridges"], {self.BRIDGE: {"hubs": [self.HUB]}, self.TAGGED: {"hubs": [self.HUB]}})
        self.assertEqual(set(limited_network), {"hubs", "repeaters", "bridges"})
        self.engine.settings.public = "read"
        self.assertEqual(await self.bridges(), limited_network)

    async def test_not_logged_in_gets_what_a_bridge_carries_and_where_with_limited(self):
        # #285: site-written words about what digital users hear, as public as the bridge's label.
        _, limited = await self.ask("/api/bootstrap", "limited")
        _, read = await self.ask("/api/bootstrap", "read")
        about = ("network_name", "carries", "bridged_to")
        for reply in (limited, read):
            entry = {node["id"]: node for node in reply["nodes"]}
            self.assertEqual([entry[self.BRIDGE][key] for key in about],
                             ["Demo Net", ["DMR TG 64999"], ["YSF DG-ID 20"]])
            # Only a bridge that sets them carries the keys: not one without them, nor a hub or repeater.
            for node in (self.TAGGED, self.HUB, "1990"):
                self.assertFalse(set(about) & set(entry[node]), node)


class DigitalTalkerTests(SiteApp, AioHTTPTestCase):
    """Who talks on a bridge's digital side (#227) is public on the air: limited sends the callsign, or the
    ID, and the mode to everyone, live and in Last heard, and never where the bridge's log is."""

    HUB, BRIDGE = "1993", "1988"
    WHO = {"talker": "N0CALL", "talker_mode": "DMR"}

    def settings(self):
        settings = load_settings(HUB_DEMO)
        settings.nodes[0].extra_info[self.BRIDGE].talkers = str(Path(self.tmp.name) / "mmdvm")
        return settings

    async def get_application(self):
        app = await super().get_application()
        self.engine.history = HistoryStore(Path(self.tmp.name) / "history.db")
        self.addCleanup(self.engine.history.close)
        folder = Path(self.tmp.name) / "mmdvm"
        folder.mkdir()
        self.log = folder / f"MMDVM_Bridge-{time.strftime('%Y-%m-%d', time.gmtime())}.log"
        self.keyed = False

        async def answer(node_id):
            other = {self.HUB: self.BRIDGE, self.BRIDGE: self.HUB}[node_id]
            return {"node": node_id, "online": True, "rx_keyed": self.keyed and node_id == self.BRIDGE, "conns": [
                {"node": other, "desc": "", "state": "ESTABLISHED", "direction": "OUT" if node_id == self.BRIDGE else "IN",
                 "mode": "Transceive", "ptt": self.keyed and node_id == self.HUB, "since_key": 0, "since_unkey": -1}]}

        self.engine._poll_node = answer
        app.router.add_get("/ws", websocket)
        return app

    async def poll(self, keyed, said):
        now = time.time()
        with self.log.open("a", encoding="utf-8") as file:
            file.write(f"M: {time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(now))}.{int(now % 1 * 1000):03d} DMR Slot 2, {said}\n")
        self.keyed = keyed
        for node in (self.BRIDGE, self.HUB):
            await self.engine._poll_group([node], {node})

    async def replay(self):
        """What a page of someone not logged in, watching the hub with the map open, is sent as it opens, by type."""
        socket = await self.client.ws_connect("/ws")
        await socket.send_json({"action": "subscribe", "nodes": [self.HUB]})
        await socket.send_json({"action": "netmap", "open": True})
        await socket.send_json({"action": "ping"})
        told = {}
        try:
            while (message := await socket.receive_json(timeout=5))["type"] != "pong":
                told[message["type"]] = message
        finally:
            await socket.close()
        return told

    async def test_not_logged_in_gets_who_talks_and_how_they_came_with_limited(self):
        await self.poll(False, "received network end of voice transmission, 2.0 seconds, 0% packet loss, BER: 0.0%")
        await self.poll(True, "received network voice header from N0CALL to TG 64999")
        for public in ("limited", "read"):
            self.engine.settings.public = public
            told = await self.replay()
            self.assertEqual(told["network_view"]["data"]["talkers"], {self.BRIDGE: self.WHO}, public)
            [live] = told["heard"]["live"]
            self.assertEqual({key: live[key] for key in self.WHO}, self.WHO, public)
            [talker] = [talker for talker in told["netmap"]["data"]["talkers"] if talker["node"] == self.BRIDGE]
            self.assertEqual(talker["digital"], self.WHO, public)
            self.assertNotIn(self.tmp.name, json.dumps(told), public)
        await self.poll(False, "received network end of voice transmission, 2.0 seconds, 0% packet loss, BER: 0.0%")
        for public in ("limited", "read"):
            status, data = await self.ask("/api/heard", public)
            self.assertEqual(status, 200)
            [row] = data["items"]
            self.assertEqual((row["node"], {key: row[key] for key in self.WHO}), (self.BRIDGE, self.WHO), public)
        status, _ = await self.ask("/api/heard", "none")
        self.assertEqual(status, 401)

    async def test_nobody_is_told_where_the_log_is(self):
        for role in (None, "viewer", "operator", "admin"):
            _, reply = await self.ask("/api/bootstrap", "limited", self.log_in(role) if role else None)
            entry = {node["id"]: node for node in reply["nodes"]}
            self.assertIs(entry[self.BRIDGE]["names_talkers"], True, role)
            self.assertFalse([node for node in entry.values() if "talkers" in node], role)
            self.assertEqual([node for node in entry if "names_talkers" in entry[node]], [self.BRIDGE], role)
            self.assertNotIn("mmdvm", json.dumps(reply), role)


class BridgeTuneTests(SiteApp, AioHTTPTestCase):
    """A bridge's mode and talkgroup (#228) are what digital users hear, as public as its place: limited
    sends them to everyone, but not whether Analog_Bridge answers, nor anything else about it."""

    BRIDGE = "1988"

    async def get_application(self):
        app = await super().get_application()
        # The hub demo's DVSwitch side (DMR, made-up talkgroup 64999), as the demo runs it: no host file is read.
        self.engine.dvswitch = DVSwitch(HUB_DEMO.parent / "dvswitch.ini", demo=True)
        app.router.add_get("/ws", websocket)
        return app

    async def told(self, public, token=None):
        self.engine.settings.public = public
        socket = await self.client.ws_connect("/ws", headers={"Cookie": f"asl-rm={token}"} if token else {})
        await socket.send_json({"action": "subscribe", "nodes": ["1993"]})
        await socket.send_json({"action": "ping"})
        found = []
        try:
            while (message := await socket.receive_json(timeout=5))["type"] != "pong":
                if message["type"] == "bridge_tunes":
                    found.append(message["data"])
        finally:
            await socket.close()
        return found

    async def test_not_logged_in_gets_mode_and_talkgroup_only_with_limited(self):
        await self.engine.publish_bridge_tunes()
        self.assertEqual(await self.told("limited"), [{self.BRIDGE: {"mode": "DMR", "talkgroup": "64999"}}])
        full = [{self.BRIDGE: {"online": True, "mode": "DMR", "talkgroup": "64999"}}]
        self.assertEqual(await self.told("read"), full)
        self.assertEqual(await self.told("limited", self.log_in("viewer")), full)

    async def test_a_login_that_ends_after_the_socket_opened_gets_mode_and_talkgroup_only_from_then_on(self):
        self.engine.settings.public = "limited"
        await self.engine.publish_bridge_tunes()
        token = self.log_in("viewer")
        socket = await self.client.ws_connect("/ws", headers={"Cookie": f"asl-rm={token}"})
        await socket.send_json({"action": "subscribe", "nodes": ["1993"]})
        while (message := await socket.receive_json(timeout=5))["type"] != "bridge_tunes":
            pass
        self.assertIn("online", message["data"][self.BRIDGE])
        self.auth.drop_session(token)
        await self.engine.dvswitch.tune(self.BRIDGE, "DMR", "admin", index=1)
        await self.engine.publish_bridge_tunes()
        while (message := await socket.receive_json(timeout=5))["type"] != "bridge_tunes":
            pass
        self.assertEqual(message["data"], {self.BRIDGE: {"mode": "DMR", "talkgroup": "64998"}})
        # And its replay, should it subscribe again.
        await socket.send_json({"action": "subscribe", "nodes": ["1993"]})
        while (message := await socket.receive_json(timeout=5))["type"] != "bridge_tunes":
            pass
        self.assertEqual(message["data"], {self.BRIDGE: {"mode": "DMR", "talkgroup": "64998"}})
        await socket.close()

    async def test_a_bridge_that_doesnt_answer_tells_someone_not_logged_in_nothing(self):
        self.engine.dvswitch = DVSwitch(HUB_DEMO.parent / "dvswitch.ini", tmp=Path(self.tmp.name))
        await self.engine.publish_bridge_tunes()
        self.assertEqual(await self.told("limited"), [{self.BRIDGE: {}}])
        self.assertEqual(await self.told("read"), [{self.BRIDGE: {"online": False}}])


class BridgeOutTests(SiteApp, AioHTTPTestCase):
    """Why a bridge is out (#230): its hub, the hub that linked out and the outside node, which the map
    shows everyone anyway, go to everyone with limited, and nothing else of its drop. The hub's ⚠ that it should be back
    is about running the site: operators' and admins' only."""

    HUB, BRIDGE, OUTSIDE = "1993", "1988", "1986"

    async def get_application(self):
        app = await super().get_application()
        data = Path(self.tmp.name)
        self.engine.schedule = ScheduleStore(data / "schedule.db")
        self.engine.scheduled_links = ScheduledLinkStore(data / "scheduled_links.db")
        self.engine.bridge_watch = BridgeWatch.for_engine(self.engine)
        # The hub is linked out and the bridge out of it, which the dashboard did.
        self.engine.scheduled_links.bridge_dropped(BridgeDrop(self.BRIDGE, self.HUB, "Transceive", True, self.HUB, self.OUTSIDE, 0.0))
        self.outside = [self.OUTSIDE]
        self.bridge_in = []

        async def answer(node_id):
            conns = [{"node": other, "desc": "", "state": "ESTABLISHED", "direction": "OUT", "ptt": False, "since_key": -1,
                      "since_unkey": -1} for other in {self.HUB: self.outside, self.BRIDGE: self.bridge_in}.get(node_id, [])]
            return {"node": node_id, "online": True, "rx_keyed": False, "conns": conns}

        async def accepted(command, local):
            return "OK"

        self.engine._poll_node = answer
        self.engine.node_io.send = accepted
        app.router.add_get("/ws", websocket)
        return app

    async def told(self, public, token=None, kind="network"):
        """The ``kind`` messages a socket is sent on connecting."""
        self.engine.settings.public = public
        socket = await self.client.ws_connect("/ws", headers={"Cookie": f"asl-rm={token}"} if token else {})
        await socket.send_json({"action": "subscribe", "nodes": [self.HUB]})
        await socket.send_json({"action": "ping"})
        found = []
        try:
            while (message := await socket.receive_json(timeout=5))["type"] != "pong":
                if message["type"] == kind:
                    found.append(message["data"])
        finally:
            await socket.close()
        return found

    async def test_not_logged_in_gets_the_hub_and_the_outside_node_with_limited(self):
        await self.engine.bridge_watch.tick(0.0)
        [network] = await self.told("limited")
        self.assertEqual(network["bridges"][self.BRIDGE]["out"], {"hub": self.HUB, "source": self.HUB, "remote": self.OUTSIDE})
        self.assertEqual(await self.told("limited", self.log_in("viewer")), [network])
        self.outside = []  # the hub is back, the bridge not yet: only that it is on its way
        await self.engine.bridge_watch.tick(1.0)
        [network] = await self.told("limited")
        self.assertEqual(network["bridges"][self.BRIDGE]["out"], {"hub": self.HUB})

    async def test_not_logged_in_gets_what_a_bridge_is_kept_in_for_with_limited_and_not_who_chose_it(self):
        self.engine.scheduled_links.bridge_back(self.BRIDGE, self.HUB)
        self.engine.scheduled_links.keep_bridges([BridgeKeep(self.BRIDGE, self.HUB, self.OUTSIDE)])
        self.bridge_in = [self.HUB]
        await self.engine.bridge_watch.tick(0.0)
        [network] = await self.told("limited")
        entry = {key: value for key, value in network["bridges"][self.BRIDGE].items() if key != "hubs"}
        self.assertEqual(entry, {"kept": [{"source": self.HUB, "remote": self.OUTSIDE}]})
        self.assertEqual(await self.told("limited", self.log_in("viewer")), [network])

    async def test_nor_that_a_scheduled_link_of_its_own_keeps_it_in(self):
        store = self.engine.scheduled_links
        store.bridge_back(self.BRIDGE, self.HUB)
        link = store.add(ScheduledLink("Secret Net", self.BRIDGE, self.HUB, "19:45", "21:00", [6], "ada", keep_in=True), 0.0)
        store.begin(link, Run(link.id, link.name, self.BRIDGE, self.HUB, "ada", 0.0, 3600.0, "linked", keep_in=True))
        self.bridge_in = [self.HUB]
        await self.engine.bridge_watch.tick(0.0)
        [network] = await self.told("limited")
        entry = {key: value for key, value in network["bridges"][self.BRIDGE].items() if key != "hubs"}
        self.assertEqual(entry, {"kept": [{"source": self.HUB, "remote": self.OUTSIDE}]})

    async def test_the_hubs_warning_goes_only_to_operators_and_admins(self):
        self.outside = []
        await self.engine.bridge_watch.tick(0.0)
        await self.engine.bridge_watch.tick(BACK_WITHIN)
        for public in ("limited", "read"):
            self.assertEqual(await self.told(public, kind="schedule_flags"), [], public)
        self.assertEqual(await self.told("limited", self.log_in("viewer"), kind="schedule_flags"), [])
        for role in ("operator", "admin"):
            [flags] = await self.told("limited", self.log_in(role), kind="schedule_flags")
            self.assertEqual((set(flags), flags[self.HUB]["kind"]), ({self.HUB}, "bridge"), role)


class OpenHubWarningTests(SiteApp, AioHTTPTestCase):
    """An open hub's ⚠ for a node that keeps coming back after each drop (#249) is about running the
    site: operators' and admins' only, never a viewer's or someone's who isn't logged in."""

    EVENT_2, VISITOR = "1995", "1986"

    async def get_application(self):
        app = await super().get_application()
        self.engine.schedule = ScheduleStore(Path(self.tmp.name) / "schedule.db")
        self.up_for = "00:10:00"

        async def answer(node_id):
            here = node_id == self.EVENT_2
            conns = [{"node": self.VISITOR, "desc": "", "state": "ESTABLISHED", "direction": "IN", "elapsed": self.up_for,
                      "ptt": False, "since_key": -1, "since_unkey": -1}] if here else []
            tree = [self.VISITOR, "1957", "1958", "1959"] if here else []
            return {"node": node_id, "online": True, "rx_keyed": False, "conns": conns, "tree": tree}

        async def accepted(command, local):
            return "OK"

        self.engine._poll_node = answer
        self.engine.node_io.send = accepted
        app.router.add_get("/ws", websocket)
        return app

    async def told(self, public, token=None):
        """The ``schedule_flags`` messages a socket is sent on connecting."""
        self.engine.settings.public = public
        socket = await self.client.ws_connect("/ws", headers={"Cookie": f"asl-rm={token}"} if token else {})
        await socket.send_json({"action": "subscribe", "nodes": [self.EVENT_2]})
        await socket.send_json({"action": "ping"})
        found = []
        try:
            while (message := await socket.receive_json(timeout=5))["type"] != "pong":
                if message["type"] == "schedule_flags":
                    found.append(message["data"])
        finally:
            await socket.close()
        return found

    async def test_the_warning_goes_only_to_operators_and_admins(self):
        watch = self.engine.open_hubs
        await watch.tick(0.0)
        await watch.tick(2.0)  # dropped: 3 behind it
        self.up_for = "00:00:01"  # back already
        await watch.tick(4.0)
        self.assertEqual(set(watch.warnings), {self.EVENT_2})
        for public in ("limited", "read"):
            self.assertEqual(await self.told(public), [], public)
        self.assertEqual(await self.told("limited", self.log_in("viewer")), [])
        for role in ("operator", "admin"):
            [flags] = await self.told("limited", self.log_in(role))
            self.assertEqual((flags[self.EVENT_2]["kind"], flags[self.EVENT_2]["node"]), ("open hub", self.VISITOR), role)


class OpenHubUnreadTests(OpenHubWarningTests):
    """An open hub's ⚠ for a node of ours linked to it that hasn't answered for a minute, so its watch drops nobody
    (#249), goes to the same people as its other ⚠s: never to a viewer or someone who isn't logged
    in."""

    EVENT_1 = "1994"

    async def get_application(self):
        app = await super().get_application()

        async def answer(node_id):
            if node_id == self.EVENT_1:
                return {"node": node_id, "online": False, "conns": [], "tree": []}
            conns = [{"node": self.EVENT_1, "desc": "", "state": "ESTABLISHED", "direction": "OUT", "elapsed": "00:10:00",
                      "ptt": False, "since_key": -1, "since_unkey": -1}] if node_id == self.EVENT_2 else []
            return {"node": node_id, "online": True, "rx_keyed": False, "conns": conns, "tree": [c["node"] for c in conns]}

        self.engine._poll_node = answer
        return app

    async def test_the_warning_goes_only_to_operators_and_admins(self):
        await self.engine.open_hubs.tick(0.0)
        await self.engine.open_hubs.tick(59.0)
        self.assertEqual(self.engine.open_hubs.warnings, {})
        await self.engine.open_hubs.tick(60.0)
        for public in ("limited", "read"):
            self.assertEqual(await self.told(public), [], public)
        self.assertEqual(await self.told("limited", self.log_in("viewer")), [])
        for role in ("operator", "admin"):
            [flags] = await self.told("limited", self.log_in(role))
            self.assertEqual((flags[self.EVENT_2]["cause"], flags[self.EVENT_2]["node"]), ("unread", self.EVENT_1), role)


class OpenHubExemptLoopTests(OpenHubWarningTests):
    """An open hub's ⚠ for a loop through a node it never drops (#250) goes to the same people as the
    one for a node that keeps coming back: never to a viewer or someone who isn't logged in."""

    HUB = "1993"

    def settings(self):
        settings = super().settings()
        settings.node_info(self.EVENT_2).behind_exempt = (self.VISITOR,)
        return settings

    async def get_application(self):
        app = await super().get_application()

        async def answer(node_id):
            conns = [{"node": self.VISITOR, "desc": "", "state": "ESTABLISHED", "direction": "IN", "elapsed": "00:10:00",
                      "ptt": False, "since_key": -1, "since_unkey": -1}] if node_id in (self.EVENT_2, self.HUB) else []
            return {"node": node_id, "online": True, "rx_keyed": False, "conns": conns, "tree": [c["node"] for c in conns]}

        self.engine._poll_node = answer
        return app

    async def test_the_warning_goes_only_to_operators_and_admins(self):
        await self.engine.open_hubs.tick(0.0)
        self.assertEqual(set(self.engine.open_hubs.warnings), {self.EVENT_2})
        for public in ("limited", "read"):
            self.assertEqual(await self.told(public), [], public)
        self.assertEqual(await self.told("limited", self.log_in("viewer")), [])
        for role in ("operator", "admin"):
            [flags] = await self.told("limited", self.log_in(role))
            self.assertEqual((flags[self.EVENT_2]["cause"], flags[self.EVENT_2]["node"]), ("loop", self.VISITOR), role)


class OpenHubMarkApp(SiteApp):
    """What the open hub watch makes of who brings what (#248), the count behind a visitor and the
    hub's count it can't pin on anyone, accuses visitors and shows how to stay under the limit: it goes where the hub's
    ⚠ goes, to operators and admins who may control it, never to viewers or anyone who isn't logged in."""

    EVENT_1, EVENT_2, VISITOR, OTHER, THIRD = "1994", "1995", "1986", "1974", "1976"

    async def get_application(self):
        app = await super().get_application()
        self.visitors = [self.VISITOR]
        self.behind = ["1957"]  # one that counts
        self.on_event_1 = []  # (visitor, the one behind it), on Event 1

        def link(far):
            return {"node": far, "desc": "", "state": "ESTABLISHED", "direction": "IN", "elapsed": "00:10:00",
                    "ptt": False, "since_key": -1, "since_unkey": -1}

        async def answer(node_id):
            if node_id == self.EVENT_1:
                conns, tree = [link(far) for far, _ in self.on_event_1], [node for pair in self.on_event_1 for node in pair]
            elif node_id == self.EVENT_2:
                conns, tree = [link(far) for far in self.visitors], [*self.visitors, *self.behind]
            else:
                conns, tree = [], []
            return {"node": node_id, "online": True, "rx_keyed": False, "conns": conns, "tree": tree}

        self.engine._poll_node = answer
        app.router.add_get("/ws", websocket)
        return app

    async def connect(self, public, token=None):
        """A socket, and the ``open_hub_marks`` messages it is sent on connecting."""
        self.engine.settings.public = public
        socket = await self.client.ws_connect("/ws", headers={"Cookie": f"asl-rm={token}"} if token else {})
        await socket.send_json({"action": "subscribe", "nodes": [self.EVENT_2]})
        return socket, await self.until_pong(socket)

    async def until_pong(self, socket):
        await socket.send_json({"action": "ping"})
        found = []
        while (message := await socket.receive_json(timeout=5))["type"] != "pong":
            if message["type"] == "open_hub_marks":
                found.append(message["data"])
        return found

    async def told(self, public, token=None):
        socket, found = await self.connect(public, token)
        await socket.close()
        return found

    async def rounds(self, count=2):
        for _ in range(count):
            await self.engine.open_hubs.tick(time.monotonic())


class OpenHubMarkTests(OpenHubMarkApp, AioHTTPTestCase):
    async def test_operators_and_admins_get_the_count_and_viewers_and_nobody_else_do_not(self):
        await self.rounds()
        marked = {self.EVENT_2: {"behind": {self.VISITOR: 1}}}
        for role in ("operator", "admin"):
            self.assertEqual(await self.told("limited", self.log_in(role)), [marked], role)
        self.assertEqual(await self.told("limited", self.log_in("viewer")), [], "viewer")
        for public in ("limited", "read"):
            self.assertEqual(await self.told(public), [], public)

    async def test_the_hubs_count_it_cant_pin_comes_and_goes_live_for_its_operators_only(self):
        self.visitors = [self.VISITOR, self.OTHER]  # together after a start: whose is whose can't be told
        self.behind = ["1957", "1958"]
        operator, found = await self.connect("limited", self.log_in("operator"))
        viewer, from_viewer = await self.connect("read", self.log_in("viewer"))
        visitor, nothing = await self.connect("read")
        self.assertEqual((found, from_viewer, nothing), ([{}], [], []))
        await self.rounds(3)
        self.assertEqual(await self.until_pong(operator), [{self.EVENT_2: {"unplaced": 2}}])
        self.behind = []
        await self.rounds(1)
        self.assertEqual(await self.until_pong(operator), [{}])
        self.assertEqual((await self.until_pong(viewer), await self.until_pong(visitor)), ([], []))
        for socket in (operator, viewer, visitor):
            await socket.close()

    async def test_a_visitor_with_nothing_behind_it_gets_no_mark(self):
        self.behind = []
        await self.rounds()
        self.assertEqual(await self.told("limited", self.log_in("operator")), [{}])


class TwoOpenHubMarkTests(OpenHubMarkApp, AioHTTPTestCase):
    """With two open hubs, an operator gets the marks of the hubs they may control only."""

    def settings(self):
        settings = super().settings()
        settings.node_info(self.EVENT_1).max_behind = 2
        return settings

    def log_in_to(self, name, role, nodes):
        self.auth.create_user(name, "long-password", role, nodes)
        return self.auth.create_session(self.auth.get_user(name))

    async def test_each_hubs_marks_go_to_whoever_may_control_it(self):
        self.on_event_1 = [(self.THIRD, "1958")]
        await self.rounds()
        event_1, event_2 = {self.EVENT_1: {"behind": {self.THIRD: 1}}}, {self.EVENT_2: {"behind": {self.VISITOR: 1}}}
        self.assertEqual(await self.told("limited", self.log_in("admin")), [{**event_1, **event_2}])
        self.assertEqual(await self.told("limited", self.log_in("operator")), [{**event_1, **event_2}])
        self.assertEqual(await self.told("limited", self.log_in_to("event2", "operator", [self.EVENT_2])), [event_2])
        self.assertEqual(await self.told("limited", self.log_in_to("ridge", "operator", ["1990"])), [{}])
        self.assertEqual(await self.told("limited", self.log_in("viewer")), [])
        self.assertEqual(await self.told("read"), [])

    async def test_a_change_on_a_hub_an_operator_may_not_control_sends_them_nothing(self):
        await self.rounds()
        operator, found = await self.connect("limited", self.log_in_to("event2", "operator", [self.EVENT_2]))
        self.assertEqual(found, [{self.EVENT_2: {"behind": {self.VISITOR: 1}}}])
        self.on_event_1 = [(self.THIRD, "1958")]
        await self.rounds(2)
        self.assertEqual(await self.until_pong(operator), [])
        await operator.close()


class NoOpenHubMarkTests(OpenHubMarkApp, AioHTTPTestCase):
    """A site with node roles and no hub with max_behind is sent nothing new, logged in or not."""

    def settings(self):
        settings = super().settings()
        settings.node_info(self.EVENT_2).max_behind = None
        return settings

    async def test_nobody_is_sent_any(self):
        self.assertIsNone(self.engine.open_hubs)
        for role in ("viewer", "operator", "admin"):
            self.assertEqual(await self.told("limited", self.log_in(role)), [], role)
        for public in ("limited", "read"):
            self.assertEqual(await self.told(public), [], public)


class NoRolesOpenHubMarkTests(NoOpenHubMarkTests):
    """A site with no role keys (the stock demo's nodes) is sent nothing new either."""

    EVENT_2 = "1998"

    def settings(self):
        settings = load_settings(STOCK)
        settings.nodes = [NodeConfig(node="1998", host="demo", port=0, user="demo", password="", label="Demo repeater")]
        return settings


class NoRolesSiteTests(SiteApp, AioHTTPTestCase):
    """A site with no role keys (the stock demo's nodes): read is unchanged, limited trims the same keys."""

    def settings(self):
        settings = load_settings(STOCK)
        settings.nodes = [
            NodeConfig(node="1998", host="demo", port=0, user="demo", password="", voters=["1998"], label="Demo repeater"),
            NodeConfig(node="1999", host="demo", port=0, user="demo", password="", label="Second demo"),
        ]
        return settings

    async def test_read_is_unchanged_and_limited_leaves_out_the_same_keys(self):
        _, read = await self.ask("/api/bootstrap", "read")
        self.assertTrue(LEFT_OUT <= set(read))
        self.assertEqual([(node["id"], node["operator"]) for node in read["nodes"]], [("1998", ""), ("1999", "")])
        self.assertIn("host", (await self.ask("/api/health", "read"))[1])
        _, limited = await self.ask("/api/bootstrap", "limited")
        self.assertFalse(LEFT_OUT & set(limited))
        self.assertEqual([(node["id"], "operator" in node) for node in limited["nodes"]], [("1998", False), ("1999", False)])
        self.assertNotIn("host", (await self.ask("/api/health", "limited"))[1])
        self.assertFalse({"login_expires"} & (set(read) | set(limited)))  # #107
        # #285: no node of a site without bridges carries what a bridge carries.
        self.assertFalse({"network_name", "carries", "bridged_to", "talkers", "names_talkers"} & {key for node in read["nodes"] for key in node})

    async def test_a_custom_site_theme_is_served_with_the_colors_it_was_saved_with(self):
        # Fork feature (link class colors, #101): the class colors are filled in the browser, so a
        # custom theme saved before them is served with exactly the keys it has always had.
        saved = {"bg": "#101418", "bg-raise": "#1a1f24", "line": "#2c333a", "text": "#e6e9ec", "muted": "#9aa3ab",
                 "accent": "#7fb4e0", "accent-ink": "#0b0e11", "local": "#f9b13e", "network": "#6dbbe8",
                 "telemetry": "#b8a8d8", "playback": "#b8a8d8", "idle": "#747b83", "linked": "#74c692",
                 "keyed": "#f9b13e", "danger": "#f26a64", "heat": "#e488be", "warn": "#e3cc4a"}
        self.auth.set_setting("theme", json.dumps({"id": "custom", "label": "Club", "colors": saved}))
        _, read = await self.ask("/api/bootstrap", "read")
        self.assertEqual(read["site_theme"], {"id": "custom", "label": "Club", "colors": saved})

    async def test_the_sites_themes_go_to_everyone_as_colors_label_and_font_only(self):
        # #108: public like the site default, which paints the page before anyone logs in.
        theme = {"key": "ab12", "id": "custom", "label": "Club", "colors": {key: "#202020" for key in (
            "bg", "bg-raise", "line", "text", "muted", "accent", "accent-ink", "local", "network", "telemetry",
            "playback", "idle", "linked", "keyed", "danger", "heat", "warn")}, "font": "Club Sans"}
        self.auth.set_setting("site_themes", json.dumps([{**theme, "added_by": "ada", "note": "x"}]))
        expected = [{key: theme[key] for key in ("key", "label", "colors", "font")}]
        for public in ("read", "limited", "none"):
            _, reply = await self.ask("/api/bootstrap", public)
            self.assertEqual(reply["site_themes"], expected, public)

    async def test_a_theme_reset_reaches_everyone_under_every_public_value(self):
        # #170: a visitor's browser keeps a theme pick too, and the login screen is painted with it.
        for public in ("read", "limited", "none"):
            _, reply = await self.ask("/api/bootstrap", public)
            self.assertNotIn("theme_reset", reply, public)
        self.auth.set_setting("theme_reset", "1700000000")
        for public in ("read", "limited", "none"):
            _, reply = await self.ask("/api/bootstrap", public)
            self.assertEqual(reply["theme_reset"], 1700000000, public)

    async def test_the_site_logo_goes_to_everyone_under_every_public_value(self):
        # #156: it names the site, like its title and theme, and the login screen shows it too.
        for public in ("read", "limited", "none"):
            self.assertNotIn("site_logo", (await self.ask("/api/bootstrap", public))[1], public)
        site_logo.save(self.auth, LOGO)
        for public in ("read", "limited", "none"):
            _, reply = await self.ask("/api/bootstrap", public)
            self.assertRegex(reply["site_logo"], r"^[0-9a-f]{12}$", public)  # its version and nothing else
            response = await self.client.get(f"/site/logo?v={reply['site_logo']}")
            self.assertEqual((response.status, response.content_type, await response.read()), (200, "image/png", LOGO), public)

    async def test_nobody_who_isnt_logged_in_may_change_the_site_logo(self):
        site_logo.save(self.auth, LOGO)
        for public in ("read", "limited", "none"):
            self.engine.settings.public = public
            for method in ("POST", "DELETE"):
                response = await self.client.request(method, "/api/site/logo")
                self.assertEqual(response.status, 401, (public, method))
        self.assertEqual(site_logo.load(self.auth), ("image/png", LOGO))

    async def test_a_public_value_added_later_keeps_the_site_logo_to_people_who_are_logged_in(self):
        site_logo.save(self.auth, LOGO)
        token = self.log_in("viewer")
        for asked_with, status in ((None, 404), (token, 200)):
            _, reply = await self.ask("/api/bootstrap", "later", asked_with)
            self.assertEqual("site_logo" in reply, status == 200)
            response = await self.client.get("/site/logo", headers={"Cookie": f"asl-rm={asked_with}"} if asked_with else {})
            self.assertEqual(response.status, status)


class LinkClassTests(SiteApp, AioHTTPTestCase):
    """Class tags (#72) are how the network is used: limited sends them to everyone. Membership isn't
    a login. Connection history is off here, so nobody who dialed in is a Member."""

    HUB, NET, VISITOR = "1993", "1983", "1984"

    async def get_application(self):
        app = await super().get_application()
        self.history = HistoryStore(Path(self.tmp.name) / "history.db")
        self.engine.history = self.history
        self.engine.settings.history_enabled = True
        polls = {}

        async def poll_node(node):
            return polls.get(node) or {"node": node, "online": True, "conns": []}

        self.polls = polls
        self.engine._poll_node = poll_node
        app.router.add_get("/ws", websocket)
        return app

    async def asyncTearDown(self):
        self.history.close()
        await super().asyncTearDown()

    @staticmethod
    def conn(node, direction, ptt=False):
        return {"node": node, "desc": "", "direction": direction, "elapsed": "00:01:00", "state": "ESTABLISHED",
                "mode": "Transceive", "ptt": ptt, "since_key": 1 if ptt else -1, "since_unkey": -1}

    async def test_not_logged_in_gets_class_tags_on_hub_rows_and_in_last_heard_with_limited(self):
        self.polls[self.HUB] = {"node": self.HUB, "online": True, "conns": [
            self.conn(PARTNER_HUB, "IN"), self.conn(self.VISITOR, "IN"), self.conn(self.NET, "OUT", ptt=True),
        ]}
        await self.engine._poll_group([self.HUB], set(self.engine.settings.monitored_ids()))
        self.engine.settings.public = "limited"
        socket = await self.client.ws_connect("/ws")
        await socket.send_json({"action": "subscribe", "nodes": [self.HUB]})
        while (message := await socket.receive_json(timeout=5))["type"] != "snapshot":
            pass
        await socket.close()
        classes = {row["node"]: row["class"] for row in message["data"]["conns"]}
        self.assertEqual(classes, {PARTNER_HUB: "partner", self.VISITOR: "visitor", self.NET: "linked"})
        _, heard = await self.ask(f"/api/heard?nodes={self.HUB}", "limited")
        self.assertEqual([(item["source"], item["class"]) for item in heard["live"]], [(self.NET, "linked")])

    async def test_not_logged_in_gets_the_nodes_behind_a_linked_net_with_limited(self):
        # #79: the hub reaches 23 nodes, the visitor and the net with 21 behind it.
        self.polls[self.HUB] = {"node": self.HUB, "online": True, "direct": 2, "linked": 23, "conns": [
            self.conn(self.VISITOR, "IN"), self.conn(self.NET, "OUT", ptt=True),
        ]}
        await self.engine._poll_group([self.HUB], set(self.engine.settings.monitored_ids()))
        self.engine.settings.public = "limited"
        socket = await self.client.ws_connect("/ws")
        await socket.send_json({"action": "subscribe", "nodes": [self.HUB]})
        while (message := await socket.receive_json(timeout=5))["type"] != "snapshot":
            pass
        await socket.close()
        self.assertEqual({row["node"]: row.get("linked") for row in message["data"]["conns"]},
                         {self.VISITOR: None, self.NET: 21})
        _, heard = await self.ask(f"/api/heard?nodes={self.HUB}", "limited")
        self.assertEqual([(item["source"], item["linked"]) for item in heard["live"]], [(self.NET, 21)])


class NodeTreeTests(SiteApp, AioHTTPTestCase):
    """A node's tree as node numbers (#244) is for the open hub watch on the server. It names every
    node behind each visitor, so the socket sends it to nobody: not logged in, logged in, or on the replay."""

    HUB, NET, VISITOR = "1993", "1983", "1984"
    TREE = ["1901", "1950", "1983", "1984", "3000002"]

    async def get_application(self):
        app = await super().get_application()

        async def poll_node(node):
            return {"node": node, "online": True, "direct": 2, "linked": len(self.TREE), "tree": list(self.TREE),
                    "conns": [LinkClassTests.conn(self.VISITOR, "IN"), LinkClassTests.conn(self.NET, "OUT")]}

        self.engine._poll_node = poll_node
        app.router.add_get("/ws", websocket)
        return app

    async def snapshot(self, socket):
        """The next snapshot; every message before it must leave out the nodes behind the hub's links too."""
        while (message := await socket.receive_json(timeout=5))["type"] != "snapshot":
            self.assertFalse({"1901", "1950", "3000002"} & set(json.dumps(message).replace('"', " ").split()), message)
        return message["data"]

    async def test_no_page_gets_the_tree_only_its_count(self):
        operator = self.log_in("operator")
        watched = set(self.engine.settings.monitored_ids())
        for public in ("limited", "read"):
            self.engine.settings.public = public
            for token in (None, operator):
                await self.engine._poll_group([self.HUB], watched)
                socket = await self.client.ws_connect("/ws", headers={"Cookie": f"asl-rm={token}"} if token else {})
                await socket.send_json({"action": "subscribe", "nodes": [self.HUB]})
                replayed = await self.snapshot(socket)  # to a page opened after the poll
                await self.engine._poll_group([self.HUB], watched)
                sent = await self.snapshot(socket)  # as it is polled
                await socket.close()
                for data in (replayed, sent):
                    self.assertNotIn("tree", data, (public, token))
                    self.assertEqual(data["linked"], 5)
                    self.assertFalse({"1901", "1950", "3000002"} & set(json.dumps(data).replace('"', " ").split()))


class NoRolesNodeTreeTests(NodeTreeTests):
    """The same on a site with no role keys: its snapshots reach the page as before."""

    HUB = "1998"
    settings = NoRolesSiteTests.settings


class SiteTagTests(SiteApp, AioHTTPTestCase):
    """The site tag (#78) names the site that publishes the page: limited sends it to everyone, beside
    a partner's operator tag (#103)."""

    def settings(self):
        settings = load_settings(HUB_DEMO)
        settings.site_tag = "HDC"
        return settings

    async def test_not_logged_in_gets_the_site_tag_on_our_nodes_with_limited(self):
        _, limited = await self.ask("/api/bootstrap", "limited")
        _, read = await self.ask("/api/bootstrap", "read")
        tags = {node["id"]: node.get("site_tag") for node in limited["nodes"]}
        self.assertEqual(tags, {node["id"]: node.get("site_tag") for node in read["nodes"]})
        self.assertEqual(tags, {"1993": "HDC", "1994": "HDC", "1995": "HDC", "1988": "HDC", "1990": "HDC", "1991": "HDC",
                                "1992": "HDC", "1996": None, PARTNER_HUB: None})


class SiteTagColorTests(SiteApp, AioHTTPTestCase):
    """Site tag colors (#101) go with the tags: limited sends the site tag's color and a partner's
    to everyone, since it sends both tags (#103)."""

    def settings(self):
        settings = load_settings(HUB_DEMO)
        settings.site_tag = "HDC"
        settings.site_tag_colors = {"HDC": "#22aa66", "VRA": "#c0632b"}
        return settings

    async def test_not_logged_in_gets_the_site_tags_and_the_partners_color_with_limited(self):
        _, limited = await self.ask("/api/bootstrap", "limited")
        self.assertEqual(limited["site_tag_colors"], {"HDC": "#22aa66", "VRA": "#c0632b"})
        _, read = await self.ask("/api/bootstrap", "read")
        self.assertEqual(read["site_tag_colors"], {"HDC": "#22aa66", "VRA": "#c0632b"})
        _, logged_in = await self.ask("/api/bootstrap", "limited", self.log_in("viewer"))
        self.assertEqual(logged_in["site_tag_colors"], {"HDC": "#22aa66", "VRA": "#c0632b"})

    async def test_a_partners_color_alone_is_sent_with_limited(self):
        self.engine.settings.site_tag_colors = {"VRA": "#c0632b"}
        _, limited = await self.ask("/api/bootstrap", "limited")
        self.assertEqual(limited["site_tag_colors"], {"VRA": "#c0632b"})


class FrequencyTests(SiteApp, AioHTTPTestCase):
    """A repeater's frequency (#87) is public, like its label: limited sends it to everyone, the
    partner repeater's included."""

    async def test_not_logged_in_gets_the_frequencies_with_limited(self):
        _, limited = await self.ask("/api/bootstrap", "limited")
        _, read = await self.ask("/api/bootstrap", "read")
        frequencies = {node["id"]: node["frequency"] for node in limited["nodes"]}
        self.assertEqual(frequencies, {node["id"]: node["frequency"] for node in read["nodes"]})
        self.assertEqual({node: frequencies[node] for node in ("1990", "1991", "1992", "1996")},
                         {"1990": "147.300", "1991": "448.500", "1992": "", "1996": "146.940"})


class SharedLabelTests(SiteApp, AioHTTPTestCase):
    """The labels that tell nodes with the same one apart (#168) go wherever the label goes: limited
    sends them to everyone, a partner's included."""

    def settings(self):
        settings = load_settings(HUB_DEMO)
        settings.site_tag = "HDC"
        for node in settings.nodes:
            if node.node in ("1990", "1991", "1992", "1996"):
                node.label = "Ridge Hill"
            if node.node == "1996":
                node.network.frequency = ""
        return settings

    async def test_not_logged_in_gets_them_with_limited(self):
        _, limited = await self.ask("/api/bootstrap", "limited")
        _, read = await self.ask("/api/bootstrap", "read")
        shown = {node["id"]: node["display_label"] for node in limited["nodes"] if "display_label" in node}
        self.assertEqual(shown, {"1990": "Ridge Hill .3", "1991": "Ridge Hill .5", "1992": "Ridge Hill · HDC", "1996": "Ridge Hill · VRA"})
        self.assertEqual(shown, {node["id"]: node["display_label"] for node in read["nodes"] if "display_label" in node})


class ToneTests(SiteApp, AioHTTPTestCase):
    """A repeater's tone (#95) is public, like its frequency: limited sends it to everyone, the
    partner repeater's included, and a node without one carries no tone key."""

    async def test_not_logged_in_gets_the_tones_with_limited(self):
        _, limited = await self.ask("/api/bootstrap", "limited")
        _, read = await self.ask("/api/bootstrap", "read")
        tones = {node["id"]: node["tone"] for node in limited["nodes"] if "tone" in node}
        self.assertEqual(tones, {node["id"]: node["tone"] for node in read["nodes"] if "tone" in node})
        self.assertEqual(tones, {"1990": "100.0", "1996": "123.0"})


class NodeButtonTests(SiteApp, AioHTTPTestCase):
    """The node buttons (#116) draw a repeater's site or partner tag and frequency from the startup
    data's nodes, which limited already sends: a visitor gets the same nodes as read gives, and nothing new."""

    def settings(self):
        settings = load_settings(HUB_DEMO)
        settings.site_tag = "HDC"
        settings.site_tag_colors = {"HDC": "#22aa66", "VRA": "#c0632b"}
        return settings

    async def test_not_logged_in_gets_the_same_nodes_as_read_with_limited(self):
        _, limited = await self.ask("/api/bootstrap", "limited")
        _, read = await self.ask("/api/bootstrap", "read")
        # limited leaves out an empty operator key, as before #103; otherwise the nodes are read's.
        self.assertEqual(limited["nodes"], [{key: value for key, value in node.items() if key != "operator" or value}
                                            for node in read["nodes"]])
        self.assertEqual(limited["site_tag_colors"], read["site_tag_colors"])
        buttons = [(node["id"], node["label"], node.get("site_tag") or node.get("operator"), node["frequency"])
                   for node in limited["nodes"] if node["role"] == "repeater"]
        self.assertEqual(buttons, [("1990", "Ridge Hill", "HDC", "147.300"), ("1991", "Mesa Peak", "HDC", "448.500"),
                                   ("1992", "Canyon Point", "HDC", ""), ("1996", "Valley", "VRA", "146.940")])

    async def test_not_logged_in_gets_the_same_node_groups_as_read_with_limited(self):
        # #216: with the map on, the buttons move into Settings, which everyone has, groups and all.
        # They come from the startup data's groups, which limited already sends: the move adds nothing to it.
        self.engine.settings.groups = [GroupConfig("Club repeaters", ["1990", "1991", "1992"])]
        _, limited = await self.ask("/api/bootstrap", "limited")
        _, read = await self.ask("/api/bootstrap", "read")
        self.assertEqual(limited["groups"], read["groups"])
        self.assertEqual(limited["groups"], [{"name": "Club repeaters", "nodes": ["1990", "1991", "1992"], "system": "Groups"}])
        self.assertIn("network_map", limited)


class NoRolesNodeButtonTests(SiteApp, AioHTTPTestCase):
    """A site with no role keys keeps its node buttons: no node is a repeater or carries a tag, so each button is its
    label alone, as before (#116)."""

    def settings(self):
        return NoRolesSiteTests.settings(self)

    async def test_no_node_is_a_repeater_or_tagged(self):
        for public in ("read", "limited"):
            _, reply = await self.ask("/api/bootstrap", public)
            self.assertFalse(reply["network"])
            self.assertNotIn("site_tag_colors", reply)
            self.assertEqual([(node["id"], node["role"], node.get("operator", ""), "site_tag" in node) for node in reply["nodes"]],
                             [("1998", "", "", False), ("1999", "", "", False)])


class DirectoryToneTests(SiteApp, AioHTTPTestCase):
    """Tones from AllStarLink's directory (#98) are public too: limited sends them to everyone, on our
    own nodes in the startup data and on every link of the socket's snapshots."""

    HUB, OUTSIDE = "1993", "1981"

    def settings(self):
        settings = super().settings()
        settings.tones = "asl"
        return settings

    async def get_application(self):
        app = await super().get_application()
        # A copy of the directory from an earlier download; with no client session the engine only reads it.
        lines = ("1981\tN0OUT\t37.1\t-113.5\tElsewhere\tHome station\t88.5", "1991\tN0MSA\t\t\t\tMesa Peak\t131.8")
        (Path(self.tmp.name) / "asl-mapdata.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
        await self.engine.refresh_tones()

        async def poll_node(node):
            conns = [LinkClassTests.conn(self.OUTSIDE, "IN")] if node == self.HUB else []
            return {"node": node, "online": True, "conns": conns}

        self.engine._poll_node = poll_node
        app.router.add_get("/ws", websocket)
        return app

    async def test_not_logged_in_gets_directory_tones_with_limited(self):
        _, limited = await self.ask("/api/bootstrap", "limited")
        _, read = await self.ask("/api/bootstrap", "read")
        tones = {node["id"]: node["tone"] for node in limited["nodes"] if "tone" in node}
        self.assertEqual(tones, {node["id"]: node["tone"] for node in read["nodes"] if "tone" in node})
        self.assertEqual(tones, {"1990": "100.0", "1991": "131.8", "1996": "123.0"})
        await self.engine._poll_group([self.HUB], {self.HUB})
        self.engine.settings.public = "limited"
        socket = await self.client.ws_connect("/ws")
        await socket.send_json({"action": "subscribe", "nodes": [self.HUB]})
        while (message := await socket.receive_json(timeout=5))["type"] != "snapshot":
            pass
        await socket.close()
        self.assertEqual([(row["node"], row.get("tone")) for row in message["data"]["conns"]], [(self.OUTSIDE, "88.5")])


class SocketCapApp(SiteApp):
    """Live connections through the real app, each arriving from the trusted local proxy for a forwarded-for address."""

    ADDRESS = "203.0.113.5"

    async def get_application(self):
        app = await super().get_application()
        app.router.add_get("/ws", websocket)
        self.sockets = []
        return app

    async def asyncTearDown(self):
        for socket in self.sockets:
            await socket.close()
        await super().asyncTearDown()

    async def connect(self, address=ADDRESS, token=None):
        headers = {"X-Forwarded-For": f"198.51.100.1, {address}"}
        if token:
            headers["Cookie"] = f"asl-rm={token}"
        socket = await self.client.ws_connect("/ws", headers=headers)
        self.sockets.append(socket)
        return socket

    async def refused(self, address=ADDRESS):
        """The status of a connection the server refuses before the upgrade."""
        # Only the dashboard's own: on a busy machine asyncio's debug mode warns of a step that took long.
        with self.assertNoLogs("asl_rm", "WARNING"):
            with self.assertRaises(WSServerHandshakeError) as caught:
                await self.connect(address)
        return caught.exception.status

    async def fill(self, public, address=ADDRESS):
        self.engine.settings.public = public
        for _ in range(SOCKETS_PER_ADDRESS):
            await self.connect(address)


class LimitedSocketCapTests(SocketCapApp, AioHTTPTestCase):
    async def test_not_logged_in_is_refused_past_the_cap_for_its_forwarded_address(self):
        await self.fill("limited")
        self.assertEqual(await self.refused(), 429)
        # Another address behind the same proxy has its own slots.
        await self.connect("192.0.2.7")

    async def test_closing_a_socket_frees_its_slot(self):
        await self.fill("limited")
        await self.sockets.pop().close()
        # The server frees the slot once its handler sees the close; retry until it has (a round trip each).
        for _ in range(50):
            try:
                await self.connect()
                break
            except WSServerHandshakeError as exc:
                self.assertEqual(exc.status, 429)
        else:
            self.fail("the closed socket's slot was never freed")
        self.assertEqual(await self.refused(), 429)

    async def test_a_logged_in_user_from_the_same_address_is_not_capped(self):
        token = self.log_in("viewer")
        await self.fill("limited")
        for _ in range(SOCKETS_PER_ADDRESS + 1):
            await self.connect(token=token)
        self.assertEqual(await self.refused(), 429)

    async def test_requests_that_never_upgrade_hold_no_slot(self):
        self.engine.settings.public = "limited"
        for _ in range(SOCKETS_PER_ADDRESS + 1):
            response = await self.client.get("/ws", headers={"X-Forwarded-For": self.ADDRESS})
            self.assertEqual(response.status, 400)
        await self.fill("limited")
        self.assertEqual(await self.refused(), 429)

    async def test_read_has_no_cap(self):
        await self.fill("read")
        await self.connect()


class IPv6SocketCapTests(SocketCapApp, AioHTTPTestCase):
    """IPv6 clients count per /64, since a client with a /64 can pick any address in it (#64)."""

    def spread(self, count, network="2001:db8:1:2"):
        return [f"{network}::{index + 1:x}" for index in range(count)]

    async def test_addresses_in_one_64_share_the_cap(self):
        self.engine.settings.public = "limited"
        for address in self.spread(SOCKETS_PER_ADDRESS):
            await self.connect(address)
        self.assertEqual(await self.refused("2001:db8:1:2:ffff::99"), 429)

    async def test_each_64_has_its_own_cap(self):
        self.engine.settings.public = "limited"
        for address in self.spread(SOCKETS_PER_ADDRESS):
            await self.connect(address)
        for address in self.spread(SOCKETS_PER_ADDRESS, "2001:db8:1:3"):
            await self.connect(address)
        self.assertEqual(await self.refused("2001:db8:1:3::99"), 429)

    async def test_ipv4_still_counts_per_address(self):
        await self.fill("limited", "203.0.113.5")
        await self.fill("limited", "203.0.113.6")
        self.assertEqual(await self.refused("203.0.113.5"), 429)

    async def test_a_logged_in_user_from_a_full_64_is_not_capped(self):
        token = self.log_in("viewer")
        self.engine.settings.public = "limited"
        for address in self.spread(SOCKETS_PER_ADDRESS):
            await self.connect(address)
        await self.connect("2001:db8:1:2::99", token=token)
        self.assertEqual(await self.refused("2001:db8:1:2::99"), 429)

    async def test_read_has_no_cap(self):
        self.engine.settings.public = "read"
        for address in self.spread(SOCKETS_PER_ADDRESS + 1):
            await self.connect(address)


class NoRolesSocketTests(SocketCapApp, AioHTTPTestCase):
    """The stock demo's nodes with read: no cap, as before."""

    settings = NoRolesSiteTests.settings

    async def test_read_has_no_cap(self):
        await self.fill("read")
        await self.connect()


if __name__ == "__main__":
    unittest.main()
