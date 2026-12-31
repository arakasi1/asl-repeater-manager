"""Scheduled messages on one repeater (#372): on its own radio only, for whoever may control it. Over HTTP, with
``FakeGate`` in front of the repeaters that aren't on the dashboard's own Asterisk."""

import unittest
from datetime import datetime
from pathlib import Path

from test_message_schedule import MessageScheduleCase, message
from test_messages import HUB, NET, node
from test_repeater_announce import CANYON, MESA, RIDGE, RepeaterCase

from asl_rm import limited_view
from asl_rm.config import NodeConfig, NodeInfo
from asl_rm.wording import OnAir

PARTNER_HUB, BRIDGE = "1997", "1988"
DAY = "2026-12-16"  # a Wednesday, as in MessageScheduleCase
JINGLE = "announcements/jingle"
ELSEWHERE = "Ridge Hill isn't on the dashboard's own Asterisk, so a scheduled sound can't play there"


class RepeaterMessageCase(MessageScheduleCase, RepeaterCase):
    """Mesa Peak runs on the dashboard's own Asterisk, and Ridge Hill is behind a gate. eve may control only Mesa Peak."""

    @staticmethod
    def nodes():
        return [*RepeaterCase.nodes(), *(
            NodeConfig(node=number, host="127.0.0.1", port=0, user="", password="", label=label,
                       network=NodeInfo(role=role, label=label, operator=operator))
            for number, label, role, operator in ((PARTNER_HUB, "Valley Hub", "hub", "VRA"), (BRIDGE, "DMR Bridge", "bridge", "")))]

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.auth.update_user("eve", "operator", [MESA])

    def body(self, **fields):
        return super().body(**{"node": MESA, **fields})

    async def coming(self, node=MESA, user="op"):
        return await super().coming(node, user)

    def stored(self, **fields):
        """One that an admin set in Admin's schedule."""
        return self.engine.schedule.add(message(**{"node": MESA, "days": [2], "owner": "ada", "scope": "local", **fields}))

    async def refused(self, **fields):
        """What adding and previewing one answer."""
        answers = [await self.ask("POST", f"/api/message-schedules{path}", body=self.body(**fields)) for path in ("", "/preview")]
        self.assertEqual([status for status, _ in answers], [400, 400], answers)
        self.assertEqual(len({reply["error"] for _, reply in answers}), 1)
        self.assertEqual(self.jobs(), [])
        return answers[0][1]["error"]

    async def recording(self):
        return (await self.upload("ada", title="Jingle"))[1]["saved"]


class PlayTests(RepeaterMessageCase):
    async def test_an_operator_schedules_one_and_it_plays_on_that_repeaters_own_radio_only(self):
        async def linked_outside(number):
            return {"node": number, "online": True, "conns": [{"node": "1986", "direction": "OUT", "state": "ESTABLISHED"}]}

        self.engine._poll_node = linked_outside  # who hears nothing of it, so it isn't skipped
        made = await self.schedule()
        self.assertEqual((made["node"], made["when"], made["owner"]), (MESA, "Wed at 19:00", "op"))
        await self.run_at(DAY, "19:00")
        self.assertEqual(self.sent, [f"rpt localplay {MESA} {self.library}/{NET}"])
        self.assertEqual([item["last_result"] for item in await self.coming()], [f"played {NET}"])

    async def test_it_waits_for_a_gap_or_plays_at_its_time_as_on_a_hub(self):
        self.keyed = True
        await self.schedule()
        await self.schedule(name=(await self.recording())["name"], mode="priority")
        await self.engine.run_due(datetime.fromisoformat(f"{DAY} 19:00"))
        await self.until(lambda: self.sent)
        self.assertEqual(self.sent, [f"rpt localplay {MESA} {self.library}/{JINGLE}"])
        self.keyed = False
        await self.until(lambda: len(self.sent) == 2)
        self.assertEqual(self.sent[1], f"rpt localplay {MESA} {self.library}/{NET}")
        await self.until(lambda: not self.engine.scheduled_actions.plays)

    async def test_on_a_hub_it_still_plays_to_the_links_whatever_the_request_says(self):
        for number, scope in ((HUB, "local"), (MESA, "links")):
            await self.schedule(node=number, scope=scope)
        await self.run_at(DAY, "19:00")
        self.assertEqual(sorted(self.sent), [f"rpt localplay {MESA} {self.library}/{NET}", f"rpt playback {HUB} {self.library}/{NET}"])

    async def test_it_says_the_repeaters_own_club_name_and_callsign(self):
        name = (await self.save(title="ID", text="This is the {club}, {callsign}.", node=HUB))["name"]
        made = await self.schedule(name=name)
        self.assertEqual(made["text"], "This is the Mesa Club, N0MSA.")
        await self.run_at(DAY, "19:00")
        self.assertEqual(len(self.sent), 1)
        self.assertTrue(Path(f"{self.sent[0].split()[-1]}.ul").read_text().endswith("This is the Mesa Club, N, 0, M, S, A."))


