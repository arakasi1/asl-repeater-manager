"""import-archive --split (fork feature, arakasi1/sm-elite#90): a node that served as repeater R and hub H at once,
its stored days shared out between the two, checked through the command line and the stores."""

import contextlib
import io
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

from smelite.__main__ import main
from smelite.history import LOCAL, LOCAL_DESC, HistoryStore, Keyup
from smelite.sessions import SessionStore
from smelite.totals import TotalsStore
from test_import_archive import HUB, MESA, RIDGE, STOCK_NODES, ImportCase

# The hub demo's hub and one of its repeaters: the repeater stood in as the hub on these days.
H, R = HUB, MESA
DENVER = ZoneInfo("America/Denver")
DAY, NEXT = "2026-12-02", "2026-12-03"
SPLIT = f"{H}={R},{DAY}..{NEXT}"
OUTSIDER, MEMBER_NODE = "1981", "1984"


def at(text):
    """A Denver wall-clock time as epoch seconds."""
    return datetime.fromisoformat(text).replace(tzinfo=DENVER).timestamp()


NOON = at(f"{DAY}T12:00:00")


class SplitCase(ImportCase):
    """The hub demo's made-up nodes with connection history on; records put there through the stores' write paths."""

    extra = "\n[sessions]\nenabled = yes\n"

    def keyup(self, node, source, started, seconds=5.0, cls="", desc=""):
        history = HistoryStore(self.data / "history.db")
        try:
            history.add(Keyup(node=node, source=source, desc=desc or (LOCAL_DESC if source == LOCAL else source),
                              started=started, ended=started + seconds, link_class=cls))
        finally:
            history.close()

    def session(self, node, remote, cls, direction, connected, minutes=10, desc=""):
        sessions = SessionStore(self.data / "sessions.db")
        try:
            key = sessions.insert(node, remote, desc or remote, None, cls, direction, connected, connected)
            sessions.close_session(key, connected + minutes * 60)
        finally:
            sessions.close()

    def counted(self, amounts):
        store = TotalsStore(self.data / "totals.db")
        try:
            store.add(amounts)
        finally:
            store.close()

    def split(self, *options, rule=SPLIT):
        """Run ``import-archive --split``; its exit code and what it printed."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = main(["import-archive", "--split", rule, "--config", str(self.config), *options])
            except SystemExit as exc:  # argparse refusing an option
                code = exc.code
        return code, out.getvalue() + err.getvalue()

    def heard(self):
        """Every Last heard row as (node, source, desc, started, ended, class), oldest first."""
        with contextlib.closing(sqlite3.connect(self.data / "history.db")) as db:
            return sorted(db.execute("SELECT node, source, desc, started, ended, class FROM heard"),
                          key=lambda row: (row[3], row[0], row[1]))

    def sessions(self):
        """Every session as (node, remote, desc, class, direction, connected), oldest first."""
        with contextlib.closing(sqlite3.connect(self.data / "sessions.db")) as db:
            return sorted(db.execute("SELECT node, remote, desc, class, direction, connected FROM sessions"),
                          key=lambda row: (row[5], row[0], row[1]))

    def daily(self, first=DAY, last=NEXT):
        store = TotalsStore(self.data / "totals.db")
        try:
            return {(day, node, metric): value for day, node, metric, value in store.rows(first, last)}
        finally:
            store.close()

    def snapshot(self):
        """Each store file's bytes and modification time."""
        return {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in sorted(self.data.glob("*.db"))}


class RoleTests(SplitCase):
    def seed(self):
        self.keyup(R, LOCAL, NOON)
        self.keyup(R, OUTSIDER, NOON + 60, cls="visitor")

    def test_a_site_without_roles_refuses_and_nothing_changes(self):
        (self.config.parent / "nodes.ini").write_text(STOCK_NODES, encoding="utf-8")
        self.keyup("1999", LOCAL, NOON)
        self.keyup("1999", OUTSIDER, NOON + 60, cls="visitor")
        before = self.snapshot()
        code, output = self.split(rule=f"1998=1999,{DAY}..{NEXT}")
        self.assertEqual(code, 1, output)
        self.assertIn("role = hub", output)
        self.assertEqual(self.snapshot(), before)

    def test_it_refuses_when_the_hub_isnt_a_hub_or_the_repeater_isnt_a_repeater(self):
        self.seed()
        before = self.snapshot()
        for rule in (f"{RIDGE}={R},{DAY}..{NEXT}", f"{H}=1994,{DAY}..{NEXT}"):
            code, output = self.split(rule=rule)
            self.assertEqual(code, 1, (rule, output))
        self.assertEqual(self.snapshot(), before)

    def test_the_hub_comes_first(self):
        # Repeater first is the wrong way round: the roles say so, and nothing moves.
        self.seed()
        before = self.snapshot()
        code, output = self.split(rule=f"{R}={H},{DAY}..{NEXT}")
        self.assertEqual(code, 1, output)
        self.assertEqual(self.snapshot(), before)
        code, output = self.split()
        self.assertEqual(code, 0, output)
        self.assertNotEqual(self.snapshot(), before)

    def test_a_split_needs_its_days(self):
        self.seed()
        before = self.snapshot()
        for rule in (f"{H}={R}", f"{H}={R},", f"{H}={R},.."):
            code, output = self.split(rule=rule)
            self.assertEqual(code, 2, (rule, output))
        self.assertEqual(self.snapshot(), before)


