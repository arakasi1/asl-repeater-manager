"""tools/demo.sh: a demo stops by itself (#294). Run through the script's own command line."""

import http.server
import os
import re
import shutil
import signal
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from collections.abc import Callable
from pathlib import Path

DEMO = Path(__file__).resolve().parent.parent / "tools" / "demo.sh"
# Only a failing test waits this long.
GIVE_UP = 60.0

# Python runs this as each interpreter starts: the server writes down how long it has left, so no test waits for hours.
REPORT_TIME_LEFT = """
import os, signal, sys
if sys.orig_argv[1:3] == ["-m", "asl_rm"]:
    with open(os.environ["TIME_LEFT_FILE"], "w") as out:
        out.write(str(signal.getitimer(signal.ITIMER_REAL)[0]))
"""


def hold_port(test: unittest.TestCase) -> int:
    """A port nothing listens on, held until the test ends: a demo can listen on it, and nobody else is given it."""
    sock = socket.socket()
    test.addCleanup(sock.close)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # as the demo's own has, or it couldn't listen
    sock.bind(("127.0.0.1", 0))
    return sock.getsockname()[1]


def port_answers(port: int) -> bool:
    """Whether anything accepts a connection on the port."""
    with socket.socket() as sock:
        return sock.connect_ex(("127.0.0.1", port)) == 0


