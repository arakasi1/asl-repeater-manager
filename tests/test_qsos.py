"""QSOs: stretches of traffic on a hub between quiet gaps, counted per hub and per repeater by day."""

import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from smelite.config import NodeConfig, NodeInfo, Settings, load_settings
from smelite.history import HistoryStore, Keyup
from smelite.monitor import Engine
from smelite.totals import DailyTotals, TotalsStore

DENVER = ZoneInfo("America/Denver")
HUB, EVENT, RIDGE, MESA = "1993", "1994", "1990", "1991"
OUTSIDE = "1981"


def at(text):
    """A Denver wall-clock time as epoch seconds."""
    return datetime.fromisoformat(text).replace(tzinfo=DENVER).timestamp()


def keyup(node, started, seconds=5.0, source="local", hubs=(HUB,), kerchunk=False):
    """A finished transmission as the network tracker hands it to the totals."""
    item = Keyup(node=node, source=source, desc="", started=started, ended=started + seconds).as_dict()
    return {**item, "hubs": list(hubs), "kerchunk": kerchunk}


class QsoCase(unittest.TestCase):
    watched = [HUB, EVENT, RIDGE, MESA]
    hubs = [HUB, EVENT]
    repeaters = [RIDGE, MESA]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = TotalsStore(Path(self.tmp.name) / "totals.db")
        self.totals = self.make()

    def make(self, **options):
        return DailyTotals(self.store, self.watched, self.hubs, DENVER, kerchunk_seconds=1.5,
                           repeaters=self.repeaters, **options)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def send(self, *items):
        for item in items:
            self.totals.count([], [item])

    def on(self, now, node, metric="qsos"):
        return self.totals.today(now)["nodes"][node][metric]


class CountTests(QsoCase):
    def test_three_key_ups_then_six_minutes_quiet_then_two_key_ups_are_two_qsos(self):
        noon = at("2026-12-09T12:00:00")
        self.send(keyup(RIDGE, noon), keyup(MESA, noon + 10), keyup(RIDGE, noon + 20),
                  keyup(MESA, noon + 25 + 360), keyup(RIDGE, noon + 400))
        self.assertEqual(self.on(noon + 600, HUB), 2)

    def test_one_key_up_then_quiet_is_no_qso(self):
        noon = at("2026-12-09T12:00:00")
        self.send(keyup(RIDGE, noon), keyup(RIDGE, noon + 400))
        self.assertEqual(self.on(noon + 900, HUB), 0)

    def test_kerchunks_alone_are_no_qso(self):
        noon = at("2026-12-09T12:00:00")
        self.send(*(keyup(RIDGE, noon + offset, 1.0, kerchunk=True) for offset in (0, 10, 20, 30)))
        self.assertEqual(self.on(noon + 60, HUB), 0)

    def test_a_kerchunk_does_not_turn_two_calls_into_a_qso(self):
        noon = at("2026-12-09T12:00:00")
        # Eight minutes between the key-ups, with a kerchunk halfway.
        self.send(keyup(RIDGE, noon), keyup(MESA, noon + 240, 1.0, kerchunk=True), keyup(RIDGE, noon + 480))
        self.assertEqual(self.on(noon + 900, HUB), 0)

    def test_a_kerchunk_does_not_break_the_quiet_between_two_qsos(self):
        noon = at("2026-12-09T12:00:00")
        self.send(keyup(RIDGE, noon), keyup(MESA, noon + 30), keyup(MESA, noon + 240, 1.0, kerchunk=True),
                  keyup(RIDGE, noon + 480), keyup(MESA, noon + 510))
        self.assertEqual(self.on(noon + 900, HUB), 2)

    def test_a_kerchunk_inside_a_qso_changes_nothing(self):
        noon = at("2026-12-09T12:00:00")
        self.send(keyup(RIDGE, noon), keyup(MESA, noon + 100, 1.0, kerchunk=True), keyup(MESA, noon + 200))
        self.assertEqual((self.on(noon + 900, HUB), self.on(noon + 900, HUB, "qso_seconds")), (1, 205))

    def test_a_qso_across_midnight_counts_on_the_day_it_started(self):
        late = at("2026-12-09T23:58:00")
        # Its second key-up, which makes it a QSO, is already on the next day.
        self.send(keyup(RIDGE, late), keyup(MESA, late + 150), keyup(RIDGE, late + 240))
        self.assertEqual(self.on(at("2026-12-09T23:59:59"), HUB), 1)
        self.assertEqual(self.on(at("2026-12-10T00:05:00"), HUB), 0)

    def test_link_traffic_on_the_hub_counts_as_key_ups(self):
        noon = at("2026-12-09T12:00:00")
        self.send(keyup(HUB, noon, source=OUTSIDE), keyup(RIDGE, noon + 30))
        self.assertEqual(self.on(noon + 60, HUB), 1)

    def test_each_hub_counts_its_own_qsos(self):
        noon = at("2026-12-09T12:00:00")
        self.send(keyup(RIDGE, noon), keyup(EVENT, noon + 5, source=OUTSIDE, hubs=[EVENT]), keyup(RIDGE, noon + 30))
        self.assertEqual((self.on(noon + 60, HUB), self.on(noon + 60, EVENT)), (1, 0))


