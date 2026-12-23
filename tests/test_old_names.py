"""The project's names from before 1.0.0 stay only where something still needs them."""

import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OLD = re.compile(rb"sm[-_ ]?elite", re.IGNORECASE)
CLEAN_ENV = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}

ALLOWED = {
    "README.md": "credits SM-Elite",
    "docs/different-from-sm-elite.md": "compares the two",
    "docs/features.md": "says where the list starts from",
    "docs/backup.md": "says old backups restore",
    "debian/changelog": "history",
    "debian/copyright": "credits SM-Elite",
    "asl_rm/backup.py": "restores old backups",
    "web/js/old-names.js": "moves a browser's saved choices",
    "tests/test_accounts_backup.py": "tests an old backup",
    "tests/test_old_names.py": "this file",
}


class OldNameTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_no_file_uses_the_old_name_without_a_reason(self):
        listed = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, env=CLEAN_ENV, capture_output=True)
        if listed.returncode:
            self.skipTest("not a git checkout")  # a package build works on an export
        found = set()
        for name in filter(None, listed.stdout.decode().split("\0")):
            path = ROOT / name
            if OLD.search(name.encode()) or (path.is_file() and OLD.search(path.read_bytes())):
                found.add(name)
        found = {name for name in found if not name.startswith("docs/adr/")}  # decisions keep the words of their day
        self.assertEqual(found - set(ALLOWED), set())


if __name__ == "__main__":
    unittest.main()
