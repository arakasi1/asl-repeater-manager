"""Scheduled messages (fork feature, #195): when one plays, who may schedule it, and what becomes of it."""

import asyncio
import contextlib
import os
import sqlite3
import tempfile
import time
import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from test_messages import AMY, EVENT_1, HUB, NET, AnnounceCase, node

from asl_rm import message_schedule_api, monitor
from asl_rm.monthly import Monthly
from asl_rm.schedule import Job, ScheduleStore, due_minutes, run_label
from asl_rm.server import schedule_delete, schedule_edit, schedule_get, schedule_run, schedule_seen, schedule_update, websocket
from asl_rm.wording import OnAir

DENVER = ZoneInfo("America/Denver")
REPEATER = "1990"
# Wednesday, December 16, 2026, 12:00 in Denver.
NOON = datetime(2026, 12, 16, 12, 0, tzinfo=DENVER).timestamp()


def message(at="19:00", days=(), more=(), **fields):
    fields = {"node": "1993", "action": "play", "sound": NET, "scope": "links", "owner": "op", **fields}
    return Job(at=at, days=list(days), more_times=list(more), **fields)


def labels(job, when, count=3, zone=DENVER):
    now = datetime.fromisoformat(when).replace(tzinfo=zone).timestamp()
    return [run_label(stamp, zone) for stamp in job.next_runs(now, zone, count)]


def played(job, start, hours, zone=DENVER):
    """When the schedule's loop runs ``job`` from ``start`` on, looking every 10 seconds as it does."""
    last = datetime.fromisoformat(start).replace(tzinfo=zone).timestamp()
    ran, end = [], last + hours * 3600
    while last < end:
        now = last + 10
        if any([job.runs_at(moment) for moment in due_minutes(last, now, zone)]):
            ran.append(run_label(now, zone))
        last = now
    return ran


class TimesTests(unittest.TestCase):
    def test_several_times_a_day_on_chosen_days_in_order(self):
        job = message("12:00", days=[2, 5], more=["17:30", "19:00"])
        self.assertEqual(labels(job, "2026-12-16 13:00", 4), [
            "Wed Dec 16, 17:30 MST", "Wed Dec 16, 19:00 MST", "Sat Dec 19, 12:00 MST", "Sat Dec 19, 17:30 MST"])

    def test_the_last_date_still_plays_and_nothing_after_it(self):
        job = message("19:00", days=range(7), until="2026-12-18")
        self.assertEqual(labels(job, "2026-12-16 20:00", 5), ["Thu Dec 17, 19:00 MST", "Fri Dec 18, 19:00 MST"])
        self.assertEqual([job.runs_at(datetime(2026, 12, day, 19, 0)) for day in (17, 18, 19)], [True, True, False])

    def test_once_at_several_times(self):
        job = message("12:00", more=["18:00"], date="2027-01-02")
        self.assertEqual(labels(job, "2026-12-16 20:00", 5), ["Sat Jan 2, 12:00 MST", "Sat Jan 2, 18:00 MST"])
        self.assertEqual(labels(job, "2027-01-02 12:00", 5), ["Sat Jan 2, 18:00 MST"])

    def test_the_dates_shown_are_when_it_plays_across_both_clock_changes(self):
        # 02:15 and 02:45 don't exist on March 14, so they run together as the clocks jump; 01:30 comes twice on November 7.
        job = message("01:30", days=range(7), more=["02:15", "02:45", "03:00", "03:20"])
        spring = ["Sun Mar 14, 01:30 MST", "Sun Mar 14, 03:00 MDT", "Sun Mar 14, 03:20 MDT", "Mon Mar 15, 01:30 MDT", "Mon Mar 15, 02:15 MDT"]
        autumn = ["Sun Nov 7, 01:30 MDT", "Sun Nov 7, 02:15 MST", "Sun Nov 7, 02:45 MST", "Sun Nov 7, 03:00 MST", "Sun Nov 7, 03:20 MST"]
        for start, expected in (("2027-03-14 00:00", spring), ("2027-11-07 00:00", autumn)):
            self.assertEqual(labels(job, start, 5), expected)
            self.assertEqual(played(job, start, 28)[:5], expected)

    def test_it_is_told_in_words(self):
        for job, words in (
            (message(days=range(7)), "Every day at 19:00"),
            (message("12:00", days=[0, 2], more=["18:00"]), "Mon Wed at 12:00 and 18:00"),
            (message("08:00", days=range(5), more=["12:00", "18:00"], until="2026-12-31"),
             "Weekdays at 08:00, 12:00 and 18:00, until Thu Dec 31, 2026"),
            (message(date="2027-01-02"), "Once, Sat Jan 2, 2027 at 19:00"),
        ):
            self.assertEqual(job.when(), words)


WED, SAT, SUN = 2, 5, 6


def weekday(*weeks, on=WED, before=0):
    return Monthly(weeks=weeks, weekday=on, before=before)


def monthday(day, before=0):
    return Monthly(day=day, before=before)


