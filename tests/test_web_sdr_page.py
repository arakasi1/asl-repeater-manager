"""The dock's logic (#397) in plain node, without a page: what the waterfall decodes to, where a frequency goes, how settings
that come in parts add up, and what a connection does and may send.

The captures of a real Web SDR in tests/web_sdr/ are the standard. tests/web_sdr_page/run.js has the scripts and a
connection whose socket and clock are made up. What only a browser can show is tools/web-sdr-check.sh's.
"""

import base64
import json
import re
import shutil
import struct
import subprocess
import unittest
from pathlib import Path

from web_sdr_viewer import capture, captured

from asl_rm.demo_air import DMR, FM, Band, Signal, waterfall_line
from asl_rm.web_sdr import megahertz

REPO = Path(__file__).resolve().parent.parent
GIVE_UP = 120  # seconds: only a run that hangs takes this long


def node(**asked) -> dict:
    """What run.js says to these calls and connections. Bytes go over as base64."""
    run = subprocess.run(
        ["node", str(REPO / "tests" / "web_sdr_page" / "run.js")], capture_output=True, text=True, timeout=GIVE_UP,
        input=json.dumps(asked, default=lambda data: {"base64": base64.b64encode(data).decode()}),
    )
    if run.returncode:
        raise AssertionError(f"node gave up:\n{run.stderr}")
    return json.loads(run.stdout)


def call(name: str, *given):
    return node(calls=[[name, *given]])["calls"][0]


@unittest.skipUnless(shutil.which("node"), "the page's scripts run in node")
class WaterfallTests(unittest.TestCase):
    def lines(self, name: str) -> list[list[float]]:
        """Every line in a capture, as the page decodes them."""
        found = capture(name)
        messages = [base64.b64decode(message["binary"]) for message in found["messages"]]
        answers = node(calls=[["webSdrLines", message[1:], found["settings"]] for message in messages])["calls"]
        return [line for answer in answers for line in answer]

    def test_compressed_lines_of_a_real_one(self) -> None:
        """Two lines in one message among them."""
        for name, count in (("waterfall-2m", 4), ("waterfall-uhf", 4), ("waterfall-two-lines", 2)):
            with self.subTest(capture=name):
                wanted = [[value for (value,) in struct.iter_unpack("<h", base64.b64decode(line))]
                          for line in capture(name)["expected"]["hundredths_of_a_db"]]
                self.assertEqual(len(wanted), count)
                self.assertEqual([[round(level * 100) for level in line] for line in self.lines(name)], wanted)

    def test_uncompressed_lines_of_a_real_one(self) -> None:
        lines = self.lines("waterfall-2m-none")
        for line, first in zip(lines, capture("waterfall-2m-none")["expected"]["first_bins_db"], strict=True):
            self.assertEqual(len(line), 1024)
            for level, wanted in zip(line, first):
                self.assertAlmostEqual(level, wanted, delta=0.001)  # they are rounded

    def test_what_isnt_whole_lines_gives_none(self) -> None:
        settings = capture("waterfall-2m")["settings"]
        line = captured("waterfall-2m")[0][1:]
        for what, data, known in (
            ("cut off", line[:-1], settings), ("of another size", line, {**settings, "fft_size": 1024}), ("nothing", b"", settings),
            ("before the settings", line, {}), ("compressed in a way we don't know", line, {**settings, "fft_compression": "new"}),
        ):
            with self.subTest(what):
                self.assertEqual(call("webSdrLines", data, known), [])

    def test_signals_are_where_they_are(self) -> None:
        """A real one's and the made-up one's, each at its own frequency and nowhere else."""
        vhf = Band("2 m", 146_900_000, 2_400_000, 146_520_000)
        made_up = [Signal(147_300_000, FM, -18), Signal(146_520_000, FM, -34), Signal(147_180_000, DMR, -27)]
        settings = {"fft_size": 4096, "fft_compression": "adpcm", "center_freq": vhf.center, "samp_rate": vhf.rate}
        real = capture("waterfall-2m")
        calls = [146_400_000, 147_600_000]  # an M17 and a DMR call come and go in the capture, and it doesn't say when
        for what, line, known, frequencies, others in (
            ("real", self.lines("waterfall-2m")[0], real["settings"],
             [*real["expected"]["fm_signals"], *(carrier["frequency"] for carrier in real["expected"]["carriers"])], calls),
            ("made up", call("webSdrLines", waterfall_line(vhf, made_up), settings)[0], settings, [one.frequency for one in made_up], []),
        ):
            band = call("webSdrBand", known, [])
            loud = {index / len(line) for index, level in enumerate(line) if level > -58}
            places = node(calls=[["webSdrPlace", band, frequency] for frequency in frequencies + others])["calls"]
            near = 8000 / known["samp_rate"]
            with self.subTest(what):
                for place in places[:len(frequencies)]:
                    self.assertTrue(any(abs(place - one) < near / 8 for one in loud), f"nothing at {place}")
                self.assertEqual([one for one in loud if all(abs(place - one) > near for place in places)], [])

    def test_a_pixel_shows_the_strongest_of_its_bins(self) -> None:
        line = [-60, -61, -20, -62, -63, -64, -65, -10]
        self.assertEqual(call("webSdrStrongest", line, 4), [-60, -20, -63, -10])
        self.assertEqual(call("webSdrStrongest", line, 3), [-60, -20, -10])
        self.assertEqual(call("webSdrStrongest", [-60, -20], 4), [-60, -60, -20, -20])

    def test_colors_run_from_the_lowest_level_to_the_highest(self) -> None:
        def brightness(levels: list, known: dict) -> list[int]:
            return [sum(color >> shift & 255 for shift in (0, 8, 16)) for color in call("webSdrColors", levels, len(levels), known)]
        known = {"waterfall_levels": {"min": -90, "max": -10}}
        steps = brightness([-90, -70, -50, -30, -10], known)
        self.assertEqual(steps, sorted(set(steps)))
        self.assertEqual(brightness([-200, 20], known), [steps[0], steps[-1]])
        self.assertEqual(brightness([-88, -20], {}), [steps[0], steps[-1]], "the usual levels, where it names none")
        for wrong in (None, {}, {"min": "low", "max": 0}, {"min": -20, "max": -20}):
            self.assertEqual(brightness([-88, -20], {"waterfall_levels": wrong}), [steps[0], steps[-1]])
        self.assertTrue(all(color >> 24 == 255 for color in call("webSdrColors", [-60, -20], 2, {})), "opaque")


