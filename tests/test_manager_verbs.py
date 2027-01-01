"""Manager verbs (fork feature): Link to, Add, Remove, Disconnect and Undo on a hub network."""

import asyncio
import tempfile
import time
import unittest
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase

from asl_rm import demo, demo_network
from asl_rm.actions import ActionLog
from asl_rm.ami import AmiError
from asl_rm.astdb import NodeDirectory
from asl_rm.auth import AuthStore
from asl_rm.config import NodeConfig, NodeInfo, Settings
from asl_rm.demo_network import LiveLinks
from asl_rm.monitor import Engine
from asl_rm.server import VERB_ROUTES, guard
from asl_rm.verbs import VerbError, read_permanence

HUB, EVENT_1, EVENT_2 = "1993", "1994", "1995"
RIDGE, MESA, CANYON, PARTNER = "1990", "1991", "1992", "1996"
PARTNER_HUB, PARTNER_STATION = "1997", "1985"
OUTSIDE, MONITOR, VISITOR, STATEWIDE = "1981", "1982", "1984", "1986"
T0 = 1_800_000_000.0


def conns(node, links, now=T0):
    return {conn["node"]: conn for conn in demo.snapshot(node, now, links=links)["conns"]}


class DemoLinkCommandTests(unittest.TestCase):
    """The hub demo's simulator applies the link commands its nodes accept."""

    def setUp(self):
        self.links = LiveLinks(connect_seconds=0)

    def send(self, command, local, now=T0):
        return demo.command_result(command, local, self.links, now=now)

    def test_a_hub_dials_a_repeater_and_both_sides_see_the_link(self):
        self.assertTrue(self.send(f"rpt cmd {EVENT_1} ilink 13 {CANYON}", EVENT_1).startswith("OK"))
        self.assertEqual(conns(EVENT_1, self.links)[CANYON]["direction"], "OUT")
        self.assertEqual(conns(CANYON, self.links)[EVENT_1]["state"], "ESTABLISHED")

    def test_a_drop_removes_the_link_whichever_side_dialed(self):
        self.send(f"rpt cmd {HUB} ilink 11 {CANYON}", HUB)
        self.assertNotIn(CANYON, conns(HUB, self.links))
        self.assertNotIn(HUB, conns(CANYON, self.links))

    def test_a_new_link_is_connecting_for_a_moment(self):
        links = LiveLinks(connect_seconds=1.0)
        demo.command_result(f"rpt cmd {EVENT_1} ilink 13 {CANYON}", EVENT_1, links, now=T0)
        self.assertEqual(conns(EVENT_1, links, T0 + 0.5)[CANYON]["state"], "CONNECTING")
        self.assertEqual(conns(EVENT_1, links, T0 + 1.5)[CANYON]["state"], "ESTABLISHED")

    def test_monitor_links_keep_their_mode(self):
        self.send(f"rpt cmd {EVENT_2} ilink 12 {OUTSIDE}", EVENT_2)
        self.assertEqual(conns(EVENT_2, self.links)[OUTSIDE]["mode"], "Monitor")

    def test_a_dropped_part_time_link_stays_dropped(self):
        self.send(f"rpt cmd {HUB} ilink 11 {PARTNER}", HUB)
        for offset in range(0, 180, 30):
            self.assertNotIn(PARTNER, conns(HUB, self.links, T0 - T0 % 180 + offset))

    def test_read_only_repeaters_refuse_and_change_nothing(self):
        result = self.send(f"rpt cmd {RIDGE} ilink 11 {HUB}", RIDGE)
        self.assertEqual(result, demo_network.REFUSED)
        self.assertIn(HUB, conns(RIDGE, self.links))

    def test_each_simulator_has_its_own_links(self):
        self.send(f"rpt cmd {HUB} ilink 11 {CANYON}", HUB)
        self.assertIn(CANYON, conns(HUB, LiveLinks()))
        self.assertIn(CANYON, [conn["node"] for conn in demo.snapshot(HUB, T0)["conns"]])


def node(number, role="", label="", control="hub", operator="", **extra):
    return NodeConfig(node=number, host="demo", port=0, user="demo", password="", label=label,
                      network=NodeInfo(role=role, control=control, operator=operator), **extra)


def network(control="hub"):
    """The hub demo's nodes, each with its own login, and the repeaters' control mode."""
    return [
        node(HUB, "hub", "Hub"),
        node(EVENT_1, "hub", "Event 1"),
        node(EVENT_2, "hub", "Event 2"),
        node(PARTNER_HUB, "hub", "Valley Hub", operator="VRA"),
        node(RIDGE, "repeater", "Ridge Hill", control),
        node(MESA, "repeater", "Mesa Peak", control),
        node(CANYON, "repeater", "Canyon Point", control),
        node(PARTNER, "repeater", "Valley", "hub"),
    ]


class ReadPermanenceTests(unittest.TestCase):
    """``rpt lstats`` as app_rpt prints it (rpt_cli.c), before and since it marks permanent links."""

    def test_the_layout_that_marks_permanent_links(self):
        self.assertEqual(read_permanence("""\
NODE      PEER                                   RECONNECTS  DIRECTION  CONNECT TIME        CONNECT STATE
----      ----                                   ----------  ---------  ------------        -------------
1993      192.0.2.10                             0           OUT        02:11:09:120        ESTABLISHED (permanent)
1981      2001:db8::30                           0           OUT        00:04:10:004        ESTABLISHED
1984      198.51.100.33                          0           IN         00:01:02:500        ESTABLISHED
1986      (none)                                 7           OUT        00:00:00:000        CONNECTING (permanent)
"""), {"1993": True, "1981": False, "1984": False, "1986": True})

    def test_a_reply_that_does_not_tell(self):
        released = """\
NODE      PEER                RECONNECTS  DIRECTION  CONNECT TIME        CONNECT STATE
----      ----                ----------  ---------  ------------        -------------
1993      192.0.2.10          0           OUT        02:11:09:120        ESTABLISHED
"""
        for reply in (released, demo_network.REFUSED, "OK", ""):
            self.assertEqual(read_permanence(reply), {}, reply)


class VerbCase(AioHTTPTestCase):
    """The verb routes around a demo engine whose simulator applies the link commands sent.

    ``sent`` records every link command as (node whose AMI got it, command), not the reads.
    """

    control = "hub"
    nodes = None

    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        data = Path(self.tmp.name)
        settings = Settings(demo=True, data_dir=data)
        settings.nodes = self.nodes or network(self.control)
        auth = AuthStore(data / "asl-rm.db")
        auth.create_user("ada", "long-password", "admin")
        auth.create_user("op", "long-password", "operator", [CANYON, EVENT_1])
        auth.create_user("vra", "long-password", "operator", [PARTNER_HUB])
        auth.create_user("vic", "long-password", "viewer")
        self.log = ActionLog(data / "actions.db")
        self.engine = Engine(settings, auth, NodeDirectory(data / "astdb.txt", data / "asdb.txt", "", 15), None, self.log)
        read_only = frozenset({PARTNER}) if self.control == "direct" else demo_network.READ_ONLY
        self.links = self.engine.demo_links = LiveLinks(connect_seconds=0.15, read_only=read_only)
        self.engine.verbs.confirm_poll = self.engine.verbs.left_seconds = 0.05
        self.sent = []
        self.on_send = self.on_lstats = None
        answer = self.engine.node_io.send

        async def recorded(command, local):
            if command.startswith("rpt lstats "):
                return await (self.on_lstats or answer)(command, local)
            self.sent.append((local, command))
            if self.on_send:
                reply = self.on_send(command, local)
                if reply is not None:
                    return reply
            return await answer(command, local)

        self.engine.node_io.send = recorded
        self.tokens = {name: auth.create_session(auth.get_user(name)) for name in ("ada", "op", "vra", "vic")}
        app = web.Application(middlewares=[guard])
        app["engine"] = self.engine
        for path, handler in VERB_ROUTES.items():
            app.router.add_post(path, handler)
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        await self.engine.close()
        self.engine.auth.close()
        self.tmp.cleanup()

    async def post(self, verb, user="ada", **body):
        """Ask for a verb. With ``confirm=True`` say yes to its question, as the page does: with the question itself."""
        if body.get("confirm") is True:
            status, data = await self.request(verb, user, {key: value for key, value in body.items() if key != "confirm"})
            if "confirm" not in data:
                return status, data
            body["confirm"] = data["confirm"]
        return await self.request(verb, user, body)

    async def request(self, verb, user, body):
        response = await self.client.post(f"/api/network/{verb}", json=body, headers={"Cookie": f"asl-rm={self.tokens[user]}"})
        return response.status, await response.json()

    async def until(self, check):
        """Wait on state, not the clock: the demo links come up after ``connect_seconds``."""
        for _ in range(500):
            if check():
                return
            await asyncio.sleep(0.01)
        self.fail("timed out waiting for the demo links")

    def only_the_dialer_shows_connecting(self):
        """As app_rpt has it: a link that is still connecting, or being redialed, shows at the end that dialed it only."""
        read = self.engine.node_io.read

        async def seen(node):
            snapshot = await read(node)
            return {**snapshot, "conns": [conn for conn in snapshot["conns"] if conn["direction"] == "OUT" or conn["state"] != "CONNECTING"]}

        self.engine.node_io.read = seen

    def linked(self, a):
        return {conn["node"]: conn["state"] for conn in demo.snapshot(a, links=self.links)["conns"]}

    def entries(self):
        return [(row["user"], row["action"], row["node"], row["target"], row["result"]) for row in reversed(self.log.recent())]


