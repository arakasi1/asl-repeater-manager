"""Stats page (fork feature): day, week, month and year totals with the previous period, and busiest talkers."""

import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase

from smelite.auth import AuthStore, User
from smelite.config import NodeConfig, NodeInfo, Settings, load_settings
from smelite.history import HistoryStore, Keyup
from smelite.monitor import Engine
from smelite.server import bootstrap
from smelite.sessions import SessionStore
from smelite.statspage import stats_on, stats_page
from smelite.totals import TotalsStore

HUB_DEMO = Path(__file__).resolve().parents[1] / "config" / "hub-demo" / "smelite.ini"
DENVER = ZoneInfo("America/Denver")
HUB, RIDGE, BRIDGE = "1993", "1990", "1988"


def at(text):
    """A Denver wall-clock time as epoch seconds."""
    return datetime.fromisoformat(text).replace(tzinfo=DENVER).timestamp()


# Thursday 10 December 2026, midday.
NOW = at("2026-12-10T12:00:00")


def network_settings(**changes):
    return Settings(demo=True, timezone="America/Denver", nodes=[
        NodeConfig(node=HUB, host="hub", port=0, user="demo", password="", label="Hub", network=NodeInfo(role="hub")),
        NodeConfig(node=RIDGE, host="ridge", port=0, user="demo", password="", label="Ridge Hill",
                   network=NodeInfo(role="repeater")),
    ], **changes)


def keyup(node, day, seconds=10.0, source="local"):
    started = at(f"{day}T08:00:00")
    return Keyup(node=node, source=source, desc="", started=started, ended=started + seconds).as_dict()


class StatsApiCase(AioHTTPTestCase):
    make_settings = staticmethod(network_settings)

    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.history = HistoryStore(root / "history.db")
        self.totals = TotalsStore(root / "totals.db")
        self.sessions = SessionStore(root / "sessions.db")
        self.engine = Engine(self.make_settings(), auth=None, directory=None, history=self.history,
                             totals=self.totals, sessions=self.sessions)

        @web.middleware
        async def role_user(request, handler):
            role = request.headers.get("X-Role")
            request["user"] = User(name="someone", role=role, nodes=None) if role else None
            try:
                return await handler(request)
            except ValueError as exc:  # as server.guard does
                return web.json_response({"error": str(exc)}, status=400)

        app = web.Application(middlewares=[role_user])
        app["engine"] = self.engine
        app.router.add_get("/api/stats", stats_page)
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        for store in (self.history, self.totals, self.sessions):
            store.close()
        self.tmp.cleanup()

    async def fetch(self, query="", role=None):
        headers = {"X-Role": role} if role else {}
        with mock.patch("time.time", return_value=NOW):
            return await self.client.get(f"/api/stats?{query}", headers=headers)

    async def get(self, query="", status=200, role=None):
        response = await self.fetch(query, role)
        body = await response.json()
        self.assertEqual(response.status, status, body)
        return body

    def keyups(self, *days, node=RIDGE, seconds=10.0):
        self.engine.daily.count([keyup(node, day, seconds) for day in days], [])


