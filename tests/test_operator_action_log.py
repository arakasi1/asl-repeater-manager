"""Fork feature (operators' Action log, #303): what an operator gets of the log, and that an admin gets all of it.

Every test asks the routes, on a hub network and on a site with no roles. test_action_kinds.py checks that each kind the
server can record is sorted.
"""

import csv
import io
import json
import time
import unittest
from urllib.parse import urlencode

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase, TestClient, TestServer
from test_public_limited import STOCK, HistoryApp
from test_scheduled_links import CANYON, EVENT_1, EVENT_2, HUB, SiteCase

from asl_rm.actions import ActionLog
from asl_rm.config import NodeConfig, load_settings
from asl_rm.schedule import Job
from asl_rm.server import actions_csv, actions_list, command, favorites_add, favorites_delete, favorites_edit, guard

ADDRESS = "192.0.2.77"
# What the spec says operators see and never see, by kind; test_action_kinds.py has the complete list.
SHOWN = (
    "connect", "disconnect", "disconnect all", "dtmf", "command", "link to", "undo", "scheduled link to", "schedule message",
    "scheduled link start", "scheduled link alert", "speak", "delete sound", "add favorite", "allow list add", "deny list remove",
    "dvswitch tune", "bridge leave", "bridge return", "bridge move finish", "open hub drop", "move", "scheduled move",
)
HIDDEN = (
    "log in", "log out", "login failed", "login locked out", "create admin account", "change password", "add user", "edit user",
    "remove user", "set site theme", "replace site logo", "set disconnect first default", "save file", "restore file",
    "reload Asterisk", "restart app_rpt", "restart Asterisk", "reboot server", "shut down server", "admin action",
    "download settings backup", "restore settings backup",
)