class RefusedTests(RepeaterMessageCase):
    async def test_a_repeater_behind_a_gate_is_refused_with_the_reason(self):
        self.assertEqual(await self.refused(node=RIDGE), ELSEWHERE)
        # One that an admin set before: it is listed, and can be stopped but not started.
        job = self.stored(node=RIDGE)
        self.assertEqual([item["id"] for item in await self.coming(RIDGE)], [job.id])
        for enabled, answer in ((False, 200), (True, 400)):
            status, reply = await self.ask("POST", f"/api/message-schedules/{job.id}", body={"enabled": enabled})
            self.assertEqual(status, answer, reply)
        self.assertEqual((reply["error"], self.jobs()[0].enabled), (ELSEWHERE, False))
        self.assertEqual((await self.ask("DELETE", f"/api/message-schedules/{job.id}"))[0], 200)
        self.assertEqual((self.jobs(), self.gate.asked), ([], []))

    async def test_a_bridge_is_refused(self):
        self.assertEqual(await self.refused(node=BRIDGE), "messages can only be scheduled on a hub or a repeater")
        job = self.stored(node=BRIDGE, scope="links")
        self.assertEqual(await self.coming(BRIDGE), [])
        self.assertEqual((await self.ask("DELETE", f"/api/message-schedules/{job.id}"))[0], 404)

    async def test_a_partner_hub_is_a_hub_like_any_other(self):
        made = await self.schedule(node=PARTNER_HUB)
        await self.run_at(DAY, "19:00")
        self.assertEqual(self.sent, [f"rpt playback {PARTNER_HUB} {self.library}/{NET}"])
        self.assertEqual([item["last_result"] for item in await self.coming(PARTNER_HUB)], [f"played {NET}"])
        self.assertEqual((await self.ask("DELETE", f"/api/message-schedules/{made['id']}"))[0], 200)
        self.assertEqual(await self.coming(PARTNER_HUB), [])


class NoCallsignTests(RepeaterMessageCase):
    on_air = {**RepeaterCase.on_air, MESA: OnAir("Mesa Club")}

    async def test_a_message_that_needs_a_setting_the_repeater_has_not_is_refused_by_name(self):
        name = (await self.save(title="ID", text="This is {callsign}.", node=HUB))["name"]
        self.assertIn("Mesa Peak has no callsign set", await self.refused(name=name))


