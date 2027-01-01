"""What the Admin page's Check finds out about the Web SDR, and when it stops (#403), in plain node, without a page.

tests/web_sdr_page/run.js runs it on a made-up socket and clock. The words are the spec's (#393, "The Admin page's Web SDR
tab"), and what a real Web SDR sends is from the captures in tests/web_sdr/.
"""

import shutil
import unittest

import test_web_sdr_page as page
from test_web_sdr_page import GREETING, call, came, config, node

WORKS = "It works from this browser."
FULL = "The Web SDR is full. It is set up right."
BANNED = "The Web SDR isn't accepting connections from your address right now. It is set up right."
OLD = "This Web SDR runs version 1.1.0. The dashboard needs 1.2.0 or later."
NO_RADIO = ("This is an OpenWebRX Web SDR, but it has no radio available right now. The address is right; its owner has to look at the"
            " radio.")
SILENT = ("This is an OpenWebRX Web SDR, but it sent nothing after greeting. The address is right; try again in a few minutes.")
OTHER = "Something answers here, but not as an OpenWebRX Web SDR."
WEB = ("A web server answers here, but it didn't accept the connection. It may not be OpenWebRX, the path may be wrong, or a proxy in"
       " front of it may not pass WebSockets.")
NOTHING = "Nothing answered. Check the address and port, that it is running, and its HTTPS certificate."
MIXED = "This page is HTTPS, so browsers won't connect to a plain HTTP Web SDR. It needs an HTTPS address."

CONNECTS = "ws://sdr.example:8073/ws/"
ASKS = "http://sdr.example:8073/"
FACTS = [["Name", "Made-up Web SDR"], ["Version", "1.2.135"], ["Band", "VHF 2 m, 145.7–148.1 MHz"], ["Places taken", "1 of 20"]]
GREETED = [["open"], ["text", GREETING]]
DIED = ["text", {"type": "sdr_error", "value": "No SDR Devices available"}]


def check(*steps: list, **given) -> list[list]:
    """What one press of Check does: [seconds, what, ...]."""
    return node(checks=[{"steps": [["check"], ["wait", 0], *steps], **given}])["checks"][0]["log"]


def found(log: list[list]) -> list[list]:
    """What the admin reads, each time: [seconds, the outcome, its words]."""
    return [[entry[0], *entry[2:4]] for entry in log if entry[1] == "finds"]


