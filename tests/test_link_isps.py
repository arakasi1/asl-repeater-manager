"""Link ISPs (fork feature, arakasi1/sm-elite#89): each link's session ISP on hub rows, repeater tiles and Last heard's
app users, to exactly those who see ISPs on the Connections page, through the HTTP app with polls answered in the test."""

import json
import tempfile
import time
import unittest
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase

from smelite.astdb import NodeDirectory
from smelite.auth import AuthStore
from smelite.config import NodeConfig, load_settings
from smelite.history import HistoryStore, Keyup
from smelite.monitor import Engine
from smelite.server import bootstrap, forwarded, guard, headers, heard, link_isps, sessions_list, websocket
from smelite.sessions import SessionStore

REPO = Path(__file__).resolve().parents[1]
HUB_DEMO = REPO / "config" / "hub-demo" / "smelite.ini"
STOCK = REPO / "config" / "smelite.ini"

# The hub demo's made-up nodes: a hub and an event hub, three repeaters (Canyon in no hub), outside nodes, app users.
HUB, EVENT, RIDGE, MESA, CANYON = "1993", "1994", "1990", "1991", "1992"
OUTSIDE, NET, FAR, APP, GUEST = "1981", "1983", "1985", "N0APP", "N0GST"


class FakeIsp:
    """An ISP database (smelite.isp.IspLookup) with fixed answers."""

    def __init__(self, names):
        self.names = names

    def available(self):
        return True

    def lookup(self, ip):
        return self.names.get(ip, "")


# Every address the polls carry, and the ISP the fixture database names for it. Mesa links in over a tailnet
# (CGNAT), so it gets none even though the database has an answer.
ISPS = {
    "44.1.0.81": "Example Telecom",
    "44.1.0.40": "Space Exploration Technologies Corporation",
    "44.1.0.90": "Example Fiber",
    "100.64.0.91": "Tailnet Provider",
    "44.1.0.83": "EXAMPLE CABLE COMMUNICATIONS, LLC",
    "44.1.0.41": "Guest Wireless",
    "44.1.0.85": "Far Away Broadband",
    "44.1.0.93": "Hub Provider",
}
# How /api/isps sends them: the full name and the short one the page shows (smelite.isp_names).
TELECOM = {"name": "Example Telecom", "short": "Example Telecom"}
MOBILE = {"name": "Space Exploration Technologies Corporation", "short": "Starlink"}
FIBER = {"name": "Example Fiber", "short": "Example Fiber"}
CABLE = {"name": "EXAMPLE CABLE COMMUNICATIONS, LLC", "short": "Example Cable"}
GUEST_ISP = {"name": "Guest Wireless", "short": "Guest Wireless"}
FAR_ISP = {"name": "Far Away Broadband", "short": "Far Away Broadband"}
# Neither the full names nor the short ones may reach anyone who doesn't see ISPs.
NAMES = set(ISPS.values()) | {"Starlink", "Example Cable"}


def conn(node, ip, direction="IN", ptt=False):
    return {"node": node, "desc": "", "ip": ip, "direction": direction, "elapsed": "00:01:00", "state": "ESTABLISHED",
            "mode": "Transceive", "ptt": ptt, "since_key": 1 if ptt else -1, "since_unkey": -1}


def links(app_keyed=False):
    """Each node's poll: the hub with an outside node, an app user and two repeaters; the event hub with a net and
    a second app user; Canyon on an outside node it dialed, in no hub."""
    return {
        HUB: [conn(OUTSIDE, "44.1.0.81"), conn(APP, "44.1.0.40", ptt=app_keyed), conn(RIDGE, "44.1.0.90"),
              conn(MESA, "100.64.0.91")],
        EVENT: [conn(NET, "44.1.0.83", "OUT"), conn(GUEST, "44.1.0.41")],
        RIDGE: [conn(HUB, "44.1.0.93", "OUT")],
        MESA: [conn(HUB, "44.1.0.93", "OUT")],
        CANYON: [conn(FAR, "44.1.0.85", "OUT")],
    }


