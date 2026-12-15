"""Unanswered key-ups (fork feature): a key-up with no other on the same hub within the quiet that ends a QSO."""

import unittest
from pathlib import Path
from unittest import mock

from smelite.history import HistoryStore, Keyup

import test_daily_totals
from test_qsos import EVENT, HUB, MESA, OUTSIDE, RIDGE, QsoCase, at, keyup
from test_stats_page import StatsApiCase
from test_stats_page import stock_settings as stats_stock_settings

NOON = at("2026-12-09T12:00:00")
# Well past the five minutes someone has to answer.
LATER = NOON + 3600
DAY, NEXT_DAY = "2026-12-09", "2026-12-10"


class UnansweredCase(QsoCase):
    def unanswered(self, now=LATER, node=HUB):
        return self.on(now, node, "unanswered")

    def past(self, day=DAY, node=HUB, now=None):
        """A day's figure as the Stats page reads it, a day after it by default."""
        now = at(f"{day}T23:00:00") + 86400 if now is None else now
        return self.totals.range(day, day, now=now)["total"][node]["unanswered"]


class HubTests(UnansweredCase):
    def test_a_lone_key_up_is_one_unanswered_whatever_its_length(self):
        self.send(keyup(RIDGE, NOON, 120.0))
        self.assertEqual((self.unanswered(), self.on(LATER, HUB)), (1, 0))

    def test_a_reply_on_another_repeater_in_the_hub_makes_it_a_qso_instead(self):
        self.send(keyup(RIDGE, NOON), keyup(MESA, NOON + 200))
        self.assertEqual((self.unanswered(), self.on(LATER, HUB)), (0, 1))

    def test_an_outside_talkers_lone_key_up_counts_and_its_reply_answers(self):
        self.send(keyup(HUB, NOON, source=OUTSIDE))
        self.send(keyup(RIDGE, NOON + 1000), keyup(HUB, NOON + 1030, source=OUTSIDE))
        self.assertEqual(self.unanswered(), 1)

    def test_a_reply_five_minutes_later_or_more_is_another_unanswered_key_up(self):
        self.send(keyup(RIDGE, NOON), keyup(MESA, NOON + 305))
        self.assertEqual(self.unanswered(), 2)

    def test_a_kerchunk_neither_answers_it_nor_breaks_the_quiet_nor_is_one_itself(self):
        # Four minutes between each: the kerchunk answers neither, and neither answers the other.
        self.send(keyup(RIDGE, NOON), keyup(MESA, NOON + 240, 1.0, kerchunk=True), keyup(MESA, NOON + 480))
        self.assertEqual(self.unanswered(), 2)

    def test_a_key_up_on_another_hub_is_no_answer(self):
        self.send(keyup(RIDGE, NOON), keyup(MESA, NOON + 30, hubs=[EVENT]))
        self.assertEqual((self.unanswered(), self.unanswered(node=EVENT)), (1, 1))

    def test_a_key_up_right_after_a_qso_belongs_to_it(self):
        self.send(keyup(RIDGE, NOON), keyup(MESA, NOON + 30), keyup(RIDGE, NOON + 300))
        self.assertEqual(self.unanswered(), 0)


class WaitingTests(UnansweredCase):
    """It counts once nobody can answer it any more, with no later key-up needed, and never before."""

    def test_it_counts_once_the_quiet_has_passed_and_not_before(self):
        self.send(keyup(RIDGE, NOON))  # ends at 5 s
        self.assertEqual([self.unanswered(NOON + after) for after in (6, 200, 304)], [0, 0, 0])
        self.assertEqual(self.unanswered(NOON + 311), 1)

    def test_a_range_leaves_it_out_until_then_too(self):
        self.send(keyup(RIDGE, NOON))
        self.assertEqual([self.past(now=NOON + after) for after in (200, 311)], [0, 1])

    def test_a_long_answer_still_going_when_the_quiet_has_passed_keeps_it_waiting(self):
        self.send(keyup(RIDGE, NOON))
        answer = keyup(MESA, NOON + 290, 180.0)
        self.totals.hearing([{**answer, "live": True}])
        self.assertEqual(self.unanswered(NOON + 400), 0)
        self.totals.hearing([])
        self.send(answer)
        self.assertEqual((self.unanswered(NOON + 471), self.on(NOON + 471, HUB)), (0, 1))

    def test_a_key_up_going_on_elsewhere_or_begun_too_late_keeps_nothing_waiting(self):
        self.send(keyup(RIDGE, NOON))
        self.totals.hearing([keyup(MESA, NOON + 290, hubs=[EVENT]), keyup(MESA, NOON + 306)])
        self.assertEqual(self.unanswered(NOON + 400), 1)

    def test_a_long_answer_counts_though_a_later_key_up_ended_first(self):
        self.send(keyup(RIDGE, NOON))
        answer = keyup(HUB, NOON + 200, 400.0, source=OUTSIDE)
        self.totals.hearing([answer])
        self.send(keyup(MESA, NOON + 400))
        self.assertEqual(self.unanswered(NOON + 420), 0)
        self.totals.hearing([])
        self.send(answer)
        self.assertEqual(self.unanswered(), 0)


