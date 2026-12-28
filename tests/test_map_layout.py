"""Where the network map puts its cards, boxes and lines (#327), in plain node: no browser and no npm packages.

The states are the map check's (tools/map-check/states.js), so one added there is tested here too. tests/map_layout/ has the
rest: page.js loads the map's scripts, drawing.js has what a layout draws, and check.js the rules and what the layout is given.
There is no page: a layout that reads one fails every test here (#328). Real fonts, colors, slides and CSS are left to
tools/map-check.sh, in a browser.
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

# Wide maps on which three open branches (`branches-three`) each have a row of their own, and their lines little room: beside a box
# as wide as the map, over the first row of pills, and in windows of 1250 to 1330 px.
BRANCH_STAGES = {"cards": [826, 850, 1000, 1100, 1174, 1400], "section": [530, 560, 657, 808, 890]}

# What the rules find wrong today and isn't fixed yet: (map, windows, state, rule, lines, what the rule says). One that no
# longer fails is an error too: take it out.
KNOWN: list[tuple[str, tuple[str, ...], str, str, str, str]] = []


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
        no_roles = [{**node, "role": ""} for node in nodes]
        cls.asked = {
            "maps": [
                {"name": "cards", "cards": True, "nodes": nodes, "stages": STAGES["cards"]},
                {"name": "section", "cards": False, "nodes": without_hubs, "stages": STAGES["section"]},
            ],
            "branches": {
                "cards": [nodes, True, {str(width): width for width in BRANCH_STAGES["cards"]}],
                "section": [without_hubs, False, {str(width): width for width in BRANCH_STAGES["section"]}],
                "no roles": [no_roles, False, {"675": 675}],
            },
            # The nodes, whether the map has cards, and the one hub it is for.
            "orders": {
                "cards": [nodes, True, ""], "section": [without_hubs, False, ""], "one hub": [without_hubs, False, "1993"],
                "no roles": [no_roles, False, ""], "no roles, one hub": [no_roles, False, "1993"],
            },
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

    def test_each_node_is_in_its_place_in_what_the_map_check_leaves_out(self) -> None:
        """Links of a repeater's own, a bridge kept out of its hub, and the map of one hub (check.js's MORE_STATES)."""
        for name, checked in self.answer["maps"].items():
            no_links = {"1994": [], "1995": [], "1997": []}
            # Only a map with cards sets the node a hub dialed out to apart, and says who is keyed beyond it.
            linked = {"1993:dialed": ["1983"], "1993:nodes": ["1981"]} if name == "cards" else {"1993:nodes": ["1983", "1981"]}
            beyond = {**linked, "1993:dialed": ["1983 via"]} if name == "cards" else linked
            own, talking = {"1991:own": ["N0XAA", "1957", "1958"]}, {"1991:own": ["1957", "N0XAA", "1958"]}
            wanted = {
                "own-links": {
                    "bands": {"1993": ["1991", "1992"], **no_links, "": ["1990", "1996", "1988"]}, "unlinked": [],
                    "boxes": {**linked, **talking}, "branches": {"1991|1957": ["1975", "1980"]},
                },
                "bridge-out": {
                    "bands": {"1993": ["1991", "1992", "1988"], **no_links, "": ["1990", "1996"]}, "unlinked": ["1988"],
                    "boxes": {**beyond, **own}, "branches": {},
                },
                "one-hub": {"bands": {"1993": ["1991", "1992"]}, "unlinked": [], "boxes": {**linked, **own}, "branches": {}},
            }
            for stage, places in checked["places"].items():
                for state, place in places.items():
                    with self.subTest(map=name, stage=stage, state=state):
                        self.assertEqual(place, wanted[state])

    def test_the_lines_of_three_open_branches_keep_clear(self) -> None:
        """#336: they were squeezed against the map's edge, and into the room over a row of pills."""
        found = {
            name: [f"{one['stage']} px: {one['lines']}: {one['why']}" for one in checked["failures"] if one["rule"] != "set up"]
            for name, checked in self.answer["branches"].items()
        }
        # A site without roles keeps its drawing.
        kept = ["675 px: branch 1993|1981: 3 px from the map's edge, under 4"]
        self.assertEqual(found, {"cards": [], "section": [], "no roles": kept})

    def test_hubs_are_in_an_order_that_keeps_their_brackets_from_crossing(self) -> None:
        """#335: 1993 is joined to the other three, and 1994 to 1995 and 1997, so 1994 goes between those two."""
        hubs = {"1993", "1994", "1995", "1997"}
        orders = {name: [node for node in order if node in hubs] for name, order in self.answer["orders"].items()}
        page = ["1993", "1994", "1995", "1997"]
        between = ["1993", "1995", "1994", "1997"]
        # A site without roles keeps the page's order.
        self.assertEqual(orders, {
            "cards": between, "section": between, "one hub": between, "no roles": page, "no roles, one hub": page,
        })

    def test_a_shortened_line_ends_on_the_line(self) -> None:
        """#296: a talker's joint sat 5 px above or below its line, which was askew by what was left of a slide."""
        slanted, nearly_flat = self.answer["shortened"]
        self.assertEqual(slanted, [[0, 0], [36, 27]])
        self.assertAlmostEqual(nearly_flat[-1][0], 195, places=3)
        self.assertAlmostEqual(nearly_flat[-1][1], 0.0125, places=3)


if __name__ == "__main__":
    unittest.main()
