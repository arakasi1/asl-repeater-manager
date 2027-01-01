"""The squelch of a Web SDR, and the modes to listen in (#401), in plain node without a page: what the Web SDR is told, and
what somebody then hears.

The waterfall here is the made-up Web SDR's, which is held to a real one's, and the sum from it to the squelch is held to what a
real one's own meter said. Whether its squelch is open follows from what it was told and from how strong the channel is.
"""

import base64
import json
import math
import random
import shutil
import struct
import unittest
from unittest import mock

from test_web_sdr_listening import FM_ONLY, NAMES, SOUND, sent, sounds
from test_web_sdr_page import GREETING, call, came, config, node, of, visit
from web_sdr_viewer import capture, decode

from asl_rm import demo_air
from asl_rm.demo_air import DMR, FM, NOISE, PADDING, Band, Signal, compress, waterfall_line

NEEDS_NODE = unittest.skipUnless(shutil.which("node"), "the page's scripts run in node")
VHF = Band("2 m", 146_900_000, 2_400_000, 146_520_000)
RIDGE, EMPTY = 147_300_000, 146_200_000
CHANNEL = NOISE + 10 * math.log10(8000 / VHF.rate)  # the noise in FM's filter, -50.8
CLOSED, OPEN = 100, -150
STEP = 100  # ms from one line to the next
USB = {"is": "usb"}


def on_band(band: Band, profile: str = "2m") -> list:
    return config(sdr_id="vhf", profile_id=profile, center_freq=band.center, samp_rate=band.rate)


GREETED = [["open"], ["text", GREETING], config(fft_size=4096, fft_compression="adpcm", audio_compression="adpcm", max_clients=20)]


def line(signals: tuple = (), band: Band = VHF, gain: float = 0) -> list:
    """A waterfall line with these on the air, ``gain`` dB stronger than usual."""
    data = waterfall_line(band, list(signals))
    if gain:
        levels = [level + round(100 * gain) for level in decode(data)]
        data = compress([levels[0]] * PADDING + levels)[0]
    return ["binary", base64.b64encode(b"\x01" + data).decode()]


def air(seconds: float, *signals: Signal, band: Band = VHF, gain: float = 0) -> list[list]:
    """A waterfall with these on the air for so long."""
    return [step for _ in range(round(seconds * 1000 / STEP)) for step in (["wait", STEP], line(signals, band, gain))]


def meter(level: float) -> list:
    return ["text", {"type": "smeter", "value": 10 ** (level / 10)}]


def levels(log: list[list]) -> list[list]:
    """Each squelch the Web SDR was told: [seconds, dB]."""
    told = [(entry[0], json.loads(entry[2]).get("params", {})) for entry in of(log, "sends") if entry[2].startswith("{")]
    return [[when, params["squelch_level"]] for when, params in told if "squelch_level" in params]


def over(level: float, power: float) -> float:
    """How strong a channel is with this much noise and a signal on it, as the meter adds them up."""
    return 10 * math.log10(10 ** (level / 10) + 10 ** (power / 10))


@NEEDS_NODE
class SumTests(unittest.TestCase):
    """From the waterfall's scale to the squelch's, against a real one's meter on a channel with nobody on it."""

    def level(self, name: str, mode: dict | None = None) -> float:
        """What Auto sets on the empty channel of a capture, less its 10 dB."""
        found = capture(name)
        click = ["click", found["expected"]["empty_channel"]["frequency"], *([mode] if mode else [])]
        return levels(visit(["open"], ["text", GREETING], config(**found["settings"]), ["wait", 300], *came(name), click))[0][1] - 10

    def test_what_a_real_ones_meter_said(self) -> None:
        """Two sample rates, two sizes, compressed and not. The margin is what 45 setups gave."""
        for name in ("waterfall-2m", "waterfall-uhf", "waterfall-2m-none"):
            with self.subTest(name):
                self.assertAlmostEqual(self.level(name), capture(name)["expected"]["empty_channel"]["smeter_db"], delta=0.3)

    def test_the_filters_width_counts(self) -> None:
        """On the same channel the real one's meter said this in each mode, as the mean of 11 seconds."""
        for key, said, margin in (("am", -50.7, 0.3), ("usb", -55.6, 0.3), ("lsb", -55.8, 0.4), ("cw", -67.5, 1)):  # so narrow, it moves more
            with self.subTest(key):
                self.assertAlmostEqual(self.level("waterfall-2m", {"is": key}), said, delta=margin)