class IspApp:
    """The real middlewares and handlers on the hub demo's nodes (not demo mode), connection history and Last heard on."""

    def settings(self):
        return load_settings(HUB_DEMO)

    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        data = Path(self.tmp.name)
        settings = self.settings()
        settings.demo = False
        settings.data_dir = data
        settings.sessions_enabled = True
        settings.history_enabled = True
        self.auth = AuthStore(data / "smelite.db")
        self.store = SessionStore(data / "sessions.db")
        self.history = HistoryStore(data / "history.db")
        self.engine = Engine(settings, auth=self.auth, directory=NodeDirectory(data / "astdb.txt", data / "private.txt", "", 15),
                             sessions=self.store, history=self.history)
        self.engine.sessions.isp = FakeIsp(ISPS)
        self.polls = links()

        async def answer(node_id):
            return {"node": node_id, "online": True, "rx_keyed": False, "conns": self.polls.get(node_id, [])}

        self.engine._poll_node = answer
        app = web.Application(middlewares=[forwarded, headers, guard])
        app["engine"] = self.engine
        for path, handler in (("/api/bootstrap", bootstrap), ("/api/heard", heard), ("/api/sessions", sessions_list),
                              ("/api/isps", link_isps), ("/ws", websocket)):
            app.router.add_get(path, handler)
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.auth.close()
        self.store.close()
        self.history.close()
        self.tmp.cleanup()

    async def poll(self):
        watched = set(self.engine.settings.monitored_ids())
        for group in self.engine._host_groups(sorted(watched)):
            await self.engine._poll_group(group, watched)

    def log_in(self, name, role, nodes=None):
        self.auth.create_user(name, "long-password", role, nodes)
        return self.auth.create_session(self.auth.get_user(name))

    async def get(self, path, public="read", token=None):
        self.engine.settings.public = public
        response = await self.client.get(path, headers={"Cookie": f"smelite={token}"} if token else {})
        return response.status, await response.text()

    async def isps(self, token=None, heard=(), public="read"):
        query = f"?heard={','.join(heard)}" if heard else ""
        status, text = await self.get(f"/api/isps{query}", public, token)
        return status, json.loads(text)

    async def socket_text(self, public="read", token=None):
        """Everything a page watching every node is sent: the replay, then a poll in which the app user keys up."""
        self.engine.settings.public = public
        socket = await self.client.ws_connect("/ws", headers={"Cookie": f"smelite={token}"} if token else {})
        await socket.send_json({"action": "subscribe", "nodes": self.engine.settings.monitored_ids()})
        received = await self.until_pong(socket)
        self.polls = links(app_keyed=True)
        await self.poll()
        self.polls = links()
        await self.poll()
        received += await self.until_pong(socket)
        await socket.close()
        return received

    @staticmethod
    async def until_pong(socket):
        await socket.send_json({"action": "ping"})
        texts = []
        while True:
            message = await socket.receive_str(timeout=5)
            if json.loads(message) == {"type": "pong"}:
                return texts
            texts.append(message)


def heard_key(node, source, started):
    return f"{node}:{source}:{started}"


