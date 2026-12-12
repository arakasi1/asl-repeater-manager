"""import-archive --window (fork feature, arakasi1/sm-elite#91): a time window filled from the activity logs, part of
a day included, skipping what the stores already hold; checked through the command line and what an app built on the
data folder serves."""

import contextlib
import io
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from smelite.__main__ import main
from smelite.history import LOCAL, LOCAL_DESC, HistoryStore, Keyup
from smelite.sessions import SessionStore
from smelite.totals import TotalsStore
from test_import_archive import HUB, NET, OUTSIDER, RIDGE, STOCK_NODES, HistoryImportCase, at, heard_rows


class WindowCase(HistoryImportCase):
    """The hub demo's made-up nodes, connection history and Last heard on; ``--window`` runs through the command
    line."""

    def heard_stored(self, *keyups):
        """Last heard rows already in the store, as the service recorded them live (fractions of a second)."""
        history = HistoryStore(self.data / "history.db")
        try:
            for keyup in keyups:
                history.add(keyup)
        finally:
            history.close()

    def session_stored(self, node, remote, cls, direction, connected, disconnected=None):
        """A session already in the store, as the service recorded it live (open when ``disconnected`` is None)."""
        store = SessionStore(self.data / "sessions.db")
        try:
            live = store.insert(node, remote, "", "192.0.2.1", cls, direction, connected, connected)
            if disconnected is not None:
                store.close_session(live, disconnected)
        finally:
            store.close()

    def totals_stored(self, amounts):
        """Daily totals already in the store, as the service counted them."""
        store = TotalsStore(self.data / "totals.db")
        try:
            store.add(amounts)
        finally:
            store.close()

    async def heard(self):
        """Each served Last heard row as (node, source, started, ended), oldest first."""
        items = (await self.served())["heard"]["items"]
        return sorted((item["node"], item["source"], item["started"], item["ended"]) for item in items)