class PeriodTests(StatsApiCase):
    """Each period is a calendar day, week (Monday to Sunday), month or year, compared with the one before."""

    async def test_this_week_so_far_against_the_same_days_last_week(self):
        # Last week: Monday, Thursday (in the compared days) and Friday (after them). This week: Monday and Tuesday.
        self.keyups("2026-11-30", "2026-12-03", "2026-12-04", "2026-12-07", "2026-12-08")
        body = await self.get("period=week")
        self.assertEqual((body["period"], body["by"], body["today"]), ("week", "day", "2026-12-10"))
        self.assertEqual((body["start"], body["end"]), ("2026-12-07", "2026-12-13"))
        current, previous = body["current"], body["previous"]
        self.assertEqual((current["from"], current["to"]), ("2026-12-07", "2026-12-10"))
        self.assertEqual((previous["from"], previous["to"]), ("2026-11-30", "2026-12-03"))
        self.assertEqual(current["total"][RIDGE]["keyups"], 2)
        self.assertEqual(previous["total"][RIDGE]["keyups"], 2)
        self.assertEqual(current["total"][RIDGE]["talk_seconds"], 20.0)
        self.assertEqual([period["nodes"][RIDGE]["keyups"] for period in current["periods"]], [1, 1, 0, 0])

    async def test_this_month_so_far_by_day(self):
        self.keyups("2026-11-05", "2026-11-10", "2026-11-11", "2026-12-01", "2026-12-02", "2026-12-02")
        body = await self.get("period=month")
        current, previous = body["current"], body["previous"]
        self.assertEqual((body["start"], body["end"], body["by"]), ("2026-12-01", "2026-12-31", "day"))
        self.assertEqual((current["from"], current["to"], len(current["periods"])), ("2026-12-01", "2026-12-10", 10))
        self.assertEqual((previous["from"], previous["to"]), ("2026-11-01", "2026-11-10"))
        self.assertEqual((current["total"][RIDGE]["keyups"], previous["total"][RIDGE]["keyups"]), (3, 2))

    async def test_this_year_so_far_by_month(self):
        self.keyups("2025-03-01", "2025-12-10", "2025-12-11", "2026-01-15", "2026-06-30", "2026-12-09")
        body = await self.get("period=year")
        current, previous = body["current"], body["previous"]
        self.assertEqual((body["start"], body["end"], body["by"]), ("2026-01-01", "2026-12-31", "month"))
        self.assertEqual((current["from"], current["to"]), ("2026-01-01", "2026-12-10"))
        self.assertEqual((previous["from"], previous["to"]), ("2025-01-01", "2025-12-10"))
        self.assertEqual([period["nodes"][RIDGE]["keyups"] for period in current["periods"]],
                         [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 1])
        self.assertEqual((current["total"][RIDGE]["keyups"], previous["total"][RIDGE]["keyups"]), (3, 2))

    async def test_a_past_period_is_compared_whole(self):
        self.keyups("2026-10-31", "2026-11-30", "2026-11-01")
        body = await self.get("period=month&day=2026-11-17")
        self.assertEqual((body["current"]["from"], body["current"]["to"]), ("2026-11-01", "2026-11-30"))
        self.assertEqual((body["previous"]["from"], body["previous"]["to"]), ("2026-10-01", "2026-10-31"))
        self.assertEqual((body["current"]["total"][RIDGE]["keyups"], body["previous"]["total"][RIDGE]["keyups"]), (2, 1))

    async def test_a_month_longer_than_the_one_before_compares_with_all_of_it(self):
        body = await self.get("period=month&day=2026-03-31")
        self.assertEqual((body["previous"]["from"], body["previous"]["to"]), ("2026-02-01", "2026-02-28"))

    async def test_a_day_against_the_day_before(self):
        self.keyups("2026-12-09", "2026-12-10", "2026-12-10")
        body = await self.get("period=day")
        self.assertEqual((body["current"]["from"], body["current"]["to"]), ("2026-12-10", "2026-12-10"))
        self.assertEqual((body["previous"]["from"], body["previous"]["to"]), ("2026-12-09", "2026-12-09"))
        self.assertEqual((body["current"]["total"][RIDGE]["keyups"], body["previous"]["total"][RIDGE]["keyups"]), (2, 1))

    async def test_bad_queries_are_refused(self):
        for query in ("period=fortnight", "day=yesterday", "day=2026-12-11", "day=2026-13-01", "day=0001-01-01"):
            await self.get(query, status=400)

    async def test_qsos_per_hub_by_day_against_last_week(self):
        # Fork feature (QSOs): two key-ups make a QSO; last Tuesday had one, this Monday and Tuesday one each.
        for day in ("2026-12-01", "2026-12-07", "2026-12-08"):
            first = keyup(RIDGE, day, 5.0)
            answer = {**first, "started": first["started"] + 30, "ended": first["ended"] + 30}
            self.engine.daily.count([], [{**item, "hubs": [HUB], "kerchunk": False} for item in (first, answer)])
        body = await self.get("period=week")
        current, previous = body["current"], body["previous"]
        self.assertEqual([period["nodes"][HUB]["qsos"] for period in current["periods"]], [1, 1, 0, 0])
        self.assertEqual((current["total"][HUB]["qsos"], previous["total"][HUB]["qsos"]), (2, 1))
        self.assertEqual((current["total"][HUB]["qso_seconds"], current["total"][HUB]["qso_longest_seconds"]), (70.0, 35.0))
        self.assertEqual(current["total"][RIDGE]["qsos"], 2)
        self.assertEqual(body["qso_quiet_seconds"], 300)

    async def test_the_longest_qso_for_every_period(self):
        # Fork feature (stats redesign, #232): a hub card's Longest QSO tile.
        first = keyup(RIDGE, "2026-12-08", 5.0)
        answer = {**first, "started": first["started"] + 30, "ended": first["ended"] + 30}
        self.engine.daily.count([], [{**item, "hubs": [HUB], "kerchunk": False} for item in (first, answer)])
        for period in ("day", "week", "month", "year"):
            body = await self.get(f"period={period}&day=2026-12-08")
            self.assertEqual(body["current"]["total"][HUB]["qso_longest_seconds"], 35.0, period)

    async def test_a_node_with_nothing_in_the_period_reads_zero(self):
        # Fork feature (stats redesign, #232): the page names such nodes in one quiet line instead of a card.
        self.keyups("2026-12-01")  # last week only
        body = await self.get("period=week")
        hub, ridge = body["current"]["total"][HUB], body["current"]["total"][RIDGE]
        self.assertEqual((hub["keyups"], hub["qsos"], hub["tx_seconds"], hub["transmission_seconds"]), (0, 0, 0, 0))
        self.assertEqual((ridge["keyups"], ridge["qsos"], ridge["tx_seconds"]), (0, 0, 0))
        self.assertEqual(body["previous"]["total"][RIDGE]["keyups"], 1)



