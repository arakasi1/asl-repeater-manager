"""Scheduled Link to and Remove from hub (fork feature): the verbs on the schedule, links read back, plays that wait."""

import asyncio
import time
import unittest
from dataclasses import replace
from datetime import datetime
from unittest import mock

import test_advanced_drawer as drawer
from test_manager_verbs import CANYON, EVENT_1, EVENT_2, HUB, MESA, OUTSIDE, PARTNER, PARTNER_HUB, RIDGE, STATEWIDE, VerbCase

from asl_rm import monitor, scheduled_actions
from asl_rm.demo_network import Link
from asl_rm.schedule import Job, ScheduleStore
from asl_rm.server import schedule_add, schedule_edit, schedule_get, schedule_run, schedule_update

DUE = datetime(2099, 11, 10, 20, 0)  # a Tuesday
SOUND = "announcements/net-tonight"
IN_PLACE = "already in place, nothing sent"


class ScheduleCase(VerbCase):
    """The hub demo's network with a schedule: its routes and the verbs' own."""

    async def get_application(self):
        app = await super().get_application()
        self.store = self.engine.schedule = self.engine.scheduled_actions.store = ScheduleStore(self.engine.settings.data_dir / "schedule.db")
        # Only links that stay up by themselves, so nothing comes or goes mid-test.
        self.links.links = [link for link in self.links.links if link.window is None]
        app.router.add_get("/api/schedule", schedule_get)
        app.router.add_post("/api/schedule", schedule_add)
        app.router.add_post("/api/schedule/{id}", schedule_update)
        app.router.add_put("/api/schedule/{id}", schedule_edit)
        app.router.add_post("/api/schedule/{id}/run", schedule_run)
        return app

    def job(self, action, node, target="", owner="ada", **fields):
        return self.store.add(Job(node=node, action=action, at="20:00", days=[1], owner=owner, target=target, **fields))

    async def run_job(self, action, node, target="", owner="ada", **fields):
        return await self.engine.run_scheduled(self.job(action, node, target, owner, **fields))

    async def call(self, method, path, user="ada", body=None):
        response = await self.client.request(method, path, json=body, headers={"Cookie": f"asl-rm={self.tokens[user]}"})
        return response.status, await response.json()

    def flags(self):
        return {node: flag["reason"] for node, flag in self.store.flags.unseen("ada", self.engine.settings.monitored_ids()).items()}