class HubControlTests(VerbCase):
    """control = hub: the hubs dial and drop the repeater."""

    async def test_move_connects_from_the_new_hub_waits_then_drops_from_the_old(self):
        seen_at_drop = {}

        def watch(command, local):
            if " ilink 11 " in command:
                seen_at_drop.update(self.linked(EVENT_1))

        self.on_send = watch
        status, data = await self.post("move", node=CANYON, target=EVENT_1, confirm=True)
        self.assertEqual((status, data["ok"]), (200, True), data)
        self.assertEqual(self.sent, [
            (EVENT_1, f"rpt cmd {EVENT_1} ilink 13 {CANYON}"),
            (HUB, f"rpt cmd {HUB} ilink 11 {CANYON}"),
        ])
        # The old link was dropped only once the new one was up.
        self.assertEqual(seen_at_drop.get(CANYON), "ESTABLISHED")
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})
        self.assertEqual(data["message"], "Linked Canyon Point to Event 1")
        self.assertEqual(self.entries(), [("ada", "link to", CANYON, EVENT_1, "done")])

    async def test_a_repeater_in_a_hub_asks_before_it_leaves_it_whichever_button(self):
        for verb, body in (("move", {"node": CANYON, "target": EVENT_1}), ("add", {"node": EVENT_1, "target": CANYON})):
            with self.subTest(verb):
                status, data = await self.post(verb, **body)
                self.assertEqual((status, data), (200, {"ok": False, "confirm": "Canyon Point is linked to Hub. Link it to Event 1 instead?"}))
        self.assertEqual((self.sent, self.entries()), ([], []))
        self.assertEqual(set(self.linked(CANYON)), {HUB})

    async def test_a_repeater_with_nothing_to_replace_is_linked_only_after_asking(self):
        for verb, body, said in (("move", {"node": CANYON, "target": EVENT_1}, "Linked Canyon Point to Event 1"),
                                 ("add", {"node": EVENT_1, "target": CANYON}, "Added Canyon Point to Event 1")):
            with self.subTest(verb):
                # A link an outside node dialed into it stays, so the question doesn't name it.
                self.links.links = [demo_network.Link(VISITOR, CANYON)]
                self.sent.clear()
                logged = len(self.entries())
                status, data = await self.post(verb, **body)
                self.assertEqual((status, data), (200, {"ok": False, "confirm": "Link Canyon Point to Event 1?"}))
                self.assertEqual((self.sent, len(self.entries()), set(self.linked(CANYON))), ([], logged, {VISITOR}))
                status, data = await self.post(verb, **body, confirm="Link Canyon Point to Event 1?")
                self.assertEqual((status, data["ok"], data["message"]), (200, True, said), data)
                self.assertEqual(set(self.linked(CANYON)), {VISITOR, EVENT_1})

    async def test_undo_names_what_it_undid_and_does_not_ask_about_the_link_it_drops(self):
        await self.post("move", node=CANYON, target=EVENT_1, confirm=True)
        _, data = await self.post("undo")
        self.assertEqual((data["ok"], data["message"]), (True, "Undid: linked Canyon Point to Event 1"))

    async def test_action_log_rows_from_before_the_rename_still_show(self):
        self.log.add("ada", "move", node=CANYON, target=EVENT_1)
        await self.post("move", node=CANYON, target=EVENT_1, confirm=True)
        self.assertEqual([row[1] for row in self.entries()], ["move", "link to"])
        self.assertEqual([row["action"] for row in self.log.recent(action="move")], ["move"])

    async def test_a_refused_connect_keeps_the_old_link_and_reports_failure(self):
        self.on_send = lambda command, local: "Error: no such node" if " ilink 13 " in command else None
        status, data = await self.post("move", node=CANYON, target=EVENT_1, confirm=True)
        self.assertEqual((status, data["ok"]), (200, False))
        self.assertIn("no such node", data["error"])
        self.assertEqual(self.sent, [(EVENT_1, f"rpt cmd {EVENT_1} ilink 13 {CANYON}")])
        self.assertEqual(set(self.linked(CANYON)), {HUB})
        self.assertEqual(self.entries(), [("ada", "link to", CANYON, EVENT_1, "failed")])

    async def test_a_link_that_never_comes_up_is_canceled_and_nothing_is_dropped(self):
        self.engine.verbs.confirm_seconds = 0.2
        # Asterisk accepts the connect, but the link never establishes.
        self.on_send = lambda command, local: "OK" if " ilink 13 " in command else None
        status, data = await self.post("move", node=CANYON, target=EVENT_1, confirm=True)
        self.assertEqual((status, data["ok"]), (200, False))
        self.assertEqual(self.sent, [
            (EVENT_1, f"rpt cmd {EVENT_1} ilink 13 {CANYON}"),
            (EVENT_1, f"rpt cmd {EVENT_1} ilink 11 {CANYON}"),
        ])
        self.assertEqual(set(self.linked(CANYON)), {HUB})
        self.assertEqual(self.entries()[-1][-1], "failed")
        # A failed move leaves nothing to undo.
        status, _ = await self.post("undo")
        self.assertEqual(status, 400)

    async def test_undo_moves_it_back(self):
        await self.post("move", node=CANYON, target=EVENT_1, confirm=True)
        self.sent.clear()
        status, data = await self.post("undo")
        self.assertEqual((status, data["ok"]), (200, True), data)
        self.assertEqual(self.sent, [
            (HUB, f"rpt cmd {HUB} ilink 13 {CANYON}"),
            (EVENT_1, f"rpt cmd {EVENT_1} ilink 11 {CANYON}"),
        ])
        self.assertEqual(set(self.linked(CANYON)), {HUB})
        self.assertEqual(data["undo"], 0)
        self.assertEqual(self.entries()[-1], ("ada", "undo", CANYON, EVENT_1, "done"))
        # Used once.
        self.assertEqual((await self.post("undo"))[0], 400)

    async def test_undo_is_per_user_and_runs_out(self):
        await self.post("move", node=CANYON, target=EVENT_1, confirm=True)
        self.assertEqual((await self.post("undo", user="op"))[0], 400)
        clock = self.engine.verbs.clock
        self.engine.verbs.clock = lambda: clock() + 60
        self.sent.clear()
        status, data = await self.post("undo")
        self.assertEqual(status, 400)
        self.assertIn("nothing to undo", data["error"])
        self.assertEqual(self.sent, [])

    async def test_undo_is_refused_once_someone_else_has_moved_the_repeater(self):
        await self.post("move", node=CANYON, target=EVENT_1, confirm=True)
        # Someone else moves it on to Event 2 (another browser, or the node's own console).
        demo.command_result(f"rpt cmd {EVENT_2} ilink 13 {CANYON}", EVENT_2, self.links)
        demo.command_result(f"rpt cmd {EVENT_1} ilink 11 {CANYON}", EVENT_1, self.links)
        await self.until(lambda: self.linked(CANYON) == {EVENT_2: "ESTABLISHED"})
        self.sent.clear()
        status, data = await self.post("undo")
        self.assertEqual(status, 400)
        self.assertIn("Canyon Point has changed since", data["error"])
        self.assertEqual(self.sent, [])
        self.assertEqual(set(self.linked(CANYON)), {EVENT_2})
        self.assertEqual(self.entries()[-1][1::3], ("undo", "refused"))

    async def test_undo_that_would_leave_a_repeater_in_no_hub_asks_first(self):
        await self.post("disconnect", node=MESA, confirm=True)
        await self.post("move", node=MESA, target=EVENT_1, confirm=True)
        self.sent.clear()
        status, data = await self.post("undo")
        self.assertEqual((status, data["ok"]), (200, False))
        self.assertEqual(data["confirm"], "Undo leaves Mesa Peak in no hub. Undo anyway?")
        self.assertEqual(self.sent, [])
        # Asking used nothing up: the answer carries it out.
        status, data = await self.post("undo", confirm=True)
        self.assertEqual((status, data["ok"]), (200, True), data)
        self.assertEqual(self.sent, [(EVENT_1, f"rpt cmd {EVENT_1} ilink 11 {MESA}")])
        self.assertEqual(self.linked(MESA), {})

    async def test_undo_drops_only_what_is_still_there(self):
        await self.post("link", node=EVENT_2, target=OUTSIDE, confirm=True)
        demo.command_result(f"rpt cmd {EVENT_2} ilink 11 {OUTSIDE}", EVENT_2, self.links)
        self.sent.clear()
        status, data = await self.post("undo")
        self.assertEqual(status, 400)
        self.assertIn("nothing left to undo", data["error"])
        self.assertEqual(self.sent, [])

    async def test_a_viewer_is_refused(self):
        status, _ = await self.post("move", user="vic", node=CANYON, target=EVENT_1)
        self.assertEqual(status, 401)
        self.assertEqual(self.sent, [])
        self.assertEqual(self.entries(), [("vic", "link to", CANYON, EVENT_1, "refused")])

    async def test_an_operator_is_refused_outside_their_nodes(self):
        # op may control Canyon Point and Event 1, but not the Hub it would leave.
        status, _ = await self.post("move", user="op", node=CANYON, target=EVENT_1)
        self.assertEqual(status, 403)
        status, _ = await self.post("move", user="op", node=RIDGE, target=EVENT_1)
        self.assertEqual(status, 403)
        self.assertEqual(self.sent, [])
        self.assertEqual([row[-1] for row in self.entries()], ["refused", "refused"])

    async def test_an_operator_may_act_on_their_own_nodes(self):
        await self.post("move", node=CANYON, target=EVENT_1, confirm=True)
        status, data = await self.post("remove", user="op", node=EVENT_1, target=CANYON, confirm=True)
        self.assertEqual((status, data["ok"]), (200, True), data)

    async def test_hub_control_cannot_move_a_repeater_onto_an_outside_node(self):
        status, data = await self.post("move", node=CANYON, target=OUTSIDE, confirm=True)
        self.assertEqual(status, 400)
        self.assertIn("control = hub", data["error"])
        self.assertEqual(self.sent, [])
        self.assertEqual(self.entries(), [("ada", "link to", CANYON, OUTSIDE, "refused")])

    async def test_removing_a_repeater_from_its_only_hub_asks_first(self):
        status, data = await self.post("remove", node=HUB, target=CANYON)
        self.assertEqual((status, data["ok"]), (200, False))
        self.assertEqual(data["confirm"], "Remove Canyon Point from Hub?")
        self.assertEqual((self.sent, self.entries()), ([], []))
        status, data = await self.post("remove", node=HUB, target=CANYON, confirm=True)
        self.assertEqual((status, data["ok"], data["undo"]), (200, True, 10.0))
        self.assertEqual(self.sent, [(HUB, f"rpt cmd {HUB} ilink 11 {CANYON}")])
        self.assertEqual(self.entries(), [("ada", "remove from hub", HUB, CANYON, "done")])
        await self.post("undo")
        self.assertEqual(set(self.linked(CANYON)), {HUB})

    async def test_removing_an_outside_node_asks_first(self):
        await self.post("link", node=EVENT_2, target=OUTSIDE, confirm=True)
        status, data = await self.post("remove", node=EVENT_2, target=OUTSIDE)
        self.assertEqual((status, data["ok"], data["confirm"]), (200, False, f"Remove {OUTSIDE} from Event 2?"))
        self.assertIn(OUTSIDE, self.linked(EVENT_2))
        status, data = await self.post("remove", node=EVENT_2, target=OUTSIDE, confirm=True)
        self.assertEqual((status, data["ok"], data["undo"]), (200, True, 10.0))
        self.assertEqual(self.sent, [
            (EVENT_2, f"rpt cmd {EVENT_2} ilink 13 {OUTSIDE}"),
            (EVENT_2, f"rpt cmd {EVENT_2} ilink 11 {OUTSIDE}"),
        ])
        self.assertNotIn(OUTSIDE, self.linked(EVENT_2))

    async def test_add_takes_only_our_repeaters_and_hubs_and_points_to_link(self):
        for hub, target in ((EVENT_2, OUTSIDE), (PARTNER_HUB, OUTSIDE)):
            with self.subTest((hub, target)):
                status, data = await self.post("add", node=hub, target=target, confirm=True)
                self.assertEqual(status, 400)
                self.assertIn(f"{target} isn't one of our repeaters or hubs. Use Link to…", data["error"])
                self.assertEqual(self.entries()[-1], ("ada", "add to hub", hub, target, "refused"))
        self.assertEqual(self.sent, [])

    async def test_undo_restores_a_monitor_link_as_monitor(self):
        await self.post("remove", node=HUB, target=MONITOR, confirm=True)
        # Undo of a Remove runs at once, though it makes a link: pressing Undo is the answer.
        status, data = await self.post("undo")
        self.assertEqual((status, data["ok"]), (200, True), data)
        self.assertEqual(self.sent[-1], (HUB, f"rpt cmd {HUB} ilink 12 {MONITOR}"))

    async def test_adding_a_repeater_to_a_hub_moves_it(self):
        status, data = await self.post("add", node=EVENT_2, target=RIDGE, confirm=True)
        self.assertEqual((status, data["message"]), (200, "Added Ridge Hill to Event 2"))
        self.assertEqual(set(self.linked(RIDGE)), {EVENT_2})

    async def test_disconnect_asks_then_drops_it_from_every_hub(self):
        status, data = await self.post("disconnect", node=MESA)
        self.assertEqual(data["confirm"], "Disconnect Mesa Peak? It will be in no hub.")
        self.assertEqual(self.sent, [])
        status, data = await self.post("disconnect", node=MESA, confirm=True)
        self.assertEqual((status, data["ok"]), (200, True))
        self.assertEqual(self.sent, [(HUB, f"rpt cmd {HUB} ilink 11 {MESA}")])
        self.assertEqual(self.linked(MESA), {})
        self.assertEqual(self.entries(), [("ada", "disconnect repeater", MESA, "", "done")])
        await self.post("undo")
        self.assertEqual(set(self.linked(MESA)), {HUB})

    async def test_hub_control_leaves_a_repeaters_outside_links_alone(self):
        self.links.links = [link for link in self.links.links if link.window is None] + [demo_network.Link(CANYON, OUTSIDE)]
        await self.post("disconnect", node=CANYON, confirm=True)
        self.assertEqual(self.sent, [(HUB, f"rpt cmd {HUB} ilink 11 {CANYON}")])
        self.assertEqual(set(self.linked(CANYON)), {OUTSIDE})

    async def test_hub_control_moves_a_repeater_that_dialed_an_outside_node(self):
        # Only the hubs' logins can send, and they can't drop that link.
        self.links.links = [demo_network.Link(HUB, CANYON, permanent=False), demo_network.Link(CANYON, OUTSIDE)]
        # The question names only what is replaced.
        _, data = await self.post("move", node=CANYON, target=EVENT_1)
        self.assertEqual(data["confirm"], "Canyon Point is linked to Hub. Link it to Event 1 instead?")
        status, data = await self.post("move", node=CANYON, target=EVENT_1, confirm=True)
        self.assertEqual((status, data["ok"]), (200, True), data)
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1, OUTSIDE})
        self.sent.clear()
        await self.post("undo")
        # The hub dialed it, so the hub is asked whether it was permanent.
        self.assertEqual(self.sent[0], (HUB, f"rpt cmd {HUB} ilink 3 {CANYON}"))

    async def test_an_unreadable_repeater_is_moved_from_what_the_hubs_see(self):
        poll = self.engine._poll_node

        async def canyon_down(node_id):
            if node_id == CANYON:
                return {"node": CANYON, "online": False, "conns": [], "error": "Asterisk manager is not answering"}
            return await poll(node_id)

        self.engine._poll_node = canyon_down
        status, data = await self.post("move", node=CANYON, target=EVENT_1, confirm=True)
        self.assertEqual((status, data["ok"]), (200, True), data)
        self.assertEqual(self.sent, [
            (EVENT_1, f"rpt cmd {EVENT_1} ilink 13 {CANYON}"),
            (HUB, f"rpt cmd {HUB} ilink 11 {CANYON}"),
        ])

    async def test_a_second_change_waits_for_the_first(self):
        # Its link doesn't come up before the second was answered, however long that takes on a busy computer.
        answered = False
        read = self.engine.node_io.read

        async def still_connecting(node):
            snapshot = await read(node)
            return snapshot if answered else {**snapshot, "conns": [conn for conn in snapshot["conns"] if {node, conn["node"]} != {EVENT_1, CANYON}]}

        self.engine.node_io.read = still_connecting
        self.engine.verbs.confirm_seconds = 120
        first = asyncio.create_task(self.post("move", node=CANYON, target=EVENT_1, confirm=True))
        await self.until(lambda: self.sent)
        status, data = await self.post("move", node=CANYON, target=EVENT_2, confirm=True)
        answered = True
        self.assertEqual(status, 400)
        self.assertIn("still running", data["error"])
        self.assertTrue((await first)[1]["ok"])

    async def test_bad_targets_are_refused_before_anything_is_sent(self):
        for verb, body in (
            ("move", {"node": HUB, "target": EVENT_1}),  # not a repeater
            ("move", {"node": CANYON, "target": HUB}),  # already there
            ("move", {"node": CANYON, "target": "x;reboot"}),
            ("add", {"node": RIDGE, "target": OUTSIDE}),  # not a hub
            ("remove", {"node": HUB, "target": "N0APP"}),
            ("remove", {"node": EVENT_2, "target": OUTSIDE}),  # not connected
        ):
            status, _ = await self.post(verb, **body)
            self.assertEqual(status, 400, (verb, body))
        self.assertEqual(self.sent, [])


