"""The demo's made-up Web SDR (``[web_sdr] url = demo``, #396): a receiver that isn't there, for the page to connect to.

It speaks what a real OpenWebRX+ speaks, over a WebSocket on the dashboard's own port, as the captures in tests/web_sdr/
show it: the same messages in the same order, made up. demo_air.py makes what it receives.

It is there in demo mode only, and only for whoever ``limited_view.web_sdr`` gives the Web SDR to. To anyone else the
address answers like one that doesn't exist. Visitors may open this socket, so what one can send is small, paced and
mostly ignored, and what one can cause has a limit: a radio makes one line at a time, for all who watch it, and only
while someone does.

``server.create_app`` calls ``add_routes``. This module imports server.py, never the other way round at import time.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from aiohttp import WSCloseCode, WSMsgType, web

from . import limited_view
from .demo_air import BINS, Air, Band, waterfall_line
from .server import _cross_origin
from .web_sdr import DEMO_URL

if TYPE_CHECKING:
    from .monitor import Engine

log = logging.getLogger("asl_rm")

GREETING = "CLIENT DE SERVER server=openwebrx version=v1.2.135"
WATERFALL = b"\x01"  # the first byte of a binary message says what it is
LINES_A_SECOND = 9
PLACES = 20  # viewers at once, as on a real one; the next is told that it is full
# Connections at once: room for those being told so, and for those that haven't said hello.
SOCKETS = 2 * PLACES
HELLO_SECONDS = 10
WAITING = 100  # messages for a viewer that doesn't take them, about 11 s of waterfall, before it is dropped
MESSAGE_BYTES = 4096
MESSAGES_A_SECOND, MESSAGES_AT_ONCE = 30, 100  # from one viewer: a dragged slider and more
BAND_SECONDS = 1.0  # between two changes of a radio's band, since each is told to everyone on it
LOGIN_SECONDS = 10  # how often a viewer's login is looked at again

RADIOS: dict[str, tuple[str, dict[str, Band]]] = {
    "vhf": ("VHF", {
        "2m": Band("2 m", 146_900_000, 2_400_000, 146_520_000),
        "70cm": Band("70 cm", 444_000_000, 2_048_000, 444_350_000),
    }),
    "uhf": ("UHF", {"70cm": Band("70 cm", 448_600_000, 2_400_000, 449_300_000)}),
}

PLACE = {"lat": 10.5, "lon": -40.5}  # in the middle of an ocean
DETAILS = {
    "receiver_name": "Made-up Web SDR", "receiver_location": "Nowhere", "receiver_gps": PLACE, "receiver_asl": 0, "locator": "GK90sm",
    "receiver_help": "https://sdr.example/help", "usage_policy_url": "policy", "photo_title": "No picture", "photo_desc": "",
    "session_timeout": 0, "keep_files": 20,
}


def _colors() -> list[int]:
    """256 colors from noise to strong, each as one number."""
    stops = ((0, 0, 32), (0, 64, 160), (0, 176, 176), (240, 224, 64), (224, 48, 16))
    found = []
    for shade in range(256):
        at = shade / 255 * (len(stops) - 1)
        low = min(int(at), len(stops) - 2)
        red, green, blue = (round(a + (b - a) * (at - low)) for a, b in zip(stops[low], stops[low + 1], strict=True))
        found.append(red << 16 | green << 8 | blue)
    return found


SITE_SETTINGS = {
    "fft_size": BINS, "fft_compression": "adpcm", "audio_compression": "adpcm", "max_clients": PLACES,
    "waterfall_colors": _colors(), "waterfall_scheme": "MadeUp", "waterfall_auto_levels": {"min": 3, "max": 10},
    "waterfall_auto_min_range": 50, "receiver_gps": PLACE, "tuning_precision": 2, "ui_theme": "default", "allow_chat": False,
    "allow_audio_recording": False, "allow_center_freq_changes": False, "callsign_url": "https://sdr.example/call/{}",
    "vessel_url": "https://sdr.example/vessel/{}", "modes_url": "https://sdr.example/modes/{}", "flight_url": "https://sdr.example/flight/{}",
}
LEVEL_SETTINGS = {"waterfall_levels": {"min": -88, "max": -20}, "squelch_auto_margin": 10, "waterfall_auto_level_default_mode": False}


def _voice(key: str, name: str, low: int, high: int, *needs: str) -> dict[str, Any]:
    return {"modulation": key, "name": name, "type": "analog", "requirements": list(needs), "squelch": not needs,
            "bandpass": {"low_cut": low, "high_cut": high}}


MODES = [
    _voice("nfm", "FM", -4000, 4000), _voice("am", "AM", -4000, 4000), _voice("lsb", "LSB", -2750, -150),
    _voice("usb", "USB", 150, 2750), _voice("cw", "CW", 700, 900),
    _voice("dmr", "DMR", -6250, 6250, "digital_voice_digiham"), _voice("dstar", "D-Star", -3250, 3250, "digital_voice_digiham"),
    _voice("nxdn", "NXDN", -3250, 3250, "digital_voice_digiham"), _voice("ysf", "YSF", -6250, 6250, "digital_voice_digiham"),
    _voice("p25", "P25", -6250, 6250, "digital_voice_digiham"), _voice("m17", "M17", -6250, 6250, "digital_voice_m17"),
    _voice("tetra", "TETRA", -12500, 12500, "tetra"),
    {"modulation": "packet", "name": "Packet", "type": "digimode", "requirements": ["packet"], "squelch": False,
     "bandpass": {"low_cut": -6250, "high_cut": 6250}, "underlying": ["nfm"], "secondaryFft": True},
    {"modulation": "ft8", "name": "FT8", "type": "digimode", "requirements": ["wsjt-x"], "squelch": True,
     "bandpass": {"low_cut": 0, "high_cut": 3000}, "underlying": ["usb"], "secondaryFft": True},
    {"modulation": "adsb", "name": "ADSB", "type": "digimode", "requirements": ["adsb"], "squelch": False, "ifRate": 2_400_000,
     "underlying": ["empty"], "secondaryFft": False},
]


def _message(kind: str, value: Any) -> str:
    return json.dumps({"type": kind, "value": value})


# The parts of the opening that are the same for everyone. They are most of it.
OPENS = [_message("receiver_details", DETAILS), _message("config", SITE_SETTINGS)]
LEVELS = _message("config", LEVEL_SETTINGS)
SECONDARY = _message("secondary_config", {"secondary_fft_size": 2048})
LISTS = [
    _message("features", {"core": True, **{need: True for mode in MODES for need in mode["requirements"]}}),
    _message("modes", MODES),
    _message("profiles", [{"id": f"{radio}|{key}", "name": f"{name} {band.name}"}
                          for radio, (name, bands) in RADIOS.items() for key, band in bands.items()]),
]


class Viewer:
    """One connection that has said hello. What is sent to it waits in a queue, so that a slow one holds up nobody."""

    def __init__(self, socket: web.WebSocketResponse, drop: Callable[[], None], login_stands: Callable[[], bool]):
        self.socket = socket
        self.radio: Radio | None = None
        self._drop = drop
        self._login_stands = login_stands
        self._waiting: asyncio.Queue[str | bytes] = asyncio.Queue(WAITING)

    def send(self, message: str | bytes) -> None:
        try:
            self._waiting.put_nowait(message)
        except asyncio.QueueFull:
            self._drop()

    async def write(self) -> None:
        """Send what waits until the connection ends, or the login it was opened with does."""
        clock = asyncio.get_running_loop().time
        look = clock() + LOGIN_SECONDS
        try:
            while True:
                message = await self._waiting.get()
                if clock() >= look:
                    if not self._login_stands():
                        await self.socket.close(code=WSCloseCode.POLICY_VIOLATION, message=b"login ended")
                        return
                    look = clock() + LOGIN_SECONDS
                await (self.socket.send_bytes(message) if isinstance(message, bytes) else self.socket.send_str(message))
        except (ConnectionError, RuntimeError):
            pass  # it left meanwhile; whoever reads from it finds out too


class Radio:
    """One made-up radio: the band it shows, and everyone watching that."""

    def __init__(self, key: str, bands: dict[str, Band], air: Air, clock: Callable[[], float]):
        self.key = key
        self.bands = bands
        self.shows = next(iter(bands))
        self.viewers: set[Viewer] = set()
        self._air = air
        self._clock = clock
        self._line: bytes | None = None  # the newest, for a viewer that comes before the next
        self._next = self._changes = -math.inf  # the earliest for the next line, and for the next change of band
        self._lines: asyncio.Task | None = None

    @property
    def band(self) -> Band:
        return self.bands[self.shows]

    def settings(self) -> dict[str, Any]:
        """The ``config`` of the band shown."""
        band = self.band
        return {"center_freq": band.center, "samp_rate": band.rate, "start_freq": band.start, "start_offset_freq": band.start - band.center,
                "start_mod": "nfm", "tuning_step": "5000", "initial_squelch_level": -40, "sdr_id": self.key, "profile_id": self.shows}

    def lists(self) -> list[str]:
        """What goes with a band: three lists that are empty here."""
        return [_message("dial_frequencies", []), _message("bookmarks", []), _message("bands", [])]

    def join(self, viewer: Viewer) -> None:
        """Show this radio to a viewer, its band's settings first."""
        for message in (_message("config", self.settings()), *self.lists()):
            viewer.send(message)
        viewer.radio = self
        self.viewers.add(viewer)
        if asyncio.get_running_loop().time() >= self._next:
            self._show_line()
        elif self._line is not None:
            viewer.send(self._line)
        if self._lines is None:
            self._lines = asyncio.create_task(self._show_lines(), name=f"made-up Web SDR: {self.key}")

    def leave(self, viewer: Viewer) -> None:
        self.viewers.discard(viewer)
        viewer.radio = None
        if not self.viewers and self._lines is not None:
            self._lines.cancel()
            self._lines = None

    def change_band(self, key: str) -> None:
        """Show another band to everyone here. A real one tells them in two parts, the first with a start_offset_freq
        that is still counted from the old center, and sends the old band's lists once more in between."""
        now = asyncio.get_running_loop().time()
        if key not in self.bands or key == self.shows or now < self._changes:
            return
        self._changes = now + BAND_SECONDS
        old, old_lists = self.settings(), self.lists()
        self.shows = key
        self._line = None
        new = self.settings()
        first = {name: value for name, value in new.items() if old[name] != value or name == "sdr_id"}
        second = {name: first.pop(name) for name in ("center_freq", "start_offset_freq") if name in first}
        first["start_offset_freq"] = new["start_freq"] - old["center_freq"]
        for message in (_message("config", first), *old_lists, _message("config", second), *self.lists()):
            self._tell(message)

    def _tell(self, message: str | bytes) -> None:
        for viewer in self.viewers:
            viewer.send(message)

    def _show_line(self) -> None:
        """Make the next line, once, and send it to everyone here. ``_next`` outlives the viewers, so that coming and
        going, or moving between radios, doesn't make more of them."""
        # Counted from when this one was due, to keep the pace, unless it comes late.
        self._next = max(self._next, asyncio.get_running_loop().time() - 0.5 / LINES_A_SECOND) + 1 / LINES_A_SECOND
        self._line = WATERFALL + waterfall_line(self.band, self._air.signals(self.band, self._clock()))
        self._tell(self._line)

    async def _show_lines(self) -> None:
        while True:
            await asyncio.sleep(self._next - asyncio.get_running_loop().time())
            self._show_line()