class MonthlyTests(unittest.TestCase):
    """The expected dates are read off a calendar."""

    def check_days(self, monthly, start, expected, **fields):
        """The dates shown from ``start`` on are ``expected``, and the schedule's own check picks the same days."""
        job = message("12:00", monthly=monthly, **fields)
        shown = [datetime.fromtimestamp(stamp, DENVER) for stamp in
                 job.next_runs(datetime.fromisoformat(start).replace(tzinfo=DENVER).timestamp(), DENVER, len(expected))]
        self.assertEqual([f"{run:%a} {run:%Y-%m-%d}" for run in shown], expected)
        day, ran = datetime.fromisoformat(f"{start} 12:00"), []
        while len(ran) < len(expected):
            if job.runs_at(day):
                ran.append(f"{day:%a} {day:%Y-%m-%d}")
            day += timedelta(days=1)
        self.assertEqual(ran, expected)

    def test_one_weekday_of_the_month_or_several(self):
        self.check_days(weekday("3"), "2026-12-17", ["Wed 2027-01-20", "Wed 2027-02-17", "Wed 2027-03-17"])
        self.check_days(weekday("1", "3"), "2026-12-16", ["Wed 2026-12-16", "Wed 2027-01-06", "Wed 2027-01-20", "Wed 2027-02-03"])

    def test_last_is_the_fourth_or_the_fifth_and_both_together_play_once(self):
        # December 2026 and March 2027 have five Wednesdays, January and February four.
        self.check_days(weekday("last"), "2026-12-17", ["Wed 2026-12-30", "Wed 2027-01-27", "Wed 2027-02-24", "Wed 2027-03-31"])
        self.check_days(weekday("4"), "2026-12-17", ["Wed 2026-12-23", "Wed 2027-01-27", "Wed 2027-02-24", "Wed 2027-03-24"])
        self.check_days(weekday("4", "last"), "2026-12-17", [
            "Wed 2026-12-23", "Wed 2026-12-30", "Wed 2027-01-27", "Wed 2027-02-24", "Wed 2027-03-24", "Wed 2027-03-31"])

    def test_the_day_before_the_second_saturday_is_not_always_the_second_friday(self):
        # January 2027 starts on a Friday, so the 2nd Saturday is the 9th and the day before it the 2nd Friday; May starts on a
        # Saturday, where the 2nd Friday is the 14th.
        self.check_days(weekday("2", on=SAT, before=1), "2026-12-17", ["Fri 2027-01-08", "Fri 2027-02-12", "Fri 2027-03-12",
                                                                         "Fri 2027-04-09", "Fri 2027-05-07"])

    def test_days_before_reach_into_the_month_and_the_year_before(self):
        self.check_days(weekday("1", on=SAT, before=2), "2026-12-17", ["Thu 2026-12-31", "Thu 2027-02-04", "Thu 2027-03-04", "Thu 2027-04-01"])
        self.check_days(weekday("1", on=SAT, before=7), "2026-12-17", ["Sat 2026-12-26", "Sat 2027-01-30", "Sat 2027-02-27"])
        self.check_days(monthday(1, before=1), "2026-12-17", ["Thu 2026-12-31", "Sun 2027-01-31", "Sun 2027-02-28", "Wed 2027-03-31"])
        self.check_days(monthday(1, before=1), "2028-01-31", ["Mon 2028-01-31", "Tue 2028-02-29", "Fri 2028-03-31"])
        self.check_days(monthday(15, before=28), "2026-12-17", ["Fri 2026-12-18", "Mon 2027-01-18", "Mon 2027-02-15"])

    def test_a_month_without_the_day_is_skipped(self):
        self.check_days(monthday(31), "2026-12-17", ["Thu 2026-12-31", "Sun 2027-01-31", "Wed 2027-03-31", "Mon 2027-05-31"])
        self.check_days(monthday(30), "2027-01-31", ["Tue 2027-03-30"])
        self.check_days(monthday(29), "2027-01-30", ["Mon 2027-03-29"])
        self.check_days(monthday(29), "2028-01-30", ["Tue 2028-02-29", "Wed 2028-03-29"])
        # Counted back from the 31st that isn't there, February and April send nothing either.
        self.check_days(monthday(31, before=1), "2027-01-31", ["Tue 2027-03-30", "Sun 2027-05-30"])

    def test_the_rarest_rule_shows_as_many_dates_as_any(self):
        # Right after a 31st, with a leap day on the way.
        self.check_days(monthday(31), "2028-02-01", ["Fri 2028-03-31", "Wed 2028-05-31", "Mon 2028-07-31", "Thu 2028-08-31",
                                                      "Tue 2028-10-31", "Sun 2028-12-31", "Wed 2029-01-31"])
        for now, before in (("2028-01-31 12:00", 0), ("2028-01-30 12:00", 1), ("2028-01-03 12:00", 28)):
            self.assertEqual(len(labels(message("12:00", monthly=monthday(31, before)), now, 7)), 7, now)

    def test_the_last_date_is_about_the_day_it_plays(self):
        # The meeting on January 9 is after the last date; the reminder the day before isn't.
        job = message("12:00", monthly=weekday("2", on=SAT, before=1), until="2027-01-08", more=["18:00"])
        self.assertEqual(labels(job, "2026-12-17 00:00", 5), ["Fri Jan 8, 12:00 MST", "Fri Jan 8, 18:00 MST"])
        job.until = "2027-01-07"
        self.assertEqual(labels(job, "2026-12-17 00:00", 5), [])
        self.assertFalse(job.runs_at(datetime(2027, 1, 8, 12, 0)))

    def test_the_dates_shown_are_when_it_plays_when_the_clocks_change(self):
        # The clocks go forward on March 14, 2027, the 2nd Sunday, and back on November 7, the 1st.
        job = message("02:30", monthly=weekday("2", on=SUN), more=["19:00"])
        self.assertEqual(labels(job, "2027-03-13 12:00", 3), ["Sun Mar 14, 03:00 MDT", "Sun Mar 14, 19:00 MDT", "Sun Apr 11, 02:30 MDT"])
        self.assertEqual(played(job, "2027-03-13 12:00", 36), ["Sun Mar 14, 03:00 MDT", "Sun Mar 14, 19:00 MDT"])
        job = message("01:30", monthly=monthday(8, before=1), more=["19:00"])
        self.assertEqual(labels(job, "2027-11-06 12:00", 3), ["Sun Nov 7, 01:30 MDT", "Sun Nov 7, 19:00 MST", "Tue Dec 7, 01:30 MST"])
        self.assertEqual(played(job, "2027-11-06 12:00", 36), ["Sun Nov 7, 01:30 MDT", "Sun Nov 7, 19:00 MST"])

    def test_it_is_told_in_words(self):
        for monthly, fields, words in (
            (weekday("3", before=1), {"more": ["18:00"]}, "3rd Wednesday, 1 day before, at 12:00 and 18:00"),
            (weekday("2", on=SAT), {}, "2nd Saturday at 12:00"),
            (weekday("1", "3", "last", on=SUN), {}, "1st, 3rd and last Sunday at 12:00"),
            (weekday("last", before=2), {"until": "2026-12-31"}, "Last Wednesday, 2 days before, at 12:00, until Thu Dec 31, 2026"),
            (monthday(31), {}, "31st of the month at 12:00"),
            (monthday(22, before=3), {}, "22nd of the month, 3 days before, at 12:00"),
            (monthday(12), {}, "12th of the month at 12:00"),
        ):
            self.assertEqual(message("12:00", monthly=monthly, **fields).when(), words)


class StoredTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def open(self, name="schedule.db"):
        store = ScheduleStore(self.root / name)
        self.addCleanup(store.close)
        return store

    def old_file(self):
        """A schedule as the release before this one left it, with a weekly play and a one-time connect."""
        path = self.root / "old.db"
        with contextlib.closing(sqlite3.connect(path)) as db:
            db.executescript(
                "CREATE TABLE jobs (id INTEGER PRIMARY KEY, node TEXT NOT NULL, action TEXT NOT NULL, at TEXT NOT NULL, days TEXT NOT NULL,"
                " owner TEXT NOT NULL, target TEXT NOT NULL DEFAULT '', permanent INTEGER NOT NULL DEFAULT 0, sound TEXT NOT NULL DEFAULT '',"
                " scope TEXT NOT NULL DEFAULT 'local', template TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',"
                " date TEXT NOT NULL DEFAULT '', enabled INTEGER NOT NULL DEFAULT 1, created REAL NOT NULL, last_run REAL,"
                " last_result TEXT NOT NULL DEFAULT '');"
                f"INSERT INTO jobs (node, action, at, days, owner, sound, created) VALUES ('1993', 'play', '20:00', '1,3', 'ada', '{NET}', 1);"
                "INSERT INTO jobs (node, action, at, days, date, owner, target, created) VALUES ('1993', 'connect', '19:55', '', '2099-11-10', 'ada', '1986', 1);")
        return path

    def check_old_jobs(self, store):
        weekly, once = store.jobs()
        self.assertEqual((weekly.times, weekly.until, once.times, once.until), (["20:00"], "", ["19:55"], ""))
        self.assertEqual((weekly.monthly, once.monthly, weekly.plain, once.plain), (None, None, True, True))
        self.assertEqual(labels(weekly, "2026-12-16 20:00"), ["Thu Dec 17, 20:00 MST", "Tue Dec 22, 20:00 MST", "Thu Dec 24, 20:00 MST"])
        self.assertEqual([weekly.runs_at(datetime(2026, 12, day, 20, 0)) for day in (15, 16, 17)], [True, False, True])
        self.assertTrue(once.runs_at(datetime(2099, 11, 10, 19, 55)))

    def test_what_was_scheduled_before_the_upgrade_runs_as_it_did(self):
        self.old_file()
        for _ in range(2):  # opening it again changes nothing
            self.check_old_jobs(self.open("old.db"))

    def test_an_older_settings_backup_restores_over_a_newer_schedule(self):
        store = self.open()
        store.add(message(more=["20:00"], days=[1], until="2099-01-01"))
        store.restore_from(self.old_file())
        self.check_old_jobs(store)
        store.add(message(more=["20:00"], days=[1]))
        self.assertEqual(store.jobs()[0].more_times, ["20:00"])

    def test_the_times_and_the_last_date_are_kept(self):
        store = self.open()
        saved = store.add(message("08:00", days=[1], more=["12:00", "18:00"], until="2099-01-01"))
        again = store.get(saved.id)
        self.assertEqual((again.times, again.until, again.when()), (["08:00", "12:00", "18:00"], "2099-01-01", saved.when()))

    def test_a_monthly_repeat_is_kept_also_in_the_settings_backup(self):
        store = self.open()
        rules = (weekday("1", "last", on=SAT, before=1), weekday("3", on=0), monthday(31, before=28))
        for monthly in rules:
            store.add(message(monthly=monthly, until="2099-01-01"))
        self.assertEqual(tuple(job.monthly for job in store.jobs()), rules)
        store.backup_to(self.root / "copy.db")
        other = self.open("other.db")
        other.add(message(days=[1]))
        other.restore_from(self.root / "copy.db")
        self.assertEqual([(job.monthly, job.until) for job in other.jobs()], [(monthly, "2099-01-01") for monthly in rules])

    def test_an_older_dashboard_never_plays_a_monthly_one(self):
        store = self.open()
        store.add(message(monthly=weekday("3")))
        # It knows only these two, and would play weekly on any weekday here.
        self.assertEqual((store.jobs()[0].days, store.jobs()[0].date), ([], ""))


