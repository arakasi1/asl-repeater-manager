"""The demo's made-up Web SDR (``[web_sdr] url = demo``, #396): a receiver that isn't there, for the page to connect to.

It speaks what a real OpenWebRX+ speaks, over a WebSocket on the dashboard's own port, as the captures in tests/web_sdr/
show it: the same messages in the same order, made up. demo_air.py makes what it receives.

It is there in demo mode only, and only for whoever ``limited_view.web_sdr`` gives the Web SDR to. To anyone else the
address answers like one that doesn't exist. Visitors may open this socket, so what one can send is small, paced and
mostly ignored, and what one can cause has a limit: a radio makes one line at a time, for all who watch it, and only
while someone does. Sound is made for each listener (#400, demo_sound.py), and only for those who asked for it.

It has a page of its own (#398), for the same people, with a button for each state a real one can be in: another band,
busy, full, this visitor banned, a radio lost, silent and stopped. Each is also a plain request. They act for everyone
connected, and anyone who may press them can undo them all with Start. A ban is only ever for the address that asked for
it, and it ends by itself.

``server.create_app`` calls ``add_routes``. This module imports server.py, never the other way round at import time.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
from collections.abc import Callable
from html import escape
from typing import TYPE_CHECKING, Any

from aiohttp import WSCloseCode, WSMsgType, web

from . import limited_view
from .demo_air import BINS, Air, Band, waterfall_line
from .demo_sound import SECONDS, Receiver
from .server import _cross_origin
from .web_sdr import DEMO_URL

if TYPE_CHECKING:
    from .monitor import Engine

log = logging.getLogger("asl_rm")

GREETING = "CLIENT DE SERVER server=openwebrx version=v1.2.135"
WATERFALL, AUDIO = b"\x01", b"\x02"  # the first byte of a binary message says what it is
LINES_A_SECOND = 9
METER_PIECES = 4  # of sound to one reading of a listener's level: four readings a second
PLACES = 20  # viewers at once, as on a real one; the next is told that it is full
# Connections at once: room for those being told so, and for those that haven't said hello.
SOCKETS = 2 * PLACES
HELLO_SECONDS = 10
WAITING = 100  # messages for a viewer that doesn't take them, about 11 s of waterfall, before it is dropped
MESSAGE_BYTES = 4096
MESSAGES_A_SECOND, MESSAGES_AT_ONCE = 30, 100  # from one viewer: a dragged slider and more
BAND_SECONDS = 1.0  # between two changes of a radio's band, since each is told to everyone on it
IDLE_SECONDS = 10  # from the last viewer leaving until each radio is back on its usual band
BUSY = PLACES * 3 // 4  # places the busy button takes: with one viewer more, fewer than a quarter are free
BAN_SECONDS = 300  # a real one's ban lasts 12 hours
BANS = 1000  # addresses at once; the oldest makes room
LOGIN_SECONDS = 10  # how often a viewer's login is looked at again

RADIOS: dict[str, tuple[str, dict[str, Band]]] = {
    "vhf": ("VHF", {
        "2m": Band("2 m", 146_900_000, 2_400_000, 146_520_000),
        "70cm": Band("70 cm", 444_000_000, 2_048_000, 444_350_000),
    }),
    "uhf": ("UHF", {"70cm": Band("70 cm", 448_600_000, 2_400_000, 449_300_000)}),
}

def _own(name: str, megahertz: float, mode: str = "nfm") -> dict[str, Any]:
    """One of its own bookmarks, as a real one sends it. It can name another mode that a text mode rides on; none here does."""
    return {"name": name, "frequency": round(megahertz * 1e6), "modulation": mode, "underlying": "", "description": "", "scannable": mode == "nfm"}


# By radio and band, for an admin to copy from (#404). Each list has every case of that: a repeater of the demo's own where the
# band has one, a text mode of each kind, one without sound, one in a mode that only a Web SDR has, two on one frequency, one
# twice, a name that is too long and one that has none.
OWN_BOOKMARKS = {
    ("vhf", "2m"): [
        _own("Beacon", 145.800, "cw"), _own("Packet node", 145.825, "packet"), _own("Weak signals", 145.950, "ft8"), _own("Planes", 146.100, "adsb"),
        _own("Simplex calling", 146.520), _own("Simplex calling", 146.520), _own("Lighthouse repeater", 146.880), _own("Valley", 146.940),
        _own("Driftwood", 147.180, "dmr"), _own("Driftwood, analog", 147.180), _own("Harbor ferries", 147.450, "tetra"),
        _own("The carrier that is always there and that nobody can explain", 147.660), _own('<b>Markup</b> & "quotes"', 147.900, "am"), _own("", 148.000),
    ],
    ("vhf", "70cm"): [
        _own("Packet node", 443.050, "packet"), _own("Weak signals", 443.100, "ft8"), _own("Planes", 443.200, "adsb"), _own("Harbor taxis", 443.450, "tetra"),
        _own("Buoy link", 443.700, "p25"), _own("Driftwood", 444.000, "ysf"), _own("Driftwood, analog", 444.000), _own("Lighthouse repeater", 444.350),
        _own("Lighthouse repeater", 444.350), _own("The island's own repeater, on the air at weekends only", 444.700), _own("", 444.900),
    ],
    ("uhf", "70cm"): [
        _own("Packet node", 447.525, "packet"), _own("Weak signals", 447.700, "ft8"), _own("Planes", 447.800, "adsb"), _own("Harbor pilots", 448.100, "tetra"),
        _own("Mesa Peak", 448.500), _own("Driftwood", 448.800, "nxdn"), _own("Driftwood, analog", 448.800), _own("Buoy link", 449.000, "dstar"),
        _own("Lighthouse repeater", 449.300), _own("Lighthouse repeater", 449.300), _own("The far side of the island, when the weather allows", 449.550), _own("", 449.700),
    ],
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
]
NO_RADIO = _message("sdr_error", "No SDR Devices available")
FULL, BANNED = "Too many clients", "Client address banned"


def _refusal(reason: str) -> list[str]:
    """What a real one says to someone it won't take, before it hangs up."""
    return [OPENS[0], json.dumps({"type": "backoff", "reason": reason})]


