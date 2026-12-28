"""What a hub plays stays out of outside nodes our nodes dialed (fork feature): scheduled sounds, Play and Speak."""

import time
import unittest
from dataclasses import replace
from datetime import timedelta
from unittest import mock

import test_advanced_drawer as drawer
from test_link_alerts import AlertCase, at
from test_manager_verbs import CANYON, EVENT_1, EVENT_2, HUB, MESA, OUTSIDE, STATEWIDE, VISITOR
from test_schedule_verbs import DUE, SOUND, ScheduleCase

from asl_rm import monitor
from asl_rm.demo_network import EVENT_GUEST, Link
from asl_rm.schedule import Job, ScheduleStore
from asl_rm.server import sounds_play, sounds_speak

PLAYED = f"played {SOUND}"


class PlayCase(ScheduleCase):
    """The hub demo's network, where every node can play and is unkeyed unless ``keyed`` says otherwise.

    Event 1 has dialed an outside node (``EVENT_GUEST``). An outside node has dialed into Hub, as have the repeaters.
    """

    control = "direct"

    async def get_application(self):
        app = await super().get_application()
        app.router.add_post("/api/sounds/play", sounds_play)
        app.router.add_post("/api/sounds/speak", sounds_speak)
        return app

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.keyed, self.silent, self.vague, self.reads = {}, set(), False, 0
        poll = self.engine._poll_node

        async def read(local):
            self.reads += 1
            if local in self.silent:
                return {"node": local, "online": False, "conns": []}
            snapshot = {**await poll(local), "rx_keyed": False, "remote_keyed": False, **self.keyed}
            if self.vague:
                snapshot["conns"] = [{**conn, "direction": ""} for conn in snapshot["conns"]]
            return snapshot

        self.engine._poll_node = read
        for name, value in (("POLITE_POLL", 0.01), ("POLITE_CLEAR", 0.03)):
            patch = mock.patch.object(monitor, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def dial(self, caller, callee, **fields):
        self.links.links.append(Link(caller, callee, **fields))

    def still_dialing(self, caller, callee):
        """``caller`` keeps trying to reach ``callee``, which hears nothing yet."""
        self.dial(caller, callee, made=time.time(), connecting=1e6)

    def hang_up(self, caller, callee):
        self.links.links.remove(Link(caller, callee))

    def heard(self):
        """Each sound played: on which node, and whether to its links."""
        return [(play.node, play.links) for play in self.links.plays]

    async def play_on_schedule(self, node, scope="links"):
        """What comes of a Play sound that is due, from the clock."""
        saved = self.job("play", node, sound=SOUND, scope=scope)
        await self.engine.run_due(DUE)
        result = await self.result(saved)
        self.store.delete(saved.id)
        return result

    async def result(self, saved):
        await self.until(lambda: self.store.get(saved.id).last_result)
        return self.store.get(saved.id).last_result

    async def waiting(self):
        seen = self.reads
        await self.until(lambda: self.reads >= seen + 8)


class ScheduledSoundTests(PlayCase):
    async def test_one_an_outside_node_would_hear_is_skipped_with_the_reason_and_no_flag(self):
        self.assertEqual(await self.play_on_schedule(EVENT_1), f"skipped: {EVENT_GUEST} would hear it: Event 1 is linked to it")
        self.assertEqual((self.heard(), self.flags()), ([], {}))
        row, = self.log.recent()
        self.assertEqual((row["action"], row["node"], row["target"], row["result"], row["detail"]), (
            "scheduled play sound", EVENT_1, SOUND, "refused",
            f"skipped: {EVENT_GUEST} would hear it: Event 1 is linked to it"))

    async def test_it_makes_no_difference_who_made_the_link(self):
        _, data = await self.post("link", node=EVENT_2, target=OUTSIDE, confirm=True)
        self.assertTrue(data["ok"], data)
        self.assertIn(f"{OUTSIDE} would hear it: Event 2 is linked to it", await self.play_on_schedule(EVENT_2))
        self.hang_up(OUTSIDE, HUB)
        self.assertIn("ran ", await self.run_job("connect", HUB, OUTSIDE))
        self.assertIn(f"{OUTSIDE} would hear it: Hub is linked to it", await self.play_on_schedule(HUB))
        self.assertEqual(self.heard(), [])

    async def test_one_dialed_by_another_of_our_nodes_that_hears_the_hub_counts_the_same(self):
        self.dial(CANYON, STATEWIDE)
        self.dial(EVENT_2, EVENT_1)
        for node, who, outside in ((HUB, "Canyon Point", STATEWIDE), (EVENT_2, "Event 1", EVENT_GUEST)):
            self.assertEqual(await self.play_on_schedule(node), f"skipped: {outside} would hear it: {who} is linked to it")
        self.assertEqual(self.heard(), [])

    async def test_every_outside_node_that_would_hear_it_is_named(self):
        self.dial(CANYON, STATEWIDE)
        self.dial(HUB, EVENT_1)
        result = await self.play_on_schedule(HUB)
        self.assertIn(f"{STATEWIDE} would hear it: Canyon Point is linked to it", result)
        self.assertIn(f"{EVENT_GUEST} would hear it: Event 1 is linked to it", result)

    async def test_the_links_are_read_after_the_wait_for_a_quiet_moment(self):
        # One dialed during the wait skips it, and one gone by then doesn't.
        for change, played in ((self.dial, False), (self.hang_up, True)):
            self.keyed = {"rx_keyed": True}
            saved = self.job("play", EVENT_2, sound=SOUND, scope="links")
            await self.engine.run_due(DUE)
            await self.waiting()
            change(EVENT_2, OUTSIDE)
            self.keyed = {}
            result = await self.result(saved)
            self.assertEqual(result == PLAYED, played, result)

    async def test_whoever_dialed_in_hears_it(self):
        self.dial(VISITOR, HUB)  # beside the repeaters and an outside node there already
        self.assertEqual(await self.play_on_schedule(HUB), PLAYED)
        play, = self.links.plays
        self.assertLessEqual({CANYON, MESA, OUTSIDE, VISITOR}, play.heard_by)

    async def test_links_that_cannot_be_read_skip_it(self):
        self.silent = {CANYON}
        self.assertEqual(await self.play_on_schedule(HUB),
                         "skipped: who would hear it isn't known: Canyon Point isn't answering, so its links can't be read")
        self.silent, self.vague = set(), True
        self.assertIn("Event 1 has a link to it, and who dialed isn't known", await self.play_on_schedule(EVENT_1))
        self.assertEqual((self.heard(), self.flags()), ([], {}))
        self.assertEqual({row["result"] for row in self.log.recent()}, {"refused"})

    async def test_a_link_still_connecting_does_not_count_until_it_is_up(self):
        self.still_dialing(EVENT_2, OUTSIDE)
        self.still_dialing(EVENT_2, EVENT_1)  # and nobody further along hears it there
        self.assertEqual(await self.play_on_schedule(EVENT_2), PLAYED)
        self.links.links = [replace(link, connecting=0) for link in self.links.links]
        result = await self.play_on_schedule(EVENT_2)
        self.assertIn(f"{OUTSIDE} would hear it: Event 2 is linked to it", result)
        self.assertIn(f"{EVENT_GUEST} would hear it: Event 1 is linked to it", result)

    async def test_a_link_whose_state_is_not_known_counts(self):
        read = self.engine.verbs.answering
        for state in ("", "UNKNOWN", None):
            async def links(node):
                found = {OUTSIDE: {"node": OUTSIDE, "direction": "OUT"}} if node == EVENT_2 else await read(node)
                return found if state is None else {other: {**conn, "state": state} for other, conn in found.items()}

            with self.subTest(state), mock.patch.object(self.engine.verbs, "answering", links):
                self.assertIn(f"{OUTSIDE} would hear it", await self.play_on_schedule(EVENT_2))
        self.assertEqual(self.heard(), [])

    async def test_a_hub_that_stops_answering_after_the_wait_skips_it(self):
        clears = self.engine.wait_until_clear

        async def then_silent(node):
            await clears(node)
            self.silent = {HUB}

        self.engine.wait_until_clear = then_silent
        self.assertIn("skipped: who would hear it isn't known: Hub isn't answering", await self.play_on_schedule(HUB))
        self.assertEqual(self.heard(), [])

    async def test_a_repeaters_own_radio_plays_it_regardless_and_its_links_follow_the_hub(self):
        self.dial(CANYON, STATEWIDE)
        self.dial(HUB, EVENT_1)
        for repeater in (CANYON, MESA):
            self.assertEqual(await self.play_on_schedule(repeater, scope="local"), PLAYED)
            self.assertIn(f"{EVENT_GUEST} would hear it: Event 1", await self.play_on_schedule(repeater))
        self.assertEqual(self.heard(), [(CANYON, False), (MESA, False)])

    async def test_a_skipped_one_is_not_played_later_and_the_next_time_runs_as_usual(self):
        saved = self.job("play", EVENT_1, sound=SOUND, scope="links")
        once = self.job("play", EVENT_1, sound=SOUND, scope="links", date="2099-11-10")
        await self.engine.run_due(DUE)
        self.assertIn("skipped", await self.result(saved))
        self.assertIn("skipped", await self.result(once))
        await self.until(lambda: not self.engine.scheduled_actions.plays)  # a finished play leaves a moment after its result is saved
        self.hang_up(EVENT_1, EVENT_GUEST)
        await self.engine.run_due(DUE + timedelta(minutes=1))
        self.assertEqual((self.heard(), self.engine.scheduled_actions.plays), ([], {}))
        await self.engine.run_due(DUE + timedelta(days=7))
        await self.until(lambda: self.store.get(saved.id).last_result == PLAYED)
        self.assertEqual(self.heard(), [(EVENT_1, True)])
        self.assertFalse(self.store.get(once.id).enabled)

    async def test_run_now_skips_it_too_and_says_why(self):
        saved = self.job("play", EVENT_1, sound=SOUND, scope="links")
        _, data = await self.call("POST", f"/api/schedule/{saved.id}/run", body={})
        self.assertEqual(data["result"], f"skipped: {EVENT_GUEST} would hear it: Event 1 is linked to it")
        self.assertEqual((self.heard(), self.flags()), ([], {}))


class DuringAScheduledLinkTests(AlertCase):
    async def test_a_sound_is_skipped_while_a_scheduled_link_has_the_hub_on_an_outside_node(self):
        store = self.engine.schedule = self.engine.scheduled_actions.store = ScheduleStore(self.engine.settings.data_dir / "schedule.db")
        self.addCleanup(store.close)
        saved = store.add(Job(node=EVENT_2, action="play", at="20:00", days=[1], owner="ada", sound=SOUND, scope="links"))
        with mock.patch.object(monitor, "POLITE_POLL", 0.01), mock.patch.object(monitor, "POLITE_CLEAR", 0.03):
            await self.linked_for_a_while(EVENT_2, OUTSIDE)
            self.assertEqual(await self.engine.run_scheduled(saved), f"skipped: {OUTSIDE} would hear it: Event 2 is linked to it")
            self.assertEqual(self.heard(), [])
            await self.tick("21:00")
            self.links.plays.clear()  # the link's own alert
            self.assertEqual(await self.engine.run_scheduled(saved), PLAYED)
        self.assertEqual(len(self.heard()), 1)

    async def test_a_scheduled_links_alert_is_skipped_for_a_link_still_connecting_too(self):
        self.dial(EVENT_2, OUTSIDE, made=at("19:00"), connecting=1e6)
        self.schedule(EVENT_2, HUB)
        await self.tick("19:43")
        self.assertEqual(self.heard(), [])
        self.assertIn(f"{OUTSIDE} would hear it", self.alerts()[0][2])


class AnnounceTests(PlayCase):
    """Play and Speak ask first, naming the outside nodes, and a yes is good for just those."""

    async def announce(self, node, user="ada", how="play", **body):
        what = {"name": SOUND} if how == "play" else {"text": "Net tonight", "voice": self.engine.sounds.voices()[0]}
        return await self.call("POST", f"/api/sounds/{how}", user, {"node": node, "scope": "links", "mode": "priority", **what, **body})

    async def test_they_ask_before_an_outside_node_hears_it_and_play_once_told_yes(self):
        why = f"{EVENT_GUEST} would hear it: Event 1 is linked to it"
        for how, action in (("play", "play sound"), ("speak", "speak")):
            with self.subTest(how):
                self.links.plays.clear()
                logged = len(self.entries())
                status, data = await self.announce(EVENT_1, how=how)
                self.assertEqual((status, data), (409, {"error": why, "confirm": f"{why}. Play it anyway?", "nodes": [EVENT_GUEST]}))
                self.assertEqual((self.heard(), len(self.entries())), ([], logged))  # a question is no refusal
                status, data = await self.announce(EVENT_1, how=how, confirmed=data["nodes"])
                self.assertEqual((status, data["ok"], data["waiting"]), (200, True, False))
                self.assertEqual(self.heard(), [(EVENT_1, True)])
                self.assertEqual(self.entries()[logged:], [("ada", action, EVENT_1, "node and links", "done")])

    async def test_the_question_comes_before_speech_is_made(self):
        with mock.patch.object(self.engine.sounds, "speak", side_effect=AssertionError("made too soon")):
            self.assertEqual((await self.announce(EVENT_1, how="speak"))[0], 409)

    async def test_a_yes_is_good_for_the_nodes_shown_and_no_other(self):
        _, asked = await self.announce(EVENT_1)
        self.dial(EVENT_1, STATEWIDE)
        status, data = await self.announce(EVENT_1, confirmed=asked["nodes"])
        self.assertEqual((status, data["nodes"], self.heard()), (409, [EVENT_GUEST, STATEWIDE], []))
        self.assertEqual(data["confirm"], f"{EVENT_GUEST} would hear it: Event 1 is linked to it. "
                                          f"{STATEWIDE} would hear it: Event 1 is linked to it. Play it anyway?")
        self.hang_up(EVENT_1, EVENT_GUEST)  # one of those shown has left since
        self.assertEqual((await self.announce(EVENT_1, confirmed=data["nodes"]))[0], 200)
        for nonsense in (True, "yes", {STATEWIDE: True}, [None]):
            self.assertEqual((await self.announce(EVENT_1, confirmed=nonsense))[0], 409)
        self.assertEqual(self.heard(), [(EVENT_1, True)])

    async def test_they_ask_too_when_the_links_cannot_be_read(self):
        self.silent = {CANYON}
        status, data = await self.announce(HUB)
        self.assertEqual((status, data["nodes"]), (409, [CANYON]))
        self.assertEqual(data["confirm"], "Who would hear it isn't known: Canyon Point isn't answering, "
                                          "so its links can't be read. Play it anyway?")
        self.dial(CANYON, STATEWIDE)
        self.assertEqual((await self.announce(HUB, confirmed=[CANYON]))[0], 200)
        self.silent = set()  # now it can be read, and the yes wasn't about what it is linked to
        status, data = await self.announce(HUB, confirmed=[CANYON])
        self.assertEqual((status, data["nodes"]), (409, [STATEWIDE]))

    async def test_nothing_is_asked_when_only_our_own_users_hear_it(self):
        self.assertEqual((await self.announce(HUB))[0], 200)
        self.dial(CANYON, STATEWIDE)
        self.assertEqual((await self.announce(CANYON, scope="local"))[0], 200)
        self.assertEqual((await self.announce(CANYON))[0], 409)
        self.assertEqual(self.heard(), [(HUB, True), (CANYON, False)])

    async def test_nothing_is_asked_about_a_link_still_connecting(self):
        self.still_dialing(EVENT_2, OUTSIDE)
        for how in ("play", "speak"):
            self.assertEqual((await self.announce(EVENT_2, how=how))[0], 200)
        self.assertEqual(self.heard(), [(EVENT_2, True)] * 2)

    async def test_a_polite_one_asks_before_it_waits_and_looks_again_before_it_plays(self):
        for dialed, plays in ((None, True), (STATEWIDE, False)):
            with self.subTest(dialed):
                self.links.plays.clear()
                self.engine.hub.snapshots[EVENT_1] = {"rx_keyed": True}
                status, asked = await self.announce(EVENT_1, mode="polite")
                self.assertEqual((status, self.engine._polite), (409, {}))
                status, data = await self.announce(EVENT_1, mode="polite", confirmed=asked["nodes"])
                self.assertEqual((status, data["waiting"], self.heard()), (200, True, []))
                if dialed:
                    self.dial(EVENT_1, dialed)
                self.engine.hub.snapshots[EVENT_1] = {"rx_keyed": False}
                await self.until(lambda: not self.engine._polite)
                self.assertEqual(self.heard(), [(EVENT_1, True)] if plays else [])
        row = self.log.recent()[0]
        self.assertEqual((row["user"], row["action"], row["node"], row["target"], row["result"], row["detail"]), (
            "ada", "sound not played", EVENT_1, SOUND, "refused", f"{STATEWIDE} would hear it: Event 1 is linked to it"))


class StockTests(drawer.CommandCase):
    """No roles: nothing is asked or skipped, and no links are read for it, whatever the nodes are linked to."""

    nodes = staticmethod(drawer.stock)

    async def get_application(self):
        app = await super().get_application()
        app.router.add_post("/api/sounds/play", sounds_play)
        app.router.add_post("/api/sounds/speak", sounds_speak)
        return app

    async def test_every_sound_plays_as_before(self):
        with mock.patch.object(self.engine.verbs, "read", side_effect=AssertionError("read the links")):
            body = {"node": "1998", "scope": "links", "mode": "priority"}
            self.assertEqual(await self.call("POST", "/api/sounds/play", "op", {**body, "name": SOUND}),
                             (200, {"ok": True, "waiting": False}))
            status, data = await self.call("POST", "/api/sounds/speak", "op", {
                **body, "text": "Net tonight", "voice": self.engine.sounds.voices()[0]})
            self.assertEqual((status, set(data)), (200, {"ok", "seconds", "waiting"}))
            saved = self.store.add(Job(node="1998", action="play", at="20:00", days=[1], owner="op", sound=SOUND, scope="links"))
            await self.engine.run_due(DUE)
            self.assertEqual(self.store.get(saved.id).last_result, PLAYED)
        self.assertEqual(len([command for _, command in self.sent if command.startswith("rpt playback 1998 ")]), 3)


class LimitedTests(PlayCase):
    """Someone who isn't logged in learns nothing of it, also under ``public = limited``."""

    async def test_they_are_refused_before_any_link_is_read(self):
        for public in ("limited", "read", "none"):
            self.engine.settings.public = public
            for how, what in (("play", {"name": SOUND}), ("speak", {"text": "Net tonight"})):
                for cookie in ({}, {"Cookie": f"asl-rm={self.tokens['vic']}"}):
                    response = await self.client.post(f"/api/sounds/{how}", headers=cookie,
                                                      json={"node": EVENT_1, "scope": "links", "confirmed": [EVENT_GUEST], **what})
                    self.assertEqual((response.status, set(await response.json())), (401, {"error"}))
        self.assertEqual((self.reads, self.heard()), (0, []))

    async def test_a_skip_tells_them_nothing(self):
        self.engine.settings.public = "limited"
        told = []
        with mock.patch.object(self.engine.hub, "cut_again", side_effect=lambda _message: told.append("flags")):
            self.assertIn("skipped", await self.play_on_schedule(EVENT_1))
        self.assertEqual((told, self.flags()), ([], {}))


if __name__ == "__main__":
    unittest.main()