class DemoWebSdr:
    """The whole Web SDR: its radios and everyone connected."""

    def __init__(self, engine: Engine):
        air = Air(engine)
        self.radios = {key: Radio(key, bands, air, lambda: engine.clock()) for key, (_name, bands) in RADIOS.items()}
        self.viewers: set[Viewer] = set()
        self._sockets: set[web.WebSocketResponse] = set()

    async def connect(self, request: web.Request) -> web.StreamResponse:
        """The WebSocket, for as long as it is open."""
        # Nothing here is an action, and a wrong POST would otherwise be logged by this handler's name, which is a real one's.
        request["logged_unfinished"] = True
        if limited_view.web_sdr(request) is None:
            raise web.HTTPNotFound()
        if _cross_origin(request):
            return web.json_response({"error": "cross-origin request was rejected"}, status=403)
        if len(self._sockets) >= SOCKETS:
            return web.json_response({"error": "too many connections"}, status=503)
        # A real one compresses no messages either. The lines are compressed already, so it would only cost time.
        socket = web.WebSocketResponse(heartbeat=30, timeout=2, compress=False, max_msg_size=MESSAGE_BYTES)
        self._sockets.add(socket)
        try:
            await socket.prepare(request)
            if await _said_hello(socket):
                await self._serve(request, socket)
        except ConnectionError:
            pass  # it left while it was being greeted
        finally:
            self._sockets.discard(socket)
        return socket

    async def _serve(self, request: web.Request, socket: web.WebSocketResponse) -> None:
        await socket.send_str(GREETING)
        if len(self.viewers) >= PLACES:
            await _refuse(request, socket, "Too many clients")
            return
        viewer = Viewer(socket, drop=lambda: request.transport and request.transport.abort(),
                        login_stands=lambda: request["user"] is None or limited_view.login_stands(request))
        self.viewers.add(viewer)
        writing = asyncio.create_task(viewer.write())
        try:
            self._open(viewer)
            await self._listen(viewer)
        finally:
            writing.cancel()
            self.viewers.discard(viewer)
            if viewer.radio is not None:
                viewer.radio.leave(viewer)
            self._count()

    def _open(self, viewer: Viewer) -> None:
        """Everything a viewer gets when it connects. It starts on the first radio."""
        for message in OPENS:
            viewer.send(message)
        self._count()
        viewer.send(LEVELS)
        viewer.send(SECONDARY)
        next(iter(self.radios.values())).join(viewer)
        for message in (*LISTS, _message("temperature", 50), _message("cpuusage", 0.1)):
            viewer.send(message)

    def _count(self) -> None:
        """Tell everyone how many are connected."""
        message = _message("clients", len(self.viewers))
        for viewer in self.viewers:
            viewer.send(message)

    async def _listen(self, viewer: Viewer) -> None:
        """Do what a viewer asks for, until it leaves. Anything unknown is ignored, as a real one does."""
        clock = asyncio.get_running_loop().time
        left, since = float(MESSAGES_AT_ONCE), clock()
        async for message in viewer.socket:
            now = clock()
            left, since = min(MESSAGES_AT_ONCE, left + (now - since) * MESSAGES_A_SECOND) - 1, now
            if left < 0:
                await viewer.socket.close(code=WSCloseCode.POLICY_VIOLATION, message=b"too many messages")
                return
            asked = _asked(message.data) if message.type is WSMsgType.TEXT else None
            if asked is None:
                continue
            kind, params = asked
            if kind == "setsdr":
                self._move(viewer, str(params.get("sdr")))
            elif kind == "selectprofile":  # the one message that changes something for others, as on a real one
                radio, _, band = str(params.get("profile")).partition("|")
                if radio in self.radios:
                    self.radios[radio].change_band(band)
            await asyncio.sleep(0)  # several that came together don't wait for anything else, so let their answers go out

    def _move(self, viewer: Viewer, key: str) -> None:
        """Show a viewer another radio, for itself alone."""
        old, new = viewer.radio, self.radios.get(key)
        if new is None or new is old:
            return
        if old is not None:
            old.leave(viewer)
            gone = {name: None for name in old.settings() if name not in ("sdr_id", "start_offset_freq")}
            viewer.send(_message("config", {**gone, "sdr_id": old.key}))
        viewer.send(SECONDARY)
        new.join(viewer)

    async def close(self, _app: web.Application) -> None:
        """Let everyone go as the dashboard stops, which waits for its open connections."""
        await asyncio.gather(*(socket.close(code=WSCloseCode.GOING_AWAY, message=b"server restarting") for socket in list(self._sockets)),
                             return_exceptions=True)


