"""The Web SDR's bookmarks (#402): what an admin may keep in the list, who may, and that a settings backup carries it.

Then what the page makes of them, in plain node as in tests/test_web_sdr_page.py: which of them show, in which mode they play,
and where they go in the dock's row. Who is sent them is tests/test_public_limited.py's.
"""

import json
import random
import shutil
import tempfile
import unittest
from pathlib import Path

import test_web_sdr_page  # not its classes by name: they would run again here
from aiohttp import FormData
from test_web_sdr import Site
from test_web_sdr_page import GREETING, call, node

from asl_rm.actions import ActionLog

ADDRESS = "[web_sdr]\nurl = https://sdr.example\n"
BAD_ADDRESS = "[web_sdr]\nurl = sdr.example\n"
LIST = "/api/bookmarks"
CALLING = {"name": "Simplex calling", "frequency": 146_520_000, "mode": "nfm"}
BEACON = {"name": "Beacon", "frequency": 144_300_000, "mode": "usb"}


class Bookmarks(Site):
    """A dashboard with an action log, whose list is asked for and changed as an admin unless told otherwise."""

    async def __aenter__(self) -> "Bookmarks":
        await super().__aenter__()
        self.logs = tempfile.TemporaryDirectory()
        self.engine.actions = ActionLog(Path(self.logs.name) / "actions.db")
        return self

    async def __aexit__(self, *exc) -> None:
        await super().__aexit__(*exc)
        self.engine.actions.close()
        self.logs.cleanup()

    def log_in(self, role: str) -> str:
        self.auth.create_user(role, "long-password", role)
        return self.auth.create_session(self.auth.get_user(role))

    async def ask(self, method: str = "GET", at: int | str = "", body=None, token: str | None = None):
        """The answer's status and what it holds."""
        token = self.token if token is None else token
        reply = await self.client.request(method, f"{LIST}/{at}" if at != "" else LIST, json=body, headers={"Cookie": f"asl-rm={token}"})
        return reply.status, await reply.json(content_type=None)

    async def listed(self) -> list[dict]:
        return (await self.ask())[1]["bookmarks"]

    async def backup(self) -> bytes:
        reply = await self.client.post("/api/admin/settings-backup", json={"password": "long-password"}, headers={"Cookie": f"asl-rm={self.token}"})
        return await reply.read()

    async def restore(self, blob: bytes) -> None:
        form = FormData()
        form.add_field("password", "long-password")
        form.add_field("parts", "accounts")
        form.add_field("file", blob, filename="backup.tar.gz")
        reply = await self.client.post("/api/admin/settings-restore", data=form, headers={"Cookie": f"asl-rm={self.token}"})
        if reply.status != 200:
            raise AssertionError(await reply.text())
        self.token = self.auth.create_session(self.auth.get_user("boss"))

    def logged(self) -> list[tuple]:
        return [(row["user"], row["action"], row["target"], row["detail"], row["result"]) for row in self.engine.actions.recent(50)]


