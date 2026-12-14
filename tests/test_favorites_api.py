"""The favorites HTTP API and the file on disk, through the real middlewares (fork feature, spec #127)."""

import errno
import tempfile
from pathlib import Path
from unittest import mock

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase

from smelite.actions import ActionLog
from smelite.astdb import NodeDirectory
from smelite.auth import AuthStore
from smelite.config import load_settings
from smelite.monitor import Engine
from smelite.favorites import parse_favorites
from smelite.server import favorites_add, favorites_delete, favorites_edit, favorites_get, guard

STOCK = Path(__file__).resolve().parent.parent / "config" / "smelite.ini"
HUB_DEMO = Path(__file__).resolve().parent.parent / "config" / "hub-demo" / "smelite.ini"
FILE_TEXT = """\
; a comment the server keeps on a read
[general]
label[] = "Net hub"
cmd[] = "rpt cmd %node% ilink 3 27339"
"""


class FavoritesApp(AioHTTPTestCase):
    """The stock demo's config (no roles), as a real site, with an action log and a favorites folder."""

    CONFIG = STOCK

    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        data = Path(self.tmp.name)
        settings = load_settings(self.CONFIG)
        settings.demo = False
        settings.data_dir = data
        settings.sessions_enabled = False
        settings.favorites_dir = data / "favorites"
        self.folder = settings.favorites_dir
        self.folder.mkdir()
        self.path = self.folder / "favorites.ini"
        self.path.write_text(FILE_TEXT, encoding="utf-8")
        self.auth = AuthStore(data / "smelite.db")
        self.log = ActionLog(data / "actions.db")
        self.engine = Engine(
            settings, auth=self.auth, actions=self.log,
            directory=NodeDirectory(data / "astdb.txt", data / "private.txt", "", 15),
        )
        app = web.Application(middlewares=[guard])
        app["engine"] = self.engine
        app.router.add_get("/api/favorites", favorites_get)
        app.router.add_post("/api/favorites", favorites_add)
        app.router.add_delete("/api/favorites", favorites_delete)
        app.router.add_patch("/api/favorites", favorites_edit)
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.auth.close()
        self.log.close()
        self.tmp.cleanup()

    def log_in(self, role, name=None, nodes=None):
        name = name or role
        self.auth.create_user(name, "long-password", role, nodes)
        return self.auth.create_session(self.auth.get_user(name))

    async def call(self, method, body=None, token=None, file="favorites.ini"):
        headers = {"Cookie": f"smelite={token}"} if token else {}
        if method == "GET":
            response = await self.client.get(f"/api/favorites?file={file}", headers=headers)
        else:
            response = await self.client.request(method, "/api/favorites", json=body, headers=headers)
        return response.status, await response.json()

    async def version(self, token=None):
        status, reply = await self.call("GET", token=token)
        self.assertEqual(status, 200, reply)
        return reply["version"]


