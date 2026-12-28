"""Who can connect on several hubs at once (fork feature): /api/access/hubs, against hubs with an Asterisk each."""

import asyncio
import re
import unittest
from collections import defaultdict
from unittest import mock

import test_operator_allowlist as single
from test_advanced_drawer import CANYON, EVENT_1, HUB, node

from asl_rm import access_hubs_api, node_io
from asl_rm.config import NodeConfig, NodeInfo, Settings
from asl_rm.monitor import Engine
from asl_rm.server import create_app

EVENT_2 = "1995"
URL = "/api/access/hubs"


class FakeAsterisk:
    """A host's Asterisk manager: a database of allow and deny entries, and the ways it can fail."""

    def __init__(self):
        self.entries = defaultdict(dict)  # by list and node, since nodes on one host share an Asterisk
        self.commands = []
        self.refuse = ""  # a command starting so is answered with an error
        self.drop = ""  # ... is carried out, and the connection closed with no answer
        self.cut = ""  # ... is not carried out, and the connection closed with no answer
        self.lose = ""  # ... gets a yes, and nothing happens
        self.hang = ""  # ... gets no answer at all
        self.dies = ""  # ... takes Asterisk down: no answer, nor to anything after it
        self.dead = False
        self.paused = None  # an Event a read waits for

    async def start(self):
        self.server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]

    def _run(self, command):
        if match := re.fullmatch(r"database show (\w+)/(\d+)", command):
            rows = self.entries[match[1], match[2]].items()
            return [f"/{match[1]}/{match[2]}/{entry}    : {comment}" for entry, comment in rows] + [f"{len(rows)} results found."]
        if match := re.fullmatch(r'database put (\w+)/(\d+) (\S+) "(.*)"', command):
            self.entries[match[1], match[2]][match[3]] = match[4]
            return ["Updated database successfully"]
        if match := re.fullmatch(r"database del (\w+)/(\d+) (\S+)", command):
            return ["Database entry removed." if self.entries[match[1], match[2]].pop(match[3], None) is not None
                    else "Database entry does not exist."]
        return []

    async def _serve(self, reader, writer):
        if self.dead:
            writer.close()
            return
        writer.write(b"Asterisk Call Manager/7.0.3\r\n")
        try:
            await reader.readuntil(b"\r\n\r\n")
            writer.write(b"Response: Success\r\nMessage: Authentication accepted\r\n\r\n")
            while raw := await reader.readuntil(b"\r\n\r\n"):
                headers = dict(line.split(": ", 1) for line in raw.decode().split("\r\n") if ": " in line)
                if headers.get("ACTION") != "Command":
                    continue
                command = headers["Command"]
                self.commands.append(command)
                if self.cut and command.startswith(self.cut):
                    return
                if self.dies and command.startswith(self.dies):
                    self.dead = True
                    return
                if self.hang and command.startswith(self.hang):
                    continue
                if self.paused is not None:
                    await self.paused.wait()
                if self.refuse and command.startswith(self.refuse):
                    reply = "Response: Error\r\nMessage: Permission denied\r\n"
                elif self.lose and command.startswith(self.lose):
                    reply = "Response: Success\r\nMessage: Command output follows\r\n"
                else:
                    lines = self._run(command)
                    if self.drop and command.startswith(self.drop):
                        return
                    reply = "Response: Success\r\nMessage: Command output follows\r\n" + "".join(
                        f"Output: {line}\r\n" for line in lines)
                writer.write(f"{reply}ActionID: {headers['ActionID']}\r\n\r\n".encode())
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    def writes(self):
        return [command for command in self.commands if not command.startswith("database show")]