class OperatorsLog(HistoryApp):
    first_node: str
    second_node: str

    async def get_application(self):
        app = await super().get_application()
        self.log = self.engine.actions = ActionLog(self.engine.settings.data_dir / "actions.db")
        app.router.add_get("/api/actions", actions_list)
        app.router.add_get("/api/actions.csv", actions_csv)
        for method, handler in (("POST", favorites_add), ("DELETE", favorites_delete), ("PATCH", favorites_edit)):
            app.router.add_route(method, "/api/favorites", handler)
        app.router.add_post("/api/command", command)
        self.tokens = {"": None, **{role: self.log_in(role) for role in ("viewer", "operator", "admin")}}
        self.auth.create_user("limited", "long-password", "operator", [self.first_node])
        self.tokens["limited"] = self.auth.create_session(self.auth.get_user("limited"))
        self.at = time.time() - 600
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.log.close()

    def add(self, action, user="ada", **fields):
        """One entry, a second after the last one, from an address."""
        self.at += 1
        self.log.add(user, action, now=self.at, **{"peer": ADDRESS, **fields})

    async def list(self, who="operator", **query):
        status, text = await self.call("GET", f"/api/actions?{urlencode(query)}", None, "read", self.tokens[who])
        self.assertEqual(status, 200, text)
        return json.loads(text)

    async def csv(self, who="operator", **query):
        status, text = await self.call("GET", f"/api/actions.csv?{urlencode(query)}", None, "read", self.tokens[who])
        self.assertEqual(status, 200, text)
        return list(csv.DictReader(io.StringIO(text)))

    async def actions(self, who="operator", **query):
        """The kinds in the list, newest first, once the CSV has said the same."""
        found = [item["action"] for item in (await self.list(who, **query))["items"]]
        self.assertEqual([row["action"] for row in await self.csv(who, **query)], found)
        return found

    async def test_an_operator_gets_the_kinds_the_spec_allows_and_no_other(self):
        for action in (*SHOWN, *HIDDEN, "made-up new kind", "Connect", ""):
            self.add(action, node=self.first_node)
        self.assertEqual(await self.actions(), list(reversed(SHOWN)))

    async def test_refused_and_failed_entries_are_hidden_by_kind_too(self):
        for result in ("refused", "failed"):
            self.add("connect", node=self.first_node, result=result)
            self.add("change password", detail="your current password is not right", result=result)
        self.assertEqual(await self.actions(), ["connect", "connect"])
        self.assertEqual(await self.actions(result="refused"), ["connect"])

    async def test_no_address_is_in_an_operators_answers(self):
        self.add("connect", node=self.first_node, target="1950")
        self.add("speak", node=self.first_node, peer="2001:db8::77")
        self.assertEqual(set((await self.list())["items"][0]),
                         {"id", "at", "user", "action", "node", "target", "detail", "result"})
        for path in ("/api/actions", "/api/actions.csv"):
            _, text = await self.call("GET", path, None, "read", self.tokens["operator"])
            self.assertNotIn(ADDRESS, text)
            self.assertNotIn("2001:db8", text)
        self.assertEqual(list((await self.csv())[0]), ["time", "user", "action", "result", "node", "target", "detail"])

    async def test_an_address_or_login_inside_a_text_is_taken_out(self):
        for text, shown in (
            ("AMI connect failed for 192.0.2.77:5038", "AMI connect failed for (hidden)"),
            ("AMI connect failed for gate.example:5038", "AMI connect failed for (hidden)"),
            ("AMI at radio-pi:5038 is down; retrying shortly", "AMI at (hidden) is down; retrying shortly"),
            ("rpt cmd 1993 ilink 3 1950 · from 192.0.2.77, refused", "rpt cmd 1993 ilink 3 1950 · from (hidden), refused"),
            ("[2001:db8::77]:4569 said no", "(hidden) said no"),
            ("from ::ffff:192.0.2.77.", "from (hidden)."),
            ("from fe80::1%eth0", "from (hidden)"),
            ("from 2001:DB8:1:2:3:4:5:6", "from (hidden)"),
            ("hotspot-pass@198.51.100.7:62031!4001", "(hidden)"),
            ("a-pass@master.example!4001", "(hidden)"),
            ("master.example.org:62031", "(hidden)"),
        ):
            for field in ("detail", "target"):
                with self.subTest(text=text, field=field):
                    self.add("dvswitch tune", node=self.first_node, **{field: text})
                    self.assertEqual((await self.list(limit=1))["items"][0][field], shown)
                    self.assertEqual((await self.csv())[0][field], shown)
        self.add("connect", node="192.0.2.77")
        self.assertNotIn(ADDRESS, json.dumps(await self.list()))

    async def test_an_address_cut_short_by_the_longest_detail_is_taken_out_too(self):
        for address in (ADDRESS, "2001:db8:aaaa:bbbb::77"):
            for kept in range(6, len(address)):
                filler = "x" * (999 - kept - 1)
                self.add("speak", node=self.first_node, detail=f"{filler} {address} and more words after it")
                detail = (await self.list(limit=1))["items"][0]["detail"]
                self.assertEqual(detail, f"{filler} (hidden)", address[:kept])

    async def test_an_address_in_a_long_detail_or_in_one_cut_at_the_old_limit_is_taken_out(self):
        filler = "a word " * 120
        self.add("link to", node=self.first_node, detail=f"{filler}{ADDRESS} · rpt cmd 1 ilink 13 2")
        self.assertEqual((await self.list(limit=1))["items"][0]["detail"], f"{filler}(hidden) · rpt cmd 1 ilink 13 2")
        self.add("link to", node=self.first_node, detail=f"{'x' * 190} {ADDRESS[:7]}…")
        self.assertEqual((await self.list(limit=1))["items"][0]["detail"], f"{'x' * 190} (hidden)")

    async def test_ordinary_texts_are_left_as_they_are(self):
        for text in (
            "Net tonight at 18:00:30, 7:30 PM and 19:00.", "rpt fun @ *80", "was 1993 Wed 18:00 link to; now Wed 19:00 link to",
            "Weekly net · Wed 19:00 to 20:30", "ran rpt cmd 1993 ilink 3 1950 (OK)", "version 0.2.24+fork48", "TG:3100", "4 behind",
            "meet @ the site @7pm", "you may not control the weather, but only admins may stay", "loop via 1990", "removed from the schedule: Event 1: every Wed at 18:00; Hub: 19:00…", "a :: b",
        ):
            with self.subTest(text=text):
                self.add("speak", node=self.first_node, detail=text)
                self.assertEqual((await self.list(limit=1))["items"][0]["detail"], text)

    async def test_a_search_or_filter_for_something_hidden_finds_nothing(self):
        self.add("log in", user="hidden-admin")
        self.add("add user", target="new-account")
        self.add("made-up new kind", detail="secret-word")
        self.add("connect", node=self.first_node, target="1950")
        self.add("connect", node=self.first_node, detail="AMI connect failed for 192.0.2.88:5038")
        for query in (
            {"q": ADDRESS}, {"q": "192.0.2"}, {"q": "192.0.2.88"}, {"q": "5038"}, {"q": "hidden-admin"}, {"q": "new-account"},
            {"q": "log in"}, {"q": "secret-word"}, {"q": "made-up"}, {"user": "hidden-admin"}, {"action": "log in"},
            {"action": "made-up new kind"},
        ):
            with self.subTest(query=query):
                self.assertEqual(await self.actions(**query), [])
        self.assertEqual(await self.actions(q="1950"), ["connect"])

    async def test_the_filter_lists_name_only_what_the_operator_may_see(self):
        self.add("log in", user="hidden-admin", node="1950")
        self.add("made-up new kind", user="other", node="1951")
        self.add("connect", user="op", node=self.first_node)
        self.assertEqual((await self.list())["choices"], {"users": ["op"], "actions": ["connect"], "nodes": [self.first_node]})
        self.assertEqual((await self.list(hours="0.0001"))["choices"], {"users": [], "actions": [], "nodes": []})

    async def test_nothing_in_an_entry_tells_that_hidden_ones_lie_between(self):
        """A gap in the ids would give away how many there are, and when."""
        def fill(*between):
            self.log._db.execute("DELETE FROM actions")
            for action in ("connect", *between, "speak"):
                self.log.add("ada", action, node=self.first_node, now=self.at)

        fill()
        alone = await self.list()
        fill("log in", "login failed", "made-up new kind")
        self.assertEqual(await self.list(), alone)

    async def test_paging_past_hidden_entries_and_equal_times_loses_nothing(self):
        for number in range(30):
            self.log.add("ada", "connect", node=self.first_node, target=str(number), now=self.at + number // 7)
            self.log.add("ada", "log in", now=self.at + number // 7)
        seen, last = [], {}
        while items := (await self.list(limit=4, **last))["items"]:
            seen += [item["target"] for item in items]
            last = {"before": items[-1]["at"], "before_id": items[-1]["id"]}
        self.assertEqual(seen, [str(number) for number in reversed(range(30))])

    async def test_an_operator_limited_to_nodes_gets_only_entries_on_them(self):
        self.add("connect", node=self.first_node, target="1950")
        self.add("connect", user="other", node=self.second_node, target=self.first_node)
        self.add("add favorite", user="third", target=self.first_node)
        self.add("log in", node=self.first_node)
        found = await self.list("limited")
        self.assertEqual([(item["node"], item["target"]) for item in found["items"]], [(self.first_node, "1950")])
        self.assertEqual(found["choices"], {"users": ["ada"], "actions": ["connect"], "nodes": [self.first_node]})
        self.assertEqual(await self.actions("limited", node=self.second_node), [])
        self.assertEqual(await self.actions("limited", q="other"), [])
        self.assertEqual(await self.actions("operator"), ["add favorite", "connect", "connect"])

    async def test_a_refused_change_to_the_favorites_is_not_on_the_favorites_node(self):
        """Or it would be the one entry on favorites that an operator limited to that node sees."""
        for method, body in (
            ("POST", {"version": "stale"}), ("DELETE", {"version": "stale"}), ("PATCH", {"section": "general", "at": 0, "version": "stale"}),
        ):
            status, text = await self.call(method, "/api/favorites", {"node": self.first_node, **body}, "read", self.tokens["operator"])
            self.assertGreaterEqual(status, 400, text)
        for who in ("operator", "admin"):
            self.assertEqual([(item["action"], item["node"], item["target"], item["result"]) for item in (await self.list(who))["items"]],
                             [(action, "", self.first_node, "refused") for action in ("edit favorite", "remove favorite", "add favorite")])
        self.assertEqual(await self.actions("limited"), [])

    async def test_a_refused_command_cannot_name_its_own_kind(self):
        for who in ("viewer", "operator"):
            for action in ("open hub drop", "Bridge_Leave", "log in", "made up", ""):
                status, _ = await self.call("POST", "/api/command", {"node": self.first_node, "action": action}, "read", self.tokens[who])
                self.assertGreaterEqual(status, 400)
        await self.call("POST", "/api/command", {"node": self.first_node, "action": "Local_Monitor"}, "read", self.tokens["viewer"])
        self.assertEqual(await self.actions(), ["local monitor", *["command"] * 10])

    async def test_a_page_past_any_entry_is_refused(self):
        self.add("connect", node=self.first_node)
        for who in ("operator", "admin"):
            for before_id in (2**63, 10**30, -1):
                status, text = await self.call("GET", f"/api/actions?before={self.at}&before_id={before_id}", None, "read", self.tokens[who])
                self.assertEqual((status, list(json.loads(text))), (400, ["error"]), before_id)
            self.assertEqual((await self.list(who, before=self.at, before_id=2**63 - 1))["items"][0]["action"], "connect")

    async def test_a_viewer_and_someone_not_logged_in_are_refused(self):
        self.add("connect", node=self.first_node)
        for public in ("read", "limited", "none"):
            for who in ("", "viewer"):
                for path in ("/api/actions", "/api/actions.csv"):
                    status, text = await self.call("GET", path, None, public, self.tokens[who])
                    self.assertEqual((status, list(json.loads(text))), (401, ["error"]), (public, who, path))

    async def test_an_admin_gets_everything_as_before(self):
        self.auth.create_user("few", "long-password", "admin", [self.first_node])
        self.tokens["few"] = self.auth.create_session(self.auth.get_user("few"))
        self.add("log in")
        self.add("made-up new kind", detail="AMI connect failed for 192.0.2.88:5038")
        self.add("connect", user="op", node=self.second_node, target="1950", peer="schedule", result="failed")
        for who in ("admin", "few"):
            found = await self.list(who)
            self.assertEqual(found, {"items": [
                {"id": 3, "at": self.at, "user": "op", "peer": "schedule", "action": "connect", "node": self.second_node,
                 "target": "1950", "detail": "", "result": "failed"},
                {"id": 2, "at": self.at - 1, "user": "ada", "peer": ADDRESS, "action": "made-up new kind", "node": "",
                 "target": "", "detail": "AMI connect failed for 192.0.2.88:5038", "result": "done"},
                {"id": 1, "at": self.at - 2, "user": "ada", "peer": ADDRESS, "action": "log in", "node": "", "target": "",
                 "detail": "", "result": "done"},
            ], "keep_days": 90, "choices": {"users": ["ada", "op"], "actions": ["connect", "log in", "made-up new kind"],
                                            "nodes": [self.second_node]}})
            self.assertEqual(await self.actions(who, q=ADDRESS), ["made-up new kind", "log in"])
            self.assertEqual([row["from"] for row in await self.csv(who)], ["schedule", ADDRESS, ADDRESS])

    async def test_with_the_action_log_off_an_operator_gets_an_empty_one(self):
        self.engine.actions = None
        self.assertEqual((await self.list())["items"], [])
        self.assertEqual(await self.csv(), [])


class HubOperatorsLogTests(OperatorsLog, AioHTTPTestCase):
    """A hub network."""

    first_node, second_node = "1993", "1990"


class NoRolesOperatorsLogTests(OperatorsLog, AioHTTPTestCase):
    """A site with no role keys: the same rules."""

    first_node, second_node = "1998", "1999"

    def settings(self):
        settings = load_settings(STOCK)
        settings.nodes = [NodeConfig(node=node, host="demo", port=0, user="demo", password="") for node in ("1998", "1999")]
        return settings

    async def test_this_site_has_no_roles(self):
        self.assertFalse(self.engine.settings.has_roles())


class LostRightsTests(SiteCase):
    """Why something scheduled didn't run can be that its owner's account was removed or limited, which is for admins."""

    NEUTRAL = "its owner may no longer run it"

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.auth.create_user("reader", "long-password", "operator")
        self.auth.create_user("kept-quill", "long-password", "operator", [CANYON, HUB])
        self.tokens["reader"] = self.auth.create_session(self.auth.get_user("reader"))
        app = web.Application(middlewares=[guard])
        app["engine"] = self.engine
        app.router.add_get("/api/actions", actions_list)
        app.router.add_get("/api/actions.csv", actions_csv)
        self.pages = TestClient(TestServer(app))
        await self.pages.start_server()
        self.addAsyncCleanup(self.pages.close)

    async def details(self, who, **query):
        """The details that ``who`` gets, newest first, once the CSV has said the same."""
        reply = await self.pages.get("/api/actions", params=query, headers=self.cookie(who))
        found = [item["detail"] for item in (await reply.json())["items"]]
        table = await self.pages.get("/api/actions.csv", params=query, headers=self.cookie(who))
        self.assertEqual([row["detail"] for row in csv.DictReader(io.StringIO(await table.text()))], found)
        return found

    async def run_job(self, owner, **fields):
        fields = {"node": CANYON, "action": "connect", "target": "1950", **fields}
        await self.engine.run_scheduled(self.engine.schedule.add(Job(at="20:00", days=[1], owner=owner, **fields)))

    async def start_link(self, owner):
        self.schedule(CANYON, EVENT_1, owner=owner)
        await self.tick("19:45")

    async def resume_link(self, owner):
        link = self.schedule(CANYON, EVENT_1, owner=owner)
        await self.call("POST", f"/{link.id}", enabled=True)

    async def leave_late(self, owner):
        """As a hub that was silent at the start turns out to have the node (scheduled_links_runner.py)."""
        why = self.engine.owner_barred(owner, [EVENT_2])
        self.engine.record(owner, "scheduled link start", node=CANYON, detail=f"Net · failed: linked to Hub too, and {why}. So it leaves")

    async def test_an_operator_reads_no_more_than_that_its_owner_may_not(self):
        # Each place that says it. One that is worded another way fails here until action_kinds.py knows the words.
        for stored, shown, happen in (
            ("the account gone-quill was removed", f"skipped: {self.NEUTRAL}", self.run_job("gone-quill")),
            (f"kept-quill may not control {EVENT_1}", f"skipped: {self.NEUTRAL}", self.run_job("kept-quill", node=EVENT_1)),
            (f"kept-quill may not control {EVENT_1}", f"skipped: {self.NEUTRAL}", self.run_job("kept-quill", action="move", target=EVENT_1)),
            ("only admins may schedule monitor on a hub network", f"skipped: {self.NEUTRAL}", self.run_job("kept-quill", action="monitor")),
            ("the account gone-quill was removed", f"Sunday Net · skipped: {self.NEUTRAL}", self.start_link("gone-quill")),
            ("gone-quill may no longer link these nodes. Edit", f"{self.NEUTRAL}. Edit it to make it yours", self.resume_link("gone-quill")),
            ("the account gone-quill was removed. So", f"Net · failed: linked to Hub too, and {self.NEUTRAL}. So it leaves", self.leave_late("gone-quill")),
            (f"kept-quill may not control {EVENT_2}. So", f"Net · failed: linked to Hub too, and {self.NEUTRAL}. So it leaves", self.leave_late("kept-quill")),
        ):
            with self.subTest(stored=stored, shown=shown):
                self.log._db.execute("DELETE FROM actions")
                self.store._db.execute("DELETE FROM links")
                await happen
                (told,) = await self.details("ada")
                self.assertIn(stored, told)
                self.assertEqual(await self.details("reader"), [shown])
                words = stored.partition(". ")[0]
                self.assertEqual((len(await self.details("ada", q=words)), await self.details("reader", q=words)), (1, []))

    async def test_words_cut_short_by_the_longest_detail_tell_no_more(self):
        for words, telling in (("the account gone-quill was removed", "the account "), ("gone-quill may not control 1990", "gone-quill may n"),
                               ("gone-quill may no longer link these nodes", "gone-quill may n"),
                               ("only admins may schedule monitor on a hub network", "only admins may s")):
            for kept in range(len(telling), len(words)):
                filler = "x" * (999 - kept - 1)
                self.engine.record("ada", "scheduled link start", node=CANYON, detail=f"{filler} {words} and more words after it")
                self.assertEqual((await self.details("reader"))[0], f"{filler} {self.NEUTRAL}", words[:kept])


if __name__ == "__main__":
    unittest.main()
