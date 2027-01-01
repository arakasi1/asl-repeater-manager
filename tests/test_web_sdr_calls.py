"""What the page says of a digital call on a Web SDR (#406), in plain node without a page.

DMR's messages are those of the capture in tests/web_sdr/, and M17's are as the same Web SDR sent them. No YSF, D-STAR, NXDN
or P25 was ever captured: their fields are as digiham, the decoder in OpenWebRX+, names them, and as OpenWebRX+'s own page
reads them. Whoever captures one should put it here.
"""

import json
import shutil
import unittest

import test_web_sdr_page  # not its tests by name, or they would run here too
from test_web_sdr_letting_go import LINE
from test_web_sdr_listening import ON_70CM, ON_UHF, OPENING, RIDGE, SETTLES, SOUND
from test_web_sdr_page import of, visit
from web_sdr_viewer import capture

NEEDS_NODE = unittest.skipUnless(shutil.which("node"), "the page's scripts run in node")
CALLS = 147_180_000
PAT = {"protocol": "DMR", "slot": "0", "source": "1999001", "sync": "voice", "target": "64999", "type": "group"}


def says(**value) -> list:
    """The Web SDR says this of a call."""
    return ["text", {"type": "metadata", "value": value}]


def dmr(**value) -> list:
    return says(**{**PAT, **value})


def listening(*steps: list, mode: str = "dmr") -> list[list]:
    """What a page does that has been listening for a moment in a digital mode."""
    return visit(*OPENING, ["click", CALLS, {"is": mode}], SETTLES, *steps)


def shown(*steps: list, mode: str = "dmr") -> list[list[str]]:
    """What shows of the calls, each time it changes."""
    return [entry[2] for entry in of(listening(*steps, mode=mode), "calls")]


def told(tuned: str, **value) -> str:
    """What one message makes show."""
    return (shown(says(**value), mode=tuned) or [[""]])[-1][0]


def spoken(*steps: list) -> list[tuple[float, str]]:
    """What a screen reader is told and when, in seconds from when it listens."""
    return [(round(entry[0] - 0.3, 1), entry[2]) for entry in of(listening(*steps), "speaks") if entry[2]]


def going(seconds: float) -> list[list]:
    """Sound all along, as while somebody talks."""
    return [step for _ in range(round(seconds * 2)) for step in (SOUND, LINE, ["wait", 500])]


@NEEDS_NODE
class DmrTests(unittest.TestCase):
    def test_a_whole_call_of_a_real_one(self) -> None:
        steps, at = [], 0
        for message in capture("audio-dmr")["messages"]:
            if message.get("received", {}).get("type") == "metadata":
                steps += [["wait", round((message["at"] - at) * 1000)], ["text", message["received"]]]
                at = message["at"]
        self.assertEqual(shown(*steps), [["Slot 1 · ID 1999001 · TG 64999"], ["Slot 1 · N0APP Pat · TG 64999"], []])

    def test_two_at_once_each_in_its_slot(self) -> None:
        other = {"slot": "1", "source": "1999002", "target": "64998"}
        found = shown(dmr(talkeralias="N0APP Pat"), dmr(**other), says(protocol="DMR", slot="0", sync="data"), says(protocol="DMR", slot="1"))
        self.assertEqual(found, [["Slot 1 · N0APP Pat · TG 64999"], ["Slot 1 · N0APP Pat · TG 64999", "Slot 2 · ID 1999002 · TG 64998"],
                                 ["Slot 2 · ID 1999002 · TG 64998"], []])
        found = shown(dmr(**other), dmr())
        self.assertEqual(found[-1], ["Slot 1 · ID 1999001 · TG 64999", "Slot 2 · ID 1999002 · TG 64998"], "in the slots' order")

    def test_a_talkers_text_that_comes_in_pieces(self) -> None:
        """Each piece is all there is of it so far, and it is sent over and over."""
        found = shown(*[dmr(talkeralias=text) for text in ("N0A", "N0APP Pa", "N0APP Pat", "N0A", "")], dmr())
        self.assertEqual(found, [[f"Slot 1 · {who} · TG 64999"] for who in ("N0A", "N0APP Pa", "N0APP Pat")])
        self.assertEqual(shown(dmr(talkeralias="N0APP Pat", target=None), dmr())[-1], ["Slot 1 · N0APP Pat · TG 64999"], "tuned in the middle of a call")
        self.assertEqual(shown(dmr(talkeralias="N0APP Pat"), dmr(source="1999002"))[-1], ["Slot 1 · ID 1999002 · TG 64999"], "that was somebody else's")

    def test_who_it_is_by_what_is_known(self) -> None:
        looked_up = {"id": 1999001, "callsign": "N0APP", "fname": "Pat", "surname": "Made-Up", "city": "Nowhere", "state": "None", "country": "Atlantis"}
        for value, who in (({"additional": looked_up}, "N0APP Pat"), ({"additional": looked_up, "talkeralias": "Pat on the hill"}, "N0APP Pat"), ({"talkeralias": "N0APP"}, "N0APP"),
                           ({"talkeralias": "Pat on the hill"}, "Pat on the hill"), ({"additional": {"callsign": "N0APP"}}, "N0APP"), ({"additional": None}, "ID 1999001")):
            with self.subTest(value):
                self.assertEqual(shown(dmr(**value))[-1], [f"Slot 1 · {who} · TG 64999"])

    def test_what_is_missing_is_left_out(self) -> None:
        self.assertEqual(shown(dmr(type="direct", target="1999002")), [["Slot 1 · ID 1999001 · to 1999002"]])
        self.assertEqual(shown(dmr(target=None)), [["Slot 1 · ID 1999001"]])
        self.assertEqual(shown(dmr(source=None)), [["Slot 1 · TG 64999"]])
        self.assertEqual(shown(says(protocol="DMR", slot="0", sync="voice")), [])