class HealthTests(StatsApiCase):
    """The figures the Repeater health table reads (#233): a hub's, a repeater's, a bridge's."""

    @staticmethod
    def make_settings():
        settings = network_settings()
        settings.nodes.append(NodeConfig(node=BRIDGE, host="hub", port=0, user="demo", password="", label="DMR Bridge",
                                         network=NodeInfo(role="bridge")))
        return settings

    async def test_a_repeater_in_no_hub_has_its_no_replies_against_the_period_before(self):
        for day in ("2026-12-01", "2026-12-08"):
            self.engine.daily.count([], [{**keyup(RIDGE, day), "hubs": [], "kerchunk": False}])
        body = await self.get("period=week")
        self.assertEqual((body["current"]["total"][RIDGE]["unanswered"], body["previous"]["total"][RIDGE]["unanswered"]),
                         (1, 1))
        self.assertEqual(body["current"]["total"][HUB]["unanswered"], 0)

    async def test_a_hub_has_the_key_ups_and_kerchunks_it_heard_directly(self):
        for seconds in (5.0, 1.0, 4.0):
            item = keyup(RIDGE, "2026-12-08", seconds)
            item["started"] += seconds * 10  # apart, so each is its own key-up
            item["ended"] += seconds * 10
            self.engine.daily.count([item], [{**item, "hubs": [HUB], "kerchunk": seconds < 1.5}])
        hub = (await self.get("period=week"))["current"]["total"][HUB]
        self.assertEqual((hub["keyups"], hub["kerchunks"]), (2, 1))

    async def test_a_bridge_has_its_tx_time(self):
        self.totals.add({("2026-12-08", BRIDGE, "tx_seconds"): 42.0})
        bridge = (await self.get("period=week"))["current"]["total"][BRIDGE]
        self.assertEqual((bridge["tx_seconds"], bridge["keyups"]), (42.0, 0))
        self.assertNotIn("unanswered", bridge)

