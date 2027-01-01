// A connection to a Web SDR (#397): what it says and what it is told. The dock has one, and so will whatever else connects,
// so that no other script opens a socket to a Web SDR or can send it anything but what is allowed here.
//
// The Web SDR belongs to someone, and others are using it. Two of OpenWebRX's messages change the band for all of them,
// selectprofile and setfrequency, so they aren't among WEB_SDR_SENDS and never may be.
//
// Nothing here touches the page: a test gives webSdrConnect a socket and a clock of its own (tests/test_web_sdr_page.py).
// Loaded after js/web-sdr-lines.js and js/web-sdr-band.js.

const WEB_SDR_HELLO = "SERVER DE CLIENT client=asl-repeater-manager type=receiver";
const WEB_SDR_SENDS = new Set(["connectionproperties", "dspcontrol", "setsdr"]); // each for this viewer alone
const WEB_SDR_BAND = ["sdr_id", "profile_id", "center_freq", "samp_rate"]; // the settings that say which band is shown
// A change of band comes in two parts, about 30 ms apart when tried. The second is waited for no longer than this, since
// there is none where only one thing changed.
const WEB_SDR_PART_MS = 300;

// The address of the socket of the Web SDR at `url`, which can be relative to the page's own (the demo's is).
function webSdrAddress(url, page) {
  const address = new URL("ws/", new URL(url, page));
  address.protocol = address.protocol === "https:" ? "wss:" : "ws:";
  return address.href;
}

// Connects, and says through `on` what comes of it:
//   band(band)     the band shown now (webSdrBand), or null from the first sign of a change until all of it is known
//   line(levels)   a waterfall line of that band (webSdrLines)
//   closed()       the connection has ended, or there never was one; not after close()
// Returns the connection: `settings` as they add up, `details` (the Web SDR's own of itself), `version`, `send` and `close`.
function webSdrConnect(address, on, {
  open = (to) => new WebSocket(to),
  clock = { after: (ms, act) => setTimeout(act, ms), cancel: (timer) => clearTimeout(timer) },
} = {}) {
  let profiles = [];
  let band = null;
  let change = null; // while the band changes: which parts have come, and the timer
  let greeted = false;
  let over = false;
  let socket = null;

  const link = {
    settings: {},
    details: {},
    version: "",
    // Sends a message of one of the allowed types, and says whether it went: not before the greeting nor after the end.
    send(type, content = {}) {
      if (!WEB_SDR_SENDS.has(type)) throw new Error(`the page never sends a Web SDR "${type}"`);
      if (!greeted || over) return false;
      socket.send(JSON.stringify({ ...content, type }));
      return true;
    },
    close() {
      if (over) return;
      over = true;
      clock.cancel(change?.timer);
      socket?.close();
    },
  };

  const ended = () => {
    if (over) return;
    link.close();
    on.closed();
  };

  const tell = (next) => {
    if (JSON.stringify(next) === JSON.stringify(band)) return;
    band = next;
    on.band(band);
  };
  const settle = () => {
    clock.cancel(change?.timer);
    change = null;
    tell(webSdrBand(link.settings, profiles));
  };

  const configure = (part) => {
    const changed = WEB_SDR_BAND.some((name) => name in part && (part[name] ?? undefined) !== link.settings[name]);
    webSdrMerge(link.settings, part);
    if (!changed && !change) return;
    change ??= { center: false, rest: false, timer: null };
    change.center ||= "center_freq" in part;
    change.rest ||= "samp_rate" in part || "profile_id" in part;
    if (change.center && change.rest) {
      settle();
      return;
    }
    tell(null);
    clock.cancel(change.timer);
    change.timer = clock.after(WEB_SDR_PART_MS, settle);
  };

  const greet = (text) => {
    if (!text.startsWith("CLIENT DE SERVER")) return;
    const [, version = "", major = 0, minor = 0] = /version=v?((\d+)\.(\d+)\S*)/.exec(text) ?? [];
    link.version = version;
    if (Number(major) > 1 || (Number(major) === 1 && Number(minor) >= 2)) greeted = true;
    else ended(); // before 1.2.0 the audio is another, and nothing here was tried on it
  };

  const read = (text) => {
    let message;
    try {
      message = JSON.parse(text);
    } catch {
      return;
    }
    const { type, value } = message ?? {};
    if (type === "profiles") {
      profiles = Array.isArray(value) ? value : [];
      if (!change) settle(); // the name can have changed
    } else if (value && typeof value === "object" && !Array.isArray(value)) {
      if (type === "config") configure(value);
      else if (type === "receiver_details") link.details = value;
    }
  };

  try {
    socket = open(address);
  } catch {
    clock.after(0, ended); // the browser won't even try, as with http:// from an https:// page
    return link;
  }
  socket.binaryType = "arraybuffer";
  socket.onopen = () => !over && socket.send(WEB_SDR_HELLO);
  socket.onclose = ended;
  socket.onmessage = ({ data }) => {
    if (over) return;
    if (!greeted) {
      if (typeof data === "string") greet(data);
    } else if (typeof data === "string") {
      read(data);
    } else if (band && data.byteLength && new Uint8Array(data)[0] === 1) {
      for (const levels of webSdrLines(new Uint8Array(data, 1), link.settings)) on.line(levels);
    }
  };
  return link;
}