@unittest.skipUnless(shutil.which("node"), "the page's scripts run in node")
class OutcomeTests(unittest.TestCase):
    """Every row of the spec's table."""

    def test_it_works(self) -> None:
        """It hangs up as soon as it has read all it tells."""
        log = check(["open"], *came("opening"), ["wait", 60_000])
        self.assertEqual(log, [[0, "connects", CONNECTS], [0, "hangs up"], [0, "finds", "works", WORKS, FACTS]])

    def test_it_works_without_some_of_what_it_tells(self) -> None:
        """A picture is what counts. The rest it waits for, but not for long."""
        line = came("waterfall-2m")[0]
        band = config(sdr_id="vhf", profile_id="2m", center_freq=146_900_000, samp_rate=2_400_000, fft_size=4096, fft_compression="adpcm")
        log = check(*GREETED, band, line, ["wait", 10_000])
        self.assertEqual(log[1:], [[10, "hangs up"], [10, "finds", "works", WORKS, [["Version", "1.2.135"], ["Band", "145.7–148.1 MHz"]]]])
        self.assertEqual(found(check(*GREETED, band, line, ["wait", 3000], ["lost"])), [[3, "works", WORKS]])

    def test_full_or_banned_is_set_up_right(self) -> None:
        for name, outcome, words in (("refused-full", "full", FULL), ("refused-banned", "banned", BANNED)):
            with self.subTest(name):
                log = check(["open"], *came(name), ["lost"], ["wait", 60_000])
                self.assertEqual(log, [[0, "connects", CONNECTS], [0, "hangs up"], [0, "finds", outcome, words, []]])

    def test_an_old_one(self) -> None:
        log = check(["open"], ["text", "CLIENT DE SERVER server=openwebrx version=v1.1.0"], ["lost"])
        self.assertEqual(log[1:], [[0, "hangs up"], [0, "finds", "old", OLD, []]])
        log = check(["open"], ["text", "CLIENT DE SERVER server=openwebrx"])
        self.assertEqual(found(log), [[0, "old", "This Web SDR runs an unknown version. The dashboard needs 1.2.0 or later."]])

    def test_no_radio(self) -> None:
        opening = [step for step in came("opening") if isinstance(step[1], str) or step[1]["type"] != "config" or "center_freq" not in step[1]["value"]]
        log = check(["open"], *opening[:4], ["wait", 200], DIED, ["wait", 60_000])
        self.assertEqual(log[1:], [[0.2, "hangs up"], [0.2, "finds", "radioless", NO_RADIO, []]])

    def test_a_greeting_and_then_nothing_for_10_seconds(self) -> None:
        for what, steps in (("nothing at all", []), ("settings, but no picture", [step for step in came("opening")[1:] if step[0] == "text"])):
            with self.subTest(what):
                log = check(["wait", 4000], ["open"], ["wait", 3000], ["text", GREETING], *steps, ["wait", 9999])
                self.assertEqual(log[1:], [], "10 seconds from the greeting")
                log = check(["wait", 4000], ["open"], ["wait", 3000], ["text", GREETING], *steps, ["wait", 10_000])
                self.assertEqual([log[1], *found(log)], [[17, "hangs up"], [17, "silent", SILENT]])

    def test_closed_after_the_greeting_without_a_word(self) -> None:
        """An address that has just been banned gets this, and so does one refused for a reason there are no words for."""
        self.assertEqual(found(check(*GREETED, ["lost"])), [[0, "silent", SILENT]])
        self.assertEqual(found(check(*GREETED, ["text", {"type": "backoff", "reason": "Closed for the night"}])), [[0, "silent", SILENT]])

    def test_something_else_takes_the_connection(self) -> None:
        for what, steps, seconds in (("says nothing", [["wait", 3000], ["open"], ["wait", 10_000]], 13), ("says something else", [["open"], ["text", "hello"], ["wait", 10_000]], 10),
                                     ("hangs up", [["open"], ["lost"]], 0)):
            with self.subTest(what):
                log = check(*steps, ["wait", 60_000])
                self.assertEqual(found(log), [[seconds, "other", OTHER]])
                self.assertEqual([entry for entry in log if entry[1] == "asks"], [], "it is known already that something answers")

    def test_a_connection_refused_by_a_web_server_or_by_nothing(self) -> None:
        for answers, outcome, words in ((True, "web", WEB), (False, "nothing", NOTHING)):
            with self.subTest(outcome):
                log = check(["wait", 1000], ["lost"], ["wait", 2000], ["answers", answers], ["wait", 60_000])
                self.assertEqual(log, [[0, "connects", CONNECTS], [1, "hangs up"], [1, "asks", ASKS], [3, "stops asking"], [3, "finds", outcome, words, []]])

    def test_an_address_where_everything_disappears(self) -> None:
        """A firewall that drops it all: a browser alone would wait for minutes."""
        log = check(["wait", 60_000])
        self.assertEqual(log, [[0, "connects", CONNECTS], [10, "hangs up"], [10, "asks", ASKS], [20, "stops asking"], [20, "finds", "nothing", NOTHING, []]])
        self.assertEqual(found(check(["wait", 12_000], ["answers", True])), [[12, "web", WEB]])

    def test_http_on_an_https_page(self) -> None:
        """Known before anyone presses Check, and nothing is tried."""
        for url, page_url, mixed in (
            ("http://sdr.example/", "https://club.example/", True), ("https://sdr.example/", "https://club.example/", False),
            ("http://sdr.example/", "http://club.example/", False), ("https://sdr.example/", "http://club.example/", False),
            ("demo-web-sdr/", "https://club.example/", False),
        ):
            with self.subTest(url=url, page=page_url):
                [got] = node(checks=[{"url": url, "page": page_url, "steps": [["check"], ["wait", 0]]}])["checks"]
                self.assertEqual(got["mixed"], mixed)
                self.assertEqual(found(got["log"]), [[0, "mixed", MIXED]] if mixed else [])
                self.assertEqual(len([entry for entry in got["log"] if entry[1] == "connects"]), 0 if mixed else 1)

    def test_a_browser_that_wont_even_try(self) -> None:
        log = check(["barred"], ["wait", 0], ["answers", False])
        self.assertEqual([entry[1] for entry in log if entry[1] != "hangs up"], ["connects", "asks", "stops asking", "finds"])


