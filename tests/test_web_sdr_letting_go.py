"""When a page that is only watching lets go of the Web SDR (#399), in plain node on a made-up clock: a tab nobody sees,
a page nobody touches, the break all of them take together each hour, and a Web SDR that is busy.

tests/web_sdr_page/ has the pages: one at a time as in test_web_sdr_page.py, and many at once on one Web SDR (crowd.js).
"""

import base64
import shutil
import unittest
from collections import Counter
from email.utils import formatdate

from test_web_sdr_page import BANNED, FULL, GREETING, NO_RADIO, call, config, node, of, visit

MINUTE, HOUR = 60_000, 3_600_000  # ms
WORDS = {
    "busy": "The Web SDR is busy. Click a repeater to listen.",
    "break": "A short break each hour lets the Web SDR return to its usual band.",
    "paused": "Paused, since nobody has used this page for 4 hours.",
}
GREETED = [["open"], ["text", GREETING]]
BAND = {"sdr_id": "vhf", "profile_id": "2m", "center_freq": 146_900_000, "samp_rate": 2_400_000, "fft_size": 64, "fft_compression": "none"}
LINE = ["binary", base64.b64encode(b"\x01" + bytes(64 * 4)).decode()]  # a short one, since there are hours of them
NEEDS_NODE = unittest.skipUnless(shutil.which("node"), "the page's scripts run in node")


def clients(taken: object) -> list:
    return ["text", {"type": "clients", "value": taken}]


OPENING = [*GREETED, config(**BAND, max_clients=20), clients(1), LINE]


