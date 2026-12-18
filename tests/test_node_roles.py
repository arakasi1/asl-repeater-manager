"""Node roles, labels and operator tags from nodes.ini, and the display order they bring."""

import logging
import tempfile
import textwrap
import unittest
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase

from smelite.auth import AuthStore
from smelite.config import GroupConfig, NodeConfig, Settings, load_settings
from smelite.monitor import Engine
from smelite.schedule import ScheduleStore
from smelite.server import bootstrap, schedule_get

ROOT = Path(__file__).resolve().parents[1]
HUB_DEMO = ROOT / "config" / "hub-demo" / "smelite.ini"

SMELITE_INI = """\
[server]
demo = yes
data_dir = data
[nodes]
file = nodes.ini
"""


def load_logged(nodes_ini: str):
    """Settings from a throwaway smelite.ini and the given nodes.ini text, plus what loading logged."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "smelite.ini").write_text(SMELITE_INI)
        (folder / "nodes.ini").write_text(textwrap.dedent(nodes_ini))
        messages: list[str] = []
        handler = logging.Handler()
        handler.emit = lambda record: messages.append(record.getMessage())
        logger = logging.getLogger("smelite")
        logger.addHandler(handler)
        try:
            return load_settings(folder / "smelite.ini"), messages
        finally:
            logger.removeHandler(handler)


def load(nodes_ini: str):
    return load_logged(nodes_ini)[0]


NETWORK = """\
[1993]
host = hub.example
role = hub
label = Hub
multinodes = 1994,1995

[1994]
role = hub
label = Event 1

[1995]
label = Event 2
role = hub

[1991]
host = mesa.example
role = repeater
label = Mesa Peak