class SessionStatsTests(StatsApiCase):
    """Sessions by class from the daily totals, and the busiest outside talkers from connection history."""

    make_settings = staticmethod(lambda: network_settings(sessions_enabled=True))

    def session(self, remote, cls, day, talks=(), node=HUB, ip="198.51.100.40", desc="", isp=""):
        connected = at(f"{day}T09:00:00")
        found = self.sessions.insert(node, remote, desc or f"Station {remote}", ip, cls, "IN", connected, connected, isp=isp)
        for seconds in talks:
            self.sessions.add_keyup(found, seconds)
        self.sessions.close_session(found, connected + 3600)
        self.totals.add({(day, node, f"sessions_{cls}"): 1})

    async def test_sessions_by_class_are_summed_over_the_period(self):
        self.session("1981", "visitor", "2026-12-07")
        self.session("1981", "visitor", "2026-12-08")
        self.session("1982", "member", "2026-12-09")
        self.session("1981", "visitor", "2026-12-01")
        body = await self.get("period=week")
        self.assertEqual((body["current"]["total"][HUB]["sessions_visitor"], body["current"]["total"][HUB]["sessions_member"]),
                         (2, 1))
        self.assertEqual(body["previous"]["total"][HUB]["sessions_visitor"], 1)

    async def test_busiest_outside_talkers_on_each_hub_in_the_period(self):
        self.session("1981", "visitor", "2026-12-07", talks=(20.0, 30.0))
        self.session("1981", "visitor", "2026-12-09", talks=(15.0,))
        self.session("N0APP", "member", "2026-12-08", talks=(90.0,), desc="Direct client")
        self.session("1983", "visitor", "2026-12-08")  # linked, never talked
        self.session("1991", "club", "2026-12-08", talks=(300.0,))  # our own node, not an outsider
        self.session("1996", "partner", "2026-12-08", talks=(300.0,))
        self.session("60000", "visitor", "2026-12-04", talks=(500.0,))  # last week
        self.session("61000", "visitor", "2026-12-08", talks=(500.0,), node=RIDGE)  # not on a hub
        talkers = (await self.get("period=week"))["talkers"]
        self.assertEqual((talkers["enabled"], talkers["keep_days"]), (True, 90))
        self.assertEqual(list(talkers["nodes"]), [HUB])
        self.assertEqual(talkers["nodes"][HUB], [
            {"remote": "N0APP", "desc": "Direct client", "class": "member", "sessions": 1, "keyups": 1, "talk_seconds": 90.0},
            {"remote": "1981", "desc": "Station 1981", "class": "visitor", "sessions": 2, "keyups": 3, "talk_seconds": 65.0},
        ])

    async def test_a_talker_counts_every_session_and_shows_its_latest_name(self):
        self.session("1981", "visitor", "2026-12-07", talks=(20.0,), desc="Old name")
        self.session("1981", "member", "2026-12-09", desc="New name")  # linked again, never talked
        self.assertEqual((await self.get("period=week"))["talkers"]["nodes"][HUB], [
            {"remote": "1981", "desc": "New name", "class": "member", "sessions": 2, "keyups": 1, "talk_seconds": 20.0},
        ])

    async def test_nobody_sees_an_address_on_the_stats_page(self):
        self.session("1981", "visitor", "2026-12-07", talks=(20.0,), ip="198.51.100.77", isp="Example Telecom")
        for role in (None, "viewer", "operator", "admin"):
            response = await self.fetch("period=week", role)
            text = await response.text()
            self.assertEqual(response.status, 200)
            self.assertIn("1981", text)
            self.assertNotIn("198.51.100", text)
            self.assertNotIn('"ip"', text)
            self.assertNotIn("Example Telecom", text)
            self.assertNotIn('"isp"', text)

    async def test_talkers_say_when_connection_history_is_off(self):
        self.engine.sessions = None
        self.session("1981", "visitor", "2026-12-07", talks=(20.0,))
        self.assertEqual((await self.get("period=week"))["talkers"], {"enabled": False})


