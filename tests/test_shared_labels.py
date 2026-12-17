"""Our nodes that share a label are told apart by a suffix (fork feature, arakasi1/sm-elite#168), from nodes.ini to the
startup data and the messages the server writes."""

import tempfile
import unittest
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from test_node_roles import load, no_user

from smelite.auth import AuthStore
from smelite.link_alerts import AFTER, AlertWords, LinkForm
from smelite.monitor import Engine
from smelite.server import bootstrap
from smelite.wording import NodeWords


def node(number: str, label: str, *keys: str, role: str = "repeater") -> str:
    """A nodes.ini stanza."""
    return "\n".join([f"[{number}]", "host = node.example", f"label = {label}", *([f"role = {role}"] if role else []), *keys, ""])


class SharedLabelCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.auth = AuthStore(Path(tmp.name) / "smelite.db")
        self.addCleanup(self.auth.close)

    def engine(self, *nodes, site_tag=""):
        settings = load("\n".join(nodes))
        settings.site_tag = site_tag
        return Engine(settings, auth=self.auth, directory=None)

    async def served(self, *nodes, **more):
        """The startup data's nodes."""
        app = web.Application(middlewares=[no_user])
        app["engine"] = self.engine(*nodes, **more)
        app.router.add_get("/api/bootstrap", bootstrap)
        async with TestClient(TestServer(app)) as client:
            return (await (await client.get("/api/bootstrap")).json())["nodes"]

    async def display(self, *nodes, **more):
        """Each node's display label, for those that have one."""
        return {item["id"]: item["display_label"] for item in await self.served(*nodes, **more) if "display_label" in item}