class ScheduledMoveTests(ScheduleCase):
    async def test_a_scheduled_move_replaces_the_dialed_out_link_like_the_button(self):
        saved = self.job("move", CANYON, EVENT_1)
        await self.engine.run_due(DUE)
        self.assertEqual(self.sent, [
            (EVENT_1, f"rpt cmd {EVENT_1} ilink 13 {CANYON}"),
            (HUB, f"rpt cmd {HUB} ilink 11 {CANYON}"),
        ])
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})
        self.assertIn("Linked Canyon Point to Event 1", self.store.get(saved.id).last_result)
        self.assertEqual(self.entries(), [("ada", "scheduled link to", CANYON, EVENT_1, "done")])
        self.assertEqual(self.flags(), {})

    async def test_a_link_that_replaces_nothing_is_made_without_a_question_when_due_and_by_run_now(self):
        # The button asks first (#171); saving the action, or pressing Run now, is the answer here.
        saved = self.job("move", CANYON, EVENT_1)
        for run in (lambda: self.engine.run_due(DUE), lambda: self.call("POST", f"/api/schedule/{saved.id}/run", body={})):
            self.links.links = []
            self.sent.clear()
            await run()
            self.assertEqual(self.sent, [(EVENT_1, f"rpt cmd {EVENT_1} ilink 13 {CANYON}")])
            self.assertIn("Linked Canyon Point to Event 1", self.store.get(saved.id).last_result)

    async def test_it_leaves_its_owners_undo_alone(self):
        status, data = await self.post("move", node=RIDGE, target=EVENT_2, confirm=True)
        self.assertTrue(data["ok"], data)
        self.assertNotIn("failed", await self.run_job("move", CANYON, EVENT_1))
        status, data = await self.post("undo")
        self.assertEqual((status, data.get("ok")), (200, True), data)
        self.assertEqual(set(self.linked(RIDGE)), {HUB})
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})

    async def test_it_gives_its_owner_nothing_to_undo(self):
        await self.run_job("move", CANYON, EVENT_1)
        self.assertEqual((await self.post("undo"))[0], 400)

    async def test_already_on_the_target_is_reported_and_nothing_is_sent(self):
        saved = self.job("move", CANYON, HUB)
        self.assertEqual(await self.engine.run_scheduled(saved), IN_PLACE)
        self.assertEqual(self.sent, [])
        self.assertEqual(self.store.get(saved.id).last_result, IN_PLACE)
        self.assertEqual(self.entries(), [("ada", "scheduled link to", CANYON, HUB, "done")])
        self.assertEqual(self.flags(), {})

    async def test_linked_to_the_target_some_other_way_is_a_failure_that_says_how(self):
        self.links.links.append(Link(EVENT_1, CANYON, "Transceive"))
        result = await self.run_job("move", CANYON, HUB)
        self.assertEqual(result, "failed: Canyon Point is linked to Hub, but also to Event 1")
        self.links.links = [Link(HUB, CANYON, "Monitor")]
        result = await self.run_job("move", CANYON, HUB)
        self.assertEqual(result, "failed: Canyon Point is linked to Hub, but in Monitor mode")
        self.assertEqual(self.sent, [])

    async def test_a_refused_link_keeps_the_old_one_and_is_flagged(self):
        self.on_send = lambda command, local: "Error: no such node" if " ilink 13 " in command else None
        result = await self.run_job("move", CANYON, EVENT_1)
        self.assertTrue(result.startswith("failed: Event 1 refused the link: no such node"), result)
        self.assertEqual(set(self.linked(CANYON)), {HUB})
        self.assertEqual(self.entries(), [("ada", "scheduled link to", CANYON, EVENT_1, "failed")])
        self.assertIn("no such node", self.flags()[CANYON])

    async def test_a_link_that_never_comes_up_is_a_failure(self):
        self.engine.verbs.confirm_seconds = 0.2
        self.on_send = lambda command, local: "OK" if " ilink 13 " in command else None
        self.assertIn("did not come up", await self.run_job("move", CANYON, EVENT_1))
        self.assertEqual(set(self.linked(CANYON)), {HUB})

    async def test_a_link_that_couldnt_be_canceled_either_says_that_it_may_still_come_up(self):
        self.engine.verbs.confirm_seconds = 0.2
        why = "this node's gate doesn't take that command from the login it came with"
        self.on_send = lambda command, local: "OK" if " ilink 13 " in command else f"Error: {why}"
        saved = self.job("move", CANYON, EVENT_1, note=(note := "n" * 80))
        await self.engine.run_due(DUE)
        said = (f"failed: The link from Event 1 to Canyon Point did not come up within 0 s. Canceling it failed: {why}. Nothing was "
                "dropped. It may still come up, so check its links.")
        self.assertIn(said, self.store.get(saved.id).last_result)
        self.assertIn(said, self.flags()[CANYON])
        detail = self.log.recent(1)[0]["detail"]
        self.assertTrue(detail.startswith(f"{note} · {said}"), detail)
        self.assertTrue(detail.endswith(f"rpt cmd {EVENT_1} ilink 11 {CANYON}"), detail)

    async def test_an_old_link_that_stays_up_is_not_reported_as_moved(self):
        self.engine.verbs.confirm_seconds = 0.3
        self.on_send = lambda command, local: "OK" if " ilink 11 " in command else None
        result = await self.run_job("move", CANYON, EVENT_1)
        self.assertTrue(result.startswith("failed: sent, but reading the links back, Canyon Point is linked to Event 1, but also to Hub"), result)

    async def test_a_partner_hub_moves_to_an_outside_node(self):
        self.assertIn("Linked Valley Hub to 1986", await self.run_job("move", PARTNER_HUB, STATEWIDE))
        self.assertIn(STATEWIDE, self.linked(PARTNER_HUB))

    async def test_a_move_the_owner_could_not_make_is_skipped(self):
        # op controls Canyon Point and Event 1, but not the hub it would leave.
        result = await self.run_job("move", CANYON, EVENT_1, owner="op")
        self.assertEqual(result, f"skipped: op may not control {HUB}")
        result = await self.run_job("move", CANYON, EVENT_2, owner="op")
        self.assertEqual(result, f"skipped: op may not control {EVENT_2}")
        self.assertEqual(self.sent, [])
        self.assertEqual({entry[-1] for entry in self.entries()}, {"refused"})


    async def busy(self, meanwhile):
        """Run a scheduled Link to on Canyon Point while another change to it runs, which does ``meanwhile``."""
        verbs = self.engine.verbs
        with verbs.hold({CANYON}):
            run = asyncio.create_task(self.run_job("move", CANYON, EVENT_1))
            await asyncio.sleep(0.2)
            self.assertFalse(run.done())
            meanwhile()
        return await run

    def put(self, hub):
        self.links.links = [link for link in self.links.links if CANYON not in (link.caller, link.callee)] + [Link(hub, CANYON)]

    async def test_it_waits_for_another_change_and_goes_by_the_links_then(self):
        result = await self.busy(lambda: self.put(EVENT_2))
        self.assertTrue(result.startswith("Linked Canyon Point to Event 1"), result)
        self.assertEqual((set(self.linked(CANYON)), self.flags()), ({EVENT_1}, {}))

    async def test_what_another_change_did_already_is_in_place(self):
        self.assertEqual(await self.busy(lambda: self.put(EVENT_1)), IN_PLACE)
        self.assertEqual(self.sent, [])

    async def test_run_now_does_not_wait_for_another_change(self):
        with self.engine.verbs.hold({CANYON}):
            result = await self.engine.scheduled_actions.run_now(self.job("move", CANYON, EVENT_1), by="ada", peer="")
        self.assertEqual(result, "failed: a change to Canyon Point is still running")


