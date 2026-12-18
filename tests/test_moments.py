"""Moments (fork feature: stats redesign, arakasi1/sm-elite#235): when each no-reply and kerchunk happened, for the
Stats page's timeline."""

import unittest
from pathlib import Path
from unittest import mock

from smelite.history import HistoryStore, Keyup

from test_qsos import HUB, MESA, OUTSIDE, RIDGE, QsoCase, at, keyup
from test_stats_page import StatsApiCase, stock_settings

# This week (the Stats page's clock is Thursday 10 December 2026, midday).
TUESDAY = "2026-12-08"


def sent(node, started, seconds=5.0, hubs=(HUB,), kerchunk=False, source="local"):
    """A finished transmission as the network tracker hands it to the totals."""
    item = Keyup(node=node, source=source, desc="", started=started, ended=started + seconds).as_dict()
    return {**item, "hubs": list(hubs), "kerchunk": kerchunk}


def stamp(text):
    """The API's stamp for a Denver wall-clock time in December."""
    return f"{text}-07:00"


class ApiTests(StatsApiCase):
    """``moments`` and ``detail_from`` in GET /api/stats, as counted live."""

    def send(self, *items):
        for item in items:
            self.engine.daily.count([], [item])

    async def moments(self, query="period=week"):
        return (await self.get(query))["moments"][HUB]

    async def test_a_no_reply_and_a_kerchunk_are_moments_on_the_hub(self):
        self.send(sent(RIDGE, at(f"{TUESDAY}T08:00:00")),
                  sent(RIDGE, at(f"{TUESDAY}T09:30:00"), 1.0, kerchunk=True))
        self.assertEqual(await self.moments(), [
            {"at": stamp(f"{TUESDAY}T08:00:00"), "node": RIDGE, "kind": "no_reply"},
            {"at": stamp(f"{TUESDAY}T09:30:00"), "node": RIDGE, "kind": "kerchunk"},
        ])

    async def test_a_key_up_answered_later_leaves_no_moment(self):
        self.send(sent(RIDGE, at(f"{TUESDAY}T08:00:00")), sent(RIDGE, at(f"{TUESDAY}T08:01:00")))
        self.assertEqual(await self.moments(), [])

    async def test_a_key_up_and_its_answer_counted_together_leave_no_moment(self):
        first = sent(RIDGE, at(f"{TUESDAY}T08:00:00"))
        self.engine.daily.count([], [first, sent(RIDGE, at(f"{TUESDAY}T08:01:00"))])
        self.assertEqual(await self.moments(), [])

    async def test_an_outside_callers_no_reply_names_the_outside_node(self):
        self.send(sent(HUB, at(f"{TUESDAY}T08:00:00"), source=OUTSIDE))
        self.assertEqual([item["node"] for item in await self.moments()], [OUTSIDE])

    async def test_a_kerchunk_on_a_repeater_in_no_hub_is_on_no_timeline(self):
        self.send(sent(RIDGE, at(f"{TUESDAY}T08:00:00"), 1.0, hubs=(), kerchunk=True))
        body = await self.get("period=week")
        self.assertEqual(body["moments"], {HUB: []})
        # It was counted all the same: the day has detail.
        self.assertEqual(body["detail_from"], TUESDAY)

    async def test_a_key_up_still_waiting_for_an_answer_is_not_shown(self):
        # The page's clock is 12:00: a minute ago, so someone may still answer it.
        self.send(sent(RIDGE, at(f"{TUESDAY}T08:00:00")), sent(RIDGE, at("2026-12-10T11:59:00")))
        self.assertEqual([item["at"] for item in await self.moments()], [stamp(f"{TUESDAY}T08:00:00")])

    async def test_day_and_month_have_them_and_a_year_does_not(self):
        self.send(sent(RIDGE, at("2026-12-01T08:00:00")), sent(RIDGE, at(f"{TUESDAY}T08:00:00")))
        self.assertEqual(len(await self.moments(f"period=day&day={TUESDAY}")), 1)
        self.assertEqual(len(await self.moments("period=month")), 2)
        year = await self.get("period=year")
        self.assertNotIn("moments", year)
        self.assertEqual(year["detail_from"], "2026-12-01")

    async def test_detail_from_is_the_first_day_counted_with_moments(self):
        self.assertIsNone((await self.get("period=week"))["detail_from"])
        # A day from before moments were kept has figures but no detail.
        self.totals.add({("2026-12-02", HUB, "keyups"): 4})
        self.send(sent(RIDGE, at(f"{TUESDAY}T08:00:00"), 30.0), sent(RIDGE, at(f"{TUESDAY}T08:01:00")))
        body = await self.get("period=week")
        self.assertEqual((body["moments"][HUB], body["detail_from"]), ([], TUESDAY))

    async def test_a_restart_does_not_count_todays_moments_again(self):
        today = "2026-12-10"
        for started, seconds in ((at(f"{today}T08:00:00"), 5.0), (at(f"{today}T09:00:00"), 1.0)):
            for node, source in ((RIDGE, "local"), (HUB, RIDGE)):
                self.history.add(Keyup(node=node, source=source, desc="", started=started, ended=started + seconds))
            self.send(sent(RIDGE, started, seconds, kerchunk=seconds < 1.5))
        before = await self.moments(f"period=day&day={today}")
        self.engine.daily.rebuild(self.history, at(f"{today}T12:00:00"))
        self.assertEqual(await self.moments(f"period=day&day={today}"), before)
        self.assertEqual([item["kind"] for item in before], ["no_reply", "kerchunk"])

    def store(self, *moments):
        self.totals.change_moments({moment: 1 for moment in moments})

    async def test_the_cap_counts_only_this_hubs_moments(self):
        # Hub-less kerchunks and another hub's moments, more than the cap, read after this hub's two.
        self.store((TUESDAY, at(f"{TUESDAY}T08:00:00"), HUB, RIDGE, "no_reply"),
                   (TUESDAY, at(f"{TUESDAY}T08:05:00"), HUB, RIDGE, "kerchunk"),
                   *((TUESDAY, at(f"{TUESDAY}T09:0{minute}:00"), hub, RIDGE, "kerchunk")
                     for minute in range(3) for hub in ("", "1997")))
        with mock.patch("smelite.totals.MOST_MOMENTS", 2):
            body = await self.get("period=week")
        self.assertFalse(body["moments_cut"])
        self.assertEqual([item["at"] for item in body["moments"][HUB]],
                         [stamp(f"{TUESDAY}T08:00:00"), stamp(f"{TUESDAY}T08:05:00")])

    async def test_the_cap_leaves_out_the_oldest(self):
        # All on one day, so the order within the day decides which go; stored newest first, so the order they were
        # stored in doesn't.
        self.store(*((TUESDAY, at(f"{TUESDAY}T0{hour}:00:00"), HUB, RIDGE, "no_reply") for hour in range(4, 0, -1)))
        with mock.patch("smelite.totals.MOST_MOMENTS", 2):
            body = await self.get("period=week")
        self.assertTrue(body["moments_cut"])
        self.assertEqual([item["at"] for item in body["moments"][HUB]],
                         [stamp(f"{TUESDAY}T03:00:00"), stamp(f"{TUESDAY}T04:00:00")])