class FavoritesVersionTests(FavoritesApp):
    """arakasi1/sm-elite#130: a change made from an old copy of the file is refused, never written."""

    async def test_get_returns_a_version_that_follows_the_files_text(self):
        token = self.log_in("viewer")
        first = await self.version(token)
        self.assertTrue(first)
        self.assertEqual(await self.version(token), first)
        # A comment changes no favorite, but it is a change someone made to the file.
        self.path.write_text("; edited in a shell\n" + FILE_TEXT, encoding="utf-8")
        self.assertNotEqual(await self.version(token), first)

    async def test_add_and_remove_with_the_current_version_work_as_before(self):
        token = self.log_in("operator")
        self.assertFalse(self.engine.settings.has_roles())  # a site with no role keys
        status, reply = await self.call("POST", {"file": "favorites.ini", "node": "28404", "label": "Neighbour",
                                                 "version": await self.version(token)}, token)
        self.assertEqual((status, reply), (200, {"ok": True}))
        self.assertIn("ilink 3 28404", self.path.read_text(encoding="utf-8"))
        status, _ = await self.call("DELETE", {"file": "favorites.ini", "node": "27339", "version": await self.version(token)}, token)
        self.assertEqual(status, 200)
        text = self.path.read_text(encoding="utf-8")
        self.assertNotIn("27339", text)
        self.assertIn("28404", text)
        done = [(row["action"], row["target"], row["detail"], row["result"]) for row in reversed(self.log.recent())]
        self.assertEqual(done, [
            ("add favorite", "28404", "favorites.ini", "done"),
            ("remove favorite", "27339", "favorites.ini", "done"),
        ])

    async def test_old_version_is_refused_and_changes_nothing(self):
        token = self.log_in("operator")
        loaded = await self.version(token)
        status, _ = await self.call("POST", {"file": "favorites.ini", "node": "28404", "version": loaded}, token)
        self.assertEqual(status, 200)
        # A second change from the same, now old, copy of the file.
        before = self.path.read_bytes()
        for method, body in (
            ("POST", {"file": "favorites.ini", "node": "42235", "version": loaded}),
            ("DELETE", {"file": "favorites.ini", "node": "27339", "version": loaded}),
        ):
            status, reply = await self.call(method, body, token)
            self.assertEqual(status, 409, method)
            self.assertIn("changed", reply["error"])
            self.assertEqual(self.path.read_bytes(), before, method)
        refused = [(row["action"], row["result"]) for row in reversed(self.log.recent()) if row["result"] != "done"]
        self.assertEqual(refused, [("add favorite", "refused"), ("remove favorite", "refused")])

    async def test_an_edit_straight_to_the_file_after_loading_is_refused(self):
        token = self.log_in("admin")
        loaded = await self.version(token)
        self.path.write_text(FILE_TEXT + 'label[] = "Added in a shell"\ncmd[] = "rpt cmd %node% ilink 3 42235"\n', encoding="utf-8")
        before = self.path.read_bytes()
        status, _ = await self.call("DELETE", {"file": "favorites.ini", "node": "27339", "version": loaded}, token)
        self.assertEqual(status, 409)
        status, _ = await self.call("POST", {"file": "favorites.ini", "node": "28404", "version": loaded}, token)
        self.assertEqual(status, 409)
        self.assertEqual(self.path.read_bytes(), before)
        # Loading again picks up the edit and lets the change through.
        status, _ = await self.call("POST", {"file": "favorites.ini", "node": "28404", "version": await self.version(token)}, token)
        self.assertEqual(status, 200)
        self.assertIn("Added in a shell", self.path.read_text(encoding="utf-8"))

    async def test_a_change_without_a_version_is_refused_unless_it_starts_the_file(self):
        token = self.log_in("operator")
        status, _ = await self.call("POST", {"file": "favorites.ini", "node": "28404"}, token)
        self.assertEqual(status, 409)
        status, _ = await self.call("DELETE", {"file": "favorites.ini", "node": "27339"}, token)
        self.assertEqual(status, 409)
        # No file yet (the page could load no version): the first favorite starts one.
        status, _ = await self.call("POST", {"file": "favorites-net.ini", "node": "28404"}, token)
        self.assertEqual(status, 200)
        self.assertIn("ilink 3 28404", (self.folder / "favorites-net.ini").read_text(encoding="utf-8"))
        status, _ = await self.call("POST", {"file": "favorites-new.ini", "node": "28404", "version": "an old version"}, token)
        self.assertEqual(status, 409)
        self.assertFalse((self.folder / "favorites-new.ini").exists())

    async def test_viewers_and_visitors_still_may_not_change_the_list(self):
        viewer = self.log_in("viewer")
        current = await self.version(viewer)
        before = self.path.read_bytes()
        for token in (viewer, None):
            for version in (current, "an old version"):
                for method, body in (
                    ("POST", {"file": "favorites.ini", "node": "28404", "version": version}),
                    ("DELETE", {"file": "favorites.ini", "node": "27339", "version": version}),
                ):
                    status, reply = await self.call(method, body, token)
                    self.assertEqual((status, reply), (401, {"error": "operator required"}), (method, token, version))
        self.assertEqual(self.path.read_bytes(), before)


# A Supermon-format file with Headings, a command that isn't a link, commands holding quotes, and a node section
# with plain keys. Every command here must come back exactly as written after any edit.
EDIT_TEXT = """\
; kept by hand
[general]
label[] = "Nets"
cmd[] = ""
label[] = "Net hub"
cmd[] = "rpt cmd %node% ilink 3 27339"
label[] = "Say time"
cmd[] = 'rpt localplay %node% "time of day"'
label[] = "Neighbour"
cmd[] = "rpt cmd %node% ilink 3 28404 ; it's \\"ours\\""

[1998]
label = "Local net"
cmd = "rpt cmd %node% ilink 3 42235"
"""
COMMANDS = [
    ("general", ""),
    ("general", "rpt cmd %node% ilink 3 27339"),
    ("general", 'rpt localplay %node% "time of day"'),
    ("general", 'rpt cmd %node% ilink 3 28404 ; it\'s \\"ours\\"'),
    ("1998", "rpt cmd %node% ilink 3 42235"),
]