class ScheduledRemoveTests(ScheduleCase):
    async def test_it_drops_the_node_from_the_hub_whichever_of_the_two_it_is_set_on(self):
        for on, other in ((HUB, CANYON), (CANYON, HUB)):
            self.links.links = [Link(HUB, CANYON)]
            self.sent.clear()
            result = await self.run_job("remove", on, other)
            self.assertIn("Removed Canyon Point from Hub", result)
            self.assertEqual(self.sent, [(HUB, f"rpt cmd {HUB} ilink 11 {CANYON}")])
            self.assertEqual(self.linked(CANYON), {})
        self.assertEqual((await self.post("undo"))[0], 400)

    async def test_a_link_of_two_hubs_that_only_the_one_that_dials_it_shows_goes_too(self):
        self.only_the_dialer_shows_connecting()
        self.links.links = [Link(EVENT_1, HUB, made=time.time(), connecting=3600.0)]
        self.assertIn("Removed Event 1 from Hub", await self.run_job("remove", HUB, EVENT_1))
        self.assertEqual((self.sent, self.linked(EVENT_1)), ([(EVENT_1, f"rpt cmd {EVENT_1} ilink 11 {HUB}")], {}))

    async def test_a_node_not_in_the_hub_is_already_in_place(self):
        self.assertEqual(await self.run_job("remove", EVENT_2, CANYON), IN_PLACE)
        self.assertEqual(self.sent, [])

    async def test_a_hub_that_cannot_be_read_is_a_failure_not_in_place(self):
        with mock.patch.object(self.engine, "_poll_node", return_value={"node": HUB, "online": False}):
            result = await self.run_job("remove", HUB, CANYON)
        self.assertEqual(result, "failed: Hub isn't answering, so its links can't be read")
        self.assertIn(HUB, self.flags())