class LinkIspTests(IspApp, AioHTTPTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.poll()
        now = time.time()
        # An app user's key-up on the hub during its session, a node's, the second app user's on the event hub, and
        # a key-up by the app user from before this session (an hour ago), when nothing was known about its address.
        self.app_keyup = heard_key(HUB, APP, round(now - 10, 1))
        self.node_keyup = heard_key(HUB, OUTSIDE, round(now - 20, 1))
        self.guest_keyup = heard_key(EVENT, GUEST, round(now - 15, 1))
        self.old_keyup = heard_key(HUB, APP, round(now - 3600, 1))
        for key in (self.app_keyup, self.node_keyup, self.guest_keyup, self.old_keyup):
            node, source, started = key.split(":")
            self.history.add(Keyup(node=node, source=source, desc="", started=float(started), ended=float(started) + 4))
        self.keyups = (self.app_keyup, self.node_keyup, self.guest_keyup, self.old_keyup)

    async def test_an_admin_gets_every_links_isp_and_app_users_in_last_heard(self):
        status, reply = await self.isps(self.log_in("boss", "admin"), self.keyups)
        self.assertEqual(status, 200, reply)
        self.assertEqual(reply["links"], {
            HUB: {OUTSIDE: TELECOM, APP: MOBILE, RIDGE: FIBER},
            EVENT: {NET: CABLE, GUEST: GUEST_ISP},
            CANYON: {FAR: FAR_ISP},
        })
        # A node's key-up gets none, and neither does the app user's from before its session.
        self.assertEqual(reply["heard"], {self.app_keyup: MOBILE, self.guest_keyup: GUEST_ISP})

    async def test_an_operator_on_every_node_sees_what_an_admin_sees(self):
        _, admin = await self.isps(self.log_in("boss", "admin"), self.keyups)
        status, reply = await self.isps(self.log_in("op", "operator"), self.keyups)
        self.assertEqual((status, reply), (200, admin))

    async def test_an_operator_limited_to_one_hub_sees_isps_only_there(self):
        status, reply = await self.isps(self.log_in("op", "operator", [HUB]), self.keyups)
        self.assertEqual(status, 200, reply)
        self.assertEqual(reply["links"], {
            HUB: {OUTSIDE: TELECOM, APP: MOBILE, RIDGE: FIBER},
        })
        self.assertEqual(reply["heard"], {self.app_keyup: MOBILE})

    async def test_a_link_from_a_tailnet_address_has_no_isp_stored_or_shown(self):
        _, reply = await self.isps(self.log_in("boss", "admin"))
        self.assertNotIn(MESA, reply["links"][HUB])
        _, text = await self.get("/api/sessions", token=self.log_in("op", "operator"))
        mesa = [item for item in json.loads(text)["items"] if item["remote"] == MESA]
        self.assertEqual([(item["ip"], item["isp"]) for item in mesa], [("100.64.0.91", "")])

    async def test_the_sites_own_short_names_come_first(self):
        # A site's [sessions] isp_names (full names held in lower case) beats the built-in table and the trimming.
        self.engine.settings.isp_names = {"space exploration technologies corporation": "Sat Internet",
                                          "example fiber": "The Fiber Co-op"}
        _, reply = await self.isps(self.log_in("boss", "admin"), [self.app_keyup])
        self.assertEqual(reply["links"][HUB][APP], {"name": MOBILE["name"], "short": "Sat Internet"})
        self.assertEqual(reply["links"][HUB][RIDGE], {"name": "Example Fiber", "short": "The Fiber Co-op"})
        self.assertEqual(reply["links"][EVENT][NET], CABLE)
        self.assertEqual(reply["heard"][self.app_keyup]["short"], "Sat Internet")

    async def test_the_connections_page_gets_short_names_only_beside_the_isp(self):
        _, text = await self.get("/api/sessions", token=self.log_in("op", "operator"))
        items = {item["remote"]: item for item in json.loads(text)["items"]}
        self.assertEqual((items[APP]["isp"], items[APP]["isp_short"]), (MOBILE["name"], "Starlink"))
        self.assertEqual((items[NET]["isp"], items[NET]["isp_short"]), (CABLE["name"], "Example Cable"))
        self.assertEqual((items[MESA]["isp"], items[MESA]["isp_short"]), ("", ""))
        # An operator limited to the hub gets other nodes' sessions without the ISP or its short name.
        _, text = await self.get("/api/sessions", token=self.log_in("op2", "operator", [HUB]))
        items = json.loads(text)["items"]
        self.assertTrue(items)
        for item in items:
            self.assertEqual("isp" in item, item["node"] == HUB, item)
            self.assertEqual("isp_short" in item, item["node"] == HUB, item)

    async def test_a_link_kept_on_the_hub_end_is_not_shown_on_the_repeaters_side(self):
        # Ridge's own view of its hub link carries the hub's address, but the session (and its ISP) is the hub's.
        _, reply = await self.isps(self.log_in("boss", "admin"))
        self.assertNotIn(RIDGE, reply["links"])
        self.assertNotIn("Hub Provider", json.dumps(reply))

    async def test_heard_rows_that_dont_parse_or_name_unknown_nodes_are_ignored(self):
        token = self.log_in("boss", "admin")
        odd = ["junk", f"{HUB}:{APP}", f"{HUB}:{APP}:soon", f"1234:{APP}:{time.time()}", f"{HUB}:bad name:{time.time()}"]
        status, reply = await self.isps(token, [*odd, self.app_keyup])
        self.assertEqual(status, 200, reply)
        self.assertEqual(reply["heard"], {self.app_keyup: MOBILE})

    async def test_only_so_many_heard_rows_are_looked_up_per_call(self):
        token = self.log_in("boss", "admin")
        filler = [heard_key(HUB, f"N0X{index:03d}", 1.0) for index in range(200)]
        _, reply = await self.isps(token, [*filler, self.app_keyup])
        self.assertEqual(reply["heard"], {})
        _, reply = await self.isps(token, [self.app_keyup, *filler])
        self.assertEqual(reply["heard"], {self.app_keyup: MOBILE})

    async def test_viewers_and_visitors_get_no_isp_anywhere(self):
        audiences = [("viewer", "read", self.log_in("look", "viewer")), ("visitor", "read", None),
                     ("viewer under limited", "limited", self.log_in("look2", "viewer"))]
        for name, public, token in audiences:
            texts = [
                (await self.get("/api/bootstrap", public, token))[1],
                (await self.get(f"/api/heard?nodes={','.join(self.engine.settings.monitored_ids())}", public, token))[1],
                (await self.get("/api/sessions", public, token))[1],
                *await self.socket_text(public, token),
            ]
            # They do get the links and the app user's key-up, just not the ISPs behind them.
            types = {json.loads(text).get("type") for text in texts[3:]}
            self.assertLessEqual({"snapshot", "network_view", "heard"}, types, name)
            self.assertTrue(any(APP in text for text in texts[1:2]), name)
            self.assertNotIn("isp_short", texts[2], name)
            for text in texts:
                for isp in NAMES:
                    self.assertNotIn(isp, text, (name, text[:200]))
            status, reply = await self.isps(token, self.keyups, public)
            self.assertEqual((status, reply), (403, {"error": "operator login required"}), name)

    async def test_the_refusal_is_the_same_with_no_isps_known_or_history_off(self):
        token = self.log_in("look", "viewer")
        _, before = await self.isps(token, self.keyups)
        self.engine.sessions = None
        self.assertEqual(await self.isps(token, self.keyups), (403, before))
        self.assertEqual(await self.isps(None, self.keyups), (403, before))

    async def test_with_history_off_operators_are_told_so(self):
        token = self.log_in("boss", "admin")
        self.engine.sessions = None
        self.assertEqual(await self.isps(token, self.keyups), (200, {"enabled": False}))

    async def test_the_startup_data_is_unchanged(self):
        # Nothing ISP-related is added to the startup data: the page asks /api/isps when it may see them.
        _, text = await self.get("/api/bootstrap", token=self.log_in("boss", "admin"))
        self.assertNotIn("isp", text.lower())


class NoRolesTests(IspApp, AioHTTPTestCase):
    """The stock demo's nodes, no role keys: hub rows and tiles don't exist, but Last heard's app users get their ISP
    once connection history is on, as on any site."""

    NODE = "1998"

    def settings(self):
        settings = load_settings(STOCK)
        settings.nodes = [
            NodeConfig(node="1998", host="demo", port=0, user="demo", password="", label="Demo repeater"),
            NodeConfig(node="1999", host="demo", port=0, user="demo", password="", label="Second demo"),
        ]
        return settings

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.polls = {self.NODE: [conn(OUTSIDE, "44.1.0.81", "OUT"), conn(APP, "44.1.0.40")]}
        await self.poll()
        self.keyup = heard_key(self.NODE, APP, round(time.time() - 10, 1))
        self.history.add(Keyup(node=self.NODE, source=APP, desc="", started=float(self.keyup.split(":")[2]),
                               ended=time.time() - 6))

    async def test_an_app_users_key_up_gets_its_isp_for_an_admin(self):
        status, reply = await self.isps(self.log_in("boss", "admin"), [self.keyup])
        self.assertEqual(status, 200, reply)
        self.assertEqual(reply["heard"], {self.keyup: MOBILE})
        self.assertEqual(reply["links"], {self.NODE: {OUTSIDE: TELECOM, APP: MOBILE}})

    async def test_a_visitor_gets_none(self):
        self.assertEqual((await self.isps(None, [self.keyup]))[0], 403)
        for text in await self.socket_text():
            for isp in NAMES:
                self.assertNotIn(isp, text)


if __name__ == "__main__":
    unittest.main()
