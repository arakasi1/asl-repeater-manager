"""The count of a node's time-out (#377): how long it has transmitted without a break, as app_rpt's ``totime`` counts."""

import unittest

from asl_rm.timeout_count import ARMED, RESET, TIMED_OUT, TimeoutCounts, parse_state

NODE = "1990"


class CountCase(unittest.TestCase):
    def setUp(self):
        self.counts = TimeoutCounts([NODE])

    def poll(self, now, keyed, online=True):
        self.counts.polled(NODE, online, keyed, now)

    def shown(self, now):
        return self.counts.shown(NODE, now)


class TransmitterTests(CountCase):
    def test_it_runs_from_the_first_poll_that_sees_the_transmitter_up_across_talkers(self):
        self.poll(100.0, False)
        self.assertEqual(self.shown(100.0), {})
        for now in (101.0, 102.0, 105.0, 110.0):
            self.poll(now, True)
        self.assertEqual(self.shown(110.0), {"tx_since": 101.0})

    def test_a_drop_starts_it_over(self):
        for now, keyed in ((100.0, True), (105.0, False), (106.0, True)):
            self.poll(now, keyed)
        self.assertEqual(self.shown(106.0), {"tx_since": 106.0})

    def test_a_drop_shorter_than_a_poll_seen_as_key_events_starts_it_over(self):
        self.poll(100.0, True)
        self.poll(105.0, True)
        self.counts.keyed(NODE, False, 105.2)
        self.assertEqual(self.shown(105.2), {})
        self.counts.keyed(NODE, True, 105.3)
        self.poll(105.4, True)
        self.assertEqual(self.shown(105.4), {"tx_since": 105.3})

    def test_a_repeated_key_event_changes_nothing(self):
        self.counts.keyed(NODE, True, 100.0)
        self.counts.keyed(NODE, True, 103.0)
        self.poll(103.1, True)
        self.assertEqual(self.shown(103.1), {"tx_since": 100.0})

    def test_a_node_that_was_away_or_unread_for_long_counts_from_the_poll_that_sees_it_again(self):
        self.poll(100.0, True)
        self.poll(101.0, False, online=False)
        self.assertEqual(self.shown(101.0), {})
        self.poll(103.0, True)
        self.assertEqual(self.shown(103.0), {"tx_since": 103.0})
        self.assertEqual(self.shown(150.0), {})  # polls stopped
        self.poll(150.0, True)
        self.assertEqual(self.shown(150.0), {"tx_since": 150.0})

    def test_a_node_with_no_time_out_has_no_count(self):
        self.counts.polled("1991", True, True, 100.0)
        self.counts.keyed("1991", True, 100.0)
        self.counts.read("1991", TIMED_OUT, 100.0)
        self.assertEqual(self.counts.shown("1991", 100.0), {})
        self.assertFalse(self.counts.wanted("1991"))


class NodeStatTests(CountCase):
    def test_a_reset_while_the_hang_time_holds_the_transmitter_up_starts_it_over(self):
        self.poll(100.0, True)
        self.counts.read(NODE, ARMED, 101.0)
        self.assertEqual(self.shown(101.0), {"tx_since": 100.0})
        self.counts.read(NODE, RESET, 105.0)
        self.poll(105.5, True)
        self.assertEqual(self.shown(105.5), {})  # nothing runs while it is reset
        self.counts.read(NODE, RESET, 106.0)
        self.counts.read(NODE, ARMED, 107.0)
        self.poll(107.5, True)
        # It began between the last reset and this answer: early at worst, never late.
        self.assertEqual(self.shown(107.5), {"tx_since": 106.0})

    def test_a_missed_reset_leaves_it_running(self):
        self.poll(100.0, True)
        for now in (101.0, 109.0):
            self.counts.read(NODE, ARMED, now)
        self.poll(109.5, True)
        self.assertEqual(self.shown(109.5), {"tx_since": 100.0})

    def test_an_answer_asked_for_before_the_transmitter_came_up_says_nothing_of_it(self):
        self.poll(100.0, False)
        self.counts.keyed(NODE, True, 100.3)
        self.counts.read(NODE, RESET, 100.0)
        self.poll(100.4, True)
        self.assertEqual(self.shown(100.4), {"tx_since": 100.3})

    def test_timed_out_stays_with_the_transmitter_down_until_nodestat_says_otherwise(self):
        self.poll(100.0, True)
        self.counts.read(NODE, TIMED_OUT, 105.0)
        self.poll(105.5, True)
        self.assertEqual(self.shown(105.5), {"timed_out": True})
        for now in (108.0, 115.0):
            self.poll(now, False)
            self.counts.read(NODE, TIMED_OUT, now)
        self.assertEqual(self.shown(115.0), {"timed_out": True})
        self.counts.read(NODE, RESET, 116.0)
        self.assertEqual(self.shown(116.0), {})

    def test_someone_talking_as_it_clears_gets_a_fresh_count(self):
        self.poll(100.0, True)
        self.counts.read(NODE, TIMED_OUT, 101.0)
        self.counts.read(NODE, ARMED, 102.0)
        self.poll(102.1, True)
        self.assertEqual(self.shown(102.1), {"tx_since": 101.0})


