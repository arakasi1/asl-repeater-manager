"""Failure flags (fork feature, arakasi1/sm-elite#143): the ⚠ on a node whose scheduled action failed or was skipped."""

import contextlib
import sqlite3
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase

from smelite.actions import ActionLog
from smelite.astdb import NodeDirectory
from smelite.auth import AuthStore
from smelite.config import NodeConfig, Settings, load_settings
from smelite.monitor import Engine
from smelite.schedule import Job, ScheduleStore
from smelite.schedule_flags import ACTION, LINK, MESSAGE
from smelite.server import guard, schedule_delete, schedule_get, schedule_run, schedule_seen, websocket

HUB_DEMO = Path(__file__).resolve().parent.parent / "config" / "hub-demo" / "smelite.ini"
HUB, EVENT, REPEATER = "1993", "1994", "1990"
DUE = datetime(2099, 11, 10, 20, 0)  # a Tuesday


class FlagApp:
    """The schedule routes and the live connection around a demo engine, with a login of each kind."""

    def settings(self):
        return load_settings(HUB_DEMO)

    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)
        self.auth = AuthStore(self.data / "smelite.db")
        self.auth.create_user("ada", "long-password", "admin")
        self.auth.create_user("bea", "long-password", "admin")
        self.auth.create_user("hubadmin", "long-password", "admin", [HUB])
        self.auth.create_user("op", "long-password", "operator")
        self.auth.create_user("looker", "long-password", "viewer")
        self.tokens = {name: self.auth.create_session(self.auth.get_user(name))
                       for name in ("ada", "bea", "hubadmin", "op", "looker")}
        return self.start()

    def start(self):
        """The app on the data folder, as the service starts it."""
        settings = self.settings()
        settings.data_dir = self.data
        self.store = ScheduleStore(self.data / "schedule.db")
        self.log = ActionLog(self.data / "actions.db")
        directory = NodeDirectory(self.data / "astdb.txt", self.data / "asdb.txt", "", 15)
        self.engine = Engine(settings, self.auth, directory, None, self.log, self.store)
        app = web.Application(middlewares=[guard])
        app["engine"] = self.engine
        app.router.add_get("/api/schedule", schedule_get)
        app.router.add_post("/api/schedule/seen", schedule_seen)
        app.router.add_delete("/api/schedule/{id}", schedule_delete)
        app.router.add_post("/api/schedule/{id}/run", schedule_run)
        app.router.add_get("/ws", websocket)
        return app

    async def restart(self):
        """Stop the service and start it again on the same data folder."""
        await self.client.close()
        await self.engine.close()
        self.client = await self.get_client(await self.get_server(self.start()))
        await self.client.start_server()

    async def asyncTearDown(self):
        await super().asyncTearDown()
        await self.engine.close()
        self.auth.close()
        self.tmp.cleanup()

    def cookie(self, user):
        return {"Cookie": f"smelite={self.tokens[user]}"} if user else {}

    async def call(self, method, path, user, body=None):
        response = await self.client.request(method, path, json=body, headers=self.cookie(user))
        return response.status, await response.json()

    def job(self, node=REPEATER, owner="op", **fields):
        return self.store.add(Job(node=node, action="connect", at="20:00", days=[1], owner=owner, target="1986", **fields))

    def refuse(self, reason="1986 is not in connect targets"):
        """Asterisk, or the gate in front of it, refuses every command from now on."""
        async def refused(_command, _local):
            return f"Error: {reason}"

        self.engine.run_command = refused

    async def open_page(self, user):
        """A page's live connection, subscribed, with the flags of its replay."""
        socket = await self.client.ws_connect("/ws", headers=self.cookie(user))
        await socket.send_json({"action": "subscribe", "nodes": [HUB, REPEATER]})
        self.addAsyncCleanup(socket.close)
        return socket, await self.flags(socket)

    async def flags(self, socket):
        """Every flags message the page got so far, as {node: reason}."""
        await socket.send_json({"action": "ping"})
        found = []
        while (message := await socket.receive_json(timeout=5))["type"] != "pong":
            if message["type"] == "schedule_flags":
                found.append({node: flag["reason"] for node, flag in message["data"].items()})
        return found

    async def open_schedule(self, user):
        """What the page does when someone opens Schedule: load it, then say it was seen."""
        status, info = await self.call("GET", "/api/schedule", user)
        self.assertEqual(status, 200)
        self.assertEqual((await self.call("POST", "/api/schedule/seen", user, {"upto": info["flags_upto"]}))[0], 200)
        return info