class HeardWindowTests(WindowCase):
    async def test_a_window_over_the_morning_adds_its_key_ups_and_nothing_after_them(self):
        # Recording began at midday: the service holds the afternoon.
        self.heard_stored(Keyup(node=RIDGE, source=LOCAL, desc=LOCAL_DESC, started=at("20261202130000") + 0.4,
                                ended=at("20261202130010") + 0.2))
        self.log(RIDGE, "20261202",
                 "20261202090000,RXKEY,MAIN", "20261202090010,RXUNKEY,MAIN",
                 "20261202113000,RXKEY,MAIN", "20261202113005,RXUNKEY,MAIN",
                 # After the window: left alone, whether the store holds it or not.
                 "20261202123000,RXKEY,MAIN", "20261202123004,RXUNKEY,MAIN",
                 "20261202130000,RXKEY,MAIN", "20261202130010,RXUNKEY,MAIN")
        code, output = self.run_import("--window", "2026-12-02..2026-12-02T12:00")
        self.assertEqual(code, 0, output)
        self.assertEqual(await self.heard(), [
            (RIDGE, LOCAL, at("20261202090000"), at("20261202090010")),
            (RIDGE, LOCAL, at("20261202113000"), at("20261202113005")),
            (RIDGE, LOCAL, at("20261202130000") + 0.4, at("20261202130010") + 0.2),
        ])

    async def test_a_window_over_the_stored_rows_adds_no_duplicates_and_counts_them(self):
        self.heard_stored(
            # A link's logged RXKEY trails the live row's start by seconds; the ends agree.
            Keyup(node=HUB, source=OUTSIDER, desc="", started=at("20261202120000") - 5.3,
                  ended=at("20261202120020") + 0.4),
            # Own receiver: the log's whole seconds against live fractions.
            Keyup(node=HUB, source=LOCAL, desc=LOCAL_DESC, started=at("20261202121000") + 0.7,
                  ended=at("20261202121005") + 0.6),
            # Started live just after the window's end; the log's copy starts just inside it.
            Keyup(node=HUB, source=LOCAL, desc=LOCAL_DESC, started=at("20261202130000") + 0.9,
                  ended=at("20261202130004") + 0.8))
        self.log(HUB, "20261202",
                 f"20261202110000,LINK,{OUTSIDER}",
                 f"20261202115000,RXKEY,{OUTSIDER}", f"20261202115010,RXUNKEY,{OUTSIDER}",
                 f"20261202120000,RXKEY,{OUTSIDER}", f"20261202120020,RXUNKEY,{OUTSIDER}",
                 "20261202121000,RXKEY,MAIN", "20261202121005,RXUNKEY,MAIN",
                 "20261202125959,RXKEY,MAIN", "20261202130004,RXUNKEY,MAIN",
                 f"20261202140000,LINKDISC,{OUTSIDER}")
        code, output = self.run_import("--window", "2026-12-02T11:00..2026-12-02T13:00")
        self.assertEqual(code, 0, output)
        self.assertEqual(await self.heard(), [
            (HUB, OUTSIDER, at("20261202115000"), at("20261202115010")),
            (HUB, OUTSIDER, at("20261202120000") - 5.3, at("20261202120020") + 0.4),
            (HUB, LOCAL, at("20261202121000") + 0.7, at("20261202121005") + 0.6),
            (HUB, LOCAL, at("20261202130000") + 0.9, at("20261202130004") + 0.8),
        ])
        self.assertIn(f"Last heard:\n  {HUB}:\n    2026-12-02: 1 key-up (1 from links); 3 key-ups already stored,"
                      " left alone\n", output)

    async def test_a_stored_row_within_two_seconds_of_a_short_key_up_is_the_same_one(self):
        self.heard_stored(
            # Whole seconds collapse a short key-up to 09:00:00, just before the live row.
            Keyup(node=RIDGE, source=LOCAL, desc=LOCAL_DESC, started=at("20261202090000") + 0.4,
                  ended=at("20261202090000") + 0.9),
            # Over 2 seconds after the logged key-up at 10:00:00 to 10:00:01 ends: another transmission.
            Keyup(node=RIDGE, source=LOCAL, desc=LOCAL_DESC, started=at("20261202100003") + 0.2,
                  ended=at("20261202100004") + 0.5))
        self.log(RIDGE, "20261202", "20261202090000,RXKEY,MAIN", "20261202090000,RXUNKEY,MAIN",
                 "20261202100000,RXKEY,MAIN", "20261202100001,RXUNKEY,MAIN")
        code, output = self.run_import("--window", "2026-12-02..2026-12-02")
        self.assertEqual(code, 0, output)
        self.assertEqual([row[2] for row in await self.heard()], [
            at("20261202090000") + 0.4, at("20261202100000"), at("20261202100003") + 0.2,
        ])


class SessionWindowTests(WindowCase):
    async def test_a_window_before_connection_history_began_adds_those_sessions_and_their_counts(self):
        # Recording began at 10:00 on the 3rd. The hub's link to Ridge Hill had been up since the 1st, so its live
        # session dates back across the window; it's still open, and covers the logs' copy.
        self.session_stored(HUB, RIDGE, "club", "IN", at("20261201080000"))
        self.session_stored(HUB, OUTSIDER, "visitor", "IN", at("20261203100500"), at("20261203101000"))
        self.totals_stored({("2026-12-03", HUB, "sessions_visitor"): 1, ("2026-12-03", HUB, "sessions_club"): 1})
        self.log(HUB, "20261203",
                 "20261203000000,STARTUP",
                 f"20261203080000,LINK,{OUTSIDER}", f"20261203081000,LINKDISC,{OUTSIDER}",
                 f"20261203090000,LINKTRX,{NET}", f"20261203091000,LINKDISC,{NET}",
                 f"20261203100500,LINK,{OUTSIDER}", f"20261203101000,LINKDISC,{OUTSIDER}")
        self.log(HUB, "20261202",
                 f"20261202080000,LINK,{RIDGE}",
                 # The restart on the 3rd ends it in the logs; live, it's the same link.
                 f"20261202090000,LINK,{OUTSIDER}", f"20261202091000,LINKDISC,{OUTSIDER}")
        code, output = self.run_import("--window", "2026-12-02..2026-12-03T10:00")
        self.assertEqual(code, 0, output)
        self.assertEqual(await self.sessions(), sorted([
            (HUB, RIDGE, "club", "IN", at("20261201080000"), None),
            (HUB, OUTSIDER, "visitor", "IN", at("20261202090000"), at("20261202091000")),
            (HUB, OUTSIDER, "visitor", "IN", at("20261203080000"), at("20261203081000")),
            (HUB, NET, "linked", "OUT", at("20261203090000"), at("20261203091000")),
            (HUB, OUTSIDER, "visitor", "IN", at("20261203100500"), at("20261203101000")),
        ]))
        hub = (await self.served("2026-12-03"))["totals"]["total"][HUB]
        self.assertEqual((hub.get("sessions_visitor"), hub.get("sessions_linked"), hub.get("sessions_club")),
                         (2, 1, 1))
        self.assertIn(f"Connection history:\n  {HUB}:\n"
                      "    2026-12-02: 1 session (1 visitor); 1 session already stored, left alone\n"
                      "    2026-12-03: 2 sessions (1 linked, 1 visitor)\n"
                      f"  {HUB}: 1 session outside the window, left alone.\n", output)
        self.assertIn("Next: run import-archive --recount 2026-12-02..2026-12-03 for the hub figures, QSOs and nets"
                      " on those days.", output)


