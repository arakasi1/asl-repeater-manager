"""ScheduledActions by itself, with stand-ins for what it is given: who may do what (schedule_rights.py has the table), and
what runs when it is due."""

import asyncio
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from schedule_rights import HUB, MESSAGE, NETWORK, OUTSIDE, SOUND, STOCK, TIME, WAYS, WHO

from asl_rm import demo
from asl_rm.auth import User
from asl_rm.command_result import Result
from asl_rm.config import CommandTemplate, Settings
from asl_rm.demo_network import LiveLinks
from asl_rm.hearers import WouldHear
from asl_rm.schedule import Job, ScheduleStore
from asl_rm.scheduled_actions import Ready, Refused, ScheduledActions, StayedBusy, Way, Why
from asl_rm.verbs import Verbs

DUE = datetime(2099, 11, 10, 20, 0)  # a Tuesday
LETTERS = {Why.NOT_OPERATOR: "L", Why.ADMINS_ONLY: "S", Why.NODE: "N"}
ASKED = {"edit": Way.EDIT, "away": Way.EDIT, "pause": Way.PAUSE, "resume": Way.RESUME, "run": Way.RUN, "remove": Way.REMOVE}


class ActionsCase(unittest.IsolatedAsyncioTestCase):
    site = NETWORK

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ScheduleStore(Path(tmp.name) / "schedule.db")
        self.addCleanup(self.store.close)
        self.settings = Settings(nodes=self.site.nodes, commands=[CommandTemplate(TIME, "Say time")])
        self.users = {"ada": User("ada", "admin", None)}
        self.links = LiveLinks(connect_seconds=0, links=[])
        self.happened, self.log, self.flags = [], [], []
        self.quiet = asyncio.Event()
        self.quiet.set()
        self.unsayable = self.busy = self.heard = None
        verbs = Verbs({node.node: node.network for node in self.site.nodes}, send=self.send, read=self.read)
        verbs.confirm_poll = verbs.left_seconds = 0.01
        self.actions = ScheduledActions(
            self.store, self.settings, verbs, account=self.users.get, barred=self.barred, send=self.send, record=self.record,
            flag=self.flag, make_way=self.make_way, sounds=lambda: [SOUND, MESSAGE], sayable=self.sayable, ready=self.ready,
            clear=self.clear, play=self.play)

    async def send(self, command, local):
        self.happened.append(command)
        return Result.read(demo.command_result(command, local, self.links))

    async def read(self, node):
        return demo.snapshot(node, links=self.links)

    def barred(self, name, nodes):
        user = self.users.get(name)
        if user is None:
            return f"the account {name} was removed"
        return next((f"{name} may not control {node}" for node in nodes if not user.can_command(node)), "")

    def record(self, user, action, **fields):
        self.log.append((user, action, fields["result"], fields["detail"], fields["peer"]))

    async def flag(self, node, reason, *, kind):
        self.flags.append((node, reason, kind))

    async def make_way(self, job):
        self.happened.append(f"way for {job.action}")

    def sayable(self, job):
        if self.unsayable:
            raise ValueError(self.unsayable)

    async def ready(self, job):
        self.happened.append("ready")
        return Ready(current=lambda: True, play=lambda: self.play(job))

    async def clear(self, node):
        await self.quiet.wait()
        if self.busy:
            raise StayedBusy(self.busy)

    async def play(self, job):
        if self.heard:
            raise WouldHear(self.heard)
        self.happened.append(f"play {job.sound}")

    def job(self, kind="connect", owner="ada", **fields):
        return self.store.add(Job(**{"owner": owner, **self.site.fields(kind), **fields}))

    def result(self, job):
        return self.store.get(job.id).last_result

    async def waiting(self):
        """Until every play that was started waits for its node."""
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        self.assertEqual(self.happened[-1], "ready")

    async def over(self):
        await asyncio.gather(*self.actions.plays.values())


