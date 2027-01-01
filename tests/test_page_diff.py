"""tools/page-diff.sh shows what a change did to the page (#220). Run through the script's own command line."""

import os
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
from collections.abc import Callable
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "tools" / "page-diff.sh"
# Only a failing test waits this long.
GIVE_UP = 120.0


# A commit hook running these tests has git's own variables set, which point every git command, whatever its -C, at the
# checkout being committed to.
CLEAN_ENV = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}


def git(tree: Path, *args: str) -> None:
    """Run git in the tree, whatever this machine's own settings are."""
    settings = ["-c", "user.name=N0XXX", "-c", "user.email=n0xxx@example.org", "-c", "commit.gpgsign=false",
                "-c", "core.hooksPath=/dev/null"]
    subprocess.run(["git", "-C", str(tree), *settings, *args], env=CLEAN_ENV, check=True, capture_output=True)


class PageDiffCase(unittest.TestCase):
    """A checkout of its own, with one commit that holds this tree's dashboard."""

    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tree = Path(temp.name) / "tree"
        self.scratch = Path(temp.name) / "scratch"
        self.scratch.mkdir()
        for name in ("config", "asl_rm", "tools", "web"):
            shutil.copytree(REPO / name, self.tree / name, ignore=shutil.ignore_patterns("__pycache__"))
        (self.tree / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")  # a demo writes them
        git(self.tree, "init", "-q")
        self.commit()
        self.env = {**CLEAN_ENV, "TMPDIR": str(self.scratch)}
        self.addCleanup(self.end_all)

    def commit(self) -> None:
        git(self.tree, "add", "-A")
        git(self.tree, "commit", "-q", "-m", "The dashboard")

    def edit(self, name: str, old: str, new: str) -> None:
        """Replace text a file must have, or add to its end if `old` is empty."""
        path = self.tree / name
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1) if old else text + new, encoding="utf-8")

    def command(self, *args: str) -> list[str]:
        return [str(self.tree / "tools" / "page-diff.sh"), *args]

    def diff(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            self.command(*args), env=self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True
        )

    def processes(self) -> list[int]:
        """The PIDs of everything the script started: all inherit its TMPDIR."""
        mark = os.fsencode(f"TMPDIR={self.scratch}")
        found = []
        for path in Path("/proc").glob("[0-9]*/environ"):
            try:
                if mark in path.read_bytes().split(b"\0"):
                    found.append(int(path.parent.name))
            except OSError:  # another user's, or it ended while we looked
                continue
        return found

    def end_all(self) -> None:
        for pid in self.processes():
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:  # it ended by itself first
                pass
        self.wait_until(lambda: not self.processes(), "the test's processes to be gone")

    def wait_until(self, condition: Callable[[], object], what: str) -> None:
        deadline = time.monotonic() + GIVE_UP
        while not condition():
            if time.monotonic() > deadline:
                self.fail(f"gave up waiting for {what}")
            time.sleep(0.05)

    def assert_nothing_left(self) -> None:
        self.wait_until(lambda: not self.processes(), "the demos and the browser to end")
        self.assertEqual(list(self.scratch.glob("page-diff.*")), [])


