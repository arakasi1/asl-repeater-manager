"""The spelling check in .githooks: British forms in added lines and messages.

Fork tooling. Each test makes commits in a throwaway repo that uses this
checkout's hooks, or runs the check on commits already made there.
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HOOKS = Path(__file__).resolve().parent.parent / ".githooks"


# The Debian package is built from an exported tree, perhaps without git or the hooks.
@unittest.skipUnless(shutil.which("git") and shutil.which("bash") and HOOKS.is_dir(), "needs git, bash and .githooks")
class SpellingTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name) / "repo"
        self.repo.mkdir()
        # The suite itself runs inside a hook, where git has set GIT_DIR and
        # GIT_INDEX_FILE: left in, these commits would land in the real repo.
        self.env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        self.env.update(
            HOME=folder.name, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_EDITOR="true",
            GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="test@example.com",
            GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="test@example.com",
        )
        # The hook's other checks, stood in for: only the order they run in matters here.
        tools = Path(folder.name) / "bin"
        tools.mkdir()
        self.script(tools / "node", "exit 0")
        self.env["PATH"] = f"{tools}{os.pathsep}{self.env['PATH']}"
        self.git("init", "-q", "-b", "main")
        (self.repo / ".git/info/exclude").write_text("/flake8.py\n/tests/run.sh\n")
        self.write("flake8.py", "")
        self.write("tests/run.sh", "")
        self.script(self.repo / "tests/run.sh", "echo ran >>.git/suite-ran")
        self.write("page.js", "// The paint's colour, as it came from upstream.\nlet a = 1;\nlet b = 2;\n")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "Start")
        self.git("config", "core.hooksPath", str(HOOKS))

    def script(self, path: Path, body: str) -> None:
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)

    def write(self, name: str, text: str | bytes) -> None:
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode())

    def git(self, *args: str, ok: bool = True) -> subprocess.CompletedProcess:
        done = subprocess.run(["git", *args], cwd=self.repo, env=self.env, capture_output=True, text=True)
        if ok:
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done

    def commit(self, message: str = "Change the page", *args: str) -> subprocess.CompletedProcess:
        self.git("add", "-A")
        return self.git("commit", *args, "-m", message, ok=False)

    def since(self, base: str) -> subprocess.CompletedProcess:
        command = ["python3", str(HOOKS / "spelling.py"), "since", base]
        return subprocess.run(command, cwd=self.repo, env=self.env, capture_output=True, text=True)

    def assert_passes(self, done: subprocess.CompletedProcess) -> None:
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def assert_stops(self, done: subprocess.CompletedProcess, *findings: str) -> None:
        """The command failed and printed exactly these findings, in this order."""
        self.assertNotEqual(done.returncode, 0, done.stdout + done.stderr)
        printed = [line.strip() for line in done.stderr.splitlines() if ": write " in line]
        self.assertEqual(printed, list(findings))

    def test_added_comment_stops_the_commit_before_the_suite(self) -> None:
        self.write("page.js", "// The paint's colour, as it came from upstream.\nlet a = 1;\n// A grey line.\nlet b = 2;\n")
        self.assert_stops(self.commit(), 'page.js:3: write "gray", not "grey"')
        self.assertFalse((self.repo / ".git/suite-ran").exists())

    def test_message_stops_the_commit(self) -> None:
        self.write("page.js", "let c = 3;\n")
        self.assert_stops(
            self.commit("Page: a third line\n\nIt is drawn in the colour of the second."),
            'message:3: write "color", not "colour"',
        )
        self.assert_passes(self.commit("Page: a third line\n\nIt is drawn in the color of the second."))

    def test_what_git_strips_from_a_message_is_not_checked(self) -> None:
        # `commit -v` shows the editor the branch's name in a comment, and the diff, with the line taken out.
        self.git("checkout", "-q", "-b", "grey")
        self.write("page.js", "let c = 3;\n")
        self.script(self.repo.parent / "bin/editor", """sed -i '1s/^/Page: a third line/' "$1"; cp "$1" .git/edited""")
        self.env["GIT_EDITOR"] = "editor"
        self.assert_passes(self.git("commit", "-a", "-v", ok=False))
        edited = (self.repo / ".git/edited").read_text()
        self.assertIn("# On branch grey", edited)
        self.assertIn("-// The paint's colour", edited)

    def test_the_comment_character_can_be_another_one(self) -> None:
        self.git("config", "core.commentChar", ";")
        self.write("../message", "Page: a third line\n\n; On branch grey\n# In colour.\n")
        self.assert_stops(
            self.git("commit", "--allow-empty", "-F", "../message", ok=False), 'message:4: write "color", not "colour"'
        )

    def test_a_quoted_subject_is_not_checked_but_the_text_under_it_is(self) -> None:
        # The subject has to match the commit it names, which may be older than the check.
        for subject in ("fixup! Map: grey lines", "squash! fixup! Map: grey lines", 'Revert "Map: grey lines"'):
            with self.subTest(subject=subject):
                self.assert_passes(self.commit(subject, "--allow-empty"))
        self.assert_stops(
            self.commit("amend! Map: grey lines\n\nMap: greyed lines", "--allow-empty"),
            'message:3: write "grayed", not "greyed"',
        )

    def test_every_form_of_a_listed_word_is_found(self) -> None:
        forms = {
            "greys": "grays", "greyed": "grayed", "greyish": "grayish", "greyscale": "grayscale",
            "colours": "colors", "coloured": "colored", "colouring": "coloring", "colourful": "colorful",
            "recolour": "recolor", "uncoloured": "uncolored",
            "behaviour": "behavior", "behaviours": "behaviors", "behavioural": "behavioral",
            "neighbours": "neighbors", "neighbouring": "neighboring", "neighbourhood": "neighborhood",
            "favourites": "favorites", "favourable": "favorable", "honoured": "honored",
            "centre": "center", "centres": "centers", "centred": "centered", "centring": "centering",
            "recentred": "recentered", "metres": "meters", "kilometre": "kilometer", "fibre": "fiber",
            "licence": "license", "licences": "licenses", "defence": "defense",
            "labelled": "labeled", "labelling": "labeling", "unlabelled": "unlabeled",
            "cancelled": "canceled", "cancelling": "canceling", "dialled": "dialed", "dialling": "dialing",
            "signalled": "signaled", "modelling": "modeling", "travelled": "traveled", "tunnelled": "tunneled",
            "organise": "organize", "organised": "organized", "reorganising": "reorganizing", "deserialised": "deserialized",
            "organisation": "organization", "organisations": "organizations", "organisers": "organizers",
            "unrecognised": "unrecognized", "normalised": "normalized", "initialise": "initialize",
            "summarises": "summarizes", "minimised": "minimized", "customisation": "customization",
            "analyse": "analyze", "analysed": "analyzed", "practised": "practiced", "programmes": "programs",
        }
        self.write("words.txt", "".join(f"It is {word}.\n" for word in forms))
        self.assert_stops(self.commit(), *(
            f'words.txt:{number}: write "{form}", not "{word}"' for number, (word, form) in enumerate(forms.items(), 1)
        ))

    def test_a_word_inside_an_identifier_is_found(self) -> None:
        self.write("names.py", "\n".join([
            "lineColour = 1", "LINE_COLOURS = 2", "def set_centre(self): ...", "class HTMLColourBox: ...",
            ".is-greyed {}", "parts = 'one\\ncolour\\tgrey'", "Colour = Behaviour", "def test_cancelled(self): ...",
            "was_cancelled = task.done()", "ariaLabelled = 1", "neighbour2 = neighbour's",
        ]) + "\n")
        self.assert_stops(
            self.commit(),
            'names.py:1: write "Color", not "Colour"', 'names.py:2: write "COLORS", not "COLOURS"',
            'names.py:3: write "center", not "centre"', 'names.py:4: write "Color", not "Colour"',
            'names.py:5: write "grayed", not "greyed"',
            'names.py:6: write "color", not "colour"', 'names.py:6: write "gray", not "grey"',
            'names.py:7: write "Color", not "Colour"', 'names.py:7: write "Behavior", not "Behaviour"',
            'names.py:8: write "canceled", not "cancelled"', 'names.py:9: write "canceled", not "cancelled"',
            'names.py:10: write "Labeled", not "Labelled"',
            'names.py:11: write "neighbor", not "neighbour"', 'names.py:11: write "neighbor", not "neighbour"',
        )

    def test_words_that_only_contain_a_listed_one_pass(self) -> None:
        self.write("words.txt", "\n".join([
            "Greyhound greylag; licensed, licensing, a license; practice; cancellation, cancel, canceled.",
            "programmed programmer programming; parameter, symmetrical; analysis, analyses; emphasis, summaries.",
            "exercise otherwise promise raise revise advertise compromise precise; organism, organist, specialist.",
            "characteristic capitalism minimal optimist realism; controlled, called, installed, excelled, modeled.",
            "centrefold fibreglass; entrance; the label led on, a tunnel leading out; meters, center, colorado.",
            "See https://example.com/colour/grey.html, [this](https://example.com/licence) and www.example.com/centre .",
        ]) + "\n")
        self.assert_passes(self.commit("Words from https://example.com/colour"))

    def test_names_from_a_library_or_standard_pass(self) -> None:
        self.write("names.py", "\n".join([
            '<dialog aria-labelledby="title">', "box.ariaLabelledByElements = [title]",
            "except asyncio.CancelledError:", "from asyncio import CancelledError",
            "if not task.cancelled() and task.exception():", "task.cancelling()", "print('\\ncancelled()')",
        ]) + "\n")
        self.assert_passes(self.commit(
            "Tasks: raise CancelledError\n\nThe box has aria-labelledby, and task.cancelled() is read."
        ))
        self.write("names.py", "class PlayCancelledError(Exception): ...\nif self.was_cancelled(): ...\n")
        self.assert_stops(
            self.commit(),
            'names.py:1: write "Canceled", not "Cancelled"', 'names.py:2: write "canceled", not "cancelled"',
        )

    def test_only_added_lines_are_checked(self) -> None:
        upstream = "// The paint's colour, as it came from upstream.\n"
        self.write("old/list.txt", upstream * 3)
        self.write("gone.txt", upstream)
        self.git("add", "-A")
        self.git("commit", "-q", "--no-verify", "-m", "More of upstream's files")
        cases = {
            "an edit beside it": lambda: self.write("page.js", f"{upstream}let a = 10;\nlet b = 2;\n"),
            "its new indentation": lambda: self.write("page.js", f"if (a) {{\n    {upstream}}}\n"),
            "a rename": lambda: self.git("mv", "old/list.txt", "new list.txt"),
            "a deleted file": lambda: (self.repo / "gone.txt").unlink(),
            "a binary file": lambda: self.write("paint.png", b"\x89PNG\0 grey \xff\n colour\n"),
            "a mode change": lambda: (self.repo / "page.js").chmod(0o755),
        }
        for case, change in cases.items():
            with self.subTest(case):
                change()
                self.assert_passes(self.commit())

    def test_the_line_is_named_in_any_file(self) -> None:
        self.write("page.js", "// The paint's colour, as it came from upstream.\nlet a = 1;\n++ b/greys.txt\n-- grey\nlet b = 2;")
        self.write("a new file.txt", "One.\r\nTwo, in colour.\r\n")
        self.write("café.txt", b"\xe9 grey\x0c\x85 or colour")
        self.write('say "hi".txt', "grey\n")
        self.assert_stops(
            self.commit(),
            'a new file.txt:2: write "color", not "colour"',
            'café.txt:1: write "gray", not "grey"', 'café.txt:1: write "color", not "colour"',
            'page.js:3: write "grays", not "greys"', 'page.js:4: write "gray", not "grey"',
            'say \\"hi\\".txt:1: write "gray", not "grey"',
        )

    def test_the_first_commit_of_a_repo_is_checked(self) -> None:
        self.git("checkout", "-q", "--orphan", "new")
        self.assert_stops(self.commit(), 'page.js:1: write "color", not "colour"')

    def test_a_users_diff_settings_change_nothing(self) -> None:
        for setting in ("color.ui=always", "diff.noprefix=true", "diff.mnemonicPrefix=true", "diff.external=true",
                        "diff.renames=false", "diff.interHunkContext=9", "diff.wordRegex=."):
            self.git("config", *setting.split("="))
        self.git("mv", "page.js", "sheet.js")
        self.assert_passes(self.commit())
        self.write("sheet.js", "// The paint's colour, as it came from upstream.\n// Greyed.\nlet a = 1;\nlet b = 2;\n// Grey.\n")
        self.assert_stops(
            self.commit(), 'sheet.js:2: write "Grayed", not "Greyed"', 'sheet.js:5: write "Gray", not "Grey"'
        )

    def test_commits_already_made_can_be_checked(self) -> None:
        self.git("checkout", "-q", "-b", "work")
        for name, text, message in (("one.txt", "One, in colour.\nGrey.\n", "One"), ("two.txt", "Two.\n", "Two, greyed"),
                                    ("one.txt", "One, in color.\nGrey.\n", "One: fix\n\n# Labelled.")):
            self.write(name, text)
            self.git("add", "-A")
            self.git("commit", "-q", "--no-verify", "-m", message)
        fix, two = self.git("log", "-2", "--format=%h").stdout.split()
        self.git("checkout", "-q", "main")
        self.write("page.js", "let a = 1;\n")
        self.git("commit", "-q", "-a", "-m", "Meanwhile on main")
        self.git("checkout", "-q", "work")
        self.assert_stops(
            self.since("main"),
            'one.txt:2: write "Gray", not "Grey"',
            f'{fix} message:3: write "Labeled", not "Labelled"', f'{two} message:1: write "grayed", not "greyed"',
        )
        self.assert_passes(self.since("HEAD"))
        self.assertNotEqual(self.since("no-such-commit").returncode, 0)

    def test_a_rebase_can_run_it_on_each_commit(self) -> None:
        self.write("one.txt", "One.\n")
        self.assert_passes(self.commit("One"))
        self.write("two.txt", "Two.\n")
        self.assert_passes(self.commit("Two"))
        self.write("one.txt", "One, in colour.\n")
        self.git("add", "-A")
        self.git("commit", "-q", "--no-verify", "-m", "fixup! One")
        self.env["GIT_SEQUENCE_EDITOR"] = ":"
        check = f"python3 '{HOOKS}/spelling.py' since HEAD~1"
        rebase = self.git("rebase", "-i", "--autosquash", "--exec", check, "HEAD~3", ok=False)
        self.assert_stops(rebase, 'one.txt:1: write "color", not "colour"')
        self.assertEqual(self.git("log", "-1", "--format=%s").stdout, "One\n")

    def test_the_check_and_its_test_may_hold_the_words(self) -> None:
        for name in (".githooks/spelling.py", "tests/test_spelling.py"):
            self.write(name, (HOOKS.parent / name).read_text() + "# grey\n")
        self.assert_passes(self.commit())
        self.write("CODING_STANDARDS.md", "Write gray, not grey.\n")
        self.assert_stops(self.commit(), 'CODING_STANDARDS.md:1: write "gray", not "grey"')

    def test_a_commit_can_allow_the_name_it_adds(self) -> None:
        # The hook git runs can be another checkout's; the branch's own word list counts.
        self.write("feed.py", 'row["feedColour"]\n')
        checker = (HOOKS / "spelling.py").read_text()
        self.assert_stops(self.commit(), 'feed.py:1: write "Color", not "Colour"')
        names = "ALLOWED = [re.compile(name) for name in ("
        self.assertIn(names, checker)
        self.write(".githooks/spelling.py", checker.replace(names, names + r'r"\bfeedColour\b", '))
        self.assert_passes(self.commit("Read feedColour"))


if __name__ == "__main__":
    unittest.main()
