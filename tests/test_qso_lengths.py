"""QSO lengths (fork feature): the longest and a typical one per hub, and every QSO on the Stats page.

Nets are never detected from traffic (ADR 0005), so a QSO is a QSO however long it runs.
"""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from smelite.config import load_settings
from smelite.history import HistoryStore, Keyup
from smelite.monitor import Engine
from smelite.totals import TotalsStore
from test_qsos import EVENT, HUB, MESA, RIDGE, QsoCase, at, network_settings, keyup, stock_settings
from test_stats_page import StatsApiCase, two_hub_settings
from test_stats_page import stock_settings as stats_stock_settings


def qso(started, minutes, repeaters=(RIDGE, MESA)):
    """Key-ups every four minutes for ``minutes``: one QSO that long, never quiet for five minutes."""
    last = started + minutes * 60 - 5
    count = int((last - started) // 240) + 1
    items = [keyup(repeaters[index % len(repeaters)], started + index * 240) for index in range(count)]
    if items[-1]["started"] < last:
        items.append(keyup(repeaters[0], last))
    return items


class TypicalTests(QsoCase):
    def lengths(self, now, node=HUB):
        return tuple(self.on(now, node, metric) for metric in ("qsos", "qso_longest_seconds", "qso_typical_seconds"))

    def test_a_typical_qso_is_the_middle_one_so_one_long_qso_hardly_moves_it(self):
        morning = at("2026-12-09T06:00:00")
        self.send(*qso(morning, 2), *qso(morning + 3600, 180), *qso(morning + 5 * 3600, 4))
        self.assertEqual(self.lengths(morning + 6 * 3600), (3, 180 * 60, 4 * 60))

    def test_between_two_middle_ones_it_is_halfway(self):
        noon = at("2026-12-09T12:00:00")
        self.send(*qso(noon, 2), *qso(noon + 3600, 5))
        self.assertEqual(self.lengths(noon + 7200), (2, 300, 210))

    def test_a_day_without_a_qso_has_no_lengths(self):
        noon = at("2026-12-09T12:00:00")
        self.send(keyup(RIDGE, noon))
        self.assertEqual(self.lengths(noon + 7200), (0, 0, 0))

    def test_a_qso_counts_at_its_length_so_far_while_it_runs(self):
        noon = at("2026-12-09T12:00:00")
        items = qso(noon, 40)
        self.send(*items[:3])
        self.assertEqual(self.lengths(noon + 500), (1, 485, 485))
        self.send(*items[3:])
        self.assertEqual(self.lengths(noon + 7200), (1, 2400, 2400))

    def test_each_hub_has_its_own(self):
        noon = at("2026-12-09T12:00:00")
        self.send(*qso(noon, 31), keyup(EVENT, noon, hubs=[EVENT]), keyup(EVENT, noon + 30, hubs=[EVENT]))
        self.assertEqual((self.lengths(noon + 7200), self.lengths(noon + 7200, EVENT)), ((1, 1860, 1860), (1, 35, 35)))

    def test_a_long_qso_is_one_more_qso_for_its_repeaters(self):
        noon = at("2026-12-09T12:00:00")
        self.send(*qso(noon, 45, repeaters=(RIDGE,)), *qso(noon + 2 * 3600, 5))
        now = noon + 3 * 3600
        self.assertEqual((self.on(now, RIDGE), self.on(now, MESA)), (2, 1))


class RangeTests(QsoCase):
    def test_over_days_it_is_the_middle_of_all_the_qsos_not_of_the_days(self):
        for day, minutes in (("2026-12-07", (1, 2, 3)), ("2026-12-08", (30,))):
            for index, length in enumerate(minutes):
                self.send(*qso(at(f"{day}T12:00:00") + index * 3600, length))
        found = self.totals.range("2026-12-07", "2026-12-09")
        self.assertEqual([period["nodes"][HUB]["qso_typical_seconds"] for period in found["periods"]], [120, 1800, 0])
        self.assertEqual(found["total"][HUB]["qso_typical_seconds"], 150)

    def test_days_counted_before_lengths_were_kept_have_no_typical_length(self):
        self.store.add({("2026-12-01", HUB, "qsos"): 3, ("2026-12-01", HUB, "qso_seconds"): 9000,
                        ("2026-12-01", RIDGE, "qsos"): 2})
        self.store.raise_to({("2026-12-01", HUB, "qso_longest_seconds"): 8000})
        total = self.totals.range("2026-12-01", "2026-12-01")["total"]
        metrics = ("qsos", "qso_seconds", "qso_longest_seconds", "qso_typical_seconds")
        self.assertEqual([total[HUB][metric] for metric in metrics], [3, 9000, 8000, 0])
        self.assertEqual(total[RIDGE]["qsos"], 2)

    def test_lengths_are_read_in_one_pass_over_an_index_that_covers_it(self):
        # Bounded work on public endpoints: logged-out /api/totals, /api/stats and the startup data read them this way.
        self.send(*qso(at("2026-12-08T12:00:00"), 31))
        statements = []
        self.store._db.set_trace_callback(statements.append)
        try:
            self.totals.range("2026-12-01", "2026-12-09")
        finally:
            self.store._db.set_trace_callback(None)
        reads = [sql for sql in statements if "qso_lengths" in sql]
        self.assertEqual(len(reads), 1, reads)
        plan = self.plan(reads[0])
        self.assertIn("COVERING INDEX", plan)
        self.assertNotIn("TEMP B-TREE", plan)

    def test_the_work_has_a_cap_however_many_qsos_there_are(self):
        with self.store._db:
            self.store._db.executemany("INSERT INTO qso_lengths (day, hub, opened, node, seconds) VALUES (?, ?, ?, ?, ?)", [
                (f"2026-12-0{1 + number // 10}", HUB, float(number), HUB, 1000.0 - number) for number in range(40)])
        with mock.patch("smelite.totals.MOST_LENGTHS", 20):  # the last two days
            self.assertEqual(len(self.store.hub_lengths("2026-12-01", "2026-12-09", [HUB])), 20)
            found = self.totals.range("2026-12-01", "2026-12-04")
        self.assertEqual([period["nodes"][HUB]["qso_typical_seconds"] for period in found["periods"]], [0, 0, 975.5, 965.5])

    def plan(self, sql):
        return " ".join(row[3] for row in self.store._db.execute(f"EXPLAIN QUERY PLAN {sql}"))

    def test_the_list_of_qsos_reads_only_the_days_asked(self):
        statements = []
        self.store._db.set_trace_callback(statements.append)
        try:
            self.store.qso_list("2026-12-01", "2026-12-09", [HUB])
        finally:
            self.store._db.set_trace_callback(None)
        self.assertIn("qso_lengths_read (day>? AND day<?)", self.plan(statements[0]))


class RebuildTests(QsoCase):
    """A restart recounts today's lengths from Last heard with the QSOs, without counting any twice."""

    def setUp(self):
        super().setUp()
        self.history = HistoryStore(Path(self.tmp.name) / "history.db")

    def tearDown(self):
        self.history.close()
        super().tearDown()

    def stored(self, items):
        for item in items:
            node = item["node"]
            for owner, source in ((node, "local"), (HUB, node)):
                self.history.add(Keyup(node=owner, source=source, desc="", started=item["started"],
                                       ended=item["ended"]))
        return items

    def test_a_restart_during_a_qso_carries_on_with_it(self):
        noon = at("2026-12-09T12:00:00")
        items = qso(noon, 40)
        self.send(*self.stored(items[:4]))
        self.totals = self.make()
        self.totals.rebuild(self.history, items[3]["ended"] + 10)
        self.send(*self.stored(items[4:]))
        now = noon + 7200
        figures = [self.on(now, HUB, metric) for metric in ("qsos", "qso_longest_seconds", "qso_typical_seconds")]
        self.assertEqual(figures, [1, 2400, 2400])

    def test_a_restart_ignores_kerchunks_as_live_counting_does(self):
        noon = at("2026-12-09T12:00:00")
        for node, started, seconds in ((RIDGE, noon, 5), (MESA, noon + 240, 1), (RIDGE, noon + 480, 5),
                                       (MESA, noon + 500, 5), (MESA, noon + 520, 1)):
            self.send(*self.stored([keyup(node, started, seconds, kerchunk=seconds == 1)]))
        live = self.totals.today(noon + 900)["nodes"][HUB]
        self.assertEqual([live[metric] for metric in ("keyups", "kerchunks", "qsos", "qso_seconds")],
                         [3, 2, 1, 25])
        self.totals = self.make()
        self.totals.rebuild(self.history, noon + 900)
        self.assertEqual(self.totals.today(noon + 900)["nodes"][HUB], live)


class RemovedSettingTests(unittest.TestCase):
    def load(self, history):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "smelite.ini"
            path.write_text(f"[server]\ndemo = yes\n[history]\n{history}\n")
            return load_settings(path)

    def test_an_old_net_minutes_loads_and_is_ignored_with_a_warning(self):
        for value in ("45", "long", ""):
            with self.assertLogs("smelite", "WARNING") as logs:
                settings = self.load(f"net_minutes = {value}\nqso_quiet_seconds = 120")
            self.assertEqual(len(logs.output), 1)
            self.assertIn("ignoring net_minutes", logs.output[0])
            self.assertFalse(hasattr(settings, "net_minutes"))
            self.assertEqual(settings.qso_quiet_seconds, 120)

    def test_a_config_without_it_loads_without_a_warning(self):
        with self.assertNoLogs("smelite", "WARNING"):
            self.load("enabled = yes")


class EngineTests(unittest.TestCase):
    """Only sites with hubs hear of QSO lengths, and nobody of nets."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = TotalsStore(Path(self.tmp.name) / "totals.db")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def today(self, settings):
        return Engine(settings, auth=None, directory=None, history=None, totals=self.store).daily.today(
            at("2026-12-09T12:00:00"))

    def test_a_site_with_hubs_gets_the_lengths_and_no_net_figures(self):
        today = self.today(network_settings())
        self.assertEqual(sorted(today), ["day", "nodes", "qso_quiet_seconds"])
        self.assertEqual(sorted(today["nodes"][HUB]), [
            "kerchunks", "keyups", "outside_talkers", "qso_longest_seconds", "qso_seconds", "qso_typical_seconds",
            "qsos", "talk_seconds", "transmission_seconds", "tx_seconds", "unanswered"])
        self.assertEqual(sorted(today["nodes"][RIDGE]),
                         ["kerchunks", "keyups", "qsos", "talk_seconds", "tx_seconds", "unanswered"])

    def test_sites_without_roles_get_no_lengths(self):
        today = self.today(stock_settings())
        self.assertEqual(sorted(today), ["day", "nodes"])
        for node in ("1998", "1999"):
            self.assertEqual(sorted(today["nodes"][node]), ["kerchunks", "keyups", "talk_seconds", "tx_seconds"])

    def test_repeaters_without_hubs_get_no_lengths(self):
        settings = network_settings()
        settings.nodes = settings.nodes[1:]  # only the repeater
        today = self.today(settings)
        self.assertEqual(sorted(today), ["day", "nodes"])
        self.assertEqual(sorted(today["nodes"][RIDGE]), ["kerchunks", "keyups", "talk_seconds", "tx_seconds", "unanswered"])


class StatsPageTests(StatsApiCase):
    """The Stats page gets every QSO of the period on each hub, when it started and how long it ran, for its timeline."""

    def talk(self, day, clock, minutes):
        self.engine.daily.count([], qso(at(f"{day}T{clock}:00"), minutes, repeaters=(RIDGE,)))

    async def test_every_qso_of_the_week_by_when_it_started(self):
        # The page's week runs to Thursday 10 December; the Sunday before is last week's.
        for day, clock, minutes in (("2026-12-06", "20:00", 90), ("2026-12-07", "08:00", 2),
                                    ("2026-12-07", "19:45", 41), ("2026-12-08", "10:00", 12)):
            self.talk(day, clock, minutes)
        body = await self.get("period=week")
        self.assertEqual(body["qso_list"], {HUB: [
            {"started": "2026-12-07T08:00:00-07:00", "seconds": 120},
            {"started": "2026-12-07T19:45:00-07:00", "seconds": 2460},
            {"started": "2026-12-08T10:00:00-07:00", "seconds": 720},
        ]})
        self.assertIs(body["qso_list_cut"], False)
        self.assertNotIn("longest_qsos", body)

    async def test_a_month_lists_them_all_and_a_day_its_own(self):
        for hour in range(12):
            self.talk("2026-12-08", f"{hour + 6:02}:00", hour + 1)
        self.talk("2026-12-09", "09:00", 5)
        month = (await self.get("period=month"))["qso_list"][HUB]
        self.assertEqual([item["seconds"] for item in month], [minutes * 60 for minutes in range(1, 13)] + [300])
        day = await self.get("period=day&day=2026-12-09")
        self.assertEqual(day["qso_list"], {HUB: [{"started": "2026-12-09T09:00:00-07:00", "seconds": 300}]})

    async def test_a_qso_past_midnight_is_listed_on_the_day_it_started_at_its_whole_length(self):
        self.talk("2026-12-08", "23:30", 70)
        week = (await self.get("period=week"))["qso_list"][HUB]
        self.assertEqual(week, [{"started": "2026-12-08T23:30:00-07:00", "seconds": 4200}])
        self.assertEqual((await self.get("period=day&day=2026-12-09"))["qso_list"], {HUB: []})

    async def test_a_year_has_no_list(self):
        self.talk("2026-12-08", "10:00", 12)
        body = await self.get("period=year")
        self.assertFalse({"qso_list", "qso_list_cut"} & set(body))

    async def test_the_reply_says_when_the_cap_cut_the_oldest(self):
        # A QSO keeps a length for its hub and one for each repeater in it: two each here.
        for day in ("2026-12-07", "2026-12-08", "2026-12-09"):
            self.talk(day, "10:00", 12)
        with mock.patch("smelite.totals.MOST_LENGTHS", 6):
            whole = await self.get("period=week")
        with mock.patch("smelite.totals.MOST_LENGTHS", 4):
            cut = await self.get("period=week")
        self.assertEqual(([item["started"][:10] for item in whole["qso_list"][HUB]], whole["qso_list_cut"]),
                         (["2026-12-07", "2026-12-08", "2026-12-09"], False))
        self.assertEqual(([item["started"][:10] for item in cut["qso_list"][HUB]], cut["qso_list_cut"]),
                         (["2026-12-08", "2026-12-09"], True))

class HeatmapTests(StatsApiCase):
    """Fork feature (stats redesign, arakasi1/sm-elite#237): a year's QSO minutes on each hub by weekday and hour."""

    def talk(self, clock, minutes):
        self.engine.daily.count([], qso(at(clock), minutes, repeaters=(RIDGE,)))

    def cells(self, heatmap):
        """The hours with minutes in them, as {(weekday, hour): minutes}."""
        return {(weekday, hour): minutes for weekday, hours in enumerate(heatmap) for hour, minutes in enumerate(hours)
                if minutes}

    async def test_a_qso_counts_its_minutes_in_each_hour_it_covers(self):
        self.talk("2026-12-07T19:45:00", 41)  # a Monday
        heatmap = (await self.get("period=year"))["heatmap"]
        self.assertEqual(list(heatmap), [HUB])
        self.assertEqual((len(heatmap[HUB]), {len(hours) for hours in heatmap[HUB]}), (7, {24}))
        self.assertEqual(self.cells(heatmap[HUB]), {(0, 19): 15.0, (0, 20): 26.0})

    async def test_a_qso_past_midnight_counts_on_into_the_next_weekday(self):
        self.talk("2026-03-01T23:50:00", 20)  # Sunday into Monday
        self.talk("2026-12-08T23:30:00", 70)  # Tuesday into Wednesday
        self.assertEqual(self.cells((await self.get("period=year"))["heatmap"][HUB]),
                         {(1, 23): 30.0, (2, 0): 40.0, (6, 23): 10.0, (0, 0): 10.0})

    async def test_hours_are_the_site_clocks_when_daylight_saving_starts_and_ends(self):
        # Sunday 8 March 2026 the clocks skip 2 AM; Sunday 1 November 2026 they go through 1 AM twice.
        self.talk("2026-03-08T01:30:00", 60)
        self.talk("2026-11-01T01:30:00", 60)
        self.assertEqual(self.cells((await self.get("period=year"))["heatmap"][HUB]),
                         {(6, 1): 30.0 + 60.0, (6, 3): 30.0})

    async def test_minutes_are_added_up_and_rounded_to_a_tenth(self):
        # Three Mondays' QSOs of 20 seconds each, a minute in all, and a Tuesday's of 5 seconds, a twelfth of one.
        for day in ("2026-11-23", "2026-11-30", "2026-12-07"):
            self.engine.daily.count([], [keyup(RIDGE, at(f"{day}T10:00:00")),
                                         keyup(RIDGE, at(f"{day}T10:00:15"), seconds=5.0)])
        self.engine.daily.count([], [keyup(RIDGE, at("2026-12-08T10:00:00"), seconds=2.0),
                                     keyup(RIDGE, at("2026-12-08T10:00:03"), seconds=2.0)])
        self.assertEqual(self.cells((await self.get("period=year"))["heatmap"][HUB]), {(0, 10): 1.0, (1, 10): 0.1})

    async def test_only_a_year_has_one_and_a_hub_without_qsos_has_an_empty_one(self):
        self.talk("2026-11-10T10:00:00", 12)
        self.assertEqual(self.cells((await self.get("period=year&day=2025-06-01"))["heatmap"][HUB]), {})
        for period in ("day", "week", "month"):
            self.assertNotIn("heatmap", await self.get(f"period={period}"), period)


class BusiestTests(StatsApiCase):
    """Fork feature (stats redesign, arakasi1/sm-elite#237): the summary line's busiest weekday and part of the day."""

    make_settings = staticmethod(two_hub_settings)

    def talk(self, clock, minutes, hub=HUB):
        self.engine.daily.count([], [{**item, "hubs": [hub]} for item in qso(at(clock), minutes, repeaters=(RIDGE,))])

    async def busiest(self, query):
        return (await self.get(query))["summary"]["busiest"]

    async def test_the_most_qso_minutes_over_all_the_hubs(self):
        self.talk("2026-12-07T19:00:00", 40)  # Monday evening, the most on one hub
        self.talk("2026-12-08T08:00:00", 25)  # Tuesday morning on both hubs
        self.talk("2026-12-08T08:00:00", 25, hub=EVENT)
        for period in ("week", "month", "year"):
            self.assertEqual(await self.busiest(f"period={period}"), {"weekday": 1, "part": "morning"}, period)
        self.assertEqual(await self.busiest("period=day&day=2026-12-07"), {"weekday": 0, "part": "evening"})

    async def test_parts_of_the_day_split_at_six_noon_and_six(self):
        # A day each from Monday 2 November.
        cases = (("00:00", "night"), ("05:30", "night"), ("06:00", "morning"), ("11:50", "morning"),
                 ("12:00", "afternoon"), ("17:30", "afternoon"), ("18:00", "evening"), ("23:00", "evening"))
        for index, (clock, part) in enumerate(cases):
            day = f"2026-11-{index + 2:02}"
            self.talk(f"{day}T{clock}:00", 10)
            self.assertEqual(await self.busiest(f"period=day&day={day}"), {"weekday": index % 7, "part": part}, clock)

    async def test_a_qso_that_runs_past_the_periods_end_counts_only_inside_it(self):
        self.talk("2026-12-08T23:30:00", 70)  # 30 minutes on Tuesday, 40 on Wednesday
        self.assertEqual(await self.busiest("period=day&day=2026-12-08"), {"weekday": 1, "part": "evening"})
        self.assertEqual(await self.busiest("period=week"), {"weekday": 2, "part": "night"})

    async def test_nothing_without_qsos(self):
        self.engine.daily.count([keyup(RIDGE, at("2026-12-08T08:00:00"), hubs=())], [])
        for period in ("day", "week", "month", "year"):
            self.assertIsNone(await self.busiest(f"period={period}"), period)


class StockStatsPageTests(StatsApiCase):
    make_settings = staticmethod(stats_stock_settings)

    async def test_a_site_without_roles_gets_no_qsos_or_lengths(self):
        self.engine.settings.stats_page = "yes"
        self.engine.daily.count([], qso(at("2026-12-08T08:00:00"), 31, repeaters=("1999",)))
        body = await self.get("period=week")
        # Fork feature (stats redesign, #238): the summary line's keys come to every site.
        self.assertEqual(sorted(body), ["by", "current", "enabled", "end", "period", "previous", "start", "summary",
                                        "talkers", "timezone", "today"])
        # Fork feature (stats redesign, #237): no hubs, so no QSOs to find a busiest time in, and no heatmap.
        self.assertIsNone(body["summary"]["busiest"])
        year = await self.get("period=year")
        self.assertNotIn("heatmap", year)
        self.assertIsNone(year["summary"]["busiest"])
        for node in ("1998", "1999"):
            self.assertEqual(sorted(body["current"]["total"][node]), ["kerchunks", "keyups", "talk_seconds", "tx_seconds"])


if __name__ == "__main__":
    unittest.main()
