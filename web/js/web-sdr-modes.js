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

// Whether the Web SDR on this connection has a mode, by what it said of itself. As long as it hasn't, each counts as there.
function webSdrHasMode(link, key) {
  return !link?.modes || link.modes.includes(key);
}