class TotalsWindowTests(WindowCase):
    async def test_daily_key_up_totals_are_left_alone_on_every_day(self):
        # Live counting covered the 3rd; the 2nd has no totals, but a window may cover only part of a day.
        self.totals_stored({("2026-12-03", RIDGE, "keyups"): 4, ("2026-12-03", RIDGE, "kerchunks"): 1,
                            ("2026-12-03", RIDGE, "talk_seconds"): 30.0})
        for day in ("20261202", "20261203"):
            self.log(RIDGE, day, f"{day}090000,RXKEY,MAIN", f"{day}090001,RXUNKEY,MAIN",
                     f"{day}091000,RXKEY,MAIN", f"{day}091020,RXUNKEY,MAIN")
        code, output = self.run_import("--window", "2026-12-02..2026-12-03")
        self.assertEqual(code, 0, output)
        body = await self.totals("2026-12-02", "2026-12-03")
        self.assertEqual([(day["nodes"][RIDGE]["keyups"], day["nodes"][RIDGE]["kerchunks"],
                           day["nodes"][RIDGE]["talk_seconds"]) for day in body["periods"]],
                         [(0, 0, 0), (4, 1, 30.0)])
        self.assertEqual(len(await self.heard()), 4)
        self.assertIn("Daily totals: key-ups, kerchunks and talk time left alone on every day", output)
        self.assertNotIn("Daily totals:\n", output)


