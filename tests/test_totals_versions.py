"""The daily totals' data version: a store from before it is converted once, when it is opened."""

import contextlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from smelite import totals_versions
from smelite.totals import TotalsStore

HUB, RIDGE, MESA = "1993", "1990", "1991"
DAY = "2026-12-02"

# The tables as the service made them before the store had a data version (its user_version reads 0).
OLD_TABLES = """
    CREATE TABLE daily (day TEXT NOT NULL, node TEXT NOT NULL, metric TEXT NOT NULL, value REAL NOT NULL DEFAULT 0,
                        PRIMARY KEY (day, node, metric));
    CREATE TABLE airtime (node TEXT PRIMARY KEY, today REAL NOT NULL, since_start REAL NOT NULL, read_at REAL NOT NULL);
    CREATE TABLE qso_lengths (day TEXT NOT NULL, hub TEXT NOT NULL, opened REAL NOT NULL, node TEXT NOT NULL,
                              seconds REAL NOT NULL, PRIMARY KEY (hub, opened, node));
    CREATE INDEX qso_lengths_read ON qso_lengths (day, node, seconds);
"""


def old_store(path, figures):
    """A totals file as an older version left it: key-ups with the kerchunks in them, and a hub's transmissions."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.closing(sqlite3.connect(path)) as db:
        db.executescript(OLD_TABLES)
        db.executemany("INSERT INTO daily (day, node, metric, value) VALUES (?, ?, ?, ?)",
                       [(*key, value) for key, value in figures.items()])
        db.commit()


class ConvertTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "totals.db"

    def tearDown(self):
        self.tmp.cleanup()

    def opened(self):
        """Open the store as the service does; every figure it holds."""
        store = TotalsStore(self.path)
        try:
            return {(day, node, metric): value for day, node, metric, value in store.rows("", "9999-12-31")}
        finally:
            store.close()

    def version(self):
        with contextlib.closing(sqlite3.connect(self.path)) as db:
            return db.execute("PRAGMA user_version").fetchone()[0]

    def test_an_old_store_converts_once_and_opening_it_again_changes_nothing(self):
        old_store(self.path, {
            (DAY, RIDGE, "keyups"): 47, (DAY, RIDGE, "kerchunks"): 10, (DAY, RIDGE, "talk_seconds"): 300.5,
            (DAY, RIDGE, "qsos"): 2, (DAY, RIDGE, "sessions_club"): 1,
            (DAY, HUB, "transmissions"): 60, (DAY, HUB, "transmission_kerchunks"): 12,
            (DAY, HUB, "transmission_seconds"): 400.0, (DAY, HUB, "outside_talkers"): 3, (DAY, HUB, "qsos"): 2,
        })
        self.assertEqual(self.version(), 0)
        converted = {
            (DAY, RIDGE, "keyups"): 37, (DAY, RIDGE, "kerchunks"): 10, (DAY, RIDGE, "talk_seconds"): 300.5,
            (DAY, RIDGE, "qsos"): 2, (DAY, RIDGE, "sessions_club"): 1,
            (DAY, HUB, "keyups"): 48, (DAY, HUB, "kerchunks"): 12,
            (DAY, HUB, "transmission_seconds"): 400.0, (DAY, HUB, "outside_talkers"): 3, (DAY, HUB, "qsos"): 2,
        }
        self.assertEqual(self.opened(), converted)
        self.assertEqual(self.version(), totals_versions.VERSION)
        before = self.path.read_bytes()
        self.assertEqual(self.opened(), converted)
        self.assertEqual(self.path.read_bytes(), before)

    def test_a_hubs_own_receiver_is_among_what_it_heard_never_added_to_it(self):
        old_store(self.path, {(DAY, HUB, "keyups"): 4, (DAY, HUB, "kerchunks"): 1, (DAY, HUB, "transmissions"): 9,
                              (DAY, HUB, "transmission_kerchunks"): 2,
                              # A day import-archive filled and nothing recounted: its own receiver is all there is.
                              ("2026-12-01", HUB, "keyups"): 3})
        self.assertEqual(self.opened(), {(DAY, HUB, "keyups"): 7, (DAY, HUB, "kerchunks"): 2,
                                         ("2026-12-01", HUB, "keyups"): 3})

    def test_a_day_from_before_hubs_counted_kerchunks_keeps_every_transmission(self):
        old_store(self.path, {(DAY, HUB, "transmissions"): 9})
        self.assertEqual(self.opened(), {(DAY, HUB, "keyups"): 9})

    def test_a_day_of_kerchunks_only_has_no_key_ups(self):
        old_store(self.path, {(DAY, MESA, "keyups"): 2, (DAY, MESA, "kerchunks"): 2,
                              (DAY, HUB, "transmissions"): 2, (DAY, HUB, "transmission_kerchunks"): 2})
        self.assertEqual(self.opened(), {(DAY, MESA, "kerchunks"): 2, (DAY, HUB, "kerchunks"): 2})

    def test_a_new_store_starts_at_the_current_version(self):
        self.assertEqual(self.opened(), {})
        self.assertEqual(self.version(), totals_versions.VERSION)

    def test_a_step_that_fails_leaves_the_store_as_it_was_for_the_next_start(self):
        figures = {(DAY, RIDGE, "keyups"): 47, (DAY, RIDGE, "kerchunks"): 10}
        old_store(self.path, figures)
        step = totals_versions.STEPS[0]
        with mock.patch.object(totals_versions, "STEPS", (lambda db: (step(db), db.execute("SELECT * FROM nowhere")),)):
            with self.assertRaises(sqlite3.OperationalError):
                TotalsStore(self.path)
        self.assertEqual(self.version(), 0)
        self.assertEqual(self.opened(), {(DAY, RIDGE, "keyups"): 37, (DAY, RIDGE, "kerchunks"): 10})


if __name__ == "__main__":
    unittest.main()