EVENT = "1994"


def two_hub_settings(**changes):
    settings = network_settings(sessions_enabled=True, **changes)
    settings.nodes.append(NodeConfig(node=EVENT, host="event", port=0, user="demo", password="", label="Event",
                                     network=NodeInfo(role="hub")))
    return settings


class OutsideCallerTests(StatsApiCase):
    """Fork feature (stats redesign, #238): the summary's outside callers, from connection history."""

    make_settings = staticmethod(two_hub_settings)

    def connect(self, remote, cls, when, node=HUB, until=3600.0):
        """A session that connected at ``when`` (Denver wall clock); ``until`` None leaves it open."""
        connected = at(when)
        found = self.sessions.insert(node, remote, f"Station {remote}", "198.51.100.40", cls, "IN", connected, connected,
                                     isp="Example Telecom")
        if until is not None:
            self.sessions.close_session(found, connected + until)

    async def test_each_outside_caller_counts_once_over_all_hubs(self):
        self.connect("1991", "club", "2026-11-01T09:00:00")  # connection history starts here
        self.connect("1981", "visitor", "2026-12-07T09:00:00")
        self.connect("1981", "member", "2026-12-08T09:00:00", node=EVENT)  # the same caller on the other hub
        self.connect("N0XXX", "member", "2026-12-08T10:00:00")  # a phone app
        self.connect("1983", "linked", "2026-12-09T10:00:00", node=EVENT)  # never talked: still a caller
        self.connect("1991", "club", "2026-12-08T09:00:00")  # our own node
        self.connect("1996", "partner", "2026-12-08T09:00:00")  # a partner's repeater
        self.connect("61000", "visitor", "2026-12-08T09:00:00", node=RIDGE)  # not on a hub
        self.connect("60000", "visitor", "2026-12-02T09:00:00")  # last week, by Thursday
        self.connect("62000", "visitor", "2026-12-04T09:00:00")  # last week, after Thursday
        body = await self.get("period=week")
        self.assertEqual(body["summary"]["callers"], {"count": 3, "previous": 1, "since": None})

    async def test_a_year_says_from_when_connection_history_holds_it(self):
        self.connect("1981", "visitor", "2026-09-19T10:00:00")  # connection history starts here
        self.connect("1982", "visitor", "2026-11-05T10:00:00")
        self.connect("1983", "visitor", "2026-12-08T10:00:00")
        self.assertEqual((await self.get("period=year"))["summary"]["callers"],
                         {"count": 3, "previous": None, "since": "2026-09-19"})
        # A month that history holds whole, and the stretch of the month before it.
        self.assertEqual((await self.get("period=month"))["summary"]["callers"],
                         {"count": 1, "previous": 1, "since": None})
        # A year from before history started: nothing, and from when.
        self.assertEqual((await self.get("period=year&day=2025-06-01"))["summary"]["callers"],
                         {"count": 0, "previous": None, "since": "2026-09-19"})

    async def test_a_link_up_for_months_does_not_stretch_connection_history(self):
        # Ended sessions go keep_days (90) after they end, so history is whole only from 90 days ago: 11 September.
        self.connect("1991", "club", "2026-01-05T09:00:00", until=None)
        self.connect("1981", "visitor", "2026-11-20T10:00:00")
        self.assertEqual((await self.get("period=year"))["summary"]["callers"],
                         {"count": 1, "previous": None, "since": "2026-09-11"})

    async def test_no_comparison_with_a_period_history_holds_only_part_of(self):
        self.connect("1981", "visitor", "2026-12-02T10:00:00")  # last Wednesday: last week from Monday isn't whole
        self.connect("1982", "visitor", "2026-12-08T10:00:00")
        self.assertEqual((await self.get("period=week"))["summary"]["callers"],
                         {"count": 1, "previous": None, "since": None})

    async def test_left_out_with_connection_history_off(self):
        self.engine.sessions = None
        self.connect("1981", "visitor", "2026-12-08T10:00:00")
        self.assertNotIn("callers", (await self.get("period=week"))["summary"])

    async def test_never_an_address(self):
        self.connect("1981", "visitor", "2026-12-08T10:00:00")
        text = await (await self.fetch("period=week")).text()
        self.assertNotIn("198.51.100", text)
        self.assertNotIn("Example Telecom", text)


