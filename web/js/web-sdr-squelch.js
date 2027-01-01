// The squelch of a Web SDR (#401). Auto keeps it WEB_SDR_MARGIN above the noise beside the channel, so that whoever talks on
// the channel can't raise it: set by the channel's own level, it would shut them out. By hand it stays where it is put.
//
// The noise comes from the waterfall, and what is learned there goes for every frequency. So a click has its squelch at once,
// from the lines before it. The waterfall and the squelch are on different scales. Both come of the same samples, and this was
// tried against a real one's own meter: 70 dB that it takes off the waterfall, what a transform of so many bins gathers through
// a Hamming window, and the filter's width (tests/web_sdr/README.md).
//
// Nothing here touches the page (tests/test_web_sdr_squelch.py). Loaded before js/web-sdr-listen.js.

const WEB_SDR_OPEN = -150; // dB: a squelch that lets everything through
const WEB_SDR_CLOSED = 100; // dB: nothing gets that high
const WEB_SDR_MARGIN = 10; // dB from the noise to Auto's level
const WEB_SDR_DRIFT = 0.5; // dB that the noise moves before Auto follows, or it would tell the Web SDR of every line
const WEB_SDR_BESIDE = 100_000; // Hz to each side of the frequency in which the noise is looked for
const WEB_SDR_CLEAR = 8000; // Hz beyond the channel's filter that are left out: a voice in FM is wider than that
const WEB_SDR_PIECE = 4000; // Hz that are averaged before the quiet ones are picked, or single low bins would be
const WEB_SDR_QUIET = 1 / 4; // of the pieces. Neighbors can be busy in all the others
const WEB_SDR_RECENT = 3000; // ms of lines that count
const WEB_SDR_ENOUGH = 3; // lines to go by at the least
const WEB_SDR_KEPT = 100; // lines at most, however fast they come
const WEB_SDR_WINDOW = 0.3974; // a Hamming window's mean square

// A line as the power in each WEB_SDR_PIECE of the band: for one Hz, and on the squelch's scale.
function webSdrPowers(levels, { low, high }) {
  const count = Math.max(1, Math.min(levels.length, Math.round((high - low) / WEB_SDR_PIECE)));
  const scale = 10 ** (70 / 10) / (levels.length * WEB_SDR_WINDOW * (high - low));
  const start = (piece) => Math.floor((piece * levels.length) / count);
  return Float64Array.from({ length: count }, (_, piece) => {
    let sum = 0; // of powers: an average of dB comes out too low
    for (let bin = start(piece); bin < start(piece + 1); bin += 1) sum += 10 ** (levels[bin] / 10);
    return (sum / (start(piece + 1) - start(piece))) * scale;
  });
}

// The noise in a channel's filter, in dB, by the quiet pieces beside it in `lines` (webSdrPowers), or null where there are none.
function webSdrNoise(lines, band, frequency, { low, high }) {
  const count = lines[0].length;
  const wide = (band.high - band.low) / count;
  const near = [];
  const beside = [];
  const first = Math.max(0, Math.floor((frequency - WEB_SDR_BESIDE - band.low) / wide));
  const last = Math.min(count - 1, Math.floor((frequency + WEB_SDR_BESIDE - band.low) / wide));
  for (let piece = first; piece <= last; piece += 1) {
    // Over time first: of single lines the quiet pieces would be those that happen to be low.
    const power = lines.reduce((sum, line) => sum + line[piece], 0) / lines.length;
    if (!(power > 0 && power < Infinity)) continue;
    const from = band.low + piece * wide - frequency;
    near.push(power);
    if (from + wide <= low - WEB_SDR_CLEAR || from >= high + WEB_SDR_CLEAR) beside.push(power);
  }
  const all = (beside.length ? beside : near).sort((a, b) => a - b); // in a band as narrow as a channel there is nothing beside it
  const quiet = all.slice(0, Math.ceil(all.length * WEB_SDR_QUIET));
  return quiet.length ? 10 * Math.log10((quiet.reduce((sum, power) => sum + power, 0) / quiet.length) * (high - low)) : null;
}

// One page's squelch:
//   auto, level      whether it sets itself, and where it is in dB, or null while Auto has nothing to go by
//   line(levels, band)   a line of the waterfall
//   forget()         what comes from now on is another band's
//   aim(band, frequency, mode, anew)   has Auto follow the noise there, or with `anew` go by nothing from before, and says
//                    whether the level has changed
//   by(level)        someone sets it by hand, or with null gives it back to Auto, which the next aim() sets
function webSdrSquelch(clock) {
  let lines = []; // { at, powers }, the newest last
  const squelch = {
    auto: true,
    level: null,
    line(levels, band) {
      const at = clock.now();
      const powers = webSdrPowers(levels, band);
      // The absolute value, since a computer's clock can be set back.
      lines = lines.filter((line) => Math.abs(at - line.at) <= WEB_SDR_RECENT && line.powers.length === powers.length).slice(1 - WEB_SDR_KEPT);
      lines.push({ at, powers });
    },
    forget() { lines = []; },
    aim(band, frequency, mode, anew = false) {
      if (!squelch.auto) return false;
      const before = squelch.level;
      if (anew) squelch.level = null;
      const recent = lines.filter(({ at }) => Math.abs(clock.now() - at) <= WEB_SDR_RECENT).map(({ powers }) => powers);
      const noise = recent.length >= WEB_SDR_ENOUGH ? webSdrNoise(recent, band, frequency, mode) : null;
      if (noise !== null && (squelch.level === null || Math.abs(noise + WEB_SDR_MARGIN - squelch.level) >= WEB_SDR_DRIFT)) {
        squelch.level = Math.max(WEB_SDR_OPEN, Math.min(WEB_SDR_CLOSED, Math.round((noise + WEB_SDR_MARGIN) * 10) / 10));
      }
      return squelch.level !== before;
    },
    by(level) {
      squelch.auto = level === null;
      squelch.level = level;
    },
  };
  return squelch;
}
