// The band a Web SDR shows (#397): its settings, its name and range, and where a frequency goes on it. Places are from 0 at
// the band's low end to 1 at its high end, so they fit a picture that runs across or down. Frequencies are whole Hz.
// Nothing here touches the page, so plain node tests it (tests/test_web_sdr_page.py).
//
// A Web SDR is somebody else's program. Nothing it sends may hang the page, throw in it or flood it, so every number, text
// and list of its own that the page goes by is checked where it comes in, here and in the other scripts.

const WEB_SDR_MOST = { text: 80, settings: 500 }; // characters of a name that is shown; settings that are kept
const WEB_SDR_CENTER = 1e12; // Hz: a center is below this, with converters and all
const WEB_SDR_RATES = [1000, 1e10]; // Hz: the least and the most of a band that a radio shows

// Text from a Web SDR, no longer than a name can be, and "" for what is neither text nor a number. An object can't even be
// made into text safely: String({ toString: 1 }) throws.
function webSdrText(value, most = WEB_SDR_MOST.text) {
  return typeof value === "string" ? value.slice(0, most) : Number.isFinite(value) ? String(value) : "";
}

// Adds what came to the settings so far. They come in parts and in any order; a null takes one away.
function webSdrMerge(settings, part) {
  let count = Object.keys(settings).length;
  for (const [name, value] of Object.entries(part)) {
    if (value === null) delete settings[name];
    else if (Object.hasOwn(settings, name) || (count += 1) <= WEB_SDR_MOST.settings) settings[name] = value;
  }
}

// What the settings and the list of names add up to, or null while there is no band. The name can come after the band.
function webSdrBand({ sdr_id: radio, profile_id: profile, center_freq: center, samp_rate: rate }, profiles) {
  const [least, most] = WEB_SDR_RATES;
  if (!(Number.isFinite(center) && center > 0 && center < WEB_SDR_CENTER && Number.isFinite(rate) && rate >= least && rate <= most)) return null;
  const id = `${webSdrText(radio, Infinity)}|${webSdrText(profile, Infinity)}`;
  return { name: webSdrText(profiles.find((one) => one?.id === id)?.name).trim(), low: Math.round(center - rate / 2), high: Math.round(center + rate / 2) };
}

function webSdrPlace({ low, high }, frequency) {
  return (frequency - low) / (high - low);
}

function webSdrWithin({ low, high }, frequency) {
  return frequency >= low && frequency <= high;
}

const WEB_SDR_STEP_HZ = 5000; // where nothing is marked, a frequency is a multiple of this

// The nearest frequency to one that lies in the band and that someone may have meant: the nearest 5 kHz.
function webSdrRound(band, frequency) {
  const least = Math.ceil(band.low / WEB_SDR_STEP_HZ);
  const most = Math.floor(band.high / WEB_SDR_STEP_HZ);
  if (least > most) return Math.round(Math.max(band.low, Math.min(band.high, frequency)));
  return Math.max(least, Math.min(most, Math.round(frequency / WEB_SDR_STEP_HZ))) * WEB_SDR_STEP_HZ;
}

// What someone who points `at` so many pixels along a picture of the band, `size` long, means: { frequency, place }, where
// `place` is the one of `places` (webSdrPlaced) that is no more than `near` pixels away, or null.
function webSdrAim(band, size, at, places, near) {
  const hertz = (band.high - band.low) / size;
  const frequency = band.low + at * hertz;
  const off = (place) => Math.abs(place.frequency - frequency);
  const place = places.filter((one) => webSdrWithin(band, one.frequency)).reduce((best, one) => (best && off(best) <= off(one) ? best : one), null);
  if (place && off(place) <= near * hertz * (1 + 1e-9)) return { frequency: place.frequency, place };
  return { frequency: webSdrRound(band, frequency), place: null };
}

// The next frequency up (`way` 1) or down (-1) from one, by 5 kHz, or the next of `places` where one comes before that.
function webSdrNudge(band, frequency, way, places) {
  const next = webSdrRound(band, (way > 0 ? Math.floor(frequency / WEB_SDR_STEP_HZ) + 1 : Math.ceil(frequency / WEB_SDR_STEP_HZ) - 1) * WEB_SDR_STEP_HZ);
  const between = places.filter((one) => webSdrWithin(band, one.frequency) && (one.frequency - frequency) * way > 0 && (next - one.frequency) * way >= 0);
  const place = between.reduce((best, one) => (best && (one.frequency - best.frequency) * way >= 0 ? best : one), null);
  return { frequency: place?.frequency ?? next, place };
}