class DirectControlTests(VerbCase):
    """control = direct: the repeater's own login dials and drops."""

    control = "direct"

    async def test_move_is_sent_to_the_repeater(self):
        status, data = await self.post("move", node=CANYON, target=EVENT_1, confirm=True)
        self.assertEqual((status, data["ok"]), (200, True), data)
        self.assertEqual(self.sent, [
            (CANYON, f"rpt cmd {CANYON} ilink 13 {EVENT_1}"),
            (CANYON, f"rpt cmd {CANYON} ilink 11 {HUB}"),
        ])
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})

    async def test_move_onto_an_outside_node_asks_then_replaces_the_hub_link(self):
        status, data = await self.post("move", node=CANYON, target=OUTSIDE)
        self.assertEqual(data["confirm"], f"Canyon Point is linked to Hub. Link it to {OUTSIDE} instead? It will be in no hub.")
        status, data = await self.post("move", node=CANYON, target=OUTSIDE, confirm=True)
        self.assertTrue(data["ok"], data)
        self.assertEqual(set(self.linked(CANYON)), {OUTSIDE})
        await self.post("undo")
        self.assertEqual(set(self.linked(CANYON)), {HUB})

    async def test_removing_a_repeater_is_sent_to_the_repeater(self):
        await self.post("remove", node=HUB, target=RIDGE, confirm=True)
        self.assertEqual(self.sent, [(RIDGE, f"rpt cmd {RIDGE} ilink 11 {HUB}")])

    async def test_move_replaces_every_link_it_dialed_and_keeps_one_dialed_into_it(self):
        self.links.links += [demo_network.Link(CANYON, OUTSIDE), demo_network.Link(VISITOR, CANYON)]
        status, data = await self.post("move", node=CANYON, target=EVENT_1, confirm=True)
        self.assertEqual((status, data["ok"], data["message"]), (200, True, "Linked Canyon Point to Event 1"), data)
        # The new link comes up before either old one is dropped.
        self.assertEqual(self.sent, [
            (CANYON, f"rpt cmd {CANYON} ilink 13 {EVENT_1}"),
            (CANYON, f"rpt cmd {CANYON} ilink 11 {HUB}"),
            (CANYON, f"rpt cmd {CANYON} ilink 11 {OUTSIDE}"),
        ])
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1, VISITOR})

    async def test_the_question_names_every_link_it_replaces(self):
        for dialed, target, question in (
            ([HUB, OUTSIDE], EVENT_1, f"Canyon Point is linked to Hub and {OUTSIDE}. Link it to Event 1 instead?"),
            ([HUB, OUTSIDE, MONITOR], STATEWIDE,
             f"Canyon Point is linked to Hub, {OUTSIDE} and {MONITOR}. Link it to {STATEWIDE} instead? It will be in no hub."),
            ([OUTSIDE], EVENT_1, f"Canyon Point is linked to {OUTSIDE}. Link it to Event 1 instead?"),
            # It is in no hub already, so it isn't warned of that.
            ([OUTSIDE], STATEWIDE, f"Canyon Point is linked to {OUTSIDE}. Link it to {STATEWIDE} instead?"),
        ):
            with self.subTest(question):
                self.links.links = [demo_network.Link(VISITOR, CANYON), *(demo_network.Link(CANYON, other) for other in dialed)]
                _, data = await self.post("move", node=CANYON, target=target)
                self.assertEqual(data, {"ok": False, "confirm": question})
        self.assertEqual(self.sent, [])

    async def test_a_link_whose_direction_is_not_known_is_kept(self):
        self.links.links.append(demo_network.Link(CANYON, OUTSIDE))
        poll = self.engine._poll_node

        async def no_direction(node_id):
            snapshot = await poll(node_id)
            for conn in snapshot["conns"]:
                conn["direction"] = ""
            return snapshot

        self.engine._poll_node = no_direction
        status, data = await self.post("move", node=CANYON, target=EVENT_1, confirm=True)
        self.assertEqual((status, data["ok"]), (200, True), data)
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1, OUTSIDE})

    async def test_a_hub_link_the_hub_dialed_is_replaced_so_it_sits_in_one_hub(self):
        self.links.links = [demo_network.Link(HUB, CANYON)]
        status, data = await self.post("move", node=CANYON, target=EVENT_1, confirm=True)
        self.assertEqual((status, data["ok"]), (200, True), data)
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})

    async def test_undo_brings_back_every_dropped_link_as_it_was(self):
        self.links.links = [
            demo_network.Link(CANYON, HUB),
            demo_network.Link(CANYON, OUTSIDE, permanent=False),
            demo_network.Link(CANYON, MONITOR, mode="Monitor", permanent=False),
            demo_network.Link(CANYON, STATEWIDE, mode="Monitor"),
            demo_network.Link(VISITOR, CANYON),
        ]
        await self.post("move", node=CANYON, target=EVENT_1, confirm=True)
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1, VISITOR})
        self.sent.clear()
        status, data = await self.post("undo")
        self.assertEqual((status, data["ok"]), (200, True), data)
        self.assertEqual(self.sent, [
            (CANYON, f"rpt cmd {CANYON} ilink 13 {HUB}"),
            (CANYON, f"rpt cmd {CANYON} ilink 3 {OUTSIDE}"),
            (CANYON, f"rpt cmd {CANYON} ilink 2 {MONITOR}"),
            (CANYON, f"rpt cmd {CANYON} ilink 12 {STATEWIDE}"),
            (CANYON, f"rpt cmd {CANYON} ilink 11 {EVENT_1}"),
        ])
        self.assertEqual(set(self.linked(CANYON)), {HUB, OUTSIDE, MONITOR, STATEWIDE, VISITOR})

    async def test_a_node_that_does_not_say_what_is_permanent_gets_permanent_links_back(self):
        # app_rpt 3.10.9 and older list the links without the mark; a gate may refuse the question.
        async def released(_command, _local):
            return ("NODE      PEER                RECONNECTS  DIRECTION  CONNECT TIME        CONNECT STATE\n"
                    "----      ----                ----------  ---------  ------------        -------------\n"
                    f"{HUB}      192.0.2.10          0           OUT        02:00:00:000        ESTABLISHED")

        async def refused(_command, _local):
            return demo_network.REFUSED

        async def failing(_command, _local):
            raise AmiError("Asterisk did not answer")

        for answer in (released, refused, failing):
            with self.subTest(answer.__name__):
                self.links.links = [demo_network.Link(CANYON, HUB, permanent=False)]
                self.on_lstats = answer
                status, data = await self.post("move", node=CANYON, target=EVENT_1, confirm=True)
                self.assertEqual((status, data["ok"]), (200, True), data)
                self.sent.clear()
                await self.post("undo")
                self.assertEqual(self.sent[0], (CANYON, f"rpt cmd {CANYON} ilink 13 {HUB}"))

    async def test_a_link_still_connecting_is_replaced_and_undo_does_not_wait_for_it(self):
        # A node that is off the air: left alone, the link would land later and bridge the two.
        self.links.links = [demo_network.Link(CANYON, OUTSIDE, made=time.time(), connecting=3600)]
        _, data = await self.post("move", node=CANYON, target=EVENT_1)
        self.assertEqual(data["confirm"], f"Canyon Point is linked to {OUTSIDE}. Link it to Event 1 instead?")
        self.links.links.append(demo_network.Link(CANYON, HUB))
        await self.post("move", node=CANYON, target=EVENT_1, confirm=True)
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})
        self.engine.verbs.confirm_seconds = 0.5
        self.on_send = lambda command, local: "OK" if command.endswith(f" ilink 13 {OUTSIDE}") else None
        self.sent.clear()
        status, data = await self.post("undo")
        self.assertEqual((status, data["ok"]), (200, True), data)
        self.assertIn((CANYON, f"rpt cmd {CANYON} ilink 13 {OUTSIDE}"), self.sent)
        self.assertEqual(set(self.linked(CANYON)), {HUB})

    async def test_an_undo_that_cannot_bring_a_link_back_changes_nothing(self):
        self.links.links = [demo_network.Link(CANYON, HUB), demo_network.Link(CANYON, OUTSIDE)]
        await self.post("move", node=CANYON, target=EVENT_1, confirm=True)
        self.on_send = lambda command, local: "Error: no such node" if command.endswith(f" ilink 13 {OUTSIDE}") else None
        status, data = await self.post("undo")
        self.assertEqual((status, data["ok"]), (200, False))
        self.assertIn("no such node", data["error"])
        # The hub link it had already made again is taken back, so it isn't left in two hubs.
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})

    async def test_undo_is_refused_once_the_repeater_has_dialed_another_outside_node(self):
        await self.post("move", node=CANYON, target=OUTSIDE, confirm=True)
        demo.command_result(f"rpt cmd {CANYON} ilink 11 {OUTSIDE}", CANYON, self.links)
        demo.command_result(f"rpt cmd {CANYON} ilink 13 {STATEWIDE}", CANYON, self.links)
        self.sent.clear()
        status, data = await self.post("undo")
        self.assertEqual(status, 400)
        self.assertIn(f"Canyon Point has changed since (now in {STATEWIDE})", data["error"])
        self.assertEqual(self.sent, [])

    async def test_disconnect_drops_every_link(self):
        self.links.links.append(demo_network.Link(CANYON, OUTSIDE))
        await self.post("disconnect", node=CANYON, confirm=True)
        self.assertEqual(sorted(self.sent), sorted([
            (CANYON, f"rpt cmd {CANYON} ilink 11 {HUB}"),
            (CANYON, f"rpt cmd {CANYON} ilink 11 {OUTSIDE}"),
        ]))
        self.assertEqual(self.linked(CANYON), {})

    async def test_disconnect_with_no_hub_links_asks_first(self):
        await self.post("move", node=CANYON, target=OUTSIDE, confirm=True)
        self.sent.clear()
        status, data = await self.post("disconnect", node=CANYON)
        self.assertEqual((status, data["ok"], data["confirm"]), (200, False, "Disconnect Canyon Point from every link?"))
        self.assertEqual(self.sent, [])
        self.assertEqual(set(self.linked(CANYON)), {OUTSIDE})
        status, data = await self.post("disconnect", node=CANYON, confirm=True)
        self.assertEqual((status, data["ok"]), (200, True), data)
        self.assertEqual(self.sent, [(CANYON, f"rpt cmd {CANYON} ilink 11 {OUTSIDE}")])