class RemoveWhileRedialingTests(ScheduleCase):
    control = "direct"

    async def test_a_link_only_the_repeater_shows_is_dropped(self):
        poll = self.engine._poll_node

        async def redialing(node):
            # Canyon Point dialed the hub, and the link is down for a moment.
            snapshot = await poll(node)
            conns = [conn for conn in snapshot["conns"] if {node, conn["node"]} != {HUB, CANYON} or conn["direction"] == "OUT"]
            return {**snapshot, "conns": conns}

        self.engine._poll_node = redialing
        result = await self.run_job("remove", HUB, CANYON)
        self.assertTrue(result.startswith("Removed Canyon Point from Hub"), result)
        self.assertEqual((self.sent, self.linked(CANYON)), ([(CANYON, f"rpt cmd {CANYON} ilink 11 {HUB}")], {}))


class ReadBackTests(ScheduleCase):
    """Connect, Monitor, Local monitor, Disconnect and Disconnect all on a site with roles."""

    async def test_a_connect_is_reported_once_the_link_is_up(self):
        result = await self.run_job("connect", EVENT_2, OUTSIDE, permanent=True)
        self.assertEqual(result, f"ran rpt cmd {EVENT_2} ilink 13 {OUTSIDE} (OK: demo accepted `rpt cmd {EVENT_2} ilink 13 {OUTSIDE}`)")
        self.assertEqual(self.linked(EVENT_2)[OUTSIDE], "ESTABLISHED")

    async def test_what_already_holds_is_not_sent(self):
        self.links.links = [Link(EVENT_2, OUTSIDE), Link(STATEWIDE, EVENT_1, "Monitor")]
        for action, hub, target in (("connect", EVENT_2, OUTSIDE), ("monitor", EVENT_1, STATEWIDE),
                                    ("disconnect", EVENT_2, STATEWIDE), ("disconnect_all", HUB, "")):
            self.assertEqual(await self.run_job(action, hub, target), IN_PLACE, action)
        self.assertEqual(self.sent, [])

    async def test_a_link_in_another_mode_is_not_in_place(self):
        self.links.links = [Link(EVENT_2, OUTSIDE, "Monitor")]
        self.assertTrue((await self.run_job("connect", EVENT_2, OUTSIDE)).startswith("ran "))
        (link,) = self.links.links
        self.assertEqual(link.mode, "Transceive")
        self.assertTrue((await self.run_job("local_monitor", EVENT_2, OUTSIDE)).startswith("ran "))
        (link,) = self.links.links
        self.assertEqual(link.mode, "Local Monitor")

    async def test_a_command_taken_but_not_carried_out_is_a_failure(self):
        self.engine.verbs.confirm_seconds = 0.2
        self.on_send = lambda command, local: "OK"
        self.links.links = [Link(HUB, OUTSIDE)]
        for action, hub, target, why in (
            ("connect", EVENT_2, OUTSIDE, f"Event 2 isn't linked to {OUTSIDE}"),
            ("monitor", HUB, OUTSIDE, f"Hub is linked to {OUTSIDE}, but in Transceive mode"),
            ("disconnect", HUB, OUTSIDE, f"Hub is still linked to {OUTSIDE}"),
            ("disconnect_all", HUB, "", f"Hub is still linked to {OUTSIDE}"),
        ):
            result = await self.run_job(action, hub, target)
            self.assertTrue(result.startswith(f"failed: sent, but reading the links back, {why}"), result)
            self.assertIn(hub, self.flags())

    async def test_a_link_still_connecting_is_not_reported_as_up(self):
        self.engine.verbs.confirm_seconds = 0.2
        self.links.connect_seconds = 60
        result = await self.run_job("connect", EVENT_2, OUTSIDE)
        self.assertTrue(result.startswith(f"failed: sent, but reading the links back, Event 2 is still connecting to {OUTSIDE}"), result)

    async def test_a_rejected_command_is_a_failure_as_before(self):
        self.on_send = lambda command, local: "Error: no such node"
        self.assertEqual(await self.run_job("connect", EVENT_2, OUTSIDE), "failed: no such node")

    async def test_a_node_that_cannot_be_read_still_gets_the_command(self):
        self.engine.verbs.confirm_seconds = 0.1
        with mock.patch.object(self.engine, "_poll_node", return_value={"node": EVENT_2, "online": False}):
            result = await self.run_job("connect", EVENT_2, OUTSIDE)
        self.assertTrue(result.startswith(f"ran rpt cmd {EVENT_2} ilink 3 {OUTSIDE} (OK"), result)
        self.assertIn("Event 2 isn't answering, so its links can't be read", result)


