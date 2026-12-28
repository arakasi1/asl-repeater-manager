"""Link commands by name, and what came of one (#330): taken, refused and why, never sent, or no answer."""

import unittest
from types import SimpleNamespace
from unittest import mock

from scripted_nodes import ScriptedNodes
from test_bridge_dial_first import HttpCase
from test_bridge_watch import BRIDGE
from test_node_io import HUB, OUTSIDE, demo_engine
from test_scheduled_links import STATEWIDE

from asl_rm.ami import AmiDown, AmiError, AmiNotSent
from asl_rm.command_result import Kind
from asl_rm.commands import CommandError, dialed, drop, drop_all, link
from asl_rm.config import CommandTemplate, NodeConfig, Settings
from asl_rm.monitor import Engine

TAKEN, REFUSED, NOT_SENT, NO_ANSWER = Kind.TAKEN, Kind.REFUSED, Kind.NOT_SENT, Kind.NO_ANSWER


class NamedCommandTests(unittest.TestCase):
    def test_a_link_is_made_in_its_mode_and_permanently_unless_it_was_known_not_to_be(self):
        for mode, permanent, code in (
            ("Transceive", True, 13), ("Transceive", None, 13), ("Transceive", False, 3), ("Monitor", True, 12),
            ("Monitor", False, 2), ("Local Monitor", None, 18), ("Local Monitor", False, 8), ("Connecting", False, 3),
        ):
            with self.subTest(mode=mode, permanent=permanent):
                self.assertEqual(link(HUB, OUTSIDE, mode, permanent), f"rpt cmd {HUB} ilink {code} {OUTSIDE}")

    def test_a_drop_takes_a_permanent_link_too_and_drop_all_names_no_node(self):
        self.assertEqual((drop(HUB, OUTSIDE), drop_all(HUB)), (f"rpt cmd {HUB} ilink 11 {OUTSIDE}", f"rpt cmd {HUB} ilink 6"))

    def test_one_that_names_no_node_cant_be_made(self):
        for make in (lambda: link(HUB, ""), lambda: drop(HUB, "N0APP"), lambda: drop_all("x"), lambda: link(HUB, f"{OUTSIDE}\nx")):
            with self.assertRaises(CommandError):
                make()

    def test_only_a_link_dials_and_a_raw_command_that_makes_one_is_known_by_its_text(self):
        for command in (link(HUB, OUTSIDE), link(HUB, OUTSIDE, "Monitor", False), f"rpt cmd {HUB} ilink 3 {OUTSIDE}",
                        f"rpt  cmd {HUB} ilink 18 {OUTSIDE}"):
            self.assertEqual(dialed(command), (HUB, OUTSIDE), command)
        for command in (drop(HUB, OUTSIDE), drop_all(HUB), f"rpt cmd {HUB} ilink 11 {OUTSIDE}", f"rpt fun {HUB} *3{OUTSIDE}",
                        f"rpt lstats {HUB}"):
            self.assertIsNone(dialed(command), command)


