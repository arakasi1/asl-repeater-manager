"""Operators keep the allow list on a hub network (fork feature): what they may change, and what stays an admin's."""

import asyncio
import unittest

import test_advanced_drawer as drawer
from test_advanced_drawer import CANYON, EVENT_1, HUB

from asl_rm.server import access_get, access_post


class AccessCase(drawer.CommandCase):
    """/api/access with an operator, and one kept to Event 1."""

    async def get_application(self):
        app = await super().get_application()
        app.router.add_get("/api/access", access_get)
        app.router.add_post("/api/access", access_post)
        auth = self.engine.auth
        auth.create_user("kept", "long-password", "operator", [EVENT_1])
        auth.create_user("looker", "long-password", "viewer")
        for name in ("kept", "looker"):
            self.tokens[name] = auth.create_session(auth.get_user(name))
        return app

    async def change(self, user, node, action, target, which="allow", **more):
        return await self.call("POST", "/api/access", user, {"node": node, "list": which, "action": action, "target": target, **more})

    async def listed(self, node, which="allow"):
        _, data = await self.call("GET", f"/api/access?node={node}", "ada")
        return [row["node"] for row in data[which]]

    async def fill(self, node, *targets, which="allow"):
        for target in targets:
            self.assertEqual((await self.change("ada", node, "add", target, which))[0], 200)


