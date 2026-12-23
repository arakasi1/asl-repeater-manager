"""Fork feature (bridges, arakasi1/sm-elite#228): a bridge's card names its mode and talkgroup, through the HTTP app."""

import json
import tempfile
import unittest
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase

from smelite.astdb import NodeDirectory
from smelite.auth import AuthStore
from smelite.config import NodeConfig, load_settings
from smelite.dvswitch import DVSwitch
from smelite.monitor import Engine
from smelite.server import bootstrap, dvswitch_get, dvswitch_mode, dvswitch_tune, forwarded, guard, headers, websocket

CONFIG = Path(__file__).resolve().parent.parent / "config"
HUB_DEMO = CONFIG / "hub-demo" / "smelite.ini"
STOCK = CONFIG / "smelite.ini"
HUB, BRIDGE = "1993", "1988"


class BridgeApp:
    """The hub demo in demo mode (its bridge 1988 on DMR, made-up talkgroup 64999), with the live connection."""

    CONFIG = HUB_DEMO

    def settings(self):
        settings = load_settings(self.CONFIG)
        settings.demo = True
        return settings

    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        data = Path(self.tmp.name)
        settings = self.settings()
        settings.data_dir = data
        settings.sessions_enabled = False
        self.auth = AuthStore(data / "smelite.db")
        self.engine = Engine(settings, auth=self.auth, directory=NodeDirectory(data / "astdb.txt", data / "private.txt", "", 15))
        app = web.Application(middlewares=[forwarded, headers, guard])
        app["engine"] = self.engine
        app.router.add_get("/api/bootstrap", bootstrap)
        app.router.add_get("/api/dvswitch", dvswitch_get)
        app.router.add_post("/api/dvswitch/mode", dvswitch_mode)
        app.router.add_post("/api/dvswitch/tune", dvswitch_tune)
        app.router.add_get("/ws", websocket)
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.auth.close()
        self.tmp.cleanup()

    def log_in(self, role):
        self.auth.create_user(role, "long-password", role)
        return self.auth.create_session(self.auth.get_user(role))

    def cookie(self, token):
        return {"Cookie": f"smelite={token}"} if token else {}

    async def open(self, token=None):
        """A socket subscribed to the hub, and the bridge_tunes messages of its replay (sent before the pong)."""
        socket = await self.client.ws_connect("/ws", headers=self.cookie(token))
        await socket.send_json({"action": "subscribe", "nodes": [HUB]})
        await socket.send_json({"action": "ping"})
        return socket, await self.tunes_until_pong(socket)

    async def tunes_until_pong(self, socket):
        told = []
        while (message := await socket.receive_json(timeout=5))["type"] != "pong":
            if message["type"] == "bridge_tunes":
                told.append(message["data"])
        return told

    async def next_tunes(self, socket):
        while (message := await socket.receive_json(timeout=5))["type"] != "bridge_tunes":
            pass
        return message["data"]


