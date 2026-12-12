"""import-archive --tx (fork feature, arakasi1/sm-elite#90): each node's transmitter time from the activity logs,
checked through the command line and what an app built on the data folder serves."""

import contextlib
import io
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

from smelite.__main__ import main
from smelite.totals import TotalsStore
from test_import_archive import HUB, MESA, STOCK_NODES, HistoryImportCase, ImportCase


class TxCase(ImportCase):
    """The hub demo's made-up nodes; ``--tx`` runs through the command line."""

    def command(self, *argv):
        """Run ``import-archive`` with ``argv`` as given (the folder anywhere); its exit code and what it printed."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = main(["import-archive", *argv, "--config", str(self.config)])
            except SystemExit as exc:  # argparse refusing an option
                code = exc.code
        return code, out.getvalue() + err.getvalue()

    def stored(self, amounts):
        """Daily totals already in the store, as the service would have counted them."""
        store = TotalsStore(self.data / "totals.db")
        try:
            store.add(amounts)
        finally:
            store.close()

    def stored_tx(self):
        """Every (day, node, seconds) of transmitter time in the store."""
        store = TotalsStore(self.data / "totals.db")
        try:
            return [(day, node, value) for day, node, metric, value in store.rows("", "9999-12-31")
                    if metric == "tx_seconds"]
        finally:
            store.close()

    async def tx(self, node, first, last):
        """``node``'s served transmitter seconds for each day from ``first`` to ``last``."""
        body = await self.totals(first, last)
        return [period["nodes"][node]["tx_seconds"] for period in body["periods"]]


