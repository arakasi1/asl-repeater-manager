// A connection to a Web SDR (#397): what it says and what it is told. The dock has one, and so will whatever else connects,
// so that no other script opens a socket to a Web SDR or can send it anything but what is allowed here.
//
// The Web SDR belongs to someone, and others are using it. Two of OpenWebRX's messages change the band for all of them,
// selectprofile and setfrequency, so they aren't among WEB_SDR_SENDS and never may be.
//
// Nothing here touches the page: a test gives webSdrConnect a socket and a clock of its own (tests/test_web_sdr_page.py).
// Loaded after js/web-sdr-lines.js, js/web-sdr-band.js and js/web-sdr-radio.js.

const WEB_SDR_HELLO = "SERVER DE CLIENT client=asl-repeater-manager type=receiver";
const WEB_SDR_SENDS = new Set(["connectionproperties", "dspcontrol", "setsdr"]); // each for this viewer alone
const WEB_SDR_BAND = ["sdr_id", "profile_id", "center_freq", "samp_rate"]; // the settings that say which band is shown
// A change of band comes in two parts, about 30 ms apart when tried. The second is waited for no longer than this, since
// there is none where only one thing changed.
const WEB_SDR_PART_MS = 300;
// ms for a second part that is known to be on its way, over a network that stood still.
const WEB_SDR_PART_LATE = 5000;
const WEB_SDR_LONGEST = 1_000_000; // characters in a text message; a long list of bookmarks has a fraction of that
const WEB_SDR_PROFILES = 500; // of a list of bands, at most
const WEB_SDR_OFFERS = 500; // of a list of modes, at most, and of what one of them needs
const WEB_SDR_OWN = 2000; // of its own bookmarks for a band, at most
const WEB_SDR_PLACES = 100_000; // viewers at once: more than any Web SDR has
// ms from one connection to the next, however often someone clicks: OpenWebRX+ bans an address for 12 hours after about five
// within a few seconds, and never at 2 seconds apart.
const WEB_SDR_APART = 2000;
const WEB_SDR_CLOCK = { now: () => Date.now(), after: (ms, act) => setTimeout(act, ms), cancel: (timer) => clearTimeout(timer) };

// The address of the socket of the Web SDR at `url`, which can be relative to the page's own (the demo's is).
function webSdrAddress(url, page) {
  const address = new URL("ws/", new URL(url, page));
  address.protocol = address.protocol === "https:" ? "wss:" : "ws:";
  return address.href;
}