class FavoritesEditTests(FavoritesApp):
    """arakasi1/sm-elite#131: Edit list's rename, move, Add heading and remove, on a site without roles."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.path.write_text(EDIT_TEXT, encoding="utf-8")

    def entries(self):
        return [(item.section, item.label, item.cmd) for item in parse_favorites(self.path.read_text(encoding="utf-8"))]

    def labels(self, section="general"):
        return [label for where, label, _ in self.entries() if where == section]

    def commands(self):
        return sorted((section, cmd) for section, _, cmd in self.entries())

    def logged(self):
        return [(row["action"], row["target"], row["detail"], row["result"]) for row in reversed(self.log.recent())]

    async def edit(self, token, **body):
        return await self.call("PATCH", {"file": "favorites.ini", "version": await self.version(token), **body}, token)

    async def test_rename_changes_the_label_only_and_keeps_its_place(self):
        token = self.log_in("operator")
        self.assertFalse(self.engine.settings.has_roles())  # a site with no role keys
        status, reply = await self.edit(token, section="general", at=1, label="Net hub (evenings)")
        self.assertEqual((status, reply), (200, {"ok": True}))
        self.assertEqual(self.labels(), ["Nets", "Net hub (evenings)", "Say time", "Neighbour"])
        self.assertEqual(self.commands(), sorted(COMMANDS))
        # A Heading, a command that isn't a link and a node section's single entry rename the same way.
        for section, at, label in (("general", 0, "Nets and hubs"), ("general", 2, "Time"), ("1998", 0, "Our net")):
            status, _ = await self.edit(token, section=section, at=at, label=label)
            self.assertEqual(status, 200, label)
        self.assertEqual(self.labels(), ["Nets and hubs", "Net hub (evenings)", "Time", "Neighbour"])
        self.assertEqual(self.labels("1998"), ["Our net"])
        self.assertEqual(self.commands(), sorted(COMMANDS))
        self.assertEqual(self.logged(), [
            ("edit favorite", "27339", "favorites.ini", "done"),
            ("edit favorite", "Nets", "favorites.ini", "done"),
            ("edit favorite", "Say time", "favorites.ini", "done"),
            ("edit favorite", "42235", "favorites.ini", "done"),
        ])

    async def test_commands_and_the_node_section_come_back_as_they_were(self):
        token = self.log_in("operator")
        status, _ = await self.edit(token, section="general", at=3, label="Neighbour")
        self.assertEqual(status, 200)
        self.assertEqual(self.commands(), sorted(COMMANDS))
        text = self.path.read_text(encoding="utf-8")
        # The node section keeps its plain Supermon keys; general keeps label[] / cmd[].
        self.assertIn('[1998]\nlabel = "Local net"\ncmd = "rpt cmd %node% ilink 3 42235"\n', text)
        self.assertIn('label[] = "Nets"\ncmd[] = ""\n', text)
        # A command without a double quote is written as before.
        self.assertIn('cmd[] = "rpt cmd %node% ilink 3 27339"\n', text)

    async def test_a_label_is_one_line_and_never_empty(self):
        token = self.log_in("operator")
        before = self.path.read_bytes()
        for label in ("", "   "):
            status, _ = await self.edit(token, section="general", at=1, label=label)
            self.assertEqual(status, 400, repr(label))
        self.assertEqual(self.path.read_bytes(), before)
        # A label can't smuggle in a command line of its own.
        status, _ = await self.edit(token, section="general", at=1, label='Hub\ncmd[] = "rpt cmd %node% ilink 3 1"')
        self.assertEqual(status, 200)
        self.assertEqual(self.commands(), sorted(COMMANDS))
        self.assertEqual(len(self.entries()), len(COMMANDS))

    async def test_move_up_and_down_within_the_section(self):
        token = self.log_in("operator")
        status, _ = await self.edit(token, section="general", at=3, move="up")
        self.assertEqual(status, 200)
        self.assertEqual(self.labels(), ["Nets", "Net hub", "Neighbour", "Say time"])
        status, _ = await self.edit(token, section="general", at=0, move="down")
        self.assertEqual(status, 200)
        self.assertEqual(self.labels(), ["Net hub", "Nets", "Neighbour", "Say time"])
        self.assertEqual(self.commands(), sorted(COMMANDS))
        self.assertEqual(self.logged(), [
            ("move favorite", "28404", "favorites.ini", "done"),
            ("move favorite", "Nets", "favorites.ini", "done"),
        ])

    async def test_a_move_at_the_sections_end_changes_nothing(self):
        token = self.log_in("operator")
        before = self.path.read_bytes()
        # Up from the top, down from the bottom of general (never into [1998]), and either way in a one-entry section.
        for section, at, move in (("general", 0, "up"), ("general", 3, "down"), ("1998", 0, "up"), ("1998", 0, "down")):
            status, _ = await self.edit(token, section=section, at=at, move=move)
            self.assertEqual(status, 200, (section, at, move))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.logged(), [])

    async def test_add_heading_writes_an_empty_command_at_the_end_of_general(self):
        token = self.log_in("operator")
        status, reply = await self.call("POST", {"file": "favorites.ini", "heading": "Linked systems",
                                                 "version": await self.version(token)}, token)
        self.assertEqual((status, reply), (200, {"ok": True}))
        self.assertEqual(self.labels(), ["Nets", "Net hub", "Say time", "Neighbour", "Linked systems"])
        self.assertIn('label[] = "Linked systems"\ncmd[] = ""\n', self.path.read_text(encoding="utf-8"))
        self.assertEqual(self.commands(), sorted(COMMANDS + [("general", "")]))
        _, listed = await self.call("GET", token=token)
        self.assertEqual(listed["items"][4]["label"], "Linked systems")
        self.assertTrue(listed["items"][4]["header"])
        self.assertEqual(self.logged(), [("add heading", "Linked systems", "favorites.ini", "done")])

    async def test_add_heading_needs_a_label(self):
        token = self.log_in("operator")
        before = self.path.read_bytes()
        for body in ({"heading": ""}, {"heading": "   "}):
            status, _ = await self.call("POST", {"file": "favorites.ini", "version": await self.version(token), **body}, token)
            self.assertEqual(status, 400, body)
        self.assertEqual(self.path.read_bytes(), before)

    async def test_remove_by_place_takes_a_heading_or_one_entry(self):
        token = self.log_in("operator")
        status, _ = await self.call("DELETE", {"file": "favorites.ini", "section": "general", "at": 0,
                                               "version": await self.version(token)}, token)
        self.assertEqual(status, 200)
        self.assertEqual(self.labels(), ["Net hub", "Say time", "Neighbour"])
        status, _ = await self.call("DELETE", {"file": "favorites.ini", "section": "1998", "at": 0,
                                               "version": await self.version(token)}, token)
        self.assertEqual(status, 200)
        self.assertEqual(self.labels("1998"), [])
        self.assertNotIn("[1998]", self.path.read_text(encoding="utf-8"))
        self.assertEqual(self.commands(), sorted(COMMANDS[1:4]))
        self.assertEqual(self.logged(), [
            ("remove favorite", "Nets", "favorites.ini", "done"),
            ("remove favorite", "42235", "favorites.ini", "done"),
        ])

    async def test_an_entry_that_isnt_there_is_refused(self):
        token = self.log_in("operator")
        before = self.path.read_bytes()
        for body in ({"section": "general", "at": 4, "label": "x"}, {"section": "1999", "at": 0, "label": "x"},
                     {"section": "general", "at": -1, "move": "up"}, {"section": "general", "at": "1", "label": "x"},
                     {"section": "general", "at": 1, "move": "sideways"}, {"section": "general", "at": 1}):
            status, _ = await self.edit(token, **body)
            self.assertEqual(status, 400, body)
        status, _ = await self.call("DELETE", {"file": "favorites.ini", "section": "general", "at": 9,
                                               "version": await self.version(token)}, token)
        self.assertEqual(status, 400)
        self.assertEqual(self.path.read_bytes(), before)

    async def test_a_remove_that_cant_be_saved_answers_a_clean_error(self):
        token = self.log_in("operator")
        before = self.path.read_bytes()
        for body in ({"section": "general", "at": 0}, {"node": "27339"}):
            current = await self.version(token)
            with mock.patch.object(Path, "write_text", side_effect=OSError(errno.ENOSPC, "No space left on device")):
                status, reply = await self.call("DELETE", {"file": "favorites.ini", "version": current, **body}, token)
            self.assertEqual((status, reply), (500, {"error": "could not save favorites.ini: No space left on device"}), body)
        self.assertEqual(self.path.read_bytes(), before)

    async def test_every_change_from_an_old_version_is_refused_and_logged(self):
        token = self.log_in("operator")
        loaded = await self.version(token)
        self.path.write_text(EDIT_TEXT + "; edited in a shell\n", encoding="utf-8")
        before = self.path.read_bytes()
        for method, body in (
            ("PATCH", {"section": "general", "at": 1, "label": "Renamed"}),
            ("PATCH", {"section": "general", "at": 1, "move": "down"}),
            ("POST", {"heading": "Linked systems"}),
            ("DELETE", {"section": "general", "at": 0}),
        ):
            status, reply = await self.call(method, {"file": "favorites.ini", "version": loaded, **body}, token)
            self.assertEqual(status, 409, body)
            self.assertIn("changed", reply["error"])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual([(action, result) for action, _, _, result in self.logged()], [
            ("edit favorite", "refused"), ("move favorite", "refused"),
            ("add heading", "refused"), ("remove favorite", "refused"),
        ])

    async def test_viewers_and_visitors_may_not_edit(self):
        viewer = self.log_in("viewer")
        current = await self.version(viewer)
        before = self.path.read_bytes()
        for token in (viewer, None):
            for method, body in (
                ("PATCH", {"section": "general", "at": 1, "label": "Renamed"}),
                ("PATCH", {"section": "general", "at": 1, "move": "down"}),
                ("POST", {"heading": "Linked systems"}),
                ("DELETE", {"section": "general", "at": 0}),
            ):
                status, reply = await self.call(method, {"file": "favorites.ini", "version": current, **body}, token)
                self.assertEqual((status, reply), (401, {"error": "operator required"}), (method, body, token))
        self.assertEqual(self.path.read_bytes(), before)


def placed(path):
    """Each entry of the file on disk as (section, label, cmd)."""
    return [(item.section, item.label, item.cmd) for item in parse_favorites(path.read_text(encoding="utf-8"))]


class FavoritesShowOnTests(FavoritesApp):
    """arakasi1/sm-elite#134: on a site with roles, Add and Add heading can put an entry in one of our nodes' sections."""

    CONFIG = HUB_DEMO

    def logged(self):
        return [(row["action"], row["target"], row["detail"], row["result"]) for row in reversed(self.log.recent())]

    async def add(self, token, **body):
        return await self.call("POST", {"file": "favorites.ini", "version": await self.version(token), **body}, token)

    async def test_add_and_add_heading_with_a_section_write_to_that_nodes_section(self):
        token = self.log_in("operator")
        self.assertTrue(self.engine.settings.has_roles())
        status, reply = await self.add(token, node="28404", label="Outside net", section="1995")
        self.assertEqual((status, reply), (200, {"ok": True}))
        status, reply = await self.add(token, heading="Event nets", section="1995")
        self.assertEqual((status, reply), (200, {"ok": True}))
        self.assertEqual(placed(self.path), [
            ("general", "Net hub", "rpt cmd %node% ilink 3 27339"),
            ("1995", "Outside net", "rpt cmd %node% ilink 3 28404"),
            ("1995", "Event nets", ""),
        ])
        self.assertIn('[1995]\nlabel[] = "Outside net"\n', self.path.read_text(encoding="utf-8"))
        _, listed = await self.call("GET", token=token)
        self.assertEqual([(item["label"], item["only"]) for item in listed["items"]],
                         [("Net hub", None), ("Outside net", "1995"), ("Event nets", "1995")])
        self.assertEqual(self.logged(), [
            ("add favorite", "28404", "favorites.ini", "done"),
            ("add heading", "Event nets", "favorites.ini", "done"),
        ])

    async def test_without_a_section_they_write_to_general(self):
        token = self.log_in("operator")
        for body in ({"node": "28404"}, {"node": "42235", "section": "general"}, {"node": "512511", "section": ""},
                     {"heading": "Nets"}, {"heading": "Neighbours", "section": None}):
            status, _ = await self.add(token, **body)
            self.assertEqual(status, 200, body)
        self.assertEqual([section for section, _, _ in placed(self.path)], ["general"] * 6)

    async def test_a_section_that_isnt_one_of_our_nodes_is_refused(self):
        token = self.log_in("operator")
        before = self.path.read_bytes()
        # An outside node, a section name that isn't a node, and a number that isn't ours.
        for section in ("27339", "general2", 1234):
            for body in ({"node": "28404", "section": section}, {"heading": "Nets", "section": section}):
                status, reply = await self.add(token, **body)
                self.assertEqual((status, reply), (403, {"error": "not allowed on this node"}), body)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual({(action, result) for action, _, _, result in self.logged()},
                         {("add favorite", "refused"), ("add heading", "refused")})

    async def test_an_operator_limited_to_some_nodes_may_use_only_those(self):
        token = self.log_in("operator", "limited", ["1994"])
        before = self.path.read_bytes()
        for body in ({"node": "28404", "section": "1995"}, {"heading": "Nets", "section": "1995"}):
            status, reply = await self.add(token, **body)
            self.assertEqual((status, reply), (403, {"error": "not allowed on this node"}), body)
        self.assertEqual(self.path.read_bytes(), before)
        for body in ({"node": "28404", "section": "1994"}, {"heading": "Nets", "section": "1994"}):
            status, _ = await self.add(token, **body)
            self.assertEqual(status, 200, body)
        self.assertEqual([section for section, _, _ in placed(self.path)], ["general", "1994", "1994"])

    async def test_a_section_still_needs_the_current_version_and_an_operator(self):
        token = self.log_in("operator")
        loaded = await self.version(token)
        self.path.write_text(FILE_TEXT + "; edited in a shell\n", encoding="utf-8")
        before = self.path.read_bytes()
        for body in ({"node": "28404", "section": "1995"}, {"heading": "Nets", "section": "1995"}):
            status, reply = await self.call("POST", {"file": "favorites.ini", "version": loaded, **body}, token)
            self.assertEqual(status, 409, body)
            self.assertIn("changed", reply["error"])
        viewer = self.log_in("viewer")
        current = await self.version(viewer)
        for who in (viewer, None):
            status, reply = await self.call("POST", {"file": "favorites.ini", "version": current, "node": "28404",
                                                     "section": "1995"}, who)
            self.assertEqual((status, reply), (401, {"error": "operator required"}), who)
        self.assertEqual(self.path.read_bytes(), before)