def stock_settings(**changes):
    return Settings(demo=True, nodes=[
        NodeConfig(node=node, host="demo", port=0, user="demo", password="") for node in ("1998", "1999")
    ], **changes)


def repeaters_only_settings(**changes):
    return Settings(demo=True, timezone="America/Denver", nodes=[
        NodeConfig(node=node, host="demo", port=0, user="demo", password="", label=f"Repeater {node}",
                   network=NodeInfo(role="repeater")) for node in (RIDGE, "1991")
    ], **changes)


class RepeatersOnlyTests(StatsApiCase):
    """Fork feature (stats redesign, arakasi1/sm-elite#232): a site with roles but no hubs. Its summary line adds up
    the repeaters' key-ups and talk time, and it gets nothing that needs hubs."""

    make_settings = staticmethod(repeaters_only_settings)

    async def test_the_summary_has_key_ups_and_talk_time_and_nothing_that_needs_hubs(self):
        self.keyups("2026-12-08", "2026-12-09")
        for period in ("day", "week", "month", "year"):
            with self.subTest(period=period):
                body = await self.get(f"period={period}&day=2026-12-09")
                self.assertTrue(body["enabled"])
                total = body["current"]["total"]
                self.assertEqual(sorted(total), sorted([RIDGE, "1991"]))
                self.assertEqual((total["1991"]["keyups"], total["1991"]["talk_seconds"]), (0, 0))
                self.assertGreaterEqual(total[RIDGE]["keyups"], 1)
                self.assertEqual(total[RIDGE]["talk_seconds"], 10.0 * total[RIDGE]["keyups"])
                self.assertNotIn("qsos", total[RIDGE])
                for key in ("qso_quiet_seconds", "qso_list", "qso_list_cut", "heatmap", "moments", "detail_from"):
                    self.assertNotIn(key, body)