class StockTests(StatsApiCase):
    """A site without roles has no hubs, so nothing to mark: the reply is as it was."""

    make_settings = staticmethod(lambda: stock_settings(stats_page="yes"))

    async def test_a_site_without_roles_gets_no_moments(self):
        item = sent("1999", at(f"{TUESDAY}T08:00:00"), 1.0, hubs=(), kerchunk=True)
        self.engine.daily.count([item], [item])
        body = await self.get("period=week")
        self.assertFalse({"moments", "moments_cut", "detail_from"} & set(body))
        self.assertEqual(body["current"]["total"]["1999"]["kerchunks"], 1)


class RecountTests(QsoCase):
    """The recount (the startup one, and import-archive --recount's) finds the moments live counting stores."""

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
        return keyup(repeater, started, seconds, hubs=hubs, kerchunk=seconds < 1.5)

    def test_a_recount_finds_the_moments_counted_live(self):
        day = "2026-12-09"
        noon = at(f"{day}T12:00:00")
        # A no-reply, one answered, a kerchunk on the hub and one on a repeater in no hub.
        for item in (self.rf(RIDGE, noon), self.rf(MESA, noon + 3600), self.rf(RIDGE, noon + 3630),
                     self.rf(MESA, noon + 7200, 1.0), self.rf(RIDGE, noon + 9000, 1.0, hubs=())):
            self.totals.count([], [item])
        live = self.store.day_moments(day)
        self.assertEqual({(hub, node, kind) for _day, _at, hub, node, kind in live},
                         {(HUB, RIDGE, "no_reply"), (HUB, MESA, "kerchunk"), ("", RIDGE, "kerchunk")})
        self.assertEqual(self.make().recount(self.history, day, day)[day].moments, live)


if __name__ == "__main__":
    unittest.main()