class MidnightTests(UnansweredCase):
    """It belongs to the day it started, like a QSO."""

    def test_a_lone_key_up_just_before_midnight_counts_on_its_own_day(self):
        self.send(keyup(RIDGE, at(f"{DAY}T23:59:58")))
        after = at(f"{NEXT_DAY}T00:06:00")
        self.assertEqual((self.past(now=after), self.unanswered(after)), (1, 0))
        # Until it can't be answered any more, the finished day doesn't hold it yet.
        self.assertEqual(self.past(now=at(f"{NEXT_DAY}T00:01:00")), 0)

    def test_one_answered_just_after_midnight_counts_on_neither_day(self):
        self.send(keyup(RIDGE, at(f"{DAY}T23:59:00")), keyup(MESA, at(f"{NEXT_DAY}T00:01:00")))
        after = at(f"{NEXT_DAY}T01:00:00")
        self.assertEqual((self.past(now=after), self.unanswered(after)), (0, 0))
        self.assertEqual(self.totals.range(DAY, DAY)["total"][HUB]["qsos"], 1)


class AloneTests(UnansweredCase):
    """A repeater in no hub is judged on what it heard itself."""

    def test_a_lone_key_up_on_a_repeater_in_no_hub_counts_on_the_repeater(self):
        self.send(keyup(RIDGE, NOON, hubs=()), keyup(MESA, NOON + 30, hubs=()))
        self.assertEqual([self.unanswered(node=node) for node in (RIDGE, MESA, HUB)], [1, 1, 0])

    def test_a_reply_on_its_own_receiver_answers_it_and_a_kerchunk_does_not(self):
        self.send(keyup(RIDGE, NOON, hubs=()), keyup(RIDGE, NOON + 30, hubs=()))
        self.send(keyup(MESA, NOON, hubs=()), keyup(MESA, NOON + 30, 1.0, hubs=(), kerchunk=True))
        self.assertEqual([self.unanswered(node=node) for node in (RIDGE, MESA)], [0, 1])

    def test_a_reply_over_a_link_answers_it_but_link_audio_alone_is_not_its_key_up(self):
        self.send(keyup(RIDGE, NOON, hubs=()), keyup(RIDGE, NOON + 30, source=OUTSIDE, hubs=()))
        self.send(keyup(MESA, NOON, source=OUTSIDE, hubs=()))
        self.assertEqual([self.unanswered(node=node) for node in (RIDGE, MESA)], [0, 0])

    def test_a_repeater_linked_straight_to_another_gets_its_answers(self):
        call = {**keyup(RIDGE, NOON, hubs=()), "heard_on": [RIDGE, MESA]}
        answer = {**keyup(MESA, NOON + 30, hubs=()), "heard_on": [MESA, RIDGE]}
        self.send(call, answer)
        self.assertEqual([self.unanswered(node=node) for node in (RIDGE, MESA)], [0, 0])

    def test_in_a_hub_the_hub_judges_it_and_the_repeater_has_none(self):
        self.send(keyup(RIDGE, NOON))
        self.assertEqual([self.unanswered(node=node) for node in (HUB, RIDGE)], [1, 0])

    def test_a_call_made_before_joining_a_hub_is_answered_by_what_it_hears_there(self):
        self.send(keyup(RIDGE, NOON, hubs=()))
        # Ridge Hill joins the hub; Mesa Peak, then an outside station, talk there.
        for who, after in (({"node": MESA}, 60), ({"node": HUB, "source": OUTSIDE}, 90)):
            self.send({**keyup(started=NOON + after, **who), "heard_on": [who["node"], HUB, RIDGE]})
        self.assertEqual([self.unanswered(node=node) for node in (RIDGE, HUB)], [0, 0])

    def test_a_call_made_before_joining_that_nothing_answers_stays_the_repeaters(self):
        self.send(keyup(RIDGE, NOON, hubs=()))
        self.send({**keyup(MESA, NOON + 400), "heard_on": [MESA, HUB, RIDGE]})
        self.assertEqual([self.unanswered(node=node) for node in (RIDGE, HUB)], [1, 1])

    def test_a_key_up_just_after_leaving_a_hub_goes_on_from_what_was_heard_there(self):
        self.send(keyup(MESA, NOON), {**keyup(MESA, NOON + 30), "heard_on": [MESA, HUB, RIDGE]})
        self.send(keyup(RIDGE, NOON + 60, hubs=()))
        self.assertEqual([self.unanswered(node=node) for node in (RIDGE, HUB)], [0, 0])


