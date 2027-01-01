"""What the Admin page makes of the Web SDR's own bookmarks (#404), in plain node, without a page: that a copy reads the list
of the band it names and hangs up, how its entries are sorted, and what can be ticked. What the server takes of it is
tests/test_web_sdr_bookmarks.py's.

The captures of a real one in tests/web_sdr/ are the standard for what comes and in which order.
"""

import json
import shutil
import unittest

import test_web_sdr_page as page
from test_web_sdr import Site
from test_web_sdr_page import GREETING, call, came, config, node
from web_sdr_viewer import Viewer, capture, kind

from asl_rm.scheduled_links import clean_name

VHF = {"name": "VHF 2 m", "low": 145_700_000, "high": 148_100_000}
NAMES = ["Made-up repeater", "Made-up packet", '<b>Markup</b> & "quotes"', "Made-up digital"]
ONE_RADIO = ["text", {"type": "profiles", "value": [{"id": "vhf|2m", "name": "VHF 2 m"}, {"id": "vhf|70cm", "name": "VHF 70 cm"}]}]
NO_LIST = "The Web SDR works, but it didn't send its bookmarks. Try again in a few minutes."
GONE = "That radio isn't there any more. Pick another."


def copy(*steps: list, radio: str = "") -> list[list]:
    """What one copy does: [seconds, what, ...]."""
    return node(checks=[{"steps": [["copy", radio], ["wait", 0], *steps]}])["checks"][0]["log"]


def read(log: list[list]) -> dict:
    """What it came to, which it says once."""
    [[_, _, found]] = [entry for entry in log if entry[1] == "copies"]
    return found


def sorted_after(steps: list[list]) -> dict:
    """What the admin gets to see of the list that a copy read."""
    [[_, _, found]] = [entry for entry in node(checks=[{"steps": [["copy"], ["wait", 0], *steps], "sort": True}])["checks"][0]["log"] if entry[1] == "copies"]
    return found["sorted"]


def read_sorted(bookmarks: list) -> dict:
    return sorted_after([*unfinished(), ["text", {"type": "bookmarks", "value": bookmarks}], ONE_RADIO])


def own(*names: str, frequency: int = 146_520_000) -> list:
    return ["text", {"type": "bookmarks", "value": [{"name": name, "frequency": frequency, "modulation": "nfm"} for name in names]}]


def opening(*, profiles: list = ONE_RADIO) -> list[list]:
    """A real one's opening, on a Web SDR with one radio unless told otherwise."""
    return [["open"], *(profiles if step[0] == "text" and isinstance(step[1], dict) and step[1]["type"] == "profiles" else step for step in came("opening"))]


def unfinished() -> list[list]:
    """The opening but for the list of radios, until which a copy waits."""
    return [step for step in opening() if step is not ONE_RADIO]