class CardTests(BridgeApp, AioHTTPTestCase):
    async def test_a_logged_in_page_is_told_the_bridges_mode_and_talkgroup(self):
        await self.engine.publish_bridge_tunes()
        socket, told = await self.open(self.log_in("viewer"))
        await socket.close()
        self.assertEqual(told, [{BRIDGE: {"online": True, "mode": "DMR", "talkgroup": "64999"}}])

    async def test_a_retune_from_the_panel_reaches_every_page_at_once(self):
        await self.engine.publish_bridge_tunes()
        watching, _ = await self.open()
        token = self.log_in("admin")
        response = await self.client.post("/api/dvswitch/tune", json={"node": BRIDGE, "mode": "DMR", "id": 1},
                                          headers=self.cookie(token))
        self.assertEqual(response.status, 200)
        self.assertEqual(await self.next_tunes(watching), {BRIDGE: {"online": True, "mode": "DMR", "talkgroup": "64998"}})
        await watching.close()

    async def test_nothing_is_sent_again_while_nothing_changed(self):
        await self.engine.publish_bridge_tunes()
        socket, _ = await self.open()
        await self.engine.publish_bridge_tunes()
        await socket.send_json({"action": "ping"})
        self.assertEqual(await self.tunes_until_pong(socket), [])
        await socket.close()

    async def test_operators_and_admins_open_its_panel_and_viewers_and_visitors_cant(self):
        for role in ("operator", "admin"):
            response = await self.client.get(f"/api/dvswitch?node={BRIDGE}", headers=self.cookie(self.log_in(role)))
            self.assertEqual(response.status, 200, role)
            view = await response.json()
            self.assertEqual((view["status"]["mode"], view["status"]["tune"], view["can_tune"]), ("DMR", "Hub Demo Talkgroup", True))
        response = await self.client.get(f"/api/dvswitch?node={BRIDGE}", headers=self.cookie(self.log_in("viewer")))
        self.assertEqual(response.status, 401)
        response = await self.client.get(f"/api/dvswitch?node={BRIDGE}")
        self.assertEqual(response.status, 401)

    async def test_the_hub_demo_lists_its_bridge_for_dvswitch(self):
        response = await self.client.get("/api/bootstrap")
        self.assertEqual((await response.json())["dvswitch"], [BRIDGE])


class NoDVSwitchTests(BridgeApp, AioHTTPTestCase):
    """A bridge with no [node N] in dvswitch.ini: its card has no talkgroup, and nothing fails."""

    async def get_application(self):
        app = await super().get_application()
        conf = Path(self.tmp.name) / "dvswitch.ini"
        conf.write_text("[mode DMR]\nLocal = 9\n")
        self.engine.dvswitch = DVSwitch(conf)
        return app

    async def test_no_message_and_no_dvswitch_entry(self):
        await self.engine.publish_bridge_tunes()
        socket, told = await self.open(self.log_in("viewer"))
        await socket.close()
        self.assertEqual(told, [])
        self.assertEqual((await (await self.client.get("/api/bootstrap")).json())["dvswitch"], [])


class NoBridgeTests(BridgeApp, AioHTTPTestCase):
    """The hub demo without its bridge, its DVSwitch side moved to a repeater: no message, as before #228."""

    def settings(self):
        settings = super().settings()
        host = settings.nodes[0]
        host.extras.remove(BRIDGE)
        host.extra_info.pop(BRIDGE, None)
        return settings

    async def get_application(self):
        app = await super().get_application()
        conf = Path(self.tmp.name) / "dvswitch.ini"
        conf.write_text("[node 1990]\n\n[mode DMR]\nLocal = 9\n")
        self.engine.dvswitch = DVSwitch(conf, demo=True)
        return app

    async def test_a_site_with_no_bridge_is_sent_no_bridge_tunes(self):
        await self.engine.publish_bridge_tunes()
        socket, told = await self.open(self.log_in("viewer"))
        await socket.close()
        self.assertEqual(told, [])
        self.assertEqual(self.engine.hub.bridge_tunes, {})


class StockDemoTests(BridgeApp, AioHTTPTestCase):
    """The stock demo (no roles), whose DVSwitch is on node 1999: unchanged."""

    CONFIG = STOCK

    def settings(self):
        settings = super().settings()
        settings.nodes = [
            NodeConfig(node="1998", host="demo", port=0, user="demo", password=""),
            NodeConfig(node="1999", host="demo", port=0, user="demo", password=""),
        ]
        return settings

    async def test_no_bridge_tunes_and_its_demo_bridge_still_starts_untuned(self):
        await self.engine.publish_bridge_tunes()
        socket, told = await self.open(self.log_in("viewer"))
        await socket.close()
        self.assertEqual(told, [])
        self.assertEqual((await (await self.client.get("/api/bootstrap")).json())["dvswitch"], ["1999"])
        response = await self.client.get("/api/dvswitch?node=1999", headers=self.cookie(self.log_in("operator")))
        status = (await response.json())["status"]
        self.assertEqual((status["mode"], status["tune"]), ("DMR", ""))
        self.assertEqual(set(status), {"online", "mode", "tune", "updated", "version"})