[1989]
host = partner.example
role = repeater
label = Valley
operator = PTR
control = hub
"""


class NodeRoleConfigTests(unittest.TestCase):
    def test_roles_labels_and_operator_load_for_stanzas(self):
        settings = load(NETWORK)
        hub = settings.node_info("1993")
        self.assertEqual((hub.role, hub.label), ("hub", "Hub"))
        mesa = settings.node_info("1991")
        self.assertEqual((mesa.role, mesa.label, mesa.operator), ("repeater", "Mesa Peak", ""))
        self.assertEqual(mesa.control, "direct")
        partner = settings.node_info("1989")
        self.assertEqual((partner.role, partner.operator, partner.control), ("repeater", "PTR", "hub"))

    def test_multinodes_take_roles_from_their_own_hostless_section(self):
        settings = load(NETWORK)
        event = settings.node_info("1994")
        self.assertEqual((event.role, event.label), ("hub", "Event 1"))
        self.assertEqual(settings.node_info("1995").label, "Event 2")
        # Still one AMI login: the event hubs share the hub's stanza.
        self.assertIs(settings.node_by_id("1994"), settings.node_by_id("1993"))
        self.assertEqual([node.node for node in settings.nodes], ["1993", "1991", "1989"])

    def test_has_roles(self):
        self.assertTrue(load(NETWORK).has_roles())
        self.assertFalse(load("[1998]\nhost = a\nlabel = Demo\n").has_roles())

    def test_unknown_values_are_ignored_with_a_warning(self):
        settings, logged = load_logged("""\
            [1998]
            host = a
            role = room
            control = gate
            [1999]
            label = Orphan
            """)
        info = settings.node_info("1998")
        self.assertEqual((info.role, info.control), ("", "direct"))
        self.assertEqual(settings.monitored_ids(), ["1998"])
        warnings = " ".join(logged)
        for word in ("room", "gate", "1999"):
            self.assertIn(word, warnings)

    def test_the_removed_exclusive_setting_loads_and_no_is_warned_about(self):
        settings, logged = load_logged("""\
            [1990]
            host = a
            role = repeater
            exclusive = no
            [1991]
            host = b
            role = repeater
            exclusive = yes
            """)
        self.assertEqual([settings.node_info(node).role for node in ("1990", "1991")], ["repeater", "repeater"])
        # "yes" is how every node works now, so only "no" is worth a warning.
        self.assertEqual(len(logged), 1, logged)
        self.assertIn("[1990]: ignoring exclusive = no", logged[0])

    def test_frequency_is_free_text_shown_as_written(self):
        settings = load("""\
            [1991]
            host = mesa.example
            role = repeater
            label = Mesa Peak
            frequency =   447.125 MHz\x20\x20
            [1992]
            host = canyon.example
            role = repeater
            label = Canyon Point
            multinodes = 1994
            [1994]
            role = repeater
            frequency = 146.94
            """)
        self.assertEqual(settings.node_info("1991").frequency, "447.125 MHz")
        self.assertEqual(settings.node_info("1994").frequency, "146.94")
        self.assertEqual(settings.node_info("1992").frequency, "")

    def test_an_over_long_frequency_is_ignored_with_a_warning(self):
        settings, logged = load_logged("""\
            [1991]
            host = mesa.example
            role = repeater
            frequency = 146.940 -600 PL 100.0
            """)
        self.assertEqual(settings.node_info("1991").frequency, "")
        self.assertIn("146.940 -600 PL 100.0", " ".join(logged))

    def test_timeout_is_a_whole_number_of_seconds_with_no_default(self):
        settings, logged = load_logged("""\
            [1993]
            host = hub.example
            role = hub
            timeout = 180
            multinodes = 1994, 1995
            [1994]
            timeout = 0240
            [1990]
            host = ridge.example
            timeout =
            """)
        self.assertEqual({node: settings.node_info(node).timeout for node in settings.monitored_ids()},
                         {"1993": 180, "1994": 240, "1995": None, "1990": None})
        self.assertEqual(logged, [])

    def test_any_other_timeout_is_ignored_with_a_warning(self):
        for value in ("0", "-180", "+180", "180.5", "3m", "1_80", "\u0661\u0662", "180 240", "no"):
            settings, logged = load_logged(f"""\
                [1990]
                host = ridge.example
                timeout = {value}
                """)
            self.assertIsNone(settings.node_info("1990").timeout, value)
            self.assertEqual(len(logged), 1, value)
            self.assertIn(f"[1990]: ignoring timeout = {value} ", logged[0])

    def test_tone_is_a_ctcss_tone_or_dcs_code_in_one_form(self):
        settings = load("""\
            [1991]
            host = mesa.example
            role = repeater
            tone = 100
            [1992]
            host = canyon.example
            role = repeater
            tone =  d023\x20
            multinodes = 1994
            [1994]
            role = repeater
            tone = 67.0
            """)
        self.assertEqual(settings.node_info("1991").tone, "100.0")
        self.assertEqual(settings.node_info("1992").tone, "D023")
        self.assertEqual(settings.node_info("1994").tone, "67.0")

    def test_a_bad_tone_is_ignored_with_a_warning(self):
        bad = ("PL 100.0", "100.00", "300.0", "60.0", "D089", "D23", "loud", "\u0661\u0660\u0660", "1\u00b2\u00b3")
        settings, logged = load_logged("".join(
            f"[{1990 + index}]\nhost = r{index}.example\nrole = repeater\ntone = {value}\n"
            for index, value in enumerate(bad)))
        self.assertEqual([settings.node_info(str(1990 + index)).tone for index in range(len(bad))], [""] * len(bad))
        warnings = "\n".join(logged)
        for value in bad:
            self.assertIn(f"tone = {value} ", warnings)

    def test_unknown_node_gets_empty_info(self):
        info = load(NETWORK).node_info("41201")
        self.assertEqual((info.role, info.label, info.operator), ("", "", ""))


class NoRolesConfigTests(unittest.TestCase):
    """A site that sets no roles loads and orders exactly as before."""

    OLD = """\
        [1999]
        host = a
        label = Second
        multinodes = 2500
        [Hubs]
        nodes = 1999,1998
        [1998]
        host = b
        """

    def test_old_config_loads_as_before(self):
        settings, logged = load_logged(self.OLD)
        self.assertEqual(settings.monitored_ids(), ["1999", "2500", "1998"])
        self.assertEqual(settings.node_by_id("1999").label, "Second")
        self.assertEqual(settings.node_info("1999").label, "Second")
        self.assertEqual(settings.node_info("2500").label, "")
        self.assertEqual([group.name for group in settings.groups], ["Hubs"])
        self.assertEqual(logged, [])

    def test_order_stays_numeric_public_first(self):
        self.assertEqual(load(self.OLD).display_order(), ["2500", "1998", "1999"])

    def test_stock_demo_config_has_no_roles(self):
        self.assertFalse(load_settings(ROOT / "config" / "smelite.ini").has_roles())


class DisplayOrderTests(unittest.TestCase):
    def test_order_follows_the_file_when_roles_are_set(self):
        # Each stanza, then the nodes it lists in multinodes, in file order.
        self.assertEqual(load(NETWORK).display_order(), ["1993", "1994", "1995", "1991", "1989"])

    def test_order_key_puts_unknown_nodes_last_in_numeric_order(self):
        settings = load(NETWORK)
        ids = ["41201", "1989", "1993", "1999"]
        self.assertEqual(sorted(ids, key=settings.display_key), ["1993", "1989", "41201", "1999"])


class HubDemoRolesTests(unittest.TestCase):
    def test_hub_demo_carries_roles_for_every_network_node(self):
        settings = load_settings(HUB_DEMO)
        self.assertEqual(settings.display_order(), ["1993", "1994", "1995", "1997", "1988", "1990", "1991", "1992", "1996"])
        self.assertEqual([settings.node_info(node).label for node in ("1993", "1994", "1995", "1997")],
                         ["Hub", "Event 1", "Event 2", "Valley Hub"])
        self.assertEqual({settings.node_info(node).role for node in ("1990", "1991", "1992", "1996")}, {"repeater"})
        self.assertEqual(settings.node_info("1996").operator, "VRA")


@web.middleware
async def no_user(request, handler):
    request["user"] = None
    return await handler(request)


class BootstrapCase(AioHTTPTestCase):
    """/api/bootstrap from a demo engine; subclasses pick the settings."""

    settings = None

    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.auth = AuthStore(Path(self.tmp.name) / "smelite.db")
        settings = self.settings or load_settings(HUB_DEMO)
        app = web.Application(middlewares=[no_user])
        app["engine"] = Engine(settings, auth=self.auth, directory=None)
        app.router.add_get("/api/bootstrap", bootstrap)
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.auth.close()
        self.tmp.cleanup()

    async def boot(self):
        response = await self.client.get("/api/bootstrap")
        self.assertEqual(response.status, 200)
        return await response.json()


class BootstrapTests(BootstrapCase):
    async def test_nodes_come_in_file_order_with_roles(self):
        data = await self.boot()
        self.assertTrue(data["network"])
        self.assertEqual([node["id"] for node in data["nodes"]],
                         ["1993", "1994", "1995", "1997", "1988", "1990", "1991", "1992", "1996"])
        event = next(node for node in data["nodes"] if node["id"] == "1994")
        self.assertEqual((event["role"], event["label"]), ("hub", "Event 1"))
        valley = next(node for node in data["nodes"] if node["id"] == "1996")
        self.assertEqual((valley["role"], valley["label"], valley["operator"]), ("repeater", "Valley", "VRA"))
        self.assertEqual(valley["control"], "hub")
        self.assertNotIn("exclusive", valley)

    async def test_repeaters_frequencies_come_as_written_and_empty_when_unset(self):
        data = await self.boot()
        frequencies = {node["id"]: node["frequency"] for node in data["nodes"]}
        self.assertEqual(frequencies, {"1993": "", "1994": "", "1995": "", "1997": "", "1988": "",
                                       "1990": "147.300", "1991": "448.500", "1992": "", "1996": "146.940"})

    async def test_repeaters_tones_come_with_their_nodes_and_are_absent_when_unset(self):
        data = await self.boot()
        tones = {node["id"]: node["tone"] for node in data["nodes"] if "tone" in node}
        self.assertEqual(tones, {"1990": "100.0", "1996": "123.0"})


class BootstrapWithoutRolesTests(BootstrapCase):
    """No roles: the stock demo's nodes, and numeric order, exactly as before."""

    settings = Settings(demo=True, nodes=[
        NodeConfig(node="1999", host="demo", port=0, user="demo", password="", label="Second demo", extras=["2500"]),
        NodeConfig(node="1998", host="demo", port=0, user="demo", password="", voters=["1998"], label="Demo repeater"),
    ], groups=[GroupConfig(name="Both", nodes=["1999", "1998"])])

    async def test_nodes_stay_in_numeric_order_public_first(self):
        data = await self.boot()
        self.assertFalse(data["network"])
        self.assertEqual([node["id"] for node in data["nodes"]], ["2500", "1998", "1999"])
        self.assertEqual(data["groups"][0]["nodes"], ["1998", "1999"])
        demo_node = next(node for node in data["nodes"] if node["id"] == "1998")
        self.assertEqual(demo_node["label"], "Demo repeater")
        self.assertEqual(demo_node["role"], "")
        self.assertEqual(set(demo_node), {"id", "system", "voters", "extras", "label", "role", "operator", "control",
                                          "key_events", "rx_meter", "frequency"})
        self.assertEqual([node["frequency"] for node in data["nodes"]], ["", "", ""])
        self.assertEqual([node for node in data["nodes"] if "tone" in node], [])


class ScheduleNodeOrderTests(AioHTTPTestCase):
    """The Schedule dialog's node picker follows the same order as the page."""

    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        folder = Path(self.tmp.name)
        self.auth = AuthStore(folder / "smelite.db")
        self.auth.create_user("ada", "long-password", "admin")
        self.store = ScheduleStore(folder / "schedule.db")
        user = self.auth.get_user("ada")

        @web.middleware
        async def admin(request, handler):
            request["user"] = user
            return await handler(request)

        app = web.Application(middlewares=[admin])
        app["engine"] = Engine(load_settings(HUB_DEMO), auth=self.auth, directory=None, schedule=self.store)
        app.router.add_get("/api/schedule", schedule_get)
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.auth.close()
        self.store.close()
        self.tmp.cleanup()

    async def test_schedule_lists_nodes_in_file_order(self):
        response = await self.client.get("/api/schedule")
        self.assertEqual(response.status, 200)
        data = await response.json()
        self.assertEqual(data["nodes"], ["1993", "1994", "1995", "1997", "1988", "1990", "1991", "1992", "1996"])


if __name__ == "__main__":
    unittest.main()