@NEEDS_NODE
class AutoTests(unittest.TestCase):
    """Auto doesn't shut out who talks, and doesn't open for nobody."""

    WEAK = -36.0  # a signal 15 dB over the noise

    def watched(self, *steps: list, band: Band = VHF) -> list[list]:
        return visit(*GREETED, on_band(band), NAMES, *steps)

    def assert_right(self, level: float, noise: float = CHANNEL, talker: float | None = WEAK) -> None:
        """It is shut for the noise, whose meter moves by 0.35 dB, with room to spare; and open for the talker."""
        self.assertGreater(level, noise + 5, "hiss")
        if talker is not None:
            self.assertLess(level, over(noise, talker) - 2, "shut out")

    def test_a_click_has_its_squelch_at_once_from_the_lines_before_it(self) -> None:
        log = self.watched(*air(4), ["click", RIDGE], *air(5))
        [[when, level], *more] = levels(log)
        self.assertEqual([when, more], [4, []], "and it stays, so nothing more is sent")
        self.assertAlmostEqual(level, CHANNEL + 10, delta=0.3)
        self.assertEqual(sent(log)[1], {"type": "dspcontrol", "params": {"squelch_level": level, "offset_freq": 400_000, **FM_ONLY}})

    def test_someone_who_talks_before_and_while_it_is_tuned_raises_nothing(self) -> None:
        for power in (self.WEAK, -18, -3):
            talks = Signal(RIDGE, FM, power)
            with self.subTest(power=power):
                found = levels(self.watched(*air(4, talks), ["click", RIDGE], *air(4, talks), *air(4)))
                self.assertLess(max(level for _, level in found), CHANNEL + 11)
                self.assertGreater(min(level for _, level in found), CHANNEL + 9)

    def test_nor_do_busy_neighbors_on_one_side_or_on_both(self) -> None:
        above, below = ([Signal(RIDGE + way * off, FM, -12) for off in (15_000, 30_000, 45_000, 60_000)] for way in (1, -1))
        for what, there in (("one", above), ("both", above + below), ("both, and a talker", [*above, *below, Signal(RIDGE, FM, self.WEAK)]),
                            ("one that fills its side", [Signal(RIDGE + off, DMR, -12) for off in range(15_000, 100_000, 10_000)])):
            with self.subTest(what):
                log = self.watched(*air(4), ["click", RIDGE], *air(4, *there), *air(4))
                for _, level in levels(log):
                    self.assert_right(level)
                    self.assertLess(level, CHANNEL + 13)

    def test_near_the_edge_of_the_band(self) -> None:
        """One side is all there is, or most of it."""
        for frequency in (145_700_000, 145_710_000, 148_095_000, 148_100_000):
            talks = Signal(frequency, FM, self.WEAK)
            with self.subTest(frequency=frequency):
                [[_, level], *more] = levels(self.watched(*air(4, talks), ["click", frequency], *air(2, talks)))
                self.assertEqual(more, [])
                self.assertAlmostEqual(level, CHANNEL + 10, delta=0.5)

    def test_it_follows_a_gain_that_changes(self) -> None:
        """Someone at the Web SDR turns it up or down by 10 dB: the noise and everybody with it."""
        for gain in (10, -10):
            with self.subTest(gain=gain):
                log = self.watched(*air(4), ["click", RIDGE], *air(1), *air(6, gain=gain))
                told = levels(log)
                self.assertAlmostEqual(told[-1][1], CHANNEL + gain + 10, delta=0.6)
                self.assertLessEqual(told[-1][0], 5 + 3.5, "within about 3 seconds")
                if gain > 0:  # the noise would be just at the old level
                    self.assertGreater(next(level for when, level in told if when > 5), CHANNEL + gain + 0.5, "its first line is enough to shut it")
                self.assertTrue(all(later[0] - sooner[0] >= 0.19 for sooner, later in zip(told[1:], told[2:])), "no more than five a second")

    def test_noise_that_was_not_averaged(self) -> None:
        """A Web SDR whose owner has turned the averaging of its lines off: each bin is anywhere from 20 dB down to 8 up."""
        rough = [round(100 * (NOISE + demo_air.FULL_BIN - 10 * math.log10(demo_air.BINS) + 10 * math.log10(random.expovariate(1)))) for _ in range(4 * demo_air.BINS)]
        with mock.patch.object(demo_air, "_noise", lambda: rough):
            for _, level in levels(self.watched(*air(4), ["click", RIDGE], *air(3, Signal(RIDGE, FM, self.WEAK)))):
                self.assert_right(level)
                self.assertGreater(level, CHANNEL + 8)

    def test_another_frequency_is_another_measurement_without_a_wait(self) -> None:
        """Where the noise differs along the band, as it does on a real receiver."""
        def slope(seconds: float) -> list[list]:
            found = []
            for _ in range(round(seconds * 10)):
                raised = [level + (1500 if at > 2048 else 0) for at, level in enumerate(decode(waterfall_line(VHF, [])))]
                found += [["wait", STEP], ["binary", base64.b64encode(b"\x01" + compress([raised[0]] * PADDING + raised)[0]).decode()]]
            return found
        found = levels(self.watched(*slope(4), ["click", RIDGE], *slope(1), ["click", EMPTY], *slope(1)))
        self.assertEqual([when for when, _ in found], [4, 5])
        self.assertAlmostEqual(found[0][1], CHANNEL + 25, delta=0.5)
        self.assertAlmostEqual(found[1][1], CHANNEL + 10, delta=0.5)

    def test_another_band_is_measured_anew(self) -> None:
        loud = 20  # dB more than the one before
        high = Band("2 m high", 147_000_000, 2_048_000, 147_000_000)
        log = self.watched(*air(4), ["click", RIDGE], *air(1), on_band(high, "high"), *air(4, band=high, gain=loud))
        told = [[when, level] for when, level in levels(log) if when > 4]
        self.assertEqual(told[0][1], CLOSED, "nothing from the old band counts")
        self.assertAlmostEqual(told[1][1], NOISE + 10 * math.log10(8000 / high.rate) + loud + 10, delta=0.5)
        self.assertEqual(len(told), 2)
        self.assertLess(told[1][0] - told[0][0], 0.35, "after three lines")

    def test_a_band_narrower_than_what_is_left_out(self) -> None:
        narrow = Band("narrow", 7_000_000, 12_000, 7_000_000)
        log = visit(*GREETED, on_band(narrow), *air(2, band=narrow), ["click", 7_000_000], *air(1, band=narrow))
        self.assertAlmostEqual(levels(log)[0][1], NOISE + 10 * math.log10(8000 / narrow.rate) + 10, delta=1)

    def test_lines_of_nonsense_set_no_squelch(self) -> None:
        for value in (math.nan, math.inf, -math.inf, 1e30, -1e30):
            with self.subTest(value=value):
                wrong = ["binary", base64.b64encode(b"\x01" + struct.pack("<64f", *[value] * 64)).decode()]
                log = visit(*GREETED[:2], config(fft_size=64, fft_compression="none"), on_band(VHF), *[["wait", STEP], wrong] * 5, ["click", RIDGE], *[["wait", STEP], wrong] * 5)
                self.assertTrue(all(OPEN <= level <= CLOSED for _, level in levels(log)), levels(log))


