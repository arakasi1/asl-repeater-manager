"""Listening to a Web SDR (#400), in plain node without a page: what its audio decodes to, how it is laid end to end for the
sound card, what is tuned and when it may be heard. The captures of a real one in tests/web_sdr/ are the standard.

tests/web_sdr_page/run.js has a made-up player in place of the browser's sound. That a browser really plays it is
tools/web-sdr-check.sh's.
"""

import base64
import json
import math
import shutil
import struct
import unittest

from test_web_sdr_letting_go import LINE
from test_web_sdr_page import GREETING, call, config, node, of, visit
from web_sdr_viewer import capture

NEEDS_NODE = unittest.skipUnless(shutil.which("node"), "the page's scripts run in node")
AUDIO = 2  # the type byte


def audio(name: str) -> list[bytes]:
    """Every audio message in a capture, without its type byte."""
    messages = [base64.b64decode(message["binary"]) for message in capture(name)["messages"] if "binary" in message]
    return [message[1:] for message in messages if message[0] == AUDIO]


def heard(*messages: bytes, compression: str = "adpcm") -> list[int]:
    """What one connection's messages decode to, in order, as 16-bit samples."""
    found = node(sounds=[{"compression": compression, "messages": list(messages)}])["sounds"][0]
    return [round(sample * 32768) for message in found for sample in message]


def loudest(samples: list[float], rate: int, tones: range = range(100, 2500, 50)) -> int:
    """The strongest of some tones in it."""
    def power(hertz: int) -> float:
        turn = 2 * math.pi * hertz / rate
        return math.hypot(sum(one * math.cos(turn * at) for at, one in enumerate(samples)), sum(one * math.sin(turn * at) for at, one in enumerate(samples)))
    return max(tones, key=power)


@NEEDS_NODE
class DecodingTests(unittest.TestCase):
    def test_every_sample_of_a_real_ones_audio(self) -> None:
        for name, compression in (("audio-fm", "adpcm"), ("audio-fm-none", "none")):
            with self.subTest(name):
                expected = capture(name)["expected"]
                found = heard(*audio(name), compression=compression)
                self.assertEqual(len(found), expected["samples"])
                if "pcm" in expected:
                    self.assertEqual(found, [value for (value,) in struct.iter_unpack("<h", base64.b64decode(expected["pcm"]))])
                self.assertEqual(loudest(found[:2400], expected["rate"]), expected["tone_hz"])

    def test_its_place_is_kept_over_the_gap_of_a_closed_squelch(self) -> None:
        """A real one carries on in the middle of a block."""
        for name in ("audio-stop", "audio-dmr"):
            with self.subTest(name):
                expected = capture(name)["expected"]
                found = heard(*audio(name))
                self.assertEqual(len(found), expected["samples"])
                # By a search no finer than its steps.
                self.assertAlmostEqual(loudest(found[-4000:], expected["rate"]), expected["tone_hz"], delta=50)

    def test_what_isnt_audio_gives_none(self) -> None:
        self.assertEqual(heard(b"", b"\x17" * 500), [], "it never said where it begins")
        for compression in ("new", None, {"toString": 1}, ["adpcm"]):
            self.assertEqual(heard(*audio("audio-fm"), compression=compression), [])
        for compression in ("adpcm", "none"):
            self.assertEqual(heard(b"SYNC\0\0\0\0" + bytes(1_000_000), compression=compression), [], "a minute and a half in one message")
        self.assertEqual(len(heard(b"SYNC\xff\x7f\xff\x7f" + b"\x77" * 50)), 100, "a state that no decoder has")
        self.assertEqual(heard(b"\x01\x00\x02", compression="none"), [1])

    def test_however_the_messages_are_cut(self) -> None:
        whole = b"".join(audio("audio-fm"))
        wanted = heard(whole)
        for size in (1, 7, 500):
            self.assertEqual(heard(*(whole[at:at + size] for at in range(0, len(whole), size))), wanted)


def stretched(rate: int, *pieces: list[float]) -> list[float]:
    """Samples at 12000 a second as the sound card gets them."""
    return node(stretches=[{"rate": rate, "pieces": pieces}])["stretches"][0]


def wave(hertz: float, rate: int, count: int) -> list[float]:
    return [0.5 * math.sin(2 * math.pi * hertz * at / rate) for at in range(count)]