@unittest.skipUnless(shutil.which("node"), "the page's scripts run in node")
class BandTests(unittest.TestCase):
    """What a Web SDR's settings say of the band, and where things go on it."""

    vhf = {"sdr_id": "vhf", "profile_id": "2m", "center_freq": 146_900_000, "samp_rate": 2_400_000}
    profiles = [{"id": "vhf|2m", "name": "VHF 2 m"}, {"id": "uhf|2m", "name": "other"}]

    def test_the_name_and_the_real_range(self) -> None:
        self.assertEqual(call("webSdrBand", self.vhf, self.profiles), {"name": "VHF 2 m", "low": 145_700_000, "high": 148_100_000})
        self.assertEqual(call("webSdrBand", self.vhf, [])["name"], "", "the lines can come before the names")

    def test_no_band_without_a_center_and_a_rate(self) -> None:
        for key in ("center_freq", "samp_rate"):
            for wrong in (None, "146900000", 0, {}):
                with self.subTest(key=key, value=wrong):
                    self.assertIsNone(call("webSdrBand", {**self.vhf, key: wrong}, self.profiles))

    def test_a_range_is_written_as_short_as_it_is_right(self) -> None:
        for low, high, wanted in ((145_700_000, 148_100_000, "145.7–148.1 MHz"), (442_976_000, 445_024_000, "442.976–445.024 MHz"),
                                  (146_000_000, 148_000_000, "146.0–148.0 MHz"), (145_750_000, 147_250_000, "145.75–147.25 MHz")):
            self.assertEqual(call("webSdrRange", {"low": low, "high": high}), wanted)
        for frequency, wanted in ((147_300_000, "147.300"), (446_006_250, "446.00625"), (146_512_500, "146.5125")):
            self.assertEqual(call("webSdrChannel", frequency), wanted)

    def test_a_node_is_placed_by_the_servers_rule(self) -> None:
        """The first number with a decimal point, as web_sdr.megahertz has it, which tells admins of a node with none."""
        for text, wanted in (("146.940", 146_940_000), ("2 m 146.940", 146_940_000), ("147.300 MHz + 600, 448.5", 147_300_000),
                             ("447", None), ("", None), ("simplex", None), (None, None)):
            with self.subTest(text):
                self.assertEqual(call("webSdrFrequency", text), wanted)
                ours = megahertz(text or "")
                self.assertEqual(ours and round(ours * 1e6), wanted)

    def test_two_on_one_frequency_share_a_mark(self) -> None:
        nodes = [{"name": "Ridge Hill", "frequency": "147.300"}, {"name": "Hub", "frequency": ""}, {"name": "Mesa Peak", "frequency": "448.500"},
                 {"name": "Canyon Point", "frequency": "147.3000 MHz"}, {"name": "Valley", "frequency": "146.940"}]
        self.assertEqual(call("webSdrPlaced", nodes), [
            {"frequency": 146_940_000, "names": ["Valley"]}, {"frequency": 147_300_000, "names": ["Ridge Hill", "Canyon Point"]},
            {"frequency": 448_500_000, "names": ["Mesa Peak"]},
        ])

    def test_what_is_in_the_band_is_between_its_ends(self) -> None:
        band = {"low": 145_700_000, "high": 148_100_000}
        self.assertEqual([call("webSdrPlace", band, at) for at in (145_700_000, 146_900_000, 148_100_000)], [0, 0.5, 1])
        self.assertEqual([call("webSdrWithin", band, at) for at in (145_699_999, 145_700_000, 147_300_000, 148_100_001)], [False, True, True, False])

    def test_the_scale_has_round_numbers_with_room_for_each(self) -> None:
        band = {"low": 145_700_000, "high": 148_100_000}
        wide = call("webSdrTicks", band, 1440)
        self.assertEqual([tick["text"] for tick in wide],
                         ["145.8", "146.0", "146.2", "146.4", "146.6", "146.8", "147.0", "147.2", "147.4", "147.6", "147.8", "148.0"])
        self.assertEqual(wide[6]["frequency"], 147_000_000)
        self.assertEqual([tick["text"] for tick in call("webSdrTicks", band, 660)], ["146.0", "146.5", "147.0", "147.5", "148.0"])
        self.assertEqual(call("webSdrTicks", {"low": 146_990_000, "high": 147_014_000}, 700)[0]["text"], "146.995")

    def test_names_keep_clear_of_each_other_and_of_the_edges(self) -> None:
        def lay(*marks: tuple[float, float], across: float = 1000) -> list[tuple[float, float]]:
            given = [{"at": at, "width": width} for at, width in marks]
            return [(one["left"], one["width"]) for one in call("webSdrSpread", given, across, 4)]
        self.assertEqual(lay((500, 100)), [(450, 100)])
        self.assertEqual(lay((5, 100), (995, 80)), [(0, 100), (920, 80)], "not cut off at the edge")
        self.assertEqual(lay((500, 100), (500, 100)), [(398, 100), (502, 100)], "as far to each side")
        self.assertEqual(lay((960, 100), (990, 100), (300, 50))[:2], [(796, 100), (900, 100)])
        self.assertEqual(lay((960, 100), (990, 100), (300, 50))[2], (275, 50), "in any order")
        crowded = lay(*[(at, 120) for at in range(0, 1000, 50)])
        ends = [left + width for left, width in crowded]
        self.assertGreaterEqual(crowded[0][0], 0)
        self.assertLessEqual(ends[-1], 1000.01)
        self.assertTrue(all(left >= end + 3.99 for (left, _), end in zip(crowded[1:], ends)), crowded)