PIECES = [["wait", 62], SOUND] * 4


@NEEDS_NODE
class FirstMomentTests(unittest.TestCase):
    """Whatever somebody tunes to, it never begins with hiss. A real one lets 0.4 seconds through after each time it is tuned,
    whatever the squelch is, and its meter comes every quarter of a second."""

    def quarters(self, count: int, *levels: float) -> list[list]:
        return [step for at in range(count) for step in (*PIECES, meter(levels[min(at, len(levels) - 1)]))]

    def test_an_empty_channel_is_silent_from_the_start(self) -> None:
        log = visit(*GREETED, on_band(VHF), *air(1), ["click", EMPTY], *self.quarters(2, CHANNEL))
        self.assertEqual(sounds(log), 0)

    def test_from_someone_who_talks_to_an_empty_one(self) -> None:
        """The first reading is still of the last frequency, and comes with the old sound."""
        log = visit(*GREETED, on_band(VHF), *air(1), ["click", RIDGE], *self.quarters(4, -20), ["click", EMPTY], ["wait", 20], meter(-20), *self.quarters(2, CHANNEL + 1))
        self.assertEqual([entry for entry in of(log, "sound") if entry[0] > 2], [])

    def test_someone_who_talks_is_heard_by_the_first_reading(self) -> None:
        log = visit(*GREETED, on_band(VHF), *air(1), ["click", RIDGE], *self.quarters(4, -20))
        self.assertLess(of(log, "sound")[0][0], 1.35)
        self.assertEqual(sounds(log), 12)

    def test_without_a_meter_what_comes_later_is_heard(self) -> None:
        log = visit(*GREETED, on_band(VHF), *air(1), ["click", RIDGE], *PIECES * 8)
        self.assertGreater(of(log, "sound")[0][0], 2)

    def test_before_the_noise_is_known_it_is_closed(self) -> None:
        """A click that connects, and nobody on the channel, and then somebody."""
        log = visit(["click", EMPTY], *GREETED, on_band(VHF), *self.quarters(1, CHANNEL), line(), *self.quarters(1, CHANNEL), line(), *PIECES, line(), *self.quarters(1, CHANNEL), *self.quarters(2, -20))
        told = levels(log)
        self.assertEqual([told[0], len(told)], [[0, CLOSED], 2])
        self.assertAlmostEqual(told[1][1], CHANNEL + 10, delta=0.5)
        first = of(log, "sound")[0][0]
        self.assertGreater(first, told[1][0])
        self.assertLess(first, 1.5)

    def test_by_hand_fully_open_it_is_heard_from_the_start(self) -> None:
        log = visit(*GREETED, on_band(VHF), *air(1), ["squelch", OPEN], ["click", EMPTY], *self.quarters(2, CHANNEL))
        self.assertLess(of(log, "sound")[0][0], 1.3)