class ResultTests(unittest.IsolatedAsyncioTestCase):
    """Each way a command can go, seen through the engine."""

    async def asyncSetUp(self):
        self.engine = demo_engine()
        self.addAsyncCleanup(self.engine.close)
        self.nodes = self.engine.node_io = ScriptedNodes(self.engine.node_io)

    async def result(self, answer=None):
        def on_send(_command, _local):
            if isinstance(answer, Exception):
                raise answer
            return answer

        self.nodes.on_send = on_send
        return await self.engine.send_command(link(HUB, OUTSIDE), HUB)

    async def test_taken(self):
        result = await self.result()
        self.assertEqual((result.kind, result.taken, result.why, result.why_in_full), (TAKEN, True, "", ""))
        self.assertEqual(result.said, f"OK: demo accepted `rpt cmd {HUB} ilink 13 {OUTSIDE}`")
        self.assertEqual(result.text(), result.said)

    async def test_taken_and_its_output_is_more_than_one_line_or_none(self):
        result = await self.result("linked\nand announced")
        self.assertEqual((result.kind, result.said, result.text()), (TAKEN, "linked", "linked\nand announced"))
        self.assertEqual(((await self.result("")).kind, (await self.result("")).said), (TAKEN, "OK"))

    async def test_refused_and_why(self):
        result = await self.result("Error: no route\nask the site manager")
        self.assertEqual((result.kind, result.taken, result.why), (REFUSED, False, "no route"))
        self.assertEqual(result.why_in_full, "no route\nask the site manager")
        self.assertEqual((result.said, result.text()), ("Error: no route", "Error: no route\nask the site manager"))

    async def test_never_sent(self):
        for error in (AmiNotSent("AMI connect failed"), AmiDown("AMI is down")):
            result = await self.result(error)
            self.assertEqual((result.kind, result.taken, result.why, result.why_in_full), (NOT_SENT, False, str(error), str(error)))
            with self.assertRaises(type(error)) as caught:
                result.text()
            self.assertIs(caught.exception, error)

    async def test_no_answer(self):
        result = await self.result(AmiError("AMI connection dropped"))
        self.assertEqual((result.kind, result.taken, result.why), (NO_ANSWER, False, "AMI connection dropped"))
        with self.assertRaises(AmiError):
            result.text()
        self.assertEqual((await self.result(AmiError())).why, "Asterisk did not answer")

    async def test_anything_else_that_breaks_is_no_result(self):
        with self.assertRaises(OSError):
            await self.result(OSError("disk full"))

    async def test_a_raw_command_still_comes_as_text_and_raises(self):
        await self.result("Error: no route")
        self.assertEqual(await self.engine.run_command(f"rpt fun {HUB} *3", HUB), "Error: no route")
        self.nodes.silent = {HUB}
        with self.assertRaises(AmiNotSent):
            await self.engine.run_command(f"rpt fun {HUB} *3", HUB)


class AsteriskTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_refusal_asterisk_gives_no_reason_for_and_one_it_does(self):
        engine = Engine(Settings(nodes=[NodeConfig(node=HUB, host="127.0.0.1", port=5038, user="u", password="p")]), auth=None,
                        directory=SimpleNamespace(rows={}))
        self.addAsyncCleanup(engine.close)
        for raw, kind, why in (("Response: Error\r\n\r\n", REFUSED, "command was rejected"),
                               ("Response: Error\r\nMessage: Permission denied\r\n\r\n", REFUSED, "Permission denied"),
                               ("Response: Success\r\nMessage: Command output follows\r\nOutput: \r\n\r\n", TAKEN, "")):
            engine.pool.call = mock.AsyncMock(return_value=raw)
            result = await engine.send_command(drop_all(HUB), HUB)
            self.assertEqual((result.kind, result.why), (kind, why))


class RawLinkTests(HttpCase):
    """The site's own command that makes a link is told to the bridge watch like a named one."""

    async def test_the_bridge_leaves_before_it_and_is_back_at_once_when_it_wasnt_made(self):
        template = "rpt cmd @ ilink 3 %"
        self.engine.settings.commands = [CommandTemplate(template, "Connect")]

        def lost(*_args):
            raise AmiError("AMI connection dropped")

        for answer in (lambda *_args: "Error: no route", lost):
            self.on_send = lambda command, local, answer=answer: answer() if command.endswith(f"ilink 3 {STATEWIDE}") else None
            self.sent.clear()
            await self.call("/api/command", node=HUB, action="custom", template=template, target=STATEWIDE)
            self.assertEqual(self.sent, [f"{BRIDGE} ilink 11 {HUB}", f"{HUB} ilink 3 {STATEWIDE}", f"{BRIDGE} ilink 13 {HUB}"])
            await self.watch("19:01" if answer is lost else "19:00:40")


if __name__ == "__main__":
    unittest.main()