class NotTakenBackTests(VerbCase):
    """A new link failed, and the command that takes it, or one made before it, back wasn't taken either (#354): the page
    says that it may still come up. Any node's: only a bridge is taken out by the dashboard (test_bridge_unfinished_move.py)."""

    control = "direct"
    MAY_COME_UP = "It may still come up, so check its links."

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.engine.verbs.confirm_seconds = 0.4

    def faults(self, dial=None, refused=None, drops=(), how="refused"):
        """A dial to ``dial`` is taken and never shows, one to ``refused`` isn't taken, and nor are the ``drops``, which are
        refused or get ``no answer``."""
        def answers(command, _local):
            code, remote = command.split()[-2:]
            if code == "11" and remote in drops:
                if how == "no answer":
                    raise AmiError("AMI connection dropped")
                return "Error: try later"
            if code != "11" and remote == refused:
                return "Error: no such node"
            return "OK" if code != "11" and remote == dial else None

        self.on_send = answers

    async def error(self, verb, **body):
        status, data = await self.post(verb, **body)
        self.assertEqual((status, data["ok"], data["undo"]), (200, False, 0), data)
        return data["error"]

    async def test_any_nodes_link_says_why_and_that_it_may_still_come_up(self):
        for how, why in (("refused", "try later"), ("no answer", "AMI connection dropped")):
            for verb, node, target, names in (("move", CANYON, EVENT_1, "Canyon Point to Event 1"),
                                              ("move", PARTNER_HUB, EVENT_1, "Valley Hub to Event 1"),
                                              ("link", EVENT_2, OUTSIDE, f"Event 2 to {OUTSIDE}")):
                with self.subTest(how, names=names):
                    self.faults(dial=target, drops=[target], how=how)
                    self.assertEqual(await self.error(verb, node=node, target=target, confirm=True),
                                     f"The link from {names} did not come up within 0 s. Canceling it failed: {why}. "
                                     f"Nothing was dropped. {self.MAY_COME_UP}")

    async def test_one_that_was_taken_back_says_what_it_did(self):
        self.faults(dial=EVENT_1)
        self.assertEqual(await self.error("move", node=CANYON, target=EVENT_1, confirm=True),
                         "The link from Canyon Point to Event 1 did not come up within 0 s. It was canceled and nothing was "
                         "dropped.")

    async def moved_from(self, *links):
        """Canyon Point had these links and was moved to Event 1, so its Undo makes them again, a hub's first."""
        self.links.links = list(links)
        status, data = await self.post("move", node=CANYON, target=EVENT_1, confirm=True)
        self.assertTrue(data["ok"], data)

    async def test_a_link_made_before_the_one_that_failed_is_named(self):
        for how, why in (("refused", "try later"), ("no answer", "AMI connection dropped")):
            hub_stays = f"Canceling the link from Canyon Point to Hub failed: {why}. It may still be up, so check its links."
            failed = f"The link from Canyon Point to {OUTSIDE} did not come up within 0 s."
            for fails, said in (
                ({"dial": OUTSIDE, "drops": [HUB]}, f"{failed} It was canceled and nothing was dropped. {hub_stays}"),
                ({"dial": OUTSIDE, "drops": [HUB, OUTSIDE]},
                 f"{failed} Canceling it failed: {why}. Nothing was dropped. {self.MAY_COME_UP} {hub_stays}"),
                ({"refused": OUTSIDE, "drops": [HUB]},
                 f"Canyon Point refused the link: no such node. Nothing was dropped. {hub_stays}"),
            ):
                with self.subTest(how, fails=fails):
                    self.on_send = None
                    await self.moved_from(demo_network.Link(CANYON, HUB), demo_network.Link(CANYON, OUTSIDE))
                    self.faults(**fails, how=how)
                    self.assertEqual(await self.error("undo"), said)

    async def test_nothing_is_said_of_drops_where_there_were_none_to_make(self):
        self.links.links = [demo_network.Link(CANYON, HUB), demo_network.Link(CANYON, OUTSIDE)]
        self.assertTrue((await self.post("disconnect", node=CANYON, confirm=True))[1]["ok"])
        self.faults(refused=HUB, drops=[OUTSIDE])
        self.assertEqual(await self.error("undo"), "Canyon Point refused the link: no such node. Canceling the link from Canyon "
                                                   f"Point to {OUTSIDE} failed: try later. It may still be up, so check its links.")

    async def test_a_link_made_before_it_that_was_still_connecting_may_still_come_up(self):
        await self.moved_from(*(demo_network.Link(CANYON, other, made=time.time(), connecting=3600)
                                for other in (OUTSIDE, STATEWIDE)))
        self.faults(dial=OUTSIDE, refused=STATEWIDE, drops=[OUTSIDE])
        said = await self.error("undo", confirm=True)
        self.assertEqual(said, "Canyon Point refused the link: no such node. Nothing was dropped. Canceling the link from Canyon "
                               f"Point to {OUTSIDE} failed: try later. {self.MAY_COME_UP}")

    # What Asterisk and the gate say, as long as it gets.
    NO_COMMAND = ("No such command 'rpt cmd 1992 ilink 11 1994' (type 'core show help rpt cmd' for other possible commands)")

    def logged(self):
        return self.log.recent(1)[0]["detail"]

    async def test_the_action_log_has_the_whole_reason_and_then_the_commands(self):
        for why in ("try later", "1981 is not in connect targets", self.NO_COMMAND):
            with self.subTest(why):
                self.on_send = lambda command, _local, why=why: "OK" if " ilink 13 " in command else f"Error: {why}"
                said = await self.error("move", node=CANYON, target=EVENT_1, confirm=True)
                self.assertIn(f"Canceling it failed: {why}. ", said)
                self.assertEqual(self.logged(), f"{said} · rpt cmd {CANYON} ilink 13 {EVENT_1} · rpt cmd {CANYON} ilink 11 {EVENT_1}")

    async def test_the_action_log_cuts_the_commands_of_a_failed_change_and_not_its_reason(self):
        far = [HUB, OUTSIDE, MONITOR, STATEWIDE]
        await self.moved_from(*(demo_network.Link(CANYON, other) for other in far))
        self.on_send = lambda command, _local: "OK" if command.endswith(f"ilink 13 {STATEWIDE}") else (
            f"Error: {self.NO_COMMAND}" if " ilink 11 " in command else None)
        said = await self.error("undo", confirm=True)
        self.assertEqual(said.count(self.NO_COMMAND), 4)
        detail = self.logged()
        self.assertTrue(detail.startswith(f"{said} · rpt cmd {CANYON} ilink 13 "), detail)
        self.assertEqual((len(detail), detail[-1]), (1000, "…"))

    async def test_the_action_log_has_the_commands_of_a_change_that_worked_first(self):
        await self.moved_from(demo_network.Link(CANYON, HUB))
        self.assertEqual(self.logged(), f"rpt cmd {CANYON} ilink 13 {EVENT_1} · rpt cmd {CANYON} ilink 11 {HUB}")