class HeardTests(SplitCase):
    def test_the_repeaters_own_receiver_stays_with_a_copy_on_the_hub(self):
        self.keyup(R, LOCAL, NOON)
        code, output = self.split()
        self.assertEqual(code, 0, output)
        self.assertEqual(self.heard(), [(R, LOCAL, LOCAL_DESC, NOON, NOON + 5, ""),
                                        (H, R, "Private", NOON, NOON + 5, "club")])

    def test_the_repeaters_other_rows_move_to_the_hub_each_leaving_a_row_from_the_hub(self):
        # Stored classes go with them: a split has no allowlists to tell a Member again.
        self.keyup(R, OUTSIDER, NOON, cls="visitor", desc="Outsider")
        self.keyup(R, MEMBER_NODE, NOON + 60, cls="member", desc="Member")
        self.keyup(R, RIDGE, NOON + 120, cls="club", desc="Ridge Hill")
        code, output = self.split()
        self.assertEqual(code, 0, output)
        self.assertEqual(self.heard(), [
            (R, H, "Private", NOON, NOON + 5, "club"), (H, OUTSIDER, "Outsider", NOON, NOON + 5, "visitor"),
            (R, H, "Private", NOON + 60, NOON + 65, "club"), (H, MEMBER_NODE, "Member", NOON + 60, NOON + 65, "member"),
            (R, H, "Private", NOON + 120, NOON + 125, "club"), (H, RIDGE, "Ridge Hill", NOON + 120, NOON + 125, "club"),
        ])

    def test_rows_from_the_repeater_on_other_nodes_become_rows_from_the_hub(self):
        self.keyup(RIDGE, R, NOON, cls="club", desc="Mesa Peak")
        code, output = self.split()
        self.assertEqual(code, 0, output)
        self.assertEqual(self.heard(), [(RIDGE, H, "Private", NOON, NOON + 5, "club")])

    def test_rows_outside_the_days_stay_where_they_are(self):
        before, after = at("2026-12-01T23:59:00"), at("2026-12-04T00:00:30")
        for when in (before, after):
            self.keyup(R, OUTSIDER, when, cls="visitor", desc="Outsider")
            self.keyup(RIDGE, R, when, cls="club", desc="Mesa Peak")
        rows = self.heard()
        self.keyup(R, OUTSIDER, NOON, cls="visitor", desc="Outsider")
        code, output = self.split()
        self.assertEqual(code, 0, output)
        self.assertLessEqual(set(rows), set(self.heard()))
        self.assertEqual(len(self.heard()), len(rows) + 2)