@NEEDS_NODE
class ByHandTests(unittest.TestCase):
    """The slider, and Auto to undo it."""

    WATCHING = [*GREETED, on_band(VHF), NAMES, *air(1)]

    def last(self, *steps: list) -> float:
        return levels(visit(*self.WATCHING, *steps))[-1][1]

    def test_it_stays_through_noise_stop_and_other_frequencies(self) -> None:
        log = visit(*self.WATCHING, ["click", RIDGE], *air(1), ["squelch", -45], *air(1), *air(3, gain=10), ["click", EMPTY], ["hush"], *air(1), ["listen"], *air(1))
        self.assertEqual([level for _, level in levels(log)][1:], [-45, -45, CLOSED, -45])

    def test_set_while_nobody_listens_it_is_told_with_listen(self) -> None:
        log = visit(*self.WATCHING, ["squelch", -45], *air(1), ["click", RIDGE])
        self.assertEqual([level for _, level in levels(log)], [-45])

    def test_auto_takes_it_back_at_once(self) -> None:
        log = visit(*self.WATCHING, ["click", RIDGE], ["squelch", -90], ["wait", 300], ["squelch", None])
        self.assertEqual([when for when, _ in levels(log)], [1, 1, 1.3])
        self.assertAlmostEqual(levels(log)[-1][1], CHANNEL + 10, delta=0.5)

    def test_another_band_or_radio_takes_it_back(self) -> None:
        other = Band("other", 147_000_000, 2_400_000, 147_000_000)
        for what, change in (("band", on_band(other, "other")), ("radio", config(sdr_id="uhf", profile_id="2m", center_freq=VHF.center, samp_rate=VHF.rate))):
            with self.subTest(what):
                self.assertAlmostEqual(self.last(["click", RIDGE], ["squelch", -90], ["hush"], change, ["wait", 300], *air(1, band=other), ["click", RIDGE]), CHANNEL + 10, delta=0.5)
        self.assertEqual(self.last(["click", RIDGE], ["squelch", -90], ["lost"], ["wait", 2000], ["try"], *self.WATCHING, ["click", RIDGE]), -90, "the same band on another connection")

    def test_a_dragged_slider_sends_little_and_its_last_place_arrives(self) -> None:
        drag = [step for at in range(200) for step in (["squelch", -100 + at / 4], ["wait", 10])]
        told = levels(visit(*self.WATCHING, ["click", RIDGE], ["wait", 500], *drag, ["wait", 500]))[1:]
        self.assertLessEqual(len(told), 11, "2 seconds of it")
        self.assertEqual(told[0][1], -100, "at once")
        self.assertEqual(told[-1][1], -50.25)

    def test_nothing_is_sent_after_stop(self) -> None:
        log = visit(*self.WATCHING, ["click", RIDGE], ["squelch", -90], ["squelch", -80], ["hush"], *air(1), ["squelch", -70], ["wait", 1000])
        self.assertEqual(levels(log)[-1][1], CLOSED)


