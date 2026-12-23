"""Fork feature (Admin page's Users tab, arakasi1/sm-elite#307): the accounts, with each one's last login."""

import time
import unittest

from aiohttp.test_utils import AioHTTPTestCase
from test_public_limited import STOCK, SiteApp

from smelite.actions import FAILED, ActionLog
from smelite.config import NodeConfig, load_settings
from smelite.server import login, users_create, users_delete, users_list, users_update

DAY = 86400


class UsersTab(SiteApp):
    """The routes the Users tab asks, on a real site with a real action log."""

    nodes: list[str]  # as the page lists them

    async def get_application(self):
        app = await super().get_application()
        self.engine.actions = ActionLog(self.engine.settings.data_dir / "actions.db", keep_days=30)
        self.log = self.engine.actions
        app.router.add_post("/api/login", login)
        app.router.add_get("/api/users", users_list)
        app.router.add_post("/api/users", users_create)
        app.router.add_post("/api/users/{name}", users_update)
        app.router.add_delete("/api/users/{name}", users_delete)
        self.tokens = {"": None, **{role: self.log_in(role) for role in ("viewer", "operator", "admin")}}
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.log.close()

    async def send(self, method, path, who="admin", **body):
        cookies = {"Cookie": f"smelite={self.tokens[who]}"} if self.tokens[who] else {}
        response = await self.client.request(method, path, headers=cookies, json=body)
        self.client.session.cookie_jar.clear()  # a login's cookie would go before the ones given here
        return response.status, await response.json()

    async def users(self):
        status, reply = await self.ask("/api/users", "read", self.tokens["admin"])
        self.assertEqual(status, 200)
        return {user["name"]: user for user in reply["users"]}

    async def test_a_login_shows_as_the_accounts_last_one(self):
        self.auth.create_user("n0xxx", "long-password", "operator")
        before = time.time()
        # Typed in capitals, it is still that account's.
        self.assertEqual((await self.send("POST", "/api/login", "", username="N0XXX", password="long-password"))[0], 200)
        users = await self.users()
        self.assertTrue(before <= users["n0xxx"]["last_login"] <= time.time())
        self.assertIsNone(users["viewer"]["last_login"])

    async def test_the_latest_of_several_logins_counts_and_a_refused_one_does_not(self):
        now = time.time()
        for days in (3, 9, 5):
            self.log.add("operator", "log in", now=now - days * DAY)
        self.log.add("operator", "login failed", result=FAILED, now=now - DAY)
        self.log.add("operator", "connect", node="1993", now=now - 60)
        self.log.add("viewer", "login failed", result=FAILED, now=now - DAY)
        users = await self.users()
        self.assertEqual(users["operator"]["last_login"], now - 3 * DAY)
        self.assertIsNone(users["viewer"]["last_login"])

    async def test_an_account_added_again_does_not_take_over_the_old_ones_login(self):
        self.log.add("old", "log in", now=time.time() - 3 * DAY)
        added = {"username": "old", "password": "long-password", "role": "viewer"}
        self.assertEqual((await self.send("POST", "/api/users", **added))[0], 200)
        self.assertIsNone((await self.users())["old"]["last_login"])
        self.assertEqual((await self.send("POST", "/api/login", "", username="old", password="long-password"))[0], 200)
        self.assertIsNotNone((await self.users())["old"]["last_login"])

    async def test_it_says_how_many_days_the_log_keeps(self):
        _, reply = await self.ask("/api/users", "read", self.tokens["admin"])
        self.assertEqual(reply["login_days"], 30)

    async def test_with_the_action_log_off_nothing_is_said_of_logins(self):
        self.engine.actions = None
        status, reply = await self.ask("/api/users", "read", self.tokens["admin"])
        self.assertEqual((status, reply["users"][0]), (200, {"name": "admin", "role": "admin", "nodes": None}))
        self.assertNotIn("login_days", reply)

    async def test_the_nodes_to_tick_come_with_it_and_a_limit_keeps_one_the_site_no_longer_has(self):
        status, _ = await self.send("POST", "/api/users/operator", role="operator", nodes=[self.nodes[0], "1959"])
        self.assertEqual(status, 200)
        _, reply = await self.ask("/api/users", "read", self.tokens["admin"])
        self.assertEqual(reply["nodes"], self.nodes)
        self.assertEqual((await self.users())["operator"]["nodes"], [self.nodes[0], "1959"])

    async def test_the_accounts_are_for_admins_only(self):
        for public in ("read", "limited", "none"):
            for role in ("", "viewer", "operator"):
                status, reply = await self.ask("/api/users", public, self.tokens[role])
                self.assertEqual((status, list(reply)), (401, ["error"]), (public, role))
        for role in ("", "viewer", "operator"):
            for method, path in (("POST", "/api/users"), ("POST", "/api/users/viewer"), ("DELETE", "/api/users/viewer")):
                status, _ = await self.send(method, path, role, username="more", password="long-password", role="admin")
                self.assertEqual(status, 401, (method, path, role))
        self.assertEqual({name: user["role"] for name, user in (await self.users()).items()},
                         {"admin": "admin", "operator": "operator", "viewer": "viewer"})

    async def test_the_last_admin_stays(self):
        self.assertEqual((await self.send("DELETE", "/api/users/admin"))[0], 400)
        self.assertEqual((await self.send("POST", "/api/users/admin", role="viewer"))[0], 400)
        self.assertEqual((await self.users())["admin"]["role"], "admin")


class HubUsersTabTests(UsersTab, AioHTTPTestCase):
    """A hub network."""

    def setUp(self):
        super().setUp()
        self.nodes = self.settings().display_order()


class NoRolesUsersTabTests(UsersTab, AioHTTPTestCase):
    """A site with no role keys."""

    nodes = ["1998", "1999"]

    def settings(self):
        settings = load_settings(STOCK)
        settings.nodes = [NodeConfig(node=node, host="demo", port=0, user="demo", password="") for node in ("1999", "1998")]
        return settings

    async def test_this_site_has_no_roles(self):
        self.assertFalse(self.engine.settings.has_roles())


if __name__ == "__main__":
    unittest.main()