class RestartTests(UnansweredCase):
    """The stored Last heard rows and totals are enough to get it right, whenever the service stopped."""

    def setUp(self):
        super().setUp()
        self.history = HistoryStore(Path(self.tmp.name) / "history.db")

    def tearDown(self):
        self.history.close()
        super().tearDown()

    def rf(self, repeater, started, seconds=5.0, hubs=(HUB,)):
        """An RF key-up on a repeater, as it and its hubs store it; the transmission it makes."""
        for node, source in ((repeater, "local"), *((hub, repeater) for hub in hubs)):
            self.history.add(Keyup(node=node, source=source, desc="", started=started, ended=started + seconds))
        return keyup(repeater, started, seconds, hubs=hubs)

    def restart(self, now):
        self.totals = self.make()
        self.totals.rebuild(self.history, now)

    def test_a_restart_inside_the_quiet_counts_it_once_later(self):
        self.send(self.rf(RIDGE, NOON))
        self.restart(NOON + 60)
        self.assertEqual([self.unanswered(NOON + after) for after in (61, 311)], [0, 1])

    def test_a_reply_after_a_restart_still_answers_it(self):
        self.send(self.rf(RIDGE, NOON))
        self.restart(NOON + 60)
        self.send(self.rf(MESA, NOON + 90))
        self.assertEqual((self.unanswered(), self.on(LATER, HUB)), (0, 1))

    def test_stopped_inside_the_quiet_before_midnight_and_started_days_later(self):
        self.send(self.rf(RIDGE, at(f"{DAY}T23:58:00")), self.rf(MESA, at(f"{DAY}T23:58:30"), hubs=()))
        self.restart(at("2026-12-13T09:00:00"))
        self.assertEqual([self.past(node=node) for node in (HUB, MESA)], [1, 1])

    def test_a_restart_just_after_midnight_neither_loses_nor_doubles_it(self):
        self.send(self.rf(RIDGE, at(f"{DAY}T23:58:00")))
        for minute in (1, 2):
            self.restart(at(f"{NEXT_DAY}T00:0{minute}:00"))
        self.assertEqual(self.past(now=at(f"{NEXT_DAY}T00:02:30")), 0)
        self.assertEqual(self.past(now=at(f"{NEXT_DAY}T00:04:00")), 1)
        self.assertEqual(self.unanswered(at(f"{NEXT_DAY}T00:04:00")), 0)

    def test_a_reply_after_midnight_and_a_restart_makes_it_yesterdays_qso(self):
        self.send(self.rf(RIDGE, at(f"{DAY}T23:59:00")))
        self.restart(at(f"{NEXT_DAY}T00:01:00"))
        self.send(self.rf(MESA, at(f"{NEXT_DAY}T00:02:00")))
        after = at(f"{NEXT_DAY}T01:00:00")
        self.assertEqual((self.past(now=after), self.unanswered(after)), (0, 0))
        self.assertEqual([self.totals.range(DAY, DAY)["total"][node]["qsos"] for node in (HUB, RIDGE, MESA)], [1, 1, 1])

    def test_a_qso_whose_first_key_up_is_far_before_midnight_is_not_counted_again(self):
        # 23:49:58 and 23:55:05 are one QSO, counted on the 9th; a restart must not take the second for a lone key-up.
        self.send(self.rf(RIDGE, at(f"{DAY}T23:49:58"), 12.0), self.rf(MESA, at(f"{DAY}T23:55:05")))
        self.restart(at(f"{NEXT_DAY}T00:00:01"))
        self.send(self.rf(RIDGE, at(f"{NEXT_DAY}T00:00:04")))
        self.assertEqual(self.totals.range(DAY, DAY)["total"][HUB]["qsos"], 1)
        self.assertEqual(self.past(now=at(f"{NEXT_DAY}T01:00:00")), 0)


