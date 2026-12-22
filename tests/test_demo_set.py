"""tools/demo.sh --set: a demo with any setting changed (#219). Run through the script's own command line."""

import configparser
import json
import shutil
import subprocess
import unittest
import urllib.request
from pathlib import Path

import test_demo_stop as stops

# Forms the demo configs don't hold: a "key: value" line, a value over several lines, a commented-out key and the same
# key in another section.
CRAFTED = """
; kept: about the site
[site]
Title: Old title
welcome = First line,
    second line,
; kept: inside the value

    third line.
# callsign = N0OLD
location = Demo bench
; kept: at the end

[dvswitch]
callsign = N0ELSE
"""


@unittest.skipUnless(stops.DEMO.is_file(), "no tools/demo.sh in this tree")
@unittest.skipUnless(shutil.which("bash") and shutil.which("curl"), "demo.sh needs bash and curl")
class DemoSetTests(unittest.TestCase):
    # The same throwaway state folder, free port and clean-up as the stop tests, without running them twice.
    setUp = stops.DemoStopTests.setUp
    demo = stops.DemoStopTests.demo
    end_all = stops.DemoStopTests.end_all
    processes = stops.DemoStopTests.processes
    wait_until = stops.DemoStopTests.wait_until

    def scratch(self, kind: str = "stock") -> Path:
        """The smelite.ini of the demo started on this test's port."""
        config = self.state / str(self.port) / "config"
        return config / ("hub-demo/smelite.ini" if kind == "hub" else "smelite.ini")

    def read(self, kind: str = "stock") -> configparser.ConfigParser:
        """The scratch ini as the dashboard reads it (strict: a key or section written twice is an error)."""
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(self.scratch(kind), encoding="utf-8")
        return parser

    def crafted(self, ini: str) -> None:
        """Run a copy of demo.sh from a tree of its own, whose stock ini ends with these lines instead of [site]."""
        repo = stops.DEMO.parent.parent
        tree = self.state.parent / "tree"
        (tree / "tools").mkdir(parents=True)
        shutil.copy(stops.DEMO, tree / "tools")
        shutil.copytree(repo / "config", tree / "config")
        for name in ("smelite", "web"):
            (tree / name).symlink_to(repo / name)
        path = tree / "config" / "smelite.ini"
        before, rest = path.read_text(encoding="utf-8").split("[site]\n")
        path.write_text(before + rest[rest.index("[nodes]"):] + ini, encoding="utf-8")
        script = str(tree / "tools" / "demo.sh")
        self.demo = lambda *args: subprocess.run(
            [script, *map(str, args)], env=self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True
        )

    def served(self, kind: str, *args: str) -> dict:
        """Start a demo; the startup data it sends a logged-out page."""
        result = self.demo("start", kind, self.port, *args)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/bootstrap", timeout=stops.GIVE_UP) as reply:
            return json.load(reply)

    def test_set_turns_the_network_map_off(self):
        self.assertNotIn("network_map", self.served("hub", "--set", "site.network_map=no"))

    def test_set_opens_the_network_beyond_the_links(self):
        self.assertEqual(self.served("hub", "--set", "site.network_map=asl")["network_map"], "asl")

    def test_several_settings_and_public_go_in_the_order_given(self):
        sent = self.served(
            "hub", "--set", "server.public=none", "--set", "site.title=First", "--public", "limited",
            "--set", "site.callsign=N0XXX", "--set", "site.title=Last",
        )
        self.assertEqual((sent["public"], sent["title"], sent["callsign"]), ("limited", "Last", "N0XXX"))
        self.assertIn("; The network map (off unless set)", self.scratch("hub").read_text(encoding="utf-8"))

    def test_set_server_public_is_what_public_does(self):
        inis = []
        for args in (("--public", "limited"), ("--set", "server.public=limited")):
            self.assertEqual(self.served("stock", *args)["public"], "limited")
            inis.append(self.scratch().read_text(encoding="utf-8"))
            self.assertEqual(self.demo("stop", self.port).returncode, 0)
            self.wait_until(lambda: not self.processes(), "the first demo to end")
        self.assertEqual(inis[0], inis[1])

    def test_a_value_reaches_the_dashboard_as_written(self):
        value = r"100% a=b / c & d | e \1 $HOME # ; 'f' \"g\""
        sent = self.served("stock", "--set", f"site.welcome=  {value}  ", "--set", "site.location=")
        self.assertEqual((sent["welcome"], sent["location"]), (value, ""))

    def test_a_key_or_section_the_ini_lacks_is_added(self):
        sent = self.served(
            "stock", "--set", "site.site_tag=HDC", "--set", "history.stats_page=yes",
            "--set", "history.keep_days=7", "--set", "sessions.enabled=yes",
        )
        self.assertEqual((sent["stats_page"], sent["sessions"]), (True, True))
        parser = self.read()
        self.assertEqual(parser["site"]["site_tag"], "HDC")
        self.assertEqual(dict(parser["history"]), {"stats_page": "yes", "keep_days": "7"})

    def test_only_the_named_key_of_the_named_section_changes(self):
        self.crafted(CRAFTED)
        sent = self.served(
            "stock", "--set", "site.TITLE=New title", "--set", "site.welcome=One line", "--set", "site.callsign=N0XXX",
        )
        self.assertEqual(
            (sent["title"], sent["welcome"], sent["callsign"], sent["location"]),
            ("New title", "One line", "N0XXX", "Demo bench"),
        )
        self.assertEqual(self.read()["dvswitch"]["callsign"], "N0ELSE")
        text = self.scratch().read_text(encoding="utf-8")
        for line in ("; kept: about the site", "; kept: inside the value", "# callsign = N0OLD", "; kept: at the end"):
            self.assertIn(line, text)

    def test_a_bad_form_is_refused_before_anything_starts(self):
        bad = ["nokey", "site.title", "title=x", ".title=x", "site.=x", "site. =x", " .title=x", "site.a:b=x",
               "site.#title=x", "site.[title=x", "[site].title=x", "", "site.title=a\nb"]
        for args in [["--set", setting] for setting in bad] + [["--set"], ["--public"]]:
            with self.subTest(args=args):
                result = self.demo("start", "stock", self.port, *args)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn("tools/demo.sh start", result.stdout)
                self.assertFalse(self.state.exists())

    def test_the_usage_text_covers_set(self):
        printed = self.demo().stdout
        self.assertIn("[--set SECTION.KEY=VALUE]", printed)
        self.assertIn("--public X is --set server.public=X", printed)
        self.assertNotIn("set -euo", printed)


if __name__ == "__main__":
    unittest.main()