class InTwoHubsTests(VerbCase):
    """A repeater found in two hubs (a link from the Asterisk console): the verbs bring it back to one."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.links.links.append(demo_network.Link(EVENT_2, CANYON))

    async def test_move_leaves_both(self):
        status, data = await self.post("move", node=CANYON, target=EVENT_1, confirm=True)
        self.assertEqual((status, data["ok"]), (200, True), data)
        self.assertEqual(self.sent, [
            (EVENT_1, f"rpt cmd {EVENT_1} ilink 13 {CANYON}"),
            (HUB, f"rpt cmd {HUB} ilink 11 {CANYON}"),
            (EVENT_2, f"rpt cmd {EVENT_2} ilink 11 {CANYON}"),
        ])
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})
        await self.post("undo")
        self.assertEqual(set(self.linked(CANYON)), {HUB, EVENT_2})

    async def test_removing_it_from_one_asks_first_and_keeps_the_other(self):
        status, data = await self.post("remove", node=HUB, target=CANYON)
        self.assertEqual((status, data["ok"], data["confirm"]), (200, False, "Remove Canyon Point from Hub?"))
        self.assertEqual(self.sent, [])
        status, data = await self.post("remove", node=HUB, target=CANYON, confirm=True)
        self.assertEqual((status, data["ok"]), (200, True), data)
        self.assertEqual(set(self.linked(CANYON)), {EVENT_2})


class PartnerHubTests(VerbCase):
    """A partner hub (a hub with an operator tag) joins, leaves and visits like a repeater moves."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        # Out of the demo's join window, whatever the clock says; join() puts it in.
        self.links.links = [link for link in self.links.links if link.window is None]

    def join(self, hub=HUB):
        self.links.links.append(demo_network.Link(PARTNER_HUB, hub))

    def partner_hub_links(self):
        return set(self.linked(PARTNER_HUB))

    async def test_adding_the_partner_hub_to_a_club_hub_joins_it_from_its_own_login(self):
        status, data = await self.post("add", node=HUB, target=PARTNER_HUB, confirm=True)
        self.assertEqual((status, data["ok"], data["message"]), (200, True, "Added Valley Hub to Hub"), data)
        self.assertEqual(self.sent, [(PARTNER_HUB, f"rpt cmd {PARTNER_HUB} ilink 13 {HUB}")])
        self.assertEqual(self.linked(HUB)[PARTNER_HUB], "ESTABLISHED")
        self.assertEqual(self.partner_hub_links(), {PARTNER, PARTNER_STATION, HUB})
        # The node it dialed from comes first, as for a repeater added to a hub.
        self.assertEqual(self.entries(), [("ada", "add to hub", PARTNER_HUB, HUB, "done")])
        await self.post("undo")
        self.assertEqual(self.partner_hub_links(), {PARTNER, PARTNER_STATION})

    async def test_adding_a_club_hub_on_the_partner_hubs_card_joins_it_too(self):
        status, data = await self.post("add", node=PARTNER_HUB, target=HUB, confirm=True)
        self.assertEqual((status, data["message"]), (200, "Added Valley Hub to Hub"), data)
        self.assertEqual(self.sent, [(PARTNER_HUB, f"rpt cmd {PARTNER_HUB} ilink 13 {HUB}")])

    async def test_a_partner_hub_asks_before_it_leaves_a_hub_whichever_button(self):
        self.join()
        for verb, body, question in (
            ("link", {"node": PARTNER_HUB, "target": OUTSIDE}, f"Link it to {OUTSIDE} instead?"),
            ("move", {"node": PARTNER_HUB, "target": OUTSIDE}, f"Link it to {OUTSIDE} instead?"),
            ("link", {"node": PARTNER_HUB, "target": EVENT_1}, "Link it to Event 1 instead?"),
            ("add", {"node": EVENT_1, "target": PARTNER_HUB}, "Link it to Event 1 instead?"),
            ("add", {"node": PARTNER_HUB, "target": EVENT_1}, "Link it to Event 1 instead?"),
        ):
            with self.subTest((verb, body)):
                status, data = await self.post(verb, **body)
                # Its repeater stays in it, so there is no hub to warn about.
                self.assertEqual((status, data), (200, {"ok": False, "confirm": f"Valley Hub is linked to Hub. {question}"}))
        self.assertEqual(self.sent, [])

    async def test_removing_the_partner_hub_from_the_club_hub_asks_first(self):
        self.join()
        status, data = await self.post("remove", node=HUB, target=PARTNER_HUB)
        self.assertEqual((status, data["ok"], data["confirm"]), (200, False, "Remove Valley Hub from Hub?"))
        self.assertEqual(self.sent, [])
        status, data = await self.post("remove", node=HUB, target=PARTNER_HUB, confirm=True)
        self.assertEqual((status, data["ok"]), (200, True), data)
        self.assertEqual(self.sent, [(PARTNER_HUB, f"rpt cmd {PARTNER_HUB} ilink 11 {HUB}")])  # it dialed the join
        # Its repeater stays in it: dropping the join strands nothing.
        self.assertEqual(self.partner_hub_links(), {PARTNER, PARTNER_STATION})
        await self.post("undo")
        self.assertIn(HUB, self.partner_hub_links())

    async def test_moving_the_partner_hub_onto_an_outside_node_leaves_the_club_hub_only(self):
        self.join()
        status, data = await self.post("move", node=PARTNER_HUB, target=OUTSIDE, confirm=True)
        self.assertEqual((status, data["ok"], data["message"]), (200, True, f"Linked Valley Hub to {OUTSIDE}"), data)
        self.assertEqual(self.sent, [
            (PARTNER_HUB, f"rpt cmd {PARTNER_HUB} ilink 13 {OUTSIDE}"),
            (PARTNER_HUB, f"rpt cmd {PARTNER_HUB} ilink 11 {HUB}"),
        ])
        self.assertEqual(self.partner_hub_links(), {PARTNER, PARTNER_STATION, OUTSIDE})
        self.sent.clear()
        status, data = await self.post("undo")
        self.assertEqual((status, data["ok"]), (200, True), data)
        self.assertEqual(self.sent, [
            (PARTNER_HUB, f"rpt cmd {PARTNER_HUB} ilink 13 {HUB}"),
            (PARTNER_HUB, f"rpt cmd {PARTNER_HUB} ilink 11 {OUTSIDE}"),
        ])
        self.assertEqual(self.partner_hub_links(), {PARTNER, PARTNER_STATION, HUB})

    async def test_moving_it_between_club_hubs_replaces_the_join(self):
        self.join()
        status, data = await self.post("move", node=PARTNER_HUB, target=EVENT_1, confirm=True)
        self.assertEqual((status, data["message"]), (200, "Linked Valley Hub to Event 1"), data)
        self.assertEqual(self.partner_hub_links(), {PARTNER, PARTNER_STATION, EVENT_1})

    async def test_moving_it_back_to_the_club_hub_drops_the_outside_node_it_dialed(self):
        await self.post("move", node=PARTNER_HUB, target=OUTSIDE, confirm=True)
        status, data = await self.post("move", node=PARTNER_HUB, target=HUB, confirm=True)
        self.assertEqual((status, data["ok"], data["message"]), (200, True, "Linked Valley Hub to Hub"), data)
        self.assertEqual(self.partner_hub_links(), {PARTNER, PARTNER_STATION, HUB})

    async def test_a_join_the_club_hub_dialed_is_replaced_too(self):
        # As the club hub's own Link to does.
        self.links.links.append(demo_network.Link(HUB, PARTNER_HUB))
        status, data = await self.post("move", node=PARTNER_HUB, target=EVENT_1, confirm=True)
        self.assertEqual((status, data["ok"]), (200, True), data)
        self.assertEqual(self.partner_hub_links(), {PARTNER, PARTNER_STATION, EVENT_1})

    async def test_undo_is_refused_once_someone_else_has_moved_the_partner_hub(self):
        self.join()
        await self.post("move", node=PARTNER_HUB, target=OUTSIDE, confirm=True)
        demo.command_result(f"rpt cmd {PARTNER_HUB} ilink 13 {EVENT_2}", PARTNER_HUB, self.links)
        await self.until(lambda: self.linked(PARTNER_HUB).get(EVENT_2) == "ESTABLISHED")
        self.sent.clear()
        status, data = await self.post("undo")
        self.assertEqual(status, 400)
        self.assertIn("Valley Hub has changed since (now in Event 2)", data["error"])
        self.assertEqual(self.sent, [])

    async def test_bad_partner_hub_targets_are_refused(self):
        for target in (PARTNER_HUB, PARTNER, PARTNER_STATION):  # itself, a repeater, already linked
            status, _ = await self.post("move", node=PARTNER_HUB, target=target)
            self.assertEqual(status, 400, target)
        self.assertEqual(self.sent, [])

    async def test_a_viewer_is_refused(self):
        status, _ = await self.post("move", user="vic", node=PARTNER_HUB, target=OUTSIDE)
        self.assertEqual(status, 401)
        self.assertEqual(self.sent, [])

    async def test_an_operator_needs_every_node_the_change_touches(self):
        # op controls Canyon Point and Event 1, not the partner hub.
        status, _ = await self.post("add", user="op", node=EVENT_1, target=PARTNER_HUB)
        self.assertEqual(status, 403)
        # vra controls the partner hub only: not the club hub it would join or leave.
        status, _ = await self.post("add", user="vra", node=PARTNER_HUB, target=HUB)
        self.assertEqual(status, 403)
        self.join()
        status, _ = await self.post("move", user="vra", node=PARTNER_HUB, target=OUTSIDE)
        self.assertEqual(status, 403)
        status, _ = await self.post("remove", user="vra", node=HUB, target=PARTNER_HUB)
        self.assertEqual(status, 403)
        self.assertEqual(self.sent, [])

    async def test_an_operator_may_take_their_own_partner_hub_visiting(self):
        status, data = await self.post("move", user="vra", node=PARTNER_HUB, target=OUTSIDE, confirm=True)
        self.assertEqual((status, data["ok"]), (200, True), data)
        status, data = await self.post("undo", user="vra")
        self.assertEqual((status, data["ok"]), (200, True), data)
        self.assertEqual(self.partner_hub_links(), {PARTNER, PARTNER_STATION})