class HubsCase(single.AccessCase):
    """Three hubs and a repeater, each on its own Asterisk."""

    numbers = {HUB: "hub", EVENT_1: "hub", EVENT_2: "hub", CANYON: "repeater"}

    def nodes(self):
        return [NodeConfig(node=number, host="127.0.0.1", port=self.asterisk[number].port, user="u", password="p",
                           network=NodeInfo(role=role)) for number, role in self.numbers.items()]

    async def get_application(self):
        self.asterisk = {number: FakeAsterisk() for number in self.numbers}
        for server in self.asterisk.values():
            await server.start()
            self.addCleanup(server.server.close)
        app = await super().get_application()
        self.engine.settings.demo = False
        self.engine.node_io = node_io.for_engine(self.engine)
        access_hubs_api.add_routes(app)
        return app

    def put(self, number, *entries, which="allowlist", comment="here first"):
        for entry in entries:
            self.asterisk[number].entries[which, number][entry] = comment

    def on(self, number, which="allowlist"):
        return self.asterisk[number].entries[which, number]

    async def apply(self, user, hubs, action, target, which="allow", **more):
        body = {"node": HUB, "nodes": hubs, "list": which, "action": action, "target": target, **more}
        status, data = await self.call("POST", URL, user, body)
        self.assertEqual(status, 200, data)
        self.assertEqual([row["node"] for row in data["results"]], list(dict.fromkeys(hubs)))
        return {row["node"]: (row["state"], row["why"]) for row in data["results"]}

    async def states(self, *args, **more):
        return [state for state, _why in (await self.apply(*args, **more)).values()]

    def lines(self):
        """The action log, oldest first: action, hub, target, result."""
        return [(row["action"], row["node"], row["target"], row["result"]) for row in reversed(self.log.recent())]

    def details(self):
        return [row["detail"] for row in reversed(self.log.recent())]


class AddTests(HubsCase):
    async def test_one_step_adds_to_every_hub_picked_with_the_same_comment(self):
        for hub in (HUB, EVENT_1, EVENT_2):
            self.put(hub, CANYON)
        self.assertEqual(await self.states("op", [HUB, EVENT_2], "add", "n0call", comment="Ada  B"), ["done", "done"])
        self.assertEqual([self.on(hub).get("N0CALL") for hub in (HUB, EVENT_1, EVENT_2)], ["Ada B", None, "Ada B"])
        self.assertEqual(self.lines(), [("allow list add", HUB, "N0CALL", "done"), ("allow list add", EVENT_2, "N0CALL", "done")])
        self.assertEqual(self.details(), ["Ada B", "Ada B"])

    async def test_an_entry_already_there_is_no_error_and_keeps_its_comment_unless_another_is_given(self):
        self.put(HUB, "2000", comment="Ann")
        self.put(EVENT_1, CANYON)
        self.assertEqual(await self.states("op", [HUB, EVENT_1], "add", "2000"), ["already", "done"])
        self.assertEqual(self.on(HUB)["2000"], "Ann")
        self.assertEqual(self.asterisk[HUB].writes(), [])
        self.assertEqual(await self.states("op", [HUB], "add", "2000", comment="Ann"), ["already"])
        self.assertEqual(await self.states("op", [HUB, EVENT_1], "add", "2000", comment="Bob"), ["done", "done"])
        self.assertEqual([self.on(hub)["2000"] for hub in (HUB, EVENT_1)], ["Bob", "Bob"])
        self.assertEqual([line[3] for line in self.lines()], ["done"] * 5)

    async def test_each_hub_has_its_own_outcome_and_one_line_in_the_action_log(self):
        self.put(HUB, CANYON)
        self.put(EVENT_2, "2000", comment="Ann")
        self.asterisk[EVENT_1].server.close()  # nothing listens there any more
        found = await self.apply("op", [HUB, EVENT_1, EVENT_2, CANYON, HUB], "add", "2000", comment="Ann")
        self.assertEqual([state for state, _why in found.values()], ["done", "unanswered", "already", "refused"])
        self.assertIn("connect failed", found[EVENT_1][1])
        self.assertEqual(found[CANYON][1], "not one of this site's hubs")
        self.assertEqual(self.lines(), [("allow list add", HUB, "2000", "done"), ("allow list add", EVENT_1, "2000", "failed"),
                                        ("allow list add", EVENT_2, "2000", "done"), ("allow list add", CANYON, "2000", "refused")])
        self.assertEqual(self.on(CANYON), {})

    async def test_a_hub_is_never_added_to_its_own_list(self):
        for hub in (HUB, EVENT_1):
            self.put(hub, CANYON)
        found = await self.apply("ada", [HUB, EVENT_1], "add", EVENT_1)
        self.assertEqual(found, {HUB: ("done", ""), EVENT_1: ("skipped", "a node cannot be listed against itself")})
        self.assertNotIn(EVENT_1, self.on(EVENT_1))
        self.assertEqual([line[3] for line in self.lines()], ["done", "refused"])

    async def test_only_an_admin_who_agreed_turns_an_allow_list_on(self):
        self.put(EVENT_1, CANYON)
        found = await self.apply("op", [HUB, EVENT_1], "add", "2000")
        self.assertEqual([state for state, _why in found.values()], ["refused", "done"])
        self.assertIn("shut out every other node", found[HUB][1])
        # The page's copy may be old, or it may never have read the hub: the warning the admin saw has to name it.
        found = await self.apply("ada", [HUB, EVENT_2], "add", "2000", agreed=[EVENT_2])
        self.assertEqual([state for state, _why in found.values()], ["refused", "done"])
        self.assertIn("its allow list is empty", found[HUB][1])
        self.assertEqual((self.on(HUB), list(self.on(EVENT_2))), ({}, ["2000"]))


