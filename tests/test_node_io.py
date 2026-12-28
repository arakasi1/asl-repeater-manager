"""The engine's one way to its nodes (#326): Asterisk's manager, the demo, and the tests' scripted nodes."""

import asyncio
import unittest
from types import SimpleNamespace
from unittest import mock

from scripted_nodes import ScriptedNodes

from asl_rm.ami import AmiDown, AmiError, AmiNotSent
from asl_rm.config import NodeConfig, NodeInfo, Settings
from asl_rm.demo_network import LiveLinks
from asl_rm.monitor import Engine

HUB, EVENT_1, RIDGE = "1993", "1994", "1990"
OUTSIDE = "1981"
XSTAT = (f"Response: Success\r\nConn: {OUTSIDE} 192.0.2.1 0 OUT 00:01:00 ESTABLISHED\r\nLinkedNodes: T{OUTSIDE}\r\n"
         "Var: RPT_RXKEYED=1\r\nVar: RPT_TXKEYED=1\r\n")


class FakeAsterisk:
    """One host's manager. ``hangs_up`` is what a command starts with that it takes and never answers."""

    def __init__(self):
        self.logins, self.requests, self.hangs_up = 0, [], None
        self.busy = self.together = 0

    async def start(self):
        self.server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]

    def _reply(self, headers):
        match headers["ACTION"], headers.get("COMMAND"):
            case "Login", _:
                self.logins += 1
            case "RptStatus", "XStat":
                return XSTAT
            case "VoterStatus", _:
                return "Response: Success\r\nVoted: North\r\n"
            case "Command", _:
                if "uptime" in headers["Command"]:
                    return "Response: Success\r\nOutput: System uptime: 100\r\n"
                if headers["Command"].endswith("ilink 6"):
                    return "Response: Error\r\nMessage: not in disconnect targets\r\n"
        return "Response: Success\r\n"

    async def _serve(self, reader, writer):
        writer.write(b"Asterisk Call Manager/7.0.3\r\n")
        try:
            while raw := await reader.readuntil(b"\r\n\r\n"):
                headers = dict(line.split(": ", 1) for line in raw.decode().split("\r\n") if ": " in line)
                if headers["ACTION"] == "Logoff":
                    return
                self.requests.append(headers.get("Command") or headers.get("COMMAND") or headers["ACTION"])
                if self.hangs_up and headers.get("Command", "").startswith(self.hangs_up):
                    return
                self.busy += 1
                self.together = max(self.together, self.busy)
                await asyncio.sleep(0)
                self.busy -= 1
                writer.write(f"{self._reply(headers)}ActionID: {headers.get('ActionID')}\r\n\r\n".encode())
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()


class AsteriskTests(unittest.IsolatedAsyncioTestCase):
    """Two nodes on one host, asked through the engine."""

    async def asyncSetUp(self):
        self.asterisk = FakeAsterisk()
        await self.asterisk.start()
        self.addCleanup(self.asterisk.server.close)
        self.engine = Engine(Settings(nodes=[
            NodeConfig(node=number, host="127.0.0.1", port=self.asterisk.port, user="u", password="p", voters=voters)
            for number, voters in ((HUB, ["1974"]), (EVENT_1, []))
        ]), auth=None, directory=SimpleNamespace(rows={OUTSIDE: {"call": "N0CALL", "desc": "Far node", "location": ""}}))
        self.addAsyncCleanup(self.engine.close)

    async def test_a_node_is_read_with_its_links_and_the_names_of_their_far_ends(self):
        snapshot = await self.engine.node_io.read(HUB)
        self.assertEqual((snapshot["online"], snapshot["rx_keyed"], snapshot["uptime"]), (True, True, 100))
        self.assertEqual([(conn["node"], conn["direction"]) for conn in snapshot["conns"]], [(OUTSIDE, "OUT")])
        self.assertIn("Far node", snapshot["conns"][0]["desc"])

    async def test_a_voter_is_read_from_the_node_that_has_it(self):
        self.assertEqual((await self.engine.node_io.read_voter("1974"))["node"], "1974")
        self.assertNotIn("error", await self.engine.node_io.read_voter("1974"))
        self.assertEqual((await self.engine.node_io.read_voter("1959"))["error"], "voter is not configured")

    async def test_everything_for_one_host_takes_turns_on_one_connection(self):
        nodes = self.engine.node_io
        await asyncio.gather(nodes.read(HUB), nodes.read(EVENT_1), nodes.read_voter("1974"),
                             self.engine.run_command(f"rpt cmd {EVENT_1} ilink 3 {HUB}", EVENT_1))
        self.assertEqual((self.asterisk.logins, self.asterisk.together), (1, 1))

    async def test_a_refused_command_gives_its_reason(self):
        self.assertEqual(await self.engine.run_command(f"rpt cmd {HUB} ilink 6", HUB), "Error: not in disconnect targets")

    async def test_no_answer_is_not_taken_for_never_sent(self):
        self.asterisk.hangs_up = "rpt cmd"
        with self.assertRaises(AmiError) as caught:
            await self.engine.run_command(f"rpt cmd {HUB} ilink 3 {EVENT_1}", HUB)
        self.assertNotIsInstance(caught.exception, AmiNotSent)
        self.assertEqual(self.asterisk.requests[-1], f"rpt cmd {HUB} ilink 3 {EVENT_1}")

    async def test_never_sent_when_it_cant_connect_and_the_host_is_then_left_alone(self):
        self.asterisk.server.close()
        with self.assertRaises(AmiNotSent) as caught:
            await self.engine.run_command(f"rpt cmd {HUB} ilink 3 {EVENT_1}", HUB)
        self.assertNotIsInstance(caught.exception, AmiDown)
        with mock.patch("asyncio.open_connection", side_effect=AssertionError("it connected again")):
            with self.assertRaises(AmiDown):
                await self.engine.run_command(f"rpt cmd {EVENT_1} ilink 3 {HUB}", EVENT_1)  # the same host
            snapshot = await self.engine.node_io.read(HUB)
        self.assertEqual((snapshot["online"], snapshot["error"]), (False, "Asterisk manager is not answering"))