async def _said_hello(socket: web.WebSocketResponse) -> bool:
    """Wait for the line a viewer starts with. Nothing else is answered, and it has HELLO_SECONDS."""
    try:
        async with asyncio.timeout(HELLO_SECONDS):
            async for message in socket:
                if message.type is WSMsgType.TEXT and message.data.startswith("SERVER DE CLIENT ") and "type=receiver" in message.data.split():
                    return True
    except TimeoutError:
        await socket.close()
    return False


async def _refuse(request: web.Request, socket: web.WebSocketResponse, reason: str) -> None:
    """Tell a viewer why it can't come in, and hang up. A real one gives no code either, so a browser reads 1006."""
    await socket.send_str(OPENS[0])
    await socket.send_str(json.dumps({"type": "backoff", "reason": reason}))
    if request.transport is not None:
        request.transport.close()


def _asked(text: str) -> tuple[str, dict[str, Any]] | None:
    """The kind and the parameters of a viewer's message, or None for one that is neither."""
    try:
        message = json.loads(text)
    except (ValueError, RecursionError):  # nested too deep, which a small message can be
        return None
    if not isinstance(message, dict):
        return None
    kind, params = message.get("type"), message.get("params")
    return str(kind), params if isinstance(params, dict) else {}


def add_routes(app: web.Application) -> None:
    """Nothing, unless the site's Web SDR is the made-up one, which it can be in demo mode only."""
    found = app["engine"].web_sdr
    if found is None or found.url != DEMO_URL:
        return
    sdr = DemoWebSdr(app["engine"])
    # Every method, since a refusal of the others would tell someone who may not have it that it is there.
    app.router.add_route("*", f"/{DEMO_URL}ws/", limited_view.capped(sdr.connect, "demo_web_sdr_sockets"))
    app.on_shutdown.append(sdr.close)