class StartupDataTests(SharedLabelCase):
    async def test_nodes_that_share_a_label_get_their_short_frequency(self):
        nodes = await self.served(node("1990", "Ridge Hill", "frequency = 146.940"), node("1991", "Mesa Peak", "frequency = 448.500"),
                                  node("1996", "Ridge Hill", "frequency = 444.750"))
        self.assertEqual([(item["id"], item["label"], item.get("display_label")) for item in nodes],
                         [("1990", "Ridge Hill", "Ridge Hill .94"), ("1991", "Mesa Peak", None), ("1996", "Ridge Hill", "Ridge Hill .75")])

    async def test_only_those_with_the_same_short_frequency_get_the_whole_one(self):
        self.assertEqual(await self.display(node("1990", "Ridge Hill", "frequency = 147.750"), node("1991", "Ridge Hill", "frequency = 448.500"),
                                            node("1996", "Ridge Hill", "frequency = 444.750")),
                         {"1990": "Ridge Hill 147.75", "1991": "Ridge Hill .5", "1996": "Ridge Hill 444.75"})

    async def test_case_and_spacing_do_not_make_a_label_another_one_and_each_is_shown_as_written(self):
        self.assertEqual(await self.display(node("1990", "Ridge Hill", "frequency = 146.940"), node("1996", "ridge  hill", "frequency = 444.750"),
                                            node("1991", "RidgeHill", "frequency = 147.120")),
                         {"1990": "Ridge Hill .94", "1996": "ridge  hill .75", "1991": "RidgeHill .12"})

    async def test_the_frequency_is_the_first_decimal_number_in_the_text(self):
        self.assertEqual(await self.display(node("1990", "Ridge Hill", "frequency = 146 / 146.940"),
                                            node("1996", "Ridge Hill", "frequency = 444.750 MHz")),
                         {"1990": "Ridge Hill .94", "1996": "Ridge Hill .75"})

    async def test_a_frequency_with_only_zeros_after_its_point_gives_its_whole_number(self):
        self.assertEqual(await self.display(node("1990", "Ridge Hill", "frequency = 147.000"), node("1996", "Ridge Hill", "frequency = 444.750")),
                         {"1990": "Ridge Hill 147", "1996": "Ridge Hill .75"})

    async def test_a_node_without_a_usable_frequency_gets_its_tag_and_one_without_a_tag_its_number(self):
        # "446" has no decimal to go by. The site's tag is for its own hubs and repeaters, so 1994 has none.
        self.assertEqual(await self.display(node("1990", "Ridge Hill", "frequency = 446"), node("1996", "Ridge Hill", "operator = VRA"),
                                            node("1994", "Ridge Hill", role=""), node("1991", "Ridge Hill", "frequency = 448.500"), site_tag="HDC"),
                         {"1990": "Ridge Hill · HDC", "1996": "Ridge Hill · VRA", "1994": "Ridge Hill · 1994", "1991": "Ridge Hill .5"})
        self.assertEqual(await self.display(node("1990", "Ridge Hill"), node("1996", "Ridge Hill", "operator = VRA")),
                         {"1990": "Ridge Hill · 1990", "1996": "Ridge Hill · VRA"})

    async def test_two_with_the_same_tag_get_their_numbers(self):
        self.assertEqual(await self.display(node("1990", "Ridge Hill"), node("1991", "Ridge Hill"), node("1996", "Ridge Hill", "operator = VRA"),
                                            site_tag="HDC"),
                         {"1990": "Ridge Hill · 1990", "1991": "Ridge Hill · 1991", "1996": "Ridge Hill · VRA"})

    async def test_two_on_the_same_frequency_get_their_tags(self):
        self.assertEqual(await self.display(node("1990", "Ridge Hill", "frequency = 146.940"),
                                            node("1996", "Ridge Hill", "frequency = 146.94", "operator = VRA"), site_tag="HDC"),
                         {"1990": "Ridge Hill · HDC", "1996": "Ridge Hill · VRA"})

    async def test_a_suffixed_label_never_reads_like_another_nodes_own(self):
        self.assertEqual(await self.display(node("1990", "Ridge Hill", "frequency = 146.940"), node("1991", "Ridge Hill", "frequency = 444.750"),
                                            node("1992", "Ridge Hill .94")),
                         {"1990": "Ridge Hill 146.94", "1991": "Ridge Hill .75"})

    async def test_hubs_and_multinodes_count_too(self):
        self.assertEqual(await self.display(node("1993", "Valley", "multinodes = 1997", role="hub"),
                                            "[1997]\nrole = hub\nlabel = Valley\noperator = VRA\n", node("1996", "Valley", "frequency = 146.940")),
                         {"1993": "Valley · 1993", "1997": "Valley · VRA", "1996": "Valley .94"})

    async def test_nodes_without_a_label_share_nothing(self):
        self.assertEqual(await self.display(node("1990", "", "frequency = 146.940"), node("1991", "", "frequency = 444.750")), {})

    async def test_a_site_with_no_roles_shows_its_labels_as_written(self):
        nodes = await self.served(node("1998", "Demo repeater", "frequency = 146.940", role=""),
                                  node("1999", "Demo repeater", "frequency = 444.750", role=""))
        self.assertEqual([item["label"] for item in nodes], ["Demo repeater"] * 2)
        self.assertEqual([item for item in nodes if "display_label" in item], [])


class MessageTests(SharedLabelCase):
    """What the server writes about nodes: the network actions' answers and questions, and the action log's details."""

    RIDGES = [node("1993", "Hub", role="hub"), node("1990", "Ridge Hill", "frequency = 146.940"),
              node("1996", "Ridge Hill", "frequency = 444.750", "operator = VRA"), node("1991", "Mesa Peak", "frequency = 448.500")]

    def test_messages_name_nodes_as_the_page_does(self):
        verbs = self.engine(*self.RIDGES).verbs
        self.assertEqual([verbs.name(number) for number in ("1990", "1996", "1991", "1993", "1981")],
                         ["Ridge Hill .94", "Ridge Hill .75", "Mesa Peak", "Hub", "1981"])

    def test_what_is_spoken_on_the_air_keeps_the_label_alone(self):
        verbs = self.engine(*self.RIDGES).verbs
        words = AlertWords(NodeWords({}, verbs.name), verbs, 300)
        self.assertEqual(words.standard(AFTER, LinkForm("Net", "1993", "1996", "19:45"))[0], "Net has ended here. Hub is no longer linked to Ridge Hill.")


if __name__ == "__main__":
    unittest.main()
