// The modes that a Web SDR can be listened to in (#401): those of the dock's menu and of the site's own bookmarks. Nothing here
// touches the page. Loaded before js/web-sdr-listen.js.

// What the Web SDR calls it, its name here, its filter in Hz to each side of the frequency, and whether the squelch works in it:
// a digital mode plays on when it is closed. The filters are OpenWebRX's own, so that a frequency is what it is on the Web SDR's
// page. In CW that is 800 Hz below the signal.
const WEB_SDR_MODES = [
  { key: "nfm", name: "FM", low: -4000, high: 4000, squelched: true },
  { key: "am", name: "AM", low: -4000, high: 4000, squelched: true },
  { key: "usb", name: "USB", low: 150, high: 2750, squelched: true },
  { key: "lsb", name: "LSB", low: -2750, high: -150, squelched: true },
  { key: "cw", name: "CW", low: 700, high: 900, squelched: true },
  { key: "dmr", name: "DMR", low: -6250, high: 6250, squelched: false },
  { key: "ysf", name: "YSF", low: -6250, high: 6250, squelched: false },
  { key: "dstar", name: "D-STAR", low: -3250, high: 3250, squelched: false },
  { key: "nxdn", name: "NXDN", low: -3250, high: 3250, squelched: false },
  { key: "p25", name: "P25", low: -6250, high: 6250, squelched: false },
  { key: "m17", name: "M17", low: -6250, high: 6250, squelched: false },
];
const [WEB_SDR_FM] = WEB_SDR_MODES;

// Modes whose sound the page can't play, since a Web SDR sends it in another kind of message, at a higher rate and mostly in
// stereo. Its list of modes doesn't say so, so this goes by what it calls them. The first three were seen to on a real one
// (`tools/openwebrx.sh ask PORT sounds`). The others are so by how its program has them, and say nothing without a signal.
const WEB_SDR_WIDE = new Set(["wfm", "bcfm", "iq", "drm", "dab", "hdr"]);

// Whether a mode can be listened to on this connection: the page can play it, and the Web SDR has it, by what it said of itself.
// As long as it hasn't, each counts as there.
function webSdrHasMode(link, key) {
  return !WEB_SDR_WIDE.has(key) && (!link?.modes || link.modes.includes(key));
}

// And why not, with what the mode is called.
function webSdrLacks(key, name) {
  return WEB_SDR_WIDE.has(key) ? `This page can't play ${name}` : `The Web SDR has no ${name}`;
}