class ListTests(unittest.IsolatedAsyncioTestCase):
    async def test_each_change_saves_at_once_and_answers_with_the_list(self):
        async with Bookmarks(ADDRESS) as site:
            self.assertEqual(await site.ask(), (200, {"bookmarks": []}))
            self.assertEqual(await site.ask("POST", body=CALLING), (200, {"bookmarks": [CALLING]}))
            self.assertEqual(await site.ask("POST", body=BEACON), (200, {"bookmarks": [BEACON, CALLING]}), "lowest first")
            moved = {"name": "Calling", "frequency": 146_550_000, "mode": "am"}
            self.assertEqual(await site.ask("PUT", 146_520_000, moved), (200, {"bookmarks": [BEACON, moved]}))
            self.assertEqual(await site.ask("DELETE", 144_300_000), (200, {"bookmarks": [moved]}))
            self.assertEqual(await site.listed(), [moved])

    async def test_it_works_with_a_bad_address_and_not_without_a_web_sdr(self):
        async with Bookmarks(BAD_ADDRESS) as site:
            self.assertEqual((await site.ask("POST", body=CALLING))[0], 200)
            self.assertEqual(await site.listed(), [CALLING])
        async with Bookmarks() as site:
            for method, at in (("GET", ""), ("POST", ""), ("PUT", 146_520_000), ("DELETE", 146_520_000)):
                self.assertEqual((await site.ask(method, at, CALLING if method in ("POST", "PUT") else None))[0], 404, method)

    async def test_only_for_admins(self):
        async with Bookmarks(ADDRESS) as site:
            await site.ask("POST", body=CALLING)
            for role in ("", "viewer", "operator"):
                token = site.log_in(role) if role else "nobody"
                for method, at, body in (("GET", "", None), ("POST", "", BEACON), ("PUT", 146_520_000, BEACON), ("DELETE", 146_520_000, None)):
                    with self.subTest(role=role, method=method):
                        self.assertEqual(await site.ask(method, at, body, token), (401, {"error": "admin required"}))
            self.assertEqual(await site.listed(), [CALLING])

    async def test_what_is_wrong_is_refused_and_changes_nothing(self):
        async with Bookmarks(ADDRESS) as site:
            await site.ask("POST", body=CALLING)
            await site.ask("POST", body=BEACON)
            for what, wrong, reason in (
                ("no name", {"name": ""}, "name"), ("only spaces", {"name": " \n\u200b"}, "name"), ("41 characters", {"name": "x" * 41}, "40"),
                ("no text", {"name": {"a": 1}}, "name"), ("none at all", {"name": None}, "name"),
                ("a frequency in text", {"frequency": "146.55"}, "MHz"), ("with a fraction", {"frequency": 146_550_000.5}, "MHz"),
                ("none", {"frequency": None}, "MHz"), ("yes", {"frequency": True}, "MHz"), ("zero", {"frequency": 0}, "MHz"),
                ("below zero", {"frequency": -146_550_000}, "MHz"), ("past what a Web SDR can show", {"frequency": 10**12}, "MHz"),
                ("a mode there isn't", {"mode": "nonsense"}, "mode"), ("its name for people", {"mode": "FM"}, "mode"), ("no mode", {"mode": None}, "mode"),
                ("a mode that only the Web SDR's own have", {"mode": "tetra"}, "mode"), ("a list", {"mode": ["nfm"]}, "mode"),
            ):
                for method, at, good in (("POST", "", {"name": "New", "frequency": 146_550_000, "mode": "nfm"}), ("PUT", 146_520_000, CALLING)):
                    with self.subTest(what, method=method):
                        status, reply = await site.ask(method, at, {**good, **wrong})
                        self.assertEqual(status, 400)
                        self.assertIn(reason, reply["error"])
            for method, at in (("POST", ""), ("PUT", 146_520_000)):
                status, reply = await site.ask(method, at, {**CALLING, "frequency": BEACON["frequency"]})
                self.assertEqual((status, reply["error"]), (400, "Beacon is on 144.300 MHz already"))
            self.assertEqual(await site.listed(), [BEACON, CALLING])

    async def test_a_name_is_one_line_of_what_shows(self):
        async with Bookmarks(ADDRESS) as site:
            for frequency, typed, kept in ((1, " Two\n lines\t here ", "Two lines here"), (2, "x" * 40, "x" * 40), (3, "<b>Näme</b>", "<b>Näme</b>"),
                                           (4, "turned\u202earound", "turned around")):
                status, _ = await site.ask("POST", body={"name": typed, "frequency": frequency, "mode": "cw"})
                self.assertEqual(status, 200)
                self.assertEqual((await site.listed())[-1]["name"], kept)

    async def test_every_mode_the_form_offers_and_both_ends_of_the_frequencies(self):
        modes = ("nfm", "am", "usb", "lsb", "cw", "dmr", "ysf", "dstar", "nxdn", "p25", "m17")
        async with Bookmarks(ADDRESS) as site:
            for index, mode in enumerate(modes):
                self.assertEqual((await site.ask("POST", body={"name": mode, "frequency": 1 + index, "mode": mode}))[0], 200, mode)
            self.assertEqual((await site.ask("POST", body={**CALLING, "frequency": 10**12 - 1}))[0], 200)
            self.assertEqual([item["mode"] for item in await site.listed()], [*modes, "nfm"])

    async def test_at_most_200(self):
        async with Bookmarks(ADDRESS) as site:
            for index in range(200):
                status, _ = await site.ask("POST", body={"name": f"Channel {index}", "frequency": 146_000_000 + 5000 * index, "mode": "nfm"})
                self.assertEqual(status, 200)
            status, reply = await site.ask("POST", body={**CALLING, "frequency": 144_000_000})
            self.assertEqual((status, reply["error"]), (400, "the list is full: it holds 200 bookmarks"))
            self.assertEqual((await site.ask("PUT", 146_000_000, {**CALLING, "frequency": 144_000_000}))[0], 200, "a change still fits")
            self.assertEqual(len(await site.listed()), 200)

    async def test_what_another_admin_removed_or_moved_is_gone(self):
        async with Bookmarks(ADDRESS) as site:
            await site.ask("POST", body=CALLING)
            await site.ask("PUT", 146_520_000, {**CALLING, "frequency": 146_550_000})
            for method, body in (("PUT", {**CALLING, "name": "Mine"}), ("DELETE", None)):
                status, reply = await site.ask(method, 146_520_000, body)
                self.assertEqual((status, reply["error"]), (404, "there is no bookmark on 146.520 MHz any more"))
            self.assertEqual(await site.listed(), [{**CALLING, "frequency": 146_550_000}])

    async def test_each_change_is_in_the_action_log(self):
        async with Bookmarks(ADDRESS) as site:
            await site.ask("POST", body=CALLING)
            await site.ask("PUT", 146_520_000, {"name": "Calling", "frequency": 446_006_250, "mode": "dstar"})
            await site.ask("PUT", 446_006_250, {"name": "Calling", "frequency": 446_006_250, "mode": "dstar"})
            await site.ask("POST", body={**BEACON, "frequency": 446_006_250})
            await site.ask("DELETE", 446_006_250)
            self.assertEqual(site.logged()[::-1], [
                ("boss", "add Web SDR bookmark", "Simplex calling", "146.520 MHz FM", "done"),
                ("boss", "edit Web SDR bookmark", "Calling", "446.00625 MHz D-STAR · was Simplex calling, 146.520 MHz FM", "done"),
                ("boss", "add Web SDR bookmark", "", "Calling is on 446.00625 MHz already", "refused"),
                ("boss", "delete Web SDR bookmark", "Calling", "446.00625 MHz D-STAR", "done"),
            ], "and a save that changed nothing isn't")


class RestoredTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_backup_carries_them_and_one_without_any_restores(self):
        async with Bookmarks("[admin]\nenabled = yes\n" + ADDRESS) as site:
            without = await site.backup()
            await site.ask("POST", body=CALLING)
            held = await site.backup()
            await site.ask("DELETE", 146_520_000)
            await site.ask("POST", body=BEACON)
            await site.restore(held)
            self.assertEqual(await site.listed(), [CALLING])
            await site.restore(without)
            self.assertEqual(await site.listed(), [])
            self.assertEqual((await site.ask("POST", body=BEACON))[0], 200)

    async def test_a_restored_one_is_checked_like_one_typed_in(self):
        """A backup is a file that anyone may have changed. One bad entry costs no other."""
        good = {"name": "Good", "frequency": 145_000_000, "mode": "nfm"}
        other = {"name": "Another area's", "frequency": 145_100_000, "mode": "tetra"}  # from the Web SDR's own
        wrong = [None, "text", [], {}, {**good, "name": ""}, {**good, "name": "x" * 41}, {**good, "frequency": "146.52"}, {**good, "frequency": 1.5},
                 {**good, "frequency": 10**12}, {**good, "mode": "<b>"}, {**good, "mode": {"toString": 1}}, {**good, "mode": "x" * 33}]
        async with Bookmarks(ADDRESS) as site:
            for what, kept, wanted in (
                ("one bad entry each", json.dumps([*wrong, {**other, "more": 1}, good, {**good, "name": "Again"}]), [good, other]),
                ("not a list", '{"name": "Good"}', []), ("not JSON", "[", []), ("nothing but brackets", "[" * 100_000, []),
                ("too many", json.dumps([{**good, "frequency": 1 + index} for index in range(300)]), [{**good, "frequency": 1 + index} for index in range(200)]),
            ):
                with self.subTest(what):
                    site.auth.set_setting("web_sdr_bookmarks", kept)
                    self.assertEqual(await site.listed(), wanted)
                    self.assertEqual((await site.startup())["web_sdr"].get("bookmarks", []), wanted)

    async def test_one_in_a_mode_of_the_web_sdrs_own_keeps_it_through_an_edit(self):
        site_of_others = {"name": "Transit", "frequency": 145_100_000, "mode": "tetra"}
        async with Bookmarks(ADDRESS) as site:
            site.auth.set_setting("web_sdr_bookmarks", json.dumps([site_of_others, CALLING]))
            self.assertEqual((await site.ask("PUT", 145_100_000, {**site_of_others, "name": "Buses"}))[0], 200)
            self.assertEqual((await site.ask("PUT", 146_520_000, {**CALLING, "mode": "tetra"}))[0], 400, "no other can take it")
            self.assertEqual([item["mode"] for item in await site.listed()], ["tetra", "nfm"])
            self.assertEqual(site.logged()[-1][3], "145.100 MHz TETRA · was Transit, 145.100 MHz TETRA")