class SwitchTests(unittest.TestCase):
    """The page is on for sites with roles; a site without them turns it on with ``[history] stats_page = yes``."""

    def load(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "smelite.ini"
            path.write_text(f"[server]\ndemo = yes\n{text}\n")
            return load_settings(path)

    def test_the_setting_defaults_to_auto_and_reads_yes_and_no(self):
        self.assertEqual(self.load("").stats_page, "auto")
        self.assertEqual(self.load("[history]\nstats_page = yes").stats_page, "yes")
        self.assertEqual(self.load("[history]\nstats_page = no").stats_page, "no")
        with self.assertLogs("smelite", "WARNING"):
            self.assertEqual(self.load("[history]\nstats_page = maybe").stats_page, "auto")

    def test_on_with_roles_off_without_unless_asked(self):
        cases = [
            (network_settings(), True),
            (network_settings(stats_page="no"), False),
            (network_settings(history_enabled=False), False),
            (stock_settings(), False),
            (stock_settings(stats_page="yes"), True),
            (stock_settings(stats_page="yes", history_enabled=False), False),
        ]
        for settings, expected in cases:
            self.assertEqual(stats_on(settings), expected, settings)


class StockStatsTests(StatsApiCase):
    """A site without roles: off unless asked for; then every node is a node, and has its talkers."""

    make_settings = staticmethod(stock_settings)

    async def test_off_by_default(self):
        self.assertEqual(await self.get("period=week"), {"enabled": False})

    async def test_asked_for_it_counts_every_node_without_hub_figures(self):
        self.engine.settings.stats_page = "yes"
        self.engine.sessions = object()  # connection history on
        self.engine.daily.count([keyup("1999", "2026-12-08")], [])
        connected = at("2026-12-08T09:00:00")
        found = self.sessions.insert("1998", "27339", "Station", "192.0.2.9", "visitor", "IN", connected, connected)
        self.sessions.add_keyup(found, 12.0)
        body = await self.get("period=week")
        self.assertEqual(body["current"]["total"]["1999"]["keyups"], 1)
        self.assertNotIn("transmission_seconds", body["current"]["total"]["1998"])
        # Fork feature (QSOs): they need hubs, so a site without roles gets none.
        self.assertNotIn("qso_quiet_seconds", body)
        self.assertNotIn("qsos", body["current"]["total"]["1999"])
        self.assertEqual(list(body["talkers"]["nodes"]), ["1998", "1999"])
        self.assertEqual([item["remote"] for item in body["talkers"]["nodes"]["1998"]], ["27339"])
        # Fork feature (stats redesign, #238): without hubs, the callers on any node, as its talkers list counts them.
        self.assertEqual(body["summary"]["callers"]["count"], 1)

    async def test_asked_for_it_gives_the_summary_its_key_ups_and_talk_time(self):
        # Fork feature (stats redesign, #232): without hubs the summary line adds up the nodes' key-ups and talk time,
        # and a node with none is quiet.
        self.engine.settings.stats_page = "yes"
        self.keyups("2026-12-08", node="1999")
        total = (await self.get("period=week"))["current"]["total"]
        self.assertEqual((total["1999"]["keyups"], total["1999"]["talk_seconds"]), (1, 10.0))
        self.assertEqual((total["1998"]["keyups"], total["1998"]["talk_seconds"], total["1998"]["tx_seconds"]), (0, 0, 0))

    async def test_asked_for_it_gives_each_nodes_key_ups_by_day(self):
        # Fork feature (stats redesign, #233): the health table's key-ups by day on a site without roles.
        self.engine.settings.stats_page = "yes"
        self.keyups("2026-12-07", "2026-12-09", "2026-12-09", node="1999")
        body = await self.get("period=week")
        self.assertEqual([period["nodes"]["1999"]["keyups"] for period in body["current"]["periods"]], [1, 0, 2, 0])
        self.assertNotIn("unanswered", body["current"]["total"]["1999"])


class BootstrapTests(AioHTTPTestCase):
    """The page tells the browser whether to offer the Stats button."""

    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.auth = AuthStore(Path(self.tmp.name) / "smelite.db")
        self.totals = TotalsStore(Path(self.tmp.name) / "totals.db")
        self.engine = Engine(stock_settings(), auth=self.auth, directory=None, totals=self.totals)

        @web.middleware
        async def no_user(request, handler):
            request["user"] = None
            return await handler(request)

        app = web.Application(middlewares=[no_user])
        app["engine"] = self.engine
        app.router.add_get("/api/bootstrap", bootstrap)
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.auth.close()
        self.totals.close()
        self.tmp.cleanup()

    async def flag(self):
        response = await self.client.get("/api/bootstrap")
        return (await response.json())["stats_page"]

    async def test_stock_sites_get_no_stats_button_unless_they_ask(self):
        self.assertFalse(await self.flag())
        self.engine.settings.stats_page = "yes"
        self.assertTrue(await self.flag())

    async def test_the_hub_demo_offers_it(self):
        self.engine.settings = load_settings(HUB_DEMO)
        self.assertTrue(await self.flag())


if __name__ == "__main__":
    unittest.main()