class LinkToTests(VerbCase):
    """Link to… on a hub card: the hub dials a node, replacing every link it had dialed out."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        # Event 1 has dialed the net 1983; the part-time links are out of the way, whatever the clock says.
        self.links.links = [link for link in self.links.links if link.window is None]

    def up(self, *links):
        self.links.links += [demo_network.Link(*ends) for ends in links]

    async def link(self, hub, target):
        """Link, with its question already answered Yes."""
        return await self.post("link", node=hub, target=target, confirm=True)

    async def test_link_asks_then_replaces_what_the_hub_dialed_and_keeps_what_dialed_in(self):
        self.up((VISITOR, EVENT_1), (CANYON, EVENT_1), (EVENT_2, EVENT_1))
        status, data = await self.post("link", node=EVENT_1, target=MONITOR)
        self.assertEqual((status, data["ok"], data["confirm"]),
                         (200, False, f"Event 1 is linked to 1983. Link it to {MONITOR} instead?"))
        self.assertEqual((self.sent, self.entries()), ([], []))
        status, data = await self.link(EVENT_1, MONITOR)
        self.assertEqual((status, data["ok"], data["message"], data["undo"]),
                         (200, True, f"Linked Event 1 to {MONITOR}", 10.0), data)
        # The new link comes up before the old one is dropped.
        self.assertEqual(self.sent, [
            (EVENT_1, f"rpt cmd {EVENT_1} ilink 13 {MONITOR}"),
            (EVENT_1, f"rpt cmd {EVENT_1} ilink 11 1983"),
        ])
        self.assertEqual(set(self.linked(EVENT_1)), {MONITOR, VISITOR, CANYON, EVENT_2})
        self.assertEqual(self.entries(), [("ada", "link to", EVENT_1, MONITOR, "done")])

    async def test_a_loop_between_the_hubs_is_refused_whichever_end_dialed(self):
        for joins, loop in (
            ([(HUB, EVENT_1), (HUB, EVENT_2)], "Event 1 – Event 2 – Hub – Event 1"),
            ([(HUB, EVENT_1), (EVENT_2, HUB)], "Event 1 – Event 2 – Hub – Event 1"),
            # Through the partner hub.
            ([(PARTNER_HUB, EVENT_1), (EVENT_2, PARTNER_HUB)], "Event 1 – Event 2 – Valley Hub – Event 1"),
            ([(PARTNER_HUB, EVENT_1), (HUB, PARTNER_HUB), (EVENT_2, HUB)], "Event 1 – Event 2 – Hub – Valley Hub – Event 1"),
        ):
            with self.subTest(joins):
                self.links.links = [demo_network.Link(*ends) for ends in joins]
                status, data = await self.link(EVENT_1, EVENT_2)
                self.assertEqual(status, 400, data)
                self.assertIn(f"would make a loop: {loop}", data["error"])
                self.assertEqual(self.entries()[-1], ("ada", "link to", EVENT_1, EVENT_2, "refused"))
        self.assertEqual(self.sent, [])

    async def test_a_hub_link_still_connecting_counts_for_the_loop(self):
        # Left alone it would land later.
        self.links.links = [demo_network.Link(HUB, EVENT_1),
                            demo_network.Link(HUB, EVENT_2, made=time.time(), connecting=3600)]
        status, data = await self.link(EVENT_1, EVENT_2)
        self.assertEqual(status, 400)
        self.assertIn("would make a loop", data["error"])

    async def test_a_link_that_replaces_the_one_closing_the_loop_is_made(self):
        # Event 1 and Event 2 both dialed the Hub; Event 1 leaves it for Event 2, so nothing goes round.
        self.links.links = [demo_network.Link(EVENT_1, HUB), demo_network.Link(EVENT_2, HUB)]
        status, data = await self.post("link", node=EVENT_1, target=EVENT_2)
        self.assertEqual(data["confirm"], "Event 1 is linked to Hub. Link it to Event 2 instead?")
        status, data = await self.link(EVENT_1, EVENT_2)
        self.assertEqual((status, data["ok"], data["message"]), (200, True, "Linked Event 1 to Event 2"), data)
        # Confirm first, then drop (ADR 0002): for that moment all three links are up.
        self.assertEqual(self.sent, [
            (EVENT_1, f"rpt cmd {EVENT_1} ilink 13 {EVENT_2}"),
            (EVENT_1, f"rpt cmd {EVENT_1} ilink 11 {HUB}"),
        ])
        self.assertEqual(set(self.linked(EVENT_1)), {EVENT_2})

    async def test_a_hub_with_nothing_dialed_out_links_only_after_asking(self):
        status, data = await self.post("link", node=EVENT_2, target=OUTSIDE)
        self.assertEqual((status, data), (200, {"ok": False, "confirm": f"Link Event 2 to {OUTSIDE}?"}))
        self.assertEqual((self.sent, self.entries()), ([], []))
        status, data = await self.post("link", node=EVENT_2, target=OUTSIDE, confirm=data["confirm"])
        self.assertEqual((status, data["ok"], data["message"]), (200, True, f"Linked Event 2 to {OUTSIDE}"), data)
        self.assertEqual(self.sent, [(EVENT_2, f"rpt cmd {EVENT_2} ilink 13 {OUTSIDE}")])

    async def test_a_second_link_an_admin_made_is_replaced_too(self):
        self.up((EVENT_1, STATEWIDE))
        status, data = await self.post("link", node=EVENT_1, target=MONITOR)
        self.assertEqual(data["confirm"], f"Event 1 is linked to 1983 and {STATEWIDE}. Link it to {MONITOR} instead?")
        await self.link(EVENT_1, MONITOR)
        self.assertEqual(set(self.linked(EVENT_1)), {MONITOR})

    async def test_a_repeater_the_hub_dialed_stays(self):
        # control = hub: the hub dials its repeaters, which are in it rather than linked out to.
        self.links.links = [demo_network.Link(EVENT_1, CANYON)]
        status, data = await self.link(EVENT_1, MONITOR)
        self.assertEqual((status, data["ok"]), (200, True), data)
        self.assertEqual(set(self.linked(EVENT_1)), {CANYON, MONITOR})

    async def test_a_refused_link_keeps_the_old_one(self):
        self.on_send = lambda command, local: "Error: no such node" if " ilink 13 " in command else None
        status, data = await self.link(EVENT_1, MONITOR)
        self.assertEqual((status, data["ok"]), (200, False))
        self.assertIn("no such node", data["error"])
        self.assertEqual(set(self.linked(EVENT_1)), {"1983"})
        self.assertEqual(self.entries(), [("ada", "link to", EVENT_1, MONITOR, "failed")])

    async def test_bad_link_targets_are_refused_before_anything_is_sent(self):
        self.up((EVENT_2, EVENT_1))
        for hub, target, reason in (
            (CANYON, OUTSIDE, "not one of the hubs"),
            (EVENT_1, EVENT_1, "can't be linked to itself"),
            (EVENT_1, "1983", "already linked to 1983"),
            (EVENT_1, EVENT_2, "already linked to Event 2"),  # Event 2 dialed it
            (EVENT_1, MESA, "Use Add to bring it into Event 1"),
            (EVENT_1, "x;reboot", "must be a node number"),
        ):
            with self.subTest((hub, target)):
                status, data = await self.link(hub, target)
                self.assertEqual(status, 400)
                self.assertIn(reason, data["error"])
        self.assertEqual(self.sent, [])

    async def test_a_hub_that_cannot_be_read_is_not_linked(self):
        # What it dialed isn't known, so it would end up with two links.
        poll = self.engine._poll_node

        async def event_1_down(node_id):
            if node_id == EVENT_1:
                return {"node": EVENT_1, "online": False, "conns": [], "error": "Asterisk manager is not answering"}
            return await poll(node_id)

        self.engine._poll_node = event_1_down
        status, data = await self.link(EVENT_1, MONITOR)
        self.assertEqual(status, 400)
        self.assertIn("Event 1 isn't answering", data["error"])
        self.assertEqual(self.sent, [])

    async def test_a_hub_links_to_a_partner_hub_that_sits_in_no_hub(self):
        status, data = await self.link(EVENT_2, PARTNER_HUB)
        self.assertEqual((status, data["ok"], data["message"]), (200, True, "Linked Event 2 to Valley Hub"), data)
        self.assertEqual(self.sent, [(EVENT_2, f"rpt cmd {EVENT_2} ilink 13 {PARTNER_HUB}")])

    async def test_a_partner_hub_in_another_hub_is_moved_not_linked_to(self):
        self.up((PARTNER_HUB, HUB))
        status, data = await self.link(EVENT_2, PARTNER_HUB)
        self.assertEqual(status, 400)
        self.assertIn("Valley Hub is in Hub, and it sits in one hub at a time. Use Add to bring it into Event 2", data["error"])
        self.assertEqual(self.sent, [])

    async def test_a_partner_hub_still_connecting_to_another_hub_counts_as_in_it(self):
        self.links.links.append(demo_network.Link(PARTNER_HUB, HUB, made=time.time(), connecting=3600))
        status, data = await self.link(EVENT_2, PARTNER_HUB)
        self.assertEqual(status, 400, data)
        self.assertIn("Valley Hub is in Hub", data["error"])

    async def test_a_partner_hubs_own_link_is_its_move_after_asking(self):
        # It sits in one hub, so the join goes whichever end dialed it.
        self.up((HUB, PARTNER_HUB))
        status, data = await self.post("link", node=PARTNER_HUB, target=EVENT_2)
        self.assertEqual((status, data["confirm"]), (200, "Valley Hub is linked to Hub. Link it to Event 2 instead?"))
        status, data = await self.link(PARTNER_HUB, EVENT_2)
        self.assertEqual((status, data["ok"]), (200, True), data)
        self.assertEqual(set(self.linked(PARTNER_HUB)), {PARTNER, PARTNER_STATION, EVENT_2})
        await self.post("undo")
        self.assertEqual(set(self.linked(PARTNER_HUB)), {PARTNER, PARTNER_STATION, HUB})

    async def test_who_may_link(self):
        # op controls Event 1 and Canyon Point: an outside node is fine, another hub isn't theirs.
        status, data = await self.post("link", user="op", node=EVENT_1, target=MONITOR, confirm=True)
        self.assertEqual((status, data["ok"]), (200, True), data)
        self.assertEqual((await self.post("undo", user="op"))[0], 200)
        self.sent.clear()
        for user, hub, target, expected in (("op", EVENT_2, MONITOR, 403), ("op", EVENT_1, EVENT_2, 403), ("vic", EVENT_1, MONITOR, 401)):
            status, _ = await self.post("link", user=user, node=hub, target=target, confirm=True)
            self.assertEqual(status, expected, (user, hub, target))
            self.assertEqual(self.entries()[-1], (user, "link to", hub, target, "refused"))
        # Nor may op drop a link to a hub that isn't theirs.
        self.links.links = [demo_network.Link(EVENT_1, HUB)]
        self.assertEqual((await self.post("link", user="op", node=EVENT_1, target=MONITOR, confirm=True))[0], 403)
        self.assertEqual(self.sent, [])

    async def test_undo_brings_back_every_link_it_replaced_as_it_was(self):
        self.links.links = [demo_network.Link(EVENT_1, OUTSIDE, permanent=False), demo_network.Link(EVENT_1, MONITOR, mode="Monitor"),
                            demo_network.Link(VISITOR, EVENT_1)]
        await self.link(EVENT_1, STATEWIDE)
        self.assertEqual(set(self.linked(EVENT_1)), {STATEWIDE, VISITOR})
        self.sent.clear()
        # Someone else dialing in, or another hub joining, is no reason to refuse it.
        self.up((EVENT_2, EVENT_1), (PARTNER_STATION, EVENT_1))
        status, data = await self.post("undo")
        self.assertEqual((status, data["ok"]), (200, True), data)
        self.assertEqual(self.sent, [
            (EVENT_1, f"rpt cmd {EVENT_1} ilink 3 {OUTSIDE}"),
            (EVENT_1, f"rpt cmd {EVENT_1} ilink 12 {MONITOR}"),
            (EVENT_1, f"rpt cmd {EVENT_1} ilink 11 {STATEWIDE}"),
        ])
        self.assertEqual(set(self.linked(EVENT_1)), {OUTSIDE, MONITOR, VISITOR, EVENT_2, PARTNER_STATION})
        self.assertEqual(self.entries()[-1], ("ada", "undo", EVENT_1, STATEWIDE, "done"))

    async def test_undo_brings_back_a_link_to_another_hub(self):
        self.links.links = [demo_network.Link(EVENT_1, EVENT_2)]
        await self.link(EVENT_1, OUTSIDE)
        status, data = await self.post("undo")
        self.assertEqual((status, data["ok"]), (200, True), data)
        self.assertEqual(set(self.linked(EVENT_1)), {EVENT_2})

    async def test_undo_is_refused_once_the_hub_has_dialed_another_node(self):
        for elsewhere, name in ((STATEWIDE, STATEWIDE), (HUB, "Hub")):
            with self.subTest(elsewhere):
                self.links.links = [demo_network.Link(EVENT_1, OUTSIDE)]
                await self.link(EVENT_1, MONITOR)
                self.links.links = [demo_network.Link(EVENT_1, elsewhere), demo_network.Link(EVENT_2, EVENT_1)]
                self.sent.clear()
                status, data = await self.post("undo")
                self.assertEqual(status, 400)
                self.assertIn(f"Event 1 has changed since (now linked to {name}), so it was not undone", data["error"])
                self.assertEqual(self.sent, [])

    async def test_undo_that_would_close_a_loop_is_refused(self):
        self.links.links = [demo_network.Link(EVENT_1, EVENT_2)]
        await self.link(EVENT_1, OUTSIDE)
        self.up((HUB, EVENT_1), (HUB, EVENT_2))
        self.sent.clear()
        status, data = await self.post("undo")
        self.assertEqual(status, 400)
        self.assertIn("would make a loop: Event 1 – Event 2 – Hub – Event 1", data["error"])
        self.assertEqual(self.sent, [])

    async def test_undo_is_refused_once_the_partner_hub_it_left_is_in_another_hub(self):
        self.links.links = [demo_network.Link(EVENT_1, PARTNER_HUB)]
        await self.link(EVENT_1, OUTSIDE)
        self.up((PARTNER_HUB, HUB))
        self.sent.clear()
        status, data = await self.post("undo")
        self.assertEqual(status, 400)
        self.assertIn("Valley Hub has changed since (now in Hub)", data["error"])
        self.assertEqual(self.sent, [])


class UnlinkHubsTests(VerbCase):
    """Remove between two of our hubs (#359): they stay apart, whichever of them it is asked on."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.links.links = []

        def redialed(command, local):
            """The end that dialed a permanent link makes it again when the other one dropped it."""
            _rpt, _cmd, node, _ilink, code, other = command.split()
            if code == "11" and any((link.caller, link.callee, link.permanent) == (other, node, True) for link in self.links.links):
                return "OK"
            return None

        self.on_send = redialed

    async def test_a_permanent_link_stays_down_whichever_hub_it_is_asked_on(self):
        for dialer, other in ((EVENT_1, HUB), (PARTNER_HUB, HUB), (HUB, PARTNER_HUB)):
            for asked, target in ((dialer, other), (other, dialer)):
                with self.subTest(dialer=dialer, asked=asked):
                    self.links.links = [demo_network.Link(dialer, other)]
                    self.sent.clear()
                    status, data = await self.post("remove", node=asked, target=target)
                    names = [self.engine.verbs.name(node) for node in (target, asked)]
                    self.assertEqual((status, data), (200, {"ok": False, "confirm": f"Remove {names[0]} from {names[1]}?"}))
                    self.assertEqual(self.sent, [])
                    status, data = await self.post("remove", node=asked, target=target, confirm=True)
                    self.assertEqual((status, data["ok"], data["message"]), (200, True, f"Removed {names[0]} from {names[1]}"), data)
                    self.assertEqual(self.sent, [(dialer, f"rpt cmd {dialer} ilink 11 {other}")])
                    self.assertEqual((self.linked(dialer), self.linked(other)), ({}, {}))
                    self.assertEqual(self.entries()[-1], ("ada", "remove from hub", asked, target, "done"))

    async def test_undo_has_the_same_hub_dial_it_again_as_it_was(self):
        for permanent, code in ((True, "13"), (False, "3")):
            for asked, target in ((HUB, EVENT_1), (EVENT_1, HUB)):
                with self.subTest(permanent=permanent, asked=asked):
                    self.links.links = [demo_network.Link(EVENT_1, HUB, permanent=permanent)]
                    await self.post("remove", node=asked, target=target, confirm=True)
                    self.sent.clear()
                    status, data = await self.post("undo")
                    self.assertEqual((status, data["ok"]), (200, True), data)
                    self.assertEqual(self.sent, [(EVENT_1, f"rpt cmd {EVENT_1} ilink {code} {HUB}")])
                    self.assertEqual(self.linked(HUB), {EVENT_1: "ESTABLISHED"})

    async def test_a_link_that_is_still_connecting_can_be_stopped(self):
        for target in (HUB, STATEWIDE):
            with self.subTest(target):
                self.links.links = [demo_network.Link(EVENT_1, target, made=time.time(), connecting=3600.0)]
                self.assertEqual(self.linked(EVENT_1), {target: "CONNECTING"})
                status, data = await self.post("remove", node=EVENT_1, target=target, confirm=True)
                self.assertEqual((status, data["ok"]), (200, True), data)
                self.assertEqual(self.linked(EVENT_1), {})

    async def test_from_the_other_hub_too_which_does_not_show_it_yet(self):
        self.only_the_dialer_shows_connecting()
        for dialer, other in ((EVENT_1, HUB), (PARTNER_HUB, HUB), (HUB, PARTNER_HUB)):
            with self.subTest(dialer=dialer, other=other):
                self.links.links = [demo_network.Link(dialer, other, made=time.time(), connecting=3600.0)]
                self.sent.clear()
                names = [self.engine.verbs.name(node) for node in (dialer, other)]
                status, data = await self.post("remove", node=other, target=dialer)
                self.assertEqual((status, data), (200, {"ok": False, "confirm": f"Remove {names[0]} from {names[1]}?"}))
                status, data = await self.post("remove", node=other, target=dialer, confirm=data["confirm"])
                self.assertEqual((status, data["ok"]), (200, True), data)
                self.assertEqual((self.sent, self.linked(dialer)), ([(dialer, f"rpt cmd {dialer} ilink 11 {other}")], {}))
                self.sent.clear()
                status, data = await self.post("undo")
                self.assertEqual((status, data["ok"]), (200, True), data)
                self.assertEqual(self.sent, [(dialer, f"rpt cmd {dialer} ilink 13 {other}")])

    async def test_someone_who_may_control_only_one_of_the_hubs_is_refused_on_both(self):
        self.links.links = [demo_network.Link(EVENT_1, HUB), demo_network.Link(EVENT_1, STATEWIDE)]
        for user, body, refusal in (("op", {"node": EVENT_1, "target": HUB}, 403), ("op", {"node": HUB, "target": EVENT_1}, 403),
                                    ("vic", {"node": EVENT_1, "target": HUB}, 401)):
            with self.subTest((user, body)):
                self.assertEqual((await self.post("remove", user=user, **body))[0], refusal)
        self.assertEqual(self.sent, [])
        status, data = await self.post("remove", user="op", node=EVENT_1, target=STATEWIDE, confirm=True)
        self.assertEqual((status, data["ok"]), (200, True), data)


class AddAClubHubTests(VerbCase):
    """Add on a club hub's card with another of our club hubs: the one picked dials this one, by its own Link to's rules."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        # Event 1 has dialed the net 1983; the part-time links are out of the way, whatever the clock says.
        self.links.links = [link for link in self.links.links if link.window is None]

    async def test_the_hub_picked_dials_this_one_after_asking(self):
        status, data = await self.post("add", node=HUB, target=EVENT_1)
        self.assertEqual((status, data), (200, {"ok": False, "confirm": "Event 1 is linked to 1983. Link it to Hub instead?"}))
        self.assertEqual((self.sent, self.entries()), ([], []))
        status, data = await self.post("add", node=HUB, target=EVENT_1, confirm=data["confirm"])
        self.assertEqual((status, data["ok"], data["message"], data["undo"]), (200, True, "Added Event 1 to Hub", 10.0), data)
        self.assertEqual(self.sent, [
            (EVENT_1, f"rpt cmd {EVENT_1} ilink 13 {HUB}"),
            (EVENT_1, f"rpt cmd {EVENT_1} ilink 11 1983"),
        ])
        self.assertEqual(self.linked(EVENT_1), {HUB: "ESTABLISHED"})
        # The node it dialed from comes first, as for a repeater added to a hub.
        self.assertEqual(self.entries(), [("ada", "add to hub", EVENT_1, HUB, "done")])

    async def test_a_hub_with_nothing_dialed_out_is_added_only_after_asking(self):
        # What dialed into it stays, so the question doesn't name it.
        self.links.links = [demo_network.Link(VISITOR, EVENT_2), demo_network.Link(CANYON, EVENT_2)]
        status, data = await self.post("add", node=HUB, target=EVENT_2)
        self.assertEqual((status, data), (200, {"ok": False, "confirm": "Link Event 2 to Hub?"}))
        self.assertEqual((self.sent, self.entries()), ([], []))
        status, data = await self.post("add", node=HUB, target=EVENT_2, confirm=data["confirm"])
        self.assertEqual((status, data["ok"]), (200, True), data)
        self.assertEqual(self.sent, [(EVENT_2, f"rpt cmd {EVENT_2} ilink 13 {HUB}")])
        self.assertEqual(set(self.linked(EVENT_2)), {VISITOR, CANYON, HUB})

    async def test_what_the_hub_itself_dialed_stays(self):
        self.links.links = [demo_network.Link(HUB, OUTSIDE)]
        await self.post("add", node=HUB, target=EVENT_1, confirm=True)
        self.assertEqual(set(self.linked(HUB)), {OUTSIDE, EVENT_1})

    async def test_a_loop_is_refused_before_anything_is_sent(self):
        for joins, loop in (
            ([(HUB, EVENT_1), (HUB, EVENT_2)], "Event 1 – Event 2 – Hub – Event 1"),
            ([(HUB, EVENT_1), (EVENT_2, HUB)], "Event 1 – Event 2 – Hub – Event 1"),
            # Through the partner hub.
            ([(PARTNER_HUB, EVENT_1), (EVENT_2, PARTNER_HUB)], "Event 1 – Event 2 – Valley Hub – Event 1"),
        ):
            with self.subTest(joins):
                self.links.links = [demo_network.Link(*ends) for ends in joins]
                status, data = await self.post("add", node=EVENT_2, target=EVENT_1)
                self.assertEqual((status, data), (400, {"error": f"Linking Event 1 to Event 2 would make a loop: {loop}"}))
                self.assertEqual(self.entries()[-1], ("ada", "add to hub", EVENT_2, EVENT_1, "refused"))
        self.assertEqual(self.sent, [])

    async def test_a_hub_link_still_connecting_counts_for_the_loop(self):
        self.links.links = [demo_network.Link(HUB, EVENT_1),
                            demo_network.Link(HUB, EVENT_2, made=time.time(), connecting=3600)]
        status, data = await self.post("add", node=EVENT_2, target=EVENT_1)
        self.assertEqual(status, 400)
        self.assertIn("would make a loop: Event 1 – Event 2 – Hub – Event 1", data["error"])
        self.assertEqual(self.sent, [])

    async def test_one_that_replaces_the_link_closing_the_loop_is_made(self):
        self.links.links = [demo_network.Link(EVENT_1, HUB), demo_network.Link(EVENT_2, HUB)]
        status, data = await self.post("add", node=EVENT_2, target=EVENT_1)
        self.assertEqual(data["confirm"], "Event 1 is linked to Hub. Link it to Event 2 instead?")
        status, data = await self.post("add", node=EVENT_2, target=EVENT_1, confirm=data["confirm"])
        self.assertEqual((status, data["ok"]), (200, True), data)
        self.assertEqual(set(self.linked(EVENT_1)), {EVENT_2})

    async def test_hubs_already_linked_are_refused_whichever_dialed(self):
        for ends in ((EVENT_1, HUB), (HUB, EVENT_1)):
            with self.subTest(ends):
                self.links.links = [demo_network.Link(*ends)]
                status, data = await self.post("add", node=HUB, target=EVENT_1)
                self.assertEqual((status, data), (400, {"error": "Event 1 is already linked to Hub"}))
        self.assertEqual((await self.post("add", node=HUB, target=HUB))[0], 400)
        self.assertEqual(self.sent, [])

    async def test_a_hub_that_cannot_be_read_is_not_added(self):
        # What it dialed isn't known, so it would end up with two links.
        poll = self.engine._poll_node

        async def event_1_down(node_id):
            if node_id == EVENT_1:
                return {"node": EVENT_1, "online": False, "conns": [], "error": "Asterisk manager is not answering"}
            return await poll(node_id)

        self.engine._poll_node = event_1_down
        status, data = await self.post("add", node=HUB, target=EVENT_1)
        self.assertEqual(status, 400)
        self.assertIn("Event 1 isn't answering", data["error"])
        self.assertEqual(self.sent, [])

    async def test_a_refused_link_keeps_the_old_one(self):
        self.on_send = lambda command, local: "Error: no such node" if " ilink 13 " in command else None
        status, data = await self.post("add", node=HUB, target=EVENT_1, confirm=True)
        self.assertEqual((status, data["ok"], data["undo"]), (200, False, 0))
        self.assertIn("no such node", data["error"])
        self.assertEqual(set(self.linked(EVENT_1)), {"1983"})
        self.assertEqual(self.entries(), [("ada", "add to hub", EVENT_1, HUB, "failed")])

    async def test_undo_puts_back_what_the_added_hub_had_dialed(self):
        self.links.links = [demo_network.Link(EVENT_1, OUTSIDE, permanent=False), demo_network.Link(EVENT_1, MONITOR, mode="Monitor")]
        await self.post("add", node=HUB, target=EVENT_1, confirm=True)
        self.assertEqual(set(self.linked(EVENT_1)), {HUB})
        self.sent.clear()
        status, data = await self.post("undo")
        self.assertEqual((status, data["ok"], data["message"]), (200, True, "Undid: added Event 1 to Hub"), data)
        self.assertEqual(self.sent, [
            (EVENT_1, f"rpt cmd {EVENT_1} ilink 3 {OUTSIDE}"),
            (EVENT_1, f"rpt cmd {EVENT_1} ilink 12 {MONITOR}"),
            (EVENT_1, f"rpt cmd {EVENT_1} ilink 11 {HUB}"),
        ])
        self.assertEqual(set(self.linked(EVENT_1)), {OUTSIDE, MONITOR})
        self.assertEqual(self.entries()[-1], ("ada", "undo", EVENT_1, HUB, "done"))

    async def test_undo_is_refused_once_the_added_hub_has_dialed_another_node(self):
        await self.post("add", node=HUB, target=EVENT_1, confirm=True)
        self.links.links = [demo_network.Link(EVENT_1, STATEWIDE)]
        self.sent.clear()
        status, data = await self.post("undo")
        self.assertEqual(status, 400)
        self.assertIn(f"Event 1 has changed since (now linked to {STATEWIDE}), so it was not undone", data["error"])
        self.assertEqual(self.sent, [])

    async def test_undo_that_would_close_a_loop_is_refused(self):
        self.links.links = [demo_network.Link(EVENT_1, EVENT_2)]
        await self.post("add", node=HUB, target=EVENT_1, confirm=True)
        self.links.links = [demo_network.Link(EVENT_1, HUB), demo_network.Link(PARTNER_HUB, EVENT_1), demo_network.Link(PARTNER_HUB, EVENT_2)]
        self.sent.clear()
        status, data = await self.post("undo")
        self.assertEqual(status, 400)
        self.assertIn("would make a loop: Event 1 – Event 2 – Valley Hub – Event 1", data["error"])
        self.assertEqual(self.sent, [])

    def sign_in(self, name, *nodes):
        """An operator who may control only these nodes."""
        self.engine.auth.create_user(name, "long-password", "operator", list(nodes))
        self.tokens[name] = self.engine.auth.create_session(self.engine.auth.get_user(name))

    async def test_who_may_add_a_hub_is_who_may_link_it(self):
        self.sign_in("both", HUB, EVENT_1)
        for name, joins, hub, added, expected in (
            ("only the hub picked", [], HUB, EVENT_1, {"op": 403, "vic": 401}),
            ("only the hub it is added to", [], EVENT_1, EVENT_2, {"op": 403}),
            ("neither", [], HUB, EVENT_2, {"op": 403, "vra": 403}),
            ("both, but not the hub it would leave", [(EVENT_1, EVENT_2)], HUB, EVENT_1, {"both": 403}),
        ):
            self.links.links = [demo_network.Link(*ends) for ends in joins]
            for user, status in expected.items():
                with self.subTest(name, user=user):
                    self.assertEqual((await self.post("add", user=user, node=hub, target=added, confirm=True))[0], status)
                    self.assertEqual(self.entries()[-1], (user, "add to hub", hub, added, "refused"))
                    self.assertEqual((await self.post("link", user=user, node=added, target=hub, confirm=True))[0], status)
        self.assertEqual(self.sent, [])

    async def test_an_operator_of_both_hubs_may_add_one_and_undo_it(self):
        self.sign_in("both", HUB, EVENT_1)
        status, data = await self.post("add", user="both", node=HUB, target=EVENT_1, confirm=True)
        self.assertEqual((status, data["ok"]), (200, True), data)
        status, data = await self.post("undo", user="both")
        self.assertEqual((status, data["ok"]), (200, True), data)
        self.assertEqual(set(self.linked(EVENT_1)), {"1983"})

    async def test_undo_needs_both_hubs_too(self):
        self.sign_in("both", HUB, EVENT_1)
        for left in (HUB, EVENT_1):
            with self.subTest(left):
                self.engine.auth.update_user("both", "operator", [HUB, EVENT_1])
                self.links.links = [demo_network.Link(EVENT_1, OUTSIDE)]
                await self.post("add", user="both", node=HUB, target=EVENT_1, confirm=True)
                self.engine.auth.update_user("both", "operator", [left])
                self.sent.clear()
                self.assertEqual((await self.post("undo", user="both"))[0], 403)
                self.assertEqual(self.entries()[-1][1::3], ("undo", "refused"))
                self.assertEqual(self.sent, [])
                self.assertEqual(set(self.linked(EVENT_1)), {HUB})


class CallIntoTests(VerbCase):
    """Where the page has no Add, a hub's Link to brings in our nodes through Add, asking for the question that says which
    node calls which (#270)."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        # Out of the demo's part-time links, whatever the clock says.
        self.links.links = [link for link in self.links.links if link.window is None]

    async def test_a_repeater_in_no_hub_will_call_into_it(self):
        self.links.links = [link for link in self.links.links if link.caller != RIDGE]
        status, data = await self.post("add", node=EVENT_2, target=RIDGE, say_who_calls=True)
        self.assertEqual((status, data), (200, {"ok": False, "confirm": "Ridge Hill will call into Event 2. Go ahead?"}))
        self.assertEqual(self.sent, [])
        status, data = await self.post("add", node=EVENT_2, target=RIDGE, say_who_calls=True, confirm=data["confirm"])
        self.assertEqual((status, data["ok"]), (200, True), data)
        self.assertEqual(set(self.linked(RIDGE)), {EVENT_2})

    async def test_the_question_names_the_hub_it_leaves(self):
        status, data = await self.post("add", node=EVENT_2, target=RIDGE, say_who_calls=True)
        self.assertEqual(data["confirm"], "Ridge Hill is linked to Hub. It will call into Event 2 instead. Go ahead?")
        status, data = await self.post("add", node=EVENT_2, target=RIDGE, say_who_calls=True, confirm=data["confirm"])
        self.assertEqual((status, data["message"]), (200, "Added Ridge Hill to Event 2"), data)
        await self.post("undo")
        self.assertEqual(set(self.linked(RIDGE)), {HUB})

    async def test_a_club_hub_picked_calls_into_this_one(self):
        status, data = await self.post("add", node=HUB, target=EVENT_1, say_who_calls=True)
        self.assertEqual(data["confirm"], "Event 1 is linked to 1983. It will call into Hub instead. Go ahead?")
        await self.post("add", node=HUB, target=EVENT_1, say_who_calls=True, confirm=data["confirm"])
        self.assertEqual(self.sent[0], (EVENT_1, f"rpt cmd {EVENT_1} ilink 13 {HUB}"))

    async def test_the_partner_hub_calls_from_either_box(self):
        for hub, target in ((HUB, PARTNER_HUB), (PARTNER_HUB, HUB)):
            with self.subTest((hub, target)):
                status, data = await self.post("add", node=hub, target=target, say_who_calls=True)
                self.assertEqual(data["confirm"], "Valley Hub will call into Hub. Go ahead?")
        self.assertEqual(self.sent, [])

    async def test_without_asking_add_keeps_its_question_with_the_map_on_or_off(self):
        self.links.links = []
        for network_map in ("local", "no"):
            with self.subTest(network_map):
                self.engine.settings.network_map = network_map
                status, data = await self.post("add", node=HUB, target=EVENT_2)
                self.assertEqual((status, data), (200, {"ok": False, "confirm": "Link Event 2 to Hub?"}))
        self.assertEqual(self.sent, [])

    async def test_link_to_keeps_its_question(self):
        self.links.links = []
        status, data = await self.post("link", node=EVENT_2, target=OUTSIDE)
        self.assertEqual(data["confirm"], f"Link Event 2 to {OUTSIDE}?")
        status, data = await self.post("move", node=RIDGE, target=EVENT_2)
        self.assertEqual(data["confirm"], "Link Ridge Hill to Event 2?")


class MeanwhileTests(VerbCase):
    """Two people at once: what is sent is planned from the links as they are when it is sent."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.links.links = [link for link in self.links.links if link.window is None]

    def dialed(self, node):
        return {other for other, conn in conns(node, self.links, time.time()).items() if conn["direction"] == "OUT"}

    def first_plan_waits(self):
        """Have the next plan's reading of the links take until the returned event is set."""
        go, reads = asyncio.Event(), 0
        answer = demo.command_result

        async def slow(command, local):
            nonlocal reads
            reads += 1
            if reads == 1:
                await go.wait()
            return answer(command, local, self.links)

        self.on_lstats = slow
        return go

    async def test_a_change_planned_before_another_one_is_planned_again(self):
        await self.post("link", node=EVENT_2, target=OUTSIDE, confirm=True)
        question = f"Event 2 is linked to {OUTSIDE}. Link it to {MONITOR} instead?"
        go = self.first_plan_waits()
        second = asyncio.create_task(self.post("link", node=EVENT_2, target=MONITOR, confirm=question))
        await asyncio.sleep(0.05)
        self.assertTrue((await self.post("link", node=EVENT_2, target=STATEWIDE, confirm=True))[1]["ok"])
        go.set()
        # Its Yes was to replacing another link, so it is asked again, and the hub never has two.
        self.assertEqual((await second)[1], {"ok": False, "confirm": f"Event 2 is linked to {STATEWIDE}. Link it to {MONITOR} instead?"})
        self.assertEqual(self.dialed(EVENT_2), {STATEWIDE})

    async def test_a_repeater_linked_elsewhere_meanwhile_is_asked_about_again(self):
        question = "Canyon Point is linked to Hub. Link it to Event 2 instead?"
        go = self.first_plan_waits()
        second = asyncio.create_task(self.post("move", node=CANYON, target=EVENT_2, confirm=question))
        await asyncio.sleep(0.05)
        self.assertTrue((await self.post("move", node=CANYON, target=EVENT_1, confirm=True))[1]["ok"])
        go.set()
        question = "Canyon Point is linked to Event 1. Link it to Event 2 instead?"
        self.assertEqual((await second)[1], {"ok": False, "confirm": question})
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1})
        # The answer to that one drops where the repeater is now.
        self.assertTrue((await self.post("move", node=CANYON, target=EVENT_2, confirm=question))[1]["ok"])
        self.assertEqual(set(self.linked(CANYON)), {EVENT_2})

    async def test_a_yes_to_one_question_is_no_yes_to_another(self):
        _, asked = await self.post("link", node=EVENT_1, target=MONITOR)
        await self.post("link", node=EVENT_1, target=STATEWIDE, confirm=True)
        self.sent.clear()
        for answer, question in ((asked["confirm"], STATEWIDE), (True, STATEWIDE)):
            _, data = await self.request("link", "ada", {"node": EVENT_1, "target": MONITOR, "confirm": answer})
            self.assertEqual(data, {"ok": False, "confirm": f"Event 1 is linked to {question}. Link it to {MONITOR} instead?"})
        self.assertEqual((self.sent, self.dialed(EVENT_1)), ([], {STATEWIDE}))

    async def test_a_yes_to_a_link_that_replaced_nothing_is_no_yes_to_replacing_one(self):
        _, asked = await self.post("link", node=EVENT_2, target=MONITOR)
        self.assertEqual(asked["confirm"], f"Link Event 2 to {MONITOR}?")
        await self.post("link", node=EVENT_2, target=STATEWIDE, confirm=True)
        self.sent.clear()
        _, data = await self.post("link", node=EVENT_2, target=MONITOR, confirm=asked["confirm"])
        self.assertEqual(data, {"ok": False, "confirm": f"Event 2 is linked to {STATEWIDE}. Link it to {MONITOR} instead?"})
        self.assertEqual((self.sent, self.dialed(EVENT_2)), ([], {STATEWIDE}))

    async def test_a_yes_to_replacing_a_link_that_is_gone_is_asked_again(self):
        _, asked = await self.post("move", node=CANYON, target=EVENT_1)
        demo.command_result(f"rpt cmd {HUB} ilink 11 {CANYON}", HUB, self.links)
        _, data = await self.post("move", node=CANYON, target=EVENT_1, confirm=asked["confirm"])
        self.assertEqual(data, {"ok": False, "confirm": "Link Canyon Point to Event 1?"})
        self.assertEqual((self.sent, self.linked(CANYON)), ([], {}))

    async def test_an_undo_undoes_only_the_change_it_was_asked_for(self):
        await self.post("link", node=EVENT_2, target=OUTSIDE, confirm=True)
        verbs = self.engine.verbs
        last = verbs.last_change("ada")
        await verbs.carry_out(lambda: verbs.move(CANYON, EVENT_1), "ada")  # from another page of theirs
        with self.assertRaisesRegex(VerbError, "nothing to undo"):
            await verbs.undo("ada", last)


    async def test_an_undo_pressed_in_time_is_made_however_long_it_takes_to_plan(self):
        await self.post("link", node=EVENT_2, target=OUTSIDE, confirm=True)
        verbs, now, read = self.engine.verbs, time.monotonic, self.engine.verbs.read
        passed = 0.0
        verbs.clock = lambda: now() + passed
        passed = 10.0

        async def slow(node):
            nonlocal passed
            passed += 4
            return await read(node)

        verbs.read, verbs.confirm_seconds = slow, 60
        self.assertEqual((await self.post("undo"))[1]["ok"], True)
        self.assertEqual(self.dialed(EVENT_2), set())

    async def test_one_slow_hub_is_waited_for_once(self):
        read, at_once, most = self.engine.verbs.read, 0, 0

        async def counted(node):
            nonlocal at_once, most
            at_once += 1
            most = max(most, at_once)
            await asyncio.sleep(0.01)
            at_once -= 1
            return await read(node)

        self.engine.verbs.read = counted
        await self.engine.verbs.move(CANYON, EVENT_1)
        self.assertEqual(most, 5)  # the repeater and every hub


