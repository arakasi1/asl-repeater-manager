"""import-archive --recount (fork feature): past days' hub and QSO figures recounted from Last heard, checked through
the command line and what an app built on the data folder serves."""

import contextlib
import io
import os
import sqlite3
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from smelite.__main__ import main
from smelite.archive import hold_for_service
from smelite.config import load_settings
from smelite.history import LOCAL, LOCAL_DESC, HistoryStore, Keyup
from smelite.monitor import Engine
from smelite.statspage import stats_page
from smelite.totals import DailyTotals, TotalsStore
from test_import_archive import HUB, MESA, NETWORK_NODES, RIDGE, STOCK_NODES, ImportCase
from test_totals_versions import old_store

DENVER = ZoneInfo("America/Denver")
DAY = "2026-12-02"
OUTSIDE = "1981"


def at(text):
    """A Denver wall-clock time as epoch seconds."""
    return datetime.fromisoformat(text).replace(tzinfo=DENVER).timestamp()


def qso(started, minutes, repeaters=(RIDGE, MESA)):
    """Key-ups every four minutes for ``minutes``, taking turns: one QSO that long, never quiet for five minutes."""
    last = started + minutes * 60 - 5
    count = int((last - started) // 240) + 1
    keyups = [(repeaters[index % len(repeaters)], started + index * 240) for index in range(count)]
    if keyups[-1][1] < last:
        keyups.append((repeaters[0], last))
    return keyups


class RecountCase(ImportCase):
    """The hub demo's made-up nodes, with Last heard and the daily totals put there through the stores."""

    def heard(self, keyups, seconds=5.0):
        """Store each (repeater, started) key-up as live polling does: on the repeater's receiver and heard on the hub."""
        history = HistoryStore(self.data / "history.db")
        try:
            for node, started in keyups:
                history.add(Keyup(node=node, source=LOCAL, desc=LOCAL_DESC, started=started, ended=started + seconds))
                history.add(Keyup(node=HUB, source=node, desc="", started=started + 0.5, ended=started + seconds))
        finally:
            history.close()

    def counted(self, amounts, highs=None):
        """Daily totals as stored before QSO lengths were kept: figures only, no ``qso_lengths`` rows."""
        store = TotalsStore(self.data / "totals.db")
        try:
            store.add(amounts)
            if highs:
                store.raise_to(highs)
        finally:
            store.close()

    def recount(self, *options):
        """Run ``import-archive --recount``; its exit code and what it printed."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = main(["import-archive", "--recount", *options, "--config", str(self.config)])
            except SystemExit as exc:  # argparse refusing an option
                code = exc.code
        return code, out.getvalue() + err.getvalue()

    async def day_figures(self, day=DAY):
        """The day as the Stats page serves it, and as the hub card's figures would show it on that day."""
        settings = load_settings(self.config)
        history = HistoryStore(settings.data_dir / "history.db")
        store = TotalsStore(settings.data_dir / "totals.db")
        try:
            engine = Engine(settings, auth=None, directory=None, history=history, totals=store)
            app = web.Application()
            app["engine"] = engine
            app.router.add_get("/api/stats", stats_page)
            async with TestClient(TestServer(app)) as client:
                response = await client.get(f"/api/stats?period=day&day={day}")
                body = await response.json()
                self.assertEqual(response.status, 200, body)
            card = engine.today_counters(at(f"{day}T23:00:00"))
            return body["current"]["total"], card["nodes"]
        finally:
            history.close()
            store.close()


class LengthTests(RecountCase):
    async def test_a_day_counted_before_lengths_were_kept_gains_them(self):
        noon = at(f"{DAY}T12:00:00")
        keyups = qso(noon, 40) + [(RIDGE, noon + 3 * 3600), (MESA, noon + 3 * 3600 + 30)]
        self.heard(keyups)
        self.counted({(DAY, HUB, "qsos"): 2, (DAY, HUB, "qso_seconds"): 40 * 60 + 35,
                      (DAY, HUB, "keyups"): len(keyups), (DAY, RIDGE, "qsos"): 2, (DAY, MESA, "qsos"): 2},
                     {(DAY, HUB, "qso_longest_seconds"): 40 * 60})
        stats, card = await self.day_figures()
        self.assertEqual((stats[HUB]["qsos"], stats[HUB]["qso_typical_seconds"]), (2, 0))
        code, output = self.recount()
        self.assertEqual(code, 0, output)
        self.assertIn(f"{DAY} Hub: 13 key-ups, 0 kerchunks, 2 QSOs → 13 key-ups, 0 kerchunks, 2 QSOs, 0 unanswered", output)
        stats, card = await self.day_figures()
        for figures in (stats, card):
            self.assertEqual([figures[HUB][metric] for metric in ("qsos", "qso_longest_seconds", "qso_typical_seconds")],
                             [2, 40 * 60, (40 * 60 + 35) / 2])
            self.assertEqual(figures[RIDGE]["qsos"], 2)

    async def test_a_day_counted_while_kerchunks_kept_a_qso_going_comes_in_line(self):
        noon = at(f"{DAY}T12:00:00")
        self.heard([(RIDGE, noon), (MESA, noon + 480)])
        self.heard([(MESA, noon + 240)], seconds=1.0)
        # As counted then: the kerchunk between the two calls made one QSO of them.
        self.counted({(DAY, HUB, "qsos"): 1, (DAY, HUB, "qso_seconds"): 485, (DAY, HUB, "keyups"): 2,
                      (DAY, HUB, "kerchunks"): 1, (DAY, RIDGE, "qsos"): 1, (DAY, MESA, "qsos"): 1},
                     {(DAY, HUB, "qso_longest_seconds"): 485})
        code, output = self.recount()
        self.assertEqual(code, 0, output)
        self.assertIn(f"{DAY} Hub: 2 key-ups, 1 kerchunk, 1 QSO → 2 key-ups, 1 kerchunk, 0 QSOs", output)
        stats, _card = await self.day_figures()
        self.assertEqual([stats[HUB][metric] for metric in ("qsos", "qso_seconds", "qso_longest_seconds")], [0, 0, 0])
        self.assertEqual((stats[RIDGE]["qsos"], stats[MESA]["qsos"]), (0, 0))


class KeptTests(RecountCase):
    async def test_node_figures_tx_time_and_sessions_stay_as_stored(self):
        # They disagree with Last heard on purpose: kept, not counted again to the same number.
        noon = at(f"{DAY}T12:00:00")
        self.heard(qso(noon, 40))
        node_figures = {(DAY, RIDGE, "keyups"): 50, (DAY, RIDGE, "kerchunks"): 7, (DAY, RIDGE, "talk_seconds"): 1234.56,
                        (DAY, RIDGE, "tx_seconds"): 98.765432, (DAY, HUB, "talk_seconds"): 3.0, (DAY, HUB, "tx_seconds"): 0.1,
                        (DAY, HUB, "sessions_visitor"): 4, (DAY, RIDGE, "sessions_club"): 1}
        # A hub's key-ups are what it heard, so they are counted again, whatever its own receiver's once were.
        self.counted({**node_figures, (DAY, HUB, "qsos"): 1, (DAY, HUB, "keyups"): 3, (DAY, HUB, "kerchunks"): 2})
        code, output = self.recount()
        self.assertEqual(code, 0, output)
        store = TotalsStore(self.data / "totals.db")
        try:
            rows = {(day, node, metric): value for day, node, metric, value in store.rows(DAY, DAY)}
        finally:
            store.close()
        self.assertEqual({key: rows.get(key) for key in node_figures}, node_figures)
        self.assertEqual(rows[(DAY, HUB, "qsos")], 1)
        self.assertEqual(rows[(DAY, HUB, "keyups")], len(qso(noon, 40)))
        self.assertNotIn((DAY, HUB, "kerchunks"), rows)

    async def test_a_day_with_no_last_heard_rows_keeps_every_figure_and_is_named(self):
        for day in ("2026-12-01", "2026-12-04"):
            self.heard(qso(at(f"{day}T12:00:00"), 10))
        figures = {("2026-12-02", HUB, "qsos"): 3, ("2026-12-02", HUB, "keyups"): 40,
                   ("2026-12-03", HUB, "qsos"): 1, ("2026-12-02", RIDGE, "keyups"): 20}
        self.counted(figures, {("2026-12-02", HUB, "qso_longest_seconds"): 900.0})
        code, output = self.recount("..2026-12-04")
        self.assertEqual(code, 0, output)
        self.assertIn("Skipped, no Last heard rows (left as stored): 2026-12-02 to 2026-12-03.", output)
        self.assertIn("2 days recounted, 2 days changed.", output)
        store = TotalsStore(self.data / "totals.db")
        try:
            rows = {(day, node, metric): value for day, node, metric, value in store.rows("2026-12-02", "2026-12-03")}
        finally:
            store.close()
        self.assertEqual(rows, {**figures, ("2026-12-02", HUB, "qso_longest_seconds"): 900.0})


class RunTests(RecountCase):
    async def test_a_dry_run_reports_the_changes_and_writes_nothing(self):
        noon = at(f"{DAY}T12:00:00")
        self.heard(qso(noon, 40))
        self.counted({(DAY, HUB, "qsos"): 1})
        files = {name: (self.data / name).read_bytes() for name in ("totals.db", "history.db")}
        code, output = self.recount("--dry-run")
        self.assertEqual(code, 0, output)
        self.assertIn(f"{DAY} Hub: 0 key-ups, 0 kerchunks, 1 QSO → 11 key-ups, 0 kerchunks, 1 QSO", output)
        self.assertIn("Dry run: nothing written.", output)
        self.assertEqual({name: (self.data / name).read_bytes() for name in files}, files)

    async def test_a_dry_run_creates_no_totals_file(self):
        self.heard(qso(at(f"{DAY}T12:00:00"), 40))
        code, output = self.recount("--dry-run")
        self.assertEqual(code, 0, output)
        self.assertIn(f"{DAY} Hub: 0 key-ups, 0 kerchunks, 0 QSOs → 11 key-ups, 0 kerchunks, 1 QSO", output)
        self.assertFalse((self.data / "totals.db").exists())

    async def test_refused_while_the_service_holds_the_stores_but_a_dry_run_may_run_beside_it(self):
        self.heard(qso(at(f"{DAY}T12:00:00"), 40))
        held = hold_for_service(self.data)
        try:
            code, output = self.recount()
            self.assertEqual(code, 1, output)
            self.assertIn(f"the stores in {self.data} are in use: stop the service (or the other import) first",
                          output)
            self.assertEqual(self.recount("--dry-run")[0], 0)
        finally:
            os.close(held)
        self.assertFalse((self.data / "totals.db").exists())

    async def test_a_second_run_has_nothing_to_change(self):
        noon = at(f"{DAY}T12:00:00")
        self.heard(qso(noon, 40) + [(RIDGE, noon + 3 * 3600), (MESA, noon + 3 * 3600 + 30)])
        self.counted({(DAY, HUB, "qsos"): 2})
        self.assertEqual(self.recount()[0], 0)
        code, output = self.recount()
        self.assertEqual(code, 0, output)
        self.assertIn("Nothing to change.", output)
        self.assertIn("1 day recounted, 0 days changed.", output)
        self.assertIn("Nothing changed.", output)


class ReadOnlyTests(RecountCase):
    """The stores are read through their own read-only opening: the same refusals and settings, nothing written."""

    async def test_a_store_opened_read_only_keeps_its_settings_and_writes_nothing(self):
        keyups = qso(at(f"{DAY}T12:00:00"), 10)
        self.heard(keyups)
        path = self.data / "history.db"
        before = path.read_bytes()
        history = HistoryStore(path, 7, readonly=True)
        try:
            self.assertEqual(history.keep_days, 7)
            self.assertEqual(len(history.between([HUB], at(f"{DAY}T00:00:00"), at(f"{DAY}T23:59:59"))), len(keyups))
            with self.assertRaises(sqlite3.OperationalError):
                history.prune(at("2027-01-01T00:00:00"))
        finally:
            history.close()
        self.assertEqual(path.read_bytes(), before)

    async def test_a_symlinked_store_is_refused(self):
        self.heard(qso(at(f"{DAY}T12:00:00"), 40))
        real = self.data.parent / "elsewhere.db"
        (self.data / "history.db").rename(real)
        (self.data / "history.db").symlink_to(real)
        code, output = self.recount("--dry-run")
        self.assertEqual(code, 1, output)
        self.assertIn("could not recount from the stores:", output)
        self.assertIn("history.db must be a regular on-disk file, not a symlink", output)

    async def test_a_history_store_from_an_older_version_is_refused_with_a_clear_message(self):
        # Last heard as an old version left it: no class or linked column, which the service adds when it starts.
        path = self.data / "history.db"
        self.data.mkdir(exist_ok=True)
        db = sqlite3.connect(path)
        db.execute("CREATE TABLE heard (id INTEGER PRIMARY KEY, node TEXT NOT NULL, source TEXT NOT NULL,"
                   " desc TEXT NOT NULL DEFAULT '', started REAL NOT NULL, ended REAL NOT NULL)")
        db.executemany("INSERT INTO heard (node, source, started, ended) VALUES (?, ?, ?, ?)",
                       [(RIDGE, LOCAL, at(f"{DAY}T12:00:00"), at(f"{DAY}T12:00:05")),
                        (HUB, RIDGE, at(f"{DAY}T12:00:01"), at(f"{DAY}T12:00:05"))])
        db.commit()
        db.close()
        before = path.read_bytes()
        code, output = self.recount("--dry-run")
        self.assertEqual(code, 1, output)
        self.assertIn("history.db is from an older version: start the service once to bring it up to date", output)
        self.assertNotIn("Traceback", output)
        self.assertEqual(path.read_bytes(), before)


    async def test_totals_from_before_key_ups_left_kerchunks_out_are_refused_until_the_service_converts_them(self):
        self.heard(qso(at(f"{DAY}T12:00:00"), 40))
        path = self.data / "totals.db"
        old_store(path, {(DAY, HUB, "transmissions"): 11, (DAY, HUB, "qsos"): 1})
        before = path.read_bytes()
        for options in (("--dry-run",), ()):
            code, output = self.recount(*options)
            self.assertEqual(code, 1, output)
            self.assertIn("totals.db is from an older version: start the service once to bring it up to date", output)
            self.assertEqual(path.read_bytes(), before, options)
        TotalsStore(path).close()
        self.assertEqual(self.recount("--dry-run")[0], 0)

    async def test_an_import_into_totals_from_an_older_version_is_refused_too(self):
        self.log(RIDGE, "20261202", "20261202090000,RXKEY,MAIN", "20261202090005,RXUNKEY,MAIN")
        path = self.data / "totals.db"
        old_store(path, {("2026-12-03", RIDGE, "keyups"): 5, ("2026-12-03", RIDGE, "kerchunks"): 2})
        before = path.read_bytes()
        for options in (("--dry-run",), ()):
            code, output = self.run_import(*options)
            self.assertEqual(code, 1, output)
            self.assertIn("totals.db is from an older version: start the service once to bring it up to date", output)
            self.assertEqual(path.read_bytes(), before, options)


class StockSiteTests(RecountCase):
    nodes = STOCK_NODES

    async def test_a_site_without_roles_has_nothing_to_recount_and_says_so(self):
        history = HistoryStore(self.data / "history.db")
        history.add(Keyup(node="1999", source=LOCAL, desc=LOCAL_DESC, started=at(f"{DAY}T12:00:00"),
                          ended=at(f"{DAY}T12:00:09")))
        history.close()
        self.counted({(DAY, "1999", "keyups"): 4, (DAY, "1999", "talk_seconds"): 12.0})
        before = (self.data / "totals.db").read_bytes()
        code, output = self.recount()
        self.assertEqual(code, 0, output)
        self.assertIn("No hubs (no role = hub in nodes.ini), so there are no QSOs or hub figures to recount", output)
        self.assertEqual((self.data / "totals.db").read_bytes(), before)


class RangeTests(RecountCase):
    async def test_a_range_narrows_the_days_recounted(self):
        for day in ("2026-12-01", "2026-12-02", "2026-12-03"):
            self.heard(qso(at(f"{day}T12:00:00"), 40))
        self.counted({(day, HUB, "qsos"): 1 for day in ("2026-12-01", "2026-12-02", "2026-12-03")})
        code, output = self.recount("2026-12-02..2026-12-02")
        self.assertEqual(code, 0, output)
        self.assertIn("2026-12-02 to 2026-12-02;", output)
        self.assertIn("1 day recounted, 1 day changed.", output)
        typical = [(await self.day_figures(day))[0][HUB]["qso_typical_seconds"] for day in ("2026-12-01", "2026-12-02", "2026-12-03")]
        self.assertEqual(typical, [0, 2400, 0])

    async def test_today_is_left_to_the_service(self):
        today = datetime.now(DENVER).date().isoformat()
        self.heard(qso(at(f"{today}T00:00:01"), 3))
        code, output = self.recount(f"{today}..")
        self.assertEqual(code, 0, output)
        self.assertIn("No past days with Last heard rows: nothing changes.", output)
        self.assertFalse((self.data / "totals.db").exists())

    async def test_it_runs_on_its_own(self):
        self.archive.mkdir()
        for options in ([str(self.archive), "--recount"], ["--recount", "--map", f"1980={RIDGE}"],
                        ["--recount", "--rename", f"{MESA}=1992"], ["--recount", "--merge"]):
            out = io.StringIO()
            with contextlib.redirect_stderr(out), self.assertRaises(SystemExit) as raised:
                main(["import-archive", *options, "--config", str(self.config)])
            self.assertEqual(raised.exception.code, 2, options)
            self.assertIn("--recount runs on its own, without a folder, --map, --rename or --merge", out.getvalue())

    async def test_a_bad_range_is_refused(self):
        for text in ("2026-12-05..2026-12-01", "2026-12-05", "yesterday.."):
            code, output = self.recount(text)
            self.assertEqual(code, 2, text)
            self.assertIn("expected a range of days like 2026-12-01..2026-12-06", output)


class MidnightTests(RecountCase):
    """A QSO counts on the day its stretch started, so a recounted day reads on past its midnight."""

    async def test_a_qso_going_on_past_midnight_counts_whole_on_the_day_it_started(self):
        self.heard(qso(at(f"{DAY}T23:45:00"), 35))
        code, output = self.recount(f"{DAY}..{DAY}")
        self.assertEqual(code, 0, output)
        first, _card = await self.day_figures(DAY)
        self.assertEqual((first[HUB]["qsos"], first[HUB]["qso_longest_seconds"]), (1, 35 * 60))
        # Recounting the next day too: its key-ups after midnight are its own, but the QSO is the day before's.
        self.assertEqual(self.recount("..2026-12-03")[0], 0)
        after, _card = await self.day_figures("2026-12-03")
        self.assertEqual((after[HUB]["qsos"], after[HUB]["qso_typical_seconds"]), (0, 0))
        self.assertGreater(after[HUB]["keyups"], 0)
        self.assertEqual((await self.day_figures(DAY))[0][HUB]["qsos"], 1)

    async def test_a_qso_whose_second_key_up_is_after_midnight_counts_on_the_day_it_started(self):
        self.heard([(RIDGE, at(f"{DAY}T23:59:00")), (MESA, at("2026-12-03T00:01:00"))])
        self.assertEqual(self.recount(f"{DAY}..{DAY}")[0], 0)
        self.assertEqual((await self.day_figures(DAY))[0][HUB]["qsos"], 1)
        self.assertEqual(self.recount("..2026-12-03")[0], 0)
        self.assertEqual([(await self.day_figures(day))[0][HUB]["qsos"] for day in (DAY, "2026-12-03")], [1, 0])


class KeepDaysTests(RecountCase):
    keep_days = 5

    async def test_a_day_pruning_may_have_cut_short_is_left_alone(self):
        today = datetime.now(DENVER).date()
        # Clear of the horizon: the day five days back is cut or not by the hour (and daylight saving).
        days = [(today - timedelta(days=back)).isoformat() for back in (7, 6, 3)]
        for day in days:
            self.heard(qso(at(f"{day}T12:00:00"), 40))
        self.counted({(day, HUB, "qsos"): 1 for day in days})
        code, output = self.recount()
        self.assertEqual(code, 0, output)
        self.assertIn(f"Skipped, may be cut short by [history] keep_days (5) (left as stored): {days[0]} to ", output)
        self.assertEqual([(await self.day_figures(day))[0][HUB]["qso_typical_seconds"] for day in days],
                         [0, 0, 2400])


class UnwatchedTests(RecountCase):
    async def test_a_node_no_longer_on_the_dashboard_keeps_its_records(self):
        self.heard(qso(at(f"{DAY}T12:00:00"), 40))
        gone = "1995"
        store = TotalsStore(self.data / "totals.db")
        store.add({(DAY, gone, "qsos"): 2, (DAY, gone, "keyups"): 9})
        store.raise_lengths({(DAY, gone, 1.0, gone): 3600.0, (DAY, HUB, 2.0, gone): 60.0})
        store.close()
        self.assertEqual(self.recount()[0], 0)
        store = TotalsStore(self.data / "totals.db")
        try:
            rows = {(node, metric): value for _day, node, metric, value in store.rows(DAY, DAY) if node == gone}
            lengths = {key: seconds for key, seconds in store.lengths(DAY).items() if gone in (key[1], key[3])}
        finally:
            store.close()
        self.assertEqual(rows, {(gone, "qsos"): 2, (gone, "keyups"): 9})
        self.assertEqual(lengths, {(DAY, gone, 1.0, gone): 3600.0, (DAY, HUB, 2.0, gone): 60.0})


class ImportedDayTests(RecountCase):
    async def test_a_day_filled_by_import_archive_gains_its_hub_figures(self):
        # The repeaters' own receivers and the hub's links from them, as app_rpt logs them.
        for node, started in qso(at(f"{DAY}T12:00:00"), 40) + [(RIDGE, at(f"{DAY}T16:00:00")),
                                                               (MESA, at(f"{DAY}T16:00:30"))]:
            stamp = datetime.fromtimestamp(started, DENVER)
            self.log(node, stamp.strftime("%Y%m%d"), f"{stamp:%Y%m%d%H%M%S},RXKEY,MAIN",
                     f"{stamp + timedelta(seconds=5):%Y%m%d%H%M%S},RXUNKEY,MAIN")
            self.log(HUB, stamp.strftime("%Y%m%d"), f"{stamp + timedelta(seconds=1):%Y%m%d%H%M%S},RXKEY,{node}",
                     f"{stamp + timedelta(seconds=5):%Y%m%d%H%M%S},RXUNKEY,{node}")
        code, output = self.run_import()
        self.assertEqual(code, 0, output)
        stats, _card = await self.day_figures()
        self.assertEqual((stats[RIDGE]["keyups"], stats[HUB]["keyups"], stats[HUB]["qsos"]), (7, 0, 0))
        code, output = self.recount()
        self.assertEqual(code, 0, output)
        self.assertIn(f"{DAY} Hub: 0 key-ups, 0 kerchunks, 0 QSOs → 13 key-ups, 0 kerchunks, 2 QSOs", output)
        stats, _card = await self.day_figures()
        self.assertEqual([stats[HUB][metric] for metric in ("keyups", "qsos", "qso_longest_seconds")], [13, 2, 2400])
        self.assertEqual((stats[RIDGE]["keyups"], stats[MESA]["qsos"]), (7, 2))

    async def test_an_imported_and_recounted_day_has_the_figures_live_counting_gives(self):
        noon = at(f"{DAY}T12:00:00")
        # (who, start, seconds): a QSO with a kerchunk and an outside talker in it, then a kerchunk alone, then two
        # calls eight minutes apart with a kerchunk halfway, which are no QSO.
        talk = [(RIDGE, noon, 5), (MESA, noon + 30, 1), (OUTSIDE, noon + 60, 8), (MESA, noon + 90, 6), (MESA, noon + 900, 1),
                (RIDGE, noon + 1800, 5), (MESA, noon + 2040, 1), (RIDGE, noon + 2280, 5)]
        live_store = TotalsStore(self.data.parent / "live.db")
        self.addCleanup(live_store.close)
        live = DailyTotals(live_store, [HUB, RIDGE, MESA], [HUB], DENVER, 1.5, repeaters=[RIDGE, MESA])
        for who, started, seconds in talk:
            first, last = (datetime.fromtimestamp(when, DENVER) for when in (started, started + seconds))
            rows = [Keyup(node=HUB, source=who, desc="", started=started, ended=started + seconds).as_dict()]
            if who != OUTSIDE:
                rows.insert(0, Keyup(node=who, source=LOCAL, desc=LOCAL_DESC, started=started, ended=started + seconds).as_dict())
                self.log(who, f"{first:%Y%m%d}", f"{first:%Y%m%d%H%M%S},RXKEY,MAIN", f"{last:%Y%m%d%H%M%S},RXUNKEY,MAIN")
            self.log(HUB, f"{first:%Y%m%d}", f"{first:%Y%m%d%H%M%S},RXKEY,{who}", f"{last:%Y%m%d%H%M%S},RXUNKEY,{who}")
            live.count(rows, [{**rows[0], "hubs": [HUB], "kerchunk": seconds == 1}])
        self.assertEqual(self.run_import()[0], 0)
        self.assertEqual(self.recount()[0], 0)
        counted = live.range(DAY, DAY)["total"]
        self.assertEqual({node: (counted[node]["keyups"], counted[node]["kerchunks"]) for node in (HUB, RIDGE, MESA)},
                         {HUB: (5, 3), RIDGE: (3, 0), MESA: (1, 3)})
        self.assertEqual((counted[HUB]["qsos"], counted[HUB]["qso_typical_seconds"]), (1, 96))
        stats, _card = await self.day_figures()
        self.assertEqual({node: stats[node] for node in counted}, counted)


class UnansweredTests(RecountCase):
    """Unanswered key-ups (arakasi1/sm-elite#146): a day from before they were counted gains them here."""

    async def unanswered(self, node=HUB, day=DAY):
        stats, _card = await self.day_figures(day)
        return stats[node]["unanswered"]

    def alone(self, repeater, started):
        """A key-up on a repeater that no hub heard."""
        history = HistoryStore(self.data / "history.db")
        try:
            history.add(Keyup(node=repeater, source=LOCAL, desc=LOCAL_DESC, started=started, ended=started + 5))
        finally:
            history.close()

    async def test_a_day_from_before_they_were_counted_gains_them(self):
        noon = at(f"{DAY}T12:00:00")
        self.heard([(RIDGE, noon), (MESA, noon + 600), (RIDGE, noon + 630)])
        self.alone(MESA, noon + 3600)
        self.counted({(DAY, HUB, "keyups"): 3, (DAY, HUB, "qsos"): 1})
        self.assertIsNone(await self.unanswered())
        code, output = self.recount()
        self.assertEqual(code, 0, output)
        self.assertIn("3 key-ups, 0 kerchunks, 1 QSO → 3 key-ups, 0 kerchunks, 1 QSO, 1 unanswered", output)
        self.assertEqual([await self.unanswered(node) for node in (HUB, MESA, RIDGE)], [1, 1, 0])
        self.assertIn("Nothing to change.", self.recount()[1])

    async def test_a_day_with_none_gains_a_zero_and_only_once(self):
        noon = at(f"{DAY}T12:00:00")
        self.heard([(RIDGE, noon), (MESA, noon + 30)])
        self.assertEqual(self.recount()[0], 0)
        # As a version that knew everything but this left it.
        with contextlib.closing(sqlite3.connect(self.data / "totals.db")) as db:
            db.execute("DROP TABLE unanswered_days")
            db.commit()
        TotalsStore(self.data / "totals.db").close()
        self.assertIsNone(await self.unanswered())
        self.assertIn("1 day recounted, 1 day changed.", self.recount()[1])
        self.assertEqual(await self.unanswered(), 0)
        self.assertIn("Nothing to change.", self.recount()[1])

    async def test_a_counted_day_that_only_lost_its_lengths_says_what_changes(self):
        noon = at(f"{DAY}T12:00:00")
        self.heard([(RIDGE, noon), (MESA, noon + 30)])
        self.assertEqual(self.recount()[0], 0)
        with contextlib.closing(sqlite3.connect(self.data / "totals.db")) as db:
            db.execute("DELETE FROM qso_lengths")
            db.commit()
        self.assertIn(f"{DAY} QSO lengths, outside talkers or repeaters' QSOs change", self.recount()[1])

    async def test_one_just_before_midnight_counts_on_its_day_unless_answered_after_it(self):
        self.heard([(RIDGE, at(f"{DAY}T23:59:00"))])
        self.heard([(RIDGE, at("2026-12-03T23:59:00")), (MESA, at("2026-12-04T00:01:00"))])
        self.assertEqual(self.recount("..2026-12-04")[0], 0)
        self.assertEqual([await self.unanswered(day=day) for day in (DAY, "2026-12-03", "2026-12-04")], [1, 0, 0])

    async def test_a_day_left_as_stored_stays_not_counted(self):
        self.heard([(RIDGE, at("2026-12-01T12:00:00"))])
        self.counted({(DAY, HUB, "keyups"): 4})
        self.assertEqual(self.recount(f"..{DAY}")[0], 0)
        self.assertIsNone(await self.unanswered())


class MomentTests(RecountCase):
    """Timeline marks (arakasi1/sm-elite#236): the recount fills in each recounted day's no-replies and kerchunks."""

    async def reply(self, query):
        """``GET /api/stats`` from an app built on the data folder."""
        settings = load_settings(self.config)
        history = HistoryStore(settings.data_dir / "history.db")
        store = TotalsStore(settings.data_dir / "totals.db")
        try:
            app = web.Application()
            app["engine"] = Engine(settings, auth=None, directory=None, history=history, totals=store)
            app.router.add_get("/api/stats", stats_page)
            async with TestClient(TestServer(app)) as client:
                response = await client.get(f"/api/stats?{query}")
                body = await response.json()
                self.assertEqual(response.status, 200, body)
                return body
        finally:
            history.close()
            store.close()

    async def marks(self, day=DAY):
        return [(item["at"], item["node"], item["kind"]) for item in (await self.reply(f"period=day&day={day}"))["moments"][HUB]]

    def stored(self, day=DAY):
        store = TotalsStore(self.data / "totals.db")
        try:
            return store.day_moments(day)
        finally:
            store.close()

    def talk(self):
        """(who, start, seconds) on the hub, in Last heard as polling stores it: a no-reply, a call answered, a kerchunk
        on the hub, an outside caller nobody answered, and a kerchunk on a repeater no hub heard."""
        noon = at(f"{DAY}T12:00:00")
        talk = [(RIDGE, noon, 5), (MESA, noon + 3600, 5), (RIDGE, noon + 3630, 5), (MESA, noon + 7200, 1),
                (OUTSIDE, noon + 9000, 8)]
        history = HistoryStore(self.data / "history.db")
        try:
            for who, started, seconds in talk:
                if who != OUTSIDE:
                    history.add(Keyup(node=who, source=LOCAL, desc=LOCAL_DESC, started=started, ended=started + seconds))
                history.add(Keyup(node=HUB, source=who, desc="", started=started, ended=started + seconds))
            alone = noon + 10800
            history.add(Keyup(node=RIDGE, source=LOCAL, desc=LOCAL_DESC, started=alone, ended=alone + 1))
        finally:
            history.close()
        return talk + [(RIDGE, alone, 1, ())]

    async def test_a_recount_fills_in_the_marks_live_counting_stores(self):
        live_store = TotalsStore(self.data.parent / "live.db")
        self.addCleanup(live_store.close)
        live = DailyTotals(live_store, [HUB, RIDGE, MESA], [HUB], DENVER, 1.5, repeaters=[RIDGE, MESA])
        for who, started, seconds, *hubs in self.talk():
            rows = [Keyup(node=HUB, source=who, desc="", started=started, ended=started + seconds).as_dict()]
            if who != OUTSIDE:
                rows.insert(0, Keyup(node=who, source=LOCAL, desc=LOCAL_DESC, started=started, ended=started + seconds).as_dict())
            hubs = hubs[0] if hubs else [HUB]
            live.count(rows, [{**rows[0], "hubs": list(hubs), "kerchunk": seconds == 1}])
        code, output = self.recount()
        self.assertEqual(code, 0, output)
        self.assertEqual(self.stored(), live_store.day_moments(DAY))
        self.assertEqual(await self.marks(), [(f"{DAY}T12:00:00-07:00", RIDGE, "no_reply"),
                                              (f"{DAY}T14:00:00-07:00", MESA, "kerchunk"),
                                              (f"{DAY}T14:30:00-07:00", OUTSIDE, "no_reply")])


    async def test_recounting_twice_leaves_the_same_marks_and_nothing_to_change(self):
        self.talk()
        self.assertEqual(self.recount()[0], 0)
        first = await self.marks()
        code, output = self.recount()
        self.assertEqual(code, 0, output)
        self.assertIn("1 day recounted, 0 days changed.", output)
        self.assertIn("Nothing changed.", output)
        self.assertEqual(await self.marks(), first)
        self.assertEqual(len(first), 3)

    async def test_a_day_whose_figures_match_but_whose_marks_differ_changes(self):
        self.talk()
        self.assertEqual(self.recount()[0], 0)
        first = await self.marks()
        with contextlib.closing(sqlite3.connect(self.data / "totals.db")) as db:
            db.execute("DELETE FROM moments WHERE kind = 'kerchunk' AND hub != ''")
            db.execute("UPDATE moments SET at = at + 60 WHERE node = ?", (OUTSIDE,))
            db.commit()
        code, output = self.recount()
        self.assertEqual(code, 0, output)
        self.assertIn(f"{DAY} timeline marks: 2 no-replies, 1 kerchunk → 2 no-replies, 2 kerchunks", output)
        self.assertIn("1 day recounted, 1 day changed.", output)
        self.assertEqual(await self.marks(), first)
        with contextlib.closing(sqlite3.connect(self.data / "totals.db")) as db:
            db.execute("UPDATE moments SET at = at + 60 WHERE node = ?", (OUTSIDE,))
            db.commit()
        self.assertIn(f"{DAY} timeline marks: 2 no-replies, 2 kerchunks, at other times or from other nodes",
                      self.recount()[1])
        self.assertEqual(await self.marks(), first)
        self.assertIn("Nothing to change.", self.recount()[1])

    async def test_a_day_counted_before_marks_were_kept_gains_them(self):
        self.talk()
        self.assertEqual(self.recount()[0], 0)
        # As a version that counted the day before moments were kept left it: the same figures, no marks.
        with contextlib.closing(sqlite3.connect(self.data / "totals.db")) as db:
            db.execute("DELETE FROM moments")
            db.execute("DELETE FROM moment_days")
            db.commit()
        self.assertEqual(await self.marks(), [])
        code, output = self.recount()
        self.assertEqual(code, 0, output)
        self.assertIn(f"{DAY} timeline marks: none kept → 2 no-replies, 2 kerchunks", output)
        self.assertEqual(len(await self.marks()), 3)
        self.assertIn("Nothing to change.", self.recount()[1])

    async def test_a_day_with_none_is_still_counted_with_marks(self):
        self.heard(qso(at(f"{DAY}T12:00:00"), 40))
        self.assertEqual(self.recount()[0], 0)
        # As a version that counted everything but the marks left it: the figures match, and there are none.
        with contextlib.closing(sqlite3.connect(self.data / "totals.db")) as db:
            db.execute("DELETE FROM moment_days")
            db.commit()
        self.assertIsNone((await self.reply(f"period=day&day={DAY}"))["detail_from"])
        code, output = self.recount()
        self.assertEqual(code, 0, output)
        self.assertIn(f"{DAY} timeline marks: none kept → 0 no-replies, 0 kerchunks", output)
        self.assertIn("1 day recounted, 1 day changed.", output)
        body = await self.reply(f"period=day&day={DAY}")
        self.assertEqual((body["moments"], body["detail_from"]), ({HUB: []}, DAY))
        self.assertIn("Nothing to change.", self.recount()[1])

    async def test_detail_from_moves_back_to_the_first_day_recounted(self):
        self.heard(qso(at("2026-12-01T12:00:00"), 40))
        self.heard(qso(at(f"{DAY}T12:00:00"), 40))
        # Live counting began later: its first day is where the detail starts.
        live = DailyTotals(TotalsStore(self.data / "totals.db"), [HUB, RIDGE, MESA], [HUB], DENVER, 1.5,
                           repeaters=[RIDGE, MESA])
        started = at("2026-12-05T12:00:00")
        item = Keyup(node=RIDGE, source=LOCAL, desc=LOCAL_DESC, started=started, ended=started + 5).as_dict()
        live.count([item], [{**item, "hubs": [HUB], "kerchunk": False}])
        live.store.close()
        self.assertEqual((await self.reply("period=month&day=2026-12-05"))["detail_from"], "2026-12-05")
        self.assertEqual(self.recount(f"{DAY}..{DAY}")[0], 0)
        self.assertEqual((await self.reply("period=month&day=2026-12-05"))["detail_from"], DAY)
        self.assertEqual(self.recount("..2026-12-04")[0], 0)
        self.assertEqual((await self.reply("period=month&day=2026-12-05"))["detail_from"], "2026-12-01")

    async def test_the_dry_run_says_the_marks_will_be_written_and_writes_nothing(self):
        self.talk()
        self.counted({(DAY, HUB, "qsos"): 1})
        before = (self.data / "totals.db").read_bytes()
        code, output = self.recount("--dry-run")
        self.assertEqual(code, 0, output)
        self.assertIn("Recount of QSOs, hub figures and timeline marks from Last heard:", output)
        self.assertIn("timeline marks: none kept → 2 no-replies, 2 kerchunks", output)
        self.assertIn("Dry run: nothing written.", output)
        self.assertEqual((self.data / "totals.db").read_bytes(), before)

    async def test_a_hub_no_longer_on_the_dashboard_keeps_its_marks(self):
        self.talk()
        gone = ("2026-12-02", at(f"{DAY}T13:00:00"), "1995", RIDGE, "no_reply")
        store = TotalsStore(self.data / "totals.db")
        store.change_moments({gone: 1})
        store.close()
        self.assertEqual(self.recount()[0], 0)
        self.assertIn(gone, self.stored())
        self.assertIn("Nothing to change.", self.recount()[1])


class NoHubsTests(RecountCase):
    nodes = NETWORK_NODES[NETWORK_NODES.index(f"[{RIDGE}]"):]

    async def test_a_site_with_repeaters_and_no_hubs_gains_the_repeaters_unanswered(self):
        history = HistoryStore(self.data / "history.db")
        history.add(Keyup(node=RIDGE, source=LOCAL, desc=LOCAL_DESC, started=at(f"{DAY}T12:00:00"),
                          ended=at(f"{DAY}T12:00:05")))
        history.close()
        self.counted({(DAY, RIDGE, "keyups"): 1})
        code, output = self.recount()
        self.assertEqual(code, 0, output)
        self.assertIn(f"{DAY} Ridge Hill: 1 unanswered in no hub", output)
        stats, _card = await self.day_figures()
        self.assertEqual((stats[RIDGE]["keyups"], stats[RIDGE]["unanswered"]), (1, 1))


class SharedLabelTests(RecountCase):
    nodes = NETWORK_NODES.replace("label = Ridge Hill", "label = Ridge Hill\nfrequency = 146.940").replace(
        "label = Mesa Peak", "label = Ridge Hill\nfrequency = 444.750")

    async def test_repeaters_with_the_same_label_are_told_apart(self):
        history = HistoryStore(self.data / "history.db")
        for hour, repeater in ((12, RIDGE), (13, MESA), (14, MESA)):
            started = at(f"{DAY}T{hour}:00:00")
            history.add(Keyup(node=repeater, source=LOCAL, desc=LOCAL_DESC, started=started, ended=started + 5))
        history.close()
        self.counted({(DAY, RIDGE, "keyups"): 1, (DAY, MESA, "keyups"): 2})
        code, output = self.recount()
        self.assertEqual(code, 0, output)
        self.assertIn("Ridge Hill .94: 1 unanswered in no hub; Ridge Hill .75: 2 unanswered in no hub", output)
