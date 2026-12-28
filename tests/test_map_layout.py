"""Where the network map puts its cards, boxes and lines (#327), in plain node: no browser and no npm packages.

The states are the map check's (tools/map-check/states.js), so one added there is tested here too. tests/map_layout/ has the
rest: page.js the stubs for the page, drawing.js what a layout draws, and check.js the rules. Real fonts, colors, slides and
CSS are left to tools/map-check.sh, in a browser.
"""

import json
import shutil
import subprocess
import unittest
from pathlib import Path

from asl_rm.config import load_settings

REPO = Path(__file__).resolve().parent.parent
GIVE_UP = 300  # seconds: only a run that hangs takes this long

# How wide the map is in a window of each of the map check's widths, in the hub demo and in the same site without hubs.
STAGES = {
    "cards": {"1440": 922, "390": 350, "360": 320},
    "section": {"1440": 824, "390": 350, "360": 320},
}

# What the rules find wrong today and isn't fixed yet: (map, windows, state, rule, lines, what the rule says). One that no
# longer fails is an error too: take it out.
ALL = ("1440", "390", "360")
BRACKETS = "join 1993-1995 / join 1994-1997"
TALKERS = "line of 1993|N0XGA / line of 1993|N0XHA"
KNOWN = [
    # Five joins between four hubs: two brackets cross, and in the wide form two turn in one gap between two bands.
    ("cards", ALL, "four-hubs", "crossing", BRACKETS, "cross"),
    ("section", ALL, "four-hubs", "crossing", BRACKETS, "cross"),
    ("cards", ("1440",), "four-hubs", "gap", "join 1993-1997 / join 1994-1997", "7.3 px apart, under 12"),
    ("cards", ("1440",), "four-hubs", "gap", "join 1993-1997", "7.3 px from 1996, under 8"),
    # Three open branches in one row, on rows of their own below: their lines are squeezed into the map's padding. With the
    # browser's fonts it shows in windows of 1250 to 1330 px (tools/map-check/states.js).
    ("cards", ("1440",), "branches-three", "gap", "branch 1993|1957", "3 px from the map's edge, under 4"),
    # Two talkers in one crowded box of the section map. Out of view they have one line between them, and with their row cut
    # the second one's runs over the first one's pill.
    ("section", ALL, "crowd-two", "crossing", TALKERS, "share a stretch"),
    ("section", ALL, "crowd-two", "gap", TALKERS, "0 px apart, under 6"),
    ("section", ALL, "crowd-two", "gap", "line of 1993|N0XHA", "runs over N0XGA"),
    ("section", ALL, "crowd-two", "gap", "line of 1993|N0XHA", "runs over N0XHA"),
    # On a phone they share the lane left of the second box, in view too.
    ("section", ("390", "360"), "crowd-two", "crossing", TALKERS, "cross"),
]


def demo_nodes() -> list[dict[str, str]]:
    """The hub demo's nodes, which the states are about, in the page's order."""
    settings = load_settings(REPO / "config" / "hub-demo" / "asl-rm.ini")
    found = []
    for node in sorted(settings.monitored_ids(), key=settings.display_key):
        info = settings.node_info(node)
        found.append({"id": node, "role": info.role, "label": info.label, "operator": info.operator})
    return found


@unittest.skipUnless(shutil.which("node"), "the map's layout runs in node")
class MapLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        nodes = demo_nodes()
        # Only a site without hubs has the section map. Its repeaters are cards beside a node with no role.
        without_hubs = [{**node, "role": "" if node["role"] == "hub" else node["role"]} for node in nodes]
        cls.asked = {
            "maps": [
                {"name": "cards", "cards": True, "nodes": nodes, "stages": STAGES["cards"]},
                {"name": "section", "cards": False, "nodes": without_hubs, "stages": STAGES["section"]},
            ],
            # A line whose last piece is askew, and one that is askew by the half pixel a slide used to leave.
            "shortened": [[[[0, 0], [40, 30]], 5], [[[0, 0.5], [200, 0]], 5]],
        }
        run = subprocess.run(
            ["node", str(REPO / "tests" / "map_layout" / "run.js")],
            input=json.dumps(cls.asked), capture_output=True, text=True, timeout=GIVE_UP,
        )
        if run.returncode:
            raise AssertionError(f"node gave up:\n{run.stderr}")
        cls.answer = json.loads(run.stdout)

    def failures(self) -> dict[tuple[str, ...], int]:
        """Everything the rules found, and how far the box was scrolled where it was found first."""
        return {
            (name, found["stage"], found["state"], found["rule"], found["lines"], found["why"]): found["at"]
            for name, checked in self.answer["maps"].items() for found in checked["failures"]
        }

    def known(self) -> set[tuple[str, ...]]:
        return {(name, stage, *rest) for name, stages, *rest in KNOWN for stage in stages}

    def test_every_state_keeps_the_rules(self) -> None:
        wrong = [
            f"{name} map, {stage} px, {state}, scrolled {at}: {': '.join(filter(None, (rule, lines, why)))}"
            for (name, stage, state, rule, lines, why), at in self.failures().items()
            if (name, stage, state, rule, lines, why) not in self.known()
        ]
        self.assertEqual(wrong, [], "\n" + "\n".join(wrong))

    def test_what_is_known_to_be_wrong_still_is(self) -> None:
        self.assertEqual(self.known() - set(self.failures()), set(), "fixed: take it out of KNOWN")

    def test_a_wide_window_has_the_wide_form_and_a_phone_its_own(self) -> None:
        for name, checked in self.answer["maps"].items():
            with self.subTest(map=name):
                self.assertEqual(checked["forms"], {"1440": ["wide"], "390": ["phone"], "360": ["phone"]})

    def test_a_shortened_line_ends_on_the_line(self) -> None:
        """#296: a talker's joint sat 5 px above or below its line, which was askew by what was left of a slide."""
        slanted, nearly_flat = self.answer["shortened"]
        self.assertEqual(slanted, [[0, 0], [36, 27]])
        self.assertAlmostEqual(nearly_flat[-1][0], 195, places=3)
        self.assertAlmostEqual(nearly_flat[-1][1], 0.0125, places=3)


if __name__ == "__main__":
    unittest.main()
