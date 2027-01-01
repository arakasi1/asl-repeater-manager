"""The Web SDR's settings (#394): which address is used, what is wrong with the others, and what the page's policy opens."""

import logging
import tempfile
import time
import unittest
from email.utils import parsedate_to_datetime
from pathlib import Path

from aiohttp.test_utils import TestClient, TestServer

from asl_rm import server
from asl_rm.astdb import NodeDirectory
from asl_rm.auth import AuthStore
from asl_rm.config import load_settings
from asl_rm.monitor import Engine

HUB_NODES = Path(__file__).resolve().parent.parent / "config" / "hub-demo" / "nodes.ini"
CLOSED = server.SECURITY_HEADERS["Content-Security-Policy"]


class Site:
    """A dashboard run from an ini file with this ``[web_sdr]`` section, asked over HTTP without a login or as an admin."""

    def __init__(self, section: str = "", *, demo: bool = False, nodes: str | None = None):
        self.section, self.demo, self.nodes = section, demo, nodes

    async def __aenter__(self) -> "Site":
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root / "nodes.ini").write_text(HUB_NODES.read_text(encoding="utf-8") if self.nodes is None else self.nodes, encoding="utf-8")
        (root / "asl-rm.ini").write_text(
            f"[server]\ndata_dir = data\ndemo = {'yes' if self.demo else 'no'}\n{self.section}", encoding="utf-8")
        self.auth = AuthStore(root / "asl-rm.db")
        self.warnings: list[str] = []
        listener = logging.Handler(logging.WARNING)
        listener.emit = lambda record: self.warnings.append(record.getMessage())
        log = logging.getLogger("asl_rm")
        log.addHandler(listener)
        try:
            settings = load_settings(root / "asl-rm.ini")
            self.engine = Engine(settings, auth=self.auth, directory=NodeDirectory(root / "astdb.txt", root / "private.txt", "", 15))
        finally:
            log.removeHandler(listener)
        app = server.create_app(self.engine)
        app.on_startup.clear()  # no polling
        app.on_cleanup.clear()
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.auth.create_user("boss", "long-password", "admin")
        self.token = self.auth.create_session(self.auth.get_user("boss"))
        return self

    async def __aexit__(self, *_exc) -> None:
        await self.client.close()
        self.auth.close()
        self.tmp.cleanup()

    async def get(self, path: str, *, admin: bool = False, method: str = "GET"):
        response = await self.client.request(method, path, headers={"Cookie": f"asl-rm={self.token}"} if admin else {})
        await response.read()
        return response

    async def startup(self, *, admin: bool = False) -> dict:
        return await (await self.get("/api/bootstrap", admin=admin)).json()

    async def policy(self, path: str = "/", *, admin: bool = False) -> str:
        return (await self.get(path, admin=admin)).headers["Content-Security-Policy"]


def opened(*sources: str) -> str:
    """The policy with these added to connect-src, and nothing else changed."""
    return CLOSED.replace("connect-src 'self';", f"connect-src 'self' {' '.join(sources)};")


class AddressTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_site_that_names_its_web_sdr_sends_its_address_and_opens_the_policy_for_it_alone(self):
        for typed, address, sources in (
            ("https://sdr.example", "https://sdr.example/", ("https://sdr.example", "wss://sdr.example")),
            ("http://192.0.2.7:8073", "http://192.0.2.7:8073/", ("http://192.0.2.7:8073", "ws://192.0.2.7:8073")),
            ("HTTPS://SDR.Example:08443/Radio/two", "https://sdr.example:8443/Radio/two/",
             ("https://sdr.example:8443", "wss://sdr.example:8443")),
            ("https://sdr.example:/", "https://sdr.example/", ("https://sdr.example", "wss://sdr.example")),
            # What follows ? or # is dropped, as a link copied from the Web SDR has it.
            ("https://sdr.example/#freq=146940000,mod=nfm", "https://sdr.example/", ("https://sdr.example", "wss://sdr.example")),
            ("http://sdr.example:8073?a=b; script-src *", "http://sdr.example:8073/", ("http://sdr.example:8073", "ws://sdr.example:8073")),
            ("http://sdr.example/?to=a@b", "http://sdr.example/", ("http://sdr.example", "ws://sdr.example")),
        ):
            with self.subTest(typed):
                async with Site(f"[web_sdr]\nurl = {typed}\n") as site:
                    self.assertEqual((await site.startup())["web_sdr"], {"url": address, "name": ""})
                    self.assertEqual(await site.policy(), opened(*sources))
                    self.assertEqual(site.warnings, [])

    async def test_a_bad_address_turns_only_the_web_sdr_off_with_one_warning_that_repeats_nothing_typed(self):
        for typed, reason in (
            ("sdr.example", "start with http"),
            ("sdr.example:8073", "start with http"),
            ("ftp://sdr.example", "start with http"),
            ("wss://sdr.example", "start with http"),
            ("javascript:alert(1)//sdr.example", "start with http"),
            ("https:/sdr.example", "start with http"),
            ("https://", "no host"),
            ("https:///radio", "no host"),
            ("https://:8073", "no host"),
            ("https://?sdr.example", "no host"),
            ("https://sdr.example:0", "port"),
            ("https://sdr.example:65536", "port"),
            ("https://sdr.example:-1", "port"),
            ("https://sdr.example:80 73", "port"),
            ("https://sdr.example:80;script-src", "port"),
            ("https://sdr.example:\u0668\u0660", "port"),
            ("https://sdr.example:8073:8074", "port"),
            (f"https://sdr.example:{'9' * 5000}", "port"),
            ("https://sdr.example; script-src *", "host"),
            ("https://sdr.example;script-src", "host"),
            ("https://sdr.example ; my note", "host"),
            ("https://sdr.example,evil.example", "host"),
            ("https://'unsafe-inline'", "host"),
            ('https://sdr.example"', "host"),
            ("https://sdr.example\n  evil.example", "host"),
            ("https://sdr.example\n  script-src *", "host"),
            ("https://sdr.exa\tmple", "host"),
            ("https://sdr.exa\x00mple", "host"),
            ("https://sdr.exa\x85mple", "host"),
            ("https://*.example", "host"),
            ("https://*", "host"),
            ("https://sdr..example", "host"),
            ("https://-sdr.example", "host"),
            ("https://sdr_1.example", "host"),
            ("https://sdr%2eexample", "host"),
            ("https://sdr\\evil.example", "host"),
            (f"https://{'a' * 64}.example", "host"),
            ("https://999.1.1.1", "IPv4"),
            ("https://192.0.2", "IPv4"),
            ("https://0x7f000001", "IPv4"),
            ("https://[2001:db8::7]:8073", "IPv6"),
            ("https://[2001:db8::7]; script-src *", "IPv6"),
            ("https://[", "IPv6"),
            ("https://sdr.m\u00fcnchen.example", "xn--"),
            ("https://sdr\u3002example", "xn--"),
            ("https://sdr.example/a b", "path"),
            ("https://sdr.example/a\n  b", "path"),
            ("https://sdr.example/;script-src", "path"),
            ('https://sdr.example/"><script>', "path"),
            ("https://sdr.example/%zz", "path"),
            ("https://sdr.example/r\u00e4dio", "path"),
        ):
            with self.subTest(typed):
                async with Site(f"[web_sdr]\nurl = {typed}\n") as site:
                    self.assertEqual(len(site.warnings), 1, site.warnings)
                    self.assertIn("[web_sdr] url", site.warnings[0])
                    self.assertIn(reason, site.warnings[0])
                    self.assertTrue(site.warnings[0].isprintable())
                    for admin in (False, True):
                        self.assertNotIn("web_sdr", await site.startup(admin=admin))
                        self.assertEqual(await site.policy(admin=admin), CLOSED)
                    self.assertEqual((await site.get("/api/health")).status, 200)

    async def test_a_password_in_the_address_reaches_neither_the_log_nor_any_page(self):
        for typed in (
            "https://user:s3cret@sdr.example",
            "https://s3cret@sdr.example/",
            "https://user:s3cret@sdr.example:99999/",
            "https://user:s3cret@",
            "https://user:s3cret",
            "https://user:12/s3cret@sdr.example",
            "https://user:12?s3cret@sdr.example",
            "https://user:12#s3cret@sdr.example",
            "https://user:12/a?s3cret@sdr.example",
            "https://user:s3cret@[2001:db8::7]",
            "https://sdr.example/user:s3cret@other",
            "https://user:s3cret @sdr.example",
            "user:s3cret@sdr.example",
            "ftp://user:s3cret@sdr.example",
        ):
            with self.subTest(typed):
                async with Site(f"[web_sdr]\nurl = {typed}\n") as site:
                    self.assertEqual(len(site.warnings), 1, site.warnings)
                    for admin in (False, True):
                        for path in ("/", "/api/bootstrap", "/nothing-here"):
                            reply = await site.get(path, admin=admin)
                            sent = f"{site.warnings} {reply.headers} {await reply.text()}"
                            self.assertNotIn("s3cret", sent)
                            self.assertEqual(reply.headers["Content-Security-Policy"], CLOSED)

    async def test_the_made_up_web_sdr_is_for_demo_mode_only(self):
        for demo in (True, False):
            with self.subTest(demo=demo):
                async with Site("[web_sdr]\nurl = Demo\n", demo=demo) as site:
                    startup = await site.startup()
                    self.assertEqual(startup.get("web_sdr"), {"url": "demo-web-sdr/", "name": ""} if demo else None)
                    self.assertEqual(await site.policy(), CLOSED)  # it is on the dashboard's own port
                    self.assertEqual([("demo mode" in text, "http" in text) for text in site.warnings], [] if demo else [(True, False)])


class SettingsTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_name_goes_with_the_address(self):
        async with Site("[web_sdr]\nurl = https://sdr.example\nname =  Hilltop\n  receiver \n") as site:
            self.assertEqual((await site.startup())["web_sdr"]["name"], "Hilltop receiver")

    async def test_access_is_everyones_unless_it_says_login_or_anything_unknown(self):
        for access, anyone, warnings in (("", True, 0), ("access = Everyone\n", True, 0), ("access = login\n", False, 0),
                                         ("access =\n", True, 0), ("access = evryone\n", False, 1), ("access = read\n", False, 1)):
            with self.subTest(access):
                async with Site(f"[web_sdr]\nurl = https://sdr.example\n{access}") as site:
                    self.assertEqual("web_sdr" in await site.startup(), anyone)
                    self.assertIn("web_sdr", await site.startup(admin=True))
                    self.assertEqual(len(site.warnings), warnings, site.warnings)

    async def test_an_admin_gets_every_problem_and_the_address_in_use(self):
        nodes = ("[1990]\nhost = demo\nfrequency = simplex\nmultinodes = 1991, 1992\n[1991]\nfrequency = TG 64999\n"
                 "[1992]\nfrequency = 2 m 146.940\n[1998]\nhost = demo\n")
        async with Site("[web_sdr]\nurl = https://sdr.example:99999\naccess = maybe\n", nodes=nodes) as site:
            setup = (await site.startup(admin=True))["web_sdr_setup"]
            self.assertEqual((setup["url"], setup["problems"]), ("", site.warnings))
            self.assertEqual([text.split(":")[0].split(" =")[0].split(" can't")[0] for text in setup["problems"]],
                             ["[web_sdr] url", "[web_sdr] access", "nodes.ini [1990]", "nodes.ini [1991]"])
            self.assertNotIn("web_sdr_setup", await site.startup())
        async with Site("[web_sdr]\nurl = https://sdr.example\n") as site:
            self.assertEqual((await site.startup(admin=True))["web_sdr_setup"], {"url": "https://sdr.example/", "problems": []})

    async def test_every_reply_says_what_time_it_is_here(self):
        """The dock's hourly break goes by this clock (#399), which its page reads from the ``Date`` of what it asks for."""
        async with Site("[web_sdr]\nurl = https://sdr.example\n") as site:
            for path in ("/api/bootstrap", "/api/health"):
                before = int(time.time())
                said = parsedate_to_datetime((await site.get(path)).headers["Date"]).timestamp()
                self.assertTrue(before <= said <= time.time(), path)

    async def test_a_site_without_an_address_is_as_before(self):
        for section in ("", "[web_sdr]\n", "[web_sdr]\nurl =\nname = Hilltop\naccess = maybe\n"):
            with self.subTest(section):
                nodes = "[1998]\nhost = demo\nfrequency = simplex\n"
                async with Site(section, nodes=nodes) as site:
                    self.assertEqual(site.warnings, [])
                    for admin in (False, True):
                        self.assertEqual([key for key in await site.startup(admin=admin) if "sdr" in key], [])
                        self.assertEqual(await site.policy(admin=admin), CLOSED)


class PolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_every_reply_has_the_policy_and_only_a_page_opens_it(self):
        # A cache in front of the dashboard may keep a file with the headers someone logged in got.
        async with Site("[web_sdr]\nurl = https://sdr.example\naccess = login\n") as site:
            self.assertEqual(await site.policy(admin=True), opened("https://sdr.example", "wss://sdr.example"))
            self.assertEqual(await site.policy("/?view=admin", admin=True), opened("https://sdr.example", "wss://sdr.example"))
            for path, status, method in (
                ("/js/app.js", 200, "GET"), ("/css/app.css", 200, "GET"), ("/favicon.svg", 200, "GET"),
                ("/js/nothing.js", 404, "GET"), ("/nothing-here", 404, "GET"), ("/site/fonts/a.woff2", 404, "GET"),
                ("/api/health", 200, "GET"), ("/api/bootstrap", 200, "GET"), ("/api/login", 400, "POST"), ("/", 405, "PUT"),
            ):
                for admin in (False, True):
                    with self.subTest(path, method=method, admin=admin):
                        reply = await site.get(path, admin=admin, method=method)
                        self.assertEqual(reply.status, status)
                        for name, value in server.SECURITY_HEADERS.items():
                            self.assertEqual(reply.headers[name], value)


if __name__ == "__main__":
    unittest.main()