SECTIONS_TEXT = FILE_TEXT + """
[1994]
label[] = "Valley net"
cmd[] = "rpt cmd %node% ilink 3 42235"

[1995]
label[] = "Outside net"
cmd[] = "rpt cmd %node% ilink 3 28404"
label[] = "Event nets"
cmd[] = ""
"""


class FavoritesSectionGateTests(FavoritesApp):
    """arakasi1/sm-elite#134: renaming, moving or removing an entry in a node's section needs that node, as adding does."""

    CONFIG = HUB_DEMO

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.path.write_text(SECTIONS_TEXT, encoding="utf-8")

    async def change(self, token, method, **body):
        return await self.call(method, {"file": "favorites.ini", "version": await self.version(token), **body}, token)

    async def test_an_operator_limited_to_one_node_may_not_change_another_nodes_entries(self):
        token = self.log_in("operator", "limited", ["1994"])
        before = self.path.read_bytes()
        for method, body in (
            ("PATCH", {"section": "1995", "at": 0, "label": "Renamed"}),
            ("PATCH", {"section": "1995", "at": 0, "move": "down"}),
            ("DELETE", {"section": "1995", "at": 1}),
            ("DELETE", {"node": "28404"}),  # the table's Remove, by node
        ):
            status, reply = await self.change(token, method, **body)
            self.assertEqual((status, reply), (403, {"error": "not allowed on this node"}), (method, body))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual([(row["action"], row["result"]) for row in reversed(self.log.recent())], [
            ("edit favorite", "refused"), ("move favorite", "refused"),
            ("remove favorite", "refused"), ("remove favorite", "refused"),
        ])

    async def test_an_operator_limited_to_one_node_may_change_its_entries_and_general(self):
        token = self.log_in("operator", "limited", ["1994"])
        for method, body in (
            ("PATCH", {"section": "1994", "at": 0, "label": "Our net"}),
            ("PATCH", {"section": "general", "at": 0, "label": "Hub net"}),
            ("PATCH", {"section": "general", "at": 0, "move": "down"}),
            ("DELETE", {"node": "42235"}),
            ("DELETE", {"section": "general", "at": 0}),
        ):
            status, _ = await self.change(token, method, **body)
            self.assertEqual(status, 200, (method, body))
        self.assertEqual(placed(self.path), [
            ("1995", "Outside net", "rpt cmd %node% ilink 3 28404"),
            ("1995", "Event nets", ""),
        ])

    async def test_a_section_for_a_node_that_isnt_ours_is_open_to_any_operator(self):
        # Left over from a Supermon file: no node of ours controls it, so it must stay possible to clean up.
        self.path.write_text(SECTIONS_TEXT + '\n[27339]\nlabel[] = "Old net"\ncmd[] = "rpt cmd %node% ilink 3 2560"\n'
                             'label[] = "Old heading"\ncmd[] = ""\n', encoding="utf-8")
        token = self.log_in("operator", "limited", ["1994"])
        for method, body in (
            ("PATCH", {"section": "27339", "at": 0, "label": "Old net (gone)"}),
            ("PATCH", {"section": "27339", "at": 0, "move": "down"}),
            ("DELETE", {"section": "27339", "at": 0}),
            ("DELETE", {"node": "2560"}),
        ):
            status, _ = await self.change(token, method, **body)
            self.assertEqual(status, 200, (method, body))
        self.assertEqual([label for section, label, _ in placed(self.path) if section == "27339"], [])

    async def test_an_operator_of_every_node_may_change_any_section(self):
        token = self.log_in("operator")
        status, _ = await self.change(token, "PATCH", section="1995", at=1, move="up")
        self.assertEqual(status, 200)
        status, _ = await self.change(token, "DELETE", section="1995", at=1)
        self.assertEqual(status, 200)
        self.assertEqual([label for section, label, _ in placed(self.path) if section == "1995"], ["Event nets"])