@NEEDS_NODE
class OtherModesTests(unittest.TestCase):
    def test_m17(self) -> None:
        call = {"protocol": "M17", "sync": "voice", "source": "N0APP", "destination": "BROADCAST"}
        self.assertEqual(shown(says(**call), says(protocol="M17"), says(**{**call, "destination": "N0XYZ"}), mode="m17"), [["N0APP"], [], ["N0APP · to N0XYZ"]])

    def test_those_that_were_never_captured(self) -> None:
        for mode, value, wanted in (
            ("ysf", {"protocol": "YSF", "mode": "DN", "source": "N0APP", "target": "ALL", "up": "N0YSF", "down": "N0YSG", "lat": 10.5, "lon": -40.5}, "N0APP · via N0YSF"),
            ("ysf", {"protocol": "YSF", "mode": "VW", "source": "N0APP", "target": "N0XYZ", "down": "N0YSG"}, "N0APP · to N0XYZ · via N0YSG"),
            ("ysf", {"protocol": "YSF", "mode": "DN", "source": "N0APP", "target": "*****0A2B0"}, "N0APP"),
            ("dstar", {"protocol": "DSTAR", "sync": "voice", "ourcall": "N0APP/ID51", "yourcall": "CQCQCQ", "departure": "N0RPT  B", "destination": "N0RPT  G",
                       "message": "Hello from the hill", "dprs": "$$CRC1234,N0APP>API51,DSTAR*:!1030.00N/04030.00W[", "lat": 10.5, "lon": -40.5}, "N0APP · via N0RPT B"),
            ("dstar", {"protocol": "DSTAR", "sync": "voice", "ourcall": "N0APP", "yourcall": "N0XYZ", "departure": "DIRECT"}, "N0APP · to N0XYZ"),
            ("nxdn", {"protocol": "NXDN", "sync": "voice", "type": "conference", "source": "901", "destination": "64999", "additional": {"callsign": "N0APP", "fname": "Pat"}},
             "N0APP Pat · TG 64999"),
            ("nxdn", {"protocol": "NXDN", "sync": "voice", "type": "individual", "source": "901", "destination": "902"}, "ID 901 · to 902"),
            ("p25", {"protocol": "P25", "sync": "voice", "type": "group", "source": "1999001", "destination": "64999", "encryption": "encrypted", "algid": 132}, "ID 1999001 · TG 64999"),
        ):
            with self.subTest(value):
                self.assertEqual(told(mode, **value), wanted)
                self.assertEqual(shown(says(**value), says(protocol=value["protocol"]), mode=mode), [[wanted], []], "and the end of it")

    def test_only_calls_of_the_mode_that_is_tuned(self) -> None:
        self.assertEqual(shown(says(protocol="YSF", mode="DN", source="N0APP")), [])
        self.assertEqual(shown(dmr(), mode="nfm"), [])
        self.assertEqual(shown(dmr(), says(protocol="M17")), [["Slot 1 · ID 1999001 · TG 64999"]])