// Connects, and says through `on` what comes of it:
//   band(band)     the band shown now (webSdrBand), or null from the first sign of a change until all of it is known
//   line(levels)   a waterfall line of that band (webSdrLines)
//   sound(data)    an audio message after its type byte, whatever the band is: webSdrSound loses its place without one (optional)
//   meter(level)   the level on the channel that is tuned, in dB on the squelch's scale; four times a second once sound was started,
//                  also while nobody is heard (optional)
//   metadata(value)   what it says of a digital call on that channel, unchecked: for webSdrCalls (optional)
//   modes()        `modes` is known, or another (optional)
//   radios()       `radios` is another list (optional)
//   radioless()    the Web SDR has no radio that works; it stays connected, and a band follows once one does (optional)
//   reached()      `reached` is another (optional)
//   places()       `places` can be another (optional)
//   bookmarks()    `bookmarks` is another (optional)
//   closed()       the connection has ended, or there never was one; not after close()
// Returns the connection, with `send` and `close`, and what is known of it so far:
//   settings, details, version   as they add up; the Web SDR's own of itself; its program's
//   radios, radio                webSdrRadios; the id of the one shown, "" while there is no band
//   places                       { taken, all }, this viewer's own included, or null while either isn't known
//   modes                        the keys of the modes it can play, or null until it has said which those are
//   offers                       all of its modes as they came, for js/web-sdr-bookmarks.js, or null
//   bookmarks                    its own for the band shown, as they came, or null until they have; one more than WEB_SDR_OWN
//                                where there are more than that
//   reached                      how far it got: "", then "open", then "greeted"
//   ended                        why it ended, "" while it hasn't or after close():
//     "barred"                   the browser won't even try, as with http:// from an https:// page
//     "unopened", "wordless"     nothing took the connection; something did, and closed it without OpenWebRX's greeting
//     "old"                      a program from before 1.2.0
//     "full", "banned"           refused, and told so; "refused" for any other reason
//     "lost"                     closed later, without a word; an address that has just been banned gets no other
function webSdrConnect(address, on, { open = (to) => new WebSocket(to), clock = WEB_SDR_CLOCK } = {}) {
  let profiles = [];
  let band = null;
  let taken = null; // places, by its own count
  let features = null; // what its program can do: the names
  let offers = null; // its modes, each with the features it needs
  let bookmarks = null; // its own, since the band last moved
  let change = null; // while the band changes: which parts have come, and the timer
  let radioless = false; // it said that it has no radio, and nothing of a band since
  let over = false;
  let socket = null;

  const link = {
    settings: {},
    details: {},
    version: "",
    radios: [],
    get radio() { return band ? webSdrText(link.settings.sdr_id, Infinity) : ""; },
    get places() {
      const all = link.settings.max_clients;
      return [taken, all].every((count) => Number.isInteger(count) && count >= 0 && count <= WEB_SDR_PLACES) ? { taken, all } : null;
    },
    modes: null,
    get offers() { return offers; },
    get bookmarks() { return band && bookmarks; },
    reached: "",
    ended: "",
    // Sends a message of one of the allowed types, and says whether it went: not before the greeting nor after the end.
    send(type, content = {}) {
      if (!WEB_SDR_SENDS.has(type)) throw new Error(`the page never sends a Web SDR "${type}"`);
      if (link.reached !== "greeted" || over) return false;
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

  const end = (why) => {
    if (over) return;
    link.ended = why;
    link.close();
    on.closed();
  };

  const reach = (how) => {
    link.reached = how;
    on.reached?.();
  };

  const tell = (next) => {
    if (JSON.stringify(next) === JSON.stringify(band)) return;
    band = next;
    on.band(band);
  };
  const settle = () => {
    clock.cancel(change?.timer);
    change = null;
    radioless = false;
    tell(webSdrBand(link.settings, profiles));
  };

  const configure = (part) => {
    const changed = WEB_SDR_BAND.some((name) => name in part && (part[name] ?? undefined) !== link.settings[name]);
    // A list follows each of these two, so the one between them is still the old band's.
    if (["center_freq", "samp_rate"].some((name) => name in part && (part[name] ?? undefined) !== link.settings[name])) bookmarks = null;
    webSdrMerge(link.settings, part);
    // After "no radio" the same settings mean that it is back.
    if (!changed && !change && !(radioless && WEB_SDR_BAND.some((name) => name in part))) return;
    change ??= { center: false, rest: false, late: false, timer: null };
    change.center ||= "center_freq" in part;
    change.rest ||= "samp_rate" in part || "profile_id" in part;
    // The first part has how far from the center a viewer starts, counted from the center before: where that is outside what
    // the radio shows, the new one is still to come. Between two bands that lie close together there is no such sign.
    const { samp_rate: rate } = link.settings;
    const { start_offset_freq: offset } = part;
    change.late ||= !("center_freq" in part) && Number.isFinite(offset) && Number.isFinite(rate) && Math.abs(offset) > rate / 2;
    if (change.center && change.rest) {
      settle();
      return;
    }
    tell(null);
    clock.cancel(change.timer);
    change.timer = clock.after(change.late ? WEB_SDR_PART_LATE : WEB_SDR_PART_MS, settle);
  };

  const offer = () => {
    const met = ({ requirements: needs }) => !Array.isArray(needs) || needs.slice(0, WEB_SDR_OFFERS).every((name) => features.has(name));
    link.modes = features && offers ? offers.filter((mode) => mode && met(mode)).map((mode) => webSdrText(mode.modulation)) : null;
    on.modes?.();
  };

  const greet = (text) => {
    if (!text.startsWith("CLIENT DE SERVER")) return;
    const [, version = "", major = 0, minor = 0] = /version=v?((\d+)\.(\d+)\S*)/.exec(text.slice(0, 200)) ?? [];
    link.version = version;
    if (Number(major) > 1 || (Number(major) === 1 && Number(minor) >= 2)) reach("greeted");
    else end("old"); // before 1.2.0 the audio is another, and nothing here was tried on it
  };

  const read = (text) => {
    let message;
    try {
      message = JSON.parse(text);
    } catch {
      return;
    }
    const { type, value, reason } = message ?? {};
    if (type === "profiles") {
      profiles = Array.isArray(value) ? value.slice(0, WEB_SDR_PROFILES) : [];
      link.radios = webSdrRadios(profiles);
      if (!change && !radioless) settle(); // the name can have changed
      on.radios?.();
    } else if (type === "clients") {
      taken = value;
      on.places?.();
    } else if (type === "smeter") { // a power, and not in dB
      if (Number.isFinite(value) && value > 0) on.meter?.(10 * Math.log10(value));
    } else if (type === "features") {
      features = new Set(Object.entries(value ?? {}).slice(0, WEB_SDR_OFFERS).filter(([, has]) => has === true).map(([name]) => name));
      offer();
    } else if (type === "modes") {
      offers = Array.isArray(value) ? value.slice(0, WEB_SDR_OFFERS) : null;
      offer();
    } else if (type === "bookmarks") {
      bookmarks = Array.isArray(value) ? value.slice(0, WEB_SDR_OWN + 1) : null;
      on.bookmarks?.();
    } else if (type === "sdr_error") {
      clock.cancel(change?.timer);
      change = null;
      radioless = true;
      tell(null); // a real one has taken its settings away by now, and another may not
      on.radioless?.();
    } else if (type === "backoff") { // the one refusal there is, in words; it closes right after
      const words = webSdrText(reason);
      end(/banned/i.test(words) ? "banned" : /too many/i.test(words) ? "full" : "refused");
    } else if (value && typeof value === "object" && !Array.isArray(value)) {
      if (type === "config") configure(value);
      else if (type === "metadata") on.metadata?.(value);
      else if (type === "receiver_details") link.details = value;
    }
  };

  try {
    socket = open(address);
  } catch {
    clock.after(0, () => end("barred"));
    return link;
  }
  socket.binaryType = "arraybuffer";
  socket.onopen = () => {
    if (over) return;
    socket.send(WEB_SDR_HELLO);
    reach("open");
  };
  socket.onclose = () => end({ "": "unopened", open: "wordless", greeted: "lost" }[link.reached]);
  socket.onmessage = ({ data }) => {
    if (over || (typeof data === "string" && data.length > WEB_SDR_LONGEST)) return;
    if (link.reached !== "greeted") {
      if (typeof data === "string") greet(data);
    } else if (typeof data === "string") {
      read(data);
    } else if (data.byteLength) {
      const [type] = new Uint8Array(data, 0, 1);
      if (type === 1 && radioless) settle(); // a picture without a word about it: there is a radio again
      if (type === 2) on.sound?.(new Uint8Array(data, 1));
      else if (type === 1 && band) for (const levels of webSdrLines(new Uint8Array(data, 1), link.settings)) on.line(levels);
    }
  };
  return link;
}