class FavoritesLockedTests(FavoritesApp):
    """arakasi1/sm-elite#135: the list tells an operator which entries they may not change, by the server's own rule, so
    the page greys out a `menu = no` node's entries too (the startup data doesn't list that node)."""

    CONFIG = HUB_DEMO

    async def asyncSetUp(self):
        await super().asyncSetUp()
        for node in self.engine.settings.nodes:
            if node.node == "1990":
                node.menu = False  # still one of our nodes; only the page's menu leaves it out
        self.path.write_text(SECTIONS_TEXT + '\n[1990]\nlabel[] = "Ridge net"\ncmd[] = "rpt cmd %node% ilink 3 2560"\n'
                             '\n[27339]\nlabel[] = "Old net"\ncmd[] = "rpt cmd %node% ilink 3 2135"\n', encoding="utf-8")

    async def locked(self, token):
        status, reply = await self.call("GET", token=token)
        self.assertEqual(status, 200, reply)
        return [(item["label"], item.get("locked")) for item in reply["items"]]

    async def test_a_limited_operator_sees_other_nodes_entries_locked(self):
        token = self.log_in("operator", "limited", ["1994"])
        self.assertEqual(await self.locked(token), [
            ("Net hub", None), ("Valley net", None), ("Outside net", True), ("Event nets", True),
            ("Ridge net", True), ("Old net", None),
        ])
        # The server refuses what it marks, the menu = no node's entry included.
        status, reply = await self.call("PATCH", {"file": "favorites.ini", "version": await self.version(token),
                                                  "section": "1990", "at": 0, "label": "Renamed"}, token)
        self.assertEqual((status, reply), (403, {"error": "not allowed on this node"}))

    async def test_nothing_is_locked_for_an_operator_of_every_node_or_marked_for_viewers(self):
        for token in (self.log_in("operator"), self.log_in("admin"), self.log_in("viewer")):
            self.assertEqual({locked for _, locked in await self.locked(token)}, {None})


