"""Closing a background loop stops it, even when what it waits for comes at the same moment.

Python 3.11, Debian 12's, can lose a cancel in ``asyncio.wait_for()``: if the wait ended
just before the cancel, the call returns as if nobody had asked it to stop. A loop that
runs for good then runs on, and ``Engine.close``, which waits for it, never ends. Later
versions of Python don't have the fault, so these tests can only fail on 3.11.
"""

import asyncio
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from asl_rm import callsigns
from asl_rm.ami import AmiClient
from asl_rm.keyevents import KeyEvents, KeyListener, _AmiSession
from asl_rm.history import KeyTracker
from asl_rm.netmap_far import FarRings

ROOT = Path(__file__).resolve().parent.parent
RIDGE = "1990"
# How many turns of the event loop pass between the event and the close: the fault needs exactly the right one.
TURNS = range(8)
STUCK = 5.0


async def nothing(*_args) -> None:
    pass


class CloseTests(unittest.IsolatedAsyncioTestCase):
    async def closes(self, wake, close, turns: int) -> None:
        """``close`` ends when it comes ``turns`` turns of the event loop after ``wake``."""
        await asyncio.sleep(0.01)  # the loop reaches its wait
        wake()
        for _ in range(turns):
            await asyncio.sleep(0)
        closing = asyncio.ensure_future(close())
        done, _ = await asyncio.wait({closing}, timeout=STUCK)
        if not done:
            closing.cancel()
        self.assertTrue(done, f"still closing after {STUCK:g} s")
        await closing

    async def test_the_key_event_listener(self):
        for turns in TURNS:
            with self.subTest(turns=turns):
                reader = asyncio.StreamReader()
                session = _AmiSession(AmiClient(reader, mock.Mock()))

                async def connect(_login, _nodes, session=session):
                    return session

                listener = KeyListener(KeyEvents(KeyTracker(), [RIDGE]), [({}, [RIDGE])], nothing, connect=connect)
                listener.start()
                await self.closes(lambda: reader.feed_data(b"Event: Other\r\n\r\n"), listener.close, turns)

    async def test_the_far_rings(self):
        for turns in TURNS:
            with self.subTest(turns=turns):
                far = FarRings("", dict, nothing, lambda: False, str, str, lambda _response: 0.0)
                with mock.patch.object(far, "step", mock.AsyncMock(return_value=60.0)):
                    await far.start()
                    await self.closes(far._wake.set, far.close, turns)

    async def test_the_callsign_names(self):
        for turns in TURNS:
            with self.subTest(turns=turns), tempfile.TemporaryDirectory() as folder:
                cache = callsigns.CallsignCache(Path(folder) / callsigns.CACHE_FILE)
                names = callsigns.CallsignNames(cache, nothing, str, "http://127.0.0.1:9/{call}", 60.0)
                names._asked_at = callsigns.time.time()  # so the first call waits out the gap
                await names.start(["N0APP"])
                await self.closes(names._wake.set, names.close, turns)


class SourceTests(unittest.TestCase):
    def test_nothing_uses_wait_for(self):
        """``asyncio.timeout()`` does the same without the fault."""
        files = [*(ROOT / "asl_rm").rglob("*.py"), ROOT / "gate" / "allstar_ami_gate.py"]
        found = [str(path.relative_to(ROOT)) for path in files if re.search(r"await asyncio\.wait_for\(", path.read_text("utf-8"))]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
