"""Fork feature (History page, arakasi1/sm-elite#302): who gets what its Connections and Action log tabs show.

The page offers Connections by the startup data and the Action log by the role, so both have to agree with what the
server answers. The filters and CSVs themselves are tested in test_sessions.py and test_actions.py.
"""

import csv
import io
import time
import unittest

from aiohttp.test_utils import AioHTTPTestCase
from test_public_limited import STOCK, HistoryApp

from smelite.actions import ActionLog
from smelite.config import NodeConfig, load_settings
from smelite.server import actions_csv, actions_list, index

PUBLIC = ("read", "limited", "none")
ROLES = ("viewer", "operator", "admin")
ADDRESS = "192.0.2.77"


class HistoryPage(HistoryApp):
    """The routes the two tabs ask, and the page itself, for one user per role."""

    first_node: str
    drop_reason: str  # the CSV column a site with an open hub has besides

    async def get_application(self):
        app = await super().get_application()
        self.engine.actions = ActionLog(self.engine.settings.data_dir / "actions.db")
        app.router.add_get("/", index)
        app.router.add_get("/api/actions", actions_list)
        app.router.add_get("/api/actions.csv", actions_csv)
        self.tokens = {"": None, **{role: self.log_in(role) for role in ROLES}}
        self.engine.actions.add("admin", "connect", node=self.first_node, target="1950", peer=ADDRESS)
        now = time.time()
        self.store.insert(self.first_node, "1950", "N0NET", ADDRESS, "visitor", "IN", now - 60, now)
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.engine.actions.close()

    def everyone(self):
        return [(public, role) for public in PUBLIC for role in self.tokens]

    async def test_connections_is_offered_to_exactly_those_the_server_answers(self):
        for public, role in self.everyone():
            _, boot = await self.ask("/api/bootstrap", public, self.tokens[role])
            # With none, someone not logged in is asked to log in before anything is offered.
            offered = boot["sessions"] and (role != "" or public != "none")
            self.assertEqual(offered, role != "" or public == "read", (public, role))
            for path in ("/api/sessions?hours=24", "/api/sessions.csv?hours=24"):
                status, text = await self.call("GET", path, None, public, self.tokens[role])
                self.assertEqual(status, 200 if offered else 401, (public, role, path))
                self.assertEqual(ADDRESS in text, role in ("operator", "admin"), (public, role, path))

    async def test_with_connection_history_off_it_is_offered_to_nobody(self):
        self.engine.sessions = None
        for public, role in self.everyone():
            _, boot = await self.ask("/api/bootstrap", public, self.tokens[role])
            self.assertIs(boot["sessions"], False, (public, role))

    async def test_the_action_log_is_for_operators_and_admins_and_its_addresses_for_admins(self):
        for public, role in self.everyone():
            for path in ("/api/actions?hours=24", "/api/actions.csv?hours=24"):
                status, text = await self.call("GET", path, None, public, self.tokens[role])
                self.assertEqual(status, 200 if role in ("operator", "admin") else 401, (public, role, path))
                self.assertEqual(ADDRESS in text, role == "admin", (public, role, path))

    async def test_both_csvs_have_the_columns_spreadsheets_know(self):
        known = {
            "/api/sessions.csv": f"connected,disconnected,seconds,on,node,description,class,direction,keyups,talk_seconds,{self.drop_reason}ip,isp",
            "/api/actions.csv": "time,user,action,result,node,target,detail,from",
        }
        for path, columns in known.items():
            _, text = await self.call("GET", path, None, "read", self.tokens["admin"])
            self.assertEqual(next(csv.reader(io.StringIO(text))), columns.split(","), path)

    async def test_its_address_gives_everyone_the_one_page_so_a_login_can_come_first(self):
        for public, role in self.everyone():
            pages = [await self.call("GET", path, None, public, self.tokens[role])
                     for path in ("/", "/?view=history", f"/?view=history&tab=actions&hours=168&node={self.first_node}")]
            self.assertEqual(pages[0][0], 200)
            self.assertEqual(pages, pages[:1] * 3, (public, role))

    async def test_the_page_links_to_it_in_place_of_the_connections_button(self):
        _, page = await self.call("GET", "/", None, "read")
        self.assertIn('href="?view=history"', page)
        self.assertNotIn("sessions-btn", page)


class HubHistoryPageTests(HistoryPage, AioHTTPTestCase):
    """A hub network."""

    first_node = "1993"
    drop_reason = "drop_reason,"


class NoRolesHistoryPageTests(HistoryPage, AioHTTPTestCase):
    """A site with no role keys."""

    first_node = "1998"
    drop_reason = ""

    def settings(self):
        settings = load_settings(STOCK)
        settings.nodes = [NodeConfig(node=node, host="demo", port=0, user="demo", password="") for node in ("1998", "1999")]
        return settings

    async def test_this_site_has_no_roles(self):
        self.assertFalse(self.engine.settings.has_roles())


if __name__ == "__main__":
    unittest.main()