@NEEDS_NODE
class StrangersTextTests(unittest.TestCase):
    def alias(self, text: str) -> str:
        return shown(dmr(talkeralias=text, target=None))[-1][0].removeprefix("Slot 1 · ")

    def test_a_location_in_it_is_left_out(self) -> None:
        for place in ("10.5123,-40.5123", "10.5123 -40.5123", "+10.5 -40", "10 -40", "10.5N 40.5W", "N10.5 W40.5", "10N 40W", "N10 W040", "10 N 40 W", "N 10 W 40", "10,5123 40,5123",
                      "1030.00N/04030.00W", "1030N/04030W", "10°30'15\"N 40°30'W", "10° 30' N 40° 30' W", "10º30′N", "10 30.25 N", "GK90sm", "GK90", "gk90sm12", "(GK90sm)", "QTH:GK90sm",
                      "GPS 10.5,-40.5", "lat 10.5 lon -40.5", "lat=10.5 lon=-40.5", "geo:10.5,-40.5", "https://map.example/?q=10.5,-40.5", "10.5", "-40", "10.", "10\u200b.5\u200b123"):
            with self.subTest(place):
                self.assertEqual(self.alias(f"N0APP Pat {place}"), "N0APP Pat")
                self.assertEqual(self.alias(f"N0APP {place} Pat"), "N0APP Pat")
        self.assertEqual(self.alias("10.5,-40.5"), "ID 1999001")
        self.assertEqual(self.alias("GK90sm"), "ID 1999001")

    def test_nor_does_a_piece_of_one_show_or_stay(self) -> None:
        for place in ("GK90sm", "10.5,-40.5", "10.5N 40.5W", "-40.5"):
            whole = f"N0APP Pat {place}"
            lines = shown(*(dmr(talkeralias=whole[:end], target=None) for end in range(len("N0APP Pat"), len(whole) + 1)))
            self.assertEqual(lines[-1], ["Slot 1 · N0APP Pat"])
            for [line] in lines:
                self.assertRegex(line, r"^Slot 1 · N0APP Pat( G| GK| GK9| 1| 10| -)?$")

    def test_what_is_no_location_stays(self) -> None:
        for text in ("N0APP Pat", "N0APP/7 Pat", "N0APP/P", "N0APP/PAT", "N0APP Pat E", "HA10RD Pat", "N0APP Pat 2", "N0APP Long John", "N0APP TG 64999", "W1E Pat", "N0APP O'Neil", "N0APP Pat-7"):
            with self.subTest(text):
                self.assertEqual(self.alias(text), text)

    def test_in_any_field(self) -> None:
        self.assertEqual(shown(dmr(source="10.5,-40.5", target="10.5", lat=10.5, lon=-40.5)), [])
        self.assertEqual(told("ysf", protocol="YSF", mode="DN", source="N0APP", up="10.5N", down="GK90sm", radio="10.5"), "N0APP")
        self.assertEqual(shown(dmr(additional={"callsign": "N0APP", "fname": "10.5 -40.5", "city": "Nowhere"}))[-1], ["Slot 1 · N0APP · TG 64999"])

    def test_it_is_one_short_line(self) -> None:
        self.assertEqual(self.alias("N0APP\r\n\tPat\u202e\u0000  X\u2028"), "N0APP Pat X")
        self.assertEqual(self.alias("<b>Pat</b> &amp;"), "<b>Pat</b> &amp;", "what shows it takes it as text")
        self.assertLess(len(self.alias("N0APP " + "long " * 1000)), 60)
        self.assertLess(len(self.alias("\U0001f600" * 1000)), 90)


    def test_nothing_in_any_field_hangs_or_throws(self) -> None:
        fields = ("protocol", "slot", "sync", "source", "target", "type", "talkeralias", "additional")
        for odd in test_web_sdr_page.NonsenseTests.VALUES:
            messages = [json.dumps({"type": "metadata", "value": {**PAT, "talkeralias": "N0APP Pat", name: "?"}}).replace('"?"', odd) for name in fields]
            messages.append(f'{{"type": "metadata", "value": {{"protocol": "DMR", "slot": 1, "additional": {{"callsign": {odd}, "fname": {odd}}}}}}}')
            with self.subTest(odd[:60]):
                found = shown(*(["text", message] for message in messages), dmr(slot="1", source="1999002"), says(protocol="DMR"))
                self.assertEqual([found[-2][-1], found[-1]], ["Slot 2 · ID 1999002 · TG 64999", []], "and it still listens")
                self.assertLess(max(len(line) for lines in found for line in lines), 200)


