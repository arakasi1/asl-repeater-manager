import tempfile
import unittest
from pathlib import Path

from smelite.auth import AuthStore
from smelite.config import load_settings


class AuthTests(unittest.TestCase):
    def test_roles_sessions_and_node_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = AuthStore(Path(tmp) / "auth.db")
            self.assertEqual(store.user_count(), 0)
            store.create_user("Ada", "long-secret", "admin")
            store.create_user("ops", "long-secret", "operator", ["1998"])
            self.assertIsNone(store.verify("Ada", "nope"))
            admin = store.verify("Ada", "long-secret")
            self.assertTrue(admin.can_command("1999"))
            operator = store.verify("ops", "long-secret")
            self.assertTrue(operator.can_command("1998"))
            self.assertFalse(operator.can_command("1999"))
            token = store.create_session(operator)
            self.assertEqual(store.user_for_token(token).name, "ops")
            store.drop_session(token)
            self.assertIsNone(store.user_for_token(token))
            with self.assertRaises(ValueError):
                store.create_user("x", "short", "viewer")
            store.close()


class LoginNameTests(unittest.TestCase):
    """Fork feature (usernames in any case): a typed username finds its account whatever its capitals."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = AuthStore(Path(self.tmp.name) / "auth.db")
        self.addCleanup(self.store.close)

    def test_any_case_finds_the_stored_name(self):
        self.store.create_user("n0call", "long-secret", "operator")
        for typed in ("n0call", "N0CALL", "N0Call"):
            self.assertEqual(self.store.login_name(typed), "n0call", typed)

    def test_a_name_with_no_account_comes_back_as_typed(self):
        self.store.create_user("n0call", "long-secret", "operator")
        for typed in ("N0CAL", "N0CAL%", "N0CAL_", ""):
            self.assertEqual(self.store.login_name(typed), typed)

    def test_a_new_name_may_not_differ_only_in_case(self):
        self.store.create_user("n0call", "long-secret", "operator")
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.store.create_user("N0CALL", "other-secret", "admin")
        self.assertEqual(self.store.user_count(), 1)

    def test_accounts_that_already_differ_only_in_case_need_the_exact_name(self):
        # Made before the check: each still logs in with its own name, and a third spelling picks neither.
        self.store.create_user("n0call", "long-secret", "operator")
        self.store._db.execute("INSERT INTO users SELECT 'N0CALL', password, 'viewer', nodes FROM users")
        self.store._db.commit()
        for typed in ("n0call", "N0CALL", "N0Call"):
            self.assertEqual(self.store.login_name(typed), typed)
        self.assertIsNone(self.store.get_user("N0Call"))


class ConfigTests(unittest.TestCase):
    def test_example_config_loads(self):
        root = Path(__file__).resolve().parents[1]
        settings = load_settings(root / "config" / "smelite.ini")
        self.assertTrue(settings.demo)
        self.assertEqual(settings.port, 8420)
        self.assertTrue(any(item.command.startswith("rpt stats") for item in settings.commands))
        self.assertEqual(settings.public, "read")
        self.assertTrue((settings.favorites_dir / "favorites.ini").is_file())


if __name__ == "__main__":
    unittest.main()
