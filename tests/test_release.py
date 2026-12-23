"""tools/release.sh writes a release's version and changelog entry (#221). Run through the script's own command line."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "tools" / "release.sh"

INIT = '"""A package."""\n\n__version__ = "0.2.24+fork9"\n'
# A second entry and another maintainer, so the newest trailer is the one that has to be picked.
OLD = """asl-repeater-manager (0.2.24+fork9) unstable; urgency=medium

  * The newest change, wrapped onto
    a second line.

 -- N0XXX Releaser <n0xxx@example.org>  Tue, 22 Dec 2026 10:28:35 -0700

asl-repeater-manager (0.2.24) unstable; urgency=medium

  * An older change.

 -- Somebody Else <else@example.org>  Mon, 21 Dec 2026 10:00:00 -0700
"""


@unittest.skipUnless(SCRIPT.is_file(), "no tools/release.sh in this tree")
@unittest.skipUnless(
    all(shutil.which(tool) for tool in ("bash", "dpkg", "dpkg-parsechangelog")),
    "release.sh needs bash and Debian's version tools",
)
class ReleaseTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tree = Path(temp.name)
        for folder in ("tools", "asl_rm", "debian"):
            (self.tree / folder).mkdir()
        shutil.copy2(SCRIPT, self.tree / "tools" / "release.sh")
        self.init = self.tree / "asl_rm" / "__init__.py"
        self.changelog = self.tree / "debian" / "changelog"
        self.init.write_text(INIT)
        self.changelog.write_text(OLD)

    def release(self, *args: str, entry: str = "* A change.\n", env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(self.tree / "tools" / "release.sh"), *args],
            input=entry, capture_output=True, text=True, env={**os.environ, **(env or {})},
        )

    def parsed(self, field: str) -> str:
        return subprocess.run(
            ["dpkg-parsechangelog", "-l", str(self.changelog), "-S", field],
            capture_output=True, text=True, check=True,
        ).stdout.strip()

    def new_entry(self) -> str:
        """What the changelog holds above the old content, which must be untouched."""
        whole = self.changelog.read_bytes()
        self.assertTrue(whole.endswith(OLD.encode()), "the old changelog changed")
        return whole[: -len(OLD.encode())].decode()

    def assert_untouched(self) -> None:
        self.assertEqual(self.init.read_text(), INIT)
        self.assertEqual(self.changelog.read_text(), OLD)
        self.assertEqual(sorted(p.name for p in (self.tree / "debian").iterdir()), ["changelog"])
        self.assertEqual(sorted(p.name for p in (self.tree / "asl_rm").iterdir()), ["__init__.py"])

    def test_writes_the_version_and_the_entry(self) -> None:
        self.changelog.chmod(0o644)
        result = self.release("0.2.24+fork10", entry="* First change.\n* Second change.\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.init.read_text(), '"""A package."""\n\n__version__ = "0.2.24+fork10"\n')
        entry = self.new_entry()
        head, trailer = entry.split("\n -- ")
        self.assertEqual(head, "asl-repeater-manager (0.2.24+fork10) unstable; urgency=medium\n\n"
                               "  * First change.\n  * Second change.\n")
        self.assertRegex(trailer, r"^N0XXX Releaser <n0xxx@example\.org>  "
                                  r"\w{3}, \d\d \w{3} \d{4} \d\d:\d\d:\d\d [+-]\d{4}\n\n$")
        self.assertEqual(self.parsed("Version"), "0.2.24+fork10")
        self.assertEqual(self.changelog.stat().st_mode & 0o777, 0o644)
        self.assertIn("Release 0.2.24+fork10", result.stdout)
        self.assertEqual(sorted(p.name for p in (self.tree / "debian").iterdir()), ["changelog"])

    def test_takes_bullets_in_any_of_the_three_forms(self) -> None:
        for given in (
            "* One,\nwrapped.\n\n* Two:\n  - a part,\n    wrapped.\n",
            "- One,\n  wrapped.\n- Two:\n  - a part,\n    wrapped.\n",
            "  * One,\r\n    wrapped.\r\n  * Two:\r\n    - a part,\r\n      wrapped.\r\n",
        ):
            with self.subTest(given=given):
                self.changelog.write_text(OLD)
                self.init.write_text(INIT)
                result = self.release("0.2.24+fork10", entry=given)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("\n\n  * One,\n    wrapped.\n  * Two:\n    - a part,\n      wrapped.\n\n -- ",
                              self.new_entry())

    def test_the_repos_own_changelog_keeps_its_bytes(self) -> None:
        shutil.copy2(REPO / "debian" / "changelog", self.changelog)
        shutil.copy2(REPO / "asl_rm" / "__init__.py", self.init)
        old = self.changelog.read_bytes()
        result = self.release("99.0.0+fork1")
        self.assertEqual(result.returncode, 0, result.stderr)
        new = self.changelog.read_bytes()
        self.assertGreater(len(new), len(old))
        self.assertEqual(new[-len(old):], old)
        self.assertEqual(self.parsed("Version"), "99.0.0+fork1")

    def test_refuses_a_version_not_above_the_current_one(self) -> None:
        for version in ("0.2.24+fork9", "0.2.24+fork8", "0.2.23+fork50"):
            with self.subTest(version=version):
                result = self.release(version)
                self.assertEqual(result.returncode, 1)
                self.assertIn("not above", result.stderr)
                self.assert_untouched()

    def test_refuses_a_version_that_is_not_a_fork_release(self) -> None:
        for version in ("0.2.25", "0.2.24+fork", "0.2.24+fork10-1.deb12", '0.2.24+fork10"',
                        "0.2.24+fork010", "0.2.024+fork10", "0.02.24+fork10", "00.2.24+fork10"):
            with self.subTest(version=version):
                result = self.release(version)
                self.assertEqual(result.returncode, 1)
                self.assert_untouched()
        self.assertEqual(self.release().returncode, 2)
        self.assert_untouched()

    def test_refuses_an_empty_entry_or_a_line_outside_a_bullet(self) -> None:
        for given in ("", "\n  \n", "* \n", "  * One.\n  - \n", "No marker.\n"):
            with self.subTest(given=given):
                result = self.release("0.2.24+fork10", entry=given)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assert_untouched()

    def release_on_a_terminal(self, editor: str) -> subprocess.CompletedProcess:
        """Run with a terminal on stdin and the given shell script as $EDITOR."""
        fake = self.tree / "editor.sh"
        fake.write_text(editor)
        controller, terminal = os.openpty()
        self.addCleanup(os.close, controller)
        self.addCleanup(os.close, terminal)
        return subprocess.run(
            ["bash", str(self.tree / "tools" / "release.sh"), "0.2.24+fork10"],
            stdin=terminal, capture_output=True, text=True, env={**os.environ, "EDITOR": f"sh '{fake}'"},
        )

    def test_opens_the_editor_on_a_terminal(self) -> None:
        result = self.release_on_a_terminal('printf "* Typed,\\n#12 and all.\\n" >> "$1"\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        # The template's own lines are gone; a wrapped issue number is not one of them.
        self.assertIn("urgency=medium\n\n  * Typed,\n    #12 and all.\n\n -- ", self.new_entry())

    def test_an_editor_left_empty_or_failing_changes_nothing(self) -> None:
        for editor in ("true\n", 'echo "* Half done." >> "$1"; exit 1\n'):
            with self.subTest(editor=editor):
                self.assertEqual(self.release_on_a_terminal(editor).returncode, 1)
                self.assert_untouched()

    def with_fake(self, name: str, script: str) -> dict[str, str]:
        """An environment where the named tool is the given bash script, which can still run the real one."""
        folder = self.tree / "bin"
        folder.mkdir(exist_ok=True)
        fake = folder / name
        fake.write_text(f'#!/usr/bin/env bash\nreal={shutil.which(name)}\n{script}')
        fake.chmod(0o755)
        return {"PATH": f"{folder}{os.pathsep}{os.environ['PATH']}"}

    def test_a_failed_check_or_write_changes_nothing(self) -> None:
        for name, script in (
            # The check of the new changelog reads another version.
            ("dpkg-parsechangelog", '[[ "$2" == */changelog ]] && exec "$real" "$@"\necho 1.0\n'),
            # The second rename fails, after __init__.py is already in place.
            ("mv", '[[ "$2" == */changelog ]] && exit 1\nexec "$real" "$@"\n'),
        ):
            with self.subTest(failing=name):
                result = self.release("0.2.24+fork10", env=self.with_fake(name, script))
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assert_untouched()
                (self.tree / "bin" / name).unlink()