def alive(pid: int) -> bool:
    """Whether there is a process with this PID."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@unittest.skipUnless(DEMO.is_file(), "no tools/demo.sh in this tree")
@unittest.skipUnless(shutil.which("bash") and shutil.which("curl"), "demo.sh needs bash and curl")
class DemoStopTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name) / "demos"
        self.time_left = Path(temp.name) / "time-left"
        (Path(temp.name) / "sitecustomize.py").write_text(REPORT_TIME_LEFT)
        self.env = {
            **os.environ,
            "ASL_RM_DEMO_STATE": str(self.state),
            "PYTHONPATH": temp.name,
            "TIME_LEFT_FILE": str(self.time_left),
        }
        self.port = hold_port(self)
        self.addCleanup(self.end_all)

    def demo(self, *args: object) -> subprocess.CompletedProcess:
        return subprocess.run(
            [str(DEMO), *map(str, args)], env=self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True
        )

    def start(self, *args: object) -> tuple[int, str]:
        """Start a stock demo; its PID and what the script printed."""
        result = self.demo("start", "stock", self.port, *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        pid = int(re.search(r"\(pid (\d+)", result.stdout).group(1))
        return pid, result.stdout

    def end_all(self) -> None:
        for pid in self.processes():
            try:
                os.kill(int(pid), signal.SIGKILL)
            except ProcessLookupError:  # it ended by itself first
                pass
        self.wait_until(lambda: not self.processes(), "the test's demos to be gone")

    def processes(self) -> list[str]:
        """The PIDs of every process this test's demo.sh runs left, helpers included: all inherit its environment."""
        mark = os.fsencode(f"ASL_RM_DEMO_STATE={self.state}")
        found = []
        for path in Path("/proc").glob("[0-9]*/environ"):
            try:
                if mark in path.read_bytes().split(b"\0"):
                    found.append(path.parent.name)
            except OSError:  # another user's, or it ended while we looked
                continue
        return found

    def wait_until(self, condition: Callable[[], object], what: str) -> None:
        deadline = time.monotonic() + GIVE_UP
        while not condition():
            if time.monotonic() > deadline:
                self.fail(f"gave up waiting for {what}")
            time.sleep(0.05)

    def test_a_short_limit_ends_the_demo_and_frees_its_port(self):
        # On a busy machine a demo can take longer to come up than the limit, so allow more until it does.
        for seconds in (2, 6, 18, 54):
            result = self.demo("start", "stock", self.port, "--for", f"{seconds / 3600:.6f}")
            if result.returncode == 0:
                break
            self.assertIn("reached its --for limit", result.stderr)
        self.assertEqual(result.returncode, 0, result.stderr)
        pid = int(re.search(r"\(pid (\d+)", result.stdout).group(1))
        self.wait_until(lambda: not alive(pid), "the demo to stop by itself")
        self.assertFalse(port_answers(self.port))
        self.assertEqual(self.demo("list").stdout, "")
        self.assertIn("no running demo", self.demo("stop", self.port).stdout)

    def test_a_demo_stops_after_four_hours_unless_told_otherwise(self):
        before = time.time()
        _, printed = self.start()
        after = time.time()
        self.assertAlmostEqual(float(self.time_left.read_text()), 4 * 3600, delta=GIVE_UP)
        said = re.search(r"stops by itself at (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)", printed)
        self.assertIsNotNone(said, printed)
        stops_at = time.mktime(time.strptime(said.group(1), "%Y-%m-%d %H:%M:%S"))
        self.assertGreaterEqual(stops_at, int(before) + 4 * 3600)
        self.assertLessEqual(stops_at, after + 4 * 3600)

    def test_for_0_never_stops(self):
        _, printed = self.start("--for", "0")
        self.assertEqual(float(self.time_left.read_text()), 0.0)  # no timer set
        self.assertIn("never stops by itself", printed)

    def test_stop_before_the_limit_leaves_no_process(self):
        pid, _ = self.start("--for", "1")
        self.assertEqual(self.processes(), [str(pid)])
        self.assertIn(f"{self.port} stock pid {pid} ", self.demo("list").stdout)
        self.assertIn("stopped demo", self.demo("stop", self.port).stdout)
        # An ending process loses its environment a moment before its PID goes, so wait for both.
        self.wait_until(lambda: not alive(pid) and not self.processes(), "every process of the demo to end")
        self.assertFalse(port_answers(self.port))

    def test_a_bad_limit_is_refused_before_anything_starts(self):
        # Text, a sign, an exponent, under a second (it would never come up) and over a year.
        for hours in ("4h", "", "nan", "-1", "1e3", "1,5", "0.0001", "0.0000000001", "8761", "9" * 400):
            with self.subTest(hours=hours[:20]):
                result = self.demo("start", "stock", self.port, "--for", hours)
                self.assertEqual(result.returncode, 2)
                self.assertIn("--for takes a number of hours", result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertFalse(self.state.exists())

    def test_a_pid_that_is_another_process_now_is_left_alone(self):
        # What a demo that stopped by itself leaves behind, once its number has gone to something else.
        other = subprocess.Popen(["sleep", "600"])
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        folder = self.state / str(self.port)
        folder.mkdir(parents=True)
        (folder / "kind").write_text("stock\n")
        (folder / "demo.pid").write_text(f"{other.pid}\n")
        self.assertEqual(self.demo("list").stdout, "")
        login = self.demo("login", self.port, "viewer")
        self.assertEqual(login.returncode, 1)
        self.assertIn("no running demo", login.stderr)
        self.assertIn("no running demo", self.demo("stop", self.port).stdout)
        self.assertIsNone(other.poll())
        (folder / "demo.pid").write_text(f"{other.pid}\n")
        self.start()
        self.assertIsNone(other.poll())

    def test_another_program_that_answers_on_the_port_is_not_taken_for_the_demo(self):
        class Answers(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.send_response(200)
                self.end_headers()

            def log_message(self, *args: object) -> None:
                pass

        other = http.server.ThreadingHTTPServer(("127.0.0.1", self.port), Answers)
        self.addCleanup(other.server_close)
        threading.Thread(target=other.serve_forever, daemon=True).start()
        self.addCleanup(other.shutdown)
        result = self.demo("start", "stock", self.port)
        self.assertEqual((result.returncode, result.stdout), (1, ""), result.stderr)
        self.assertIn("demo exited; last log lines:", result.stderr)
        self.assertIn(str(self.port), result.stderr)
        self.assertTrue(port_answers(self.port))

    def test_the_usage_text_covers_the_limit(self):
        result = self.demo()
        self.assertEqual(result.returncode, 2)
        self.assertIn("[--for HOURS]", result.stdout)
        self.assertIn("stops by itself after 4 hours", result.stdout)
        self.assertIn("ASL_RM_DEMO_STATE", result.stdout)
        self.assertNotIn("set -euo", result.stdout)


if __name__ == "__main__":
    unittest.main()