@unittest.skipUnless(SCRIPT.is_file(), "no tools/page-diff.sh in this tree")
@unittest.skipUnless(shutil.which("bash") and shutil.which("git"), "page-diff.sh needs bash and git")
class PageDiffUsageTests(PageDiffCase):
    def test_wrong_usage_is_refused_before_anything_starts(self):
        for args in ([], ["HEAD"], ["HEAD", "other"], ["HEAD", "stock", "--widths"], ["HEAD", "stock", "--widths", "wide"],
                     ["HEAD", "stock", "--role", "owner"], ["HEAD", "stock", "--set"], ["HEAD", "stock", "--other", "x"]):
            with self.subTest(args=args):
                result = self.diff(*args)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn("tools/page-diff.sh BASE_REF <stock|hub>", result.stderr)
                self.assertNotIn("set -euo", result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertEqual(list(self.scratch.iterdir()), [])


@unittest.skipUnless(SCRIPT.is_file(), "no tools/page-diff.sh in this tree")
@unittest.skipUnless(
    all(shutil.which(tool) for tool in ("bash", "git", "curl", "node", "playwright-cli")),
    "page-diff.sh needs bash, git, curl, node and playwright-cli",
)
class PageDiffTests(PageDiffCase):
    def test_a_base_that_is_no_commit_is_refused(self):
        result = self.diff("no-such-branch", "stock")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('no commit "no-such-branch"', result.stderr)
        self.assert_nothing_left()

    def test_a_setting_the_demo_refuses_is_reported(self):
        result = self.diff("HEAD", "stock", "--set", "title=x")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("SECTION.KEY=VALUE", result.stderr)
        self.assert_nothing_left()

    def test_no_change_is_the_same_twice_in_a_row(self):
        for _ in range(2):
            result = self.diff("HEAD", "stock", "--widths", "1280")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertRegex(result.stdout, r"\A1280 px: same \(\d{3,} elements\)\n\Z")
            self.assert_nothing_left()

    def test_each_change_to_the_page_is_reported_with_its_path(self):
        with (self.tree / "web" / "css" / "app.css").open("a", encoding="utf-8") as css:
            css.write("#site-sub { display: none; }\n#site-title { color: rgb(1, 2, 3); }\n#added { width: 2000px; }\n")
        page = self.tree / "web" / "index.html"
        html = page.read_text(encoding="utf-8")
        page.write_text(html.replace('<p id="welcome" class="welcome">', '<p id="added">New</p><p id="welcome" class="greeting">')
                        .replace(">Local</span>", ">Nearby</span>"), encoding="utf-8")
        script = self.tree / "web" / "js" / "app.js"
        script.write_text(script.read_text(encoding="utf-8").replace(
            "function renderSnapshot(", "function renderSnapshot(snapshot) { drawSnapshot(snapshot); "
            "document.querySelector('#nodes .card').hidden = true; }\nfunction drawSnapshot(", 1), encoding="utf-8")
        result = self.diff("HEAD", "stock", "--widths", "360,1280", "--role", "viewer")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertRegex(result.stdout, r"(?sm)\A360 px: \d+ differences\n.*^1280 px: \d+ differences\n")
        narrow, wide = result.stdout.split("1280 px: ")
        for line in (
            "the page runs over sideways by: 0 px -> ",
            "p#site-sub: display block -> none",
            "h1#site-title: color rgb",
            "p#added: only in the working tree",
            'p#welcome.greeting: class "welcome" -> "greeting"',
            'span.key.local: text "Local" -> "Nearby"',
        ):
            self.assertIn(line, narrow)
            self.assertIn(line, wide)
        self.assertRegex(result.stdout, r"article\S*card\S*: hidden not there -> \"\"")
        self.assert_nothing_left()

    def test_what_no_attribute_or_style_of_an_element_shows_is_reported(self):
        self.edit("web/index.html", '<p id="welcome"', '<p id="turned">Turned</p><p id="plain">Plain</p><p id="welcome"')
        self.edit("web/css/app.css", "", "\n#turned { rotate: 5deg; }\n#turned::before { content: ''; position: absolute; width: 9px; }\n")
        self.commit()
        self.edit("web/css/app.css", "", """
            #turned, #plain { transform-origin: 3px 4px; }
            #turned::before { width: 14px; }
            #finder-q::placeholder { color: rgb(1, 2, 3); }
            #health-menu > summary::marker { color: rgb(1, 2, 3); }
            #login-dialog::backdrop { background: rgb(1, 2, 3); }
        """)
        self.edit("web/js/app.js", "", """
            document.getElementById("tts-text").value = "Hello";
            document.getElementById("alerts-desktop").checked = true;
            document.querySelector("#access-form [name=list]").value = "allow";
        """)
        result = self.diff("HEAD", "stock", "--widths", "1280")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        for line in (
            r"p#turned: transform-origin \S+ \S+ -> 3px 4px",
            r"p#turned: ::before width 9px -> 14px",
            r"input#finder-q: ::placeholder color rgb\(.+\) -> rgb\(1, 2, 3\)",
            r"summary#health\S*: ::marker color rgb\(.+\) -> rgb\(1, 2, 3\)",
            r"dialog#login-dialog: ::backdrop background-color \S.+ -> rgb\(1, 2, 3\)",
            r'textarea#tts-text: live value "" -> "Hello"',
            r"input#alerts-desktop: live checked false -> true",
            r'select: live value "deny" -> "allow"',
        ):
            self.assertRegex(result.stdout, line)
        # An origin does nothing to an element that isn't transformed.
        self.assertNotIn("p#plain", result.stdout)
        self.assertNotIn("Also changed", result.stdout)
        self.assert_nothing_left()

    def test_something_that_only_moved_is_reported(self):
        self.edit("web/index.html", '<p id="welcome"', '<p id="pair"><b>One</b> <b>two</b></p><p id="welcome"')
        self.commit()
        self.edit("web/index.html", "</b> <b>two", "</b><b>two")
        result = self.diff("HEAD", "stock", "--widths", "1280")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertRegex(result.stdout, r"\A1280 px: 1 difference\n  p#pair > b\(2\): moved from [^\n]+\n\Z")
        self.assert_nothing_left()

    def test_a_change_to_what_the_server_sends_is_said_to_be_unseen(self):
        # Both pages list the favorites that the working tree's demo sends.
        self.edit("config/favorites.ini", "label[] = ", "label[] = Renamed ")
        (self.tree / "asl_rm" / "untracked.py").write_text("", encoding="utf-8")
        result = self.diff("HEAD", "stock", "--widths", "1280")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertRegex(result.stdout, r"\A1280 px: same [^\n]+\nAlso changed: asl_rm/ and config/\. [^\n]+ isn't seen[^\n]+\n\Z")
        self.assert_nothing_left()

    def test_the_hub_demos_web_sdr_is_left_out_unless_asked_for(self):
        # It has a live picture of its own, which the recording doesn't hold (#396).
        self.edit("web/js/app.js", "function renderSnapshot(", "function renderSnapshot(snapshot) { drawSnapshot(snapshot); "
                  "if (state.boot.web_sdr) document.getElementById('site-sub').title = state.boot.web_sdr.url; }\nfunction drawSnapshot(")
        for asked, code, said in (((), 0, "same"), (("--set", "web_sdr.url=demo"), 1, 'p#site-sub: title not there -> "demo-web-sdr/"')):
            with self.subTest(asked=asked):
                result = self.diff("HEAD", "hub", "--set", "site.network_map=no", *asked, "--widths", "1280")
                self.assertEqual(result.returncode, code, result.stdout + result.stderr)
                self.assertIn(said, result.stdout)
        self.assert_nothing_left()

    def test_ctrl_c_stops_the_demos_and_the_browser(self):
        # While the demos start, while the browser does, and while it compares.
        for begun in ("demos/*/demo.pid", "open.txt", "result.txt"):
            with self.subTest(begun=begun):
                # A session of its own, so the signal goes to all of it, as Ctrl-C's does.
                run = subprocess.Popen(self.command("HEAD", "stock"), env=self.env, stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                self.addCleanup(run.wait)
                self.wait_until(lambda: list(self.scratch.glob(f"page-diff.*/{begun}")) or run.poll() is not None, begun)
                self.assertIsNone(run.poll())
                os.killpg(run.pid, signal.SIGINT)
                self.assertEqual(run.wait(GIVE_UP), 130)
                self.assert_nothing_left()


if __name__ == "__main__":
    unittest.main()