@NEEDS_NODE
class EndTests(unittest.TestCase):
    """What ends a call, apart from the Web SDR's word."""

    SHOWS = ["Slot 1 · ID 1999001 · TG 64999"]

    def test_whatever_is_tuned_or_stopped_clears_it_at_once(self) -> None:
        for what, step in (("Stop", ["hush"]), ("another frequency", ["click", RIDGE, {"is": "dmr"}]), ("another mode", ["mode", {"is": "nfm"}]), ("another digital one", ["mode", {"is": "ysf"}]),
                           ("another band", ON_70CM), ("another radio", ON_UHF), ("a lost connection", ["lost"]), ("no radio", ["text", {"type": "sdr_error", "value": "none"}]),
                           ("a hidden dock", ["stop"])):
            with self.subTest(what):
                log = listening(dmr(), ["wait", 100], step)
                self.assertEqual([entry[2] for entry in of(log, "calls")], [self.SHOWS, []])
                self.assertEqual(len({entry[0] for entry in log[log.index(of(log, "calls")[1]):]}), 1, "in the same moment")

    def test_what_is_still_on_its_way_then_is_dropped(self) -> None:
        for step in (["hush"], ["click", RIDGE, {"is": "dmr"}]):
            self.assertEqual(shown(dmr(), step, ["wait", 100], dmr(talkeralias="N0APP Pat")), [self.SHOWS, []])

    def test_without_a_word_it_ends_when_nothing_was_heard_for_5_seconds(self) -> None:
        log = listening(dmr(), *going(60))
        self.assertEqual(len(of(log, "calls")), 1, "as long as somebody is heard it goes on, and nothing more is said of it")
        log = listening(dmr(), *going(60), ["wait", 20_000])
        self.assertEqual([entry[2] for entry in of(log, "calls")], [self.SHOWS, []])
        self.assertAlmostEqual(of(log, "calls")[1][0], 0.3 + 59.5 + 5, delta=0.1)

    def test_a_late_word_of_a_call_that_has_ended_doesnt_stay(self) -> None:
        log = listening(dmr(), says(protocol="DMR", slot="0"), dmr(talkeralias="N0APP Pat"), ["wait", 30_000])
        self.assertEqual(of(log, "calls")[-1][2], [])

    def test_muted_it_goes_on(self) -> None:
        self.assertEqual(shown(dmr(), ["volume", 0], ["wait", 100], dmr(talkeralias="N0APP Pat"))[-1], ["Slot 1 · N0APP Pat · TG 64999"])


@NEEDS_NODE
class SpokenTests(unittest.TestCase):
    """What a screen reader is told: who talks, once it is known, and no more often than every 10 seconds."""

    def test_once_the_name_has_come(self) -> None:
        found = spoken(dmr(), ["wait", 1000], dmr(talkeralias="N0A"), ["wait", 200], dmr(talkeralias="N0APP Pat"), *going(20))
        self.assertEqual(found, [(2.0, "N0APP Pat, talkgroup 64999, slot 1")])

    def test_one_too_short_to_be_told_of_holds_up_nobody(self) -> None:
        found = spoken(dmr(source="1999002"), ["wait", 200], says(protocol="DMR", slot="0"), *going(3), dmr(), *going(3))
        self.assertEqual(found, [(5.2, "ID 1999001, talkgroup 64999, slot 1")])

    def test_in_a_net_each_new_one_but_not_every_few_seconds(self) -> None:
        def over(source: str) -> list:
            return [dmr(source=source), *going(3), says(protocol="DMR", slot="0"), ["wait", 500]]
        found = spoken(*(step for turn in range(20) for step in over(f"19990{turn:02}")))
        self.assertTrue(5 <= len(found) <= 7, found)
        self.assertTrue(all(later - first >= 10 for (first, _), (later, _) in zip(found, found[1:])), found)
        self.assertEqual(len(spoken(*(step for _ in range(10) for step in over("1999001")))), 1, "the same one again is no news")

    def test_two_at_once_in_one_go(self) -> None:
        self.assertEqual(spoken(dmr(), dmr(slot="1", source="1999002"), *going(20)), [(2.0, "ID 1999001, talkgroup 64999, slot 1. ID 1999002, talkgroup 64999, slot 2")])

    def test_it_is_gone_with_the_call(self) -> None:
        log = listening(dmr(), *going(3), says(protocol="DMR", slot="0"))
        self.assertEqual(of(log, "speaks")[-1][2], "")


if __name__ == "__main__":
    unittest.main()