@unittest.skipUnless(shutil.which("node"), "the page's scripts run in node")
class PageTests(unittest.TestCase):
    PLACED = [{"frequency": 146_940_000, "names": ["Valley", "Cedar Mesa"]}, {"frequency": 446_006_000, "names": ["Ridge Hill"]}]

    def test_a_bookmark_on_a_repeaters_channel_isnt_shown(self):
        """The same channel is less than 1 kHz away: a frequency written with three decimals is that far off at most, and
        the closest channels are 5 kHz apart."""
        for frequency, names in ((146_940_000, ["Valley", "Cedar Mesa"]), (446_006_250, ["Ridge Hill"]), (146_940_999, ["Valley", "Cedar Mesa"]),
                                 (146_941_000, None), (146_939_000, None), (146_945_000, None), (446_012_500, None)):
            found = call("webSdrOnRepeater", frequency, self.PLACED)
            self.assertEqual(found and found["names"], names, frequency)

    def test_a_typed_frequency_in_mhz(self):
        for typed, wanted in (("146.520", 146_520_000), (" 146.52 MHz ", 146_520_000), ("446.00625", 446_006_250), ("7.038601", 7_038_601), ("146", 146_000_000),
                              ("0.1365", 136_500), ("10489.55", 10_489_550_000), (".5", 500_000), ("147.", 147_000_000), ("1.1", 1_100_000), ("8.2", 8_200_000),
                              ("", None), ("146,520", None), ("146.5200001", None), ("2 m 146.52", None), ("-146.52", None), ("1e3", None), ("12345678", None),
                              ("146520 kHz", None), (".", None)):
            self.assertEqual(call("webSdrHertz", typed), wanted, typed)

    def test_a_frequency_is_written_to_the_hz_where_it_has_to_be(self):
        for frequency, wanted in ((7_038_601, "7.038601"), (146_520_000, "146.520"), (446_006_250, "446.00625"), (1, "0.000001")):
            self.assertEqual(call("webSdrChannel", frequency), wanted)

    def test_a_mode_of_the_form_is_ours_and_another_is_the_web_sdrs_own(self):
        fm = {"key": "nfm", "name": "FM", "low": -4000, "high": 4000, "squelched": True}
        tetra = {"modulation": "tetra", "name": "TETRA", "squelch": False, "bandpass": {"low_cut": -12500, "high_cut": 12500}}
        ours = {"modulation": "nfm", "name": "odd", "squelch": False, "bandpass": {"low_cut": 0, "high_cut": 1}}
        self.assertEqual(call("webSdrModeOf", {"offers": [ours]}, "nfm"), fm)
        self.assertEqual(call("webSdrModeOf", {"offers": [ours, tetra]}, "tetra"), {"key": "tetra", "name": "TETRA", "low": -12500, "high": 12500, "squelched": False})
        # Before it has said, and whatever it says: a name and a filter all the same, and Stop ends it by going to FM.
        for link in (None, {}, {"offers": None}, {"offers": []}, {"offers": [None, 7, "tetra", {"modulation": "tetra"}]},
                     *({"offers": [{**tetra, "name": {"toString": 1}, "bandpass": wrong}]} for wrong in
                       (None, 7, {}, {"low_cut": "-5", "high_cut": 5}, {"low_cut": 5, "high_cut": -5}, {"low_cut": -1e300, "high_cut": 1e300}))):
            self.assertEqual(call("webSdrModeOf", link, "tetra"), {"key": "tetra", "name": "TETRA", "low": -4000, "high": 4000, "squelched": False})

    def test_no_list_of_modes_hangs_the_page_or_throws_in_it(self):
        for value in test_web_sdr_page.NonsenseTests.VALUES:
            entry = f'{{"modulation": {value}, "name": {value}, "requirements": {value}, "bandpass": {value}}}'
            messages = [f'{{"type": "{kind}", "value": {sent}}}' for kind in ("features", "modes") for sent in (value, f'{{"core": true, "x": {value}}}', f"[{value}, {entry}]")]
            with self.subTest(value[:60]):
                log = node(links=[[["open"], ["text", GREETING], *(["text", message] for message in messages * 2), ["lost"]]])["links"][0]["log"]
                self.assertEqual(log[-1], ["closed"], "it got to the end")