@unittest.skipUnless(shutil.which("node"), "the page's scripts run in node")
class ReadTests(unittest.TestCase):
    def test_it_reads_the_band_shown_names_it_and_hangs_up_at_once(self) -> None:
        log = copy(*opening(), ["wait", 60_000])
        self.assertEqual([entry[:2] for entry in log], [[0, "connects"], [0, "hangs up"], [0, "copies"]])
        self.assertEqual(read(log), {"band": VHF, "names": NAMES})

    def test_with_several_radios_it_hangs_up_and_asks_which(self) -> None:
        log = copy(["open"], *came("opening"), ["wait", 60_000])
        self.assertEqual([entry[:2] for entry in log], [[0, "connects"], [0, "hangs up"], [0, "copies"]])
        self.assertEqual(read(log), {"radios": [{"id": "vhf", "name": "VHF"}, {"id": "uhf", "name": "UHF 70 cm"}]})

    def test_the_radio_it_starts_on_is_read_without_asking_for_it(self) -> None:
        log = copy(["open"], *came("opening"), radio="vhf")
        self.assertEqual([entry for entry in log if entry[1] == "sends"], [])
        self.assertEqual(read(log), {"band": VHF, "names": NAMES})

    def test_another_radio_is_asked_for_and_its_own_list_read(self) -> None:
        log = copy(["open"], *came("opening"), ["wait", 100], *came("radio-change"), radio="uhf")
        self.assertEqual([entry[2] for entry in log if entry[1] == "sends"], [{"type": "setsdr", "params": {"sdr": "uhf"}}])
        found = read(log)
        self.assertEqual((found["band"]["name"], found["names"]), ("UHF 70 cm", ["Made-up UHF"]))

    def test_a_radio_that_is_gone_is_picked_anew(self) -> None:
        for what, steps in (("off the list", [["open"], *came("opening")]), ("never comes", [["open"], *came("opening"), ["wait", 60_000]])):
            with self.subTest(what):
                found = read(copy(*steps, radio="hf" if what == "off the list" else "uhf"))
                self.assertEqual((found["words"], [one["id"] for one in found["radios"]]), (GONE, ["vhf", "uhf"]))
        self.assertEqual(read(copy(*opening(), radio="uhf")), {"band": VHF, "names": NAMES}, "where only one is left there is nothing to pick")

    def test_while_the_band_changes_the_old_bands_list_isnt_taken(self) -> None:
        """A real one sends it once more between the two parts of the change, and then the new band's."""
        before, after = unfinished(), [ONE_RADIO]
        first, second = [config(samp_rate=2_048_000, profile_id="70cm", sdr_id="vhf")], [config(center_freq=444_000_000)]
        for what, steps in (
            ("as it came", [*first, own("old"), *second, own("new", frequency=444_350_000)]),
            ("the new one late", [*first, own("old"), ["wait", 30], *second, ["wait", 2000], own("new", frequency=444_350_000)]),
            ("twice the old one", [*first, own("old"), own("old"), *second, own("new", frequency=444_350_000)]),
        ):
            with self.subTest(what):
                found = read(copy(*before, *steps, *after, ["wait", 20_000]))
                self.assertEqual((found["band"]["name"], found["names"]), ("VHF 70 cm", ["new"]))
        found = read(copy(*before, *first, own("old"), *second, *after, ["wait", 20_000]))
        self.assertEqual(found, {"words": NO_LIST}, "better none than the old band's")

    def test_a_list_that_comes_before_it_is_clear_which_band_it_is_still_counts(self) -> None:
        """Only one thing changed, so there is no second part: the list follows the change, and nothing comes after it."""
        before, after = unfinished(), [ONE_RADIO]
        for what, part in (("the center", config(center_freq=146_000_000)), ("the rate", config(samp_rate=1_024_000))):
            with self.subTest(what):
                found = read(copy(*before, part, own("new"), config(waterfall_levels={"min": -80, "max": -20}), *after, ["wait", 20_000]))
                self.assertEqual(found["names"], ["new"])
        found = read(copy(*before, config(profile_id="other"), *after, ["wait", 20_000]))
        self.assertEqual(found["names"], NAMES, "another name for the same band sends no list, and the old one holds")

    def test_an_empty_list_is_an_answer(self) -> None:
        steps = [["text", {"type": "bookmarks", "value": []}] if step[0] == "text" and isinstance(step[1], dict) and step[1]["type"] == "bookmarks" else step for step in opening()]
        log = copy(*steps)
        self.assertEqual(read(log), {"band": VHF, "names": []})
        self.assertEqual(log[-1][0], 0, "at once")

    def test_no_list_within_10_seconds(self) -> None:
        for gone in ("bookmarks", "modes"):
            with self.subTest(gone):
                log = copy(*[step for step in opening() if step[0] != "text" or isinstance(step[1], str) or step[1]["type"] != gone], ["wait", 60_000])
                self.assertEqual((read(log), log[-1][0]), ({"words": NO_LIST}, 10))

    def test_what_goes_wrong_has_checks_words(self) -> None:
        for what, steps, words in (
            ("full", [["open"], *came("refused-full"), ["lost"]], "The Web SDR is full. It is set up right."),
            ("old", [["open"], ["text", "CLIENT DE SERVER server=openwebrx version=v1.1.0"]], "This Web SDR runs version 1.1.0. The dashboard needs 1.2.0 or later."),
            ("nothing", [["lost"], ["answers", False]], "Nothing answered. Check the address and port, that it is running, and its HTTPS certificate."),
            ("silent", [["open"], ["text", GREETING], ["wait", 10_000]],
             "This is an OpenWebRX Web SDR, but it sent nothing after greeting. The address is right; try again in a few minutes."),
        ):
            with self.subTest(what):
                self.assertEqual(read(copy(*steps)), {"words": words})

    def test_its_connections_are_2_seconds_from_each_other_and_from_checks(self) -> None:
        full = [["open"], *came("refused-full")]
        steps = [["check"], ["wait", 0], *full, ["copy"], ["wait", 2000], *full, ["check"], ["wait", 2000], *full, ["copy", "uhf"], ["wait", 2000], *full]
        log = node(checks=[{"steps": steps}])["checks"][0]["log"]
        self.assertEqual([entry[0] for entry in log if entry[1] == "connects"], [0, 2, 4, 6])

    def test_closed_while_it_reads_it_hangs_up_and_says_nothing(self) -> None:
        log = copy(*opening()[:4], ["leave"], *opening()[4:], ["wait", 60_000])
        self.assertEqual([entry[1] for entry in log], ["connects", "hangs up"])

    def test_nothing_it_sends_breaks_the_copy(self) -> None:
        for value in page.NonsenseTests.VALUES:
            entry = f'{{"name": {value}, "frequency": {value}, "modulation": {value}, "underlying": {value}}}'
            messages = [f'{{"type": "{kind}", "value": {sent}}}' for kind in ("bookmarks", "modes") for sent in (value, f"[{value}]", f"[{entry}]")]
            with self.subTest(value[:60]):
                log = copy(*unfinished(), *[["text", message] for message in messages], ONE_RADIO, ["wait", 60_000])
                self.assertEqual(log[-1][1], "copies")