class UncountedTests(UnansweredCase):
    """Days from before unanswered key-ups were counted say so (None), never 0."""

    def old_day(self, day, keyups=20):
        self.store.add({(day, HUB, "keyups"): keyups, (day, RIDGE, "keyups"): keyups})

    def test_a_day_from_before_is_not_counted_and_a_quiet_one_is_none(self):
        self.old_day("2026-12-01")
        found = self.totals.range("2026-12-01", "2026-12-02")
        self.assertEqual([[period["nodes"][node]["unanswered"] for node in (HUB, RIDGE)] for period in found["periods"]],
                         [[None, None], [0, 0]])
        self.assertEqual([period["unanswered_uncounted_days"] for period in found["periods"]], [1, 0])
        self.assertEqual((found["total"][HUB]["unanswered"], found["unanswered_uncounted_days"]), (None, 1))

    def test_a_day_counted_with_none_unanswered_is_zero(self):
        self.send(keyup(RIDGE, NOON), keyup(MESA, NOON + 30))
        self.assertEqual(self.past(), 0)

    def test_a_range_with_both_gives_the_counted_days_and_how_many_are_not(self):
        self.old_day("2026-12-07")
        self.old_day("2026-12-08")
        self.send(keyup(RIDGE, NOON))
        found = self.totals.range("2026-12-07", DAY)
        self.assertEqual((found["total"][HUB]["unanswered"], found["unanswered_uncounted_days"]), (1, 2))

    def test_a_day_already_begun_when_counting_starts_stays_not_counted(self):
        self.old_day(DAY)
        self.send(keyup(RIDGE, NOON))
        self.assertIsNone(self.past())


