// The Web SDR's waterfall (#397): its lines, from what the Web SDR sends to the colors of a picture. Nothing here touches
// the page, so plain node tests it (tests/test_web_sdr_page.py), and the picture can run across or down.

// IMA ADPCM's step sizes. Each four bits are a sign and how many quarters of the step to move by; they also move the place
// in this table, by WEB_SDR_MOVES.
const WEB_SDR_STEPS = [
  7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130,
  143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796, 876, 963, 1060, 1166, 1282,
  1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871, 5358, 5894, 6484, 7132, 7845, 8630, 9493,
  10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623, 27086, 29794, 32767,
];
const WEB_SDR_MOVES = [-1, -1, -1, -1, 2, 4, 6, 8];
const WEB_SDR_PADDING = 10; // values before the first bin of a compressed line, for the decoder to settle on
const WEB_SDR_BINS = [16, 65536]; // in a line, the least and the most; OpenWebRX's own settings have 256 to 16384
const WEB_SDR_LINES = 20; // in a message, at most; a starved server sent three

// A waterfall message's lines, each with a level in dB for every bin, lowest frequency first. `data` is the message after
// its type byte. Two lines can come in one, so it goes by the length of a line; what isn't whole lines gives none.
function webSdrLines(data, { fft_size: bins, fft_compression: compression }) {
  const lines = [];
  const [least, most] = WEB_SDR_BINS;
  if (!Number.isInteger(bins) || bins < least || bins > most) return lines;
  const length = compression === "adpcm" ? (bins + WEB_SDR_PADDING) / 2 : compression === "none" ? bins * 4 : 0;
  if (!length || !Number.isInteger(length) || data.length % length || data.length > WEB_SDR_LINES * length) return lines;
  for (let at = 0; at < data.length; at += length) {
    const line = data.slice(at, at + length); // a copy, since a number of four bytes can't start just anywhere
    lines.push(compression === "none" ? new Float32Array(line.buffer) : webSdrUnpack(line));
  }
  return lines;
}

// Four bits of compressed data, which move `state`, { value, place }, to the next value. A line and the audio
// (js/web-sdr-sound.js) are the same code.
function webSdrDecode(state, code) {
  const step = WEB_SDR_STEPS[state.place];
  const move = (step >> 3) + (code & 4 ? step : 0) + (code & 2 ? step >> 1 : 0) + (code & 1 ? step >> 2 : 0);
  state.value = Math.max(-32768, Math.min(32767, code & 8 ? state.value - move : state.value + move));
  state.place = Math.max(0, Math.min(WEB_SDR_STEPS.length - 1, state.place + WEB_SDR_MOVES[code & 7]));
  return state.value;
}

// One compressed line. Each starts from nothing, so none needs the one before.
function webSdrUnpack(line) {
  const levels = new Float32Array(line.length * 2 - WEB_SDR_PADDING);
  const state = { value: 0, place: 0 };
  for (let at = 0; at < line.length * 2; at += 1) {
    const level = webSdrDecode(state, at % 2 ? line[at >> 1] >> 4 : line[at >> 1] & 15) / 100; // the low half comes first
    if (at >= WEB_SDR_PADDING) levels[at - WEB_SDR_PADDING] = level;
  }
  return levels;
}

// The strongest of the bins each of `across` pixels covers: in an average, a narrow signal would disappear.
function webSdrStrongest(levels, across) {
  const found = new Float32Array(across);
  for (let pixel = 0; pixel < across; pixel += 1) {
    const from = Math.floor((pixel * levels.length) / across);
    const to = Math.max(from + 1, Math.floor(((pixel + 1) * levels.length) / across));
    let most = levels[from];
    for (let bin = from + 1; bin < to; bin += 1) if (levels[bin] > most) most = levels[bin];
    found[pixel] = most;
  }
  return found;
}

// From the lowest level to the highest: how far along, then red, green and blue. The noise is at WEB_SDR_NOISE_AT: blue enough to
// be seen, and far enough below the light blue that a weak signal stands out.
const WEB_SDR_SHADES = [[0, 4, 6, 18], [0.35, 18, 52, 122], [0.5, 30, 150, 200], [0.7, 240, 210, 80], [1, 255, 250, 235]];
const WEB_SDR_NOISE_AT = 0.35;
const WEB_SDR_NOISE_PART = 1 / 4; // of a line's pixels are no stronger than its noise, also where most of the band is busy
const WEB_SDR_REACH = 30; // dB from the noise to the brightest color at the least, or the noise itself would flicker
const WEB_SDR_LEVELS = { min: -88, max: -20 }; // OpenWebRX's own, for a Web SDR that names none

// 256 colors, each as the four bytes of a pixel in one number, as a picture's data has them: red is the lowest.
const WEB_SDR_COLORS = Uint32Array.from({ length: 256 }, (_, shade) => {
  const at = shade / 255;
  const next = Math.max(1, WEB_SDR_SHADES.findIndex(([end]) => end >= at));
  const [from, to] = [WEB_SDR_SHADES[next - 1], WEB_SDR_SHADES[next]];
  const along = (at - from[0]) / (to[0] - from[0]);
  const [red, green, blue] = [1, 2, 3].map((part) => Math.round(from[part] + (to[part] - from[part]) * along));
  return ((255 << 24) | (blue << 16) | (green << 8) | red) >>> 0;
});

// A line as the colors of `across` pixels. The brightest is where the Web SDR's owner has set it, but the darkest goes by the
// noise: the owner's own page can have other colors, in which noise at the very bottom is easy to see. In ours it was black.
function webSdrColors(levels, across, { waterfall_levels: set }) {
  const { max } = Number.isFinite(set?.min) && Number.isFinite(set.max) && set.max > set.min ? set : WEB_SDR_LEVELS;
  const strongest = webSdrStrongest(levels, across);
  const noise = strongest.slice().sort()[Math.floor((across - 1) * WEB_SDR_NOISE_PART)];
  const scale = (255 * (1 - WEB_SDR_NOISE_AT)) / Math.max(WEB_SDR_REACH, max - noise);
  const shade = (level) => Math.max(0, Math.min(255, Math.round(255 * WEB_SDR_NOISE_AT + (level - noise) * scale))) || 0;
  return Uint32Array.from(strongest, (level) => WEB_SDR_COLORS[shade(level)]);
}
