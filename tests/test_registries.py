"""Lists that a new store, asset or route must join: checked so they can't be forgotten."""

import re
import unittest
from pathlib import Path

from asl_rm import backup, server
from asl_rm.config import Settings
from asl_rm.monitor import Engine

ROOT = Path(__file__).resolve().parent.parent
# Databases that are caches of what an outside service answered: rebuilt from it, so never backed up.
REBUILT_CACHES = {"callsigns.db"}


class RegistryTests(unittest.TestCase):
    def test_every_database_opened_at_startup_is_in_the_settings_backup(self):
        source = (ROOT / "asl_rm" / "__main__.py").read_text()
        opened = set(re.findall(r'data_dir / "([\w.-]+\.db)"', source))
        self.assertTrue(opened)
        self.assertEqual(opened, set(backup.DATABASES))
        stores = (ROOT / "asl_rm" / "server.py").read_text().split("def _stores", 1)[1].split("\ndef ", 1)[0]
        self.assertEqual(set(re.findall(r'"([\w.-]+\.db)"', stores)), opened)

    def test_every_other_database_is_a_cache_left_out_of_the_backup_on_purpose(self):
        # Fork feature (callsign names): callsigns.db holds only callook's answers, rebuilt from callook, so it is
        # opened only when the lookup is on and isn't in the settings backup.
        named = set()
        for path in (ROOT / "asl_rm").glob("*.py"):
            named |= set(re.findall(r'"([\w.-]+\.db)"', path.read_text()))
        self.assertEqual(named - set(backup.DATABASES) - set(backup.OLD_NAMES), REBUILT_CACHES)

    def test_every_script_and_stylesheet_gets_a_cache_stamp(self):
        web = ROOT / "web"
        files = {f"{kind}/{path.name}" for kind in ("js", "css") for path in (web / kind).glob(f"*.{kind}")}
        self.assertEqual(set(server.ASSETS), files)

    def test_every_write_route_has_an_action_log_name(self):
        app = server.create_app(Engine(Settings(demo=True, nodes=[]), auth=None, directory=None))
        known = set(server.AUDIT_LABELS) | set(server.UNAUDITED)
        writes = [route for route in app.router.routes() if route.method in ("POST", "PUT", "DELETE", "PATCH")]
        self.assertTrue(writes)
        missing = sorted(route.resource.canonical for route in writes if route.handler not in known)
        self.assertEqual(missing, [], "add these handlers to AUDIT_LABELS (or UNAUDITED) in server.py")


if __name__ == "__main__":
    unittest.main()