# A real bridge's side: a hotspot login, whose password never leaves the server.
LAYOUT = """
[node 1988]
abinfo = {abinfo}

[network demo]
label = Demo Network
password = n0t-for-pages
server = master.example.invalid
port = 62031

[mode DMR]
Hub Demo Talkgroup = @demo 64999
Local = 9

[mode YSF]
Reflector Demo = ysf.example.invalid:42000
"""


class AnalogBridgeTests(BridgeApp, AioHTTPTestCase):
    """A running site's bridge, read from Analog_Bridge's status file as the DVSwitch panel reads it."""

    def settings(self):
        settings = load_settings(self.CONFIG)
        settings.demo = False
        return settings

    async def get_application(self):
        app = await super().get_application()
        root = Path(self.tmp.name)
        self.abinfo = root / "ABInfo_34001.json"
        conf = root / "dvswitch.ini"
        conf.write_text(LAYOUT.format(abinfo=self.abinfo))
        self.engine.dvswitch = DVSwitch(conf, tmp=root)
        return app

    def tuned(self, mode, tune, **more):
        self.abinfo.write_text(json.dumps({"ab": {"version": "1.6"}, "tlv": {"rx_port": 1, "ambe_mode": mode},
                                           "last_tune": tune, **more}))

    async def test_the_card_names_the_talkgroup_a_bridge_started_on_before_anyone_retunes_it(self):
        self.tuned("DMR", "", digital={"tg": 64999, "ts": 2})
        self.assertEqual(await self.told(), {BRIDGE: {"online": True, "mode": "DMR", "talkgroup": "64999"}})

    async def test_the_card_names_the_talkgroup_of_the_row_it_is_tuned_to_and_never_its_password(self):
        self.tuned("DMR", "n0t-for-pages@master.example.invalid:62031!64999")
        await self.engine.publish_bridge_tunes()
        socket, told = await self.open(self.log_in("viewer"))
        self.assertEqual(told, [{BRIDGE: {"online": True, "mode": "DMR", "talkgroup": "64999"}}])
        self.assertNotIn("n0t-for-pages", json.dumps(told))
        # Retuned outside the dashboard (DVSwitch Mobile, a macro): the next poll cycle tells the page.
        self.tuned("DMR", "9")
        await self.engine.publish_bridge_tunes()
        self.assertEqual(await self.next_tunes(socket), {BRIDGE: {"online": True, "mode": "DMR", "talkgroup": "9"}})
        await socket.close()

    async def test_a_list_row_without_a_talkgroup_number_is_named_by_its_alias(self):
        self.tuned("YSFN", "ysf.example.invalid:42000")
        self.assertEqual(await self.told(), {BRIDGE: {"online": True, "mode": "YSF", "talkgroup": "Reflector Demo"}})

    async def test_a_target_typed_by_hand_is_named_only_when_it_is_a_plain_talkgroup(self):
        # Typed into Analog_Bridge some other way: it may hold a hotspot password or a host, so the card says no more
        # than that it is a custom target.
        for tune in ("typed-secret@master.example.invalid:62031!3100", "ysf.other.invalid:42000", "x@y!91", "a b"):
            with self.subTest(tune=tune):
                self.tuned("DMR", tune)
                told = await self.told()
                self.assertEqual(told, {BRIDGE: {"online": True, "mode": "DMR", "talkgroup": "(custom)"}})
        self.tuned("DMR", "3100")
        self.assertEqual(await self.told(), {BRIDGE: {"online": True, "mode": "DMR", "talkgroup": "3100"}})

    async def told(self):
        """What a page that opens now is told (the hub demo has public = read)."""
        await self.engine.publish_bridge_tunes()
        socket, told = await self.open()
        await socket.close()
        return told[0]

    async def test_a_bridge_that_doesnt_answer_is_offline_without_saying_where_it_looked(self):
        await self.engine.publish_bridge_tunes()
        socket, told = await self.open(self.log_in("viewer"))
        await socket.close()
        self.assertEqual(told, [{BRIDGE: {"online": False}}])


if __name__ == "__main__":
    unittest.main()