class TxTimeTests(TxCase):
    async def test_days_without_transmitter_time_are_filled_and_a_stored_day_keeps_its_figure(self):
        for day in ("20261202", "20261203", "20261204"):
            self.log(MESA, day,
                     f"{day}090000,TXKEY,MAIN", f"{day}090030,TXUNKEY,MAIN",
                     f"{day}100000,TXKEY,MAIN", f"{day}100010,TXUNKEY,MAIN",
                     # The transmitter keyed toward a link: not the node's own transmitter.
                     f"{day}110000,TXKEY,{HUB}", f"{day}110100,TXUNKEY,{HUB}")
        self.stored({("2026-12-03", MESA, "tx_seconds"): 123.0})
        code, output = self.run_import("--tx")
        self.assertEqual(code, 0, output)
        self.assertEqual(await self.tx(MESA, "2026-12-02", "2026-12-04"), [40.0, 123.0, 40.0])

    async def test_today_is_left_to_the_service(self):
        today = datetime.now(ZoneInfo("America/Denver"))
        stamp = today.strftime("%Y%m%d")
        self.log(MESA, stamp, f"{stamp}000000,TXKEY,MAIN", f"{stamp}000030,TXUNKEY,MAIN")
        code, output = self.run_import("--tx")
        self.assertEqual(code, 0, output)
        self.assertIn(f"{MESA}: 1 day left alone: today, which the service counts.", output)
        self.assertEqual(self.stored_tx(), [])

    async def test_the_map_counts_a_renumbered_nodes_old_days_under_its_new_number(self):
        # Until 2026-12-03 Mesa Peak was 1980; from 2026-12-04 1980 is someone else's node.
        for day in ("20261202", "20261203", "20261204"):
            self.log("1980", day, f"{day}090000,TXKEY,MAIN", f"{day}090020,TXUNKEY,MAIN")
        code, output = self.run_import("--tx", "--map", f"1980={MESA},..2026-12-03")
        self.assertEqual(code, 0, output)
        self.assertEqual(await self.tx(MESA, "2026-12-02", "2026-12-04"), [20.0, 20.0, 0])
        self.assertIn("Not on this dashboard, so left out: 1980 (1 key-up).", output)

    async def test_keys_still_open_at_a_restart_or_where_the_logs_end_are_left_out_and_counted(self):
        self.log(MESA, "20261202",
                 "20261202090000,TXKEY,MAIN",
                 "20261202090100,STARTUP",
                 "20261202090200,TXKEY,MAIN",
                 "20261202090205,TXKEY,MAIN",
                 "20261202090210,TXUNKEY,MAIN",
                 "20261202090300,TXUNKEY,MAIN",
                 "20261202235900,TXKEY,MAIN")
        code, output = self.run_import("--tx")
        self.assertEqual(code, 0, output)
        self.assertIn("1 key-up cut off by a restart (STARTUP), 1 key-up still open where the logs end, "
                      "1 key-up repeated before an unkey, 1 unkey with no key-up", output)
        self.assertEqual(await self.tx(MESA, "2026-12-02", "2026-12-02"), [10.0])

    async def test_a_key_over_midnight_counts_whole_on_the_day_it_started(self):
        self.log(MESA, "20261202", "20261202235950,TXKEY,MAIN")
        self.log(MESA, "20261203", "20261203000010,TXUNKEY,MAIN")
        self.assertEqual(self.run_import("--tx")[0], 0)
        self.assertEqual(await self.tx(MESA, "2026-12-02", "2026-12-03"), [20.0, 0])

    async def test_nodes_the_dashboard_doesnt_watch_are_left_out(self):
        for node in ("1980", MESA):
            self.log(node, "20261202", "20261202090000,TXKEY,MAIN", "20261202090020,TXUNKEY,MAIN")
        code, output = self.run_import("--tx")
        self.assertEqual(code, 0, output)
        self.assertIn("Not on this dashboard, so left out: 1980 (1 key-up).", output)
        self.assertEqual(self.stored_tx(), [("2026-12-02", MESA, 20.0)])

    async def test_the_days_given_narrow_it(self):
        for day in ("20261202", "20261203", "20261204"):
            self.log(MESA, day, f"{day}090000,TXKEY,MAIN", f"{day}090020,TXUNKEY,MAIN")
        code, output = self.run_import("--tx", "2026-12-03..2026-12-03")
        self.assertEqual(code, 0, output)
        self.assertIn(f"{MESA}: 2 days left alone: outside 2026-12-03..2026-12-03.", output)
        self.assertEqual(await self.tx(MESA, "2026-12-02", "2026-12-04"), [0, 20.0, 0])

    async def test_the_folder_goes_before_or_after_the_flag(self):
        self.log(MESA, "20261202", "20261202090000,TXKEY,MAIN", "20261202090020,TXUNKEY,MAIN")
        self.log(MESA, "20261203", "20261203090000,TXKEY,MAIN", "20261203090020,TXUNKEY,MAIN")
        for argv in ([str(self.archive), "--tx"], ["--tx", str(self.archive)],
                     [str(self.archive), "--tx", "2026-12-02.."], ["--tx", "2026-12-02..", str(self.archive)]):
            with self.subTest(argv=argv):
                code, output = self.command(*argv, "--dry-run")
                self.assertEqual(code, 0, output)
                self.assertIn(f"{MESA}: 2026-12-02 to 2026-12-03 (2 days): 0:00:40", output)

    async def test_a_dry_run_reports_each_node_and_day_and_writes_nothing(self):
        self.log(MESA, "20261202",
                 "20261202090000,TXKEY,MAIN", "20261202090030,TXUNKEY,MAIN",
                 "20261202100000,TXKEY,MAIN", "20261202100010,TXUNKEY,MAIN")
        code, output = self.run_import("--tx", "--dry-run")
        self.assertEqual(code, 0, output)
        self.assertIn(f"Transmitter time:\n  {MESA}: 2026-12-02 to 2026-12-02 (1 day): 0:00:40\n"
                      "    2026-12-02: 0:00:40 (2 key-ups)\n", output)
        self.assertIn("Dry run: nothing written.", output)
        self.assertFalse((self.data / "totals.db").exists())

    async def test_a_dry_run_leaves_the_stored_totals_as_they_are(self):
        # Beside the running service: the file isn't opened for writing, chmodded or given new tables.
        self.log(MESA, "20261202", "20261202090000,TXKEY,MAIN", "20261202090020,TXUNKEY,MAIN")
        self.stored({("2026-12-02", MESA, "keyups"): 3})
        path = self.data / "totals.db"
        path.chmod(0o640)

        def snapshot():
            status = path.stat()
            return path.read_bytes(), status.st_mtime_ns, status.st_mode

        before = snapshot()
        code, output = self.run_import("--tx", "--dry-run")
        self.assertEqual(code, 0, output)
        self.assertIn(f"{MESA}: 2026-12-02 to 2026-12-02 (1 day): 0:00:20", output)
        self.assertEqual(snapshot(), before)

    async def test_a_totals_store_from_an_older_version_is_refused_with_a_clear_message(self):
        # Daily totals as an old version left them: no airtime or qso_lengths table, which the service adds.
        self.log(MESA, "20261202", "20261202090000,TXKEY,MAIN", "20261202090020,TXUNKEY,MAIN")
        path = self.data / "totals.db"
        self.data.mkdir(exist_ok=True)
        db = sqlite3.connect(path)
        db.execute("CREATE TABLE daily (day TEXT NOT NULL, node TEXT NOT NULL, metric TEXT NOT NULL,"
                   " value REAL NOT NULL DEFAULT 0, PRIMARY KEY (day, node, metric))")
        db.execute("INSERT INTO daily VALUES ('2026-12-01', ?, 'keyups', 3)", (MESA,))
        db.commit()
        db.close()
        before = path.read_bytes()
        for options in (("--dry-run",), ()):
            with self.subTest(options=options):
                code, output = self.run_import("--tx", *options)
                self.assertEqual(code, 1, output)
                self.assertIn("totals.db is from an older version: start the service once to bring it up to date",
                              output)
                self.assertNotIn("Traceback", output)
                self.assertEqual(path.read_bytes(), before)

    async def test_running_it_again_changes_nothing(self):
        self.log(MESA, "20261202", "20261202090000,TXKEY,MAIN", "20261202090020,TXUNKEY,MAIN")
        self.assertEqual(self.run_import("--tx")[0], 0)
        code, output = self.run_import("--tx")
        self.assertEqual(code, 0, output)
        self.assertIn(f"Transmitter time:\n  {MESA}: 1 day left alone: transmitter time already stored.\n", output)
        self.assertEqual(self.stored_tx(), [("2026-12-02", MESA, 20.0)])


