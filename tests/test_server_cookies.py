import tempfile
import unittest
from http.cookies import SimpleCookie
from pathlib import Path
from types import SimpleNamespace

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase, make_mocked_request
from multidict import CIMultiDict

from asl_rm.actions import ActionLog
from asl_rm.astdb import NodeDirectory
from asl_rm.auth import AuthStore
from asl_rm.config import Settings
from asl_rm.monitor import Engine
from asl_rm.server import _cookie_name, _session_tokens, forwarded, guard, login, logout


class CookieTests(unittest.TestCase):
    def tokens(self, *headers):
        request = make_mocked_request("GET", "/", headers=CIMultiDict(("Cookie", value) for value in headers))
        return _session_tokens(request)

    def test_survives_malformed_cookies_from_other_apps(self):
        header = 'prefs={"theme":"dark","x":1}; supermon61=abc; asl-rm=tok-1'
        self.assertEqual(self.tokens(header), ["tok-1"])

    def test_collects_every_candidate(self):
        self.assertEqual(self.tokens("asl-rm=old; a=b", "asl-rm=new"), ["old", "new"])
        self.assertEqual(self.tokens("other=1"), [])

    def test_https_uses_its_own_cookie(self):
        plain = make_mocked_request("GET", "/", headers=CIMultiDict(Cookie="asl-rm=a; __Secure-asl-rm=b"))
        secure = plain.clone(scheme="https")
        self.assertEqual(_cookie_name(plain), "asl-rm")
        self.assertEqual(_session_tokens(plain), ["a"])
        self.assertEqual(_cookie_name(secure), "__Secure-asl-rm")
        self.assertEqual(_session_tokens(secure), ["b"])


class ForwardedTests(AioHTTPTestCase):
    trusted = {"127.0.0.1", "::1"}

    async def get_application(self):
        async def echo(request):
            return web.json_response({"scheme": request.scheme, "remote": request.remote})

        app = web.Application(middlewares=[forwarded])
        app["engine"] = SimpleNamespace(settings=SimpleNamespace(trusted_proxies=self.trusted))
        app.router.add_get("/", echo)
        return app

    async def test_trusted_proxy_headers_apply(self):
        headers = {"X-Forwarded-Proto": "https", "X-Forwarded-For": "6.6.6.6, 10.8.0.20"}
        data = await (await self.client.get("/", headers=headers)).json()
        self.assertEqual(data, {"scheme": "https", "remote": "10.8.0.20"})

    async def test_no_headers_keeps_peer(self):
        data = await (await self.client.get("/")).json()
        self.assertEqual(data["scheme"], "http")
        self.assertIn(data["remote"], self.trusted)


class UntrustedForwardedTests(ForwardedTests):
    trusted = set()

    async def test_trusted_proxy_headers_apply(self):
        headers = {"X-Forwarded-Proto": "https", "X-Forwarded-For": "10.8.0.20"}
        data = await (await self.client.get("/", headers=headers)).json()
        self.assertEqual(data["scheme"], "http")
        self.assertNotEqual(data["remote"], "10.8.0.20")

    async def test_no_headers_keeps_peer(self):
        data = await (await self.client.get("/")).json()
        self.assertEqual(data["scheme"], "http")


class LogoutTests(AioHTTPTestCase):
    """The routes, over plain HTTP and behind a proxy that has HTTPS."""

    async def get_application(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data = Path(tmp.name)
        self.auth = AuthStore(data / "asl-rm.db")
        self.addCleanup(self.auth.close)
        self.auth.create_user("op", "long-password", "operator")
        self.engine = Engine(Settings(demo=True, data_dir=data), self.auth, NodeDirectory(data / "astdb.txt", data / "asdb.txt", "", 15), None,
                             ActionLog(data / "actions.db"), None)
        app = web.Application(middlewares=[forwarded, guard])
        app["engine"] = self.engine
        app.router.add_post("/api/login", login)
        app.router.add_post("/api/logout", logout)
        return app

    async def asyncTearDown(self):
        await super().asyncTearDown()
        await self.engine.close()

    async def cookie(self, path, scheme, body, sent=""):
        """The one cookie that the answer sets."""
        response = await self.client.post(path, json=body, headers={"X-Forwarded-Proto": scheme, "Cookie": sent})
        self.assertEqual(response.status, 200)
        header, = response.headers.getall("Set-Cookie")
        cookie, = SimpleCookie(header).values()
        return cookie

    async def test_logging_out_ends_the_login_and_removes_its_cookie(self):
        for scheme, name, secure in (("http", "asl-rm", ""), ("https", "__Secure-asl-rm", True)):
            with self.subTest(scheme):
                made = await self.cookie("/api/login", scheme, {"username": "op", "password": "long-password"})
                self.assertIsNotNone(self.auth.user_for_token(made.value))
                gone = await self.cookie("/api/logout", scheme, {}, f"{made.key}={made.value}")
                self.assertIsNone(self.auth.user_for_token(made.value))
                self.assertEqual((gone.value, gone["max-age"]), ("", "0"))
                # A browser ignores a removal without Secure of a cookie that has it.
                for cookie in (made, gone):
                    self.assertEqual((cookie.key, cookie["path"], cookie["domain"], cookie["secure"], cookie["httponly"], cookie["samesite"]),
                                     (name, "/", "", secure, True, "Lax"))


if __name__ == "__main__":
    unittest.main()