class Viewer:
    """One connection that has said hello. What is sent to it waits in a queue, so that a slow one holds up nobody."""

    def __init__(self, request: web.Request, socket: web.WebSocketResponse):
        self.socket = socket
        self.address = _address(request)
        self.radio: Radio | None = None
        self.receiver: Receiver | None = None  # what it listens to on that radio
        self._playing: asyncio.Task | None = None
        self._request = request
        self._waiting: asyncio.Queue[str | bytes | None] = asyncio.Queue(WAITING)

    def send(self, message: str | bytes | None) -> None:
        try:
            self._waiting.put_nowait(message)
        except asyncio.QueueFull:
            if self._request.transport is not None:
                self._request.transport.abort()

    def send_away(self, *messages: str) -> None:
        """Hang up once it has these and all that waits before them."""
        for message in (*messages, None):
            self.send(message)

    def play(self) -> None:
        """Send it what its receiver hears, who calls in DMR and how strong it is, until it moves to another radio or leaves."""
        if self._playing is None and self.receiver is not None:
            self._playing = asyncio.create_task(self._play(), name="made-up Web SDR: sound")

    def quiet(self) -> None:
        if self._playing is not None:
            self._playing.cancel()
        self._playing = self.receiver = None

    async def _play(self) -> None:
        clock = asyncio.get_running_loop().time
        due = clock()
        pieces = 0
        while True:
            audio = self.radio.hear(self.receiver)
            if audio is not None:
                self.send(AUDIO + audio)
            for told in self.radio.told(self.receiver):
                self.send(_message("metadata", told))
            pieces += 1
            if pieces % METER_PIECES == 0 and (level := self.radio.meter(self.receiver)) is not None:
                self.send(_message("smeter", level))
            due = max(due + SECONDS, clock() - 4 * SECONDS)  # in step, or a page would run out of it
            await asyncio.sleep(due - clock())

    def _login_stands(self) -> bool:
        return self._request["user"] is None or limited_view.login_stands(self._request)

    async def write(self) -> None:
        """Send what waits until the connection ends, or the login it was opened with does."""
        clock = asyncio.get_running_loop().time
        look = clock() + LOGIN_SECONDS
        try:
            while True:
                message = await self._waiting.get()
                if message is None:
                    _hang_up(self._request)
                    return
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
        self.shows = self._usual = next(iter(bands))
        self._silent = False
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
        """What goes with a band: its own bookmarks for it, between two lists that are empty here."""
        return [_message("dial_frequencies", []), _message("bookmarks", OWN_BOOKMARKS[self.key, self.shows]), _message("bands", [])]

    def join(self, viewer: Viewer) -> None:
        """Show this radio to a viewer, its band's settings first."""
        for message in (_message("config", self.settings()), *self.lists()):
            viewer.send(message)
        viewer.radio, viewer.receiver = self, Receiver(self.band)
        self.viewers.add(viewer)
        if asyncio.get_running_loop().time() >= self._next:
            self._show_line()
        elif self._line is not None:
            viewer.send(self._line)
        if self._lines is None:
            self._lines = asyncio.create_task(self._show_lines(), name=f"made-up Web SDR: {self.key}")

    def leave(self, viewer: Viewer) -> None:
        self.viewers.discard(viewer)
        viewer.quiet()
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

    def next_band(self) -> str:
        keys = list(self.bands)
        return keys[(keys.index(self.shows) + 1) % len(keys)]

    def return_to_usual(self) -> None:
        """Show the band it starts with, when there is nobody to tell."""
        self.shows, self._line = self._usual, None

    def silence(self, silent: bool) -> None:
        """Make no lines, and don't say so; or make them again."""
        self._silent, self._line = silent, None

    def hear(self, receiver: Receiver) -> bytes | None:
        """A listener's next audio. One that is silent sends none of that either."""
        return None if self._silent else receiver.hear(self.band, self._air.signals(self.band, self._clock()))

    def meter(self, receiver: Receiver) -> float | None:
        """How strong what a listener is tuned to is now, which comes with and without sound."""
        return None if self._silent else receiver.meter(self.band, self._air.signals(self.band, self._clock()))

    def told(self, receiver: Receiver) -> list[dict[str, str]]:
        """What is new of the calls a listener hears."""
        return [] if self._silent else receiver.told(self.band, self._air.signals(self.band, self._clock()))

    def _tell(self, message: str | bytes) -> None:
        for viewer in self.viewers:
            viewer.send(message)

    def _show_line(self) -> None:
        """Make the next line, once, and send it to everyone here. ``_next`` outlives the viewers, so that coming and
        going, or moving between radios, doesn't make more of them."""
        # Counted from when this one was due, to keep the pace, unless it comes late.
        self._next = max(self._next, asyncio.get_running_loop().time() - 0.5 / LINES_A_SECOND) + 1 / LINES_A_SECOND
        if self._silent:
            return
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
        self.viewers: dict[Viewer, None] = {}  # in the order they came
        self.stopped = self.silent = False  # nothing answers but its page; no waterfall comes
        self.others = 0  # places taken by people who are only made up
        self._lost: set[str] = set()  # the radios that don't work
        self._bans: dict[str, float] = {}  # by address, until when on the loop's clock; the oldest first
        self._idle: asyncio.TimerHandle | None = None  # until the radios return to their usual bands
        self._sockets: set[web.WebSocketResponse] = set()

    @property
    def taken(self) -> int:
        return len(self.viewers) + self.others

    def working(self) -> list[Radio]:
        return [radio for key, radio in self.radios.items() if key not in self._lost]

    def _profiles(self) -> str:
        return _message("profiles", [{"id": f"{radio.key}|{key}", "name": f"{RADIOS[radio.key][0]} {band.name}"}
                                     for radio in self.working() for key, band in radio.bands.items()])

    async def connect(self, request: web.Request) -> web.StreamResponse:
        """The WebSocket, for as long as it is open."""
        # Nothing here is an action, and a wrong POST would otherwise be logged by this handler's name, which is a real one's.
        request["logged_unfinished"] = True
        if limited_view.web_sdr(request) is None:
            raise web.HTTPNotFound()
        if _cross_origin(request):
            return web.json_response({"error": "cross-origin request was rejected"}, status=403)
        if self.stopped:
            return web.Response(status=503, text="stopped")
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
        reason = BANNED if self.banned(_address(request)) else FULL if self.taken >= PLACES else None
        if self.stopped or reason:  # it can have been stopped since this one connected
            for message in _refusal(reason) if reason else ():
                await socket.send_str(message)
            _hang_up(request)
            return
        viewer = Viewer(request, socket)
        self.viewers[viewer] = None
        self._rest()
        writing = asyncio.create_task(viewer.write())
        try:
            self._open(viewer)
            await self._listen(viewer)
        finally:
            writing.cancel()
            del self.viewers[viewer]
            if viewer.radio is not None:
                viewer.radio.leave(viewer)
            self._count()
            self._rest()

    def _open(self, viewer: Viewer) -> None:
        """Everything a viewer gets when it connects. It starts on the first radio that works."""
        for message in OPENS:
            viewer.send(message)
        self._count()
        viewer.send(LEVELS)
        viewer.send(SECONDARY)
        self._join_first(viewer)
        for message in (*LISTS, self._profiles(), _message("temperature", 50), _message("cpuusage", 0.1)):
            viewer.send(message)

    def _count(self) -> None:
        """Tell everyone how many are connected."""
        self._tell(_message("clients", self.taken))

    def _tell(self, message: str) -> None:
        for viewer in self.viewers:
            viewer.send(message)

    def _join_first(self, viewer: Viewer) -> None:
        working = self.working()
        if working:
            working[0].join(viewer)
        else:
            viewer.send(NO_RADIO)

    def _rest(self) -> None:
        """While nobody is connected, count down to the usual bands."""
        if self._idle is not None:
            self._idle.cancel()
            self._idle = None
        if not self.viewers:
            self._idle = asyncio.get_running_loop().call_later(IDLE_SECONDS, self._return_to_usual)

    def _return_to_usual(self) -> None:
        for radio in self.radios.values():
            radio.return_to_usual()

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
            kind, params, action = asked
            if kind == "setsdr":
                self._move(viewer, str(params.get("sdr")))
            elif kind == "dspcontrol" and viewer.receiver is not None:
                viewer.receiver.tune(params)
                if action == "start":
                    viewer.play()
            elif kind == "selectprofile":  # the one message that changes something for others, as on a real one
                radio, _, band = str(params.get("profile")).partition("|")
                if radio in self.radios and radio not in self._lost:
                    self.radios[radio].change_band(band)
            await asyncio.sleep(0)  # several that came together don't wait for anything else, so let their answers go out

    def _move(self, viewer: Viewer, key: str) -> None:
        """Show a viewer another radio, for itself alone."""
        old, new = viewer.radio, self.radios.get(key)
        if new is None or new is old or key in self._lost:
            return
        if old is not None:
            self._take_off(viewer, old)
        viewer.send(SECONDARY)
        new.join(viewer)

    def _take_off(self, viewer: Viewer, radio: Radio) -> None:
        radio.leave(viewer)
        gone = {name: None for name in radio.settings() if name not in ("sdr_id", "start_offset_freq")}
        viewer.send(_message("config", {**gone, "sdr_id": radio.key}))

    # What the buttons on its page do (BUTTONS), each for the visitor at an address.

    def change_band(self, _address: str) -> None:
        radio = next(iter(self.radios.values()))  # the one with a second band
        if radio.key not in self._lost:
            radio.change_band(radio.next_band())
            self._rest()

    def be_busy(self, _address: str) -> None:
        self.others = BUSY
        self._count()

    def be_full(self, _address: str) -> None:
        """A real one lets those who are there stay, but then nobody here would see what full looks like."""
        self.others = PLACES
        for viewer in self.viewers:
            viewer.send_away(*_refusal(FULL))

    def ban(self, address: str) -> None:
        """Only the newest of an address's connections, which would have been one too many, is told."""
        now = asyncio.get_running_loop().time()
        self._bans.pop(address, None)
        self._bans = {one: until for one, until in self._bans.items() if until > now}
        if len(self._bans) >= BANS:
            del self._bans[next(iter(self._bans))]
        self._bans[address] = now + BAN_SECONDS
        mine = [viewer for viewer in self.viewers if viewer.address == address]
        for viewer in mine:
            viewer.send_away(*(_refusal(BANNED) if viewer is mine[-1] else ()))

    def banned(self, address: str) -> bool:
        return self._bans.get(address, -math.inf) > asyncio.get_running_loop().time()

    def lose_radio(self, _address: str) -> None:
        """Its viewers are moved to the next that works, or told that none does."""
        working = self.working()
        if not working:
            return
        radio = working[0]
        self._lost.add(radio.key)
        self._tell(self._profiles())
        for viewer in list(radio.viewers):
            viewer.send(_message("log_message", f'SDR device "{RADIOS[radio.key][0]}" has failed, selecting new device'))
            self._take_off(viewer, radio)
            if len(working) > 1:
                viewer.send(SECONDARY)
            self._join_first(viewer)

    def be_silent(self, _address: str) -> None:
        self._silence(True)

    def _silence(self, silent: bool) -> None:
        self.silent = silent
        for radio in self.radios.values():
            radio.silence(silent)

    def stop(self, _address: str) -> None:
        self.stopped = True
        for viewer in self.viewers:
            viewer.send_away()

    def start(self, _address: str) -> None:
        """Everything works again, for everyone, and nobody is banned."""
        self.stopped = False
        self.others = 0
        self._bans.clear()
        self._silence(False)
        if self._lost:
            self._lost.clear()
            for viewer in self.viewers:
                if viewer.radio is None:
                    self._join_first(viewer)
            self._tell(self._profiles())
        self._count()

    async def page(self, request: web.Request) -> web.Response:
        """Its own page, and behind ``{act}`` its buttons, which answer with the page."""
        request["logged_unfinished"] = True
        act = request.match_info.get("act")
        if limited_view.web_sdr(request) is None or (act is not None and act not in BUTTONS):
            raise web.HTTPNotFound()
        wanted = ("GET", "HEAD") if act is None else ("POST",)  # guard() refuses a POST from another site's page
        if request.method not in wanted:
            raise web.HTTPMethodNotAllowed(request.method, wanted)
        if act is None:
            return web.Response(text=self._html(_address(request)), content_type="text/html", headers={"Cache-Control": "no-store"})
        BUTTONS[act][2](self, _address(request))
        return web.Response(status=303, headers={"Location": "./"})

    def _html(self, address: str) -> str:
        working = self.working()
        now = [f"{RADIOS[radio.key][0]} is on {radio.band.name}." if radio in working else f"{RADIOS[radio.key][0]} doesn't work."
               for radio in self.radios.values()]
        pretended = f", {self.others} of them by nobody, as a button asked" if self.others else ""
        now.append(f"{min(self.taken, PLACES)} of {PLACES} places are taken{pretended}.")
        now.append("It is stopped." if self.stopped else "It sends no waterfall." if self.silent else "It is running.")
        now.append("Your address is banned." if self.banned(address) else "Your address is not banned.")
        rows = "".join(f'<form method="post" action="{act}"><button>{escape(label)}</button><span>{escape(does)}</span></form>'
                       for act, (label, does, _do) in BUTTONS.items())
        return PAGE.replace("{now}", "".join(f"<li>{escape(line)}</li>" for line in now)).replace("{buttons}", rows)

    async def close(self, _app: web.Application) -> None:
        """Let everyone go as the dashboard stops, which waits for its open connections."""
        self.stopped = True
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


