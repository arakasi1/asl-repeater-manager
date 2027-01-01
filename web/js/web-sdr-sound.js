// A Web SDR's audio (#400), from what it sends to what a sound card takes: decoded, brought to the card's rate, and laid end
// to end a moment ahead. Nothing here touches the page or the browser's sound, which js/web-sdr-player.js has, so plain node
// tests it (tests/test_web_sdr_listening.py). Loaded after js/web-sdr-lines.js.

const WEB_SDR_RATE = 12_000; // samples a second, which the page asks for (js/web-sdr-listen.js)
const WEB_SDR_SOUND_MOST = 100_000; // bytes in a message: 4 s uncompressed, where a real one sends a sixteenth of a second
const WEB_SDR_BLOCK = 1001; // bytes of compressed audio from one SYNC to the next
const WEB_SDR_SYNC = 0x53594e43; // the letters SYNC, as one number

// Decodes one connection's audio. Messages are cut anywhere, and after a closed squelch the audio carries on in the middle of
// a block, so everything that comes has to go through here, also what nobody is to hear.
//   hear(data, compression)   a message after its type byte, as samples from -1 to 1
function webSdrSound() {
  const state = { value: 0, place: 0 };
  let left = 0; // bytes of audio until the next SYNC, and none before the first
  let last = 0; // the last four bytes
  let after = null; // those that follow a SYNC, while they come: the state to go on from
  return {
    hear(data, compression) {
      if (data.length > WEB_SDR_SOUND_MOST) return new Float32Array(0);
      if (compression === "none") {
        const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
        return Float32Array.from({ length: data.length >> 1 }, (_, at) => view.getInt16(2 * at, true) / 32768);
      }
      if (compression !== "adpcm") return new Float32Array(0);
      const samples = new Float32Array(2 * data.length);
      let count = 0;
      for (const byte of data) {
        if (after) {
          after.push(byte);
          if (after.length < 4) continue;
          const [place, value] = new Int16Array(new Uint8Array(after).buffer);
          Object.assign(state, { place: Math.max(0, Math.min(WEB_SDR_STEPS.length - 1, place)), value });
          [after, last, left] = [null, 0, WEB_SDR_BLOCK];
          continue;
        }
        last = (last << 8) | byte;
        if (last === WEB_SDR_SYNC) { // also inside a block: then it had lost its place
          after = [];
        } else if (left) {
          left -= 1;
          samples[count] = webSdrDecode(state, byte & 15) / 32768; // the low half comes first
          samples[count + 1] = webSdrDecode(state, byte >> 4) / 32768;
          count += 2;
        }
      }
      return samples.subarray(0, count);
    },
  };
}

const WEB_SDR_TAPS = 12; // samples to each side that one of the card's is made from
const WEB_SDR_PASSES = 5400; // Hz: of what a Web SDR sends in any mode, and little of the mirror image above half its rate
const WEB_SDR_FINE = 512; // places between two samples that their weights are worked out for

// Brings samples from one rate to another, over as many messages as come: each call takes some and gives those it can make so
// far. `faster` is how much faster than the two rates say, for a sound card whose clock is off.
function webSdrStretch(from, to) {
  const [taps, fine] = [WEB_SDR_TAPS, WEB_SDR_FINE]; // within reach: they are read a million times a second
  const cut = (2 * Math.min(WEB_SDR_PASSES, 0.45 * to)) / from;
  const weights = Float32Array.from({ length: taps * fine + 1 }, (_, index) => {
    const away = index / fine;
    const turn = Math.PI * cut * away;
    return (turn ? Math.sin(turn) / turn : 1) * (0.5 + 0.5 * Math.cos((Math.PI * away) / taps));
  });
  const held = 2 * taps; // samples kept from one call to the next
  let before = new Float32Array(held);
  let place = taps; // of the next one to make, in samples of `before` and what follows
  return (samples, faster = 1) => {
    const all = new Float32Array(held + samples.length);
    all.set(before);
    all.set(samples, held);
    const step = (from / to) * faster;
    const end = all.length - taps;
    const made = new Float32Array(Math.max(0, Math.ceil((end - place) / step) + 1));
    let count = 0;
    for (; place < end; place += step) {
      const middle = Math.floor(place);
      const off = Math.round((place - middle) * fine);
      let [sum, whole] = [0, 0];
      // Outward from the place, the weights of the samples before it and of those after it.
      for (let at = middle, left = off, right = fine - off; at > middle - taps; at -= 1, left += fine, right += fine) {
        sum += weights[left] * all[at] + weights[right] * all[2 * middle + 1 - at];
        whole += weights[left] + weights[right];
      }
      made[count] = sum / whole;
      count += 1;
    }
    before = all.slice(samples.length);
    place -= samples.length;
    return made.subarray(0, count);
  };
}

const WEB_SDR_LEAD = 0.4; // s from a message's coming to its sound: what the network, or a busy page, may be late by
const WEB_SDR_LEAD_MORE = 0.2; // s to add each time that wasn't enough, and the most it gets to
const WEB_SDR_LEAD_WIDEST = 1;
const WEB_SDR_LATE = 0.5; // s without sound that are put down to lateness; where nobody talks it is longer
const WEB_SDR_LEAD_OVER = 0.7; // s: with so much more waiting, the newest is left out until there is no more than wanted
const WEB_SDR_LEAD_LEAST = 0.01; // s: with less, it is too late to go on without a gap
const WEB_SDR_STEADY = 0.02; // of each message's lead that counts for the average: it changes within 3 s or so
const WEB_SDR_PULL = 0.02; // of a second's error in the lead, made up for in each second
const WEB_SDR_FASTER = 0.005; // at most, which nobody hears

// Lays one connection's audio end to end for a sound card that takes `rate` samples a second. The card's clock is never quite
// the Web SDR's, so over hours the sound would fall behind or run out: it is played a little faster or slower to stay as far
// ahead. Returns what takes each message's samples with the card's time, and gives
//   { samples, at, joined }   the card's samples, when they begin, and whether they follow right on the last ones
// or null for what is left out.
function webSdrBuffer(rate) {
  let stretch = null;
  let end = 0; // where what it has given ends, in the card's samples
  let wanted = WEB_SDR_LEAD;
  let usual = 0; // the average lead
  let late = false; // there is too much
  return (samples, now) => {
    const lead = end / rate - now;
    const goes = lead > WEB_SDR_LEAD_LEAST;
    late = goes && lead > wanted + (late ? 0 : WEB_SDR_LEAD_OVER);
    if (late) {
      stretch = null; // what comes after follows on in time, but isn't the same sound any more
      return null;
    }
    const joined = goes && Boolean(stretch);
    if (joined) {
      usual += (lead - usual) * WEB_SDR_STEADY;
    } else {
      if (!goes) {
        if (end && lead > -WEB_SDR_LATE) wanted = Math.min(WEB_SDR_LEAD_WIDEST, wanted + WEB_SDR_LEAD_MORE);
        end = Math.ceil((now + wanted) * rate);
      }
      stretch = webSdrStretch(WEB_SDR_RATE, rate);
      usual = wanted;
    }
    const error = (usual - wanted) * WEB_SDR_PULL;
    const made = stretch(samples, 1 + Math.max(-WEB_SDR_FASTER, Math.min(WEB_SDR_FASTER, error)));
    const at = end / rate;
    end += made.length;
    return { samples: made, at, joined };
  };
}