class LengthTests(QsoCase):
    """A QSO runs from its first key-up's start to its last one's end; hubs keep the total and the longest."""

    def test_total_and_longest_qso_length(self):
        noon = at("2026-12-09T12:00:00")
        self.send(keyup(RIDGE, noon), keyup(MESA, noon + 30), keyup(RIDGE, noon + 90))
        self.send(keyup(MESA, noon + 600), keyup(RIDGE, noon + 630))
        # An unanswered call adds no length.
        self.send(keyup(RIDGE, noon + 1200))
        self.assertEqual((self.on(noon + 1800, HUB, "qso_seconds"), self.on(noon + 1800, HUB, "qso_longest_seconds")),
                         (95 + 35, 95))

    def test_kerchunks_before_and_after_a_qso_add_no_length(self):
        noon = at("2026-12-09T12:00:00")
        self.send(keyup(MESA, noon - 60, 1.0, kerchunk=True), keyup(RIDGE, noon), keyup(MESA, noon + 30),
                  keyup(MESA, noon + 90, 1.0, kerchunk=True))
        self.assertEqual((self.on(noon + 900, HUB, "qso_seconds"), self.on(noon + 900, HUB, "qso_longest_seconds")),
                         (35, 35))

    def test_over_days_the_longest_is_the_longest_of_any_day(self):
        for day, gap in (("2026-12-07", 100), ("2026-12-08", 40)):
            noon = at(f"{day}T12:00:00")
            self.send(keyup(RIDGE, noon), keyup(MESA, noon + gap))
        total = self.totals.range("2026-12-07", "2026-12-08")["total"][HUB]
        self.assertEqual((total["qsos"], total["qso_seconds"], total["qso_longest_seconds"]), (2, 150, 105))

    def test_hubs_count_kerchunks_apart_from_key_ups(self):
        noon = at("2026-12-09T12:00:00")
        self.send(keyup(RIDGE, noon), keyup(MESA, noon + 10, 1.0, kerchunk=True), keyup(HUB, noon + 20, source=OUTSIDE))
        self.assertEqual((self.on(noon + 60, HUB, "keyups"), self.on(noon + 60, HUB, "kerchunks")), (2, 1))


class RepeaterTests(QsoCase):
    """Each repeater counts the QSOs it took part in: those holding a key-up on its own receiver."""

    def test_each_repeater_counts_the_qsos_its_users_talked_in(self):
        noon = at("2026-12-09T12:00:00")
        # Ridge Hill opens the call, an outside station answers, Mesa Peak joins after it is already a QSO.
        self.send(keyup(RIDGE, noon), keyup(HUB, noon + 30, source=OUTSIDE), keyup(MESA, noon + 60), keyup(RIDGE, noon + 90))
        # A second QSO with Ridge Hill only.
        self.send(keyup(RIDGE, noon + 600), keyup(RIDGE, noon + 630))
        self.assertEqual((self.on(noon + 900, HUB), self.on(noon + 900, RIDGE), self.on(noon + 900, MESA)), (2, 2, 1))

    def test_a_kerchunk_or_an_unanswered_call_takes_no_part(self):
        noon = at("2026-12-09T12:00:00")
        self.send(keyup(RIDGE, noon), keyup(MESA, noon + 10, 1.0, kerchunk=True), keyup(RIDGE, noon + 30))
        self.send(keyup(MESA, noon + 600))
        self.assertEqual((self.on(noon + 900, RIDGE), self.on(noon + 900, MESA)), (1, 0))

    def test_a_qso_across_midnight_counts_for_its_repeaters_on_the_day_it_started(self):
        late = at("2026-12-09T23:58:00")
        self.send(keyup(RIDGE, late), keyup(MESA, late + 150))
        self.assertEqual(self.on(at("2026-12-09T23:59:59"), MESA), 1)
        self.assertEqual(self.on(at("2026-12-10T00:05:00"), MESA), 0)