@unittest.skipUnless(shutil.which("node"), "the page's scripts run in node")
class RowTests(unittest.TestCase):
    """Where the bookmarks go along the dock: a name where there is room for it, else a tick."""

    def test_a_name_that_has_room_is_at_its_frequency_and_inside_the_window(self):
        places = call("webSdrRow", [{"at": 2, "width": 80}, {"at": 300, "width": 80}, {"at": 699, "width": 120}], 700, 4)
        self.assertEqual([(round(place["left"]), place["width"], place["named"]) for place in places], [(0, 80, True), (260, 80, True), (580, 120, True)])

    def test_names_move_aside_before_they_become_ticks(self):
        two = call("webSdrRow", [{"at": 300, "width": 80}, {"at": 330, "width": 80}], 700, 4)
        self.assertEqual([place["named"] for place in two], [True, True])
        three = call("webSdrRow", [{"at": 300, "width": 80}, {"at": 330, "width": 80}, {"at": 360, "width": 80}], 700, 4)
        self.assertEqual([place["named"] for place in three], [True, False, True], "the middle one has no room")

    def test_crowded_none_touches_another_and_each_can_be_pointed_at(self):
        chance = random.Random(402)
        rows = []
        for size in (641, 700, 1024, 1440, 2560):
            for count in (1, 7, 60, 200):
                rows.append((size, [{"at": chance.uniform(0, size), "width": chance.uniform(20, 300)} for _ in range(count)]))  # anywhere
                rows.append((size, [{"at": size / 2 + index / 1000, "width": 60} for index in range(count)]))  # on one pixel
                rows.append((size, [{"at": size - index / 1000, "width": 60} for index in range(count)]))  # at the edge
        for (size, names), places in zip(rows, node(calls=[["webSdrRow", names, size, 4] for size, names in rows])["calls"], strict=True):
            with self.subTest(size=size, count=len(names), first=names[0]["at"]):
                self.assertEqual(len(places), len(names))
                in_order = sorted(zip(places, names), key=lambda pair: pair[0]["left"])
                end, ticks_before = 0, True
                for place, name in in_order:
                    gap = 4 if place["named"] or not ticks_before else 0
                    self.assertGreaterEqual(place["left"], end + (gap if end else 0) - 1e-6)
                    self.assertGreaterEqual(place["width"], 3, "wide enough to point at")
                    if place["named"]:
                        self.assertEqual(place["width"], name["width"], "never cut off")
                    end, ticks_before = place["left"] + place["width"], not place["named"]
                self.assertLessEqual(end, size + 1e-6)
                self.assertEqual([name["at"] for _, name in in_order], sorted(name["at"] for name in names), "in the order of their frequencies")


if __name__ == "__main__":
    unittest.main()