class ChecksWindowTests(WindowCase):
    async def test_today_is_never_filled_and_the_report_says_the_window_was_cut_short(self):
        today = datetime.now(ZoneInfo("America/Denver")).date()
        yesterday = today - timedelta(days=1)
        for day in (yesterday, today):
            stamp = day.strftime("%Y%m%d")
            self.log(RIDGE, stamp, f"{stamp}000000,RXKEY,MAIN", f"{stamp}000005,RXUNKEY,MAIN")
        code, output = self.run_import("--window", f"{yesterday.isoformat()}..")
        self.assertEqual(code, 0, output)
        self.assertEqual([row[2] for row in await self.heard()], [at(f"{yesterday.strftime('%Y%m%d')}000000")])
        self.assertIn(f"{RIDGE}: 1 key-up today, left to the service.", output)
        self.assertIn(f"Window: {yesterday.isoformat()} 00:00 to today.\n"
                      f"  Cut short at the start of today ({today.isoformat()} 00:00): today is left to the service.",
                      output)

    async def test_a_window_of_only_today_adds_nothing(self):
        today = datetime.now(ZoneInfo("America/Denver")).date()
        stamp = today.strftime("%Y%m%d")
        self.log(RIDGE, stamp, f"{stamp}000000,RXKEY,MAIN", f"{stamp}000005,RXUNKEY,MAIN")
        code, output = self.run_import("--window", f"{today.isoformat()}..{today.isoformat()}")
        self.assertEqual(code, 0, output)
        self.assertEqual(await self.heard(), [])
        self.assertIn(f"{RIDGE}: 1 key-up today, left to the service.", output)
        self.assertIn(f"Window: {today.isoformat()} 00:00 to {(today + timedelta(days=1)).isoformat()} 00:00.\n"
                      f"  Cut short at the start of today ({today.isoformat()} 00:00)", output)
        self.assertNotIn("Next:", output)

    def busy_day(self):
        """A day of logs on the hub with something for each payload, same-second ones included."""
        self.log(HUB, "20261202",
                 f"20261202080000,LINK,{OUTSIDER}",
                 f"20261202080100,RXKEY,{OUTSIDER}", f"20261202080110,RXUNKEY,{OUTSIDER}",
                 f"20261202080200,RXKEY,{OUTSIDER}", f"20261202080200,RXUNKEY,{OUTSIDER}",
                 f"20261202081000,LINKDISC,{OUTSIDER}",
                 # A link that connects and ends in the same second.
                 f"20261202082000,LINK,{NET}", f"20261202082000,LINKDISC,{NET}",
                 "20261202090000,RXKEY,MAIN", "20261202090000,RXUNKEY,MAIN",
                 "20261202091000,RXKEY,MAIN", "20261202091004,RXUNKEY,MAIN")

    async def test_a_dry_run_on_a_fresh_data_folder_creates_nothing(self):
        self.busy_day()
        code, output = self.run_import("--window", "2026-12-02..2026-12-02", "--dry-run")
        self.assertEqual(code, 0, output)
        self.assertIn(f"Connection history:\n  {HUB}:\n    2026-12-02: 2 sessions (2 visitor)\n", output)
        self.assertIn(f"Last heard:\n  {HUB}:\n    2026-12-02: 4 key-ups (2 from its own receiver, 2 from links)\n",
                      output)
        self.assertIn("Dry run: nothing written.", output)
        self.assertFalse(self.data.exists() and any(self.data.iterdir()))

    async def test_a_dry_run_leaves_the_stores_as_they_are(self):
        # Beside the running service: no file is opened for writing, chmodded or given new tables.
        self.busy_day()
        self.heard_stored(Keyup(node=RIDGE, source=LOCAL, desc=LOCAL_DESC, started=at("20261202130000"),
                                ended=at("20261202130005")))
        self.session_stored(HUB, RIDGE, "club", "IN", at("20261201080000"))
        self.totals_stored({("2026-12-02", HUB, "keyups"): 3})
        paths = [self.data / name for name in ("history.db", "sessions.db", "totals.db")]
        for path in paths:
            path.chmod(0o640)

        def snapshot():
            return [(path.read_bytes(), path.stat().st_mtime_ns, path.stat().st_mode) for path in paths]

        before = snapshot()
        code, output = self.run_import("--window", "2026-12-02..2026-12-02", "--dry-run")
        self.assertEqual(code, 0, output)
        self.assertIn("2026-12-02: 4 key-ups (2 from its own receiver, 2 from links)", output)
        self.assertEqual(snapshot(), before)
        self.assertEqual(sorted(path.name for path in self.data.iterdir()), ["history.db", "sessions.db", "totals.db"])

    async def test_running_it_again_changes_nothing(self):
        self.busy_day()
        self.assertEqual(self.run_import("--window", "2026-12-02..2026-12-02")[0], 0)
        before = await self.served()
        self.assertEqual((len(before["sessions"]["items"]), len(before["heard"]["items"])), (2, 4))
        code, output = self.run_import("--window", "2026-12-02..2026-12-02")
        self.assertEqual(code, 0, output)
        self.assertEqual(await self.served(), before)
        self.assertIn(f"Connection history:\n  {HUB}:\n    2026-12-02: 2 sessions already stored, left alone\n"
                      "  Nothing to add.\n", output)
        self.assertIn(f"Last heard:\n  {HUB}:\n    2026-12-02: 4 key-ups already stored, left alone\n"
                      "  Nothing to add.\n", output)
        self.assertNotIn("Next:", output)

    async def test_the_map_applies_and_matches_stored_rows_under_the_new_number(self):
        # Until 2026-12-02 Ridge Hill was 1980; the service already holds its 09:00 key-up as Ridge Hill's.
        self.heard_stored(Keyup(node=RIDGE, source=LOCAL, desc=LOCAL_DESC, started=at("20261202090000") + 0.3,
                                ended=at("20261202090005") + 0.1))
        self.log("1980", "20261202", "20261202080000,RXKEY,MAIN", "20261202080005,RXUNKEY,MAIN",
                 "20261202090000,RXKEY,MAIN", "20261202090005,RXUNKEY,MAIN")
        code, output = self.run_import("--window", "2026-12-02..2026-12-02", "--map", f"1980={RIDGE},..2026-12-02")
        self.assertEqual(code, 0, output)
        self.assertEqual([(row[0], row[2]) for row in await self.heard()],
                         [(RIDGE, at("20261202080000")), (RIDGE, at("20261202090000") + 0.3)])

    async def test_a_day_as_the_end_runs_through_it_on_a_25_hour_day(self):
        # Daylight saving time ends on 2026-11-01 in America/Denver: the day is 25 hours long.
        self.log(RIDGE, "20261101", "20261101233000,RXKEY,MAIN", "20261101233005,RXUNKEY,MAIN")
        self.log(RIDGE, "20261102", "20261102000000,RXKEY,MAIN", "20261102000005,RXUNKEY,MAIN")
        code, output = self.run_import("--window", "2026-11-01..2026-11-01")
        self.assertEqual(code, 0, output)
        self.assertEqual([row[2] for row in await self.heard()], [at("20261101233000")])
        self.assertIn("Window: 2026-11-01 00:00 to 2026-11-02 00:00.", output)

    async def test_bad_windows_and_other_jobs_with_it_are_refused(self):
        for options in (["--window", "2026-12-03..2026-12-02"],
                        ["--window", "2026-12-02T12:00..2026-12-02T12:00"],
                        ["--window", "2026-12-02T12:00+01:00..2026-12-03"],
                        ["--window", "20261202..20261203"],
                        ["--window", "2026-12-02"],
                        ["--window", "2026-12-02..", "--tx"],
                        ["--window", "2026-12-02..", "--recount"],
                        ["--window", "2026-12-02..", "--rename", f"1980={RIDGE}"],
                        ["--window", "2026-12-02..", "--split", f"{HUB}={RIDGE},2026-12-02.."]):
            with self.subTest(options=options):
                code, output = self.run_import(*options)
                self.assertEqual(code, 2, output)
        code, output = self.command("--window", "2026-12-02..")
        self.assertEqual(code, 2, output)
        self.assertIn("--window reads the logs: give app_rpt's archivedir folder", output)
        self.assertFalse(self.data.exists() and any(self.data.iterdir()))

    def command(self, *argv):
        """Run ``import-archive`` with ``argv`` and no folder; its exit code and what it printed."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = main(["import-archive", *argv, "--config", str(self.config)])
            except SystemExit as exc:  # argparse refusing an option
                code = exc.code
        return code, out.getvalue() + err.getvalue()


class StockSiteWindowTests(WindowCase):
    nodes = STOCK_NODES

    async def test_a_site_without_roles_fills_it_as_the_plain_import_does_with_no_classes(self):
        self.heard_stored(Keyup(node="1998", source=NET, desc="", started=at("20261202120000") - 4.0,
                                ended=at("20261202120005") + 0.5))
        self.log("1998", "20261202",
                 f"20261202090000,LINKTRX,{NET}",
                 f"20261202090100,RXKEY,{NET}", f"20261202090105,RXUNKEY,{NET}",
                 f"20261202120000,RXKEY,{NET}", f"20261202120005,RXUNKEY,{NET}",
                 f"20261202130000,LINKDISC,{NET}",
                 "20261202092000,LINK,1999", "20261202093000,LINKDISC,1999")
        code, output = self.run_import("--window", "2026-12-02..2026-12-02")
        self.assertEqual(code, 0, output)
        served = await self.served()
        self.assertEqual(await self.sessions(), [
            ("1998", NET, "visitor", "OUT", at("20261202090000"), at("20261202130000")),
            ("1998", "1999", "club", "IN", at("20261202092000"), at("20261202093000")),
        ])
        self.assertEqual(heard_rows(served), [("1998", NET, ["1998"], 9.5, None), ("1998", NET, ["1998"], 5.0, None)])