class OnlyTxTests(TxCase, HistoryImportCase):
    """With connection history on, so every other payload would have something to write."""

    async def test_only_transmitter_time_is_written(self):
        self.log(HUB, "20261202",
                 "20261202090000,LINK,1981",
                 "20261202090010,RXKEY,1981", "20261202090020,RXUNKEY,1981",
                 "20261202090100,LINKDISC,1981",
                 "20261202090200,RXKEY,MAIN", "20261202090205,RXUNKEY,MAIN",
                 "20261202090200,TXKEY,MAIN", "20261202090230,TXUNKEY,MAIN")
        code, output = self.run_import("--tx")
        self.assertEqual(code, 0, output)
        served = await self.served()
        self.assertEqual((served["heard"]["items"], served["sessions"]["items"]), ([], []))
        self.assertEqual(served["totals"]["total"][HUB]["keyups"], 0)
        self.assertEqual(served["totals"]["total"][HUB]["tx_seconds"], 30.0)
        self.read_allowlists.assert_not_called()
        self.assertNotIn("Daily totals:", output)


class StockSiteTxTests(TxCase):
    nodes = STOCK_NODES

    async def test_a_site_without_roles_fills_it_the_same_way(self):
        self.log("1998", "20261202", "20261202090000,TXKEY,MAIN", "20261202090020,TXUNKEY,MAIN")
        code, output = self.run_import("--tx")
        self.assertEqual(code, 0, output)
        self.assertEqual(await self.tx("1998", "2026-12-02", "2026-12-02"), [20.0])
