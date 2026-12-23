import json
import socket
import tempfile
import unittest
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase

from smelite.auth import AuthStore, User
from smelite.config import NodeConfig, Settings
from smelite.dvswitch import DVSwitch, DVSwitchError, mode_ports, packet, parse_layout
from smelite.monitor import Engine
from smelite.server import dvswitch_get, dvswitch_mode, dvswitch_tune

LAYOUT = """
[node 1999]
abinfo = {abinfo}
dvswitch_ini = {ini}
modes = DMR, YSF

[network bm]
label = BrandMeister
password = hunter2
server = bm.example
port = 62031

[mode DMR]
BM Texas = @bm 3148
Local 9 = 9

[mode YSF]
Parrot = parrot.example:42020

[mode P25]
Parrot = 10
"""

DVSWITCH_INI = """
[DMR]
TXPort = 31100   ; to MMDVM_Bridge
RXPort = 31103
[YSF]
TXPort = 30100
RXPort = 30103
"""


class ParseTests(unittest.TestCase):
    def test_network_rows_build_hotspot_strings(self):
        layout = parse_layout(LAYOUT.format(abinfo="auto", ini="/x"))
        texas = layout.talkgroups["DMR"][0]
        self.assertEqual(texas.target, "hunter2@bm.example:62031!3148")
        self.assertEqual(texas.network, "BrandMeister")
        self.assertTrue(texas.secret)
        self.assertEqual(layout.bridges["1999"].modes, ["DMR", "YSF"])

    def test_network_rows_are_secret_in_any_format(self):
        layout = parse_layout("[network tgif]\npassword = hunter2\nformat = {tg}#{password}\n[mode DMR]\nTGIF = @tgif 31665\n")
        (row,) = layout.talkgroups["DMR"]
        self.assertEqual(row.target, "31665#hunter2")
        self.assertTrue(row.secret)
        self.assertEqual(row.public, "31665")

    def test_direct_hotspot_targets_stay_masked(self):
        layout = parse_layout("[mode DMR]\nDirect = secretpass@radio.example:62031!91\n")
        (row,) = layout.talkgroups["DMR"]
        self.assertTrue(row.secret)
        self.assertEqual(row.public, "91")

    def test_quoted_targets_keep_spaces(self):
        layout = parse_layout('[mode DSTAR]\nUnlink = "       U"\n')
        self.assertEqual(layout.talkgroups["DSTAR"][0].target, "       U")

    def test_errors(self):
        with self.assertRaises(DVSwitchError):
            parse_layout("[mode DMR]\nX = @missing 91\n")
        with self.assertRaises(DVSwitchError):
            parse_layout("[mode FM]\nX = 1\n")
        with self.assertRaises(DVSwitchError):
            parse_layout("[network bm]\nserver = s\n[mode DMR]\nX = @bm 91\n")
        with self.assertRaises(DVSwitchError):  # Fork feature (bridges, #225)
            parse_layout("[node 1999]\ntuning = admins\n")

    def test_packet_and_ports(self):
        self.assertEqual(packet("txTg=91"), b"\x05\x07txTg=91")
        with self.assertRaises(DVSwitchError):
            packet("x" * 300)
        with tempfile.TemporaryDirectory() as tmp:
            ini = Path(tmp) / "DVSwitch.ini"
            ini.write_text(DVSWITCH_INI)
            self.assertEqual(mode_ports(ini, "DMR"), (31100, 31103))
            with self.assertRaises(DVSwitchError):
                mode_ports(ini, "P25")


class BridgeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(1)
        port = self.sock.getsockname()[1]
        self.abinfo = root / "ABInfo_34001.json"
        self.write_abinfo("DMR", "hunter2@bm.example:62031!3148", port)
        ini = root / "DVSwitch.ini"
        ini.write_text(DVSWITCH_INI)
        conf = root / "dvswitch.ini"
        conf.write_text(LAYOUT.format(abinfo=self.abinfo, ini=ini))
        self.dvs = DVSwitch(conf, tmp=root)

    async def asyncTearDown(self):
        self.sock.close()
        self.tmp.cleanup()

    def write_abinfo(self, mode, tune, port, **more):
        self.abinfo.write_text(json.dumps({"ab": {"version": "1.6"}, "tlv": {"rx_port": port, "ambe_mode": mode},
                                           "last_tune": tune, **more}))

    def received(self, count):
        return [self.sock.recv(300)[2:].decode() for _ in range(count)]

    async def test_view_hides_secrets(self):
        view = self.dvs.view("1999")
        text = json.dumps(view)
        self.assertNotIn("hunter2", text)
        self.assertEqual([m["name"] for m in view["modes"]], ["DMR", "YSF"])
        self.assertEqual(view["status"]["tune"], "BM Texas (BrandMeister)")
        self.assertEqual(view["modes"][0]["talkgroups"][1]["target"], "9")
        self.assertEqual(view["modes"][0]["talkgroups"][0]["target"], "3148")

    async def test_tune_from_list_sends_full_target(self):
        await self.dvs.tune("1999", "DMR", "tester", index=0)
        self.assertEqual(self.received(2), ["txTg=hunter2@bm.example:62031!3148", "info"])

    async def test_tune_other_mode_switches_first(self):
        await self.dvs.tune("1999", "YSF", "tester", custom="other.example:42000")
        sent = self.received(7)
        self.assertEqual(sent[:6], ["rxport=30000", "message=Setting mode to YSF", "ambeMode=YSF",
                                    "txport=30103", "rxport=30100", "info"])
        self.assertEqual(sent[6], "txTg=other.example:42000")

    async def test_refusals(self):
        with self.assertRaises(DVSwitchError):
            await self.dvs.tune("1999", "P25", "tester", index=0)
        with self.assertRaises(DVSwitchError):
            await self.dvs.tune("1999", "DMR", "tester", custom="pw@host:1!91")
        with self.assertRaises(DVSwitchError):
            await self.dvs.tune("1999", "DMR", "tester", index=5)
        with self.assertRaises(DVSwitchError):
            self.dvs.view("2000")

    # Fork fix (arakasi1/sm-elite#309): a bridge on the talkgroup it started with has no last_tune.
    async def test_a_dmr_bridge_nobody_has_retuned_is_on_the_talkgroup_it_started_with(self):
        for tg, named in ((9, "Local 9"), ("9", "Local 9"), (64999, "64999")):
            with self.subTest(tg=tg):
                self.write_abinfo("DMR", "", 1, digital={"tg": tg, "ts": 2})
                self.assertEqual(self.dvs.status("1999")["tune"], named)

    async def test_a_retune_wins_over_the_talkgroup_it_started_with(self):
        self.write_abinfo("DMR", "9", 1, digital={"tg": 64999})
        self.assertEqual(self.dvs.status("1999")["tune"], "Local 9")

    async def test_a_tune_not_in_the_file_yet_isnt_answered_with_the_talkgroup_it_started_with(self):
        # The action log records the answer's tune, or else what was asked for.
        self.write_abinfo("DMR", "", self.sock.getsockname()[1], digital={"tg": 64999})
        status = await self.dvs.tune("1999", "DMR", "tester", custom="3100")
        self.assertEqual((status["online"], status["tune"]), (True, ""))

    async def test_the_started_talkgroup_doesnt_name_a_network_it_may_not_be_on(self):
        # "BM Texas = @bm 3148" is that number on one network; the file doesn't say which network the bridge is on.
        self.write_abinfo("DMR", "", 1, digital={"tg": 3148})
        self.assertEqual(self.dvs.status("1999")["tune"], "3148")

    async def test_the_started_talkgroup_counts_in_dmr_only(self):
        for mode in ("YSFN", "P25", ""):
            with self.subTest(mode=mode):
                self.write_abinfo(mode, "", 1, digital={"tg": 64999})
                self.assertEqual(self.dvs.status("1999")["tune"], "")

    async def test_an_odd_started_talkgroup_is_no_talkgroup(self):
        for digital in (None, [], "64999", {}, *({"tg": tg} for tg in (None, 0, "0", -1, True, 9.5, "", "pw@host!9", [9], {}))):
            with self.subTest(digital=digital):
                self.write_abinfo("DMR", "", 1, digital=digital)
                status = self.dvs.status("1999", talkgroup=True)
                self.assertEqual((status["online"], status["tune"], status["talkgroup"]), (True, "", ""))

    async def test_missing_abinfo_reports_offline(self):
        self.abinfo.unlink()
        self.assertFalse(self.dvs.status("1999")["online"])
        with self.assertRaises(DVSwitchError):
            await self.dvs.set_mode("1999", "DMR", "tester")


class DemoTests(unittest.IsolatedAsyncioTestCase):
    async def test_demo_attaches_to_demo_node(self):
        dvs = DVSwitch(Path(__file__).resolve().parent.parent / "config" / "dvswitch.ini", demo=True)
        self.assertEqual(dvs.nodes(), ["1999"])
        status = await dvs.tune("1999", "YSF", "tester", index=0)
        self.assertEqual((status["mode"], status["tune"]), ("YSF", "Parrot"))
        self.assertNotIn("your-hotspot-password", json.dumps(dvs.view("1999")))