class RightsTests(RepeaterMessageCase):
    async def every_way(self, user, job):
        """The status of all that can be done to what is scheduled on Mesa Peak."""
        return [(await self.ask(method, path, user, body))[0] for method, path, body in (
            ("GET", f"/api/message-schedules?node={MESA}", None),
            ("POST", "/api/message-schedules/preview", self.body()),
            ("POST", "/api/message-schedules", self.body()),
            ("POST", f"/api/message-schedules/{job.id}", {"enabled": False}),
            ("POST", f"/api/message-schedules/{job.id}", {"enabled": True}),
            ("DELETE", f"/api/message-schedules/{job.id}", None))]

    async def test_who_may_control_the_repeater_may_whoever_added_it_and_nobody_else(self):
        await self.schedule("ada")
        self.auth.update_user("eve", "operator", [HUB])
        for user, status in (("eve", 403), ("vi", 401), (None, 401)):
            self.assertEqual(await self.every_way(user, self.jobs()[0]), [status] * 6, user)
        self.assertEqual([job.enabled for job in self.jobs()], [True])
        self.auth.update_user("eve", "operator", [MESA])
        for user in ("eve", "op", "ada"):
            self.assertEqual(await self.every_way(user, self.jobs()[0]), [200] * 6, user)
        self.assertEqual({job.owner for job in self.jobs()}, {"ada"})

    async def test_it_stops_playing_when_its_owner_may_no_longer_control_the_repeater(self):
        await self.schedule("eve")
        self.auth.update_user("eve", "operator", [HUB])
        await self.run_at(DAY, "19:00")
        self.assertEqual((self.sent, (await self.coming())[0]["last_result"]), ([], f"skipped: eve may not control {MESA}"))

    async def test_an_admins_on_the_repeaters_own_radio_counts_and_one_to_its_links_does_not(self):
        kept = [self.stored(scope="links"), self.stored(sound="rebooted")]
        own = self.stored(at="20:00")
        self.assertEqual([(item["id"], item["owner"]) for item in await self.coming()], [(own.id, "ada")])
        for job in kept:
            for method, body in (("POST", {"enabled": False}), ("POST", {"enabled": True}), ("DELETE", None)):
                self.assertEqual((await self.ask(method, f"/api/message-schedules/{job.id}", body=body))[0], 404)
        self.assertEqual((await self.ask("DELETE", f"/api/message-schedules/{own.id}"))[0], 200)
        self.assertEqual([job.id for job in self.jobs()], [job.id for job in kept])

    async def test_the_flag_of_a_failed_one_goes_to_operators_who_may_control_the_repeater(self):
        async def fails(command, local):
            return "Error: no such node"

        self.engine.run_command = fails
        self.stored()
        self.stored(at="19:01", scope="links")
        for clock, kind, told in (("19:00", "message", {"ada", "op", "eve"}), ("19:01", "action", {"ada"})):
            await self.run_at(DAY, clock)
            flags = {user: limited_view.flags_for(self.engine, self.auth.get_user(user)).get(MESA) for user in ("ada", "op", "eve")}
            self.assertEqual({user for user, flag in flags.items() if flag and flag["kind"] == kind}, told, flags)
            upto = self.engine.schedule.flags.newest()
            await self.ask("POST", "/api/schedule/seen", "op", {"upto": upto, "node": MESA})
        self.assertEqual(limited_view.flags_for(self.engine, self.auth.get_user("op")), {})  # seen in Coming up


class DeletedTests(RepeaterMessageCase):
    async def test_deleting_the_message_names_what_plays_on_repeaters_and_removes_it(self):
        await self.schedule()
        await self.schedule(node=HUB)
        status, reply = await self.call("op", "delete", {"name": NET})
        self.assertEqual((status, reply["confirm"]), (409, (
            '"Net tonight" is scheduled:\n- Hub: Wed at 19:00\n- Mesa Peak: Wed at 19:00\nDelete it and remove what is listed here?')))
        self.assertEqual((await self.call("op", "delete", {"name": NET, "confirmed": reply["schedules"]}))[0], 200)
        self.assertEqual(self.jobs(), [])


class WhereTests(RepeaterMessageCase):
    """What the page is told of where a message can be scheduled."""

    async def test_it_gets_the_nodes_the_account_may_control_with_what_each_plays_to(self):
        for user, expected in (("eve", [(MESA, "local")]), ("op", [(HUB, "links"), (MESA, "local"), (RIDGE, "local"), (CANYON, "local"), (PARTNER_HUB, "links")])):
            _, info = await self.call(user)
            self.assertEqual([(place["node"], place["scope"]) for place in info["schedule_on"]], expected)


class NoRolesTests(RepeaterMessageCase):
    """A site with no ``role`` keys: nothing of this is there, and a sound on the node's own radio plays as it always did."""

    @staticmethod
    def nodes():
        return [node(HUB), node(MESA)]

    async def test_there_is_nothing_new(self):
        for method, path, body in (("GET", f"?node={MESA}", None), ("POST", "", self.body()), ("POST", "/preview", self.body())):
            self.assertEqual((await self.ask(method, f"/api/message-schedules{path}", "ada", body))[0], 404)
        self.assertNotIn("schedule_on", (await self.call("ada"))[1])
        job = self.stored(owner="op")
        await self.run_at(DAY, "19:00")
        self.assertEqual((self.sent, self.jobs()[0].last_result), ([f"rpt localplay {MESA} {self.library}/{NET}"], f"played {NET}"))
        for user in ("op", "eve"):
            _, info = await self.ask("GET", "/api/schedule", user)
            self.assertEqual([item["id"] for item in info["jobs"]], [job.id])


if __name__ == "__main__":
    unittest.main()