# As a real one lists them, each cut to what counts here.
MODES = [{"modulation": "nfm", "name": "FM", "type": "analog"}, {"modulation": "usb", "name": "USB", "type": "analog"}, {"modulation": "lsb", "name": "LSB", "type": "analog"},
         {"modulation": "tetra", "name": "TETRA", "type": "analog", "requirements": ["tetra"]},
         {"modulation": "packet", "name": "Packet", "type": "digimode", "underlying": ["nfm"]}, {"modulation": "ft8", "name": "FT8", "type": "digimode", "underlying": ["usb"]},
         {"modulation": "rtty170", "name": "RTTY-170 (45)", "type": "digimode", "underlying": ["usb", "lsb"]},
         {"modulation": "adsb", "name": "ADSB", "type": "digimode", "underlying": ["empty"]}, {"modulation": "ism", "name": "ISM", "type": "digimode", "underlying": ["empty"]}]
CALLING = {"name": "Calling", "frequency": 146_520_000, "mode": "nfm"}
REPEATERS = [{"frequency": 146_940_000, "names": ["Valley"]}]


def one(name, frequency, modulation="nfm", **more) -> dict:
    """One of its own bookmarks, in the shape a real one sends."""
    return {"name": name, "frequency": frequency, "modulation": modulation, "underlying": "", "description": "", "scannable": True, **more}


def sort(own: list, listed: list = (), modes: list = MODES) -> dict:
    return call("webSdrCopySort", {"bookmarks": own, "offers": modes}, VHF, list(listed), REPEATERS)


def brief(entries: list) -> list[tuple]:
    return [(entry["name"], entry["frequency"], entry["mode"]) for entry in entries]