class NetworkRightsTests(ActionsCase):
    """The table, on a site with node roles."""

    def user(self, who, kind):
        role, _ = WHO[who]
        return User("them", role, self.site.kept_to(who, kind)) if role else None

    def answer(self, *asked):
        """The letter for asking all of ``asked``, each a way and a job."""
        try:
            for user, way, job in asked:
                self.actions.check(user, way, job)
        except Refused as refusal:
            return LETTERS[refusal.why]
        except ValueError:
            return "?"
        return "+"

    def test_who_may_do_what(self):
        for kind, who, letters in self.site.each():
            user = self.user(who, kind)
            for way, letter in zip(WAYS[:-1], letters):
                with self.subTest(kind=kind, who=who, way=way):
                    asked = [(user, ASKED[way], Job(owner="ada", **self.site.fields(kind)))] if way != "add" else []
                    if way in ("add", "edit", "away"):  # an edit is two questions: of the one there is, and of what it becomes
                        becomes = self.site.away() if way == "away" else self.site.fields(kind)
                        asked.append((user, Way.SAVE, Job(owner="them", **becomes)))
                    self.assertEqual(self.answer(*asked), letter)

    async def test_whose_run_when_they_come_due(self):
        for kind, who, letters in self.site.each():
            self.users["them"] = self.user(who, kind)
            self.links.links = []
            self.happened.clear()
            with self.subTest(kind=kind, who=who):
                result = await self.actions.run(self.job(kind, "them"))
                if letters[-1] == "+":
                    self.assertNotRegex(result, "^(skipped|failed)")
                else:
                    self.assertEqual((result, self.happened), (self.site.skipped(who, kind, letters[-1], "them"), []))

    def test_whether_they_may_use_the_schedule_at_all(self):
        for kind, who, letters in self.site.each():
            if kind == "connect":
                try:
                    self.actions.check_user(self.user(who, kind))
                    found = "+"
                except Refused as refusal:
                    found = LETTERS[refusal.why]
                self.assertEqual(found, letters[0] if letters[0] in "LS" else "+", who)


class StockRightsTests(NetworkRightsTests):
    """The table, on a site without them."""

    site = STOCK


class SaveTests(ActionsCase):
    def test_who_they_are_comes_before_what_is_wrong_with_it(self):
        ada, kept = self.users["ada"], User("kept", "admin", ["1995"])
        bad = {**self.site.fields("connect"), "at": "25:00", "owner": "ada"}
        with self.assertRaisesRegex(ValueError, "pick a time"):
            self.actions.check(ada, Way.SAVE, Job(**bad))
        with self.assertRaises(Refused):
            self.actions.check(kept, Way.SAVE, Job(**bad))

    def test_one_that_cannot_be_said_is_neither_saved_nor_resumed_but_paused(self):
        self.unsayable = "Hub has no callsign"
        job = Job(owner="ada", **self.site.fields("message"))
        for way in Way:
            if way in (Way.SAVE, Way.RESUME):
                with self.assertRaisesRegex(ValueError, "no callsign"):
                    self.actions.check(self.users["ada"], way, job)
            else:
                self.actions.check(self.users["ada"], way, job)


class DueTests(ActionsCase):
    async def test_it_makes_way_for_a_scheduled_link_that_ends_before_it_is_sent(self):
        job = self.job()
        await self.actions.run_due(DUE)
        self.assertEqual(self.happened, ["way for connect", f"rpt cmd {HUB} ilink 3 {OUTSIDE}"])
        self.assertTrue(self.result(job).startswith("ran "))
        self.assertEqual([entry[:3] + entry[4:] for entry in self.log], [("ada", "scheduled connect", "done", "schedule")])

    async def test_only_what_is_set_for_the_minute_runs_and_a_one_time_one_turns_itself_off(self):
        later, paused = self.job("disconnect_all", at="20:01"), self.job("disconnect_all")
        self.store.set_enabled(paused.id, False)
        once = self.job("command", days=[], date="2099-11-10")
        await self.actions.run_due(DUE)
        self.assertEqual(self.happened, ["way for command", f"rpt cmd {HUB} status 12"])
        self.assertEqual([self.store.get(job.id).enabled for job in (later, once)], [True, False])

    async def test_one_that_breaks_is_flagged_and_does_not_hold_up_the_next(self):
        async def broken(job):
            if job.action == "connect":
                raise RuntimeError("no")

        self.actions.make_way = broken
        self.job()
        after = self.job("command")
        with self.assertLogs("asl_rm", "ERROR"):
            await self.actions.run_due(DUE)
        self.assertEqual(self.flags, [(HUB, f"Connect {OUTSIDE}: failed: unexpected error, see the service's log", "action")])
        self.assertTrue(self.result(after).startswith("ran "))

    async def test_a_command_no_longer_in_commands_ini_is_skipped(self):
        job = self.job("command")
        self.settings.commands = []
        await self.actions.run_due(DUE)
        why = "skipped: that command is no longer in commands.ini"
        self.assertEqual((self.result(job), self.flags), (why, [(HUB, f"Command {TIME}: {why}", "action")]))