# Fork feature (bridges, #225): a demo bridge, with or without admin-only tuning.
TUNING_LAYOUT = """
[node 1999]
{tuning}

[mode DMR]
Local 9 = 9
Other = 64999

[mode YSF]
Parrot = parrot.example:42020
"""


class TuningApp(AioHTTPTestCase):
    """The DVSwitch routes on a demo engine whose bridge 1999 has ``tuning`` as the class sets it."""

    tuning = ""

    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        data = Path(self.tmp.name)
        conf = data / "dvswitch.ini"
        conf.write_text(TUNING_LAYOUT.format(tuning=self.tuning))
        self.auth = AuthStore(data / "smelite.db")
        settings = Settings(
            demo=True, data_dir=data, favorites_dir=data, dvswitch_file=conf,
            nodes=[NodeConfig(node="1999", host="demo", port=0, user="demo", password="")],
        )
        engine = Engine(settings, auth=self.auth, directory=None)

        @web.middleware
        async def role_user(request, handler):
            role = request.headers.get("X-Role")
            request["user"] = User(name="someone", role=role, nodes=None) if role else None
            return await handler(request)

        app = web.Application(middlewares=[role_user])
        app["engine"] = engine
        app.router.add_get("/api/dvswitch", dvswitch_get)
        app.router.add_post("/api/dvswitch/mode", dvswitch_mode)
        app.router.add_post("/api/dvswitch/tune", dvswitch_tune)
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.auth.close()
        self.tmp.cleanup()

    async def post(self, path, body, role):
        response = await self.client.post(path, json=body, headers={"X-Role": role})
        return response.status, await response.json()

    async def view(self, role):
        response = await self.client.get("/api/dvswitch?node=1999", headers={"X-Role": role})
        self.assertEqual(response.status, 200)
        return await response.json()


class TuningApiTests(TuningApp):
    """Fork feature (bridges, #225): ``tuning = admin`` keeps mode and tune requests for admins."""

    tuning = "tuning = admin"

    async def test_an_operator_may_not_switch_modes_or_tune(self):
        status, body = await self.post("/api/dvswitch/mode", {"node": "1999", "mode": "YSF"}, "operator")
        self.assertEqual(status, 403)
        self.assertIn("admin", body["error"])
        status, body = await self.post("/api/dvswitch/tune", {"node": "1999", "mode": "DMR", "id": 1}, "operator")
        self.assertEqual(status, 403)
        status, body = await self.post("/api/dvswitch/tune", {"node": "1999", "mode": "DMR", "custom": "91"}, "operator")
        self.assertEqual(status, 403)
        self.assertEqual((await self.view("operator"))["status"]["mode"], "DMR")

    async def test_an_admin_still_switches_modes_and_tunes(self):
        status, body = await self.post("/api/dvswitch/mode", {"node": "1999", "mode": "YSF"}, "admin")
        self.assertEqual((status, body["status"]["mode"]), (200, "YSF"))
        status, body = await self.post("/api/dvswitch/tune", {"node": "1999", "mode": "DMR", "id": 1}, "admin")
        self.assertEqual((status, body["status"]["mode"], body["status"]["tune"]), (200, "DMR", "Other"))

    async def test_the_view_says_who_may_tune_and_still_shows_status(self):
        operator = await self.view("operator")
        self.assertFalse(operator["can_tune"])
        self.assertEqual((operator["status"]["online"], operator["status"]["mode"]), (True, "DMR"))
        self.assertTrue((await self.view("admin"))["can_tune"])


class TuningWithoutTheOptionTests(TuningApp):
    """Fork feature (bridges, #225): a bridge without ``tuning`` works as before."""

    async def test_an_operator_still_switches_modes_and_tunes(self):
        status, body = await self.post("/api/dvswitch/mode", {"node": "1999", "mode": "YSF"}, "operator")
        self.assertEqual((status, body["status"]["mode"]), (200, "YSF"))
        status, body = await self.post("/api/dvswitch/tune", {"node": "1999", "mode": "DMR", "custom": "91"}, "operator")
        self.assertEqual((status, body["status"]["tune"]), (200, "91"))

    async def test_everyone_who_opens_the_panel_may_tune(self):
        self.assertTrue((await self.view("operator"))["can_tune"])
        self.assertTrue((await self.view("admin"))["can_tune"])


if __name__ == "__main__":
    unittest.main()