@unittest.skipUnless(shutil.which("node"), "the page's scripts run in node")
class SortTests(unittest.TestCase):
    def test_new_different_and_the_same(self) -> None:
        found = sort([one("Net", 147_000_000), one("Foxhunt", 146_565_000, "dmr"), one("Calling", 146_520_000), one("Early", 145_800_000)],
                     [CALLING, {"name": "Fox", "frequency": 146_565_000, "mode": "nfm"}, {"name": "Elsewhere", "frequency": 444_000_000, "mode": "nfm"}])
        self.assertEqual(brief(found["fresh"]), [("Early", 145_800_000, "nfm"), ("Net", 147_000_000, "nfm")], "lowest first")
        self.assertEqual(brief(found["differ"]), [("Foxhunt", 146_565_000, "dmr")])
        self.assertEqual(found["differ"][0]["was"], {"name": "Fox", "mode": "nfm"}, "what is there now")
        self.assertEqual(found["fresh"][0]["was"], None)
        self.assertEqual((found["same"], found["repeaters"]), (1, 0))

    def test_ones_on_our_repeaters_are_only_counted_by_channel(self) -> None:
        found = sort([one("Valley", 146_940_000), one("Near", 146_940_999), one("Next channel", 146_945_000), one("No sound", 146_940_000, "adsb")])
        self.assertEqual((found["repeaters"], brief(found["fresh"]), found["silent"]), (3, [("Next channel", 146_945_000, "nfm")], []))

    def test_a_text_mode_becomes_the_mode_it_rides_on(self) -> None:
        """As the Web SDR itself says, by the mode or by the bookmark where there are more of them."""
        found = sort([one("Packet", 145_801_000, "packet"), one("FT8", 145_802_000, "ft8"), one("RTTY", 145_803_000, "rtty170"),
                      one("RTTY, LSB", 145_804_000, "rtty170", underlying="lsb"), one("RTTY, odd", 145_805_000, "rtty170", underlying="am")])
        self.assertEqual([(entry["mode"], entry["text"]) for entry in found["fresh"]],
                         [("nfm", "Packet"), ("usb", "FT8"), ("usb", "RTTY-170 (45)"), ("lsb", "RTTY-170 (45)"), ("usb", "RTTY-170 (45)")])
        other = [{"modulation": "packet", "name": "Packet", "underlying": ["am"]}]
        self.assertEqual(sort([one("Packet", 145_801_000, "packet")], modes=other)["fresh"][0]["mode"], "am", "nothing is known better here")

    def test_a_mode_without_sound_is_left_out_and_another_with_sound_kept(self) -> None:
        found = sort([one("Planes", 145_801_000, "adsb"), one("More planes", 145_802_000, "adsb"), one("Sensors", 145_803_000, "ism"), one("Buses", 145_804_000, "tetra"),
                      one("Talk", 145_805_000, "ysf")])
        self.assertEqual(found["silent"], ["ADSB", "ADSB", "ISM"])
        self.assertEqual(brief(found["fresh"]), [("Buses", 145_804_000, "tetra"), ("Talk", 145_805_000, "ysf")], "also one of ours that it doesn't list")
        self.assertEqual(found["fresh"][0]["text"], "")

    def test_a_mode_whose_sound_the_page_cant_play_is_left_out_too(self) -> None:
        """A real one sends the sound of these in messages of another kind (tests/web_sdr/README.md)."""
        real = next(message["received"]["value"] for message in capture("opening")["messages"] if isinstance(message.get("received"), dict) and message["received"]["type"] == "modes")
        wide = ["wfm", "bcfm", "iq", "drm", "dab", "hdr"]
        found = sort([one(mode, 145_801_000 + index, mode) for index, mode in enumerate([*wide, "sam", "freedv", "tetra"])], modes=real)
        self.assertEqual(found["silent"], ["WFM", "BCFM", "IQ", "DRM", "DAB", "HDR"])
        self.assertEqual([entry["mode"] for entry in found["fresh"]], ["sam", "freedv", "tetra"])
        rides = [*real, {"modulation": "rds", "name": "RDS", "type": "digimode", "underlying": ["wfm"]}]
        self.assertEqual(sort([one("RDS", 145_801_000, "rds")], modes=rides)["silent"], ["RDS"], "nor one that rides on such a mode")

    def test_a_mode_it_says_nothing_of_cant_be_used(self) -> None:
        modes = [{"modulation": "loop", "type": "digimode", "underlying": ["loop"]}, {"modulation": "none", "type": "digimode", "underlying": []}, {"modulation": "bare", "type": "digimode"},
                 {"modulation": "Upper case", "type": "analog"}, {"modulation": "x" * 33, "type": "analog"}, {"modulation": "lost", "type": "digimode", "underlying": ["unknown"]}]
        found = sort([one("One", 145_800_000 + index, mode) for index, mode in enumerate(("loop", "none", "bare", "Upper case", "x" * 33, "lost", "unknown", "", None, 7))], modes=modes)
        self.assertEqual((found["unusable"], found["fresh"], found["silent"]), (10, [], []))

    def test_a_name_is_what_the_server_makes_of_it(self) -> None:
        """Otherwise a copied one would differ from the Web SDR's for good."""
        typed = (" Two\n lines\t here ", "<b>Markup</b> & \"quotes\"", "turned\u202earound", "x" * 41, "n\u00e4me " * 30, "\U0001f4fb" * 41, "wide\u3000\u00a0space", 146.52)
        found = sort([one(name, 145_800_000 + index) for index, name in enumerate(typed)])
        self.assertEqual([entry["name"] for entry in found["fresh"]], ["Two lines here", "<b>Markup</b> & \"quotes\"", "turned around", "x" * 40, ("n\u00e4me " * 30)[:39], "\U0001f4fb" * 40, "wide space", "146.52"])
        self.assertEqual([entry["cut"] for entry in found["fresh"]], [False, False, False, True, True, True, False, False])
        for entry in found["fresh"]:
            self.assertEqual(clean_name(entry["name"]), entry["name"], "the server's own rule")
        again = sort([one(name, 145_800_000 + index) for index, name in enumerate(typed)], [{key: entry[key] for key in ("name", "frequency", "mode")} for entry in found["fresh"]])
        self.assertEqual((again["same"], again["fresh"], again["differ"]), (len(typed), [], []))

    def test_what_isnt_a_bookmark_of_this_band_is_counted_as_unusable(self) -> None:
        wrong = [None, 7, "text", [], {}, one("", 146_000_000), one(" \n\u200b", 146_000_000), one({"toString": 1}, 146_000_000), one("Text", "146.52"), one("A fraction", 146_000_000.5),
                 one("Yes", True), one("None", None), one("Zero", 0), one("Below", -146_000_000), one("Too high", 10**12), one("Another band", 444_000_000), one("A list", [146_000_000])]
        found = sort([*wrong, one("Good", 146_000_000)])
        self.assertEqual((found["unusable"], brief(found["fresh"])), (len(wrong), [("Good", 146_000_000, "nfm")]))

    def test_two_on_one_frequency_are_told_of_and_the_same_one_twice_is_one(self) -> None:
        found = sort([one("Mixed", 146_000_000), one("Mixed", 146_000_000, "ysf"), one("Mixed", 146_000_000), one("Alone", 146_005_000), one("Packet", 146_005_000, "packet"), one("Packet", 146_005_000)])
        self.assertEqual([(*entry, rivals) for entry, rivals in zip(brief(found["fresh"]), [entry["rivals"] for entry in found["fresh"]])],
                         [("Mixed", 146_000_000, "nfm", 2), ("Mixed", 146_000_000, "ysf", 2), ("Alone", 146_005_000, "nfm", 2), ("Packet", 146_005_000, "nfm", 2)])
        self.assertEqual(found["twice"], 2)
        found = sort([one("Calling", 146_520_000), one("Calling", 146_520_000, "ysf")], [CALLING])
        self.assertEqual((found["same"], [(entry["mode"], entry["rivals"]) for entry in found["differ"]]), (1, [("ysf", 1)]))

    def test_thousands_are_cut_and_it_says_so(self) -> None:
        many = [one(f"Channel {index}", 145_700_000 + 200 * index) for index in range(8000)]
        found = read_sorted(many)
        self.assertEqual((len(found["fresh"]), found["more"]), (2000, True))
        self.assertFalse(read_sorted(many[:2000])["more"])

    def test_nothing_in_it_hangs_or_throws(self) -> None:
        for value in page.NonsenseTests.VALUES:
            entry = f'{{"name": {value}, "frequency": {value}, "modulation": {value}, "underlying": {value}}}'
            good = f'{{"name": "Good", "frequency": 146000000, "modulation": "x", "underlying": {value}}}'
            mode = f'{{"modulation": "x", "name": {value}, "type": {value}, "underlying": {value}}}'
            with self.subTest(value[:60]):
                steps = [*unfinished(), ["text", f'{{"type": "modes", "value": [{value}, {mode}, {{"modulation": "x", "type": "digimode", "underlying": [{value}]}}]}}'],
                         ["text", f'{{"type": "bookmarks", "value": [{value}, {entry}, {good}]}}'], ONE_RADIO]
                self.assertLess(len(json.dumps(sorted_after(steps))), 1000, "no name is longer than a name")