GREETING = "CLIENT DE SERVER server=openwebrx version=v1.2.135"
VHF = {"name": "VHF 2 m", "low": 145_700_000, "high": 148_100_000}
VHF_UNNAMED = {**VHF, "name": ""}


def came(name: str) -> list[list]:
    """A capture as steps of a connection: what the other side sent."""
    return [["binary", base64.b64encode(message).decode()] if isinstance(message, bytes) else ["text", message] for message in captured(name)]


def config(**settings) -> list:
    return ["text", {"type": "config", "value": settings}]


@unittest.skipUnless(shutil.which("node"), "the page's scripts run in node")
class ConnectionTests(unittest.TestCase):
    def run_steps(self, *steps: list) -> dict:
        return node(links=[[["open"], *steps]])["links"][0]

    def after_opening(self, *steps: list) -> tuple[list, dict]:
        """What the page is told from these steps on, after a whole opening, with lines counted once in a row."""
        opening = came("opening")
        before = len(self.run_steps(*opening)["log"])
        found = self.run_steps(*opening, *steps)
        del found["settings"]["waterfall_colors"]  # the captures' sums leave it out
        told = []
        for entry in found["log"][before:]:
            if entry[0] != "line" or not told or told[-1][0] != "line":
                told.append(entry)
        return told, found["settings"]

    def test_an_opening(self) -> None:
        """It says hello, and has the band before the first line and its name after."""
        found = self.run_steps(*came("opening"))
        self.assertEqual(found["log"][0], ["asked", "ws://sdr.example/ws/"])
        hello = found["log"][1]
        self.assertEqual(hello[0], "sent")
        self.assertRegex(hello[1], r"^SERVER DE CLIENT client=\S+ type=receiver$")
        self.assertEqual(found["log"][2:], [["band", VHF_UNNAMED], *[["line", 4096]] * 3, ["band", VHF]])
        self.assertEqual(self.after_opening()[1], capture("opening")["expected"]["settings_after"])
        self.assertEqual(found["version"], "1.2.135")

    def test_a_band_change(self) -> None:
        """It comes in two parts: no band in between, whose center would be the old one's."""
        told, settings = self.after_opening(*came("band-change"))
        self.assertEqual(told, [["band", None], ["band", {"name": "VHF 70 cm", "low": 442_976_000, "high": 445_024_000}], ["line", 4096]])
        self.assertEqual(settings, capture("band-change")["expected"]["settings_after"])

    def test_the_parts_of_a_band_change_in_the_other_order(self) -> None:
        told, _ = self.after_opening(config(center_freq=444_000_000, start_offset_freq=40_000), config(profile_id="70cm", samp_rate=2_048_000))
        self.assertEqual(told, [["band", None], ["band", {"name": "VHF 70 cm", "low": 442_976_000, "high": 445_024_000}]])

    def test_a_change_of_one_part_alone(self) -> None:
        """An admin moves the center, or another band has the same one: nothing more comes, so it waits only a moment."""
        line = came("waterfall-2m")[0]
        moved = {**VHF, "low": 145_800_000, "high": 148_200_000}
        for what, change, wanted in (("center", {"center_freq": 147_000_000}, moved), ("rate", {"samp_rate": 2_000_000}, {**VHF, "low": 145_900_000, "high": 147_900_000}),
                                     ("name", {"profile_id": "70cm"}, {**VHF, "name": "VHF 70 cm"})):
            with self.subTest(what):
                told, _ = self.after_opening(config(**change), line, ["wait", 299], line, ["wait", 1], line)
                self.assertEqual(told, [["band", None], ["band", wanted], ["line", 4096]], "a line meanwhile could be of either band")

    def test_settings_that_leave_the_band_alone(self) -> None:
        told, settings = self.after_opening(config(waterfall_levels={"min": -70, "max": -10}, sdr_id="vhf", squelch_auto_margin=None))
        self.assertEqual(told, [])
        self.assertEqual(settings["waterfall_levels"], {"min": -70, "max": -10})
        self.assertNotIn("squelch_auto_margin", settings)

    def test_another_radio(self) -> None:
        """The first part has the old radio's name and no band at all."""
        told, settings = self.after_opening(*came("radio-change"))
        self.assertEqual(told, [["band", None], ["band", {"name": "UHF 70 cm", "low": 448_088_000, "high": 449_112_000}], ["line", 4096]])
        self.assertEqual(settings, capture("radio-change")["expected"]["settings_after"])

    def test_no_radio_left(self) -> None:
        told, _ = self.after_opening(*came("no-radio"), ["wait", 60_000])
        self.assertEqual([entry for entry in told if entry[1] is None], [["band", None]])
        self.assertEqual(told[-1], ["band", None])

    def test_a_program_older_than_1_2_0_gets_no_more_than_its_greeting(self) -> None:
        line = came("waterfall-2m")[0]
        for version in ("v0.18.0", "v0.20.3", "v1.1.0", "v1.1.9-dev", "1", "new"):
            with self.subTest(version):
                found = self.run_steps(["text", f"CLIENT DE SERVER server=openwebrx version={version}"], ["send", "dspcontrol", {"action": "start"}],
                                       *came("opening")[1:], line, ["lost"])
                self.assertEqual([entry[0] for entry in found["log"]], ["asked", "sent", "hung up", "closed", "send"])
                self.assertEqual(found["log"][-1], ["send", False])
        for version in ("v1.2.0", "1.2.0", "v1.2.2", "v1.3.0-dev", "v1.10.1", "v2.0.0"):
            with self.subTest(version):
                found = self.run_steps(["text", f"CLIENT DE SERVER server=openwebrx version={version}"], *came("opening")[1:])
                self.assertIn(["line", 4096], found["log"])

    def test_only_what_changes_nothing_for_others_can_be_sent(self) -> None:
        greeted = ["text", GREETING]
        for kind, content in (("selectprofile", {"params": {"profile": "vhf|70cm"}}), ("setfrequency", {"params": {"frequency": 1}}), ("anything", {}),
                              (None, {"type": "selectprofile"})):
            with self.subTest(kind):
                log = self.run_steps(greeted, ["send", kind, content])["log"]
                self.assertEqual([entry[0] for entry in log], ["asked", "sent", "refused"])
        log = self.run_steps(["send", "setsdr", {"params": {"sdr": "uhf"}}], greeted, ["send", "setsdr", {"params": {"sdr": "uhf"}}],
                             ["send", "dspcontrol", {"action": "start", "type": "selectprofile"}])["log"]
        self.assertEqual(log[2], ["send", False], "not before the greeting")
        self.assertEqual([json.loads(text) for what, text in log[3:] if what == "sent"],
                         [{"type": "setsdr", "params": {"sdr": "uhf"}}, {"type": "dspcontrol", "action": "start"}])

    def test_every_connection_goes_through_the_one_function(self) -> None:
        """And no script but that one could send the two that change the band, whatever becomes of the others."""
        scripts = {path.name: path.read_text(encoding="utf-8") for path in (REPO / "web" / "js").glob("*.js")}
        self.assertEqual({name for name, text in scripts.items() if "new WebSocket(" in text}, {"app.js", "web-sdr-link.js"})
        self.assertEqual([name for name, text in scripts.items() if re.search(r"[\"'`](selectprofile|setfrequency)", text)], [])

    def test_closing_it_ends_everything(self) -> None:
        told, _ = self.after_opening(config(profile_id="70cm"), ["close"], ["wait", 1000], *came("opening"), ["lost"], ["send", "setsdr", {}])
        self.assertEqual(told, [["band", None], ["hung up"], ["send", False]])

    def test_when_the_other_side_closes_the_page_is_told_once(self) -> None:
        log = self.run_steps(*came("refused-full"), ["lost"], ["lost"])["log"]
        self.assertEqual([entry for entry in log if entry[0] in ("band", "line", "closed")], [["closed"]])

    def test_what_makes_no_sense_is_ignored(self) -> None:
        told, settings = self.after_opening(
            ["text", "{"], ["text", "null"], ["text", "[1]"], ["text", {"type": "config"}], ["text", {"type": "config", "value": [1]}],
            ["text", {"type": "profiles", "value": "no"}], ["text", {"type": "new", "value": 1}], ["binary", ""], ["binary", "CQECAw=="], ["binary", "AQECAw=="])
        self.assertEqual(told, [["band", VHF_UNNAMED]], "a list that isn't one names nothing")
        self.assertEqual(settings, capture("opening")["expected"]["settings_after"])

    def test_the_address_of_its_socket(self) -> None:
        page = "https://club.example/asl-rm/?node=1#x"
        for url, wanted in (("https://sdr.example/", "wss://sdr.example/ws/"), ("http://sdr.example:8073/radio/", "ws://sdr.example:8073/radio/ws/"),
                            ("demo-web-sdr/", "wss://club.example/asl-rm/demo-web-sdr/ws/")):
            self.assertEqual(call("webSdrAddress", url, page), wanted)


if __name__ == "__main__":
    unittest.main()