def watch(ms: int) -> list[list]:
    """A picture that keeps coming for so long."""
    return [["wait", ms % 10_000], LINE, *[["wait", 10_000], LINE] * (ms // 10_000)]


def says(log: list[list]) -> list[list]:
    return [[entry[0], entry[2]] for entry in of(log, "says")]


def connects(log: list[list]) -> list[float]:
    return [entry[0] for entry in of(log, "connects")]


@NEEDS_NODE
class HiddenTests(unittest.TestCase):
    def test_a_hidden_tab_lets_go_after_a_minute_and_is_back_when_shown(self) -> None:
        log = visit(*OPENING, ["visible", False], *watch(50_000), ["wait", 9_999])
        self.assertEqual(len(of(log, "hangs up")), 0)
        log = visit(*OPENING, ["visible", False], *watch(50_000), ["wait", 10_000], ["wait", 5 * HOUR], ["visible", True], ["wait", 2000], *OPENING)
        self.assertEqual(of(log, "hangs up"), [[60, "hangs up"]])
        self.assertEqual(connects(log), [0, 60 + 5 * 3600 + 2])
        self.assertEqual(says(log), [[0, "connecting"], [0, "watching"], [60, "connecting"], [60 + 5 * 3600 + 2, "watching"]])

    def test_shown_again_within_the_minute_it_stays(self) -> None:
        log = visit(*OPENING, *[["visible", False], *watch(50_000), ["visible", True], *watch(20_000)] * 4)
        self.assertEqual(len(of(log, "connects", "hangs up")), 1)

    def test_one_that_opens_hidden_has_its_minute_too(self) -> None:
        log = visit(*OPENING, *watch(60_000), visible=False)
        self.assertEqual(of(log, "connects", "hangs up"), [[0, "connects"], [60, "hangs up"]])

    def test_without_a_radio_it_lets_go_as_well(self) -> None:
        log = visit(*OPENING, *NO_RADIO[1:-1], ["visible", False], ["wait", 60_000])
        self.assertEqual(log[-2][1], "hangs up")

    def test_a_listener_is_spared_and_has_a_minute_once_it_stops(self) -> None:
        log = visit(*OPENING, ["listens", True], ["visible", False], *watch(600_000), ["listens", False], *watch(50_000))
        self.assertEqual(len(of(log, "hangs up")), 0)
        log = visit(*OPENING, ["listens", True], ["visible", False], *watch(600_000), ["listens", False], *watch(60_000))
        self.assertEqual(len(of(log, "hangs up")), 1)


@NEEDS_NODE
class PauseTests(unittest.TestCase):
    def test_after_four_hours_untouched_it_pauses_until_someone_resumes(self) -> None:
        log = visit(*OPENING, *watch(4 * HOUR - 10_000), ["wait", 9_999])
        self.assertEqual(len(of(log, "hangs up")), 0)
        log = visit(*OPENING, *watch(4 * HOUR), ["wait", 40 * HOUR], ["visible", False], ["visible", True], ["touch"], ["wait", HOUR], ["try"], *OPENING)
        self.assertEqual(of(log, "says")[2], [4 * 3600, "says", "paused", WORDS["paused"]])
        self.assertEqual(connects(log), [0, 45 * 3600])
        self.assertEqual(says(log)[3:], [[45 * 3600, "connecting"], [45 * 3600, "watching"]])

    def test_any_use_of_the_page_starts_the_four_hours_over(self) -> None:
        log = visit(*OPENING, *[*watch(3 * HOUR), ["touch"]] * 3, *watch(HOUR))
        self.assertEqual(len(of(log, "hangs up")), 0)
        log = visit(*OPENING, *watch(3 * HOUR), ["visible", False], ["visible", True], *watch(3 * HOUR))
        self.assertEqual(len(of(log, "hangs up")), 0, "someone went to this tab")

    def test_a_page_that_keeps_trying_pauses_too(self) -> None:
        log = visit(*FULL, *[["wait", MINUTE], *FULL] * 300)
        self.assertEqual(says(log)[-1], [4 * 3600, "paused"])
        self.assertLess(connects(log)[-1], 4 * 3600)

    def test_a_banned_address_stays_told_so(self) -> None:
        self.assertEqual(says(visit(*BANNED, ["wait", 9 * HOUR]))[-1][1], "banned")

    def test_a_listener_is_spared(self) -> None:
        log = visit(*OPENING, ["listens", True], *watch(9 * HOUR), ["listens", False], *watch(3 * HOUR))
        self.assertEqual(len(of(log, "hangs up")), 0)


@NEEDS_NODE
class BreakTests(unittest.TestCase):
    """5 minutes past each hour. A visit starts at a full hour by its own clock, so ``ahead`` says how late it is."""

    def test_it_counts_down_twenty_seconds_and_then_comes_back_when_its_turn_is(self) -> None:
        for random, away in ((0, 20), (0.5, 50), (1, 80)):
            with self.subTest(random=random):
                log = visit(*OPENING, *watch(5 * MINUTE), ["wait", away * 1000], *OPENING, ahead=0, random=random)
                self.assertEqual(of(log, "hangs up", "connects"), [[0, "connects"], [300, "hangs up"], [300 + away, "connects"]])
                self.assertEqual(of(log, "says")[2], [300, "says", "break", WORDS["break"]])
                self.assertEqual(of(log, "left"), [[300 + gone, "left", away - gone] for gone in range(away)])
                self.assertEqual(says(log)[3:], [[300 + away, "connecting"], [300 + away, "watching"]])

    def test_each_hour(self) -> None:
        log = visit(*OPENING, *[*watch(5 * MINUTE), ["wait", 20_000], *OPENING, *watch(55 * MINUTE - 20_000)] * 3, ahead=0, random=0)
        self.assertEqual([entry[0] for entry in of(log, "hangs up")], [300, 3900, 7500])

    def test_the_dashboards_clock_counts_and_not_the_browsers(self) -> None:
        for ahead, first in ((4 * MINUTE, 60), (-10 * MINUTE, 900), (7 * HOUR + 4 * MINUTE, 60), (-100 * HOUR, 300)):
            with self.subTest(ahead=ahead):
                log = visit(*OPENING, *watch(first * 1000), ahead=ahead)
                self.assertEqual([entry[0] for entry in of(log, "hangs up")], [first])
        log = visit(*OPENING, *watch(30_000), ["ahead", 4 * MINUTE], *watch(30_000), ahead=0)
        self.assertEqual([entry[0] for entry in of(log, "hangs up")], [60], "what it learns later counts as well")

    def test_a_page_opened_in_the_break_waits_for_its_end(self) -> None:
        log = visit(["wait", 9_999], ["wait", 1], *OPENING, ahead=5 * MINUTE + 10_000, random=0)
        self.assertEqual(connects(log), [10])
        self.assertEqual([state for _, state in says(log)], ["connecting", "break", "connecting", "watching"])
        for ahead in (5 * MINUTE - 1, 5 * MINUTE + 20_000):
            self.assertEqual(connects(visit(ahead=ahead)), [0])

    def test_a_try_that_falls_due_in_the_break_waits_too(self) -> None:
        """Its words stay, since they are still why there is no picture."""
        log = visit(["lost"], ["wait", 59_999], ["wait", 20_001 + 30_000], ahead=4 * MINUTE + 10_000)
        self.assertEqual(connects(log), [0, 100])  # due at 60, ten seconds in; the break is over at 70, and its turn 30 later
        self.assertEqual([state for _, state in says(log)], ["connecting", "unreachable"])

    def test_a_click_in_the_break_waits_too_unless_someone_wants_to_listen(self) -> None:
        for steps, state in ((FULL, "full"), (BANNED, "banned")):
            with self.subTest(state):
                start = [*steps, ["wait", 55_000], ["try"]]
                log = visit(*start, ["wait", 45_000], ahead=4 * MINUTE + 10_000)
                self.assertEqual(connects(log), [0, 100])
                self.assertEqual([state for _, state in says(log)][1:], [state, "connecting", "break", "connecting"])
                log = visit(*start[:-1], ["listens", True], ["try"], ahead=4 * MINUTE + 10_000)
                self.assertEqual(connects(log), [0, 55])
        log = visit(*OPENING, *watch(MINUTE), ["wait", 5000], ["listens", True], ["try"], ahead=4 * MINUTE)
        self.assertEqual(connects(log), [0, 65], "out of the break itself")

    def test_a_listener_is_spared(self) -> None:
        log = visit(*OPENING, ["listens", True], *watch(3 * HOUR), ahead=0)
        self.assertEqual(len(of(log, "hangs up")), 0)
        # One that stops in the middle of it goes at once: the others are waiting.
        log = visit(*OPENING, ["listens", True], *watch(5 * MINUTE + 5000), ["listens", False], ["wait", 5000], ahead=0)
        self.assertEqual(len(of(log, "hangs up")), 1)

    def test_a_tab_hidden_in_the_break_comes_back_when_it_shows(self) -> None:
        log = visit(*OPENING, *watch(MINUTE - 10_000), ["visible", False], *watch(10_000), ["wait", HOUR // 2], ["visible", True], ["wait", 2000], ahead=4 * MINUTE)
        self.assertEqual(connects(log), [0, 60 + 1800 + 2])
        self.assertEqual([state for _, state in says(log)], ["connecting", "watching", "break", "connecting"])

    def test_a_computer_that_wakes(self) -> None:
        asleep = [*OPENING, *watch(MINUTE)]
        # In the middle of it: gone within 5 seconds.
        log = visit(*asleep, ["sleep", 4 * MINUTE + 3000], ["wait", 5000], ahead=0)
        self.assertEqual(says(log)[-1][1], "break")
        self.assertLessEqual(of(log, "hangs up")[0][0], 308)
        # After it: none until the next.
        log = visit(*asleep, ["sleep", 10 * MINUTE], *watch(53 * MINUTE), ahead=0)
        self.assertNotIn("break", [state for _, state in says(log)])
        # While it was away: back when its turn is, or at once when that has passed.
        log = visit(*OPENING, *watch(5 * MINUTE), ["sleep", HOUR - 10 * MINUTE], ["wait", 5000], ahead=0)
        self.assertEqual(len(connects(log)), 2)

    def test_a_clock_set_back_an_hour_keeps_it_away_no_longer(self) -> None:
        log = visit(*OPENING, *watch(5 * MINUTE), ["sleep", -HOUR], ["ahead", HOUR], ["wait", 60_000], ahead=0)
        self.assertEqual(len(connects(log)), 2)

    def test_what_a_reply_says_of_the_dashboards_clock(self) -> None:
        """``Date`` has whole seconds and a reply takes a moment, so what is known stays as long as it can be true."""
        at = 1_800_000_000_000
        date = formatdate(at / 1000, usegmt=True)
        for what, known, asked, came, wanted in (
            ("exact", 0, at + 300, at + 400, 0), ("the browser is an hour behind", 0, at - HOUR, at - HOUR, HOUR + 500), ("and ahead", 0, at + HOUR, at + HOUR, 500 - HOUR),
            ("a slow reply changes little", 2000, at - 9000, at + 100, 2000), ("nor one from before the computer slept", 2000, at - 1000, at + HOUR, 2000),
        ):
            with self.subTest(what):
                self.assertEqual(call("webSdrAhead", known, date, asked, came), wanted)
        for nothing in (None, "", "yesterday"):
            self.assertEqual(call("webSdrAhead", 2000, nothing, at, at), 2000)


def busy(taken: object, places: object = 20) -> list[list]:
    """An opening on a Web SDR with so many taken, this page included."""
    return [*GREETED, config(**BAND, max_clients=places), clients(taken), LINE]


@NEEDS_NODE
class BusyTests(unittest.TestCase):
    def test_with_fewer_than_a_quarter_free_it_leaves_at_a_random_moment(self) -> None:
        for random in (0, 0.5, 1):
            log = visit(*busy(16), *watch(100_000), random=random)
            (left, state), = says(log)[2:]
            with self.subTest(random=random):
                self.assertEqual(state, "busy")
                self.assertEqual(of(log, "says")[-1][3], WORDS["busy"])
                self.assertEqual(left, 10 + random * 80)

    def test_a_quarter_is_at_least_one(self) -> None:
        for places, stays in ((20, 15), (10, 7), (4, 3), (3, 2), (2, 1), (1, 0), (5, 3), (100, 75)):
            for taken in (stays, stays + 1, places + 3):
                with self.subTest(places=places, taken=taken):
                    left = "busy" in [state for _, state in says(visit(*busy(taken or 1, places), *watch(6 * MINUTE)))]
                    self.assertEqual(left, (taken or 1) > stays)

    def test_it_stays_when_someone_else_left_first(self) -> None:
        log = visit(*busy(16), *[["wait", 9000], clients(15), LINE, ["wait", 5000], clients(16), LINE] * 50, random=0)
        self.assertEqual(len(of(log, "hangs up")), 0)

    def test_it_looks_again_about_every_five_minutes_and_stays_only_with_room(self) -> None:
        left = [*busy(16), *watch(10_000)]
        for random, gap in ((0, 200), (1, 400)):
            log = visit(*left, *watch(80_000 if random else 0), ["wait", gap * 1000], *busy(16), ["wait", gap * 1000], *busy(15), *watch(10 * MINUTE), random=random)
            start = 10 + 80 * random
            self.assertEqual(connects(log), [0, start + gap, start + 2 * gap])
            self.assertEqual(says(log)[2:], [[start, "busy"], [start + 2 * gap, "watching"]], "the words stay while it looks")
            self.assertEqual([entry[0] for entry in of(log, "hangs up")], [start, start + gap], "gone again at once")

    def test_the_count_may_come_before_the_number_of_places(self) -> None:
        look = [*GREETED, config(**BAND), clients(16), config(max_clients=20), LINE]
        log = visit(*busy(16), *watch(50_000), ["wait", 300_000], *look)
        self.assertEqual([state for _, state in says(log)], ["connecting", "watching", "busy"])
        self.assertEqual(len(of(log, "hangs up")), 2)

    def test_a_click_without_room_changes_nothing_but_one_to_listen_gets_in(self) -> None:
        left = [*busy(16), *watch(50_000)]
        log = visit(*left, ["try"], *busy(16))
        self.assertEqual([state for _, state in says(log)][2:], ["busy", "connecting", "busy"])
        log = visit(*left, ["listens", True], ["try"], *busy(20), *watch(HOUR))
        self.assertEqual([state for _, state in says(log)][2:], ["busy", "connecting", "watching"])

    def test_turned_away_as_full_it_takes_no_place_that_is_kept_free(self) -> None:
        log = visit(*FULL, ["wait", MINUTE], *busy(20))
        self.assertEqual(says(log)[1:], [[0, "full"], [60, "busy"]])

    def test_a_listener_is_spared_and_counts_again_once_it_stops(self) -> None:
        log = visit(*busy(20), ["listens", True], *watch(HOUR))
        self.assertEqual(len(of(log, "hangs up")), 0)
        log = visit(*busy(20), ["listens", True], *watch(HOUR), ["listens", False], *watch(2 * MINUTE))
        self.assertEqual(says(log)[-1][1], "busy")
        self.assertGreaterEqual(says(log)[-1][0], 3610, "at a moment of its own, not at once")

    def test_it_looks_only_in_a_tab_that_shows_and_not_while_the_others_come_back(self) -> None:
        left = [*busy(16), *watch(50_000)]
        log = visit(*left, ["visible", False], ["wait", HOUR], ["visible", True], ["wait", 2000])
        self.assertEqual(connects(log), [0, 50 + 3600 + 2])
        log = visit(*left, ["wait", 300_000], ["wait", HOUR], ahead=-20_000)  # due at 350, and the break is from 320 to 340
        self.assertEqual(connects(log)[1], 650, "but another five minutes later")

    def test_what_makes_no_sense_is_no_reason_to_leave(self) -> None:
        for taken, places in ((16, None), (16, 0), (16, -4), (16, 1e300), (16, "20"), (16, 19.5), (None, 20), (-3, 20), (0, 20), ("16", 20), ([16], 20), (1e300, 20), (16.5, 20),
                              ({"toString": 1}, {"valueOf": 1}), (True, True)):
            with self.subTest(taken=taken, places=places):
                log = visit(*GREETED, config(**BAND, max_clients=places), clients(taken), LINE, *watch(10 * MINUTE))
                self.assertEqual(says(log)[-1][1], "watching")
        # A page that left finds out nothing, so nothing keeps it away.
        log = visit(*busy(16), *watch(50_000), ["wait", 300_000], *GREETED, config(**BAND, max_clients=None), LINE, *watch(MINUTE))
        self.assertEqual(says(log)[-1][1], "watching")

    def test_counts_without_end_dont_wake_it(self) -> None:
        log = visit(*busy(16), *[clients(15 + turn % 2) for turn in range(20_000)])
        self.assertEqual(len(of(log, "connects", "hangs up")), 1)


@NEEDS_NODE
class CrowdTests(unittest.TestCase):
    """Many pages on one Web SDR, each of them late in its own way. 20 places are OpenWebRX's own number."""

    KEPT = {2: 1, 4: 1, 10: 3, 20: 5}  # the quarter, at least 1
    SEEDS = (1, 2, 3)

    def crowds(self, **given) -> list[dict]:
        return node(crowds=[{**given, "seed": seed} for seed in self.SEEDS])["crowds"]

    def taken(self, crowd: dict, start: float, end: float) -> list[tuple[float, float, int]]:
        """How many places were taken between two moments: [from, to, how many]."""
        counts = [*crowd["taken"], [end, 0]]
        return [(max(at, start), min(until, end), count) for (at, count), (until, _) in zip(counts, counts[1:]) if at < end and until > start]

    def mostly(self, crowd: dict, start: float, end: float) -> int:
        """The number that was taken for longest. A page that looks for room adds one for a moment."""
        longest = Counter()
        for begin, until, count in self.taken(crowd, start, end):
            longest[count] += until - begin
        return longest.most_common(1)[0][0]

    def moves(self, crowd: dict, start: float, end: float) -> int:
        """How many pages began to watch or stopped, between two moments."""
        return sum(start < at <= end and "watching" in (state, before) for page in crowd["said"] for (_, before), (at, state) in zip(page, page[1:]))

    def test_it_comes_to_rest_with_the_quarter_free(self) -> None:
        for places, kept in self.KEPT.items():
            for pages, guests in ((places, 0), (places + 15, places // 5), (60, 0), (2, 0)):
                for seed, crowd in zip(self.SEEDS, self.crowds(places=places, pages=pages, visitors=[[0, guests]], seconds=2 * 3600), strict=True):
                    with self.subTest(places=places, pages=pages, guests=guests, seed=seed):
                        self.assertEqual(self.mostly(crowd, 900, 7200), guests + min(pages, places - kept - guests))
                        self.assertEqual(self.moves(crowd, 900, 7200), 0, "nobody comes or goes in all that time")

    def test_the_web_sdrs_own_visitors_get_in_and_the_quarter_is_free_again(self) -> None:
        for places, kept in self.KEPT.items():
            # As many as there are places kept for them come together, later as many more, and at last all of them leave.
            visitors = [[0, 0], [1800, kept], [3600, min(2 * kept, places - kept)], [5400, 0]]
            for seed, crowd in zip(self.SEEDS, self.crowds(places=places, pages=places + 5, visitors=visitors, seconds=2 * 3600), strict=True):
                with self.subTest(places=places, seed=seed):
                    self.assertEqual(crowd["refused"], [])
                    for start, end, guests in ((2200, 3600, kept), (4000, 5400, visitors[2][1]), (6300, 7200, 0)):
                        self.assertEqual(self.mostly(crowd, start, end), places - kept)
                        self.assertEqual(self.moves(crowd, start, end), 0, f"at rest with {guests} visitors")

    def test_in_the_break_everyone_is_gone_long_enough_for_a_radio_to_go_back(self) -> None:
        """Clocks that are 1.5 seconds off either way, and more pages than places."""
        for crowd in self.crowds(places=20, pages=30, seconds=3 * 3600 - 60, ahead=0, off=1500):
            for at in (300, 3900, 7500):
                empty = [until - begin for begin, until, count in self.taken(crowd, at - 10, at + 120) if count == 0]
                self.assertGreater(max(empty), 16, "a real radio needs 10 and a moment, and was back after 20")
                there = {index for index, page in enumerate(crowd["said"]) if [state for moment, state in page if moment < at - 2][-1] == "watching"}
                back = {index: moment for index, page in enumerate(crowd["said"]) for moment, state in page if state == "watching" and at < moment <= at + 90}
                self.assertEqual(there - set(back), set(), "everyone has their place again")
                self.assertGreater(max(back.values()) - min(back.values()), 30)
            self.assertEqual(self.moves(crowd, 4200, 7490), 0, "and it is at rest until the next")


if __name__ == "__main__":
    unittest.main()