class ChangeTests(HubsCase):
    async def test_a_comment_changes_where_the_entry_is_and_never_adds_it(self):
        self.put(HUB, "2000", CANYON)
        self.put(EVENT_1, "2000")
        found = await self.apply("op", [HUB, EVENT_1, EVENT_2], "change", "2000", comment="Ann")
        self.assertEqual(found, {HUB: ("done", ""), EVENT_1: ("done", ""), EVENT_2: ("skipped", "it is not on this hub's allow list")})
        self.assertEqual([self.on(hub).get("2000") for hub in (HUB, EVENT_1, EVENT_2)], ["Ann", "Ann", None])
        self.assertEqual([line[0] for line in self.lines()], ["allow list change"] * 3)
        self.assertEqual([line[3] for line in self.lines()], ["done", "done", "refused"])


class RemoveTests(HubsCase):
    async def test_removes_from_the_hubs_picked_only(self):
        for hub in (HUB, EVENT_1, EVENT_2):
            self.put(hub, "2000", CANYON)
        self.assertEqual(await self.states("op", [HUB, EVENT_1], "remove", "2000"), ["done", "done"])
        self.assertEqual([list(self.on(hub)) for hub in (HUB, EVENT_1, EVENT_2)], [[CANYON], [CANYON], ["2000", CANYON]])
        self.assertEqual(await self.states("op", [HUB, EVENT_2], "remove", "2000"), ["already", "done"])
        self.assertEqual([line[0] for line in self.lines()], ["allow list remove"] * 4)

    async def test_an_operators_rules_hold_on_each_hub(self):
        self.put(HUB, "2000", CANYON)
        self.put(EVENT_1, "2000")  # its last entry
        found = await self.apply("op", [HUB, EVENT_1], "remove", "2000")
        self.assertEqual([state for state, _why in found.values()], ["done", "refused"])
        self.assertIn("any node can connect", found[EVENT_1][1])
        self.put(EVENT_1, CANYON)
        found = await self.apply("op", [HUB, EVENT_1], "remove", CANYON)
        self.assertEqual(set(found.values()), {("refused", "admin required: this is one of the site's own nodes")})
        self.assertEqual((list(self.on(HUB)), list(self.on(EVENT_1))), ([CANYON], ["2000", CANYON]))

    async def test_only_an_admin_who_agreed_turns_an_allow_list_off(self):
        self.put(HUB, "2000")
        self.put(EVENT_1, "2000")
        found = await self.apply("ada", [HUB, EVENT_1], "remove", "2000", agreed=[HUB])
        self.assertEqual([state for state, _why in found.values()], ["done", "refused"])
        self.assertIn("last entry", found[EVENT_1][1])
        self.assertEqual((self.on(HUB), list(self.on(EVENT_1))), ({}, ["2000"]))

    async def test_two_removals_at_once_leave_each_hubs_last_entry(self):
        for hub in (HUB, EVENT_1):
            self.put(hub, "2000", "2001")
            self.asterisk[hub].paused = asyncio.Event()
        first = asyncio.create_task(self.states("op", [HUB, EVENT_1], "remove", "2000"))
        second = asyncio.create_task(self.states("op", [HUB, EVENT_1], "remove", "2001"))
        while not self.asterisk[HUB].commands:
            await asyncio.sleep(0)
        for hub in (HUB, EVENT_1):
            self.asterisk[hub].paused.set()
        states = [await first, await second]
        self.assertEqual([len(self.on(hub)) for hub in (HUB, EVENT_1)], [1, 1])
        self.assertEqual([sorted(pair) for pair in zip(*states)], [["done", "refused"]] * 2)