class ScheduledPlayTests(ScheduleCase):
    """A scheduled play waits until its node is unkeyed, read from the node itself: no page is open in these tests."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.keyed = {}
        self.reads = 0
        poll = self.engine._poll_node

        async def read(local):
            self.reads += 1
            return {**await poll(local), "rx_keyed": False, "remote_keyed": False, **self.keyed}

        self.engine._poll_node = read
        for name, value in (("POLITE_POLL", 0.01), ("POLITE_CLEAR", 0.03)):
            patch = mock.patch.object(monitor, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def play(self, **fields):
        return self.job("play", HUB, sound=SOUND, **fields)

    async def waiting(self):
        """Until the play has read the node a few times, so it is waiting and hasn't played."""
        seen = self.reads
        await self.until(lambda: self.reads >= seen + 8)

    async def done(self, saved):
        await self.until(lambda: self.store.get(saved.id).last_result)
        return self.store.get(saved.id).last_result

    def sounds(self):
        return [command for _local, command in self.sent if "play" in command]

    async def test_it_waits_for_either_receiver_then_plays_and_records_it(self):
        for keyed in ({"rx_keyed": True}, {"remote_keyed": True}):
            self.sent.clear()
            self.keyed = keyed
            saved = self.play(scope="links")
            await self.engine.run_due(DUE)
            await self.waiting()
            self.assertEqual((self.sounds(), self.store.get(saved.id).last_result), ([], ""))
            self.keyed = {}
            self.assertEqual(await self.done(saved), f"played {SOUND}")
            self.assertEqual(len(self.sounds()), 1)
            self.store.delete(saved.id)
        self.assertEqual(self.entries(), [("ada", "scheduled play sound", HUB, SOUND, "done")] * 2)

    async def test_a_waiting_play_holds_up_nothing_else(self):
        self.keyed = {"rx_keyed": True}
        self.play(date="2099-11-10")
        self.store.add(Job(node=EVENT_2, action="connect", at="20:00", days=[1], owner="ada", target=OUTSIDE))
        await self.engine.run_due(DUE)
        self.assertIn(OUTSIDE, self.linked(EVENT_2))
        self.assertEqual(self.sounds(), [])

    async def test_it_gives_up_on_a_node_that_stays_busy_and_says_so(self):
        for keyed, why in (({"rx_keyed": True}, "Hub stayed busy for 5 minutes"),
                           ({"online": False}, "Hub isn't answering, so it can't be told whether it is busy")):
            self.keyed = keyed
            saved = self.play()
            with mock.patch.object(monitor, "POLITE_WAIT", 0.1):
                await self.engine.run_due(DUE)
                self.assertEqual(await self.done(saved), f"failed: {why}")
            self.assertEqual(self.sounds(), [])
            self.assertIn(why, self.flags()[HUB])
            self.store.delete(saved.id)

    async def test_a_play_the_node_refuses_is_a_failure(self):
        self.on_send = lambda command, local: "Error: not permitted"
        saved = self.play()
        await self.engine.run_due(DUE)
        self.assertEqual(await self.done(saved), "failed: Error: not permitted")

    async def test_run_now_answers_while_it_waits_and_never_plays_twice(self):
        self.keyed = {"rx_keyed": True}
        saved = self.play()
        with mock.patch.object(scheduled_actions, "RUN_NOW_WAIT", 0.05):
            for _ in range(2):
                _, data = await self.call("POST", f"/api/schedule/{saved.id}/run", body={})
                self.assertEqual(data["result"], "waiting for Hub to be unkeyed; Last run will say how it went")
                self.assertEqual(data["job"]["last_result"], "")
        self.keyed = {}
        self.assertEqual(await self.done(saved), f"played {SOUND}")
        self.assertEqual(len(self.sounds()), 1)
        # With nobody talking the reply is the result itself.
        _, data = await self.call("POST", f"/api/schedule/{saved.id}/run", body={})
        self.assertEqual(data["result"], f"played {SOUND}")

    async def test_one_changed_while_it_waits_never_plays(self):
        def edit(**fields):
            return lambda saved: self.store.update(replace(saved, **fields))

        for change, why in (
            (lambda saved: self.store.delete(saved.id), "removed"),
            (lambda saved: self.store.set_enabled(saved.id, False), "paused"),
            (edit(node=EVENT_1), "edited"), (edit(sound="reboot"), "edited"), (edit(scope="links"), "edited"),
            (edit(owner="op"), "edited"), (edit(action="connect", target=OUTSIDE), "edited"),
        ):
            self.keyed = {"rx_keyed": True}
            saved = self.play()
            await self.engine.run_due(DUE)
            await self.waiting()
            change(saved)
            logged = len(self.entries())
            self.keyed = {}
            await self.until(lambda: len(self.entries()) > logged)
            self.assertEqual(self.entries()[-1], ("ada", "scheduled play sound", HUB, SOUND, "refused"))
            self.assertIn(f"skipped: it was {why} while it waited", self.log.recent()[0]["detail"])
            self.assertEqual(self.flags(), {})  # somebody did that on purpose (#195)
            self.store.delete(saved.id)
        self.assertEqual(self.sounds(), [])

    async def test_an_owner_who_lost_the_right_while_it_waited_is_skipped(self):
        for nodes, why in (([EVENT_1], f"op may not control {HUB}"), (None, "the account op was removed")):
            self.engine.auth.delete_user("op")
            self.engine.auth.create_user("op", "long-password", "operator", [HUB])
            self.keyed = {"rx_keyed": True}
            saved = self.play(owner="op")
            await self.engine.run_due(DUE)
            await self.waiting()
            self.engine.auth.delete_user("op")
            if nodes:
                self.engine.auth.create_user("op", "long-password", "operator", nodes)
            self.keyed = {}
            self.assertEqual(await self.done(saved), f"skipped: {why}")
            self.store.delete(saved.id)
        self.assertEqual(self.sounds(), [])

    async def test_a_one_time_play_that_turned_itself_off_still_plays(self):
        self.keyed = {"rx_keyed": True}
        saved = self.play(date="2099-11-10")
        await self.engine.run_due(DUE)
        self.assertFalse(self.store.get(saved.id).enabled)
        await self.waiting()
        self.keyed = {}
        self.assertEqual(await self.done(saved), f"played {SOUND}")

    async def test_stopping_the_service_records_that_it_did_not_play(self):
        self.keyed = {"rx_keyed": True}
        saved = self.play()
        closed = self.store.close
        with mock.patch.object(self.store, "close"):
            await self.engine.run_due(DUE)
            await self.waiting()
            await self.engine.close()
        self.addCleanup(closed)
        self.assertEqual(self.store.get(saved.id).last_result, "failed: the dashboard was stopped while this ran")
        self.assertEqual(self.sounds(), [])


