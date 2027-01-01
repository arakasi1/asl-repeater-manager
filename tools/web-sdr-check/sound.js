// Hears what a page would send to the speakers, for tools/web-sdr-check.sh, and keeps it from them, so that a check is silent.
// Everything that a page connects to an AudioContext's destination goes through a tap instead. The tap is an AudioWorklet, which
// misses nothing however busy the page is. Where a page isn't secure there is none, and a ScriptProcessor does it, which can.
//
//   await hears(context)            before the first page of a browser context, which has to be made with `bypassCSP`
//   await record(tab, seconds)      [{ rate, samples }, ...], one for each AudioContext the page has made, in order
//   listenTo({ rate, samples })     what is in it

async function hears(context) {
  const worklet = `registerProcessor("tap", class extends AudioWorkletProcessor {
    process([input]) { this.port.postMessage([currentTime, input[0] ? input[0].slice() : new Float32Array(128)]); return true; }
  });`;
  // As one of the dashboard's own scripts for Firefox and WebKit. Chromium asks the server for a worklet's, so it gets a blob.
  await context.route("**/js/check-tap.js", (route) => route.fulfill({ contentType: "text/javascript", body: worklet }));
  await context.addInitScript((code) => {
    const taps = window.soundTaps = [];
    const { connect } = AudioNode.prototype;
    const make = (audio) => {
      const tap = { audio, into: audio.createGain(), pieces: null };
      const mute = audio.createGain();
      mute.gain.value = 0;
      connect.call(tap.into, mute);
      connect.call(mute, audio.destination);
      const through = (node) => {
        connect.call(tap.into, node);
        connect.call(node, mute);
        tap.node = node; // or a browser may think that nobody wants it
      };
      if (audio.audioWorklet) {
        tap.ready = audio.audioWorklet.addModule("js/check-tap.js")
          .catch(() => audio.audioWorklet.addModule(URL.createObjectURL(new Blob([code], { type: "text/javascript" }))))
          .then(() => {
            through(new AudioWorkletNode(audio, "tap"));
            tap.node.port.onmessage = ({ data }) => tap.pieces?.push(data);
          });
      } else {
        through(audio.createScriptProcessor(4096, 1, 1));
        tap.node.onaudioprocess = ({ inputBuffer, playbackTime }) => tap.pieces?.push([playbackTime, inputBuffer.getChannelData(0).slice()]);
      }
      taps.push(tap);
      return tap;
    };
    AudioNode.prototype.connect = function tapped(to, ...rest) {
      if (!(to instanceof AudioDestinationNode)) return connect.call(this, to, ...rest);
      connect.call(this, (taps.find(({ audio }) => audio === to.context) ?? make(to.context)).into);
      return to;
    };
  }, worklet);
}

async function record(tab, seconds) {
  const found = await tab.evaluate(async (ms) => {
    const taps = window.soundTaps;
    await Promise.all(taps.map(({ ready }) => ready));
    const from = taps.map(({ audio }) => audio.currentTime);
    for (const tap of taps) tap.pieces = [];
    await new Promise((next) => { setTimeout(next, ms); });
    return taps.map((tap, index) => {
      const pieces = tap.pieces.filter(([time]) => time >= from[index]).map(([, samples]) => samples); // a busy page gets older ones late
      const all = new Float32Array(pieces.reduce((sum, { length }) => sum + length, 0));
      let at = 0;
      for (const piece of pieces) {
        all.set(piece, at);
        at += piece.length;
      }
      tap.pieces = null;
      const bytes = new Uint8Array(all.buffer);
      let text = "";
      for (let from = 0; from < bytes.length; from += 32_768) text += String.fromCharCode(...bytes.subarray(from, from + 32_768));
      return { rate: tap.audio.sampleRate, data: btoa(text) };
    });
  }, seconds * 1000);
  return found.map(({ rate, data }) => {
    const bytes = Buffer.from(data, "base64");
    return { rate, samples: new Float32Array(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength)) };
  });
}

// What was recorded:
//   seconds, loud   its length, and the strongest sample
//   tones           for each sixteenth of a second the pitch in Hz, or 0 where that isn't one steady tone
//   gaps            seconds in stretches of 2 ms or more without sound
//   click           the sharpest bend in it, as a part of the sharpest that a tone of 1300 Hz as loud as this has: above 1, its
//                   curve is broken somewhere
function listenTo({ rate, samples }) {
  const loud = samples.reduce((most, one) => Math.max(most, Math.abs(one)), 0);
  const tones = [];
  const part = Math.round(rate / 16);
  for (let from = 0; from + part <= samples.length; from += part) {
    const ups = []; // where it passes zero on its way up
    for (let at = from + 1; at < from + part; at += 1) if (samples[at - 1] < 0 && samples[at] >= 0) ups.push(at - samples[at] / (samples[at] - samples[at - 1]));
    const turns = ups.slice(1).map((at, index) => at - ups[index]);
    const even = turns.length > 10 && Math.max(...turns) - Math.min(...turns) < 0.05 * (turns[0] + 1);
    tones.push(even ? Math.round((rate * turns.length) / (ups.at(-1) - ups[0])) : 0);
  }
  let [gaps, quiet, sharpest] = [0, 0, 0];
  for (let at = 2; at < samples.length; at += 1) {
    quiet = Math.abs(samples[at]) < 1e-5 ? quiet + 1 : 0;
    if (quiet === Math.round(rate * 0.002)) gaps += quiet;
    else if (quiet > rate * 0.002) gaps += 1;
    sharpest = Math.max(sharpest, Math.abs(samples[at] - 2 * samples[at - 1] + samples[at - 2]));
  }
  return { seconds: samples.length / rate, loud, tones, gaps: gaps / rate, click: loud && sharpest / (loud * ((2 * Math.PI * 1300) / rate) ** 2) };
}

// How loud a tone is in it.
function strength({ rate, samples }, hertz) {
  let [cos, sin] = [0, 0];
  samples.forEach((sample, at) => {
    cos += sample * Math.cos((2 * Math.PI * hertz * at) / rate);
    sin += sample * Math.sin((2 * Math.PI * hertz * at) / rate);
  });
  return Math.hypot(cos, sin) / samples.length;
}
