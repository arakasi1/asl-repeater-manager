"""The made-up radios, as rtl_tcp servers that play the loops samples.py made. Runs in a container; standard library only.

    python3 rtl_tcp.py DIR PORT...

Like a real receiver, it sends whatever band the client last asked for, at the rate it asked for, in real time. Where
there is no file for that pair (between the two commands of a band change, for one) it sends silence.
"""

import socket
import socketserver
import struct
import sys
import threading
import time
from pathlib import Path

SET_FREQUENCY, SET_RATE = 1, 2
CHUNKS_PER_SECOND = 50
SILENCE = b"\x7f\x80"
LOOPS: dict[tuple[int, int], bytes] = {}


class Radio(socketserver.BaseRequestHandler):
    """One client's stream."""

    def setup(self) -> None:
        self.tuned = [0, 0]  # center and rate
        self.request.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    def commands(self) -> None:
        """Follow the client's commands until it leaves."""
        with self.request.makefile("rb") as commands:
            while len(command := commands.read(5)) == 5:
                code, value = struct.unpack(">BI", command)
                if code in (SET_FREQUENCY, SET_RATE):
                    self.tuned[code - 1] = value
                    print(f"port {self.server.server_address[1]}: {'frequency' if code == 1 else 'rate'} {value}", flush=True)

    def handle(self) -> None:
        threading.Thread(target=self.commands, daemon=True).start()
        self.request.sendall(b"RTL0" + struct.pack(">II", 5, 29))  # an R820T tuner with 29 gains
        sent, due = 0, time.monotonic()
        try:
            while True:
                center, rate = self.tuned
                size = (rate or 250_000) // CHUNKS_PER_SECOND * 2
                loop = LOOPS.get((center, rate), SILENCE * (size // 2))
                start = sent % len(loop)
                chunk = loop[start:start + size]
                self.request.sendall(chunk + loop[:size - len(chunk)])
                sent = start + size
                due += 1 / CHUNKS_PER_SECOND
                time.sleep(max(0.0, due - time.monotonic()))
        except OSError:
            pass  # the client left


class Server(socketserver.ThreadingTCPServer):
    """Accepts a client again right after the last one left."""

    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    for path in Path(sys.argv[1]).glob("*.iq"):
        center, rate = map(int, path.stem.split("-"))
        LOOPS[center, rate] = path.read_bytes()
    for port in map(int, sys.argv[2:]):
        threading.Thread(target=Server(("", port), Radio).serve_forever).start()