class ScheduledVerbRouteTests(ScheduleCase):
    """What an admin kept to some nodes may schedule, change and run: what the buttons would allow. Operators can't at all."""

    async def get_application(self):
        app = await super().get_application()
        auth = self.engine.auth
        auth.create_user("kept", "long-password", "admin", auth.get_user("op").nodes)
        self.tokens["kept"] = auth.create_session(auth.get_user("kept"))
        return app

    def body(self, action="move", node=CANYON, target=EVENT_1, **more):
        return {"node": node, "action": action, "target": target, "at": "20:00", "days": [1], **more}

    async def test_the_form_offers_the_verbs_with_the_nodes_each_is_for(self):
        _, info = await self.call("GET", "/api/schedule")
        offered = {item["id"]: item for item in info["actions"]}
        self.assertEqual((offered["move"]["label"], offered["remove"]["label"]), ("Link to", "Remove from hub"))
        self.assertEqual(set(offered["move"]["nodes"]), {CANYON, MESA, RIDGE, PARTNER, PARTNER_HUB})
        self.assertEqual(set(offered["remove"]["nodes"]), set(info["nodes"]))
        self.assertNotIn("nodes", offered["connect"])
        _, info = await self.call("GET", "/api/schedule", "kept")
        self.assertEqual([item["nodes"] for item in info["actions"] if item["id"] == "move"], [[CANYON]])

    async def test_the_list_has_the_actions_on_the_nodes_the_account_may_control(self):
        # One on a node since taken off the site stays there for an admin of all nodes, who can still remove it.
        for node in (CANYON, EVENT_2, "1998"):
            self.job("connect", node, OUTSIDE)
        for who, nodes in (("ada", [CANYON, EVENT_2, "1998"]), ("kept", [CANYON])):
            _, info = await self.call("GET", "/api/schedule", who)
            self.assertCountEqual([job["node"] for job in info["jobs"]], nodes)
        gone = next(job for job in self.store.jobs() if job.node == "1998")
        for who, status in (("kept", 403), ("ada", 200)):
            self.assertEqual((await self.call("POST", f"/api/schedule/{gone.id}", who, {"enabled": False}))[0], status)

    async def test_they_schedule_and_run_what_their_buttons_could_do(self):
        self.links.links = []
        status, data = await self.call("POST", "/api/schedule", "kept", self.body())
        self.assertEqual(status, 200, data)
        self.assertEqual((data["job"]["action"], data["job"]["action_label"], data["job"]["permanent"]), ("move", "Link to", False))
        status, data = await self.call("POST", f"/api/schedule/{data['job']['id']}/run", "kept")
        self.assertEqual(status, 200, data)
        self.assertIn("Linked Canyon Point to Event 1", data["result"])
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})

    async def test_every_route_refuses_a_node_the_account_may_not_control(self):
        barred = self.body(target=EVENT_2)
        self.assertEqual((await self.call("POST", "/api/schedule", "kept", barred))[0], 403)
        self.assertEqual((await self.call("POST", "/api/schedule", "kept", self.body("remove", EVENT_1, MESA)))[0], 403)
        own = self.job("move", CANYON, EVENT_1, owner="kept")
        self.assertEqual((await self.call("PUT", f"/api/schedule/{own.id}", "kept", barred))[0], 403)
        self.assertEqual(self.store.get(own.id).target, EVENT_1)
        self.assertEqual(self.sent, [])

    async def test_resuming_or_running_someone_elses_takes_what_saving_it_would(self):
        # It runs as the admin who saved it, so this would lend them the admin's access.
        for admins in (self.job("move", CANYON, EVENT_2), self.job("remove", CANYON, HUB), self.job("remove", EVENT_1, MESA)):
            path = f"/api/schedule/{admins.id}"
            status, _ = await self.call("POST", path, "kept", {"enabled": False})
            self.assertEqual((status, self.store.get(admins.id).enabled), (200, False))
            status, data = await self.call("POST", path, "kept", {"enabled": True})
            self.assertEqual((status, data["error"]), (403, "not allowed on this node"))
            self.assertFalse(self.store.get(admins.id).enabled)
            status, data = await self.call("POST", f"{path}/run", "kept", {})
            self.assertEqual((status, data["error"]), (403, "not allowed on this node"))
        self.assertEqual(self.sent, [])
        self.assertEqual((await self.call("POST", path, "ada", {"enabled": True}))[0], 200)

    async def test_run_now_checks_the_hub_it_leaves_for_whoever_pressed_it(self):
        admins = self.job("move", CANYON, EVENT_1)
        _, data = await self.call("POST", f"/api/schedule/{admins.id}/run", "kept", {})
        self.assertEqual(data["result"], f"skipped: kept may not control {HUB}")
        self.assertEqual(self.sent, [])

    async def test_one_that_could_never_be_made_is_refused_when_saved(self):
        for body, why in (
            (self.body(target=MESA), "pick a hub or a node outside the network"),
            (self.body(node=EVENT_1, target=HUB), "not one of the repeaters or partner hubs"),
            (self.body(target=OUTSIDE), "can only join or leave a hub"),
            (self.body("remove", CANYON, MESA), "not one of the hubs"),
            (self.body(target="abc"), "node number"),
        ):
            status, data = await self.call("POST", "/api/schedule", body=body)
            self.assertEqual(status, 400, body)
            self.assertIn(why, data["error"])
        self.assertEqual(self.store.jobs(), [])