@NEEDS_NODE
class CardTests(unittest.TestCase):
    """From the Web SDR's rate to the sound card's, whose clock is its own."""

    def test_a_tone_stays_that_tone_and_nothing_is_added(self) -> None:
        for rate in (48_000, 44_100, 96_000, 16_000):
            for hertz in (300, 1000, 3000):
                with self.subTest(rate=rate, hertz=hertz):
                    found = stretched(rate, wave(hertz, 12_000, 2400))[rate // 20:-rate // 50]
                    self.assertAlmostEqual(len(found), rate * 0.13, delta=rate * 0.01)
                    # What is left of it without that tone, whatever its phase and strength.
                    turn = 2 * math.pi * hertz / rate
                    whole = found[:round(len(found) * hertz / rate) and round(math.floor(len(found) * hertz / rate) * rate / hertz)]
                    cos, sin = (2 / len(whole) * sum(one * way(turn * at) for at, one in enumerate(whole)) for way in (math.cos, math.sin))
                    rest = [one - cos * math.cos(turn * at) - sin * math.sin(turn * at) for at, one in enumerate(whole)]
                    self.assertAlmostEqual(math.hypot(cos, sin), 0.5, delta=0.01)
                    self.assertLess(max(map(abs, rest)), 0.005)

    def test_messages_leave_no_seam(self) -> None:
        samples = wave(1000, 12_000, 1500)
        whole = stretched(44_100, samples)
        for size in (750, 131, 5):
            pieces = stretched(44_100, *(samples[at:at + size] for at in range(0, len(samples), size)))
            self.assertEqual(len(pieces), len(whole))
            self.assertLess(max(abs(one - other) for one, other in zip(pieces, whole)), 1e-5)

    def test_it_keeps_up_with_a_sound_card_that_runs_fast_or_slow(self) -> None:
        """A thousandth off for ten minutes: twice as much sound too many or too few as it keeps ahead."""
        for off in (0, 1e-3, -1e-3):
            with self.subTest(off=off):
                found = node(buffers=[{"rate": 12_000, "seconds": 600, "off": off}])["buffers"][0]
                self.assertEqual(found["starts"], 1, "never a gap nor a jump")
                self.assertGreater(found["least"], 0.25)
                self.assertLess(found["most"], 0.5)
                self.assertTrue(found["whole"], "each piece begins where the last ended, on a whole frame")
                self.assertLess(found["fastest"], 1.006)
                self.assertGreater(found["slowest"], 0.994)

    def test_after_a_gap_it_starts_a_moment_ahead_again(self) -> None:
        found = node(buffers=[{"rate": 48_000, "seconds": 30, "gaps": [[10, 3]]}])["buffers"][0]
        self.assertEqual(found["starts"], 2)

    def test_a_network_that_stood_still_leaves_no_lasting_delay(self) -> None:
        """All that waited comes at once. What is too old by then is left out."""
        found = node(buffers=[{"rate": 48_000, "seconds": 30, "stalls": [[10, 4]]}])["buffers"][0]
        self.assertLess(found["most"], 1.4)
        self.assertLess(found["last"], 0.7)

    def test_where_messages_keep_coming_late_it_plays_further_ahead(self) -> None:
        """A busy computer or a poor network: half a second now and then, which at first is too long."""
        found = node(buffers=[{"rate": 12_000, "seconds": 120, "stalls": [[at, 0.6] for at in range(5, 115, 5)]}])["buffers"][0]
        self.assertTrue(2 <= found["starts"] <= 4, found["starts"])
        self.assertLess(found["last"], 1.2)
        calm = node(buffers=[{"rate": 12_000, "seconds": 120, "gaps": [[at, 2] for at in range(5, 115, 5)]}])["buffers"][0]
        self.assertLess(calm["last"], 0.5, "a closed squelch is no reason to")


VHF = {"name": "VHF 2 m", "low": 145_700_000, "high": 148_100_000}
PLACES = [{"frequency": frequency, "names": [name]} for frequency, name in ((146_940_000, "Valley"), (147_300_000, "Ridge Hill"), (147_312_500, "Off the raster"))]


@NEEDS_NODE
class AimTests(unittest.TestCase):
    """What a click tunes to, and what the arrows step through."""

    def aim(self, at: float, size: float = 1200, band: dict = VHF, near: int = 8) -> list:
        """The frequency and the name for a click ``at`` so many pixels along a picture of this ``size``."""
        found = call("webSdrAim", band, size, at, PLACES, near)
        return [found["frequency"], (found["place"] or {"names": [None]})["names"][0]]

    def test_a_few_pixels_from_a_mark_it_is_that_mark(self) -> None:
        for at, wanted in ((800, [147_300_000, "Ridge Hill"]), (792, [147_300_000, "Ridge Hill"]), (805, [147_312_500, "Off the raster"]), (791, [147_280_000, None]),
                           (620, [146_940_000, "Valley"]), (629, [146_960_000, None])):
            self.assertEqual(self.aim(at), wanted, at)
        self.assertEqual(self.aim(790, near=16), [147_300_000, "Ridge Hill"], "a finger is less exact")

    def test_anywhere_else_it_is_the_nearest_5_khz(self) -> None:
        for at, wanted in ((410.9, 146_520_000), (411.3, 146_525_000), (411.1, 146_520_000)):
            self.assertEqual(self.aim(at), [wanted, None], at)

    def test_it_never_leaves_the_band(self) -> None:
        odd = {"low": 442_976_000, "high": 445_024_000}
        for at, wanted in ((0, 442_980_000), (-50, 442_980_000), (1200, 445_020_000), (5000, 445_020_000)):
            self.assertEqual(self.aim(at, band=odd), [wanted, None])
        self.assertEqual(self.aim(600, band={"low": 7_001_000, "high": 7_003_000}), [7_002_000, None], "a band with no such step in it")

    def test_the_arrows_go_by_5_khz_and_stop_at_marks_between(self) -> None:
        def steps(frequency: float, way: int, count: int, band: dict = VHF) -> list[int]:
            found = []
            for _ in range(count):
                frequency = call("webSdrNudge", band, frequency, way, PLACES)["frequency"]
                found.append(frequency)
            return found
        self.assertEqual(steps(147_295_000, 1, 5), [147_300_000, 147_305_000, 147_310_000, 147_312_500, 147_315_000])
        self.assertEqual(steps(147_315_000, -1, 3), [147_312_500, 147_310_000, 147_305_000])
        self.assertEqual(steps(148_095_000, 1, 3), [148_100_000] * 3)
        self.assertEqual(steps(145_705_000, -1, 2), [145_700_000] * 2)
        self.assertEqual(steps(150_000_000, 1, 1), [148_100_000], "from outside, after the band has changed")
        self.assertEqual(call("webSdrNudge", VHF, 147_295_000, 1, PLACES)["place"]["names"], ["Ridge Hill"])


RIDGE, VALLEY, SIMPLEX = 147_300_000, 146_940_000, 146_520_000
ON_VHF = config(sdr_id="vhf", profile_id="2m", center_freq=146_900_000, samp_rate=2_400_000)
ON_70CM = config(sdr_id="vhf", profile_id="70cm", center_freq=444_000_000, samp_rate=2_048_000)
ON_UHF = config(sdr_id="uhf", profile_id="70cm", center_freq=448_600_000, samp_rate=2_400_000)
NAMES = ["text", {"type": "profiles", "value": [{"id": "vhf|2m", "name": "VHF 2 m"}, {"id": "vhf|70cm", "name": "VHF 70 cm"}, {"id": "uhf|70cm", "name": "UHF 70 cm"}]}]
OPEN = ["squelch", -150]  # by hand, so that all that comes is meant to be heard. What Auto makes of it is test_web_sdr_squelch.py's
OPENING = [["open"], ["text", GREETING], config(fft_size=64, fft_compression="none", audio_compression="adpcm", max_clients=20), ON_VHF, NAMES, OPEN, LINE]
SOUND = ["binary", base64.b64encode(b"\x02SYNC\0\0\0\0" + b"\x17" * 40).decode()]
SETTLES = ["wait", 300]  # until what was on its way when it tuned has gone by
NO_RADIO = ["text", {"type": "sdr_error", "value": "No SDR Devices available"}]
TURN = ["wait", 2000]  # until a page that has just connected may connect again for a click
FM_ONLY = {"mod": "nfm", "low_cut": -4000, "high_cut": 4000, "secondary_mod": False}
DMR = {"key": "dmr", "name": "DMR", "low": -6250, "high": 6250, "squelched": False}


def sent(log: list[list]) -> list[dict]:
    """What the page sent, without the hello."""
    return [json.loads(entry[2]) for entry in of(log, "sends") if entry[2].startswith("{")]


def states(log: list[list]) -> list[str]:
    return [entry[2] for entry in of(log, "listen")]


def sounds(log: list[list]) -> int:
    return len(of(log, "sound"))


@NEEDS_NODE
class ListenTests(unittest.TestCase):
    """Click, Stop, Listen and the volume, over a page's whole connection."""

    def test_a_click_tunes_opens_the_squelch_and_starts(self) -> None:
        log = visit(*OPENING, SOUND, ["click", RIDGE], SETTLES, SOUND)
        self.assertEqual(sent(log), [
            {"type": "connectionproperties", "params": {"output_rate": 12000, "hd_output_rate": 48000}},
            {"type": "dspcontrol", "params": {"squelch_level": -150, "offset_freq": 400_000, **FM_ONLY}},
            {"type": "dspcontrol", "action": "start"},
        ])
        params = json.loads(of(log, "sends")[2][2])["params"]
        self.assertEqual(next(iter(params)), "squelch_level", "first, since a setting it refuses ends the message for it")
        self.assertEqual([states(log), sounds(log)], [["on"], 1])
        self.assertEqual(len(of(log, "connects")), 1)

    def test_the_offset_is_a_whole_number_whatever_the_center_is(self) -> None:
        log = visit(*OPENING, config(center_freq=146_900_000.5), ["wait", 300], ["click", RIDGE])
        self.assertIn(sent(log)[1]["params"]["offset_freq"], (399_999, 400_000))
        self.assertIsInstance(sent(log)[1]["params"]["offset_freq"], int)

    def test_what_was_still_on_its_way_from_the_last_frequency_is_not_heard(self) -> None:
        log = visit(*OPENING, ["click", RIDGE], SETTLES, SOUND, ["click", VALLEY], SOUND, ["wait", 100], SOUND, SETTLES, SOUND)
        self.assertEqual([entry[0] for entry in of(log, "sound")], [0.3, 0.7])
        self.assertEqual(sent(log)[4]["params"]["offset_freq"], 40_000)

    def test_stop_closes_the_squelch_and_nothing_more_is_heard(self) -> None:
        log = visit(*OPENING, ["click", RIDGE], SETTLES, SOUND, ["hush"], SOUND, ["wait", 400], SOUND, LINE, ["wait", 5000], SOUND, ["hush"])
        self.assertEqual(sent(log)[3:], [{"type": "dspcontrol", "params": {"squelch_level": 100}}])
        self.assertEqual([states(log), sounds(log)], [["on", "off"], 1])
        self.assertEqual(of(log, "silence")[-1][0], 0.3, "at once")
        self.assertEqual(len(of(log, "connects", "hangs up")), 1, "the waterfall goes on, on the same connection")

    def test_listen_picks_the_frequency_up_again(self) -> None:
        log = visit(*OPENING, ["click", RIDGE], SETTLES, ["hush"], ["wait", 10_000], ["listen"], SETTLES, SOUND)
        self.assertEqual(sent(log)[4:], sent(log)[:3], "start among them, which a move to another radio takes")
        self.assertEqual([states(log), sounds(log)], [["on", "off", "on"], 1])

    def test_from_a_mode_without_a_squelch_it_goes_to_fm_to_stop(self) -> None:
        """A digital mode plays on with the squelch closed."""
        log = visit(*OPENING, ["click", RIDGE, DMR], ["hush"], ["click", RIDGE, DMR])
        self.assertEqual(sent(log)[1]["params"], {"squelch_level": -150, "offset_freq": 400_000, "mod": "dmr", "low_cut": -6250, "high_cut": 6250, "secondary_mod": False})
        self.assertEqual(sent(log)[3:5], [{"type": "dspcontrol", "params": {"squelch_level": 100}}, {"type": "dspcontrol", "params": FM_ONLY}])
        self.assertEqual(sent(log)[6]["params"]["mod"], "dmr")

    def test_clicking_what_plays_changes_nothing(self) -> None:
        log = visit(*OPENING, ["click", RIDGE], ["click", RIDGE], ["click", RIDGE])
        self.assertEqual(len(sent(log)), 3)

    def test_its_place_in_the_audio_is_kept_while_nobody_listens(self) -> None:
        whole = base64.b64decode(SOUND[1])
        first, rest = (["binary", base64.b64encode(data).decode()] for data in (whole[:20], b"\x02" + whole[20:]))
        log = visit(*OPENING, first, ["click", RIDGE], SETTLES, rest)
        self.assertEqual(of(log, "sound"), [[0.3, "sound", 2 * (len(whole) - 20)]])

    def test_no_timer_cuts_a_listener_off(self) -> None:
        """Hidden, untouched and through every break, for as long as the net takes; and without a picture, if there is sound."""
        log = visit(*OPENING, ["click", RIDGE], ["visible", False], *[["wait", 10_000], LINE] * 6 * 60 * 9, SOUND, ahead=0)
        self.assertEqual([len(of(log, "connects", "hangs up")), sounds(log)], [1, 1])
        log = visit(*OPENING, ["click", RIDGE], *[["wait", 10_000], SOUND] * 30, ahead=0)
        self.assertEqual([len(of(log, "connects", "hangs up")), sounds(log)], [1, 30])

    def test_zero_is_muted_and_a_click_to_listen_brings_back_the_last_that_could_be_heard(self) -> None:
        log = visit(*OPENING, ["click", RIDGE], SETTLES, ["volume", 0.2], SOUND, ["volume", 0], SOUND, ["volume", 0.1], SOUND)
        self.assertEqual([states(log), sounds(log)], [["on", "muted", "on"], 2])
        self.assertEqual(len(sent(log)), 3, "it only isn't played")
        for act in (["listen"], ["click", VALLEY], ["click", RIDGE]):
            log = visit(*OPENING, ["click", RIDGE], ["volume", 0], act, SETTLES, SOUND)
            self.assertEqual([states(log), sounds(log)], [["on", "muted", "on"], 1], act)

    def test_it_waits_for_the_radio_this_browser_chose(self) -> None:
        moves = [config(profile_id=None, center_freq=None, samp_rate=None), ON_UHF, LINE]
        log = visit(*OPENING[:3], ["click", 448_500_000], *OPENING[3:], SETTLES, *moves, OPEN, SETTLES, SOUND, radio="uhf")
        self.assertEqual(states(log), ["waiting", "on"])
        self.assertEqual([message["type"] for message in sent(log)], ["setsdr", "connectionproperties", "dspcontrol", "dspcontrol", "dspcontrol"])
        self.assertEqual(sounds(log), 1)

    def test_a_radio_that_never_comes_keeps_nobody_waiting(self) -> None:
        log = visit(*OPENING, ["pick", "uhf"], ["click", RIDGE], *[["wait", 1000], LINE] * 6, SOUND)
        self.assertEqual([of(log, "listen")[0], of(log, "listen")[-1]], [[0, "listen", "waiting", ""], [5, "listen", "on", ""]])
        self.assertEqual(sounds(log), 1)


@NEEDS_NODE
class BandChangeTests(unittest.TestCase):
    """Somebody changes the band while someone listens."""

    PLAYS = [*OPENING, ["click", RIDGE], SETTLES, SOUND]

    def test_still_in_range_it_is_silent_until_it_has_tuned_again(self) -> None:
        first, second = config(samp_rate=2_048_000, profile_id="2m-high", start_offset_freq=297_140_000), config(center_freq=147_000_000)
        log = visit(*self.PLAYS, first, SOUND, second, OPEN, SOUND, SETTLES, SOUND)
        self.assertEqual([message.get("params", {}).get("offset_freq") for message in sent(log)[3:6]], [None, 300_000, None])
        self.assertEqual([entry[0] for entry in of(log, "sound")], [0.3, 0.6])
        self.assertEqual(set(states(log)), {"on"})
        self.assertEqual(len(of(log, "silence")) >= 2, True)

    def test_out_of_range_it_stops_and_says_why_until_someone_clicks(self) -> None:
        log = visit(*self.PLAYS, ON_70CM, SOUND, LINE, ["wait", 10_000], SOUND)
        self.assertEqual(of(log, "listen")[-1][2:], ["off", "Audio stopped: the radio moved to VHF 70 cm."])
        self.assertEqual(sent(log)[-1], {"type": "dspcontrol", "params": {"squelch_level": 100}})
        self.assertEqual(sounds(log), 1)
        log = visit(*self.PLAYS, ON_70CM, ON_VHF, LINE, SETTLES, SOUND)
        self.assertEqual([of(log, "listen")[-1][2:], sounds(log)], [["off", ""], 1], "back in range it still takes a click")
        log = visit(*self.PLAYS, ON_70CM, OPEN, ["click", 444_350_000], SETTLES, SOUND)
        self.assertEqual([of(log, "listen")[-1][2:], sounds(log)], [["on", ""], 2])

    def test_another_click_while_the_band_changes_leaves_no_squelch_open(self) -> None:
        log = visit(*self.PLAYS, config(samp_rate=2_048_000, profile_id="70cm"), ["click", VALLEY], config(center_freq=444_000_000))
        self.assertEqual([of(log, "listen")[-1][2], sent(log)[-1]], ["off", {"type": "dspcontrol", "params": {"squelch_level": 100}}])

    def test_a_band_without_a_name_is_told_by_its_range(self) -> None:
        log = visit(*self.PLAYS, config(profile_id="new", center_freq=52_000_000))
        self.assertEqual(of(log, "listen")[-1][3], "Audio stopped: the radio moved to 50.8–53.2 MHz.")

    def test_a_name_that_comes_later_changes_nothing(self) -> None:
        log = visit(*OPENING[:4], ["click", RIDGE], NAMES, LINE)
        self.assertEqual(len(sent(log)), 3)

    def test_after_no_radio_a_click_plays_however_the_band_comes_back(self) -> None:
        """A real one takes the settings away first, and then they come again. Another may say that there is no radio and leave
        them, and then send the same ones, or only go on with its picture."""
        gone = config(profile_id=None, center_freq=None, samp_rate=None)
        for what, steps in (("taken away", [gone, NO_RADIO, ON_VHF, LINE]), ("the same again", [NO_RADIO, ON_VHF, LINE]), ("only a picture", [NO_RADIO, LINE]),
                            ("its list first", [NO_RADIO, NAMES, ON_VHF, LINE])):
            with self.subTest(what):
                log = visit(*self.PLAYS, *steps[:-1], ["wait", 300], steps[-1], ["click", RIDGE], SETTLES, SOUND)
                self.assertEqual(of(log, "says")[-1][2], "watching")
                self.assertEqual([of(log, "listen")[-1][2], sounds(log)], ["on", 2])
                self.assertEqual(sent(log)[-3]["params"]["output_rate"], 12000, "it was tuned")

    def test_on_another_radio_it_stops_also_where_that_has_the_frequency(self) -> None:
        moves = [config(profile_id=None, center_freq=None, samp_rate=None), config(sdr_id="hf", profile_id="2m", center_freq=146_900_000, samp_rate=2_400_000), LINE]
        picks = [["pick", "hf"], ["hush"], *moves]  # as the page does it
        for act in (picks, moves, [NO_RADIO]):
            with self.subTest(len(act)):
                log = visit(*self.PLAYS, *act, SETTLES, SOUND)
                self.assertEqual([of(log, "listen")[-1][2:], sounds(log)], [["off", ""], 1])


@NEEDS_NODE
class BrowserTests(unittest.TestCase):
    """The browser lets the sound play, or doesn't."""

    PLAYS = [*OPENING, ["click", RIDGE], SETTLES, SOUND]
    STOPPED = "Your browser stopped the sound"

    def test_stopped_by_the_browser_it_says_so_and_counts_as_watching(self) -> None:
        log = visit(*self.PLAYS, ["browser", "stops"], SOUND)
        self.assertEqual([of(log, "listen")[-1][2:], sounds(log)], [["blocked", self.STOPPED], 1])

    def test_never_let_it_says_so_after_a_second(self) -> None:
        log = visit(*OPENING, ["browser", "refuses"], ["click", RIDGE], ["wait", 2000])
        self.assertEqual([entry[2:] for entry in of(log, "listen")], [["on", ""], ["blocked", self.STOPPED]])

    def test_back_within_a_minute_it_resumes_where_the_browser_lets_it(self) -> None:
        for back in (["back"], ["browser", "plays"]):
            log = visit(*self.PLAYS, ["browser", "stops"], *[["wait", 10_000], LINE] * 5, back, SETTLES, SOUND)
            self.assertEqual([of(log, "listen")[-1][2:], sounds(log)], [["on", ""], 2], back)
        log = visit(*self.PLAYS, ["browser", "stops"], ["browser", "refuses"], ["back"], ["wait", 5000], SOUND)
        self.assertEqual([of(log, "listen")[-1][2:], sounds(log)], [["blocked", self.STOPPED], 1])

    def test_after_a_minute_it_takes_a_click(self) -> None:
        late = [["browser", "stops"], *[["wait", 10_000], LINE] * 6]
        log = visit(*self.PLAYS, *late, ["back"], ["browser", "plays"], SETTLES, SOUND)
        self.assertEqual([of(log, "listen")[-1][2:], sounds(log)], [["off", self.STOPPED], 1])
        self.assertEqual(sent(log)[-1], {"type": "dspcontrol", "params": {"squelch_level": 100}})
        log = visit(*self.PLAYS, ["browser", "stops"], ["sleep", 61_000], ["browser", "plays"], SETTLES, SOUND)
        self.assertEqual(sounds(log), 1, "nor after a minute that the computer slept through")
        log = visit(*self.PLAYS, *late, ["listen"], SETTLES, SOUND)
        self.assertEqual([of(log, "listen")[-1][2:], sounds(log)], [["on", ""], 2])

    def test_a_computers_clock_that_is_set_changes_nothing(self) -> None:
        for off in (-3_600_000, 3_600_000):
            log = visit(*OPENING, ["click", RIDGE], ["set clock", off], SETTLES, SOUND)
            self.assertEqual(sounds(log), 1, off)
            log = visit(*OPENING, ["browser", "refuses"], ["click", RIDGE], ["set clock", off], ["wait", 2000])
            self.assertEqual(states(log)[-1], "blocked", off)

    def test_disconnected_meanwhile_it_takes_a_click(self) -> None:
        log = visit(*self.PLAYS, ["browser", "stops"], ["lost"], ["try"], TURN, *OPENING, ["back"], ["browser", "plays"], SETTLES, SOUND)
        self.assertEqual([of(log, "listen")[-1][2:], sounds(log)], [["off", self.STOPPED], 1])


@NEEDS_NODE
class PlayerTests(unittest.TestCase):
    """The browser's sound itself: half a second after Stop it is let go of, and a browser takes a moment for that."""

    def test_listen_just_as_it_is_let_go_of_isnt_the_browser_stopping_it(self) -> None:
        cases = [(late, after) for late in (5, 20, 200) for after in range(450, 750, 10)]
        runs = node(players=[{"late": late, "steps": [["click"], ["wait", 300], ["hush"], ["wait", after], ["listen"], ["wait", 2000], ["hush"], ["wait", 2000]]}
                             for late, after in cases])["players"]
        for case, found in zip(cases, runs, strict=True):
            self.assertEqual([found[-3], found[-1]], [["on", "", "running"], ["off", "", "suspended"]], case)

    def test_the_browser_stopping_it_is_still_told(self) -> None:
        found = node(players=[{"steps": [["click"], ["wait", 300], ["browser", "suspended"], ["browser", "running"]]}])["players"][0]
        self.assertEqual([state for state, *_ in found], ["on", "on", "blocked", "on"])


@NEEDS_NODE
class OnlyAfterAClickTests(unittest.TestCase):
    """Nothing is heard unless someone clicked for it, on that connection and not since stopped: as a rule over every state a
    page can be in and everything that can happen to it, two things in a row."""

    HOUR = 3_600_000
    REFUSED = [["text", {"type": "backoff", "reason": "Too many clients"}], ["lost"]]
    AWAY = config(profile_id=None, center_freq=None, samp_rate=None)
    # How each state comes about. The visit starts at a full hour, so the break is 5 minutes away.
    STATES = {
        "off": [*OPENING, ["stop"]],
        "connecting": [],
        "watching": OPENING,
        "break": [*OPENING, ["wait", 280_000], ["lost"], ["try"], *OPENING, *[["wait", 10_000], LINE] * 2, ["wait", 1000]],
        "paused": [*OPENING, ["sleep", 4 * HOUR], ["wait", 5000]],
        "busy": [*OPENING, ["text", {"type": "clients", "value": 17}], *[["wait", 10_000], LINE] * 12],
        "full": [["open"], ["text", GREETING], *REFUSED],
        "banned": [["open"], ["text", GREETING], ["text", {"type": "backoff", "reason": "Client address banned"}], ["lost"]],
        "radioless": [*OPENING, NO_RADIO],
        "silent": [*OPENING, ["wait", 20_001], *OPENING[:3], ["wait", 15_000]],
        "unreachable": [["lost"]],
    }
    EVENTS = {
        "a minute": [["wait", 60_000]],
        "an hour": [["wait", HOUR]],
        "asleep": [["sleep", 5 * HOUR], ["wait", 5000]],
        "lost": [["lost"]],
        "refused": REFUSED,
        "hidden a while": [["visible", False], ["wait", 120_000], ["visible", True], ["back"], ["wait", 3000]],
        "looked at": [["visible", False], ["visible", True], ["back"], ["touch"]],
        "try now": [["try"], TURN],
        "dock hidden and shown": [["stop"], ["start"], TURN],
        "another band": [ON_70CM, ON_VHF],
        "another radio": [["pick", "uhf"], ["hush"], AWAY, ON_UHF, ["pick", "vhf"], ["hush"], AWAY, ON_VHF],
        "moved off the radio": [AWAY, ON_UHF, AWAY, ON_VHF],
        "without a radio": [NO_RADIO, AWAY, ON_VHF],
        "the volume": [["volume", 0], ["volume", 0.9]],
        "the browser's sound": [["browser", "stops"], ["browser", "plays"]],
        "stop": [["hush"]],
    }
    # After these whoever listened no longer does. The others leave a listener alone, or are longer than a connection lasts here.
    ENDS = ["lost", "refused", "dock hidden and shown", "another band", "another radio", "moved off the radio", "without a radio", "stop"]
    LISTENS = [["click", RIDGE], TURN, *OPENING, SETTLES, SOUND]
    REST = [SOUND, *OPENING, SETTLES, SOUND, ["wait", 100_000], *OPENING, SETTLES, SOUND]

    def run_all(self, visits: dict[tuple, list]) -> dict[tuple, list[list]]:
        """Each visit's log. The dashboard's clock is the visit's own."""
        answers = node(visits=[{"steps": [["start"], *steps], "ahead": 0} for steps in visits.values()])["visits"]
        return dict(zip(visits, answers, strict=True))

    def test_each_state_is_what_it_is_called(self) -> None:
        for (state,), log in self.run_all({(state,): steps for state, steps in self.STATES.items()}).items():
            self.assertEqual(of(log, "says")[-1][2], state)

    def test_without_a_click_nothing_is_ever_heard(self) -> None:
        visits = {(state, first, second): [*steps, *self.EVENTS[first], *self.EVENTS[second], *self.REST]
                  for state, steps in self.STATES.items() for first in self.EVENTS for second in self.EVENTS}
        for what, log in self.run_all(visits).items():
            self.assertEqual(of(log, "sound", "opens"), [], what)

    def test_a_click_brings_sound_from_every_state(self) -> None:
        for (state,), log in self.run_all({(state,): [*steps, *self.LISTENS] for state, steps in self.STATES.items() if state != "off"}).items():
            self.assertEqual(sounds(log), 1, state)

    def test_once_it_is_over_only_another_click_brings_it_back(self) -> None:
        visits = {(state, end, then): [*steps, *self.LISTENS, *self.EVENTS[end], *self.EVENTS[then], *self.REST]
                  for state, steps in self.STATES.items() if state != "off" for end in self.ENDS for then in self.EVENTS}
        for what, log in self.run_all(visits).items():
            self.assertEqual(sounds(log), 1, what)

    def test_who_mutes_or_is_kept_from_hearing_is_let_go_like_who_watches_and_hears_no_more(self) -> None:
        for quiet in (["volume", 0], ["browser", "stops"]):
            for away in (["an hour"], ["hidden a while"], ["asleep"]):
                steps = [*OPENING, *self.LISTENS[:1], SETTLES, SOUND, quiet, *self.EVENTS[away[0]], *OPENING, ["volume", 0.5], ["browser", "plays"], ["back"], *self.REST]
                log = visit(*steps, ahead=0)
                self.assertEqual(sounds(log), 1, (quiet, away))