def _hang_up(request: web.Request) -> None:
    """Close a connection without a word. A real one gives no code either, so a browser reads 1006."""
    if request.transport is not None:
        request.transport.close()


def _address(request: web.Request) -> str:
    """Whose connection or click this is: an IPv6 address by its /64, which one visitor can have all of."""
    return limited_view.limit_key(request.remote or "")


def _asked(text: str) -> tuple[str, dict[str, Any], Any] | None:
    """The kind, the parameters and the action of a viewer's message, or None for one that is none."""
    try:
        message = json.loads(text)
    except (ValueError, RecursionError):  # nested too deep, which a small message can be
        return None
    if not isinstance(message, dict):
        return None
    kind, params = message.get("type"), message.get("params")
    return str(kind), params if isinstance(params, dict) else {}, message.get("action")


BUTTONS: dict[str, tuple[str, str, Callable[[DemoWebSdr, str], None]]] = {
    "band": ("Change the band", "VHF goes from 2 m to 70 cm, or back. It returns to 2 m 10 seconds after the last viewer has left.",
             DemoWebSdr.change_band),
    "busy": ("Busy", "Fewer than a quarter of its places are free.", DemoWebSdr.be_busy),
    "full": ("Full", "Everyone connected is sent away, and nobody gets in.", DemoWebSdr.be_full),
    "ban": ("Ban me", f"Your address only, for {BAN_SECONDS // 60} minutes.", DemoWebSdr.ban),
    "radio": ("Lose a radio", "VHF stops working, and its viewers are moved to UHF. Once more, and no radio is left.", DemoWebSdr.lose_radio),
    "silent": ("Go silent", "Everyone stays connected, but no waterfall comes.", DemoWebSdr.be_silent),
    "stop": ("Stop", "Everyone is disconnected, and nothing answers but this page.", DemoWebSdr.stop),
    "start": ("Start", "Everything works again, and nobody is banned.", DemoWebSdr.start),
}
PAGE = """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Made-up Web SDR</title>
<style>
  :root { color-scheme: light dark; }
  body { max-width: 44rem; margin: 2rem auto; padding: 0 1rem; font: 1rem/1.5 system-ui, sans-serif; }
  form { display: grid; grid-template-columns: 9.5rem 1fr; gap: 0.3rem 1rem; align-items: center; margin: 0.6rem 0; }
  button { padding: 0.5rem; font: inherit; cursor: pointer; }
  @media (max-width: 30rem) { form { grid-template-columns: 1fr; margin: 1.2rem 0; } }
</style>
<h1>Made-up Web SDR</h1>
<p>This Web SDR is made up. It is part of the dashboard's demo: there is no receiver, and nobody on it is real.</p>
<p>Each button puts it in a state that a real one can be in, to see what the dashboard does then. Except for <b>Ban me</b>, they
act for everyone who is connected.</p>
<h2>Now</h2>
<ul>{now}</ul>
<h2>Change it</h2>
{buttons}
</html>
"""


def add_routes(app: web.Application) -> None:
    """Nothing, unless the site's Web SDR is the made-up one, which it can be in demo mode only."""
    found = app["engine"].web_sdr
    if found is None or found.url != DEMO_URL:
        return
    sdr = DemoWebSdr(app["engine"])
    # Every method, since a refusal of the others would tell someone who may not have it that it is there.
    app.router.add_route("*", f"/{DEMO_URL}ws/", limited_view.capped(sdr.connect, "demo_web_sdr_sockets"))
    app.router.add_route("*", f"/{DEMO_URL}", sdr.page)
    app.router.add_route("*", f"/{DEMO_URL}{{act}}", sdr.page)
    app.on_shutdown.append(sdr.close)