class FourHubsTests(VerbCase):
    nodes = [node(number, "hub", label) for number, label in
             ((HUB, "Hub"), (EVENT_1, "Event 1"), (EVENT_2, "Event 2"), (PARTNER_HUB, "Event 3"))]

    async def test_two_links_at_once_that_close_a_loop_between_them_are_not_both_made(self):
        # No hub is in both of them, so neither would wait for the other.
        self.links.links = [demo_network.Link(EVENT_1, EVENT_2), demo_network.Link(PARTNER_HUB, HUB)]
        read = self.engine.verbs.read

        async def slow(number):
            found = await read(number)
            await asyncio.sleep(0.01)  # so both are planned before either is sent
            return found

        self.engine.verbs.read = slow
        answers = await asyncio.gather(self.post("link", node=HUB, target=EVENT_1, confirm="Link Hub to Event 1?"),
                                       self.post("link", node=EVENT_2, target=PARTNER_HUB, confirm="Link Event 2 to Event 3?"))
        self.assertEqual(sorted(status for status, _ in answers), [200, 400])
        self.assertEqual([data["error"] for status, data in answers if status == 400],
                         ["another link between two hubs is still being made"])
        self.assertEqual(len(self.links.links), 3)


class HalfDoneTests(VerbCase):
    """The new link came up, but not every old one could be dropped."""

    control = "direct"

    async def test_a_move_that_dropped_only_some_links_can_be_undone(self):
        demo.command_result(f"rpt cmd {CANYON} ilink 13 {OUTSIDE}", CANYON, self.links)
        await self.until(lambda: self.linked(CANYON).get(OUTSIDE) == "ESTABLISHED")
        self.on_send = lambda command, local: "Error: refused" if command.endswith(f"ilink 11 {OUTSIDE}") else None
        _, data = await self.post("move", node=CANYON, target=EVENT_1, confirm=True)
        self.assertEqual((data["ok"], data["undo"]), (False, 10.0), data)
        self.assertEqual(set(self.linked(CANYON)), {EVENT_1, OUTSIDE})
        _, data = await self.post("undo")
        self.assertTrue(data["ok"], data)
        self.assertEqual(set(self.linked(CANYON)), {HUB, OUTSIDE})

    async def test_undo_of_one_that_is_still_in_two_hubs(self):
        self.on_send = lambda command, local: "Error: refused" if command.endswith(f"ilink 11 {HUB}") else None
        _, data = await self.post("move", node=CANYON, target=EVENT_1, confirm=True)
        self.assertEqual((data["ok"], data["undo"]), (False, 10.0), data)
        _, data = await self.post("undo")
        self.assertTrue(data["ok"], data)
        self.assertEqual(set(self.linked(CANYON)), {HUB})

    async def test_a_disconnect_that_dropped_nothing_leaves_nothing_to_undo(self):
        self.on_send = lambda command, local: "Error: refused"
        _, data = await self.post("disconnect", node=CANYON, confirm=True)
        self.assertEqual((data["ok"], data["undo"]), (False, 0), data)
        self.assertEqual((await self.post("undo"))[0], 400)


class NoRolesTests(VerbCase):
    """A site with no roles has no verbs."""

    nodes = [node("1998"), node("1999")]

    async def test_every_verb_is_missing_and_sends_nothing(self):
        for verb in ("move", "link", "add", "remove", "disconnect", "undo"):
            status, _ = await self.post(verb, node="1998", target="2000", confirm=True)
            self.assertEqual(status, 404, verb)
        self.assertEqual(self.sent, [])

    async def test_add_asking_who_calls_is_missing_too(self):
        status, data = await self.post("add", node="1998", target="1999", say_who_calls=True, confirm=True)
        self.assertEqual((status, data), (404, {"error": "no hub network is configured"}))
        self.assertEqual(self.sent, [])


class OperatorTagWithoutRolesTests(NoRolesTests):
    """An operator tag on a node with no role does nothing: still no verbs."""

    nodes = [node("1998", operator="VRA"), node("1999")]


if __name__ == "__main__":
    unittest.main()