class FaultTests(HubsCase):
    """What a hub answers decides what is reported."""

    async def test_a_hub_that_refuses_the_command_is_not_reported_done(self):
        for hub in (HUB, EVENT_1):
            self.put(hub, CANYON)
        self.asterisk[EVENT_1].refuse = "database put"
        found = await self.apply("op", [EVENT_1, HUB], "add", "2000")
        self.assertEqual(found, {EVENT_1: ("failed", "Permission denied"), HUB: ("done", "")})
        self.assertEqual([line[3] for line in self.lines()], ["failed", "done"])

    async def test_a_list_that_cannot_be_read_is_not_taken_for_an_empty_one(self):
        self.asterisk[HUB].refuse = "database show"
        for user, action in (("ada", "add"), ("op", "remove")):
            self.assertEqual(await self.apply(user, [HUB], action, "2000", agreed=[HUB]), {HUB: ("failed", "Permission denied")})
        self.assertEqual(self.asterisk[HUB].writes(), [])

    async def test_a_lost_answer_is_settled_by_reading_the_list(self):
        self.put(HUB, CANYON)
        self.asterisk[HUB].drop = "database put"
        self.assertEqual(await self.states("op", [HUB], "add", "2000"), ["done"])
        self.asterisk[HUB].drop = "database del"
        self.asterisk[HUB].refuse = ""
        self.assertEqual(await self.states("op", [HUB], "remove", "2000"), ["done"])

    async def test_a_yes_without_a_change_is_not_reported_done(self):
        self.put(HUB, CANYON)
        self.asterisk[HUB].lose = "database put"
        found = await self.apply("op", [HUB], "add", "2000")
        self.assertEqual(found, {HUB: ("failed", "the hub said yes, but its list doesn't show the change")})


    async def test_a_comment_the_hub_did_not_take_is_not_reported_done(self):
        yes_without_it = ("failed", "the hub said yes, but its list doesn't show the change")
        for fault, expected in (("lose", yes_without_it), ("cut", ("unanswered", "AMI closed the connection"))):
            for action in ("change", "add"):  # an add with another comment, over an entry that is there
                with self.subTest(fault=fault, action=action):
                    self.put(HUB, "2000", CANYON, comment="Ann")
                    setattr(self.asterisk[HUB], fault, "database put")
                    self.assertEqual(await self.apply("op", [HUB], action, "2000", comment="Bob"), {HUB: expected})
                    self.assertEqual((self.on(HUB)["2000"], self.lines()[-1][3]), ("Ann", "failed"))
                    # Without a comment there is nothing to write, so nothing to lose.
                    self.assertEqual(await self.states("op", [HUB], "add", "2000"), ["already"])
                    setattr(self.asterisk[HUB], fault, "")

    async def test_a_comment_taken_with_its_answer_lost_is_done(self):
        self.asterisk[HUB].drop = "database put"
        for action in ("change", "add"):
            with self.subTest(action=action):
                self.put(HUB, "2000", CANYON, comment="Ann")
                self.assertEqual(await self.states("op", [HUB], action, "2000", comment="Bob"), ["done"])
                self.assertEqual(self.on(HUB)["2000"], "Bob")


