"""Fork feature (Admin page, #298): who gets what the Admin page's tabs show, and its address."""

import unittest

from aiohttp.test_utils import AioHTTPTestCase
from test_public_limited import STOCK, SiteApp

from asl_rm import node_io
from asl_rm.config import NodeConfig, load_settings
from asl_rm.server import index, system_database, system_info

PUBLIC = ("read", "limited", "none")
ROLES = ("viewer", "operator", "admin")


class AdminPage(SiteApp):
    """The routes the Status and AllStar database tabs ask, and the page itself, for one user per role."""

    first_node: str

    async def get_application(self):
        app = await super().get_application()
        self.engine.settings.demo = True  # so Asterisk's part of the answers comes from the demo, not a connection
        self.engine.node_io = node_io.for_engine(self.engine)
        app.router.add_get("/", index)
        app.router.add_get("/api/system", system_info)
        app.router.add_get("/api/system/database", system_database)
        self.tokens = {"": None, **{role: self.log_in(role) for role in ROLES}}
        return app

    async def test_the_server_information_is_for_admins_only(self):
        for public in PUBLIC:
            for role in ("", "viewer", "operator"):
                status, reply = await self.ask("/api/system", public, self.tokens[role])
                self.assertEqual((status, list(reply)), (401, ["error"]), (public, role))
            status, reply = await self.ask("/api/system", public, self.tokens["admin"])
            self.assertEqual(status, 200)
            for key in ("hostname", "memory", "disks", "addresses", "services", "packages", "asterisk"):
                self.assertIn(key, reply)

    async def test_operators_keep_the_header_figures(self):
        status, reply = await self.ask("/api/health", "limited", self.tokens["operator"])
        self.assertEqual(status, 200)
        self.assertIn("load", reply["host"])

    async def test_the_database_is_for_admins_only_and_names_the_nodes_to_choose_from(self):
        path = f"/api/system/database?node={self.first_node}"
        for role in ("", "viewer", "operator"):
            status, reply = await self.ask(path, "read", self.tokens[role])
            self.assertEqual((status, list(reply)), (401, ["error"]), role)
        status, reply = await self.ask(path, "read", self.tokens["admin"])
        self.assertEqual((status, reply["node"]), (200, self.first_node))
        self.assertTrue(reply["rows"])
        self.assertEqual(reply["nodes"], self.engine.settings.monitored_ids())

    async def test_its_address_gives_everyone_the_one_page_so_a_login_can_come_first(self):
        for public in PUBLIC:
            self.engine.settings.public = public
            for role, token in self.tokens.items():
                cookies = {"Cookie": f"asl-rm={token}"} if token else {}
                pages = []
                for path in ("/", "/?view=admin&tab=status", "/?view=admin&tab=nonsense"):
                    response = await self.client.get(path, headers=cookies)
                    self.assertEqual(response.status, 200, (public, role, path))
                    pages.append(await response.text())
                self.assertEqual(pages, pages[:1] * 3, (public, role))


class HubAdminPageTests(AdminPage, AioHTTPTestCase):
    """A hub network."""

    first_node = "1993"


class NoRolesAdminPageTests(AdminPage, AioHTTPTestCase):
    """A site with no role keys."""

    first_node = "1998"

    def settings(self):
        settings = load_settings(STOCK)
        settings.nodes = [NodeConfig(node=node, host="demo", port=0, user="demo", password="") for node in ("1998", "1999")]
        return settings

    async def test_this_site_has_no_roles(self):
        self.assertFalse(self.engine.settings.has_roles())


if __name__ == "__main__":
    unittest.main()