class RebuildTests(QsoCase):
    """A restart recounts today's QSOs from the stored Last heard rows and carries on with the open stretch."""

    def setUp(self):
        super().setUp()
        self.history = HistoryStore(Path(self.tmp.name) / "history.db")

    def tearDown(self):
        self.history.close()
        super().tearDown()

    def rf(self, repeater, started, seconds=5.0):
        """An RF key-up on a repeater in the hub, as both nodes store it; the transmission it makes."""
        for node, source in ((repeater, "local"), (HUB, repeater)):
            self.history.add(Keyup(node=node, source=source, desc="", started=started, ended=started + seconds))
        return keyup(repeater, started, seconds)

    def restart(self, now):
        self.totals = self.make()
        self.totals.rebuild(self.history, now)

    def test_a_restart_rebuilds_todays_qso_count(self):
        noon = at("2026-12-09T12:00:00")
        self.send(self.rf(RIDGE, noon), self.rf(MESA, noon + 30), self.rf(RIDGE, noon + 60))
        self.send(self.rf(MESA, noon + 600), self.rf(RIDGE, noon + 630))
        self.store.replace_day("2026-12-09", {})
        self.restart(noon + 700)
        self.assertEqual((self.on(noon + 700, HUB), self.on(noon + 700, RIDGE), self.on(noon + 700, MESA)), (2, 2, 2))
        self.assertEqual((self.on(noon + 700, HUB, "qso_seconds"), self.on(noon + 700, HUB, "qso_longest_seconds")),
                         (65 + 35, 65))

    def test_one_key_up_before_a_restart_and_one_after_make_a_qso(self):
        noon = at("2026-12-09T12:00:00")
        self.send(self.rf(RIDGE, noon))
        self.restart(noon + 30)
        self.send(self.rf(MESA, noon + 60))
        self.assertEqual(self.on(noon + 90, HUB), 1)

    def test_a_qso_counted_before_a_restart_is_not_counted_again_after_it(self):
        noon = at("2026-12-09T12:00:00")
        self.send(self.rf(RIDGE, noon), self.rf(MESA, noon + 30))
        self.restart(noon + 60)
        self.send(self.rf(RIDGE, noon + 90))
        self.assertEqual(self.on(noon + 120, HUB), 1)

    def test_a_qso_from_before_midnight_is_neither_recounted_nor_counted_today(self):
        late = at("2026-12-09T23:50:00")
        # Key-ups every four minutes from 23:50 to 00:02: one QSO, on the 9th.
        self.send(*(self.rf(RIDGE if index % 2 else MESA, late + index * 240) for index in range(4)))
        after = at("2026-12-10T00:03:00")
        self.restart(after)
        self.send(self.rf(RIDGE, after + 60))
        self.assertEqual(self.on(after + 120, HUB), 0)
        self.assertEqual(self.on(at("2026-12-09T23:59:00"), HUB), 1)


class SettingsTests(unittest.TestCase):
    def load(self, history):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "smelite.ini"
            path.write_text(f"[server]\ndemo = yes\n[history]\n{history}\n")
            return load_settings(path)

    def test_five_minutes_of_quiet_end_a_qso_unless_set(self):
        self.assertEqual(Settings().qso_quiet_seconds, 300.0)
        self.assertEqual(self.load("enabled = yes").qso_quiet_seconds, 300.0)
        self.assertEqual(self.load("qso_quiet_seconds = 120").qso_quiet_seconds, 120.0)

    def test_an_unusable_quiet_keeps_the_default(self):
        for value in ("0", "-5", "nan", "inf", "soon"):
            with self.assertLogs("smelite", "WARNING"):
                self.assertEqual(self.load(f"qso_quiet_seconds = {value}").qso_quiet_seconds, 300.0, value)


def network_settings(**changes):
    return Settings(demo=True, timezone="America/Denver", nodes=[
        NodeConfig(node=HUB, host="hub", port=0, user="demo", password="", label="Hub", network=NodeInfo(role="hub")),
        NodeConfig(node=RIDGE, host="ridge", port=0, user="demo", password="", label="Ridge Hill",
                   network=NodeInfo(role="repeater")),
    ], **changes)


def stock_settings(**changes):
    return Settings(demo=True, nodes=[
        NodeConfig(node=node, host="demo", port=0, user="demo", password="") for node in ("1998", "1999")
    ], **changes)


class EngineTests(unittest.TestCase):
    """The engine counts QSOs with the configured quiet, and only sites with hubs hear of them."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = TotalsStore(Path(self.tmp.name) / "totals.db")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def engine(self, settings):
        return Engine(settings, auth=None, directory=None, history=None, totals=self.store)

    def test_the_quiet_comes_from_the_setting(self):
        noon = at("2026-12-09T12:00:00")
        daily = self.engine(network_settings(qso_quiet_seconds=60)).daily
        for started in (noon, noon + 90):
            daily.count([], [keyup(RIDGE, started)])
        today = daily.today(noon + 120)
        self.assertEqual(today["nodes"][HUB]["qsos"], 0)
        self.assertEqual(today["qso_quiet_seconds"], 60)

    def test_repeaters_without_hubs_get_no_qso_figures(self):
        settings = network_settings()
        settings.nodes = settings.nodes[1:]  # only the repeater
        today = self.engine(settings).daily.today(at("2026-12-09T12:00:00"))
        self.assertNotIn("qso_quiet_seconds", today)
        self.assertNotIn("qsos", today["nodes"][RIDGE])

    def test_sites_without_roles_get_no_qso_figures(self):
        daily = self.engine(stock_settings()).daily
        today = daily.today(at("2026-12-09T12:00:00"))
        self.assertNotIn("qso_quiet_seconds", today)
        for node in ("1998", "1999"):
            self.assertEqual(sorted(today["nodes"][node]), ["kerchunks", "keyups", "talk_seconds", "tx_seconds"])


if __name__ == "__main__":
    unittest.main()