class DenyTests(HubsCase):
    async def test_an_admin_changes_the_deny_list_on_several_hubs(self):
        self.assertEqual(await self.states("ada", [HUB, EVENT_1], "add", "2000", "deny", comment="loud"), ["done", "done"])
        self.assertEqual(await self.states("ada", [HUB, EVENT_1], "change", "2000", "deny", comment="too loud"), ["done", "done"])
        self.assertEqual([self.on(hub, "denylist") for hub in (HUB, EVENT_1)], [{"2000": "too loud"}] * 2)
        self.assertEqual(await self.states("ada", [HUB, EVENT_1], "remove", "2000", "deny"), ["done", "done"])
        self.assertEqual([line[0] for line in self.lines()],
                         [f"deny list {verb}" for verb in ("add", "change", "remove") for _hub in range(2)])

    async def test_the_deny_list_stays_an_admins_on_every_hub(self):
        for which in ("deny", "DENYLIST"):
            found = await self.apply("op", [HUB, EVENT_1], "add", "2000", which)
            self.assertEqual(set(found.values()), {("refused", "admin required")})
        self.assertEqual(self.lines(), [("deny list add", hub, "2000", "refused") for _which in range(2) for hub in (HUB, EVENT_1)])
        self.assertEqual(self.asterisk[HUB].commands, [])

    async def test_denying_drops_the_node_where_it_is_linked_and_says_so_per_hub(self):
        for hub in (HUB, EVENT_2):
            self.engine.hub.snapshots[hub] = {"conns": [{"node": "2000"}]}
        self.asterisk[EVENT_2].refuse = "rpt cmd"
        _, data = await self.call("POST", URL, "ada", {"node": HUB, "nodes": [HUB, EVENT_1, EVENT_2], "list": "deny",
                                                       "action": "add", "target": "2000", "disconnect": True})
        self.assertEqual([(row["state"], row.get("disconnect")) for row in data["results"]],
                         [("done", "done"), ("done", None), ("done", "failed")])
        self.assertEqual(data["results"][2]["disconnect_why"], "Permission denied")
        self.assertEqual(self.lines(), [("deny list add", HUB, "2000", "done"), ("disconnect", HUB, "2000", "done"),
                                        ("deny list add", EVENT_1, "2000", "done"),
                                        ("deny list add", EVENT_2, "2000", "done"), ("disconnect", EVENT_2, "2000", "failed")])
        self.assertIn(f"rpt cmd {HUB} ilink 11 2000", self.asterisk[HUB].commands)

    async def test_nothing_is_dropped_where_the_deny_was_not_saved_nor_for_the_allow_list(self):
        self.put(EVENT_1, CANYON)
        for hub in (HUB, EVENT_1):
            self.engine.hub.snapshots[hub] = {"conns": [{"node": "2000"}]}
        self.asterisk[HUB].refuse = "database put"
        self.assertEqual(await self.states("ada", [HUB], "add", "2000", "deny", disconnect=True), ["failed"])
        self.assertEqual(await self.states("ada", [EVENT_1], "add", "2000", disconnect=True), ["done"])
        self.assertEqual([command for hub in (HUB, EVENT_1) for command in self.asterisk[hub].commands if "ilink" in command], [])