class MessageScheduleCase(AnnounceCase):
    """Two hubs and a repeater at noon in Denver, with the message "Net tonight" saved, and every schedule route."""

    @staticmethod
    def nodes():
        return [node(HUB, "hub", "Hub"), node(EVENT_1, "hub", "Event 1"), node(REPEATER, "repeater", "Ridge Hill")]

    async def get_application(self):
        self.addCleanup(time.tzset)  # once the patch is gone
        zone = mock.patch.dict(os.environ, {"TZ": "America/Denver"})
        zone.start()
        self.addCleanup(zone.stop)
        time.tzset()
        app = await super().get_application()
        self.now = NOON
        self.engine.clock = lambda: self.now
        for name, value in (("POLITE_POLL", 0.01), ("POLITE_CLEAR", 0.02)):
            patch = mock.patch.object(monitor, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        app.router.add_get("/api/schedule", schedule_get)
        app.router.add_post("/api/schedule/seen", schedule_seen)
        app.router.add_post("/api/schedule/{id}", schedule_update)
        app.router.add_put("/api/schedule/{id}", schedule_edit)
        app.router.add_delete("/api/schedule/{id}", schedule_delete)
        app.router.add_post("/api/schedule/{id}/run", schedule_run)
        app.router.add_get("/ws", websocket)
        message_schedule_api.add_routes(app)
        return app

    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.call("ada", "save", {"title": "Net tonight", "name": NET.split("/")[1], "text": "The net is at eight.", "voice": AMY})

    async def ask(self, method, path, user="op", body=None):
        headers = {"Cookie": f"asl-rm={self.tokens[user]}"} if user else {}
        response = await self.client.request(method, path, json=body, headers=headers)
        return response.status, await response.json()

    def body(self, **fields):
        return {"node": HUB, "name": NET, "times": ["19:00"], "days": [2], "date": "", "until": "", **fields}

    async def schedule(self, user="op", **fields):
        status, reply = await self.ask("POST", "/api/message-schedules", user, self.body(**fields))
        self.assertEqual(status, 200, reply)
        return reply["schedule"]

    async def coming(self, node=HUB, user="op"):
        status, reply = await self.ask("GET", f"/api/message-schedules?node={node}", user)
        self.assertEqual(status, 200, reply)
        return reply["schedules"]

    async def run_at(self, day, clock):
        """Let the schedule run the minute, and whatever it started finish."""
        await self.engine.run_due(datetime.fromisoformat(f"{day} {clock}"))
        await asyncio.gather(*self.engine.scheduled_actions.plays.values())

    def jobs(self):
        return self.engine.schedule.jobs()


class ScheduleMessageTests(MessageScheduleCase):
    async def test_an_operator_schedules_a_message_and_it_plays_to_the_hub_and_its_links(self):
        made = await self.schedule(times=["19:00", "12:30"], days=[2, 4], until="2026-12-18")
        self.assertEqual((made["title"], made["when"], made["owner"], made["next_run_label"]), (
            "Net tonight", "Wed Fri at 12:30 and 19:00, until Fri Dec 18, 2026", "op", "Wed Dec 16, 12:30 MST"))
        for day, clock in (("2026-12-16", "12:30"), ("2026-12-16", "12:31"), ("2026-12-16", "19:00"), ("2026-12-17", "19:00"),
                           ("2026-12-18", "19:00"), ("2026-12-23", "19:00")):
            await self.run_at(day, clock)
        self.assertEqual(self.sent, [f"rpt playback {HUB} {self.library}/{NET}"] * 3)
        self.assertEqual(self.logged()[1], ("op", "schedule message", NET, "Wed Fri at 12:30 and 19:00, until Fri Dec 18, 2026", "done"))

    async def test_one_set_for_several_times_on_a_date_plays_at_each_and_is_then_over(self):
        await self.schedule(times=["18:00", "12:30"], days=[], date="2026-12-19")
        await self.run_at("2026-12-19", "12:30")
        self.now = datetime(2026, 12, 19, 12, 31, tzinfo=DENVER).timestamp()
        left, = await self.coming()
        self.assertEqual((left["enabled"], left["over"], left["next_run_label"]), (True, False, "Sat Dec 19, 18:00 MST"))
        await self.run_at("2026-12-19", "18:00")
        self.now = datetime(2026, 12, 19, 18, 1, tzinfo=DENVER).timestamp()
        left, = await self.coming()
        self.assertEqual((left["enabled"], left["over"], left["next_run_label"], len(self.sent)), (False, True, "", 2))
        status, reply = await self.ask("POST", f"/api/message-schedules/{left['id']}", body={"enabled": True})
        self.assertEqual((status, reply["error"]), (400, "it has no times left: remove it and schedule the message again"))

    async def test_it_waits_for_a_quiet_moment(self):
        await self.schedule()
        poll, busy = self.engine._poll_node, {"rx_keyed": True}

        async def keyed(node_id):
            return {**await poll(node_id), **busy}

        self.engine._poll_node = keyed
        await self.engine.run_due(datetime(2026, 12, 16, 19, 0))
        await asyncio.sleep(0.1)
        self.assertEqual(self.sent, [])
        busy.clear()
        await asyncio.gather(*self.engine.scheduled_actions.plays.values())
        self.assertEqual(len(self.sent), 1)

    async def test_one_removed_while_it_waits_does_not_play_though_it_is_scheduled_again_for_later(self):
        made = await self.schedule()
        poll, busy = self.engine._poll_node, {"rx_keyed": True}

        async def keyed(node_id):
            return {**await poll(node_id), **busy}

        self.engine._poll_node = keyed
        await self.engine.run_due(datetime(2026, 12, 16, 19, 0))
        await asyncio.sleep(0.05)
        await self.ask("DELETE", f"/api/message-schedules/{made['id']}")
        await self.schedule(days=[5])
        busy.clear()
        await asyncio.gather(*self.engine.scheduled_actions.plays.values())
        self.assertEqual((self.sent, (await self.coming())[0]["last_result"]), ([], ""))

    async def test_the_dates_shown_first_are_the_next_ones_it_plays(self):
        status, reply = await self.ask("POST", "/api/message-schedules/preview", body=self.body(times=["19:00", "11:00"], days=[2]))
        self.assertEqual((status, reply["when"], reply["runs"], reply["more"]), (200, "Wed at 11:00 and 19:00", [
            "Wed Dec 16, 19:00 MST", "Wed Dec 23, 11:00 MST", "Wed Dec 23, 19:00 MST", "Wed Dec 30, 11:00 MST",
            "Wed Dec 30, 19:00 MST", "Wed Jan 6, 11:00 MST"], True))
        status, reply = await self.ask("POST", "/api/message-schedules/preview", body=self.body(days=[6], until="2026-12-27"))
        self.assertEqual((reply["runs"], reply["more"]), (["Sun Dec 20, 19:00 MST", "Sun Dec 27, 19:00 MST"], False))
        self.now = datetime(2027, 3, 13, 12, 0, tzinfo=DENVER).timestamp()
        status, reply = await self.ask("POST", "/api/message-schedules/preview", body=self.body(times=["02:30"], days=[6], until="2027-03-21"))
        self.assertEqual(reply["runs"], ["Sun Mar 14, 03:00 MDT", "Sun Mar 21, 02:30 MDT"])
        self.assertEqual((self.jobs(), [row[1] for row in self.logged()]), ([], ["save sound"]))

    async def test_what_cannot_be_scheduled_is_refused_in_words_and_not_stored(self):
        for fields, error in (
            ({"times": []}, "pick a time"),
            ({"times": ["7:00 PM"]}, "pick a time"),
            ({"times": "19:00"}, "pick a time"),
            ({"days": []}, "pick at least one day"),
            ({"date": "2026-12-15"}, "that date has already passed"),
            ({"date": "2026-12-16", "times": ["11:00"]}, "none of those times is still to come"),
            ({"until": "soon"}, "pick a last date"),
            ({"until": "2026-12-15"}, "the last date has already passed"),
            ({"until": "2026-12-17", "days": [4]}, "none of those times is still to come"),
            ({"node": REPEATER}, "messages can only be scheduled on a hub"),
            ({"name": "rebooted"}, "pick a saved message"),
            ({"name": "announcements/gone"}, "pick a saved message"),
        ):
            for path in ("/api/message-schedules", "/api/message-schedules/preview"):
                status, reply = await self.ask("POST", path, body=self.body(**fields))
                self.assertEqual((status, reply["error"].startswith(error)), (400, True), (fields, reply))
        self.assertEqual(self.jobs(), [])

    async def test_an_operator_schedules_a_reminder_the_day_before_a_monthly_meeting(self):
        rule = {"weeks": ["2"], "weekday": SAT, "before": 1}
        body = self.body(days=[], monthly=rule, times=["18:00", "12:00"], until="2027-02-12")
        status, shown = await self.ask("POST", "/api/message-schedules/preview", body=body)
        self.assertEqual((status, shown), (200, {
            "when": "2nd Saturday, 1 day before, at 12:00 and 18:00, until Fri Feb 12, 2027",
            "runs": ["Fri Jan 8, 12:00 MST", "Fri Jan 8, 18:00 MST", "Fri Feb 12, 12:00 MST", "Fri Feb 12, 18:00 MST"], "more": False}))
        made = await self.schedule(days=[], monthly=rule, times=["18:00", "12:00"], until="2027-02-12")
        self.assertEqual((made["when"], made["next_run_label"], made["over"]), (shown["when"], shown["runs"][0], False))
        self.assertEqual([(item["when"], item["next_run_label"]) for item in await self.coming()], [(shown["when"], shown["runs"][0])])
        for day, clock in (("2027-01-08", "12:00"), ("2027-01-08", "18:00"), ("2027-01-09", "12:00"), ("2027-02-12", "18:00"), ("2027-03-12", "12:00")):
            await self.run_at(day, clock)
        self.assertEqual((len(self.sent), self.jobs()[0].enabled), (3, True))
        self.now = datetime(2027, 2, 12, 18, 1, tzinfo=DENVER).timestamp()
        self.assertEqual([(item["over"], item["next_run_label"]) for item in await self.coming()], [(True, "")])

    async def test_a_day_of_the_month_shows_only_the_months_that_have_it(self):
        for now, rule, when, runs in (
            (NOON, {"day": 31}, "31st of the month at 19:00",
             ["Thu Dec 31", "Sun Jan 31", "Wed Mar 31", "Mon May 31", "Sat Jul 31", "Tue Aug 31"]),
            # Just after a 31st, a year with a leap day ahead: there are still more than the six shown.
            (datetime(2028, 1, 31, 20, 0, tzinfo=DENVER).timestamp(), {"day": 31}, "31st of the month at 19:00",
             ["Fri Mar 31", "Wed May 31", "Mon Jul 31", "Thu Aug 31", "Tue Oct 31", "Sun Dec 31"]),
        ):
            self.now = now
            status, shown = await self.ask("POST", "/api/message-schedules/preview", body=self.body(days=[], monthly=rule))
            self.assertEqual((status, shown["when"], [run.split(",")[0] for run in shown["runs"]], shown["more"]), (200, when, runs, True))

    async def test_a_monthly_repeat_that_makes_no_sense_is_refused_in_words_and_not_stored(self):
        for rule, error in (
            ("monthly", "pick a weekday or a day of the month"),
            ({}, "pick 1st, 2nd, 3rd, 4th or last"),
            ({"weeks": [], "weekday": 2}, "pick 1st, 2nd, 3rd, 4th or last"),
            ({"weeks": ["5"], "weekday": 2}, "pick 1st, 2nd, 3rd, 4th or last"),
            ({"weeks": ["1", 2], "weekday": 2}, "pick 1st, 2nd, 3rd, 4th or last"),
            ({"weeks": ["1"]}, "pick a weekday"),
            ({"weeks": ["1"], "weekday": 7}, "pick a weekday"),
            ({"weeks": ["1"], "weekday": True}, "pick a weekday"),
            ({"day": 0}, "pick a day of the month"),
            ({"day": 32}, "pick a day of the month"),
            ({"day": "15"}, "pick a day of the month"),
            ({"day": 15, "weeks": ["1"], "weekday": 2}, "pick a day of the month"),
            ({"day": 15, "before": 29}, "pick how many days before, up to 28"),
            ({"day": 15, "before": -1}, "pick how many days before"),
            ({"day": 15, "before": 1.5}, "pick how many days before"),
        ):
            for path in ("/api/message-schedules", "/api/message-schedules/preview"):
                status, reply = await self.ask("POST", path, body=self.body(days=[], monthly=rule))
                self.assertEqual((status, reply["error"].startswith(error)), (400, True), (rule, reply))
        for fields in ({"days": [2]}, {"days": [], "date": "2026-12-19"}):
            status, reply = await self.ask("POST", "/api/message-schedules", body=self.body(monthly={"day": 15}, **fields))
            self.assertEqual((status, reply["error"]), (400, "pick one way to repeat"))
        self.assertEqual(self.jobs(), [])

    async def test_the_number_of_times_a_day_has_a_limit(self):
        times = [f"{hour:02}:{minute:02}" for hour in range(24) for minute in (0, 30)]
        status, reply = await self.ask("POST", "/api/message-schedules/preview", body=self.body(times=[*times, "12:15"]))
        self.assertEqual((status, reply["error"]), (400, "pick at most 48 times a day"))
        self.assertEqual((await self.ask("POST", "/api/message-schedules/preview", body=self.body(times=times)))[0], 200)

    async def test_a_message_without_its_audio_is_scheduled_when_it_can_be_spoken(self):
        (self.library / f"{NET}.ulaw").unlink()
        await self.schedule()
        await self.run_at("2026-12-16", "19:00")
        self.assertEqual((await self.coming())[0]["last_result"], f"played {NET}")
        advanced = {"node": HUB, "action": "play", "sound": NET, "scope": "links", "at": "20:00", "days": [1]}
        self.assertIn(NET, (await self.ask("GET", "/api/schedule", "ada"))[1]["sounds"])
        self.assertEqual((await self.ask("POST", "/api/schedule", "ada", advanced))[0], 200)
        self.engine.sounds.asl_tts = "/nowhere/asl-tts"
        self.engine.messages.store.put(replace(self.store.get(NET), text="Never spoken yet."))
        for user, path, body in (("op", "/api/message-schedules", self.body()), ("ada", "/api/schedule", advanced)):
            status, reply = await self.ask("POST", path, user, body)
            self.assertEqual((status, reply["error"]), (400, "text-to-speech isn't installed, so it can't be spoken"))

    async def test_a_recording_without_its_audio_is_not_scheduled(self):
        await self.upload("op", title="Club song")
        song = "announcements/club-song"
        (self.library / f"{song}.ulaw").unlink()
        status, reply = await self.ask("POST", "/api/message-schedules", body=self.body(name=song))
        self.assertEqual((status, reply["error"]), (400, "pick a saved message"))

    async def test_an_edited_message_plays_the_new_wording_and_the_list_says_where_it_is_scheduled(self):
        await self.schedule(days=[0, 1, 2, 3, 4, 5, 6])
        await self.schedule("eve", node=EVENT_1, days=[], date="2026-12-19")
        _, info = await self.call("op", "edit", {"name": NET, "title": "Net", "text": "At nine.", "voice": AMY})
        self.assertEqual([(item["node"], item["where"], item["when"], item["enabled"]) for item in info["scheduled"][NET]], [
            (HUB, "Hub", "Every day at 19:00", True), (EVENT_1, "Event 1", "Once, Sat Dec 19, 2026 at 19:00", True)])
        self.assertEqual((await self.coming())[0]["title"], "Net")
        await self.run_at("2026-12-16", "19:00")
        self.assertEqual((len(self.sent), self.audio()), (1, f"{AMY}\nAt nine."))


class FinishedWordingTests(MessageScheduleCase):
    """Messages that name the club and callsign of the node they play on (#194)."""

    on_air = {HUB: OnAir("Hub Club", "N0HUB"), EVENT_1: OnAir("Event Club")}
    ID = "announcements/station-id"

    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.save(title="Station ID", text="This is {callsign}.", node=HUB)

    async def test_one_that_cannot_be_said_on_the_node_is_refused_with_the_reason(self):
        for path in ("", "/preview"):
            status, reply = await self.ask("POST", f"/api/message-schedules{path}", body=self.body(node=EVENT_1, name=self.ID))
            self.assertEqual((status, "Event 1 has no callsign set" in reply["error"]), (400, True), reply)
        status, reply = await self.ask("POST", "/api/schedule", "ada", {
            "node": EVENT_1, "action": "play", "sound": self.ID, "scope": "links", "at": "19:00", "days": [2]})
        self.assertEqual((status, "Event 1 has no callsign set" in reply["error"]), (400, True), reply)
        self.assertEqual(self.jobs(), [])
        await self.schedule(name=self.ID)

    async def test_coming_up_shows_what_it_says_there_or_why_it_cannot(self):
        await self.schedule(name=self.ID)
        await self.schedule(node=EVENT_1)
        self.assertEqual([(item["text"], item["problem"]) for item in await self.coming()], [("This is N0HUB.", "")])
        self.assertEqual([(item["text"], item["problem"]) for item in await self.coming(EVENT_1)], [("The net is at eight.", "")])
        await self.call("op", "edit", {"name": NET, "title": "Net tonight", "text": "{club}, {callsign}", "voice": AMY, "node": HUB})
        late, = await self.coming(EVENT_1)
        self.assertEqual((late["text"], "Event 1 has no callsign set" in late["problem"]), ("{club}, {callsign}", True), late)


class WhoMayScheduleTests(MessageScheduleCase):
    async def every_way(self, user, job, node):
        """The status of everything a person can do to a message's schedule on ``node``."""
        return [(await self.ask(method, path, user, body))[0] for method, path, body in (
            ("GET", f"/api/message-schedules?node={node}", None),
            ("POST", "/api/message-schedules/preview", self.body(node=node)),
            ("POST", "/api/message-schedules", self.body(node=node)),
            ("POST", f"/api/message-schedules/{job.id}", {"enabled": False}),
            ("POST", f"/api/message-schedules/{job.id}", {"enabled": True}),
            ("DELETE", f"/api/message-schedules/{job.id}", None))]

    async def test_an_operator_may_on_the_nodes_they_control_whoever_scheduled_it(self):
        for owner, user in (("ada", "op"), ("op", "eve"), ("eve", "ada")):
            for job in self.jobs():
                self.engine.schedule.delete(job.id)
            await self.schedule(owner, node=EVENT_1)
            self.assertEqual(await self.every_way(user, self.jobs()[0], EVENT_1), [200] * 6, user)

    async def test_nobody_may_on_a_node_they_do_not_control(self):
        await self.schedule("ada")
        job, = self.jobs()
        self.assertEqual(await self.every_way("eve", job, HUB), [403] * 6)
        for user in ("vi", None):
            self.assertEqual(await self.every_way(user, job, HUB), [401] * 6, user)
        self.assertEqual([self.engine.schedule.get(job.id).enabled, len(self.jobs())], [True, 1])
        self.assertEqual({row[1:2] + row[4:] for row in self.logged() if row[0] == "eve"},
                         {(name, "refused") for name in ("schedule message", "pause schedule", "resume schedule", "remove schedule")})

    async def test_who_may_is_asked_before_the_request_is_read(self):
        made = await self.schedule()
        for user, refused in (("eve", 403), ("vi", 401), (None, 401), ("op", 400)):
            headers = {"Cookie": f"asl-rm={self.tokens[user]}"} if user else {}
            response = await self.client.post(f"/api/message-schedules/{made['id']}", data="no json", headers=headers)
            self.assertEqual(response.status, refused, user)

    async def test_an_operator_reaches_no_other_scheduled_action_that_way(self):
        store = self.engine.schedule
        others = [store.add(Job(node=HUB, at="20:00", days=[1], owner="ada", **fields)) for fields in (
            {"action": "connect", "target": "1986"}, {"action": "play", "sound": "rebooted", "scope": "links"})]
        others.append(store.add(message(node=REPEATER, days=[1], owner="ada")))
        for job in others:
            for method, body in (("POST", {"enabled": False}), ("DELETE", None)):
                status, reply = await self.ask(method, f"/api/message-schedules/{job.id}", "op", body)
                self.assertEqual((status, reply["error"]), (404, "that scheduled message is gone"))
        self.assertEqual((await self.coming(), len(self.jobs())), ([], 3))

    async def test_operators_are_still_refused_the_whole_schedule(self):
        made = await self.schedule()
        for method, path, body in (("GET", "", None), ("POST", "", {}), ("PUT", f"/{made['id']}", {}), ("DELETE", f"/{made['id']}", None),
                                   ("POST", f"/{made['id']}", {"enabled": False}), ("POST", f"/{made['id']}/run", {})):
            status, reply = await self.ask(method, f"/api/schedule{path}", "op", body)
            self.assertEqual((status, "admin required" in reply["error"]), (403, True), (method, path))

    async def test_one_stops_playing_when_its_owner_loses_the_node_or_the_role_or_is_removed(self):
        await self.schedule()
        for change, result in (
            (lambda: self.auth.update_user("op", "operator", [EVENT_1]), f"skipped: op may not control {HUB}"),
            (lambda: self.auth.update_user("op", "viewer", None), f"skipped: op may not control {HUB}"),
            (lambda: self.auth.update_user("op", "operator", [HUB]), f"played {NET}"),
            (lambda: self.auth.delete_user("op"), "skipped: the account op was removed"),
        ):
            change()
            await self.run_at("2026-12-16", "19:00")
            self.assertEqual((await self.coming(user="ada"))[0]["last_result"], result)
        self.assertEqual(len(self.sent), 1)


class DeletedMessageTests(MessageScheduleCase):
    async def test_deleting_one_asks_naming_every_schedule_and_then_removes_them(self):
        await self.schedule("ada", days=[0, 1, 2, 3, 4, 5, 6])
        await self.schedule("op", node=EVENT_1, days=[], date="2026-12-19")
        self.engine.schedule.add(message(node=REPEATER, days=[1], owner="ada", enabled=False))
        kept = self.engine.schedule.add(message(days=[1], sound="announcements/other"))
        status, reply = await self.call("eve", "delete", {"name": NET})  # who may not control Hub
        self.assertEqual((status, reply["confirm"]), (409, (
            '"Net tonight" is scheduled:\n- Hub: Every day at 19:00\n- Event 1: Once, Sat Dec 19, 2026 at 19:00\n'
            '- Ridge Hill: Tue at 19:00 (paused)\nDelete it and remove what is listed here?')))
        self.assertEqual((len(self.jobs()), (await self.listed())["name"]), (4, NET))
        await self.schedule("op", days=[5])  # meanwhile, so it is asked again
        status, again = await self.call("eve", "delete", {"name": NET, "confirmed": reply["schedules"]})
        self.assertEqual((status, len(again["schedules"])), (409, 4))
        status, done = await self.call("eve", "delete", {"name": NET, "confirmed": again["schedules"]})
        self.assertEqual((status, list(done["scheduled"])), (200, ["announcements/other"]))
        self.assertEqual([job.id for job in self.jobs()], [kept.id])
        last = self.logged()[-1]
        self.assertEqual(last[:3] + last[4:], ("eve", "delete sound", NET, "done"))
        self.assertIn("removed from the schedule: Hub: Every day at 19:00", last[3])
        self.assertNotIn("refused", [row[4] for row in self.logged()])

    async def test_a_page_gets_the_question_for_one_that_is_not_scheduled_too(self):
        # However old its list: nothing goes without a question.
        status, reply = await self.call("op", "delete", {"name": NET, "ask": True})
        self.assertEqual((status, reply["confirm"], reply["schedules"]), (409, 'Delete "Net tonight"?', []))
        self.assertIsNotNone(await self.listed())
        self.assertEqual((await self.call("op", "delete", {"name": NET, "confirmed": []}))[0], 200)

    async def test_one_whose_schedules_are_over_goes_unasked_and_takes_them_along(self):
        await self.schedule(days=[], date="2026-12-19")
        self.now = datetime(2026, 12, 20, 12, 0, tzinfo=DENVER).timestamp()
        self.assertEqual((await self.call("op", "delete", {"name": NET}))[0], 200)
        self.assertEqual(self.jobs(), [])

    async def test_a_failed_delete_keeps_the_schedules(self):
        made = await self.schedule()
        self.helper_fails = True
        self.assertEqual((await self.call("op", "delete", {"name": NET, "confirmed": [str(made["id"])]}))[0], 400)
        self.assertEqual(len(self.jobs()), 1)

    async def test_a_new_message_never_plays_on_the_schedule_of_one_that_went(self):
        made = await self.schedule()
        await self.call("op", "delete", {"name": NET, "confirmed": [str(made["id"])]})
        self.assertEqual((await self.save())["name"], NET)
        self.assertEqual(self.jobs(), [])
        # One whose file was taken away by hand, with nothing else known about it, leaves its schedule behind.
        old = "announcements/old-id"
        self.engine.schedule.add(message(days=[1], sound=old))
        self.assertEqual((await self.save(title="Old ID"))["name"], f"{old}-2")
        status, reply = await self.call("op", "save", {"name": "old-id", "title": "Old ID", "text": "Hello", "voice": AMY})
        self.assertEqual((status, reply["error"]), (400, "something is still scheduled under that name: give it another title"))
        self.assertEqual((await self.upload("op", name="old-id"))[0], 400)
        self.assertEqual([item["title"] for item in await self.coming()], ["old-id"])


class FailedMessageTests(MessageScheduleCase):
    """The ⚠ of a message that didn't play."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.answer = "Error: no such node"

        async def run_command(command, local):
            self.sent.append(command)
            return self.answer

        self.engine.run_command = run_command

    async def flags(self, user):
        """The flags a page gets as it connects, as {node: (kind, reason)}."""
        async with self.client.ws_connect("/ws", headers={"Cookie": f"asl-rm={self.tokens[user]}"} if user else {}) as socket:
            await socket.send_json({"action": "subscribe", "nodes": [HUB]})
            await socket.send_json({"action": "ping"})
            found = None
            while (answer := await socket.receive_json(timeout=5))["type"] != "pong":
                if answer["type"] == "schedule_flags":
                    found = {node: (flag["kind"], flag["reason"]) for node, flag in answer["data"].items()}
            return found

    async def test_operators_who_may_control_the_node_get_it_until_they_see_coming_up(self):
        await self.schedule("ada")
        await self.run_at("2026-12-16", "19:00")
        flag = {HUB: ("message", f"Play sound {NET}: failed: Error: no such node")}
        self.assertRegex((await self.coming())[0]["last_run_label"], r"^\w{3} \w{3} \d+, \d\d:\d\d M[SD]T$")
        self.assertEqual([await self.flags(user) for user in ("ada", "op", "eve", "vi", None)], [flag, flag, {}, None, None])
        _, info = await self.ask("GET", f"/api/message-schedules?node={HUB}")
        self.assertEqual(info["schedules"][0]["last_result"], "failed: Error: no such node")
        # Nor does opening Scheduled links, or another hub's Announce, clear what it doesn't show.
        for body, left in (({}, flag), ({"node": EVENT_1}, flag), ({"node": HUB}, {})):
            self.assertEqual((await self.ask("POST", "/api/schedule/seen", body={"upto": info["flags_upto"], **body}))[0], 200)
            self.assertEqual(await self.flags("op"), left, body)
        self.assertEqual(await self.flags("ada"), flag)
        await self.ask("POST", "/api/schedule/seen", "ada", {"upto": info["flags_upto"]})  # with the whole schedule open
        self.assertEqual(await self.flags("ada"), {})

    async def test_an_operator_gets_none_of_an_admins_other_actions_and_cannot_clear_them(self):
        for job in (Job(node=HUB, action="play", sound="rebooted", scope="links", at="19:00", days=[2], owner="ada"),
                    message(node=REPEATER, days=[2], owner="ada")):
            self.engine.schedule.add(job)
        await self.run_at("2026-12-16", "19:00")
        self.assertEqual(await self.flags("op"), {})
        self.assertEqual({node: kind for node, (kind, _) in (await self.flags("ada")).items()}, {HUB: "action", REPEATER: "action"})
        await self.ask("POST", "/api/schedule/seen", "ada", {"upto": 99, "node": HUB})  # Announce shows no such action
        self.assertEqual(set(await self.flags("ada")), {HUB, REPEATER})

    async def changed_while_it_waits(self, change, busy_for=0.0):
        """What the last entry in the action log says of one that ``change`` was made to, and the flags an operator gets."""
        made = await self.schedule("eve", node=EVENT_1)
        poll, busy, reads = self.engine._poll_node, {"rx_keyed": True}, []

        async def keyed(node_id):
            reads.append(node_id)
            return {**await poll(node_id), **busy}

        with mock.patch.object(self.engine, "_poll_node", keyed), mock.patch.object(monitor, "POLITE_WAIT", busy_for or 300):
            await self.engine.run_due(datetime(2026, 12, 16, 19, 0))
            while len(reads) < 3:  # it is waiting
                await asyncio.sleep(0.01)
            await change(made)
            if not busy_for:
                busy.clear()
            await asyncio.gather(*self.engine.scheduled_actions.plays.values())
        row = self.log.recent()[0]
        self.assertEqual((row["action"], row["node"], row["target"], self.sent), ("scheduled play sound", EVENT_1, NET, []))
        for job in self.jobs():
            self.engine.schedule.delete(job.id)
        return row["result"], row["detail"], await self.flags("op")

    async def test_one_paused_removed_or_edited_by_hand_while_it_waits_is_logged_without_a_flag(self):
        async def pause(made):
            await self.ask("POST", f"/api/message-schedules/{made['id']}", body={"enabled": False})

        async def remove(made):
            await self.ask("DELETE", f"/api/message-schedules/{made['id']}")

        async def edit(made):
            status, reply = await self.ask("PUT", f"/api/schedule/{made['id']}", "ada", {
                "node": EVENT_1, "action": "play", "sound": "rebooted", "scope": "links", "at": "19:00", "days": [2]})
            self.assertEqual(status, 200, reply)

        async def delete_message(made):
            status, reply = await self.call("op", "delete", {"name": NET, "confirmed": [made["id"]]})
            self.assertEqual(status, 200, reply)

        # Also when the hub then stays busy for as long as it waits.
        for change, busy_for, why in ((pause, 0, "paused"), (remove, 0, "removed"), (edit, 0, "edited"), (pause, 0.3, "paused"),
                                      (remove, 0.3, "removed"), (delete_message, 0, "removed")):
            with self.subTest(why, busy_for=busy_for):
                self.assertEqual(await self.changed_while_it_waits(change, busy_for),
                                 ("refused", f"skipped: it was {why} while it waited to play", {}))

    async def test_one_whose_owner_loses_the_hub_while_it_waits_is_still_flagged(self):
        async def lose(_made):
            self.auth.delete_user("eve")

        why = "skipped: the account eve was removed"
        self.assertEqual(await self.changed_while_it_waits(lose), ("refused", why, {EVENT_1: ("message", f"Play sound {NET}: {why}")}))

    async def test_one_an_outside_node_would_hear_is_skipped_without_a_flag(self):
        async def poll(node_id):
            return {"node": node_id, "online": True, "conns": [{"node": "1986", "direction": "OUT", "state": "ESTABLISHED"}]}

        self.engine._poll_node = poll
        await self.schedule()
        await self.run_at("2026-12-16", "19:00")
        self.assertEqual((await self.coming())[0]["last_result"], "skipped: 1986 would hear it: Hub is linked to it")
        self.assertEqual((self.sent, await self.flags("op")), ([], {}))


class AdvancedScheduleTests(MessageScheduleCase):
    """What the schedule in Admin shows of one, and may do with it."""

    def form(self, **fields):
        return {"node": HUB, "action": "play", "sound": NET, "scope": "links", "at": "19:00", "days": [2], "date": "", "note": "", **fields}

    async def listed_jobs(self):
        _, info = await self.ask("GET", "/api/schedule", "ada")
        return info["jobs"]

    async def test_one_the_form_has_no_room_for_is_shown_whole_and_the_form_cannot_cut_it_down(self):
        for fields, when, days in (({"times": ["12:30", "19:00"]}, "Wed at 12:30 and 19:00", "Wed"),
                                   ({"until": "2026-12-30"}, "Wed at 19:00, until Wed Dec 30, 2026", "Wed"),
                                   ({"days": [], "monthly": {"weeks": ["3", "last"], "weekday": WED, "before": 2}},
                                    "3rd and last Wednesday, 2 days before, at 19:00", "3rd and last Wednesday, 2 days before"),
                                   ({"days": [], "monthly": {"day": 29}}, "29th of the month at 19:00", "29th of the month")):
            made = await self.schedule(**fields)
            job, = await self.listed_jobs()
            self.assertEqual((job["when"], job["days_label"], job["owner"]), (when, days, "op"))
            self.assertTrue(job["next_run_label"])
            for body in (self.form(), self.form(at=job["at"], note="mine"), self.form(action="connect", target="1986")):
                status, reply = await self.ask("PUT", f"/api/schedule/{made['id']}", "ada", body)
                self.assertEqual((status, "schedule the message again in Announce" in reply["error"]), (400, True))
            kept, = self.jobs()
            self.assertEqual((kept.when(), kept.owner), (when, "op"))
            for enabled in (False, True):
                self.assertEqual((await self.ask("POST", f"/api/schedule/{made['id']}", "ada", {"enabled": enabled}))[0], 200)
                self.assertEqual((self.jobs()[0].enabled, self.jobs()[0].when()), (enabled, when))
            self.assertEqual((await self.ask("POST", f"/api/schedule/{made['id']}/run", "ada", {}))[1]["result"], f"played {NET}")
            self.assertEqual((await self.ask("DELETE", f"/api/schedule/{made['id']}", "ada"))[0], 200)
            self.assertEqual(self.logged()[-1][1:4], ("remove schedule", f"#{made['id']}", f"{when} play sound"))

    async def test_a_simple_one_is_edited_there_and_one_made_there_is_a_message_schedule(self):
        made = await self.schedule()
        self.assertNotIn("when", (await self.listed_jobs())[0])
        status, reply = await self.ask("PUT", f"/api/schedule/{made['id']}", "ada", self.form(at="20:00", days=[3]))
        self.assertEqual((status, reply["job"]["at"]), (200, "20:00"))
        self.assertEqual([(item["when"], item["owner"]) for item in await self.coming()], [("Thu at 20:00", "ada")])


class NoRolesTests(MessageScheduleCase):
    """A site with no ``role`` keys has no scheduled messages, and its sounds and schedule answer as before."""

    @staticmethod
    def nodes():
        return [node(HUB), node(EVENT_1)]

    async def test_there_is_nothing_new(self):
        monthly = self.body(days=[], monthly={"day": 15})
        for method, path, body in (("GET", f"?node={HUB}", None), ("POST", "", self.body()), ("POST", "/preview", self.body()),
                                   ("POST", "", monthly), ("POST", "/preview", monthly),
                                   ("POST", "/1", {"enabled": False}), ("DELETE", "/1", None)):
            self.assertEqual((await self.ask(method, f"/api/message-schedules{path}", "ada", body))[0], 404, (method, path))
        _, info = await self.call("op")
        self.assertEqual(set(info), {"tts", "voices", "library", "max_chars", "can_save", "can_upload", "max_upload_mb"})
        job = self.engine.schedule.add(message(days=[2]))
        _, info = await self.ask("GET", "/api/schedule", "op")
        self.assertEqual(set(info["jobs"][0]), {
            "id", "node", "action", "action_label", "at", "days", "days_label", "date", "owner", "target", "permanent", "sound",
            "scope", "template", "note", "enabled", "last_run", "last_result", "next_run", "next_run_label"})
        # Its sound goes unasked, and what plays it stays on the schedule, as ever.
        self.assertEqual((await self.call("ada", "delete", {"name": NET}))[0], 200)
        self.assertEqual([item.id for item in self.jobs()], [job.id])


if __name__ == "__main__":
    unittest.main()