def demo_engine():
    """The hub demo's nodes, with no links yet."""
    engine = Engine(Settings(demo=True, nodes=[
        NodeConfig(node=number, host="demo", port=0, user="demo", password="", network=NodeInfo(role=role))
        for number, role in ((HUB, "hub"), (EVENT_1, "hub"), (RIDGE, "repeater"))
    ]), auth=None, directory=SimpleNamespace(rows={}))
    engine.demo_links = LiveLinks(connect_seconds=0, links=())
    return engine


class ChoiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_demo_is_asked_when_the_engine_was_built_for_it_and_never_a_connection(self):
        engine = demo_engine()
        self.addAsyncCleanup(engine.close)
        engine.settings.demo = False  # nothing asks again
        with mock.patch("asyncio.open_connection", side_effect=AssertionError("it connected")):
            self.assertTrue((await engine.node_io.read(HUB))["online"])
            self.assertIn((await engine.node_io.read_voter(HUB))["voted"], ("North", "South"))
            self.assertTrue((await engine.run_command(f"rpt cmd {HUB} ilink 3 {OUTSIDE}", HUB)).startswith("OK"))
        self.assertIn(OUTSIDE, [conn["node"] for conn in (await engine.node_io.read(HUB))["conns"]])


class ScriptedTests(unittest.IsolatedAsyncioTestCase):
    """What a test can have a node do, seen through the engine, with the demo behind it."""

    async def asyncSetUp(self):
        self.engine = demo_engine()
        self.addAsyncCleanup(self.engine.close)
        self.nodes = self.engine.node_io = ScriptedNodes(self.engine.node_io)

    def dial(self, target=OUTSIDE, node=HUB):
        return self.engine.run_command(f"rpt cmd {node} ilink 3 {target}", node)

    async def linked(self, target=OUTSIDE, node=HUB):
        return target in [conn["node"] for conn in (await self.engine.verbs.read(node))["conns"]]

    async def test_it_answers_like_the_nodes_behind_it_until_told_otherwise(self):
        await self.dial()
        self.assertEqual((self.nodes.sent, await self.linked()), ([f"{HUB} ilink 3 {OUTSIDE}"], True))

    async def test_a_silent_node_is_offline_and_gets_no_command(self):
        self.nodes.silent = {HUB}
        self.assertFalse((await self.engine.verbs.read(HUB))["online"])
        with self.assertRaises(AmiNotSent):
            await self.dial()
        self.assertTrue((await self.engine.verbs.read(EVENT_1))["online"])
        self.nodes.silent = set()
        self.assertEqual((self.nodes.sent, await self.linked()), ([], False))

    async def test_a_refused_command_reached_the_node_and_changes_nothing(self):
        self.nodes.on_send = lambda command, local: "Error: try later" if local == HUB else None
        self.assertEqual(await self.dial(), "Error: try later")
        self.assertEqual((self.nodes.sent, await self.linked()), ([f"{HUB} ilink 3 {OUTSIDE}"], False))

    async def test_a_slow_node_answers_once_it_may_and_holds_up_no_other(self):
        self.nodes.slow[HUB] = asyncio.Event()
        dialing = asyncio.create_task(self.dial())
        await self.dial(node=EVENT_1)
        self.assertFalse(dialing.done())
        self.nodes.slow[HUB].set()
        await dialing
        self.assertTrue(await self.linked())

    async def test_it_stops_answering_after_some_commands(self):
        for carried_out in (False, True):
            with self.subTest(carried_out=carried_out):
                target = "1982" if carried_out else "1986"
                self.nodes.stop_after(1, carried_out=carried_out)
                await self.dial()
                with self.assertRaises(AmiError) as caught:
                    await self.dial(target)
                self.assertNotIsInstance(caught.exception, AmiNotSent)
                with self.assertRaises(AmiNotSent):
                    await self.dial(node=EVENT_1)
                self.assertFalse((await self.engine.verbs.read(EVENT_1))["online"])
                self.nodes.answer_again()
                self.assertEqual(await self.linked(target), carried_out)

    async def test_the_dashboard_can_be_stopped_at_a_command_and_the_nodes_go_on(self):
        self.nodes.stop_after(0, carried_out=True, error=asyncio.CancelledError)
        with self.assertRaises(asyncio.CancelledError):
            await self.dial()
        self.assertTrue(await self.linked())
        await self.dial("1982")

    async def test_a_read_can_show_something_else(self):
        self.nodes.on_read = lambda node, snapshot: {**snapshot, "conns": []}
        await self.dial()
        self.assertFalse(await self.linked())


if __name__ == "__main__":
    unittest.main()