def listing(count: int) -> list[dict]:
    return [{"name": f"Kept {index}", "frequency": 444_000_000 + index, "mode": "nfm"} for index in range(count)]


@unittest.skipUnless(shutil.which("node"), "the page's scripts run in node")
class TickTests(unittest.TestCase):
    """What is ticked, as somebody goes through the checklist."""

    OWN = [one("Net", 146_000_000), one("Net, digital", 146_000_000, "ysf"), one("Foxhunt", 146_565_000), one("Calling now", 146_520_000), one("Calling, digital", 146_520_000, "dmr")]

    def ticks(self, *steps: list, own: list = OWN, listed: list = (CALLING,)) -> list[dict]:
        """What is ticked after each step, as run.js has them."""
        return node(ticks=[{"link": {"bookmarks": own, "offers": MODES}, "band": VHF, "listed": list(listed), "placed": REPEATERS, "steps": list(steps)}])["ticks"][0]

    def test_it_starts_with_nothing_ticked(self) -> None:
        [start] = self.ticks()
        self.assertEqual(start, {"names": [], "right": False, "words": "The list has 1 bookmark and holds 200: 199 new ones fit."})
        self.assertEqual(self.ticks(listed=[])[0]["words"], "The list is empty and holds 200: 200 new ones fit.")

    def test_of_two_on_one_frequency_only_one_is_ticked(self) -> None:
        after = self.ticks(["tick", "Net"], ["tick", "Net, digital"], ["tick", "Calling now"], ["tick", "Calling, digital"], ["tick", "Calling, digital"])
        self.assertEqual([step["names"] for step in after[1:]], [["Net"], ["Net, digital"], ["Net, digital", "Calling now"], ["Net, digital", "Calling, digital"], ["Net, digital"]])

    def test_all_new_ones_and_only_those(self) -> None:
        after = self.ticks(["all"])
        self.assertEqual(after[1]["names"], ["Net", "Foxhunt"], "the first of two on one frequency")
        after = self.ticks(["tick", "Net, digital"], ["tick", "Calling now"], ["all"])
        self.assertEqual(after[3]["names"], ["Net, digital", "Calling now", "Foxhunt"], "and what was ticked stays")

    def test_it_says_how_many_fit_before_anyone_copies(self) -> None:
        own = [one(f"Channel {index}", 146_000_000 + 5000 * index) for index in range(4)] + [one("Changed", 444_000_000 - 297_000_000)]
        full = [*listing(197), {"name": "Was", "frequency": 147_000_000, "mode": "nfm"}]  # 198
        after = self.ticks(["all"], ["tick", "Channel 2"], ["tick", "Channel 1"], ["tick", "Channel 1"], ["tick", "Changed"], own=own, listed=full)
        self.assertEqual([(step["right"], step["words"]) for step in after], [
            (False, "The list has 198 bookmarks and holds 200: 2 new ones fit."),
            (True, "The list has 198 bookmarks and holds 200: no more new ones fit."),
            (False, "The list has 198 bookmarks and holds 200, so only 2 of these 3 new ones fit. Untick 1."),
            (True, "The list has 198 bookmarks and holds 200: no more new ones fit."),
            (False, "The list has 198 bookmarks and holds 200, so only 2 of these 3 new ones fit. Untick 1."),
            (False, "The list has 198 bookmarks and holds 200, so only 2 of these 3 new ones fit. Untick 1."),
        ])
        self.assertEqual(after[1]["names"], ["Channel 0", "Channel 1"])
        [start, ticked] = self.ticks(["tick", "Changed"], own=own, listed=[*full, *listing(199)[197:]])
        self.assertEqual(start["words"], "The list is full: it has 200 bookmarks, and no new one fits. One that differs takes no room.")
        self.assertTrue(ticked["right"], "one in place of another needs no room")
        full = listing(200)
        after = self.ticks(["tick", "Channel 0"], ["tick", "Channel 1"], own=own, listed=full)
        self.assertEqual([(step["right"], step["words"]) for step in after[1:]], [(False, "The list has 200 bookmarks and holds 200, so the new one that is ticked doesn't fit. Untick 1."),
                         (False, "The list has 200 bookmarks and holds 200, so none of these 2 new ones fits. Untick 2.")])
        full = [*listing(197), {"name": "Was", "frequency": 147_000_000, "mode": "nfm"}]
        after = self.ticks(["all"], ["tick", "Channel 3"], own=own, listed=[*full, *listing(198)[197:]])
        self.assertEqual([step["words"] for step in after], ["The list has 199 bookmarks and holds 200: 1 new one fits.", "The list has 199 bookmarks and holds 200: no more new ones fit.",
                         "The list has 199 bookmarks and holds 200, so only 1 of these 2 new ones fits. Untick 1."])

    def test_a_list_that_changed_keeps_the_ticks_that_still_mean_the_same(self) -> None:
        """Another admin was at it. A tick for what isn't there as it was shown is gone, and the one who ticked it looks again."""
        edited, added = {**CALLING, "name": "Renamed"}, {"name": "Fox", "frequency": 146_565_000, "mode": "nfm"}
        ticks = (["tick", "Net"], ["tick", "Foxhunt"], ["tick", "Calling now"])
        for what, now, names in (("nothing on these", [CALLING, *listing(3)], ["Net", "Foxhunt", "Calling now"]), ("edited", [edited], ["Net", "Foxhunt"]),
                                 ("deleted", [], ["Net", "Foxhunt"]), ("added", [CALLING, added], ["Net", "Calling now"]),
                                 ("copied too", [CALLING, {"name": "Net", "frequency": 146_000_000, "mode": "nfm"}], ["Foxhunt", "Calling now"])):
            with self.subTest(what):
                self.assertEqual(self.ticks(*ticks, ["changed", now])[-1]["names"], names)

    def test_what_is_sent_says_what_was_there(self) -> None:
        [sent] = self.ticks(["tick", "Net, digital"], ["tick", "Calling now"], ["send"])[-1:]
        self.assertEqual(sent, [{"name": "Net, digital", "frequency": 146_000_000, "mode": "ysf", "was": None},
                                {"name": "Calling now", "frequency": 146_520_000, "mode": "nfm", "was": {"name": "Calling", "mode": "nfm"}}])


