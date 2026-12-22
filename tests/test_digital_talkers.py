"""Digital talkers (arakasi1/sm-elite#227): who talks on a bridge's digital side, from MMDVM_Bridge's log."""

import contextlib
import logging
import os
import sqlite3
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

from test_node_roles import HUB_DEMO, load_logged

from smelite import demo_network
from smelite.astdb import NodeDirectory
from smelite.config import NodeConfig, NodeInfo, Settings, load_settings
from smelite.digital_talkers import CHUNK, KEEP, LATE_LINE, LONGEST, QUIET, DigitalTalkers, TalkerLog, TalkerMatch, parse
from smelite.history import HistoryStore, KeyTracker, Keyup
from smelite.monitor import Engine

HUB, BRIDGE, RIDGE = "1993", "1988", "1990"
NOON = datetime(2026, 12, 21, 12, 0, 0, tzinfo=timezone.utc).timestamp()
MIDNIGHT = datetime(2026, 12, 22, 0, 0, 0, tzinfo=timezone.utc).timestamp()


def line(at, said, mode="DMR Slot 2"):
    stamp = datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
    return f"M: {stamp} {mode}, {said}"


def header(at, who, mode="DMR Slot 2"):
    return line(at, f"received network voice header from {who} to TG 64999", mode)


def end(at, mode="DMR Slot 2"):
    return line(at, "received network end of voice transmission, 2.0 seconds, 0% packet loss, BER: 0.0%", mode)


@contextlib.contextmanager
def warnings():
    messages = []
    handler = logging.Handler(logging.WARNING)
    handler.emit = lambda record: messages.append(record.getMessage())
    logger = logging.getLogger("smelite")
    logger.addHandler(handler)
    try:
        yield messages
    finally:
        logger.removeHandler(handler)


class ParseTests(unittest.TestCase):
    def test_a_header_and_a_late_entry_name_the_talker_and_the_mode(self):
        for said in ("received network voice header from N0CALL to TG 64999", "received network late entry from N0CALL to TG 64999",
                     "received network voice header from N0CALL to 1234567"):  # a private call has no TG
            found = parse(line(NOON + 0.851, said))
            self.assertEqual((found.who, found.mode, found.slot), ("N0CALL", "DMR", "2"), said)
            self.assertAlmostEqual(found.at, NOON + 0.851, places=3)

    def test_an_id_without_a_callsign_is_shown_as_it_is(self):
        self.assertEqual(parse(header(NOON, "1234567")).who, "1234567")

    def test_an_end_line_and_the_watchdog_end_an_over(self):
        for said in ("received network end of voice transmission, 27.5 seconds, 0% packet loss, BER: 0.0%",
                     "received network end of voice transmission from N0CALL to TG 64999, 27.5 seconds",
                     "network watchdog has expired, 27.5 seconds, 9% packet loss, BER: 0.0%", "network watchdog has expired"):
            found = parse(line(NOON, said))
            self.assertIsNotNone(found, said)
            self.assertIsNone(found.who, said)

    def test_the_other_modes_overs_are_somebody_unknown(self):
        for mode, said in (("YSF", "received network data from N0CALL     to ALL        at N0CALL    "),
                           ("P25", "received network transmission from N0CALL to TG 64999"),
                           ("NXDN", "received network transmission from N0CALL to TG 64999"),
                           ("D-Star", "received network header from N0CALL  /TEST to CQCQCQ  ")):
            self.assertEqual(parse(line(NOON, said, mode)).who, "", mode)
            self.assertIsNone(parse(line(NOON, "received network end of transmission, 2.0 seconds", mode)).who, mode)

    def test_every_other_line_is_ignored(self):
        for text in (
                "", "garbage", "\x00\ufffd\x07", "M: ", "M: 2026-12-21 04:14:06.851",
                "M: 2026-12-21 04:14:06.851 DMR, Begin TX: src=1234567 rpt=123456701 dst=64999 slot=2 cc=1 metadata=N0CALL",
                "M: 2026-13-41 99:14:06.851 DMR Slot 2, received network voice header from N0CALL to TG 64999",
                line(NOON, "received RF voice header from N0CALL to TG 64999"),
                line(NOON, "received network data header from N0CALL to TG 64999, 3 blocks"),
                line(NOON, "received network voice header from N0CALL"),
                "I: 2026-12-21 04:14:06.851 MMDVM_Bridge-20210101_V1.6.8 is starting",
                " " + header(NOON, "N0CALL")):
            self.assertIsNone(parse(text), text)

    def test_a_name_that_is_no_callsign_or_id_is_nobodys(self):
        for who in ("<b>N0CALL</b>", "N0CALL; rm", "N0CALL N0XDM", "N0CÁLL", "A" * 13, "", "-/-", "N0CALL\u202e"):
            self.assertEqual(parse(header(NOON, who)).who, "", who)
        for who in ("N0CALL", "N0CALL/M", "N0CALL-7", "123456789"):
            self.assertEqual(parse(header(NOON, who)).who, who)


class LogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name) / "mmdvm"
        self.folder.mkdir()
        self.log = TalkerLog(BRIDGE, self.folder)

    def file(self, day="2026-12-21"):
        return self.folder / f"MMDVM_Bridge-{day}.log"

    def write(self, text, day="2026-12-21"):
        with self.file(day).open("a", encoding="utf-8") as file:
            file.write(text)

    def test_only_new_and_complete_lines_are_read(self):
        self.write("one\n")
        self.assertEqual(self.log.read(NOON), ["one"])
        self.assertEqual(self.log.read(NOON), [])
        self.write("two\nthr")
        self.assertEqual(self.log.read(NOON), ["two"])
        self.assertEqual(self.log.read(NOON), [])
        self.write("ee\n")
        self.assertEqual(self.log.read(NOON), ["three"])

    def test_a_long_file_is_read_from_near_its_end_and_never_from_the_middle_of_a_line(self):
        self.write("".join(f"line {number:06d}\n" for number in range(CHUNK // 4)))
        found = self.log.read(NOON)
        self.assertLessEqual(sum(len(text) + 1 for text in found), CHUNK)
        self.assertEqual(found[-1], f"line {CHUNK // 4 - 1:06d}")
        self.assertRegex(found[0], r"^line \d{6}$")
        # And so is one that grew by more than that between two looks.
        self.write("".join(f"more {number:06d}\n" for number in range(CHUNK // 4)))
        found = self.log.read(NOON)
        self.assertLessEqual(sum(len(text) + 1 for text in found), CHUNK)
        self.assertRegex(found[0], r"^more \d{6}$")
        self.assertEqual(self.log.read(NOON), [])

    def test_a_line_longer_than_a_read_is_skipped(self):
        self.write("one\n")
        self.log.read(NOON)
        self.write("x" * CHUNK)
        self.assertEqual(self.log.read(NOON), [])
        self.write("\ntwo\n")
        self.assertEqual(self.log.read(NOON)[-1], "two")

    def test_the_new_file_at_midnight_utc_loses_no_line(self):
        self.write("before\n")
        self.assertEqual(self.log.read(MIDNIGHT - 1), ["before"])
        # The last line of the day came after the last look; the next day's file has begun.
        self.write("last\n")
        self.write("first\n", "2026-12-22")
        self.assertEqual(self.log.read(MIDNIGHT + 1), ["last", "first"])
        self.write("next\n", "2026-12-22")
        self.assertEqual(self.log.read(MIDNIGHT + 2), ["next"])

    def test_the_day_before_goes_on_until_the_new_file_is_there(self):
        self.write("one\n")
        self.log.read(MIDNIGHT - 1)
        self.write("two\n")
        self.assertEqual(self.log.read(MIDNIGHT + 1), ["two"])

    def test_a_file_dated_ahead_and_other_files_are_left_alone(self):
        self.write("ours\n")
        self.write("ahead\n", "2026-12-22")
        (self.folder / "Analog_Bridge-2026-12-21.log").write_text("other\n")
        (self.folder / "MMDVM_Bridge.log").write_text("other\n")
        self.assertEqual(self.log.read(NOON), ["ours"])

    def test_a_file_cut_short_or_replaced_is_read_again(self):
        self.write("one\ntwo\nthree\n")
        self.log.read(NOON)
        self.file().write_text("four\n")
        self.assertEqual(self.log.read(NOON), ["four"])
        other = self.folder / "new"
        other.write_text("a much longer file than the one before it\nfive\n")
        os.replace(other, self.file())
        self.assertEqual(self.log.read(NOON)[-1], "five")

    def test_a_missing_folder_warns_once_until_it_works_again(self):
        self.folder.rmdir()
        with warnings() as logged:
            self.assertIsNone(self.log.read(NOON))
            self.assertIsNone(self.log.read(NOON))
            self.assertEqual(len(logged), 1)
            self.assertIn("nodes.ini [1988]", logged[0])
            self.folder.mkdir()  # there, but MMDVM_Bridge has written nothing yet
            self.assertIsNone(self.log.read(NOON))
            self.assertEqual(len(logged), 1)
            self.write("one\n")
            self.assertEqual(self.log.read(NOON), ["one"])
            self.file().unlink()
            self.assertIsNone(self.log.read(NOON))
            self.assertEqual(len(logged), 2)

    @unittest.skipIf(os.geteuid() == 0, "root reads anything")
    def test_a_file_it_may_not_read_warns_once(self):
        self.write("one\n")
        self.file().chmod(0)
        with warnings() as logged:
            self.assertIsNone(self.log.read(NOON))
            self.assertIsNone(self.log.read(NOON))
        self.assertEqual(len(logged), 1)

    def test_a_pipe_or_a_folder_by_that_name_is_no_log(self):
        os.mkfifo(self.file())
        with warnings() as logged:
            self.assertIsNone(self.log.read(NOON))
            self.file().unlink()
            self.file().mkdir()
            self.assertIsNone(self.log.read(NOON))
        self.assertEqual(len(logged), 1)


class MatchTests(unittest.TestCase):
    """A bridge's polls and log lines in the order they come, with the real key tracker; times are seconds past NOON."""

    def setUp(self):
        self.keys = KeyTracker()
        self.match = TalkerMatch()
        self.stored = []
        self.corrected = []
        self.poll(-10, False)

    def poll(self, at, keyed, online=True):
        snapshot = {"node": BRIDGE, "online": online, "rx_keyed": keyed, "conns": []}
        finished, _changed = self.keys.observe(snapshot, NOON + at)
        live = self.keys.open.get((BRIDGE, "local"))
        changed, corrected = self.match.name(live, unkeyed=online and not keyed, now=NOON + at)
        for keyup in finished:
            keyup.id = len(self.stored) + 1
            self.stored.append(keyup)
        self.corrected += corrected
        self.changed = changed
        return live.talker if live is not None else None

    def polls(self, start, stop, keyed, every=0.5):
        at = start
        while at < stop:
            found = self.poll(at, keyed)
            at += every
        return found

    def say(self, *lines):
        self.match.hear(lines)

    def start(self, at, who, **more):
        self.say(header(NOON + at, who, **more))

    def end(self, at, **more):
        self.say(end(NOON + at, **more))

    def names(self):
        return [keyup.talker for keyup in self.stored]

    def test_the_line_first_then_the_poll(self):
        self.start(0, "N0CALL")
        self.assertEqual(self.poll(0.4, True), "N0CALL")
        self.assertTrue(self.changed)
        self.assertEqual(self.poll(1, True), "N0CALL")
        self.assertFalse(self.changed)
        self.end(2)
        self.poll(2.3, False)
        self.assertEqual([(keyup.talker, keyup.talker_mode) for keyup in self.stored], [("N0CALL", "DMR")])
        self.assertEqual(self.corrected, [])

    def test_the_poll_first_then_the_line(self):
        self.assertEqual(self.poll(0.4, True), "")
        self.start(0, "N0CALL")
        self.assertEqual(self.poll(0.8, True), "N0CALL")
        self.assertTrue(self.changed)

    def test_a_line_that_comes_after_the_key_up_was_stored_still_names_it(self):
        self.poll(0.4, True)
        self.poll(0.9, False)
        self.assertEqual(self.names(), [""])
        self.start(0, "N0CALL")
        self.end(0.7)
        self.poll(1.4, False)
        self.assertEqual(self.corrected, self.stored)
        self.assertEqual(self.names(), ["N0CALL"])
        self.poll(1.9, False)
        self.assertEqual(len(self.corrected), 1)

    def test_a_line_that_comes_much_later_names_nobody(self):
        self.poll(0.4, True)
        self.poll(0.9, False)
        self.poll(1 + LATE_LINE, False)
        self.start(0, "N0CALL")
        self.poll(2 + LATE_LINE, False)
        self.assertEqual((self.names(), self.corrected), ([""], []))

    def test_the_end_line_ends_the_name_with_the_key_up(self):
        self.start(0, "N0CALL")
        self.polls(0.4, 2, True)
        self.end(2)
        self.assertIsNone(self.poll(2.2, False))
        # A key-up later on, with no line of its own, is nobody's.
        self.assertEqual(self.poll(5, True), "")

    def test_a_receiver_that_stays_keyed_after_the_end_line_loses_the_name(self):
        self.start(0, "N0CALL")
        self.poll(0.4, True)
        self.end(2)
        self.assertEqual(self.poll(3, True), "N0CALL")  # a poll can be that late
        self.assertEqual(self.poll(4.5, True), "")

    def test_two_people_with_a_gap_the_polls_saw_have_a_row_each(self):
        self.start(0, "N0CALL")
        self.polls(0.3, 3, True)
        self.end(3)
        self.poll(3.1, False)
        self.start(3.3, "N0XDM")
        self.assertEqual(self.poll(3.6, True), "N0XDM")
        self.end(5)
        self.poll(5.2, False)
        self.assertEqual(self.names(), ["N0CALL", "N0XDM"])

    def test_two_people_in_one_key_up_leave_it_without_a_name(self):
        self.start(0, "N0CALL")
        self.assertEqual(self.polls(0.3, 3, True), "N0CALL")
        self.end(3)
        self.start(3.2, "N0XDM")  # keyed again before the next poll
        self.assertEqual(self.poll(3.4, True), "")
        self.assertTrue(self.changed)
        self.assertEqual(self.poll(4.4, True), "")
        self.end(5)
        self.poll(5.2, False)
        self.assertEqual(self.names(), [""])

    def test_a_short_over_the_polls_missed_leaves_a_reply_right_after_it_without_a_name(self):
        # N0CALL's audio may be what keys the node late, so it can't be told whose this is.
        self.poll(0, False)
        self.start(0.1, "N0CALL")
        self.end(0.4)
        self.start(0.8, "N0XDM")
        self.assertEqual(self.poll(1, True), "")

    def test_a_reply_header_just_before_the_end_is_seen_takes_no_name_from_the_first(self):
        self.start(0, "N0CALL")
        self.polls(0.3, 3, True)
        self.end(3)
        self.start(3.05, "N0XDM")  # its audio hasn't keyed the node yet
        self.poll(3.1, False)
        self.assertEqual(self.poll(3.5, True), "N0XDM")
        self.end(5)
        self.poll(5.1, False)
        self.assertEqual(self.names(), ["N0CALL", "N0XDM"])

    def test_the_same_person_twice_in_one_key_up_keeps_the_name(self):
        self.start(0, "N0CALL")
        self.poll(0.3, True)
        self.end(1)
        self.start(1.2, "N0CALL")
        self.assertEqual(self.poll(1.4, True), "N0CALL")

    def test_a_dropout_in_an_over_is_two_rows_of_one_person(self):
        self.start(0, "N0CALL")
        self.poll(0.3, True)
        self.poll(1, False)
        self.assertEqual(self.poll(1.5, True), "N0CALL")
        self.end(3)
        self.poll(3.1, False)
        self.assertEqual(self.names(), ["N0CALL", "N0CALL"])

    def test_a_name_it_cant_read_takes_the_name_off(self):
        self.start(0, "N0CALL")
        self.poll(0.3, True)
        self.end(1)
        self.start(1.2, "<script>")
        self.assertEqual(self.poll(1.5, True), "")

    def test_a_key_up_that_began_before_the_line_is_nobodys(self):
        # Someone else, whose line is missing, was already talking.
        self.polls(0, 3, True)
        self.start(3, "N0CALL")
        self.assertEqual(self.poll(3.4, True), "")

    def test_a_missing_end_line_is_made_up_for_by_the_receiver_and_the_next_talker(self):
        self.start(0, "N0CALL")
        self.polls(0.3, 2, True)
        self.poll(2, False)
        self.start(3, "N0XDM")
        self.assertEqual(self.poll(3.3, True), "N0XDM")

    def test_a_missing_end_line_times_out_once_the_receiver_is_quiet(self):
        self.start(0, "N0CALL")
        self.polls(0.3, 2, True)
        self.polls(2, 3 + QUIET, False)
        self.assertEqual(self.poll(4 + QUIET, True), "")

    def test_an_over_that_never_keyed_the_node_times_out(self):
        self.start(0, "N0CALL")
        self.poll(LONGEST - 5, False)
        self.poll(LONGEST + 1, False)
        self.poll(LONGEST + 5, False)
        self.assertEqual(self.poll(LONGEST + 6, True), "")

    def test_a_long_over_keeps_its_name(self):
        self.start(0, "N0CALL")
        self.poll(0.3, True)
        self.assertEqual(self.polls(60, 2 * LONGEST, True, every=60), "N0CALL")

    def test_talk_on_the_other_slot_leaves_it_without_a_name(self):
        self.start(0, "N0CALL")
        self.start(0.2, "N0XDM", mode="DMR Slot 1")
        self.assertEqual(self.poll(0.5, True), "")
        self.end(1, mode="DMR Slot 1")  # ends that one only
        self.assertIsNone(self.match.overs[0].ended)

    def test_talk_on_another_mode_leaves_it_without_a_name(self):
        self.start(0, "N0CALL")
        self.poll(0.5, False)  # the node isn't on DMR now
        self.say(line(NOON + 1, "received network data from N0XDM      to ALL        at N0XDM     ", "YSF"))
        self.assertEqual(self.poll(1.4, True), "")

    def test_a_poll_that_fails_changes_nothing(self):
        self.start(0, "N0CALL")
        self.poll(0.3, True)
        self.poll(1, False, online=False)
        self.assertEqual(self.poll(1.5, True), "N0CALL")

    def test_polls_that_stopped_for_long_take_no_old_name(self):
        self.start(0, "N0CALL")
        self.poll(0.3, True)
        self.end(1)
        self.poll(1.2, False)
        for at in (2, 20, 40):
            self.poll(at, False, online=False)
        self.start(30, "N0XDM")
        self.end(35)
        self.assertEqual(self.poll(41, True), "")
        self.poll(42, False)
        self.start(50, "N0XDM")
        self.assertEqual(self.poll(50.4, True), "N0XDM")

    def test_a_log_that_cant_be_read_names_nobody_from_before(self):
        self.start(0, "N0CALL")
        self.poll(0.3, True)
        self.match.forget()
        self.assertEqual(self.poll(0.6, True), "")
        self.poll(1, False)
        self.assertEqual(self.poll(2, True), "")

    def test_lines_read_again_change_nothing(self):
        lines = [header(NOON, "N0CALL"), end(NOON + 2), header(NOON + 4, "N0XDM")]
        self.poll(3.5, False)
        self.say(*lines)
        self.poll(4.3, True)
        self.say(*lines)
        self.assertEqual(self.poll(4.6, True), "N0XDM")
        self.assertEqual([over.who for over in self.match.overs], ["N0CALL", "N0XDM"])

    def test_old_overs_are_dropped(self):
        self.start(0, "N0CALL")
        self.end(2)
        self.poll(3, False)
        self.assertEqual(len(self.match.overs), 1)
        self.poll(3 + KEEP, False)
        self.assertEqual(self.match.overs, [])

    def test_a_clock_set_back_doesnt_hold_up_the_next_names(self):
        self.start(3600, "N0CALL")
        self.poll(0, False)
        self.start(1, "N0XDM")
        self.assertEqual(self.poll(1.3, True), "N0XDM")


class StoreTests(unittest.TestCase):
    def test_a_file_from_before_talkers_gains_the_columns_and_keeps_its_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "history.db"
            db = sqlite3.connect(path)
            db.execute("CREATE TABLE heard (id INTEGER PRIMARY KEY, node TEXT NOT NULL, source TEXT NOT NULL,"
                       " desc TEXT NOT NULL DEFAULT '', started REAL NOT NULL, ended REAL NOT NULL,"
                       " class TEXT NOT NULL DEFAULT '', linked INTEGER)")
            db.execute("INSERT INTO heard (node, source, started, ended) VALUES (?, 'local', 1.0, 2.0)", (BRIDGE,))
            db.commit()
            db.close()
            for _again in range(2):  # and opening it again changes nothing
                store = HistoryStore(path)
                self.addCleanup(store.close)
                self.assertNotIn("talker", store.recent([BRIDGE])[-1])
            store.add(Keyup(BRIDGE, "local", "", 10.0, 12.0, talker="N0CALL", talker_mode="DMR"))
            rows = store.recent([BRIDGE])
            self.assertEqual([(row.get("talker"), row.get("talker_mode")) for row in rows], [("N0CALL", "DMR"), (None, None)])


class ConfigTests(unittest.TestCase):
    NODES = """\
        [1993]
        host = hub.example
        role = hub
        multinodes = 1988
        {hub}

        [1988]
        role = bridge
        {bridge}
        """

    def load(self, hub="", bridge=""):
        return load_logged(self.NODES.format(hub=hub, bridge=bridge))

    def test_a_bridge_can_name_its_logs_folder(self):
        settings, logged = self.load(bridge="talkers = /var/log/mmdvm")
        self.assertEqual((settings.node_info(BRIDGE).talkers, logged), ("/var/log/mmdvm", []))

    def test_unset_is_off(self):
        settings, logged = self.load()
        self.assertEqual((settings.node_info(BRIDGE).talkers, logged), ("", []))

    def test_elsewhere_and_a_path_that_isnt_a_full_one_are_ignored_with_a_warning(self):
        settings, logged = self.load(hub="talkers = /var/log/mmdvm")
        self.assertEqual(settings.node_info(HUB).talkers, "")
        self.assertEqual(logged, ["nodes.ini [1993]: ignoring talkers (only a bridge's section has it)"])
        settings, logged = self.load(bridge="talkers = yes")
        self.assertEqual(settings.node_info(BRIDGE).talkers, "")
        self.assertEqual(len(logged), 1)
        self.assertIn("ignoring talkers = yes", logged[0])


def site(talkers="", bridge_only=False):
    """A real site (not the demo): a hub, a repeater and a bridge whose log is in ``talkers``."""
    nodes = [NodeConfig(node=BRIDGE, host="hub", port=0, user="demo", password="", label="DMR Bridge",
                        network=NodeInfo(role="bridge", talkers=talkers))]
    if not bridge_only:
        nodes += [NodeConfig(node=HUB, host="hub", port=0, user="demo", password="", label="Hub", network=NodeInfo(role="hub")),
                  NodeConfig(node=RIDGE, host="ridge", port=0, user="demo", password="", label="Ridge Hill",
                             network=NodeInfo(role="repeater"))]
    return Settings(nodes=nodes)


class EngineTests(unittest.IsolatedAsyncioTestCase):
    """The engine's polls with a log on disk: Last heard, the live feed and the hubs' talkers."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name) / "mmdvm"
        self.folder.mkdir()
        self.history = HistoryStore(Path(self.tmp.name) / "history.db")
        self.addCleanup(self.history.close)
        self.engine = self.make(str(self.folder))

    def make(self, talkers, **more):
        return Engine(site(talkers, **more), auth=None, directory=NodeDirectory(
            Path(self.tmp.name) / "astdb.txt", Path(self.tmp.name) / "private.txt", "", 15), history=self.history)

    def log(self, *lines):
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        with (self.folder / f"MMDVM_Bridge-{day}.log").open("a") as file:
            file.write("".join(f"{text}\n" for text in lines))

    async def poll(self, keyed):
        """The bridge's poll, then the hub's, which hears the bridge."""
        conn = {"desc": "", "state": "ESTABLISHED", "direction": "IN", "since_key": 0.1 if keyed else 1, "since_unkey": -1 if keyed else 0.1}
        snapshots = {
            BRIDGE: {"node": BRIDGE, "online": True, "rx_keyed": keyed, "conns": [{**conn, "node": HUB, "ptt": False}]},
            HUB: {"node": HUB, "online": True, "rx_keyed": False, "conns": [{**conn, "node": BRIDGE, "ptt": keyed}]},
        }

        async def answer(node):
            return snapshots[node]

        self.engine._poll_node = answer
        for node in snapshots:
            await self.engine._poll_group([node], set())

    def heard(self):
        """Last heard as a page that asks for the hub alone gets it: a row per transmission, at its origin."""
        return self.engine.heard([HUB], 50)

    async def test_a_talker_is_on_the_live_row_the_hubs_talkers_and_the_stored_row(self):
        await self.poll(False)
        self.log(header(time.time(), "N0CALL"))
        await self.poll(True)
        [live] = self.heard()["live"]
        self.assertEqual((live["node"], live["talker"], live["talker_mode"]), (BRIDGE, "N0CALL", "DMR"))
        self.assertEqual(self.engine.hub.network_view["talkers"], {BRIDGE: {"talker": "N0CALL", "talker_mode": "DMR"}})
        self.log(end(time.time()))
        await self.poll(False)
        self.assertNotIn("talkers", self.engine.hub.network_view)
        data = self.heard()
        self.assertEqual(data["live"], [])
        [row] = data["items"]
        self.assertEqual((row["node"], row["talker"], row["talker_mode"], row["hubs"]), (BRIDGE, "N0CALL", "DMR", [HUB]))
        # The hub's own record of it is an echo, with no talker of its own.
        [echo] = self.history.recent([HUB])
        self.assertNotIn("talker", echo)

    async def test_a_line_that_comes_late_is_saved_and_sent_again(self):
        sent = []
        publish = self.engine.hub.publish_heard

        async def publish_heard(done, live):
            sent.extend(done)
            await publish(done, live)

        self.engine.hub.publish_heard = publish_heard
        self.log("")  # a log with nothing in it yet
        await self.poll(False)
        began = time.time()
        await self.poll(True)
        await self.poll(False)
        [row] = self.heard()["items"]
        self.assertNotIn("talker", row)
        self.log(header(began, "N0CALL"), end(time.time()))
        await self.poll(False)
        [row] = self.heard()["items"]
        self.assertEqual(row["talker"], "N0CALL")
        self.assertEqual([(item["id"], item.get("talker"), item["heard_on"]) for item in sent[-1:]],
                         [(row["id"], "N0CALL", [BRIDGE, HUB])])

    async def test_a_missing_log_leaves_the_row_without_a_name(self):
        with warnings() as logged:
            await self.poll(True)
            await self.poll(False)
        self.assertEqual(len([text for text in logged if "talkers" in text]), 1)
        [row] = self.heard()["items"]
        self.assertNotIn("talker", row)

    async def test_off_by_default_and_the_log_is_never_read(self):
        self.engine = self.make("")
        self.assertIsNone(self.engine.talkers)
        self.log(header(time.time(), "N0CALL"))
        await self.poll(True)
        self.assertNotIn("talkers", self.engine.hub.network_view)
        [live] = self.heard()["live"]
        self.assertFalse({"talker", "talker_mode"} & set(live))

    async def test_a_site_with_only_a_bridge_has_no_talkers(self):
        self.assertIsNone(self.make(str(self.folder), bridge_only=True).talkers)


class DemoTests(unittest.TestCase):
    def test_the_hub_demo_makes_up_its_talkers_and_reads_no_log(self):
        settings = load_settings(HUB_DEMO)
        self.assertEqual(settings.node_info(BRIDGE).talkers, "/var/log/mmdvm")
        settings.demo = True
        engine = Engine(settings, auth=None, directory=None)
        self.assertIsInstance(engine.talkers.sources[BRIDGE], demo_network.TalkerLines)

    def test_each_of_the_scripts_key_ups_has_its_talker(self):
        lines = demo_network.TalkerLines(BRIDGE)
        keys, match = KeyTracker(), TalkerMatch()
        base = NOON - NOON % demo_network.TRAFFIC_CYCLE
        found = []
        for step in range(int(3 * demo_network.TRAFFIC_CYCLE * 2)):
            now = base + step / 2
            snapshot = demo_network.snapshot(BRIDGE, now)
            match.hear(lines.read(now))
            finished, _changed = keys.observe(snapshot, now)
            match.name(keys.open.get((BRIDGE, "local")), unkeyed=not snapshot["rx_keyed"], now=now)
            found += [keyup.talker for keyup in finished if keyup.source == "local"]
        self.assertCountEqual(found, demo_network.DIGITAL_TALKERS)


class NamesTests(unittest.TestCase):
    def test_only_a_live_key_up_with_a_name_is_told(self):
        keys = KeyTracker()
        talkers = DigitalTalkers(keys, {BRIDGE: demo_network.TalkerLines(BRIDGE)})
        self.assertEqual(talkers.now(), {})
        keys.open[(BRIDGE, "local")] = Keyup(BRIDGE, "local", "", NOON, seen=NOON)
        self.assertEqual(talkers.now(), {})
        keys.open[(BRIDGE, "local")].talker, keys.open[(BRIDGE, "local")].talker_mode = "N0CALL", "DMR"
        self.assertEqual(talkers.now(), {BRIDGE: {"talker": "N0CALL", "talker_mode": "DMR"}})


if __name__ == "__main__":
    unittest.main()
