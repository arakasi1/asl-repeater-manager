"""Open hubs (#251): connection history says why the open hub watch dropped a session."""

import csv
import io
import sqlite3
import time
import unittest
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from test_open_hubs import EVENT_2, STATEWIDE, VISITOR, OpenHubCase

from smelite import demo
from smelite.auth import User
from smelite.server import sessions_csv
from smelite.sessions import SessionStore


class DropReasonCase(OpenHubCase):
    """The open hub demo with connection history on."""

    history = True

    def more_stores(self):
        return {"sessions": SessionStore(self.data / "sessions.db")} if self.history else {}

    def start_service(self):
        super().start_service()
        if self.history:  # the engine builds its tracker only when the settings it was given have history on
            self.engine.settings.sessions_enabled = True
            self.engine.sessions = self.engine._session_tracker(self.engine.session_store)

    def poll_history(self, wall):
        """What the poll loop does with the hub's links now, at wall-clock time ``wall``.

        The tracker is fed on ``time.time()``, not the test's clock, so a test feeds it its own times.
        """
        self.engine.sessions.observe(demo.snapshot(EVENT_2, self.now, links=self.links), wall)

    def rows(self):
        return self.engine.session_store.find(100)


class DropReasonTests(DropReasonCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.wall = time.time()

    async def test_a_dropped_visitor_has_its_reason_when_its_session_ends(self):
        self.dial(STATEWIDE, EVENT_2)
        self.poll_history(self.wall)
        await self.settle()
        self.poll_history(self.wall + 10)
        [row] = self.rows()
        self.assertEqual((row["remote"], row["drop_reason"], row["active"]), (STATEWIDE, "4 behind", False))

    async def test_the_reason_is_there_while_the_session_is_open(self):
        self.dial(STATEWIDE, EVENT_2)
        self.poll_history(self.wall)
        await self.settle()
        [row] = self.rows()
        self.assertEqual((row["active"], row["drop_reason"]), (True, "4 behind"))

    async def test_a_drop_that_failed_leaves_no_reason(self):
        self.dial(STATEWIDE, EVENT_2)
        self.poll_history(self.wall)
        self.on_send = lambda command, local: "Error: no such link"
        await self.settle()
        [row] = self.rows()
        self.assertEqual(row["drop_reason"], "")
        self.assertIn("no such link", self.details()[0])

    async def test_the_csv_carries_the_reason_for_someone_logged_in(self):
        self.dial(STATEWIDE, EVENT_2)
        self.poll_history(self.wall)
        await self.settle()
        self.poll_history(self.wall + 10)
        app = web.Application()
        app["engine"] = self.engine
        request = make_mocked_request("GET", "/api/sessions.csv", app=app)
        request["user"] = User("viewer", "viewer", None)
        [row] = csv.DictReader(io.StringIO((await sessions_csv(request)).text))
        self.assertEqual((row["node"], row["drop_reason"]), (STATEWIDE, "4 behind"))

    async def test_a_session_nobody_dropped_has_no_reason(self):
        self.dial(VISITOR, EVENT_2)
        self.poll_history(self.wall)
        await self.settle(3)
        self.poll_history(self.wall + 10)
        self.assertEqual([row["drop_reason"] for row in self.rows()], [""])


class RedialReasonTests(DropReasonCase):
    async def test_each_session_of_a_node_that_comes_back_ends_with_its_reason_though_the_log_has_one(self):
        # arakasi1/sm-elite#249: the log sums up a node dropped again soon, but each session still says why.
        wall = time.time()
        self.dial(STATEWIDE, EVENT_2)
        self.poll_history(wall)
        await self.settle()
        self.poll_history(wall + 2)
        await self.watch()  # gone
        self.dial(STATEWIDE, EVENT_2, made=self.now)
        self.poll_history(wall + 4)
        await self.settle()
        self.poll_history(wall + 6)
        self.assertEqual([(row["remote"], row["drop_reason"], row["active"]) for row in self.rows()],
                         [(STATEWIDE, "4 behind", False)] * 2)
        self.assertEqual(self.details(), ["4 behind"])


class HistoryOffTests(DropReasonCase):
    history = False

    async def test_history_off_still_drops_and_logs_as_before(self):
        self.assertIsNone(self.engine.sessions)
        self.dial(STATEWIDE, EVENT_2)
        await self.settle()
        self.assertEqual(self.sent, [f"{EVENT_2} ilink 11 {STATEWIDE}"])
        self.assertEqual(self.details(), ["4 behind"])


class StoreTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "sessions.db"

    def test_a_file_from_before_the_column_opens_and_gains_it(self):
        db = sqlite3.connect(self.path)
        db.execute(
            "CREATE TABLE sessions (id INTEGER PRIMARY KEY, node TEXT NOT NULL, remote TEXT NOT NULL,"
            " desc TEXT NOT NULL DEFAULT '', ip TEXT, class TEXT NOT NULL DEFAULT 'visitor',"
            " direction TEXT NOT NULL DEFAULT '', connected REAL NOT NULL, disconnected REAL,"
            " last_seen REAL NOT NULL, keyups INTEGER NOT NULL DEFAULT 0, talk_seconds REAL NOT NULL DEFAULT 0,"
            " isp TEXT NOT NULL DEFAULT '')"
        )
        db.execute("INSERT INTO sessions (node, remote, connected, last_seen) VALUES ('1993', '1981', 1, 2)")
        db.commit()
        db.close()
        store = SessionStore(self.path)
        self.addCleanup(store.close)
        [row] = store.find(10)
        self.assertEqual((row["remote"], row["drop_reason"]), ("1981", ""))
        self.assertTrue(store.set_drop_reason("1993", "1981", "loop via 1993"))
        store._init()  # as a settings restore does
        self.assertEqual(store.find(10)[0]["drop_reason"], "loop via 1993")

    def test_the_reason_goes_to_the_newest_open_session_only(self):
        store = SessionStore(self.path)
        self.addCleanup(store.close)
        old = store.insert("1993", "1981", "", None, "visitor", "IN", 100.0, 200.0)
        store.close_session(old, 200.0)
        self.assertFalse(store.set_drop_reason("1993", "1981", "2 behind"))
        new = store.insert("1993", "1981", "", None, "visitor", "IN", 300.0, 300.0)
        self.assertTrue(store.set_drop_reason("1993", "1981", "3 behind"))
        reasons = {row["id"]: row["drop_reason"] for row in store.find(10)}
        self.assertEqual(reasons, {old: "", new: "3 behind"})

    def test_a_backup_and_restore_carry_the_reason(self):
        store = SessionStore(self.path)
        self.addCleanup(store.close)
        store.insert("1993", "1981", "", None, "visitor", "IN", 100.0, 200.0)
        store.set_drop_reason("1993", "1981", "4 behind")
        copy = Path(self.tmp.name) / "copy.db"
        store.backup_to(copy)
        other = SessionStore(Path(self.tmp.name) / "other.db")
        self.addCleanup(other.close)
        other.restore_from(copy)
        self.assertEqual([row["drop_reason"] for row in other.find(10)], ["4 behind"])


if __name__ == "__main__":
    unittest.main()