class SessionTests(SplitCase):
    def test_sessions_on_the_repeater_move_to_the_hub_with_their_classes(self):
        self.session(R, OUTSIDER, "visitor", "IN", NOON, desc="Outsider")
        self.session(R, MEMBER_NODE, "member", "IN", NOON + 60, desc="Member")
        self.session(R, RIDGE, "club", "IN", NOON + 120, desc="Ridge Hill")
        code, output = self.split()
        self.assertEqual(code, 0, output)
        self.assertEqual(self.sessions(), [(H, OUTSIDER, "Outsider", "visitor", "IN", NOON),
                                           (H, MEMBER_NODE, "Member", "member", "IN", NOON + 60),
                                           (H, RIDGE, "Ridge Hill", "club", "IN", NOON + 120)])

    def test_sessions_with_the_repeater_at_the_far_end_take_the_hub(self):
        self.session(RIDGE, R, "club", "OUT", NOON, desc="Mesa Peak")
        code, output = self.split()
        self.assertEqual(code, 0, output)
        self.assertEqual(self.sessions(), [(RIDGE, H, "Private", "club", "OUT", NOON)])

    def test_a_far_end_whose_class_changes_moves_its_count(self):
        # Stored as a Visitor (say, before the repeater was in nodes.ini): with the hub at the far end it is Club.
        self.session(RIDGE, R, "visitor", "IN", NOON, desc="Mesa Peak")
        self.counted({(DAY, RIDGE, "sessions_visitor"): 1})
        code, output = self.split()
        self.assertEqual(code, 0, output)
        self.assertEqual(self.sessions(), [(RIDGE, H, "Private", "club", "IN", NOON)])
        self.assertEqual(self.daily(), {(DAY, RIDGE, "sessions_club"): 1})

    def test_a_session_still_open_moves_as_it_is(self):
        # The service closes or keeps it at its next start, on the hub, as for any open session.
        sessions = SessionStore(self.data / "sessions.db")
        sessions.insert(R, OUTSIDER, "Outsider", None, "visitor", "IN", NOON, NOON + 30)
        sessions.close()
        code, output = self.split()
        self.assertEqual(code, 0, output)
        with contextlib.closing(sqlite3.connect(self.data / "sessions.db")) as db:
            self.assertEqual(db.execute("SELECT node, disconnected, last_seen FROM sessions").fetchall(),
                             [(H, None, NOON + 30)])

    def test_the_link_between_the_repeater_and_the_hub_stays(self):
        self.session(R, H, "club", "OUT", NOON, desc="Hub")
        self.session(H, R, "club", "IN", NOON, desc="Mesa Peak")
        rows = self.sessions()
        code, output = self.split()
        self.assertEqual(code, 0, output)
        self.assertEqual(self.sessions(), rows)

    def test_session_counts_by_class_follow_the_sessions_and_the_node_figures_stay(self):
        # Five Visitors counted on the day but only two sessions still stored (the rest pruned): the two move.
        self.session(R, OUTSIDER, "visitor", "IN", NOON)
        self.session(R, "1982", "visitor", "IN", NOON + 60)
        self.session(R, MEMBER_NODE, "member", "IN", NOON + 120)
        kept = {(DAY, R, "keyups"): 40, (DAY, R, "kerchunks"): 6, (DAY, R, "talk_seconds"): 321.5,
                (DAY, R, "tx_seconds"): 4567.25}
        self.counted({**kept, (DAY, R, "sessions_visitor"): 5, (DAY, R, "sessions_member"): 1})
        code, output = self.split()
        self.assertEqual(code, 0, output)
        self.assertEqual(self.daily(), {**kept, (DAY, R, "sessions_visitor"): 3, (DAY, H, "sessions_visitor"): 2,
                                        (DAY, H, "sessions_member"): 1})

    def test_a_count_never_goes_below_nothing(self):
        self.session(R, OUTSIDER, "visitor", "IN", NOON)
        self.session(R, "1982", "visitor", "IN", NOON + 60)
        self.counted({(DAY, R, "sessions_visitor"): 1})
        code, output = self.split()
        self.assertEqual(code, 0, output)
        self.assertEqual(self.daily(), {(DAY, H, "sessions_visitor"): 2})


