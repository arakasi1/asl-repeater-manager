"""Advanced drawer (fork feature): with node roles, Disconnect all, DTMF, Monitor, Local monitor
and commands.ini commands are admin-only, from the control bar and the scheduler alike, plain
Connect and Disconnect are admin-only in the scheduler, and
Announce knows whether the root helper can save sounds."""

import importlib.machinery
import importlib.util
import subprocess
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase

from asl_rm.actions import ActionLog
from asl_rm.astdb import NodeDirectory
from asl_rm.auth import AuthStore
from asl_rm.config import CommandTemplate, NodeConfig, NodeInfo, Settings, load_settings
from asl_rm.dvswitch import DVSwitch
from asl_rm.monitor import Engine
from asl_rm.schedule import ACTIONS, Job, ScheduleStore
from asl_rm.server import (admin_action, admin_info, command, dvswitch_get, dvswitch_restart, guard, schedule_add,
                            schedule_delete, schedule_edit, schedule_get, schedule_run, schedule_update, sounds_get)

HUB, EVENT_1, CANYON = "1993", "1994", "1992"
ROOT = Path(__file__).resolve().parent.parent
TIME = "rpt cmd @ status 12"


def load_helper():
    """The root helper, loaded from its source so its argument parsing can be checked."""
    loader = importlib.machinery.SourceFileLoader("asl_rm_admin_helper", str(ROOT / "deploy" / "asl-rm-admin"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


def node(number, role="", label=""):
    return NodeConfig(node=number, host="demo", port=0, user="demo", password="", label=label,
                      network=NodeInfo(role=role))


def network():
    return [node(HUB, "hub", "Hub"), node(EVENT_1, "hub", "Event 1"), node(CANYON, "repeater", "Canyon Point")]


def stock():
    return [node("1998"), node("1999")]


class CommandCase(AioHTTPTestCase):
    """/api/command and /api/sounds around a demo engine that records what it sends."""

    nodes = staticmethod(network)

    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        data = Path(self.tmp.name)
        settings = Settings(demo=True, data_dir=data)
        settings.nodes = self.nodes()
        settings.commands = [CommandTemplate(TIME, "Say time")]
        self.ours = [item.node for item in settings.nodes]
        auth = AuthStore(data / "asl-rm.db")
        auth.create_user("ada", "long-password", "admin")
        auth.create_user("op", "long-password", "operator")
        self.log = ActionLog(data / "actions.db")
        self.store = ScheduleStore(data / "schedule.db")
        directory = NodeDirectory(data / "astdb.txt", data / "asdb.txt", "", 15)
        self.engine = Engine(settings, auth, directory, None, self.log, self.store)
        self.sent = []
        answer = self.engine.node_io.send

        async def recorded(text, local):
            self.sent.append((local, text))
            return await answer(text, local)

        self.engine.node_io.send = recorded
        self.tokens = {name: auth.create_session(auth.get_user(name)) for name in ("ada", "op")}
        app = web.Application(middlewares=[guard])
        app["engine"] = self.engine
        app.router.add_post("/api/command", command)
        app.router.add_get("/api/sounds", sounds_get)
        app.router.add_get("/api/schedule", schedule_get)
        app.router.add_post("/api/schedule", schedule_add)
        app.router.add_post("/api/schedule/{id}", schedule_update)
        app.router.add_put("/api/schedule/{id}", schedule_edit)
        app.router.add_delete("/api/schedule/{id}", schedule_delete)
        app.router.add_post("/api/schedule/{id}/run", schedule_run)
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        await self.engine.close()
        self.engine.auth.close()
        self.store.close()
        self.tmp.cleanup()

    async def post(self, user, **body):
        response = await self.client.post("/api/command", json=body, headers={"Cookie": f"asl-rm={self.tokens[user]}"})
        return response.status, await response.json()

    async def call(self, method, path, user, body=None):
        response = await self.client.request(method, path, json=body, headers={"Cookie": f"asl-rm={self.tokens[user]}"})
        return response.status, await response.json()

    def job(self, owner, action="disconnect_all", node_id=None):
        """A job already in the store, as one saved before roles were set would be."""
        return self.store.add(Job(node=node_id or self.ours[0], action=action, at="20:00", days=[1], owner=owner,
                                  target="2000" if action in {"connect", "disconnect", "monitor", "local_monitor"} else "",
                                  template=TIME if action == "command" else ""))

    def entries(self):
        return [(row["user"], row["action"], row["node"], row["result"]) for row in reversed(self.log.recent())]

    def helper(self, enabled, answers=True):
        async def check():
            self.checks += 1
            return answers

        self.checks = 0
        self.engine.admin.enabled = enabled
        self.engine.admin.check = check


class HubNetworkCommandTests(CommandCase):
    async def test_disconnect_all_is_refused_to_an_operator(self):
        status, data = await self.post("op", node=HUB, action="disconnect_all")
        self.assertEqual(status, 403)
        self.assertIn("admin", data["error"])
        self.assertEqual(self.sent, [])
        self.assertEqual(self.entries(), [("op", "disconnect all", HUB, "refused")])

    async def test_a_refusal_says_where_admins_do_it(self):
        _, data = await self.post("op", node=HUB, action="disconnect_all")
        self.assertEqual(data["error"], "admin required: this is under Advanced controls…, in an admin's menu")

    async def test_dtmf_is_refused_to_an_operator(self):
        status, _ = await self.post("op", node=HUB, action="dtmf", digits="*73")
        self.assertEqual(status, 403)
        self.assertEqual(self.sent, [])
        self.assertEqual(self.entries(), [("op", "dtmf", HUB, "refused")])

    async def test_disconnect_first_is_refused_to_an_operator(self):
        # It sends the same disconnect-all before linking.
        status, _ = await self.post("op", node=HUB, action="connect", target="1981", disconnect_first=True)
        self.assertEqual(status, 403)
        self.assertEqual(self.sent, [])

    async def test_monitor_local_monitor_and_commands_are_refused_to_an_operator(self):
        for body, label in (
            ({"action": "monitor", "target": "2000"}, "monitor"),
            ({"action": "local_monitor", "target": "2000"}, "local monitor"),
            ({"action": "custom", "template": TIME}, "command"),
        ):
            status, data = await self.post("op", node=HUB, **body)
            self.assertEqual(status, 403, body)
            self.assertIn("admin", data["error"])
            self.assertEqual(self.entries()[-1], ("op", label, HUB, "refused"))
        self.assertEqual(self.sent, [])

    async def test_an_admin_may_monitor_and_send_commands(self):
        for body in ({"action": "monitor", "target": "2000"}, {"action": "local_monitor", "target": "2000"},
                     {"action": "custom", "template": TIME}):
            status, data = await self.post("ada", node=HUB, **body)
            self.assertEqual(status, 200, data)
        self.assertEqual([text for _node, text in self.sent],
                         [f"rpt cmd {HUB} ilink 2 2000", f"rpt cmd {HUB} ilink 8 2000", f"rpt cmd {HUB} status 12"])

    async def test_an_operator_can_still_connect(self):
        status, data = await self.post("op", node=HUB, action="connect", target="2000")
        self.assertEqual((status, data["command"]), (200, f"rpt cmd {HUB} ilink 3 2000"))

    async def test_an_admin_may_disconnect_all_and_send_dtmf(self):
        status, _ = await self.post("ada", node=HUB, action="disconnect_all")
        self.assertEqual(status, 200)
        status, _ = await self.post("ada", node=HUB, action="dtmf", digits="*73")
        self.assertEqual(status, 200)
        self.assertEqual(self.sent, [(HUB, f"rpt cmd {HUB} ilink 6"), (HUB, f"rpt fun {HUB} *73")])
        self.assertEqual([row[1] for row in self.entries()], ["disconnect all", "dtmf"])


class HubNetworkSoundsTests(CommandCase):
    """Saving and uploading go through the root helper, which a hub may run without."""

    async def sounds(self, user):
        response = await self.client.get("/api/sounds", headers={"Cookie": f"asl-rm={self.tokens[user]}"})
        self.assertEqual(response.status, 200)
        return await response.json()

    async def test_with_admin_tools_off_saving_and_uploading_are_unavailable(self):
        self.helper(False)
        info = await self.sounds("ada")
        self.assertEqual((info["helper"], info["can_save"], info["can_upload"]), (False, False, False))
        # Typed speech plays from a temp folder, without the helper.
        self.assertTrue(info["tts"])
        # No sudo attempt when the admin tools are off.
        self.assertEqual(self.checks, 0)

    async def test_a_helper_that_does_not_answer_is_unavailable(self):
        self.helper(True, answers=False)
        info = await self.sounds("ada")
        self.assertEqual((info["helper"], info["can_save"], info["can_upload"]), (False, False, False))

    async def test_a_working_helper_lets_admins_and_operators_save_and_upload(self):
        # #192: operators manage the messages too.
        self.helper(True)
        for user in ("ada", "op"):
            info = await self.sounds(user)
            self.assertEqual((info["helper"], info["can_save"], info["can_upload"]), (True, True, True), user)

    async def test_sound_uploads_work_with_the_admin_tools_off(self):
        self.helper(False)
        self.engine.settings.sounds_uploads = True
        info = await self.sounds("ada")
        self.assertEqual((info["helper"], info["can_save"], info["can_upload"]), (True, True, True))

    async def test_sound_uploads_still_need_the_helper_to_answer(self):
        self.helper(False, answers=False)
        self.engine.settings.sounds_uploads = True
        info = await self.sounds("ada")
        self.assertEqual((info["helper"], info["can_save"], info["can_upload"]), (False, False, False))

    async def test_an_operator_is_told_when_the_helper_is_unavailable(self):
        self.helper(True, answers=False)
        info = await self.sounds("op")
        self.assertEqual((info["helper"], info["can_save"], info["can_upload"]), (False, False, False))


class StockSoundsTests(CommandCase):
    nodes = staticmethod(stock)

    async def test_the_payload_is_unchanged_and_the_helper_is_not_asked(self):
        self.helper(False)
        response = await self.client.get("/api/sounds", headers={"Cookie": f"asl-rm={self.tokens['ada']}"})
        info = await response.json()
        self.assertEqual(set(info), {"tts", "voices", "library", "max_chars", "can_save", "can_upload", "max_upload_mb"})
        self.assertEqual((info["can_save"], info["can_upload"]), (True, True))
        response = await self.client.get("/api/sounds", headers={"Cookie": f"asl-rm={self.tokens['op']}"})
        info = await response.json()
        self.assertNotIn("helper", info)
        self.assertEqual((info["can_save"], info["can_upload"]), (False, False))
        self.assertEqual(self.checks, 0)


class BridgeRestartCase(CommandCase):
    """Fork feature (bridges, #226): /api/dvswitch around the same engine, its bridge on the first node."""

    async def get_application(self):
        app = await super().get_application()
        layout = Path(self.tmp.name) / "dvswitch.ini"
        layout.write_text("; no bridges, so the demo puts one on the first node\n")
        self.engine.dvswitch = DVSwitch(layout, demo=True, demo_node=self.ours[0])
        app.router.add_get("/api/dvswitch", dvswitch_get)
        app.router.add_post("/api/dvswitch/restart", dvswitch_restart)
        app.router.add_get("/api/admin", admin_info)
        app.router.add_post("/api/admin/action", admin_action)
        return app

    def rules(self, full, narrow):
        """The full helper on or off, and the narrow restart rule asked for or not; helper runs are recorded."""
        self.helper(full)
        self.engine.settings.dvswitch_restart = narrow
        self.ran = []

        async def run_helper(args, stdin=None):
            self.ran.append(args)
            return "restarted mmdvm_bridge.service analog_bridge.service"

        self.engine.admin.run_helper = run_helper

    async def can_restart(self, user):
        status, view = await self.call("GET", f"/api/dvswitch?node={self.ours[0]}", user)
        self.assertEqual(status, 200, view)
        return view["can_restart"]

    async def restart(self, user):
        # The demo skips the helper; this asks for what a real node runs.
        self.engine.settings.demo = False
        try:
            return await self.call("POST", "/api/dvswitch/restart", user, {"node": self.ours[0]})
        finally:
            self.engine.settings.demo = True


class HubNetworkBridgeRestartTests(BridgeRestartCase):
    async def test_the_narrow_rule_offers_admins_the_restart_with_the_full_helper_off(self):
        self.rules(full=False, narrow=True)
        self.assertEqual((await self.can_restart("ada"), await self.can_restart("op")), (True, False))

    async def test_with_only_the_narrow_rule_the_restart_is_the_one_helper_action_run(self):
        self.rules(full=False, narrow=True)
        status, data = await self.restart("ada")
        self.assertEqual((status, data["detail"]), (200, "restarted mmdvm_bridge.service analog_bridge.service"))
        self.assertEqual((self.ran, self.checks), ([["bridge-restart"]], 0))
        self.assertEqual(self.entries(), [("ada", "dvswitch restart", HUB, "done")])

    async def test_with_only_the_narrow_rule_no_other_helper_action_is_offered_or_run(self):
        self.rules(full=False, narrow=True)
        status, data = await self.restart("op")
        self.assertEqual((status, data["error"]), (401, "admin required"))
        status, data = await self.call("GET", "/api/admin", "ada")
        self.assertEqual(status, 403)
        self.assertIn("[admin] enabled", data["error"])
        status, _ = await self.call("POST", "/api/admin/action", "ada", {"action": "reboot", "password": "long-password"})
        self.assertEqual(status, 403)
        _, info = await self.call("GET", "/api/sounds", "ada")
        self.assertEqual((info["helper"], info["can_save"], info["can_upload"]), (False, False, False))
        self.assertEqual((self.ran, self.checks), ([], 0))

    async def test_with_neither_rule_the_restart_stays_hidden_and_refused(self):
        self.rules(full=False, narrow=False)
        self.assertFalse(await self.can_restart("ada"))
        status, data = await self.restart("ada")
        self.assertEqual((status, data["error"]), (403, "admin tools are turned off"))
        self.assertEqual(self.ran, [])

    async def test_the_full_helper_offers_the_restart_as_before(self):
        self.rules(full=True, narrow=False)
        self.assertEqual((await self.can_restart("ada"), await self.can_restart("op")), (True, False))
        status, _ = await self.restart("ada")
        self.assertEqual((status, self.ran), (200, [["bridge-restart"]]))


class StockBridgeRestartTests(BridgeRestartCase):
    nodes = staticmethod(stock)

    async def test_a_site_without_roles_offers_the_restart_as_before(self):
        self.rules(full=False, narrow=False)
        self.assertFalse(await self.can_restart("ada"))
        self.rules(full=True, narrow=False)
        self.assertTrue(await self.can_restart("ada"))

    async def test_the_narrow_rule_works_on_a_site_without_roles(self):
        self.rules(full=False, narrow=True)
        self.assertTrue(await self.can_restart("ada"))
        status, _ = await self.restart("ada")
        self.assertEqual((status, self.ran), (200, [["bridge-restart"]]))


class NarrowRestartRuleTests(unittest.TestCase):
    """Fork feature (bridges, #226): the sudoers rule the package ships for [dvswitch] restart = yes."""

    rule = ROOT / "deploy" / "sudoers-bridge-restart"

    def commands(self):
        lines = [line for line in self.rule.read_text(encoding="utf-8").splitlines() if line and not line.startswith("#")]
        self.assertEqual(len(lines), 1, lines)
        who, _, commands = lines[0].partition(" NOPASSWD: ")
        return who, [command.strip() for command in commands.split(",")]

    def test_it_allows_the_bridge_restart_and_nothing_else(self):
        # sudo matches listed arguments exactly, so no other helper action, and no extra argument, gets through.
        self.assertEqual(self.commands(), ("asl-rm ALL=(root)", ["/usr/lib/asl-rm/asl-rm-admin bridge-restart"]))

    def test_the_helper_takes_bridge_restart_with_no_arguments(self):
        helper = load_helper()
        with mock.patch.object(helper.os, "geteuid", return_value=0):
            with mock.patch.object(helper, "bridge_restart") as restart:
                helper.main(["bridge-restart"])
            restart.assert_called_once_with()
            with mock.patch.object(helper, "bridge_restart") as restart, self.assertRaises(SystemExit):
                helper.main(["bridge-restart", "check"])
            restart.assert_not_called()

    def test_the_docs_quote_it_and_the_package_ships_it(self):
        _, commands = self.commands()
        line = f"asl-rm ALL=(root) NOPASSWD: {commands[0]}"
        self.assertIn(line, (ROOT / "docs" / "dvswitch.md").read_text(encoding="utf-8"))
        self.assertIn("deploy/sudoers-bridge-restart usr/share/asl-rm/examples",
                      (ROOT / "debian" / "install").read_text(encoding="utf-8").splitlines())

    def test_the_setting_is_off_unless_asked_for(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "asl-rm.ini"
            for text, wanted in (("", False), ("[dvswitch]\nfile = dvswitch.ini\n", False),
                                 ("[dvswitch]\nrestart = yes\n", True), ("[dvswitch]\nrestart = no\n", False)):
                path.write_text(text, encoding="utf-8")
                self.assertEqual(load_settings(path).dvswitch_restart, wanted, text)

    @unittest.skipUnless(Path("/usr/sbin/visudo").exists(), "visudo is not installed")
    def test_visudo_accepts_it(self):
        result = subprocess.run(["/usr/sbin/visudo", "-c", "-f", str(self.rule)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class HubNetworkScheduleTests(CommandCase):
    """Schedule is for admins on a hub network; what an operator added before keeps running, unless it was never theirs to send."""

    body = {"node": HUB, "action": "disconnect_all", "at": "20:00", "days": [1]}

    async def test_an_operator_cannot_schedule_disconnect_all(self):
        status, data = await self.call("POST", "/api/schedule", "op", self.body)
        self.assertEqual(status, 403)
        self.assertIn("admin", data["error"])
        self.assertEqual(self.store.jobs(), [])

    async def test_an_operator_cannot_edit_a_job_into_disconnect_all(self):
        saved = self.job("op", "connect")
        status, _ = await self.call("PUT", f"/api/schedule/{saved.id}", "op", self.body)
        self.assertEqual(status, 403)
        self.assertEqual(self.store.get(saved.id).action, "connect")

    async def test_an_operator_cannot_run_an_admins_disconnect_all_now(self):
        saved = self.job("ada")
        status, _ = await self.call("POST", f"/api/schedule/{saved.id}/run", "op")
        self.assertEqual(status, 403)
        self.assertEqual(self.sent, [])

    async def test_an_id_too_big_to_store_is_an_action_that_is_gone(self):
        path = f"/api/schedule/{2 ** 63}"  # one past what SQLite holds (#341)
        for method, where, sent in (("POST", path, {"enabled": True}), ("PUT", path, self.body), ("DELETE", path, None),
                                    ("POST", f"{path}/run", None)):
            with self.subTest(method=method, path=where):
                self.assertEqual(await self.call(method, where, "ada", sent),
                                 (404, {"error": "that scheduled action is gone"}))
        self.assertEqual(self.sent, [])

    async def test_an_operator_cannot_resume_or_pause_an_admins_disconnect_all(self):
        # A resumed job runs as its owner, so this would let an operator run it as the admin.
        saved = self.job("ada")
        self.store.set_enabled(saved.id, False)
        status, data = await self.call("POST", f"/api/schedule/{saved.id}", "op", {"enabled": True})
        self.assertEqual(status, 403)
        self.assertIn("admin", data["error"])
        self.assertFalse(self.store.get(saved.id).enabled)
        other = self.job("ada", "monitor")
        status, _ = await self.call("POST", f"/api/schedule/{other.id}", "op", {"enabled": False})
        self.assertEqual(status, 403)
        self.assertTrue(self.store.get(other.id).enabled)
        self.assertEqual([(user, action, result) for user, action, _, result in self.entries()],
                         [("op", "resume schedule", "refused"), ("op", "pause schedule", "refused")])

    async def test_an_admin_resumes_and_pauses_disconnect_all(self):
        saved = self.job("ada")
        self.store.set_enabled(saved.id, False)
        status, data = await self.call("POST", f"/api/schedule/{saved.id}", "ada", {"enabled": True})
        self.assertEqual(status, 200, data)
        self.assertTrue(self.store.get(saved.id).enabled)
        status, _ = await self.call("POST", f"/api/schedule/{saved.id}", "ada", {"enabled": False})
        self.assertEqual(status, 200)
        self.assertFalse(self.store.get(saved.id).enabled)

    async def test_an_operator_cannot_use_the_schedule_whatever_the_action_or_whose(self):
        bodies = ({"action": "connect", "target": "2000"}, {"action": "disconnect", "target": "2000"},
                  {"action": "move", "node": CANYON, "target": EVENT_1}, {"action": "remove", "target": CANYON},
                  {"action": "play", "sound": "rpt/node"}, {"action": "disconnect_all"})
        for extra in bodies:
            for owner in ("op", "ada"):
                with self.subTest(extra=extra, owner=owner):
                    body = {**self.body, **extra}
                    saved = self.store.add(Job(owner=owner, **body))
                    path = f"/api/schedule/{saved.id}"
                    for method, where, sent in (
                            ("GET", "/api/schedule", None), ("POST", "/api/schedule", body), ("PUT", path, {**body, "at": "21:00"}),
                            ("POST", path, {"enabled": False}), ("POST", path, {"enabled": True}), ("POST", f"{path}/run", {}),
                            ("DELETE", path, None)):
                        status, data = await self.call(method, where, "op", sent)
                        self.assertEqual((status, data["error"]), (
                            403, "admin required: this is under Admin → Schedule. Use Scheduled links…, or Schedule… on a message in Announce"), (method, where))
                    left = self.store.get(saved.id)
                    self.assertEqual((left.at, left.enabled, left.owner), ("20:00", True, owner))
                    self.assertEqual([row[1::2] for row in self.entries()[-6:]], [
                        (f"{what} schedule", "refused") for what in ("add", "edit", "pause", "resume", "run", "remove")])
        self.assertEqual((len(self.store.jobs()), self.sent), (2 * len(bodies), []))

    async def test_an_operators_old_connect_and_disconnect_keep_running_on_the_clock(self):
        # 2000 is linked to the Hub when the disconnect is due, and not when the connect is.
        linked = False

        async def poll(node_id):
            nodes = ["2000"] if linked else []
            return {"node": node_id, "online": True, "conns": [
                {"node": number, "state": "ESTABLISHED", "mode": "Transceive", "direction": "OUT"} for number in nodes]}

        self.engine._poll_node = poll
        self.engine.verbs.confirm_seconds = 0
        for action, code, before in (("connect", 3, False), ("disconnect", 11, True)):
            linked = before
            saved = self.job("op", action)
            await self.engine.run_due(datetime(2099, 11, 10, 20, 0))  # a Tuesday
            self.assertNotIn("skipped", self.store.get(saved.id).last_result)
            self.assertEqual(self.sent.pop(), (HUB, f"rpt cmd {HUB} ilink {code} 2000"))
            self.store.delete(saved.id)

    async def test_an_operators_old_disconnect_all_job_is_skipped_when_it_runs(self):
        saved = self.job("op")
        result = await self.engine.run_scheduled(saved)
        self.assertTrue(result.startswith("skipped"), result)
        self.assertEqual(self.sent, [])
        self.assertEqual(self.entries(), [("op", "scheduled disconnect all", HUB, "refused")])

    async def test_an_operator_cannot_schedule_monitor_local_monitor_or_a_command(self):
        for extra in ({"action": "monitor", "target": "2000"}, {"action": "local_monitor", "target": "2000"},
                      {"action": "command", "template": TIME}):
            status, data = await self.call("POST", "/api/schedule", "op", {**self.body, **extra})
            self.assertEqual(status, 403, extra)
            self.assertIn("admin", data["error"])
        self.assertEqual(self.store.jobs(), [])
        saved = self.job("op", "connect")
        status, _ = await self.call("PUT", f"/api/schedule/{saved.id}", "op", {**self.body, "action": "monitor", "target": "2000"})
        self.assertEqual(status, 403)
        self.assertEqual(self.store.get(saved.id).action, "connect")

    async def test_an_operator_cannot_run_an_admins_monitor_or_command_now(self):
        for action in ("monitor", "local_monitor", "command"):
            saved = self.job("ada", action)
            status, _ = await self.call("POST", f"/api/schedule/{saved.id}/run", "op")
            self.assertEqual(status, 403, action)
        self.assertEqual(self.sent, [])

    async def test_an_operators_old_monitor_and_command_jobs_are_skipped_when_they_run(self):
        for action in ("monitor", "local_monitor", "command"):
            result = await self.engine.run_scheduled(self.job("op", action))
            self.assertTrue(result.startswith("skipped"), (action, result))
        self.assertEqual(self.sent, [])

    async def test_an_admin_schedules_and_runs_a_monitor_and_a_command(self):
        for extra in ({"action": "monitor", "target": "2000"}, {"action": "command", "template": TIME}):
            status, data = await self.call("POST", "/api/schedule", "ada", {**self.body, **extra})
            self.assertEqual(status, 200, data)
            status, _ = await self.call("POST", f"/api/schedule/{data['job']['id']}/run", "ada")
            self.assertEqual(status, 200)
        self.assertEqual(self.sent, [(HUB, f"rpt cmd {HUB} ilink 2 2000"), (HUB, f"rpt cmd {HUB} status 12")])

    async def test_the_form_offers_an_admin_every_action(self):
        _, info = await self.call("GET", "/api/schedule", "ada")
        self.assertEqual({item["id"] for item in info["actions"]}, set(ACTIONS))

    async def test_an_admin_schedules_and_runs_disconnect_all(self):
        status, data = await self.call("POST", "/api/schedule", "ada", self.body)
        self.assertEqual(status, 200)
        status, data = await self.call("POST", f"/api/schedule/{data['job']['id']}/run", "ada")
        self.assertEqual(status, 200)
        self.assertEqual(self.sent, [(HUB, f"rpt cmd {HUB} ilink 6")])

    async def test_an_admin_schedules_edits_resumes_and_runs_a_connect(self):
        body = {**self.body, "action": "connect", "target": "2000"}
        status, data = await self.call("POST", "/api/schedule", "ada", body)
        self.assertEqual(status, 200)
        path = f"/api/schedule/{data['job']['id']}"
        for method, where, sent in (("PUT", path, body), ("POST", path, {"enabled": False}), ("POST", path, {"enabled": True}),
                                    ("POST", f"{path}/run", {})):
            status, data = await self.call(method, where, "ada", sent)
            self.assertEqual(status, 200, data)
        self.assertEqual(self.sent, [(HUB, f"rpt cmd {HUB} ilink 3 2000")])


class StockScheduleTests(CommandCase):
    """No roles: operators schedule and run Disconnect all as they always have."""

    nodes = staticmethod(stock)

    async def test_an_operator_schedules_and_runs_disconnect_all(self):
        _, info = await self.call("GET", "/api/schedule", "op")
        self.assertIn("disconnect_all", [item["id"] for item in info["actions"]])
        body = {"node": "1998", "action": "disconnect_all", "at": "20:00", "days": [1]}
        status, data = await self.call("POST", "/api/schedule", "op", body)
        self.assertEqual(status, 200)
        status, _ = await self.call("POST", f"/api/schedule/{data['job']['id']}/run", "op")
        self.assertEqual(status, 200)
        result = await self.engine.run_scheduled(self.job("op"))
        self.assertTrue(result.startswith("ran"), result)
        self.assertEqual(self.sent, [("1998", "rpt cmd 1998 ilink 6")] * 2)

    async def test_an_operator_schedules_edits_resumes_and_runs_a_connect_and_a_disconnect(self):
        _, info = await self.call("GET", "/api/schedule", "op")
        self.assertLessEqual({"connect", "disconnect"}, {item["id"] for item in info["actions"]})
        for action in ("connect", "disconnect"):
            body = {"node": "1998", "action": action, "target": "2000", "at": "20:00", "days": [1]}
            status, data = await self.call("POST", "/api/schedule", "op", body)
            self.assertEqual(status, 200, data)
            path = f"/api/schedule/{data['job']['id']}"
            for method, where, sent in (("PUT", path, body), ("POST", path, {"enabled": False}), ("POST", path, {"enabled": True}),
                                        ("POST", f"{path}/run", {})):
                status, data = await self.call(method, where, "op", sent)
                self.assertEqual(status, 200, data)
        self.assertEqual(self.sent, [("1998", "rpt cmd 1998 ilink 3 2000"), ("1998", "rpt cmd 1998 ilink 11 2000")])

    async def test_an_operator_pauses_and_resumes_an_admins_disconnect_all(self):
        saved = self.job("ada", node_id="1998")
        status, _ = await self.call("POST", f"/api/schedule/{saved.id}", "op", {"enabled": False})
        self.assertEqual(status, 200)
        self.assertFalse(self.store.get(saved.id).enabled)
        status, _ = await self.call("POST", f"/api/schedule/{saved.id}", "op", {"enabled": True})
        self.assertEqual(status, 200)
        self.assertTrue(self.store.get(saved.id).enabled)


    async def test_each_job_gains_its_next_run_and_nothing_else(self):
        body = {"node": "1998", "action": "connect", "target": "2000", "at": "20:00", "days": [1]}
        _, data = await self.call("POST", "/api/schedule", "op", body)
        self.assertGreater(data["job"]["next_run"], time.time())
        path = f"/api/schedule/{data['job']['id']}"
        _, paused = await self.call("POST", path, "op", {"enabled": False})
        self.assertEqual((paused["job"]["next_run"], paused["job"]["next_run_label"]), (None, ""))
        await self.call("POST", path, "op", {"enabled": True})
        _, info = await self.call("GET", "/api/schedule", "op")
        self.assertEqual(set(info), {"jobs", "nodes", "actions", "commands", "sounds", "timezone", "now", "weekday", "today"})
        (listed,) = info["jobs"]
        self.assertRegex(listed["next_run_label"], r"^Tue [A-Z][a-z]{2} \d{1,2}, 20:00 \S+$")
        self.assertEqual(set(listed), {
            "id", "node", "action", "action_label", "at", "days", "days_label", "date", "owner", "target", "permanent",
            "sound", "scope", "template", "note", "enabled", "last_run", "last_result", "next_run", "next_run_label"})


class StockCommandTests(CommandCase):
    """No roles: the control bar offers all of it to operators, as it always has."""

    nodes = staticmethod(stock)

    async def test_an_operator_may_disconnect_all_and_send_dtmf(self):
        status, _ = await self.post("op", node="1998", action="disconnect_all")
        self.assertEqual(status, 200)
        status, _ = await self.post("op", node="1998", action="dtmf", digits="*73")
        self.assertEqual(status, 200)
        status, _ = await self.post("op", node="1998", action="connect", target="2000", disconnect_first=True)
        self.assertEqual(status, 200)

    async def test_the_server_links_at_once_since_only_the_page_asks(self):
        # #171: a script that posts here isn't asked.
        for action, code in (("connect", 3), ("monitor", 2), ("local_monitor", 8)):
            self.sent.clear()
            status, data = await self.post("op", node="1998", action=action, target="2000")
            self.assertEqual((status, data["ok"], self.sent), (200, True, [("1998", f"rpt cmd 1998 ilink {code} 2000")]), data)

    async def test_an_operator_may_monitor_and_send_commands(self):
        for body in ({"action": "monitor", "target": "2000"}, {"action": "local_monitor", "target": "2000"},
                     {"action": "custom", "template": TIME}):
            status, data = await self.post("op", node="1998", **body)
            self.assertEqual(status, 200, data)
        _, info = await self.call("GET", "/api/schedule", "op")
        self.assertLessEqual({"monitor", "local_monitor", "command"}, {item["id"] for item in info["actions"]})
        result = await self.engine.run_scheduled(self.job("op", "command", "1998"))
        self.assertTrue(result.startswith("ran"), result)


if __name__ == "__main__":
    unittest.main()