class NoRolesShowOnTests(FavoritesApp):
    """arakasi1/sm-elite#134 on a site with no role keys: no entry may be shown on one node, not even our own."""

    async def test_a_section_is_refused_and_general_works_as_before(self):
        token = self.log_in("operator")
        self.assertFalse(self.engine.settings.has_roles())
        before = self.path.read_bytes()
        # 1998 is one of this site's nodes and the operator may control it; only the missing roles refuse it.
        for body in ({"node": "28404", "section": "1998"}, {"heading": "Nets", "section": "1998"}):
            status, reply = await self.call("POST", {"file": "favorites.ini", "version": await self.version(token),
                                                     **body}, token)
            self.assertEqual(status, 400, body)
            self.assertIn("node roles", reply["error"])
        self.assertEqual(self.path.read_bytes(), before)
        refused = [(row["action"], row["result"]) for row in reversed(self.log.recent())]
        self.assertEqual(refused, [("add favorite", "refused"), ("add heading", "refused")])
        status, _ = await self.call("POST", {"file": "favorites.ini", "version": await self.version(token),
                                             "node": "28404", "section": "general"}, token)
        self.assertEqual(status, 200)
        self.assertEqual([section for section, _, _ in placed(self.path)], ["general", "general"])

    async def test_a_node_sections_entries_have_no_node_gate(self):
        # Without roles a section isn't "Show on", so an operator limited to 1999 still edits [1998] as before.
        self.path.write_text(EDIT_TEXT, encoding="utf-8")
        token = self.log_in("operator", "limited", ["1999"])
        _, listed = await self.call("GET", token=token)
        self.assertFalse(any("locked" in item for item in listed["items"]))  # arakasi1/sm-elite#135
        for method, body in (("PATCH", {"section": "1998", "at": 0, "label": "Our net"}),
                             ("DELETE", {"section": "1998", "at": 0})):
            status, _ = await self.call(method, {"file": "favorites.ini", "version": await self.version(token), **body},
                                        token)
            self.assertEqual(status, 200, (method, body))
        self.assertNotIn("[1998]", self.path.read_text(encoding="utf-8"))