class OneNodeDenyTests(HubsCase):
    """/api/access, for one node: a deny that also disconnects is logged and answered with what became of it."""

    local = HUB
    seen = 0

    def fresh(self):
        """The action log's lines since the last time asked."""
        lines = self.lines()[self.seen:]
        self.seen += len(lines)
        return lines

    async def deny(self, which="deny", **more):
        """Deny a linked node; the deny itself must be made, logged and shown whatever the disconnect comes to."""
        self.engine.hub.snapshots[self.local] = {"conns": [{"node": "2000"}]}
        status, data = await self.change("ada", self.local, "add", "2000", which, disconnect=True, **more)
        self.assertEqual(status, 200, data)
        self.assertEqual([row["node"] for row in data.pop("deny")], ["2000"])
        self.assertEqual((data.pop("node"), data.pop("allow")), (self.local, []))
        self.assertIn("2000", self.on(self.local, "denylist"))
        first, *rest = self.fresh()
        self.assertEqual(first, ("deny list add", self.local, "2000", "done"))
        return data, rest

    async def test_one_that_works_answers_as_before(self):
        data, rest = await self.deny()
        self.assertEqual(data, {"detail": "OK"})
        self.assertEqual(rest, [("disconnect", self.local, "2000", "done")])
        self.assertEqual(self.details()[-1], "denied while linked")
        self.assertEqual(self.asterisk[self.local].commands.count(f"rpt cmd {self.local} ilink 11 2000"), 1)

    async def test_one_refused_is_logged_as_failed_and_told(self):
        self.asterisk[self.local].refuse = "rpt cmd"
        data, rest = await self.deny()
        self.assertEqual(data, {"detail": "", "disconnect": "failed", "disconnect_why": "Permission denied"})
        self.assertEqual(rest, [("disconnect", self.local, "2000", "failed")])
        self.assertEqual(self.details()[-1], "denied while linked · Permission denied")

    async def test_one_with_no_answer_is_logged_as_failed_and_the_deny_still_shown(self):
        for fault in ("cut", "dies"):  # "dies": the lists can't be read after it either
            with self.subTest(fault=fault):
                setattr(self.asterisk[self.local], fault, "rpt cmd")
                data, rest = await self.deny()
                self.assertEqual(data, {"detail": "", "disconnect": "failed", "disconnect_why": "AMI closed the connection"})
                self.assertEqual(rest, [("disconnect", self.local, "2000", "failed")])
                setattr(self.asterisk[self.local], fault, "")

    async def unread(self, fault, action, which, **more):
        """A change made while the lists can't be read back: what is told, without what is always there, and the log."""
        setattr(self.asterisk[self.local], fault, "database show")
        status, data = await self.change("ada", self.local, action, "2000", which, **more)
        setattr(self.asterisk[self.local], fault, "")
        self.assertEqual((status, data.pop("node"), data.pop("saved")), (200, self.local, True), data)
        self.assertNotIn("allow", data)  # rather than an empty one
        self.assertNotIn("deny", data)
        return data, self.fresh()

    async def test_a_change_made_is_told_and_logged_once_when_the_lists_cannot_be_read_back(self):
        for fault, why in (("refuse", "Permission denied"), ("cut", "AMI closed the connection")):
            for which in ("allow", "deny"):
                for action in ("add", "remove"):
                    with self.subTest(fault=fault, which=which, action=action):
                        data, lines = await self.unread(fault, action, which)
                        self.assertEqual(data, {"lists_why": why, "detail": ""})
                        self.assertEqual(lines, [(f"{which} list {action}", self.local, "2000", "done")])
                        self.assertEqual("2000" in self.on(self.local, f"{which}list"), action == "add")

    async def test_the_disconnect_still_runs_and_is_told_when_the_lists_cannot_be_read_back(self):
        self.engine.hub.snapshots[self.local] = {"conns": [{"node": "2000"}]}
        denied = ("deny list add", self.local, "2000", "done")
        data, lines = await self.unread("cut", "add", "deny", disconnect=True)
        self.assertEqual(data, {"lists_why": "AMI closed the connection", "detail": "OK", "disconnect": "done", "disconnect_why": ""})
        self.assertEqual(lines, [denied, ("disconnect", self.local, "2000", "done")])
        self.assertIn(f"rpt cmd {self.local} ilink 11 2000", self.asterisk[self.local].commands)
        data, lines = await self.unread("dies", "add", "deny", disconnect=True)  # the disconnect gets no answer either
        self.assertEqual((data.pop("lists_why"), data.pop("disconnect"), data.pop("detail")), ("AMI closed the connection", "failed", ""))
        self.assertEqual(lines, [denied, ("disconnect", self.local, "2000", "failed")])
        self.assertEqual(self.details()[-1], f"denied while linked · {data.pop('disconnect_why')}")
        self.assertEqual(data, {})

    async def test_a_change_that_is_not_made_is_refused_and_logged_as_failed_once(self):
        self.engine.hub.snapshots[self.local] = {"conns": [{"node": "2000"}]}
        for fault, why in (("refuse", "Error: Permission denied"), ("cut", "AMI closed the connection")):
            with self.subTest(fault=fault):
                setattr(self.asterisk[self.local], fault, "database put")
                status, data = await self.change("ada", self.local, "add", "2000", "deny", disconnect=True)
                setattr(self.asterisk[self.local], fault, "")
                self.assertEqual((status, data), (502, {"error": f"Asterisk did not accept the request: {why}"}))
                self.assertEqual(self.fresh(), [("deny list add", self.local, "2000", "failed")])
                self.assertEqual([command for command in self.asterisk[self.local].commands if "ilink" in command], [])

    async def test_every_spelling_of_the_deny_list_acts_alike(self):
        for which in ("Deny", "denylist", "DENYLIST", " deny "):
            with self.subTest(which=which):
                data, rest = await self.deny(which)
                self.assertEqual((data, rest), ({"detail": "OK"}, [("disconnect", self.local, "2000", "done")]))
                self.assertEqual((await self.change("ada", self.local, "remove", "2000", which))[0], 200)
                self.assertEqual((self.fresh(), self.on(self.local, "denylist")), ([("deny list remove", self.local, "2000", "done")], {}))

    async def test_a_name_that_is_no_list_changes_nothing_and_is_logged_once(self):
        self.engine.hub.snapshots[self.local] = {"conns": [{"node": "2000"}]}
        for user, expected in (("ada", (400, "list must be allow or deny")), ("op", (401, "admin required"))):
            for which in ("", "other", "deny list"):
                with self.subTest(user=user, which=which):
                    status, data = await self.change(user, self.local, "add", "2000", which, disconnect=True)
                    self.assertEqual((status, data["error"]), expected)
                    self.assertEqual([line[1:] for line in self.fresh()], [(self.local, "2000", "refused")])
            self.assertEqual(self.asterisk[self.local].writes(), [])