@unittest.skipUnless(shutil.which("node"), "the page's scripts run in node")
class PressingTests(unittest.TestCase):
    """OpenWebRX+ bans an address for about five connections within a few seconds; 2 seconds apart is safe."""

    def test_pressed_again_and_again_it_connects_2_seconds_apart(self) -> None:
        log = check(["lost"], ["answers", False], *[["check"], ["wait", 100], ["leave"]] * 30, ["check"], ["wait", 5000])
        self.assertEqual([entry[0] for entry in log if entry[1] == "connects"], [0, 2, 3 + 1])
        log = check(["open"], *came("refused-full"), *[step for _ in range(5) for step in (["check"], ["wait", 2000], ["open"], *came("refused-full"))])
        self.assertEqual([entry[0] for entry in log if entry[1] == "connects"], [0, 2, 4, 6, 8, 10])
        log = check(["open"], *came("refused-full"), ["wait", 5000], ["check"], ["wait", 0])
        self.assertEqual([entry[0] for entry in log if entry[1] == "connects"], [0, 5], "long enough ago")

    def test_leaving_the_tab_ends_it_wherever_it_is(self) -> None:
        opening = [["open"], *came("opening")]
        for what, steps, last in (("connecting", [], "hangs up"), ("before the greeting", [["open"]], "hangs up"), ("before the picture", opening[:4], "hangs up"),
                                  ("asking", [["lost"]], "stops asking")):
            with self.subTest(what):
                log = check(*steps, ["leave"], *opening, ["lost"], ["wait", 60_000])
                self.assertEqual(log[-1][1], last)
                self.assertEqual(found(log), [])
        log = check(*opening, ["check"], ["wait", 500], ["leave"], ["wait", 60_000])
        self.assertEqual(len([entry for entry in log if entry[1] == "connects"]), 1, "while it waits for its turn")
        self.assertEqual(check(*opening, ["leave"]), check(*opening), "after it is over")


@unittest.skipUnless(shutil.which("node"), "the page's scripts run in node")
class FactTests(unittest.TestCase):
    def test_a_private_address_goes_by_the_host_alone(self) -> None:
        private = ("10.0.0.5", "172.16.0.1", "172.31.255.255", "192.168.1.20", "127.0.0.1", "169.254.1.1", "100.64.0.1", "100.127.0.1", "localhost",
                   "sdr", "sdr.local", "SDR.Local", "sdr.lan", "sdr.home.arpa", "sdr.internal", "0xa.1")
        public = ("11.0.0.5", "172.15.0.1", "172.32.0.1", "192.169.1.20", "169.253.1.1", "100.63.0.1", "100.128.0.1", "203.0.113.7", "sdr.example",
                  "local.example", "10.example", "localhost.example", "mylan.example", "sdrlocal.example")
        answers = node(calls=[["webSdrPrivate", f"http://{host}:8073/", "https://club.example/"] for host in private + public])["calls"]
        self.assertEqual([host for host, answer in zip(private + public, answers, strict=True) if answer], list(private))
        self.assertTrue(call("webSdrPrivate", "demo-web-sdr/", "http://127.0.0.1:8420/?view=admin"), "the made-up one is where the dashboard is")
        self.assertFalse(call("webSdrPrivate", "demo-web-sdr/", "https://club.example/?view=admin"))

    def test_nothing_it_sends_breaks_the_check(self) -> None:
        line = came("waterfall-2m")[0]
        for value in page.NonsenseTests.VALUES:
            messages = [f'{{"type": "clients", "value": {value}}}', f'{{"type": "config", "value": {{"max_clients": {value}}}}}',
                        f'{{"type": "receiver_details", "value": {{"receiver_name": {value}}}}}', f'{{"type": "profiles", "value": [{{"id": "vhf|2m", "name": {value}}}]}}']
            with self.subTest(value[:60]):
                band = config(sdr_id="vhf", profile_id="2m", center_freq=146_900_000, samp_rate=2_400_000, fft_size=4096, fft_compression="adpcm")
                [last] = [entry for entry in check(*GREETED, band, *[["text", message] for message in messages], line, ["wait", 10_000]) if entry[1] == "finds"]
                self.assertEqual(last[2], "works")
                self.assertLess(len(str(last)), 500)
        places = [["text", {"type": "clients", "value": 25}], config(max_clients=20)]
        log = check(["open"], *came("opening")[:4], *places, ["text", {"type": "clients", "value": -1}], *came("opening")[4:], ["wait", 10_000])
        self.assertNotIn("Places taken", dict(log[-1][4]), "a number there can't be isn't shown")


if __name__ == "__main__":
    unittest.main()