class FavoritesShowOnChangeTests(FavoritesApp):
    """arakasi1/sm-elite#136: Edit list's Show on moves an entry to the end of another section, [general] or one of our
    nodes', with the version check, both nodes' gate and an action log row naming both sections."""

    CONFIG = HUB_DEMO

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.path.write_text(SECTIONS_TEXT, encoding="utf-8")

    def logged(self):
        return [(row["action"], row["target"], row["detail"], row["result"]) for row in reversed(self.log.recent())]

    async def show_on(self, token, section, at, to):
        return await self.call("PATCH", {"file": "favorites.ini", "version": await self.version(token),
                                         "section": section, "at": at, "to": to}, token)

    async def test_an_entry_moves_to_the_end_of_another_section_and_back(self):
        token = self.log_in("operator")
        status, reply = await self.show_on(token, "general", 0, "1994")
        self.assertEqual((status, reply), (200, {"ok": True}))
        self.assertEqual(placed(self.path), [
            ("1994", "Valley net", "rpt cmd %node% ilink 3 42235"),
            ("1994", "Net hub", "rpt cmd %node% ilink 3 27339"),
            ("1995", "Outside net", "rpt cmd %node% ilink 3 28404"),
            ("1995", "Event nets", ""),
        ])
        self.assertIn('[1994]\nlabel[] = "Valley net"\ncmd[] = "rpt cmd %node% ilink 3 42235"\n'
                      'label[] = "Net hub"\ncmd[] = "rpt cmd %node% ilink 3 27339"\n', self.path.read_text(encoding="utf-8"))
        _, listed = await self.call("GET", token=token)
        self.assertEqual([(item["label"], item["only"]) for item in listed["items"]],
                         [("Valley net", "1994"), ("Net hub", "1994"), ("Outside net", "1995"), ("Event nets", "1995")])
        # A Heading moves the same way, and back to every node at the end of [general].
        for section, at, to in (("1995", 1, "1994"), ("1994", 1, "general")):
            status, _ = await self.show_on(token, section, at, to)
            self.assertEqual(status, 200, (section, at, to))
        self.assertEqual(placed(self.path), [
            ("general", "Net hub", "rpt cmd %node% ilink 3 27339"),
            ("1994", "Valley net", "rpt cmd %node% ilink 3 42235"),
            ("1994", "Event nets", ""),
            ("1995", "Outside net", "rpt cmd %node% ilink 3 28404"),
        ])
        self.assertEqual(self.logged(), [
            ("move favorite", "27339", "favorites.ini, [general] to [1994]", "done"),
            ("move favorite", "Event nets", "favorites.ini, [1995] to [1994]", "done"),
            ("move favorite", "27339", "favorites.ini, [1994] to [general]", "done"),
        ])

    async def test_an_entry_from_a_plain_key_section_is_written_as_a_list_entry(self):
        self.path.write_text(FILE_TEXT + '\n[1995]\nlabel = "Outside net"\ncmd = "rpt cmd %node% ilink 3 28404"\n',
                             encoding="utf-8")
        token = self.log_in("operator")
        status, _ = await self.show_on(token, "1995", 0, "1994")
        self.assertEqual(status, 200)
        text = self.path.read_text(encoding="utf-8")
        self.assertIn('[1994]\nlabel[] = "Outside net"\ncmd[] = "rpt cmd %node% ilink 3 28404"\n', text)
        self.assertNotIn("[1995]", text)

    async def test_the_same_section_changes_nothing_and_isnt_logged(self):
        token = self.log_in("operator")
        before = self.path.read_bytes()
        status, reply = await self.show_on(token, "1995", 0, "1995")
        self.assertEqual((status, reply), (200, {"ok": True}))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.logged(), [])

    async def test_an_old_version_is_refused(self):
        token = self.log_in("operator")
        loaded = await self.version(token)
        self.path.write_text(SECTIONS_TEXT + "; edited in a shell\n", encoding="utf-8")
        before = self.path.read_bytes()
        status, reply = await self.call("PATCH", {"file": "favorites.ini", "version": loaded, "section": "general",
                                                  "at": 0, "to": "1994"}, token)
        self.assertEqual(status, 409)
        self.assertIn("changed", reply["error"])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual([(action, result) for action, _, _, result in self.logged()], [("move favorite", "refused")])

    async def test_both_nodes_must_be_ones_the_operator_may_control(self):
        token = self.log_in("operator", "limited", ["1994"])
        before = self.path.read_bytes()
        # From a node they may not control, to one they may not, and to a section that isn't one of our nodes.
        for section, at, to in (("1995", 0, "general"), ("1995", 0, "1994"), ("general", 0, "1995"),
                                ("1994", 0, "27339"), ("general", 0, "general2")):
            status, reply = await self.show_on(token, section, at, to)
            self.assertEqual((status, reply), (403, {"error": "not allowed on this node"}), (section, to))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual({(action, result) for action, _, _, result in self.logged()}, {("move favorite", "refused")})
        for section, at, to in (("general", 0, "1994"), ("1994", 0, "general")):
            status, _ = await self.show_on(token, section, at, to)
            self.assertEqual(status, 200, (section, to))
        self.assertEqual([(section, label) for section, label, _ in placed(self.path)][:2],
                         [("general", "Valley net"), ("1994", "Net hub")])

    async def test_viewers_and_visitors_may_not_change_it(self):
        viewer = self.log_in("viewer")
        before = self.path.read_bytes()
        for token in (viewer, None):
            status, reply = await self.call("PATCH", {"file": "favorites.ini", "version": await self.version(viewer),
                                                      "section": "general", "at": 0, "to": "1994"}, token)
            self.assertEqual((status, reply), (401, {"error": "operator required"}), token)
        self.assertEqual(self.path.read_bytes(), before)


class NoRolesShowOnChangeTests(FavoritesApp):
    """arakasi1/sm-elite#136 on a site with no role keys: no section change at all, not even to [general]."""

    async def test_a_section_change_is_refused(self):
        self.path.write_text(EDIT_TEXT, encoding="utf-8")
        token = self.log_in("operator")
        self.assertFalse(self.engine.settings.has_roles())
        before = self.path.read_bytes()
        for section, at, to in (("general", 1, "1998"), ("1998", 0, "general")):
            status, reply = await self.call("PATCH", {"file": "favorites.ini", "version": await self.version(token),
                                                      "section": section, "at": at, "to": to}, token)
            self.assertEqual(status, 400, (section, to))
            self.assertIn("node roles", reply["error"])
        self.assertEqual(self.path.read_bytes(), before)
        refused = [(row["action"], row["result"]) for row in reversed(self.log.recent())]
        self.assertEqual(refused, [("move favorite", "refused"), ("move favorite", "refused")])