@unittest.skipUnless(shutil.which("node"), "the page's scripts run in node")
class CountTests(unittest.TestCase):
    def test_what_is_only_counted_in_words(self) -> None:
        nothing = {"fresh": [], "differ": [], "same": 0, "repeaters": 0, "twice": 0, "unusable": 0, "silent": [], "more": False}
        self.assertEqual(call("webSdrCopyCounts", nothing), [])
        self.assertEqual(call("webSdrCopyCounts", {**nothing, "same": 1, "repeaters": 1, "twice": 1, "unusable": 1, "silent": ["ADSB"], "more": True}), [
            "1 is in the list already.", "1 is on a repeater's frequency, where only the repeater shows.", "1 is in a mode that can't be heard here (ADSB).", "1 is there twice.",
            "1 can't be used: it has no name, no frequency in this band, or a mode the Web SDR doesn't describe.", "There are more than 2000, and only the first 2000 were looked at."])
        self.assertEqual(call("webSdrCopyCounts", {**nothing, "same": 3, "repeaters": 2, "twice": 2, "unusable": 12, "silent": ["ADSB", "ISM", "ADSB", "A", "B", "C"]}), [
            "3 are in the list already.", "2 are on repeaters' frequencies, where only the repeater shows.", "6 are in modes that can't be heard here (ADSB, ISM, A and more).", "2 are there twice.",
            "12 can't be used: they have no name, no frequency in this band, or a mode the Web SDR doesn't describe."])