class PlayTests(ActionsCase):
    """On a site with node roles a play waits for a quiet node."""

    def setUp(self):
        super().setUp()
        self.quiet.clear()

    async def test_it_waits_and_holds_up_nothing_else(self):
        play, other = self.job("play"), self.job("command", at="20:00")
        await self.actions.run_due(DUE)
        await self.waiting()
        self.assertEqual((self.result(play), self.result(other)[:4]), ("", "ran "))
        self.quiet.set()
        await self.over()
        self.assertEqual((self.happened[-1], self.result(play)), (f"play {SOUND}", f"played {SOUND}"))

    async def test_one_changed_while_it_waits_is_dropped_without_a_flag_however_the_wait_ends(self):
        def edit(**fields):
            return lambda job: self.store.update(Job(id=job.id, **{"owner": "ada", **self.site.fields("play"), **fields}))

        for change, how in ((lambda job: self.store.delete(job.id), "removed"), (lambda job: self.store.set_enabled(job.id, False), "paused"),
                            (edit(sound=MESSAGE), "edited"), (edit(owner="bob"), "edited"), (edit(scope="links"), "edited")):
            for self.busy in (None, "Hub stayed busy for 5 minutes"):
                with self.subTest(how, busy=self.busy):
                    self.quiet.clear()
                    self.happened.clear()
                    job = self.job("play")
                    await self.actions.run_due(DUE)
                    await self.waiting()
                    change(job)
                    self.quiet.set()
                    await self.over()
                    self.assertEqual((self.happened[-1], self.flags), ("ready", []))
                    self.assertEqual(self.log.pop()[1:4], ("scheduled play sound", "refused", f"skipped: it was {how} while it waited to play"))
                    self.store.delete(job.id)

    async def test_an_edit_that_leaves_what_it_plays_does_not_drop_it(self):
        job = self.job("play")
        await self.actions.run_due(DUE)
        await self.waiting()
        self.store.update(Job(id=job.id, owner="ada", **{**self.site.fields("play"), "at": "21:00"}))
        self.quiet.set()
        await self.over()
        self.assertEqual(self.result(job), f"played {SOUND}")

    async def test_an_owner_removed_meanwhile_and_a_node_that_stays_busy_are_flagged(self):
        for busy, change, why in ((None, lambda: self.users.pop("ada"), "skipped: the account ada was removed"),
                                  ("Hub stayed busy for 5 minutes", lambda: None, "failed: Hub stayed busy for 5 minutes")):
            self.users["ada"] = User("ada", "admin", None)
            self.quiet.clear()
            self.busy = busy
            job = self.job("message")
            await self.actions.run_due(DUE)
            await self.waiting()
            change()
            self.quiet.set()
            await self.over()
            self.assertEqual((self.result(job), self.flags.pop()), (why, (HUB, f"Play sound {MESSAGE}: {why}", "message")))
            self.store.delete(job.id)

    async def test_one_that_an_outside_node_would_hear_is_skipped_without_a_flag(self):
        self.quiet.set()
        self.heard = {OUTSIDE: f"{OUTSIDE} would hear it"}
        job = self.job("play")
        self.assertEqual(await self.actions.run_now(job, by="ada", peer=""), f"skipped: {OUTSIDE} would hear it")
        self.assertEqual((self.result(job), self.flags), (f"skipped: {OUTSIDE} would hear it", []))

    async def test_run_now_while_it_waits_does_not_play_it_twice(self):
        job = self.job("play")
        await self.actions.run_due(DUE)
        await self.waiting()
        asked = asyncio.create_task(self.actions.run_now(job, by="ada", peer="192.0.2.1"))
        await asyncio.sleep(0)
        self.quiet.set()
        self.assertEqual(await asked, f"played {SOUND}")
        self.assertEqual(self.happened.count(f"play {SOUND}"), 1)

    async def test_stopped_while_it_waits_it_says_so(self):
        job = self.job("play")
        await self.actions.run_due(DUE)
        await self.waiting()
        task, = self.actions.plays.values()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(self.result(job), "failed: the dashboard was stopped while this ran")


class StockPlayTests(ActionsCase):
    site = STOCK

    async def test_without_node_roles_it_goes_out_at_once(self):
        self.quiet.clear()
        job = self.job("play")
        await self.actions.run_due(DUE)
        self.assertEqual((self.happened, self.result(job)), (["way for play", f"play {SOUND}"], f"played {SOUND}"))


if __name__ == "__main__":
    unittest.main()
