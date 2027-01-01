"""The dock's logic (#397) in plain node, without a page: what the waterfall decodes to, where a frequency goes, how settings
that come in parts add up, what a connection does and may send, when the page connects and what it says when it can't (#398).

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

    def brightness(self, levels: list, known: dict) -> list[int]:
        return [sum(color >> shift & 255 for shift in (0, 8, 16)) for color in call("webSdrColors", levels, len(levels), known)]

    def test_colors_run_from_below_the_noise_to_the_highest_level(self) -> None:
        known = {"waterfall_levels": {"min": -90, "max": -10}}
        noise = [-80] * 20
        steps = self.brightness([*noise, -200, -100, -80, -60, -40, -20, -10], known)[20:]
        self.assertEqual(steps, sorted(set(steps)))
        self.assertEqual(self.brightness([*noise, 20], known)[20], steps[-1])
        for wrong in (None, {}, {"min": "low", "max": 0}, {"min": -20, "max": -20}):
            with self.subTest(wrong):
                self.assertEqual(self.brightness([*noise, -20], {"waterfall_levels": wrong})[20], steps[-1], "the usual highest level")
        self.assertEqual(self.brightness([*noise, -20], {})[20], steps[-1])
        self.assertTrue(all(color >> 24 == 255 for color in call("webSdrColors", [-60, -20], 2, {})), "opaque")

    def test_noise_shows_wherever_the_owner_set_the_lowest_level(self) -> None:
        """On a real one the noise was 1 dB above it, and the whole waterfall was black."""
        line = [*[-87] * 20, -77]
        shown = [self.brightness(line, {"waterfall_levels": {"min": lowest, "max": -38}}) for lowest in (-120, -88, -60)]
        self.assertEqual(shown[0], shown[1])
        self.assertEqual(shown[1], shown[2])
        noise, weak = shown[0][0], shown[0][-1]
        self.assertGreater(noise, 150)
        self.assertGreater(weak, noise * 1.5, "10 dB above the noise")

    def test_noise_stays_noise_in_a_busy_band_and_with_a_highest_level_below_it(self) -> None:
        known = {"waterfall_levels": {"min": -88, "max": -38}}
        quiet = self.brightness([-87] * 20, known)[0]
        self.assertEqual(self.brightness([*[-87] * 8, *[-50] * 12], known)[0], quiet)
        self.assertEqual(self.brightness([-87] * 20, {"waterfall_levels": {"min": -120, "max": -100}})[0], quiet)
        for broken in ([None] * 4, [-1e38] * 4, [1e38, -1e38, 0, 0]):
            with self.subTest(broken):
                self.assertEqual(len(self.brightness(broken, known)), 4)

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
        self.assertEqual([tick["text"] for tick in call("webSdrTicks", band, 700, 56)], [tick["text"] for tick in wide],
                         "closer where they stand above each other, as on a phone")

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

    def test_a_slow_band_change_is_never_half_of_each(self) -> None:
        """The first part's distance from the center to where a viewer starts is far outside what the radio shows: it is counted
        from the old center, so the new one is still to come."""
        first, second = (step for step in came("band-change") if isinstance(step[1], dict) and step[1]["type"] == "config")
        late = {"name": "VHF 70 cm", "low": 442_976_000, "high": 445_024_000}
        for seconds in (0, 1, 4.9):
            told, _ = self.after_opening(first, ["wait", 1000 * seconds], second)
            self.assertEqual(told, [["band", None], ["band", late]], seconds)
        told, _ = self.after_opening(first, ["wait", 5000])
        self.assertEqual(told[1:], [["band", {"name": "VHF 70 cm", "low": 145_876_000, "high": 147_924_000}]], "if none comes after all")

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

    def test_what_a_connection_ended_with(self) -> None:
        """The dock needs some of these and the Admin page's Check all of them."""
        greeted = ["text", GREETING]
        for wanted, steps in (
            (["", "unopened"], [["lost"]]),
            (["open", "wordless"], [["open"], ["lost"]]),
            (["open", "wordless"], [["open"], ["text", "hello"], ["lost"]]),
            (["open", "old"], [["open"], ["text", "CLIENT DE SERVER server=openwebrx version=v1.1.0"]]),
            (["greeted", "full"], [["open"], *came("refused-full"), ["lost"]]),
            (["greeted", "banned"], [["open"], *came("refused-banned"), ["lost"]]),
            (["greeted", "refused"], [["open"], greeted, ["text", {"type": "backoff", "reason": "Closed for the night"}]]),
            (["greeted", "refused"], [["open"], greeted, ["text", {"type": "backoff"}]]),
            (["greeted", "lost"], [["open"], *came("opening"), ["lost"]]),
            (["", "barred"], [["barred"], ["wait", 0]]),
            (["greeted", ""], [["open"], greeted]),
            (["greeted", ""], [["open"], greeted, ["close"], ["lost"]]),
        ):
            with self.subTest(wanted, steps=len(steps)):
                found = node(links=[steps])["links"][0]
                self.assertEqual([found["reached"], found["ended"]], wanted)
                self.assertEqual(found["log"].count(["closed"]), 1 if wanted[1] else 0)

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