class StockScheduleTests(drawer.CommandCase):
    """No roles: no Link to or Remove from hub, no read-back, plays go out at once, as they always have."""

    nodes = staticmethod(drawer.stock)
    body = {"node": "1998", "target": "2000", "at": "20:00", "days": [1]}

    async def test_the_verbs_are_neither_offered_nor_accepted(self):
        _, info = await self.call("GET", "/api/schedule", "ada")
        self.assertEqual(info["actions"], [
            {"id": "connect", "label": "Connect"}, {"id": "monitor", "label": "Monitor"},
            {"id": "local_monitor", "label": "Local monitor"}, {"id": "disconnect", "label": "Disconnect"},
            {"id": "disconnect_all", "label": "Disconnect all"}, {"id": "play", "label": "Play sound"},
            {"id": "command", "label": "Command"}])
        for action in ("move", "remove"):
            status, data = await self.call("POST", "/api/schedule", "ada", {**self.body, "action": action})
            self.assertEqual((status, data["error"]), (400, "pick an action"))

    async def test_an_operator_keeps_the_whole_schedule(self):
        # The control bar's Schedule button is theirs too here, and they can't open Admin, where it is on a hub network.
        status, data = await self.call("POST", "/api/schedule", "op", {**self.body, "action": "connect"})
        self.assertEqual((status, data["job"]["owner"]), (200, "op"))
        path = f"/api/schedule/{data['job']['id']}"
        status, info = await self.call("GET", "/api/schedule", "op")
        self.assertEqual((status, [job["at"] for job in info["jobs"]], info["nodes"]), (200, ["20:00"], self.ours))
        self.assertNotIn("flags_upto", info)
        status, data = await self.call("PUT", path, "op", {**self.body, "action": "connect", "at": "21:00"})
        self.assertEqual((status, data["job"]["at"]), (200, "21:00"))
        for enabled in (False, True):
            status, data = await self.call("POST", path, "op", {"enabled": enabled})
            self.assertEqual((status, data["job"]["enabled"]), (200, enabled))
        status, data = await self.call("POST", f"{path}/run", "op", {})
        self.assertEqual((status, self.sent), (200, [("1998", "rpt cmd 1998 ilink 3 2000")]), data)
        status, _ = await self.call("DELETE", path, "op")
        self.assertEqual((status, self.store.jobs()), (200, []))

    async def test_a_link_action_is_sent_every_time_and_reports_the_reply(self):
        async def poll(_node):
            raise AssertionError("the links were read")

        self.engine._poll_node = poll
        for _ in range(2):
            result = await self.engine.run_scheduled(self.job("op", "connect", "1998"))
            self.assertEqual(result, "ran rpt cmd 1998 ilink 3 2000 (OK: demo accepted `rpt cmd 1998 ilink 3 2000`)")
        self.assertEqual(self.sent, [("1998", "rpt cmd 1998 ilink 3 2000")] * 2)

    async def test_a_play_goes_out_at_once_however_busy_the_node_is(self):
        self.engine.hub.snapshots["1998"] = {"rx_keyed": True}
        self.store.add(Job(node="1998", action="play", at="20:00", days=[1], owner="op", sound=SOUND))
        await self.engine.run_due(DUE)
        self.assertEqual([local for local, command in self.sent if command.startswith("rpt localplay 1998 ")], ["1998"])
        self.assertEqual(self.store.jobs()[0].last_result, f"played {SOUND}")


if __name__ == "__main__":
    unittest.main()