class UnreadTests(CountCase):
    def test_without_nodestat_transmitter_drops_alone_count_and_it_says_so(self):
        self.poll(100.0, True)
        self.counts.read(NODE, None, 100.0)
        self.poll(101.0, True)
        self.assertEqual(self.shown(101.0), {"tx_since": 100.0, "unread": True})
        self.counts.read(NODE, ARMED, 110.0)
        self.assertEqual(self.shown(101.0), {"tx_since": 100.0})

    def test_a_count_that_was_reset_goes_on_from_there(self):
        self.poll(100.0, True)
        self.counts.read(NODE, RESET, 105.0)
        self.counts.read(NODE, None, 106.0)
        self.poll(106.1, True)
        self.assertEqual(self.shown(106.1), {"tx_since": 105.0, "unread": True})

    def test_timed_out_outlasts_a_failed_read_until_it_transmits_again(self):
        self.poll(100.0, True)
        self.counts.read(NODE, TIMED_OUT, 101.0)
        self.poll(102.0, False)
        self.counts.read(NODE, None, 102.0)
        self.assertEqual(self.shown(102.0), {"timed_out": True})
        self.poll(104.0, True)
        self.assertEqual(self.shown(104.0), {"tx_since": 104.0, "unread": True})


    def test_timed_out_ends_when_reads_begin_to_fail_after_it_transmits_again(self):
        self.poll(100.0, True)
        self.counts.read(NODE, TIMED_OUT, 101.0)
        self.poll(102.0, False)
        self.poll(103.0, True)
        self.assertEqual(self.shown(103.0), {"timed_out": True})  # a good read may still say so
        self.counts.read(NODE, None, 103.0)
        self.assertEqual(self.shown(103.0), {"tx_since": 103.0, "unread": True})

    def test_timed_out_outlasts_a_failed_read_while_it_still_transmits_its_message(self):
        self.poll(100.0, True)
        self.counts.read(NODE, TIMED_OUT, 101.0)
        self.counts.read(NODE, None, 102.0)
        self.assertEqual(self.shown(102.0), {"timed_out": True})


class WantedTests(CountCase):
    """When NodeStat is worth asking: while it transmits or is timed out, and once after, in case that drop was a time-out."""

    def test_while_it_transmits_and_until_an_answer_after_the_drop(self):
        self.assertFalse(self.counts.wanted(NODE))  # never polled
        self.poll(100.0, False)
        self.assertTrue(self.counts.wanted(NODE))  # it may have timed out before this started
        self.counts.read(NODE, RESET, 100.0)
        self.assertFalse(self.counts.wanted(NODE))
        self.poll(101.0, True)
        self.counts.read(NODE, ARMED, 101.0)
        self.assertTrue(self.counts.wanted(NODE))
        self.poll(103.0, False)
        self.counts.read(NODE, ARMED, 102.5)  # asked before the drop
        self.assertTrue(self.counts.wanted(NODE))
        self.counts.read(NODE, RESET, 103.0)
        self.assertFalse(self.counts.wanted(NODE))

    def test_all_the_while_it_is_timed_out(self):
        self.poll(100.0, True)
        self.poll(103.0, False)
        self.counts.read(NODE, TIMED_OUT, 103.0)
        self.counts.read(NODE, None, 104.0)
        self.assertTrue(self.counts.wanted(NODE))

    def test_a_node_that_refuses_is_left_alone_while_quiet(self):
        self.poll(100.0, False)
        self.counts.read(NODE, None, 100.0)
        self.assertFalse(self.counts.wanted(NODE))


class StateTests(unittest.TestCase):
    def test_the_three_states_and_nothing_else(self):
        reply = "Response: Success\r\nTimeOutTimer: ENABLED\r\nTimeOutTimerState: {}\r\nIdentifierState: CLEAN\r\n\r\n"
        # As app_rpt's rpt_manager.c prints them.
        self.assertEqual([parse_state(reply.format(text)) for text in ("TIMED OUT!", "ARMED", "RESET", "N/A")],
                         [TIMED_OUT, ARMED, RESET, None])
        self.assertIsNone(parse_state("Response: Error\r\nMessage: Permission denied\r\n\r\n"))


if __name__ == "__main__":
    unittest.main()