class HubNetworkTests(AccessCase):
    async def test_an_operator_adds_and_removes_members(self):
        await self.fill(HUB, CANYON)
        status, data = await self.change("op", HUB, "add", "2000", comment="N0CALL")
        self.assertEqual(status, 200, data)
        self.assertEqual([(row["node"], row["comment"]) for row in data["allow"] if row["node"] == "2000"], [("2000", "N0CALL")])
        self.assertEqual((await self.change("op", HUB, "remove", "2000"))[0], 200)
        self.assertEqual(await self.listed(HUB), [CANYON])
        self.assertEqual(self.entries()[-2:], [("op", "allow list add", HUB, "done"), ("op", "allow list remove", HUB, "done")])

    async def test_an_operator_cannot_turn_the_allow_list_on_or_off(self):
        status, data = await self.change("op", HUB, "add", "2000")
        self.assertEqual(status, 403)
        self.assertIn("shut out every other node", data["error"])
        self.assertEqual(await self.listed(HUB), [])
        await self.fill(HUB, "2001")
        status, data = await self.change("op", HUB, "remove", "2001")
        self.assertEqual(status, 403)
        self.assertIn("any node can connect", data["error"])
        self.assertEqual(await self.listed(HUB), ["2001"])
        self.assertEqual((await self.change("ada", HUB, "remove", "2001"))[0], 200)

    async def test_removals_at_the_same_moment_leave_the_last_entry(self):
        for other in ("op", "ada"):
            with self.subTest(other=other):
                await self.fill(HUB, "2001", "2000")
                read = self.engine.access_lists

                async def slow(local, **how):
                    lists = await read(local, **how)
                    await asyncio.sleep(0.05)  # the other request gets its turn between the check and the change
                    return lists

                self.engine.access_lists = slow
                # The first in line goes ahead; the operator behind it finds one entry left.
                first = asyncio.create_task(self.change(other, HUB, "remove", "2000"))
                await asyncio.sleep(0.02)
                second = await self.change("op", HUB, "remove", "2001")
                self.engine.access_lists = read
                self.assertEqual(((await first)[0], second[0]), (200, 403))
                self.assertEqual(await self.listed(HUB), ["2001"])

    async def test_a_list_that_cannot_be_read_is_not_changed(self):
        await self.fill(HUB, CANYON, "2000")

        async def unread(_local):
            return {"allowlist": [], "denylist": []}

        self.engine.access_lists, read = unread, self.engine.access_lists
        for action in ("add", "remove"):
            self.assertEqual((await self.change("op", HUB, action, "2000"))[0], 403)
        self.engine.access_lists = read
        self.assertEqual(await self.listed(HUB), sorted([CANYON, "2000"]))

    async def test_an_operator_adds_back_but_never_removes_one_of_the_sites_own_nodes(self):
        await self.fill(HUB, "2000")
        for own in (CANYON, EVENT_1):
            self.assertEqual((await self.change("op", HUB, "add", own))[0], 200)
            status, data = await self.change("op", HUB, "remove", own)
            self.assertEqual((status, data["error"]), (403, "admin required: this is one of the site's own nodes"))
        self.assertEqual(await self.listed(HUB), sorted([CANYON, EVENT_1, "2000"]))
        self.assertEqual((await self.change("ada", HUB, "remove", CANYON))[0], 200)

    async def test_callsigns_are_entries_like_nodes(self):
        await self.fill(HUB, "W1AW")
        status, data = await self.change("op", HUB, "add", "n0call", comment="Ada")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["allow"], [{"node": "N0CALL", "comment": "Ada", "desc": ""},
                                         {"node": "W1AW", "comment": "added from ASL Repeater Manager", "desc": ""}])
        self.assertEqual((await self.change("op", HUB, "remove", "N0CALL"))[0], 200)
        self.assertEqual((await self.change("op", HUB, "remove", "W1AW"))[0], 403)  # the last entry
        self.assertEqual((await self.change("op", HUB, "add", "not a call"))[0], 400)

    async def test_denying_a_linked_app_user_saves_it_and_drops_nothing(self):
        self.engine.hub.snapshots[HUB] = {"conns": [{"node": "N0APP"}, {"node": "2000"}]}
        status, data = await self.change("ada", HUB, "add", "N0APP", "deny", disconnect=True)
        self.assertEqual((status, self.sent), (200, []), data)
        self.assertEqual((await self.change("ada", HUB, "add", "2000", "deny", disconnect=True))[0], 200)
        self.assertEqual(self.sent, [(HUB, f"rpt cmd {HUB} ilink 11 2000")])

    async def test_a_repeaters_lists_are_an_admins(self):
        self.engine._demo_access["allowlist", CANYON] = {HUB: "", "2000": ""}  # its demo login takes no list changes
        for action in ("add", "remove"):
            self.assertEqual((await self.change("op", CANYON, action, "2000"))[0], 401)
        self.assertEqual((await self.call("GET", f"/api/access?node={CANYON}", "op"))[0], 401)
        self.assertEqual((await self.call("GET", f"/api/access?node={HUB}", "op"))[0], 200)
        self.assertEqual(await self.listed(CANYON), sorted([HUB, "2000"]))

    async def test_the_deny_list_stays_an_admins(self):
        await self.fill(HUB, "2000", "2001", which="deny")
        for which in ("deny", "denylist", "DENY", "", "other"):
            for action in ("add", "remove"):
                self.assertEqual((await self.change("op", HUB, action, "2001", which))[0], 401, (which, action))
        self.assertEqual(await self.listed(HUB, "deny"), ["2000", "2001"])

    async def test_a_refused_change_is_logged_by_the_list_it_names_in_any_case(self):
        for which in ("deny", "Deny", "DENYLIST"):
            self.assertEqual((await self.change("op", HUB, "add", "2001", which))[0], 401)
        self.assertEqual(self.entries(), [("op", "deny list add", HUB, "refused")] * 3)

    async def test_an_operator_kept_to_some_nodes_changes_only_theirs(self):
        for hub in (HUB, EVENT_1):
            await self.fill(hub, CANYON)
        self.assertEqual((await self.change("kept", EVENT_1, "add", "2000"))[0], 200)
        self.assertEqual((await self.change("kept", HUB, "add", "2000"))[0], 403)
        self.assertEqual(await self.listed(HUB), [CANYON])

    async def test_a_viewer_is_refused(self):
        await self.fill(HUB, CANYON)
        self.assertEqual((await self.change("looker", HUB, "add", "2000"))[0], 401)
        self.assertEqual(await self.listed(HUB), [CANYON])


class StockTests(AccessCase):
    """No roles: both lists are an admin's, as before."""

    nodes = staticmethod(drawer.stock)

    async def test_an_operator_changes_neither_list(self):
        await self.fill("1998", "2000", "2001")
        for which in ("allow", "deny"):
            for action in ("add", "remove"):
                self.assertEqual((await self.change("op", "1998", action, "2001", which))[0], 401)
        self.assertEqual(await self.listed("1998"), ["2000", "2001"])
        self.assertEqual((await self.call("GET", "/api/access?node=1998", "op"))[0], 200)


if __name__ == "__main__":
    unittest.main()