class FailureFlagTests(FlagApp, AioHTTPTestCase):
    REFUSED = "Connect 1986: failed: 1986 is not in connect targets"

    async def test_a_failed_job_flags_its_node_until_the_schedule_is_opened(self):
        self.refuse()
        page, replayed = await self.open_page("bea")
        self.assertEqual(replayed, [{}])
        self.job()
        await self.engine.run_due(DUE)
        self.assertEqual(await self.flags(page), [{REPEATER: self.REFUSED}])
        await self.open_schedule("bea")
        self.assertEqual(await self.flags(page), [{}])

    async def test_a_skipped_job_flags_its_node(self):
        self.auth.create_user("gone", "long-password", "operator")
        self.job(owner="gone")
        self.auth.delete_user("gone")
        await self.engine.run_due(DUE)
        _, flags = await self.open_page("bea")
        self.assertEqual(flags, [{REPEATER: "Connect 1986: skipped: the account gone was removed"}])

    async def test_a_job_that_breaks_unexpectedly_flags_its_node(self):
        async def broken(_command, _local):
            raise OSError("disk full")

        self.engine.run_command = broken
        self.job()
        with self.assertLogs("smelite", "ERROR"):
            await self.engine.run_due(DUE)
        _, flags = await self.open_page("bea")
        self.assertEqual(flags, [{REPEATER: "Connect 1986: failed: unexpected error, see the service's log"}])

    async def test_a_job_that_works_flags_nothing(self):
        page, _ = await self.open_page("bea")
        self.job(node=HUB)
        await self.engine.run_due(DUE)
        self.assertEqual(self.log.recent()[0]["result"], "done")
        self.assertEqual(await self.flags(page), [])

    async def test_run_now_flags_a_failure_too(self):
        self.refuse()
        page, _ = await self.open_page("bea")
        job = self.job()
        await self.call("POST", f"/api/schedule/{job.id}/run", "ada", {})
        self.assertEqual(await self.flags(page), [{REPEATER: self.REFUSED}])

    async def test_opening_the_schedule_clears_the_flag_for_that_user_only(self):
        self.refuse()
        self.job()
        await self.engine.run_due(DUE)
        (beas, _), (beas_phone, _), (adas, _) = [await self.open_page(user) for user in ("bea", "bea", "ada")]
        await self.open_schedule("bea")
        self.assertEqual(await self.flags(beas), [{}])
        self.assertEqual(await self.flags(beas_phone), [{}])
        self.assertEqual(await self.flags(adas), [])
        self.assertEqual((await self.open_page("ada"))[1], [{REPEATER: self.REFUSED}])

    async def test_a_flag_and_who_cleared_it_survive_a_reload_and_a_restart(self):
        self.refuse()
        self.job()
        await self.engine.run_due(DUE)
        await self.open_schedule("bea")
        for restart in (False, True):
            if restart:
                await self.restart()
            self.assertEqual((await self.open_page("bea"))[1], [{}])
            self.assertEqual((await self.open_page("ada"))[1], [{REPEATER: self.REFUSED}])

    async def test_a_later_failure_raises_the_flag_again_for_everyone(self):
        self.refuse()
        self.job()
        await self.engine.run_due(DUE)
        await self.open_schedule("bea")
        await self.engine.run_due(DUE)
        self.assertEqual((await self.open_page("bea"))[1], [{REPEATER: self.REFUSED}])

    async def test_a_failure_after_the_schedule_was_read_stays_flagged(self):
        self.refuse()
        self.job()
        await self.engine.run_due(DUE)
        _, info = await self.call("GET", "/api/schedule", "bea")
        await self.engine.run_due(DUE)
        await self.call("POST", "/api/schedule/seen", "bea", {"upto": info["flags_upto"]})
        self.assertEqual((await self.open_page("bea"))[1], [{REPEATER: self.REFUSED}])

    async def test_the_schedule_of_one_node_clears_only_what_it_lists(self):
        """Admin's Schedule tab with a node picked, which is how a ⚠ opens it (arakasi1/sm-elite#300)."""
        for node, kind in ((HUB, LINK), (HUB, ACTION), (REPEATER, ACTION), (EVENT, MESSAGE)):
            await self.engine.flag_failure(node, f"{kind} failed", kind=kind)
        _, info = await self.call("GET", "/api/schedule", "ada")
        for node, left in (
            # Scheduled links aren't in the schedule, so the older failure of one shows again.
            (HUB, {HUB: "link failed", REPEATER: "action failed", EVENT: "message failed"}),
            (EVENT, {HUB: "link failed", REPEATER: "action failed"}),
            (REPEATER, {HUB: "link failed"}),
        ):
            reply = await self.call("POST", "/api/schedule/seen", "ada", {"upto": info["flags_upto"], "node": node, "actions": True})
            self.assertEqual(reply, (200, {"ok": True}))
            self.assertEqual((await self.open_page("ada"))[1], [left], node)
        self.assertEqual(len((await self.open_page("bea"))[1][0]), 3)

    async def test_an_operator_cannot_clear_an_admins_failure_that_way(self):
        await self.engine.flag_failure(HUB, "action failed", kind=ACTION)
        await self.engine.flag_failure(HUB, "message failed", kind=MESSAGE)
        await self.call("POST", "/api/schedule/seen", "op", {"upto": 99, "node": HUB, "actions": True})
        self.assertEqual((await self.open_page("op"))[1], [{}])
        self.auth.update_user("op", "admin", None)
        self.assertEqual(self.store.flags.unseen("op", [HUB], [ACTION])[HUB]["reason"], "action failed")

    async def test_a_user_gets_flags_only_on_nodes_they_may_control(self):
        self.refuse()
        page, _ = await self.open_page("hubadmin")
        self.job()
        await self.engine.run_due(DUE)
        self.assertEqual(await self.flags(page), [])
        self.job(node=HUB)
        await self.engine.run_due(DUE)
        self.assertEqual(await self.flags(page), [{HUB: self.REFUSED}])

    async def test_a_flag_on_a_node_the_user_could_not_control_yet_is_not_cleared_unseen(self):
        self.refuse()
        self.job()
        await self.engine.run_due(DUE)
        await self.open_schedule("hubadmin")
        self.auth.update_user("hubadmin", "admin", [HUB, REPEATER])
        self.assertEqual((await self.open_page("hubadmin"))[1], [{REPEATER: self.REFUSED}])

    async def test_a_page_whose_user_was_limited_or_logged_out_gets_no_more_flags(self):
        self.refuse()
        (limited, _), (gone, _) = await self.open_page("bea"), await self.open_page("ada")
        self.auth.update_user("bea", "admin", [HUB])
        self.auth.drop_session(self.tokens["ada"])
        await self.engine.flag_failure(REPEATER, "late")
        self.assertEqual((await self.flags(limited), await self.flags(gone)), ([], []))

    async def test_a_viewer_and_someone_not_logged_in_are_never_sent_flags(self):
        self.refuse()
        pages = [(await self.open_page(user)) for user in ("looker", None)]
        self.job()
        await self.engine.run_due(DUE)
        for page, replayed in pages:
            self.assertEqual((replayed, await self.flags(page)), ([], []))
        for user in ("looker", None):
            self.assertEqual((await self.call("POST", "/api/schedule/seen", user, {"upto": 1}))[0], 401)

    async def test_any_scheduler_can_flag_a_node(self):
        page, _ = await self.open_page("bea")
        await self.engine.flag_failure(HUB, "Sunday net didn't start: 1981 not connected", when=1000.0)
        await self.engine.flag_failure(EVENT, "Second net skipped")
        self.assertEqual(await self.flags(page), [
            {HUB: "Sunday net didn't start: 1981 not connected"},
            {HUB: "Sunday net didn't start: 1981 not connected", EVENT: "Second net skipped"},
        ])

    async def test_seen_takes_only_a_flag_number(self):
        for body in ({}, {"upto": "1"}, {"upto": True}, {"upto": -1}, {"upto": 2**64}):
            self.assertEqual((await self.call("POST", "/api/schedule/seen", "bea", body))[0], 400, body)

    async def test_a_backup_from_before_flags_restores_without_any(self):
        await self.engine.flag_failure(HUB, "before the restore")
        old = self.data / "old.db"
        self.store.backup_to(old)
        with contextlib.closing(sqlite3.connect(old)) as db:
            db.executescript("DROP TABLE flags; DROP TABLE flags_seen")
        self.store.restore_from(old)
        self.assertEqual((await self.open_page("bea"))[1], [{}])
        await self.engine.flag_failure(HUB, "after the restore")
        self.assertEqual((await self.open_page("bea"))[1], [{HUB: "after the restore"}])