class OneNodeDenyStockTests(OneNodeDenyTests):
    """The same on a site with no roles."""

    local = "1998"
    numbers = {"1998": "", "1999": ""}


class RightsTests(HubsCase):
    async def test_every_hub_is_checked_for_an_operator_kept_to_some(self):
        for hub in (HUB, EVENT_1):
            self.put(hub, CANYON)
        found = await self.apply("kept", [EVENT_1, HUB], "add", "2000")
        self.assertEqual(found, {EVENT_1: ("done", ""), HUB: ("refused", "not allowed on this node")})
        self.assertEqual(self.lines(), [("allow list add", EVENT_1, "2000", "done"), ("allow list add", HUB, "2000", "refused")])
        self.assertEqual(self.asterisk[HUB].commands, [])

    async def test_a_viewer_and_someone_not_logged_in_are_turned_away(self):
        self.assertEqual((await self.call("GET", URL, "looker"))[0], 401)
        body = {"node": HUB, "nodes": [HUB, EVENT_1], "list": "allow", "action": "add", "target": "2000"}
        self.assertEqual((await self.call("POST", URL, "looker", body))[0], 401)
        for public in ("read", "limited", "none"):
            self.engine.settings.public = public
            self.assertEqual((await self.client.get(URL)).status, 401, public)
            self.assertEqual((await self.client.post(URL, json=body)).status, 401, public)
        self.assertEqual(self.lines(), [("allow list add", HUB, "2000", "refused")])  # guard's, for the viewer

    async def test_a_request_that_makes_no_sense_changes_nothing_and_is_logged_once(self):
        good = {"node": HUB, "nodes": [HUB, EVENT_1], "list": "deny", "action": "add", "target": "2000"}
        for wrong in ({"nodes": []}, {"nodes": HUB}, {"nodes": [HUB, "x; y"]}, {"nodes": [1993]}, {"nodes": [[HUB]]},
                      {"nodes": [HUB, EVENT_1, "2001", "2002", "2003"]}, {"list": "other"}, {"action": "replace"},
                      {"target": "not a call"}, {"target": ""}, {"comment": 'a "b"'}, {"agreed": HUB}):
            with self.subTest(wrong=wrong):
                before = len(self.lines())
                status, data = await self.call("POST", URL, "ada", {**good, **wrong})
                self.assertEqual(status, 400, data)
                self.assertEqual([line[3] for line in self.lines()[before:]], ["refused"])
        self.assertEqual([self.asterisk[hub].commands for hub in (HUB, EVENT_1)], [[], []])