// In MHz, with no more decimals than it takes to be right, but at least one: 145.7, 442.976.
function webSdrMegahertz(frequency) {
  return (frequency / 1e6).toFixed(3).replace(/0{1,2}$/, "");
}

// As people write a channel, with three decimals and more only where it has them: 147.300, 446.00625.
function webSdrChannel(frequency) {
  return (frequency / 1e6).toFixed(5).replace(/0{1,2}$/, "");
}

function webSdrRange({ low, high }) {
  return `${webSdrMegahertz(low)}–${webSdrMegahertz(high)} MHz`;
}

// A node's frequency from its text in nodes.ini, or null: the first number with a decimal point, so not the 2 of "2 m
// 146.940". The server tells admins of a node without one by the same rule (megahertz in asl_rm/web_sdr.py).
function webSdrFrequency(text) {
  const found = /[0-9]+\.[0-9]+/.exec(text ?? "");
  return found ? Math.round(Number(found[0]) * 1e6) : null;
}

// The nodes that have a frequency, one entry for each frequency with every name on it, lowest first.
function webSdrPlaced(nodes) {
  const found = new Map();
  for (const { name, frequency: text } of nodes) {
    const frequency = webSdrFrequency(text);
    if (frequency === null) continue;
    if (!found.has(frequency)) found.set(frequency, { frequency, names: [] });
    found.get(frequency).names.push(name);
  }
  return [...found.values()].sort((a, b) => a.frequency - b.frequency);
}

const WEB_SDR_TICK_ROOM = 100; // pixels from one number on the scale to the next, at least
const WEB_SDR_TICK_EDGE = 24; // and from the middle of one to the edge, so that none is cut off

// The scale's numbers for a band drawn `size` pixels long: every 1, 2 or 5 of something, as close as there is room for.
function webSdrTicks(band, size) {
  const least = ((band.high - band.low) * WEB_SDR_TICK_ROOM) / size;
  const ten = 10 ** Math.floor(Math.log10(least));
  const step = Math.max(1000, ten * [1, 2, 5, 10].find((times) => times * ten >= least));
  const decimals = Math.max(1, 6 - Math.floor(Math.log10(step)));
  const ticks = [];
  const first = Math.ceil(band.low / step);
  // Counted, and no more than there is room for: among very large numbers, adding a step changes nothing.
  const count = Math.min(Math.floor(band.high / step) - first + 1, size / WEB_SDR_TICK_ROOM + 1);
  for (let index = 0; index < count; index += 1) {
    const frequency = (first + index) * step;
    const at = webSdrPlace(band, frequency) * size;
    if (at >= WEB_SDR_TICK_EDGE && at <= size - WEB_SDR_TICK_EDGE) ticks.push({ frequency, text: (frequency / 1e6).toFixed(decimals) });
  }
  return ticks;
}

// Where names go along `size` pixels: each at its own place, or as near to it as leaves `gap` pixels between it and the next
// and none of it past an edge. Takes each name's place (`at`, its middle) and width, and gives its `left` and `width`, in
// the order given. Where there are more than fit, the widest ones are cut to the same width.
function webSdrSpread(names, size, gap) {
  const room = size - gap * (names.length - 1);
  let most = Infinity;
  // Names narrower than their share leave the rest of it to the others.
  let [left, count] = [room, names.length];
  if (names.reduce((sum, { width }) => sum + width, 0) > room) {
    for (const { width } of [...names].sort((a, b) => a.width - b.width)) {
      if (width > left / count) {
        most = left / count;
        break;
      }
      left -= width;
      count -= 1;
    }
  }
  // Names that would touch become one block, as far from each one's own place as from the others'.
  const blocks = [];
  for (const name of names.map(({ at, width }, index) => ({ index, at, width: Math.min(width, most) })).sort((a, b) => a.at - b.at)) {
    let block = { names: [name] };
    for (;;) {
      let [offset, wanted] = [0, 0];
      for (const one of block.names) {
        one.offset = offset;
        wanted += one.at - one.width / 2 - offset;
        offset += one.width + gap;
      }
      block.size = offset - gap;
      block.left = Math.max(0, Math.min(size - block.size, wanted / block.names.length));
      const before = blocks.at(-1);
      if (!before || before.left + before.size + gap <= block.left) break;
      block = { names: [...blocks.pop().names, ...block.names] };
    }
    blocks.push(block);
  }
  const places = [];
  for (const block of blocks) for (const { index, offset, width } of block.names) places[index] = { left: block.left + offset, width };
  return places;
}