LINE = came("waterfall-2m")[0]
OPENING = [["open"], *came("opening")]
FULL, BANNED, NO_RADIO = ([["open"], *came(name), ["lost"]] for name in ("refused-full", "refused-banned", "no-radio"))
WORDS = {
    "connecting": "Connecting…",
    "watching": "",
    "full": "The Web SDR is full.",
    "banned": "The Web SDR isn't accepting connections from your address right now.",
    "radioless": "The Web SDR has no radio available right now.",
    "silent": "The Web SDR isn't sending a picture.",
    "unreachable": "The Web SDR can't be reached.",
}


@unittest.skipUnless(shutil.which("node"), "the page's scripts run in node")
class NonsenseTests(unittest.TestCase):
    """Nothing a Web SDR sends may hang the page, throw in it or flood it: it is somebody else's program. A hang here fails
    by GIVE_UP."""

    # As JSON, which has numbers Python's own doesn't write. The object is one that can't be made into text.
    VALUES = ("1e300", "1e999", "-1e999", "-1", "0", "0.5", "-9.9999999", "-8", "1e-300", "true", '""', '"constructor"', '"__proto__"', "[]", "[[1]]",
              '{"toString": 1, "valueOf": 1}', '{"min": {"toString": 1, "valueOf": 1}, "max": {"toString": 1, "valueOf": 1}}',
              '{"min": -1e999, "max": 1e999}', json.dumps("x" * 100_000), json.dumps(" :" * 50_000))

    def test_a_band_that_no_radio_has_is_none(self) -> None:
        good = {"center_freq": 146_900_000, "samp_rate": 2_400_000}
        for key, wrong in (("center_freq", 1e300), ("center_freq", 1e13), ("center_freq", -1), ("samp_rate", 1e300), ("samp_rate", 1e11), ("samp_rate", 1e-300),
                           ("samp_rate", 0.5)):
            with self.subTest(key=key, value=wrong):
                self.assertIsNone(call("webSdrBand", {**good, key: wrong}, []))
        for center, rate in ((16_000_000, 32_000_000), (10_489_750_000, 2_400_000), (77_500, 12_000), (98_000_000, 61_440_000)):
            self.assertIsNotNone(call("webSdrBand", {"center_freq": center, "samp_rate": rate}, []), "these are real")

    def test_a_scale_always_ends(self) -> None:
        for low, high in ((1e300, 1e300), (1e300, 1.1e300), (1e17, 1e17 + 100_000), (-1e300, 1e300), (5, 5), (10, 5)):
            for size in (1440, 1, 0):
                with self.subTest(low=low, high=high, size=size):
                    self.assertLessEqual(len(call("webSdrTicks", {"low": low, "high": high}, size)), 20)

    def test_a_line_as_long_as_no_line_is_gives_none(self) -> None:
        data = bytes(4108)
        for bins in (-9.9999999, -9.5, -8, -10, 0, 0.5, 1, 1e300, 4096.5, True, "4096", [4096], None):
            for compression in ("adpcm", "none"):
                with self.subTest(bins=bins, compression=compression):
                    self.assertEqual(call("webSdrLines", data, {"fft_size": bins, "fft_compression": compression}), [])
        self.assertEqual(call("webSdrLines", bytes(1000 * (64 + 10) // 2), {"fft_size": 64, "fft_compression": "adpcm"}), [], "a thousand lines in one message")
        for bins in (256, 1024, 16384):
            self.assertEqual(len(call("webSdrLines", bytes((bins + 10) // 2), {"fft_size": bins, "fft_compression": "adpcm"})), 1, "these are real")

    def test_nothing_in_any_message_hangs_or_throws(self) -> None:
        line = came("waterfall-2m")[0]
        names = ["sdr_id", "profile_id", "center_freq", "samp_rate", "start_offset_freq", "fft_size", "fft_compression", "waterfall_levels", "max_clients", "audio_compression", "__proto__", "new"]
        for value in self.VALUES:
            messages = [f'{{"type": "config", "value": {{"{name}": {value}}}}}' for name in names]
            messages += [f'{{"type": "{kind}", "value": {value}}}' for kind in ("config", "profiles", "receiver_details", "sdr_error", "clients", "modes", "features", "smeter", "metadata", "bookmarks", "new")]
            messages += [f'{{"type": "features", "value": {{"core": {value}}}}}', f'{{"type": "modes", "value": [{value}, {{"modulation": {value}, "requirements": {value}}}, {{"requirements": [{value}]}}]}}',
                         '{"type": "features", "value": {"core": true}}']
            messages += [f'{{"type": "profiles", "value": [{value}, {{"id": {value}, "name": {value}}}, {{"id": "vhf|2m", "name": {value}}}]}}',
                         f'{{"type": "receiver_details", "value": {{"receiver_name": {value}}}}}', f'{{"type": {value}, "value": {value}}}', value]
            sound = ["binary", base64.b64encode(b"\x02SYNC\xff\x7f\0\x80" + b"\xff" * 300).decode()]  # with a state no decoder has
            steps = [["click", 147_300_000], ["wait", 300], *(step for message in messages for step in (["text", message], ["wait", 300], line, sound))]
            with self.subTest(value[:60]):
                log = visit(*OPENING, *steps, *came("waterfall-2m"), ["text", f'{{"type": "backoff", "reason": {value}}}'])
                self.assertEqual(of(log, "says")[-1][2], "unreachable", "the refusal, in words we don't know")
                self.assertLess(max(len(str(entry)) for entry in log if entry[1] != "sends"), 2000, "no name is longer than a name")
        for greeting in ("CLIENT DE SERVER version=" + "1" * 1_000_000, "CLIENT DE SERVER " + "version=1." * 100_000, "CLIENT DE SERVER version=1.2." + "0" * 100_000):
            self.assertLess(len(node(links=[[["open"], ["text", greeting]]])["links"][0]["version"]), 500)

    def test_lists_without_end_are_cut(self) -> None:
        many = ["text", {"type": "profiles", "value": [{"id": f"radio{index}|a", "name": f"Radio number {index}"} for index in range(5000)]}]
        log = visit(*OPENING, many)
        self.assertLessEqual(len(of(log, "radio")[-1][2]), 50)
        # Radios under new names all the time, each list of them in place of the last.
        log = visit(*OPENING, *[["text", {"type": "profiles", "value": [{"id": f"{turn}-{index}|a", "name": ""} for index in range(50)]}] for turn in range(2000)])
        self.assertEqual(len(of(log, "radio")[-1][2]), 50)
        settings = node(links=[[["open"], ["text", GREETING], *[config(**{f"new{turn}-{index}": 1 for index in range(1000)}) for turn in range(20)],
                                config(center_freq=146_900_000, samp_rate=2_400_000)]])["links"][0]["settings"]
        self.assertLess(len(settings), 1000)
        long = ["text", {"type": "config", "value": {"center_freq": 444_000_000, "about": "x" * 2_000_000}}]
        self.assertEqual(of(visit(*OPENING, long), "band"), of(visit(*OPENING), "band"), "a message that long isn't read")


def visit(*steps: list, **given) -> list[list]:
    """What a page with an open dock does: [seconds, what, ...]. ``random`` is every random number it gets."""
    return node(visits=[{"steps": [["start"], *steps], **given}])["visits"][0]


def of(log: list[list], *kinds: str) -> list[list]:
    return [entry for entry in log if entry[1] in kinds]


@unittest.skipUnless(shutil.which("node"), "the page's scripts run in node")
class WhenTests(unittest.TestCase):
    """When the page connects, tries again and gives up, and what it says meanwhile."""

    def test_a_picture_from_the_start(self) -> None:
        log = visit(*OPENING)
        self.assertEqual(of(log, "connects", "says", "hangs up"), [[0, "says", "connecting", WORDS["connecting"]], [0, "connects"], [0, "says", "watching", ""]])

    def test_what_went_wrong_in_the_specs_words_and_about_a_minute_to_the_next_try(self) -> None:
        for state, steps in (("full", FULL), ("unreachable", [["lost"]]), ("unreachable", [["open"], ["lost"]]), ("unreachable", [*OPENING, ["lost"]]),
                             ("unreachable", [["open"], ["text", "CLIENT DE SERVER server=openwebrx version=v1.1.0"]])):
            for random, seconds in ((0, 40), (0.5, 60), (1, 80)):
                with self.subTest(state, steps=len(steps), random=random):
                    log = visit(*steps, ["wait", seconds * 1000 - 1], random=random)
                    self.assertEqual(of(log, "says")[-1][2:], [state, WORDS[state]])
                    self.assertEqual(len(of(log, "connects")), 1)
                    log = visit(*steps, ["wait", seconds * 1000], *steps, ["wait", seconds * 1000], random=random)
                    self.assertEqual(of(log, "connects"), [[0, "connects"], [seconds, "connects"], [2 * seconds, "connects"]])

    def test_an_automatic_try_changes_the_words_only_once_it_knows_better(self) -> None:
        log = visit(*FULL, ["wait", 60_000], *FULL, ["wait", 60_000], ["lost"], ["wait", 60_000], *OPENING)
        self.assertEqual([entry[2] for entry in of(log, "says")], ["connecting", "full", "unreachable", "watching"])

    def test_a_banned_address_is_never_tried_by_itself(self) -> None:
        log = visit(*BANNED, ["wait", 86_400_000], ["visible", False], ["visible", True], ["wait", 86_400_000])
        self.assertEqual(of(log, "says")[-1][2:], ["banned", WORDS["banned"]])
        self.assertEqual(len(of(log, "connects")), 1)
        log = visit(*BANNED, ["wait", 5000], ["try"], *OPENING)
        self.assertEqual(of(log, "connects")[1:], [[5, "connects"]])
        self.assertEqual(of(log, "says")[-1][2], "watching")

    def test_a_ban_is_learned_on_the_next_try(self) -> None:
        """The address's other connections only close: nobody tells them why."""
        log = visit(*OPENING, ["lost"], ["wait", 60_000], *BANNED, ["wait", 86_400_000])
        self.assertEqual([entry[2] for entry in of(log, "says")], ["connecting", "watching", "unreachable", "banned"])
        self.assertEqual(len(of(log, "connects")), 2)

    def test_automatic_tries_wait_for_a_visible_tab(self) -> None:
        log = visit(*FULL, ["visible", False], ["wait", 600_000], ["visible", True], ["wait", 1999], random=0.5)
        self.assertEqual(len(of(log, "connects")), 1)
        log = visit(*FULL, ["visible", False], ["wait", 600_000], ["visible", True], ["wait", 2000], random=0.5)
        self.assertEqual(of(log, "connects")[1:], [[602, "connects"]])
        # Someone going through their tabs wakes none of them.
        log = visit(*FULL, ["visible", False], ["wait", 600_000], *[["visible", True], ["wait", 900], ["visible", False], ["wait", 5000]] * 5, random=0)
        self.assertEqual(len(of(log, "connects")), 1)
        # One that isn't due yet keeps its time.
        log = visit(*FULL, ["visible", False], ["wait", 10_000], ["visible", True], ["wait", 50_000])
        self.assertEqual(of(log, "connects")[1:], [[60, "connects"]])

    def test_without_a_line_for_15_seconds_it_connects_once_more_and_then_says_so(self) -> None:
        told = OPENING[:-1]
        self.assertEqual(len(of(visit(*told, LINE, ["wait", 14_999]), "hangs up")), 0)
        for random, seconds in ((0, 0), (0.5, 5), (1, 10)):  # everyone on that Web SDR notices together
            with self.subTest(random=random):
                wait = 40 + 40 * random
                log = visit(*told, LINE, ["wait", 15_000 + 1000 * seconds], *OPENING[:3], ["wait", 15_000], ["wait", 1000 * wait], *OPENING[:3],
                            ["wait", 15_000], random=random)
                self.assertEqual(of(log, "connects"), [[0, "connects"], [15 + seconds, "connects"], [30 + seconds + wait, "connects"]])
                self.assertEqual([entry[2] for entry in of(log, "says")], ["connecting", "watching", "connecting", "silent"])
                self.assertEqual(of(log, "says")[-1][0], 30 + seconds)
        # A picture in between makes the next silence a first one again.
        log = visit(*OPENING, ["wait", 20_000], *OPENING, ["wait", 20_000], *OPENING)
        self.assertEqual([entry[2] for entry in of(log, "says")], ["connecting", "watching", "connecting", "watching", "connecting", "watching"])

    def test_a_line_now_and_then_is_enough(self) -> None:
        log = visit(*OPENING, *[["wait", 14_000], LINE] * 20)
        self.assertEqual(len(of(log, "connects")), 1)

    def test_what_never_greets_cannot_be_reached(self) -> None:
        for steps in ([], [["open"]], [["open"], ["text", "hello"]]):
            with self.subTest(steps):
                log = visit(*steps, ["wait", 15_000])
                self.assertEqual(log[-2:], [[15, "hangs up"], [15, "says", "unreachable", WORDS["unreachable"]]])

    def test_without_a_radio_it_stays_connected_and_carries_on_when_one_returns(self) -> None:
        gone = NO_RADIO[1:-1]
        log = visit(*OPENING, *gone, ["wait", 3_600_000])
        self.assertEqual(of(log, "says")[-1][2:], ["radioless", WORDS["radioless"]])
        self.assertEqual(len(of(log, "connects", "hangs up")), 1)
        back = [config(sdr_id="vhf", profile_id="2m", center_freq=146_900_000, samp_rate=2_400_000), LINE]
        log = visit(*OPENING, *gone, ["wait", 3_600_000], *back)
        self.assertEqual(of(log, "says")[-1], [3600, "says", "watching", ""])
        self.assertEqual(len(of(log, "connects", "hangs up")), 1)
        # One that returns and sends nothing isn't waited for forever.
        log = visit(*OPENING, *gone, ["wait", 3_600_000], back[0], ["wait", 15_000])
        self.assertEqual(log[-1][:3], [3615, "says", "connecting"])

    def test_a_page_that_was_frozen_reads_what_came_before_it_gives_up(self) -> None:
        """A phone freezes a page in the background, and everything that was to be done by then is done first when it runs again."""
        for frozen in (16_000, 20_000, 50_000):
            log = visit(*OPENING, ["wait", 3000], ["frozen", frozen], *[LINE] * 3, ["wait", 14_000], LINE)
            self.assertEqual(len(of(log, "connects", "hangs up")), 1, frozen)
            log = visit(*OPENING, ["wait", 3000], ["frozen", frozen], ["wait", 5000])
            self.assertEqual([entry[2] for entry in of(log, "says")][-1], "connecting", "but not for long, where nothing had come")
            self.assertEqual(len(of(log, "hangs up")), 1)
        log = visit(["frozen", 20_000], *OPENING)
        self.assertEqual(of(log, "says")[-1][2], "watching", "nor one that was connecting")

    def test_when_every_radio_dies_the_silence_comes_first(self) -> None:
        """Nothing says so for 25 seconds, and the next connection is told at once."""
        opening = [*OPENING[:4], ["text", {"type": "sdr_error", "value": "No SDR Devices available"}]]
        log = visit(*OPENING, ["wait", 20_000], *opening, ["wait", 600_000])
        self.assertEqual([[entry[0], entry[2]] for entry in of(log, "says")], [[0, "connecting"], [0, "watching"], [15, "connecting"], [20, "radioless"]])
        self.assertEqual(len(of(log, "connects")), 2)

    def test_try_now_connects_once_however_often_it_is_clicked(self) -> None:
        for state, steps in (("full", FULL), ("banned", BANNED), ("unreachable", [["lost"]]), ("radioless", NO_RADIO[:-1])):
            if state == "radioless":
                steps = [*OPENING, *steps[1:]]
            with self.subTest(state):
                log = visit(*steps, ["wait", 3000], ["try"], ["try"], ["try"], ["wait", 1000], ["try"])
                self.assertEqual(of(log, "connects")[1:], [[3, "connects"]])
                self.assertEqual(of(log, "says")[-1][2], "connecting")
        # And the try that was waiting isn't made as well.
        log = visit(*FULL, ["wait", 59_000], ["try"], *OPENING, ["wait", 10_000])
        self.assertEqual(len(of(log, "connects")), 2)

    def test_hidden_and_shown_it_starts_over(self) -> None:
        log = visit(*OPENING, ["stop"], ["wait", 600_000], ["start"])
        self.assertEqual(of(log, "connects", "hangs up"), [[0, "connects"], [0, "hangs up"], [600, "connects"]])
        for steps in (FULL, [*OPENING, ["wait", 16_000]]):
            log = visit(*steps, ["stop"], ["wait", 600_000], ["visible", False], ["visible", True], ["try"], ["wait", 600_000])
            self.assertEqual(len(of(log, "connects")), 1, "nothing is left that connects")


@unittest.skipUnless(shutil.which("node"), "the page's scripts run in node")
class TurnTests(unittest.TestCase):
    """However often someone clicks, a page's connections are 2 seconds apart, as the Admin page's Check has them: about five
    within a few seconds get the address banned for 12 hours."""

    def connects(self, *steps: list, **given) -> list[float]:
        return [entry[0] for entry in of(visit(*steps, **given), "connects")]

    def test_every_way_to_connect_by_hand_waits_its_turn(self) -> None:
        for what, act in (("try now", [["try"]]), ("a repeater", [["click", 147_300_000]]), ("hide and show", [["stop"], ["wait", 50], ["start"]])):
            for state, steps in (("full", FULL), ("banned", BANNED), ("unreachable", [["lost"]])):
                with self.subTest(what, state=state):
                    found = self.connects(*steps, *[step for _ in range(40) for step in (["wait", 100], *act, *steps[-1:])], ["wait", 2000])
                    self.assertGreaterEqual(len(found), 3)
                    self.assertTrue(all(later - sooner >= 2 for sooner, later in zip(found, found[1:])), found)
        found = self.connects(*OPENING, *[step for _ in range(30) for step in (["stop"], ["start"], ["wait", 100])], ["wait", 2000])
        self.assertEqual(found, [0, 2, 4], "and no more of them than there were turns")

    def test_it_says_that_it_is_connecting_and_then_does(self) -> None:
        log = visit(*FULL, ["wait", 500], ["try"], ["wait", 1499], ["wait", 1], *OPENING)
        self.assertEqual([[entry[0], entry[2]] for entry in of(log, "says")], [[0, "connecting"], [0, "full"], [0.5, "connecting"], [2, "watching"]])

    def test_none_waits_for_longer_than_it_has_to(self) -> None:
        self.assertEqual(self.connects(), [0], "the first at once")
        self.assertEqual(self.connects(*FULL, ["wait", 2000], ["try"]), [0, 2])
        self.assertEqual(self.connects(*FULL, ["wait", 1900], ["set clock", -3_600_000], ["try"], ["wait", 2000]), [0, -3596.1], "whatever somebody sets the computer's clock to")
        log = visit(*OPENING, ["click", 147_300_000])
        self.assertEqual(of(log, "listen"), [[0, "listen", "on", ""]], "and where it is connected, a click has nothing to wait for")

    def test_hidden_while_it_waits_it_doesnt_connect(self) -> None:
        self.assertEqual(self.connects(*FULL, ["try"], ["stop"], ["wait", 60_000]), [0])
        log = visit(*FULL, ["click", 147_300_000], ["stop"], ["wait", 60_000])
        self.assertEqual([entry[2] for entry in of(log, "listen")], ["waiting", "off"])
        self.assertEqual(self.connects(*FULL, ["try"], ["visible", False], ["wait", 2000]), [0, 2], "but another tab in front keeps nobody from what they asked for")


def profiles(**names: dict[str, str]) -> list:
    return ["text", {"type": "profiles", "value": [{"id": f"{radio}|{key}", "name": name} for radio, bands in names.items() for key, name in bands.items()]}]


TWO = {"vhf": {"2m": "VHF 2 m", "70cm": "VHF 70 cm"}, "uhf": {"70cm": "UHF 70 cm"}}
ON_VHF, ON_UHF = (config(sdr_id=radio, profile_id=profile, center_freq=center, samp_rate=2_400_000)
                  for radio, profile, center in (("vhf", "2m", 146_900_000), ("uhf", "70cm", 448_600_000)))
NO_BAND = config(profile_id=None, center_freq=None, samp_rate=None)


@unittest.skipUnless(shutil.which("node"), "the page's scripts run in node")
class RadioTests(unittest.TestCase):
    """Several radios: what they are called, which one this viewer is on, and one that stops working."""

    def asked(self, log: list[list]) -> list[str]:
        sent = [json.loads(entry[2]) for entry in of(log, "sends") if entry[2].startswith("{")]
        self.assertEqual({message["type"] for message in sent} - {"setsdr"}, set())
        return [message["params"]["sdr"] for message in sent]

    def test_a_radio_is_called_what_its_bands_have_in_common(self) -> None:
        for bands, wanted in (
            (["VHF 2 m", "VHF 70 cm"], "VHF"), (["UHF 70 cm"], "UHF 70 cm"), (["RSP 1: 2 m", "RSP 1: 70 cm"], "RSP 1"),
            (["Airspy - 2 m", "Airspy - 70 cm"], "Airspy"), (["SDR", "SDR 2 m"], "SDR"), (["2 m", "70 cm"], ""), (["2 m", "20 m"], ""), ([""], ""),
            (["Dachantenne 2m", "Dachantenne 23cm"], "Dachantenne"), ([None], ""),
        ):
            with self.subTest(bands):
                value = [{"id": f"one|{index}", "name": name} for index, name in enumerate(bands)]
                self.assertEqual(call("webSdrRadios", value), [{"id": "one", "name": wanted}])
        self.assertEqual(call("webSdrRadios", [None, 1, {}, {"id": "nobar", "name": "x"}, {"id": 4, "name": "x"}]), [])

    def test_the_switch_has_each_radio_and_where_the_viewer_is(self) -> None:
        log = visit(["open"], ["text", GREETING], ON_VHF, profiles(**TWO), ["pick", "uhf"], NO_BAND, ON_UHF)
        self.assertEqual([entry[2:] for entry in of(log, "radio")][-2:], [[["VHF", "UHF 70 cm"], "vhf", ""], [["VHF", "UHF 70 cm"], "uhf", ""]])
        self.assertEqual(self.asked(log), ["uhf"])
        self.assertEqual(of(log, "connects", "hangs up"), [[0, "connects"]])

    def test_a_radio_without_a_name_keeps_its_number(self) -> None:
        nameless = {"vhf": {"a": "2 m", "b": "70 cm"}, "uhf": {"a": "70 cm", "b": "23 cm"}}
        log = visit(["open"], ["text", GREETING], ON_VHF, profiles(**nameless), profiles(uhf=nameless["uhf"]), NO_BAND, ON_UHF)
        self.assertEqual(of(log, "radio")[-1][2:], [["Radio 2"], "uhf", "Radio 1"])

    def test_the_browsers_choice_is_asked_for_on_each_connection(self) -> None:
        start = [["open"], ["text", GREETING], ON_VHF, profiles(**TWO)]
        log = visit(*start, NO_BAND, ON_UHF, ["lost"], ["wait", 60_000], *start, NO_BAND, ON_UHF, radio="uhf")
        self.assertEqual(self.asked(log), ["uhf", "uhf"])
        self.assertEqual({entry[4] for entry in of(log, "radio")}, {""}, "nothing stopped working")
        self.assertEqual(self.asked(visit(*start, radio="vhf")), [], "it is there already")
        self.assertEqual(self.asked(visit(*start, radio="hf")), [], "one that isn't there any more")
        log = visit(*start, ["pick", "uhf"], ["pick", "vhf"])
        self.assertEqual(self.asked(log), ["uhf", "vhf"], "back before it had moved")

    def test_moved_off_a_radio_that_failed_it_says_so(self) -> None:
        start = [["open"], ["text", GREETING], ON_VHF, profiles(**TWO)]
        failed = [profiles(uhf=TWO["uhf"]), ["text", {"type": "log_message", "value": 'SDR device "VHF" has failed, selecting new device'}], NO_BAND, ON_UHF]
        log = visit(*start, *failed)
        self.assertEqual(of(log, "radio")[-1][2:], [["UHF 70 cm"], "uhf", "VHF"])
        self.assertEqual(self.asked(log), [])
        log = visit(*start, *failed, profiles(**TWO))
        self.assertEqual(of(log, "radio")[-1][2:], [["VHF", "UHF 70 cm"], "uhf", ""], "it is back, and the viewer stays")
        self.assertEqual(of(log, "missed"), [])
        # Found out on the next connection, since a radio's silence comes before the word of it.
        log = visit(*start, ["lost"], ["wait", 60_000], ["open"], ["text", GREETING], ON_UHF, profiles(uhf=TWO["uhf"]))
        self.assertEqual(of(log, "radio")[-1][2:], [["UHF 70 cm"], "uhf", "VHF"])

    def test_a_radio_that_fails_as_the_viewer_moves_to_it_is_given_up_with_a_word(self) -> None:
        start = [["open"], ["text", GREETING], ON_VHF, profiles(**TWO), ["pick", "uhf"]]
        only = profiles(vhf=TWO["vhf"])
        for what, steps, seconds in (("off the list", [["wait", 300], only], 0.3), ("and moved back", [["wait", 300], only, NO_BAND, ON_VHF], 0.3), ("it never comes", [["wait", 5000]], 5)):
            with self.subTest(what):
                log = visit(*start, *steps)
                self.assertEqual(of(log, "radio")[-1][3:], ["vhf", ""], "the switch is where the viewer is")
                self.assertEqual(of(log, "missed"), [[seconds, "missed", "UHF 70 cm"]])
                log = visit(*start, *steps, ["click", 147_300_000])
                self.assertEqual(of(log, "listen")[-1], [seconds, "listen", "on", ""], "and no click waits for it")
        log = visit(*start, ["wait", 5000], NO_BAND, ON_UHF)
        self.assertEqual([of(log, "radio")[-1][3:], of(log, "missed")[-1][2]], [["uhf", ""], ""], "it came after all")
        log = visit(*start, ["wait", 5000], ["pick", "uhf"], ["wait", 1000], NO_BAND, ON_UHF)
        self.assertEqual([self.asked(log), of(log, "missed")[-1][2]], [["uhf", "uhf"], ""], "picked again it is asked for again")
        for what, steps in (("it came", [*start, NO_BAND, ON_UHF, ["wait", 60_000]]), ("picked with no connection, it is asked for on the next", [*start[:-1], ["lost"], ["pick", "uhf"], ["wait", 30_000]])):
            self.assertEqual(of(visit(*steps), "missed"), [], what)


if __name__ == "__main__":
    unittest.main()