class OverviewTests(HubsCase):
    async def hubs(self, user):
        status, data = await self.call("GET", URL, user)
        self.assertEqual(status, 200, data)
        return data["hubs"]

    async def test_shows_the_lists_and_links_of_the_hubs_the_account_may_control(self):
        self.put(HUB, "2000", comment="Ann")
        self.put(EVENT_1, "N0CALL", which="denylist")
        self.engine.hub.snapshots[HUB] = {"conns": [{"node": "2001"}, {"node": "N0APP"}]}
        hubs = await self.hubs("op")
        self.assertEqual([hub["node"] for hub in hubs], [HUB, EVENT_1, EVENT_2])
        self.assertEqual([(row["node"], row["comment"]) for row in hubs[0]["allow"]], [("2000", "Ann")])
        self.assertEqual(hubs[0]["links"], ["2001"])
        self.assertEqual([row["node"] for row in hubs[1]["deny"]], ["N0CALL"])
        self.assertEqual([hub["node"] for hub in await self.hubs("kept")], [EVENT_1])

    async def test_a_hub_that_fails_is_unknown_and_holds_up_nothing(self):
        self.put(EVENT_2, "2000")
        self.asterisk[HUB].hang = "database show"
        self.asterisk[EVENT_1].refuse = "database show"
        with mock.patch.object(access_hubs_api, "READ_WAIT", 1.0):
            hubs = await self.hubs("ada")
        self.assertEqual([hub.get("error") for hub in hubs], ["no answer yet", "Permission denied", None])
        self.assertNotIn("allow", hubs[0])
        self.assertEqual([row["node"] for row in hubs[2]["allow"]], ["2000"])


class SharedLoginTests(HubsCase):
    """Hubs in one another's ``multinodes``: one Asterisk and one login for all of them."""

    def nodes(self):
        one = self.asterisk[HUB]
        self.asterisk.update({EVENT_1: one, EVENT_2: one})
        extra = {number: NodeInfo(role="hub") for number in (EVENT_1, EVENT_2)}
        return [NodeConfig(node=HUB, host="127.0.0.1", port=one.port, user="u", password="p", network=NodeInfo(role="hub"),
                           extras=[EVENT_1, EVENT_2], extra_info=extra)]

    async def test_each_hub_keeps_its_own_lists(self):
        for hub in (HUB, EVENT_1):
            self.put(hub, CANYON)
        self.assertEqual(await self.states("op", [HUB, EVENT_1, EVENT_2], "add", "2000"), ["done", "done", "refused"])
        _, data = await self.call("GET", URL, "op")
        self.assertEqual([[row["node"] for row in hub["allow"]] for hub in data["hubs"]], [[CANYON, "2000"], [CANYON, "2000"], []])


class NoRolesTests(single.AccessCase):
    """No roles: the new route isn't there, and /api/access answers as before."""

    nodes = staticmethod(lambda: [node("1998"), node("1999")])

    async def get_application(self):
        app = await super().get_application()
        access_hubs_api.add_routes(app)
        return app

    async def test_the_route_does_not_exist_and_the_single_one_is_unchanged(self):
        self.assertEqual((await self.call("GET", URL, "ada"))[0], 404)
        body = {"node": "1998", "nodes": ["1998", "1999"], "list": "deny", "action": "add", "target": "2000"}
        self.assertEqual((await self.call("POST", URL, "ada", body))[0], 404)
        status, data = await self.change("ada", "1998", "add", "2000", "deny", comment="x")
        self.assertEqual((status, sorted(data)), (200, ["allow", "deny", "detail", "node"]))
        self.assertEqual(await self.listed("1999", "deny"), [])

    def test_the_server_has_the_routes(self):
        app = create_app(Engine(Settings(demo=True, nodes=[]), auth=None, directory=None))
        self.assertEqual({route.method for route in app.router.routes() if route.resource and route.resource.canonical == URL},
                         {"GET", "HEAD", "POST"})


if __name__ == "__main__":
    unittest.main()