class OperatorFlagTests(FlagApp, AioHTTPTestCase):
    """Schedule is for admins on a hub network, so an operator is flagged only what they can open: scheduled links."""

    async def test_a_failed_action_is_flagged_to_admins_only(self):
        self.refuse()
        (ops, replayed), (adas, _) = await self.open_page("op"), await self.open_page("ada")
        self.job()
        await self.engine.run_due(DUE)
        self.assertEqual((replayed, await self.flags(ops)), ([{}], []))
        self.assertEqual(len(await self.flags(adas)), 1)
        self.assertEqual((await self.open_page("op"))[1], [{}])

    async def test_an_action_that_fails_later_leaves_an_operator_the_flag_of_the_scheduled_link(self):
        await self.engine.flag_failure(REPEATER, "Sunday net didn't start", kind=LINK)
        await self.engine.flag_failure(REPEATER, "Connect 1986: failed")
        self.assertEqual((await self.open_page("op"))[1], [{REPEATER: "Sunday net didn't start"}])
        self.assertEqual((await self.open_page("ada"))[1], [{REPEATER: "Connect 1986: failed"}])
        # Opening either dialog still clears both for an admin.
        await self.open_schedule("ada")
        self.assertEqual((await self.open_page("ada"))[1], [{}])

    async def test_opening_scheduled_links_clears_no_flag_an_operator_was_not_shown(self):
        await self.engine.flag_failure(REPEATER, "Sunday net didn't start", kind=LINK)
        await self.engine.flag_failure(HUB, "Connect 1986: failed")
        self.assertEqual((await self.call("POST", "/api/schedule/seen", "op", {"upto": self.store.flags.newest()}))[0], 200)
        self.assertEqual((await self.open_page("op"))[1], [{}])
        self.auth.update_user("op", "admin", None)
        self.tokens["op"] = self.auth.create_session(self.auth.get_user("op"))
        self.assertEqual((await self.open_page("op"))[1], [{HUB: "Connect 1986: failed"}])


class NoRolesTests(FlagApp, AioHTTPTestCase):
    """A site with no role keys: no flags, and the schedule's answer as before."""

    def settings(self):
        settings = Settings(demo=True)
        settings.nodes = [NodeConfig(node=node, host="demo", port=0, user="demo", password="") for node in ("1998", "1999")]
        return settings

    async def test_a_failed_job_sends_nothing_and_the_api_is_unchanged(self):
        self.refuse()
        page, replayed = await self.open_page("ada")
        self.job(node="1998")
        await self.engine.run_due(DUE)
        self.assertEqual((replayed, await self.flags(page)), ([], []))
        status, info = await self.call("GET", "/api/schedule", "ada")
        self.assertEqual(status, 200)
        self.assertEqual(set(info), {"jobs", "nodes", "actions", "commands", "sounds", "timezone", "now", "weekday", "today"})
        self.assertTrue(info["jobs"][0]["last_result"].startswith("failed"))
        self.assertEqual((await self.call("POST", "/api/schedule/seen", "ada", {"upto": 1}))[0], 404)


if __name__ == "__main__":
    unittest.main()