class PageTests(unittest.IsolatedAsyncioTestCase):
    """The engine tells pages once nobody can answer any more, and live counts match a rebuild."""

    # The daily totals tests' engine, polls and page; their tests stay there.
    asyncSetUp = test_daily_totals.EngineTests.asyncSetUp
    asyncTearDown = test_daily_totals.EngineTests.asyncTearDown
    engine = test_daily_totals.EngineTests.engine
    poll = test_daily_totals.EngineTests.poll

    async def key_up(self, engine, node, now, seconds=5.0, hub=None):
        links = [(hub, False)] if hub else []
        with mock.patch("time.time", return_value=now):
            await self.poll(engine, node, rx=True, links=links)
            if hub:
                await self.poll(engine, hub, links=[(node, True)])
        with mock.patch("time.time", return_value=now + seconds):
            await self.poll(engine, node, links=links)
            if hub:
                await self.poll(engine, hub, links=[(node, False)])

    async def tick(self, engine, now):
        with mock.patch("time.time", return_value=now):
            await engine._flush_totals()

    async def test_the_page_hears_of_it_with_no_key_up_after_it(self):
        engine, page = self.engine(test_daily_totals.network_settings())
        await self.tick(engine, NOON)
        await self.key_up(engine, RIDGE, NOON, hub=HUB)
        self.assertEqual(page.today()[-1]["nodes"][HUB]["unanswered"], 0)
        # A poll's round inside the minute between saves.
        await self.tick(engine, NOON + 270)
        await self.tick(engine, NOON + 312)
        self.assertEqual(page.today()[-1]["nodes"][HUB]["unanswered"], 1)

    async def test_an_answer_still_keyed_when_the_quiet_has_passed_keeps_it_off_the_page(self):
        engine, page = self.engine(test_daily_totals.network_settings())
        await self.key_up(engine, RIDGE, NOON, hub=HUB)
        with mock.patch("time.time", return_value=NOON + 280):
            await self.poll(engine, HUB, links=[(OUTSIDE, True)])
        for after in (312, 400):
            await self.tick(engine, NOON + after)
            self.assertEqual(page.today()[-1]["nodes"][HUB]["unanswered"], 0)
        with mock.patch("time.time", return_value=NOON + 410):
            await self.poll(engine, HUB, links=[(OUTSIDE, False)])
        await self.tick(engine, NOON + 800)
        self.assertEqual((page.today()[-1]["nodes"][HUB]["unanswered"], page.today()[-1]["nodes"][HUB]["qsos"]), (0, 1))

    async def test_a_relay_the_hub_shows_late_is_the_hubs_live_as_on_a_rebuild(self):
        engine, _page = self.engine(test_daily_totals.network_settings())
        with mock.patch("time.time", return_value=NOON):
            await self.poll(engine, RIDGE, rx=True, links=[(HUB, False)])
        with mock.patch("time.time", return_value=NOON + 3):
            await self.poll(engine, RIDGE, links=[(HUB, False)])  # nobody has heard it on a hub yet
        with mock.patch("time.time", return_value=NOON + 3.4):
            await self.poll(engine, HUB, links=[(RIDGE, True)])
        with mock.patch("time.time", return_value=NOON + 3.8):
            await self.poll(engine, HUB, links=[(RIDGE, False)])
        with mock.patch("time.time", return_value=LATER):
            live = engine.daily.today(LATER)["nodes"]
            await engine.rebuild_totals()
            rebuilt = engine.daily.today(LATER)["nodes"]
        self.assertEqual([live[node]["unanswered"] for node in (HUB, RIDGE)], [1, 0])
        self.assertEqual([rebuilt[node]["unanswered"] for node in (HUB, RIDGE)], [1, 0])

    async def test_a_site_with_repeaters_and_no_hubs_gets_it_per_repeater(self):
        settings = test_daily_totals.network_settings()
        settings.nodes = [node for node in settings.nodes if node.node == RIDGE]
        engine, page = self.engine(settings)
        await self.key_up(engine, RIDGE, NOON)
        await self.tick(engine, NOON + 312)
        self.assertEqual(page.today()[-1]["nodes"][RIDGE]["unanswered"], 1)

    async def test_a_site_without_roles_counts_and_sends_nothing_of_it(self):
        engine, page = self.engine(stats_stock_settings())
        await self.key_up(engine, "1999", NOON)
        await self.tick(engine, LATER)
        self.assertEqual(page.today(), [])
        self.assertNotIn("unanswered", engine.daily.today(LATER)["nodes"]["1999"])
        self.assertEqual({metric for _day, _node, metric, _value in self.store.rows(DAY, DAY)}, {"keyups", "talk_seconds"})


class StatsPageTests(StatsApiCase):
    async def test_the_stats_page_gets_the_figure_and_the_days_without_one(self):
        self.totals.add({("2026-12-07", HUB, "keyups"): 4})
        started = at("2026-12-09T08:00:00")
        self.engine.daily.count([], [{**Keyup(node=RIDGE, source="local", desc="", started=started, ended=started + 5).as_dict(),
                                      "hubs": [HUB], "kerchunk": False}])
        body = await self.get("period=week")
        self.assertEqual((body["current"]["total"][HUB]["unanswered"], body["current"]["unanswered_uncounted_days"]), (1, 1))
        self.assertEqual([period["nodes"][HUB]["unanswered"] for period in body["current"]["periods"]], [None, 0, 1, 0])
        self.assertEqual(body["previous"]["total"][HUB]["unanswered"], 0)


class StockStatsPageTests(StatsApiCase):
    @staticmethod
    def make_settings():
        return stats_stock_settings(stats_page="yes")

    async def test_a_site_without_roles_gets_the_same_reply(self):
        self.keyups("2026-12-09", node="1999")
        body = await self.get("period=week")
        for found in (body["current"], body["previous"], *body["current"]["periods"]):
            self.assertNotIn("unanswered_uncounted_days", found)
        self.assertEqual(sorted(body["current"]["total"]["1999"]), ["kerchunks", "keyups", "talk_seconds", "tx_seconds"])


if __name__ == "__main__":
    unittest.main()