@unittest.skipUnless(shutil.which("node"), "the page's scripts run in node")
class DemoTests(unittest.IsolatedAsyncioTestCase):
    """The made-up Web SDR's own bookmarks: about a dozen on each band, in which each case of the checklist comes up."""

    REPEATERS = [{"frequency": 146_940_000, "names": ["Valley"]}, {"frequency": 147_300_000, "names": ["Ridge Hill"]}, {"frequency": 448_500_000, "names": ["Mesa Peak"]}]
    BANDS = (("VHF 2 m", "vhf|2m", 145_700_000, 148_100_000), ("VHF 70 cm", "vhf|70cm", 442_976_000, 445_024_000), ("UHF 70 cm", "uhf|70cm", 447_400_000, 449_800_000))

    async def lists(self) -> dict[str, list]:
        """What comes with each band, as a viewer gets it; and the modes."""
        found = {}
        async with Site("[web_sdr]\nurl = demo\n", demo=True) as site, Viewer(site.client) as viewer, Viewer(site.client) as other:
            def last(messages: list, what: str) -> list:
                return [message["value"] for message in messages if kind(message) == what][-1]
            opening = await viewer.opening()
            found["modes"], found["vhf|2m"] = last(opening, "modes"), last(opening, "bookmarks")
            await viewer.send("selectprofile", params={"profile": "vhf|70cm"})
            found["between"] = last(await viewer.until(lambda message: kind(message) == "bookmarks"), "bookmarks")
            found["vhf|70cm"] = last(await viewer.until(lambda message: kind(message) == "bookmarks"), "bookmarks")
            await other.opening()
            await other.send("setsdr", params={"sdr": "uhf"})
            await other.until(lambda message: kind(message) == "config" and message["value"].get("center_freq") == 448_600_000)
            found["uhf|70cm"] = last(await other.until(lambda message: kind(message) == "bookmarks"), "bookmarks")
        return found

    async def test_each_case_comes_up_on_each_band(self) -> None:
        lists = await self.lists()
        self.assertEqual(lists["between"], lists["vhf|2m"], "a real one sends the old band's once more")
        for name, band, low, high in self.BANDS:
            with self.subTest(name):
                own = lists[band]
                self.assertTrue(10 <= len(own) <= 16, len(own))
                self.assertTrue(all(entry.keys() == one("", 1).keys() for entry in own))
                found = call("webSdrCopySort", {"bookmarks": own, "offers": lists["modes"]}, {"name": name, "low": low, "high": high}, [], self.REPEATERS)
                fresh = found["fresh"]
                self.assertEqual({entry["text"] for entry in fresh} - {""}, {"Packet", "FT8"})
                self.assertIn("tetra", {entry["mode"] for entry in fresh})
                self.assertEqual(max(entry["rivals"] for entry in fresh), 2)
                self.assertTrue(any(entry["cut"] for entry in fresh))
                self.assertEqual((found["silent"], found["twice"], found["unusable"], found["repeaters"]), (["ADSB"], 1, 1, 0 if band == "vhf|70cm" else 1))
                kept = [{key: entry[key] for key in ("name", "frequency", "mode")} for entry in fresh]
                again = call("webSdrCopySort", {"bookmarks": own, "offers": lists["modes"]}, {"name": name, "low": low, "high": high}, [*kept[:1], {**kept[1], "name": "Renamed"}], self.REPEATERS)
                self.assertEqual((again["same"], len(again["differ"])), (1, 1), "and once the site has some, the other two")


if __name__ == "__main__":
    unittest.main()