class ChecksTests(SplitCase):
    def seed(self):
        self.keyup(R, LOCAL, NOON)
        self.keyup(R, OUTSIDER, NOON + 60, cls="visitor", desc="Outsider")
        self.keyup(RIDGE, R, NOON + 120, cls="club", desc="Mesa Peak")
        self.session(R, OUTSIDER, "visitor", "IN", NOON)
        self.session(RIDGE, R, "club", "OUT", NOON)
        self.counted({(DAY, R, "keyups"): 1, (DAY, R, "sessions_visitor"): 1})

    def test_it_refuses_when_the_hub_holds_records_on_those_days_unless_merged(self):
        self.seed()
        self.keyup(H, "1982", at(f"{NEXT}T08:00:00"), cls="visitor", desc="Net")
        self.counted({(DAY, H, "sessions_visitor"): 4})
        before = self.snapshot()
        code, output = self.split()
        self.assertEqual(code, 1, output)
        self.assertIn("--merge", output)
        self.assertEqual(self.snapshot(), before)
        code, output = self.split("--merge")
        self.assertEqual(code, 0, output)
        self.assertIn((H, OUTSIDER, "Outsider", NOON + 60, NOON + 65, "visitor"), self.heard())
        self.assertIn((H, "1982", "Net", at(f"{NEXT}T08:00:00"), at(f"{NEXT}T08:00:05"), "visitor"), self.heard())
        self.assertEqual(self.daily()[(DAY, H, "sessions_visitor")], 5)

    def test_records_on_the_hub_outside_the_days_are_no_clash(self):
        self.seed()
        self.keyup(H, "1982", at("2026-12-04T08:00:00"), cls="visitor")
        code, output = self.split()
        self.assertEqual(code, 0, output)

    def test_a_dry_run_writes_nothing(self):
        self.seed()
        before = self.snapshot()
        code, output = self.split("--dry-run")
        self.assertEqual(code, 0, output)
        self.assertIn(f"{DAY}: 1 key-up move to {H}", output)
        self.assertIn("Dry run: nothing written.", output)
        self.assertEqual(self.snapshot(), before)

    def test_a_dry_run_creates_no_store(self):
        code, output = self.split("--dry-run")
        self.assertEqual(code, 0, output)
        self.assertEqual(self.snapshot(), {})

    def test_a_second_run_changes_nothing(self):
        self.seed()
        code, output = self.split()
        self.assertEqual(code, 0, output)
        self.assertIn("Split.", output)
        after = self.snapshot()
        code, output = self.split()
        self.assertEqual(code, 0, output)
        self.assertIn(f"Already split, nothing left to move: {DAY}.", output)
        self.assertIn("Nothing to change.", output)
        self.assertEqual(self.snapshot(), after)

    def test_a_second_run_names_each_day_it_split_already_split(self):
        # Each day holds records the first run leaves nothing of on the repeater.
        third, fourth = "2026-12-04", "2026-12-05"
        self.keyup(RIDGE, R, NOON, cls="club", desc="Mesa Peak")
        self.session(RIDGE, R, "club", "OUT", at(f"{NEXT}T12:00:00"), desc="Mesa Peak")
        self.session(R, OUTSIDER, "visitor", "IN", at(f"{third}T12:00:00"), desc="Outsider")
        rule = f"{H}={R},{DAY}..{fourth}"
        code, output = self.split(rule=rule)
        self.assertEqual(code, 0, output)
        self.assertIn(f"Skipped, nothing on {R}: {fourth}.", output)
        self.assertNotIn("Already split", output)
        code, output = self.split(rule=rule)
        self.assertEqual(code, 0, output)
        self.assertIn(f"Already split, nothing left to move: {DAY} to {third}.", output)
        self.assertIn(f"Skipped, nothing on {R}: {fourth}.", output)

    def test_the_report_names_each_day_the_total_and_the_recount_to_run(self):
        self.seed()
        code, output = self.split()
        self.assertEqual(code, 0, output)
        self.assertIn(f"Splitting {R} into repeater {R} and hub {H}, {DAY} to {NEXT}:", output)
        self.assertIn(f"  {DAY}: 1 key-up move to {H}, each leaving one from {H} on {R}; 1 key-up of {R}'s own"
                      f" receiver copied to {H} as from {R}; 1 key-up from {R} on other nodes now from {H};"
                      f" 1 session move to {H}; 1 session of {R} linked into other nodes now with {H}.", output)
        self.assertIn(f"Skipped, nothing on {R}: {NEXT}.", output)
        self.assertIn("  Total: 1 key-up move", output)
        self.assertIn(f"Next: run import-archive --recount {DAY}..{NEXT}", output)

    def test_an_open_end_takes_the_days_from_the_records(self):
        self.seed()
        code, output = self.split(rule=f"{H}={R},{DAY}..")
        self.assertEqual(code, 0, output)
        self.assertIn(f"{DAY} to {DAY}:", output)
        self.assertIn((H, OUTSIDER, "Outsider", NOON + 60, NOON + 65, "visitor"), self.heard())


class RecountTests(SplitCase):
    async def test_after_a_recount_the_hub_has_the_hub_figures_and_the_repeater_only_its_own_receiver(self):
        # The combined node's day: its own receiver, an outsider through a link, and the other repeater, which also
        # heard the combined node's receiver as from it.
        talk = [(R, LOCAL, NOON), (R, OUTSIDER, NOON + 60), (R, RIDGE, NOON + 120), (R, LOCAL, NOON + 180),
                (RIDGE, LOCAL, NOON + 120), (RIDGE, R, NOON), (RIDGE, R, NOON + 180), (RIDGE, R, NOON + 60)]
        for node, source, started in talk:
            self.keyup(node, source, started, seconds=10.0, cls="" if source == LOCAL else "club")
        kept = {(DAY, R, "keyups"): 2, (DAY, R, "kerchunks"): 0, (DAY, R, "talk_seconds"): 20.0,
                (DAY, R, "tx_seconds"): 300.0}
        self.counted({key: value for key, value in kept.items() if value})
        code, output = self.split()
        self.assertEqual(code, 0, output)
        code, output = self.recount()
        self.assertEqual(code, 0, output)
        daily = self.daily()
        self.assertEqual({key: daily.get(key, 0) for key in kept}, kept)
        # The hub heard four transmissions in one stretch: R's two, the outsider's and Ridge Hill's.
        self.assertEqual((daily[(DAY, H, "transmissions")], daily[(DAY, H, "qsos")]), (4, 1))
        self.assertNotIn((DAY, R, "transmissions"), daily)

    def recount(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["import-archive", "--recount", f"{DAY}..{NEXT}", "--config", str(self.config)])
        return code, out.getvalue() + err.getvalue()