@NEEDS_NODE
class ModeTests(unittest.TestCase):
    """Another mode for what is tuned, and those a Web SDR has."""

    KEYS = ["nfm", "am", "usb", "lsb", "cw", "dmr", "ysf", "dstar", "nxdn", "p25", "m17"]
    WATCHING = [*GREETED, on_band(VHF), NAMES, *air(1)]

    def test_it_retunes_in_that_mode_with_a_squelch_for_its_filter(self) -> None:
        log = visit(*self.WATCHING, ["click", RIDGE], ["wait", 300], ["mode", USB])
        params = sent(log)[4]["params"]
        self.assertAlmostEqual(params.pop("squelch_level"), CHANNEL + 10 + 10 * math.log10(2600 / 8000), delta=0.5)
        self.assertEqual(params, {"offset_freq": 400_000, "mod": "usb", "low_cut": 150, "high_cut": 2750, "secondary_mod": False})
        self.assertEqual(of(log, "listen"), [[1, "listen", "on", ""]], "it plays on")

    def test_a_digital_mode_gets_an_open_squelch_and_stop_still_leaves_it(self) -> None:
        log = visit(*self.WATCHING, ["click", RIDGE], ["wait", 300], ["mode", {"is": "dmr"}], *air(3, gain=10), ["squelch", -20], ["hush"])
        self.assertEqual([level for _, level in levels(log)][1:], [OPEN, CLOSED])
        self.assertEqual(sent(log)[-1]["params"], FM_ONLY)

    def test_picked_while_nobody_listens_it_is_for_listen(self) -> None:
        log = visit(*self.WATCHING, ["click", RIDGE], ["hush"], ["mode", USB], ["wait", 5000])
        self.assertEqual(sent(log)[-1], {"type": "dspcontrol", "params": {"squelch_level": CLOSED}})
        log = visit(*self.WATCHING, ["click", RIDGE], ["hush"], ["mode", USB], ["listen"])
        self.assertEqual(sent(log)[-2]["params"]["mod"], "usb")
        self.assertEqual(sent(visit(*self.WATCHING, ["mode", USB])), [], "nothing is tuned")

    def test_it_is_for_this_frequency_only(self) -> None:
        log = visit(*self.WATCHING, ["click", RIDGE], ["mode", USB], ["click", EMPTY], ["click", RIDGE])
        self.assertEqual([message["params"]["mod"] for message in sent(log) if "mod" in message.get("params", {})], ["nfm", "usb", "nfm", "nfm"])

    def modes(self, *messages: list) -> list[str]:
        """Which of ours a Web SDR has that says this."""
        link = node(links=[[["open"], ["text", GREETING], *messages]])["links"][0]
        return [key for key in self.KEYS if call("webSdrHasMode", link, key)]

    def test_each_mode_is_what_a_real_one_calls_it_with_its_filter(self) -> None:
        offers = {mode["modulation"]: mode for message in capture("opening")["messages"] if isinstance(message.get("received"), dict) and message["received"]["type"] == "modes"
                  for mode in message["received"]["value"]}
        log = visit(*self.WATCHING, *(["click", RIDGE, {"is": key}] for key in self.KEYS))
        found = [message["params"] for message in sent(log) if "mod" in message.get("params", {})]
        self.assertEqual([one["mod"] for one in found], self.KEYS)
        for one in found:
            self.assertEqual({name: one[name] for name in ("low_cut", "high_cut")}, offers[one["mod"]]["bandpass"], one["mod"])
            self.assertEqual(one["squelch_level"] != OPEN, offers[one["mod"]]["squelch"], one["mod"])

    def test_those_it_has(self) -> None:
        said = [["text", message["received"]] for message in capture("opening")["messages"] if isinstance(message.get("received"), dict) and message["received"]["type"] in ("modes", "features")]
        self.assertEqual(self.modes(*said), self.KEYS, "a real one that has them all")
        features, modes = ({message[1]["type"]: message[1]["value"] for message in said}[kind] for kind in ("features", "modes"))
        text = [["text", {"type": "features", "value": {**features, "digital_voice_digiham": False}}], ["text", {"type": "modes", "value": modes}]]
        self.assertEqual(self.modes(*text), ["nfm", "am", "usb", "lsb", "cw", "m17"], "without the program for most of the digital ones")
        self.assertEqual(self.modes(*reversed(text)), self.modes(*text))
        fewer = ["text", {"type": "modes", "value": [mode for mode in modes if mode["modulation"] != "cw"]}]
        self.assertEqual(self.modes(said[0], said[1], fewer), [key for key in self.KEYS if key != "cw"])

    def test_it_plays_none_of_those_that_send_their_sound_another_way(self) -> None:
        said = [["text", message["received"]] for message in capture("opening")["messages"] if isinstance(message.get("received"), dict) and message["received"]["type"] in ("modes", "features")]
        for messages in ([], said):
            link = node(links=[[["open"], ["text", GREETING], *messages]])["links"][0]
            self.assertEqual([key for key in ("wfm", "bcfm", "iq", "drm", "dab", "hdr", "sam", "tetra") if call("webSdrHasMode", link, key)], ["sam", "tetra"])
        self.assertEqual(call("webSdrLacks", "wfm", "WFM"), "This page can't play WFM")
        self.assertEqual(call("webSdrLacks", "ysf", "YSF"), "The Web SDR has no YSF")

    def test_as_long_as_it_hasnt_said_each_counts_as_there(self) -> None:
        features = ["text", {"type": "features", "value": {"core": True}}]
        for messages in ([], [features], [["text", {"type": "modes", "value": [{"modulation": "nfm"}]}]], [features, ["text", {"type": "modes", "value": "none"}]]):
            self.assertEqual(self.modes(*messages), self.KEYS)
        self.assertEqual(self.modes(features, ["text", {"type": "modes", "value": [None, 5, {"modulation": "am", "requirements": ["constructor"]}, {"modulation": "nfm"}]}]), ["nfm"])


if __name__ == "__main__":
    unittest.main()
