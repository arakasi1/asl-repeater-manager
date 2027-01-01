// The browser's sound for a Web SDR (#400): the one script that touches it, behind the small interface that js/web-sdr-listen.js
// uses and a test replaces.
//
// Each message's samples become a sound of their own that the browser is told to start where the last one ends, a moment ahead
// (js/web-sdr-sound.js). The browser then plays them without the page, so a busy page leaves no gap. An AudioWorklet would do
// the same, but browsers give one only to a page on HTTPS or localhost, and many dashboards are opened over plain HTTP on a
// local network.
//
// Sound that begins or ends in the middle of a wave clicks, so a stretch of it fades in and out. Nobody knows that a message is
// the last one until nothing has followed it. So its last moment is planned twice: fading out, in case nothing follows, and
// as it came, at the start of the next message, which then calls off the other. Changing a fade that is already planned would be
// simpler, but WebKit then left the sound out (tried on 2027-01-01).

const WEB_SDR_FADE = 0.008; // s
const WEB_SDR_GLIDE = 0.005; // s, of which it takes a few to get from one volume to another
const WEB_SDR_IDLE = 500; // ms from Stop until the browser lets go of the sound card: someone may click again at once

//   open()          someone clicked to listen: the browser lets a page play only after that, and only if this is called at once
//   runs            whether the browser plays. Not from the moment the page lets go of the card: the browser says so a little
//                   later, which would otherwise look as if it had stopped the sound itself
//   play(samples)   what follows, at WEB_SDR_RATE
//   silence()       ends all that plays or waits, at once. rest() does too, and nothing more is to come until open()
//   volume(part)    from 0 to 1, and 0 is silence
//   close()         for good
// `changed()` is told when `runs` may be another, for whatever reason.
function webSdrPlayer(changed) {
  let context = null;
  let level = null; // the volume's own gain
  let part = 1;
  let buffer = null;
  let edge = null; // the gain that ends all that is planned
  let last = null; // the last moment of what is planned: its samples as they came, and the fading sound made of them
  let idle = null; // the timer until the card is let go of
  let left = null; // the last time it was, until it is back: a token
  const playing = new Set();

  const plan = (samples, at) => {
    const filled = context.createBuffer(1, samples.length, context.sampleRate);
    filled.copyToChannel(samples, 0);
    const sound = context.createBufferSource();
    sound.buffer = filled; // in this order: Firefox plays what was in it at this moment
    sound.connect(edge);
    playing.add(sound);
    sound.onended = () => playing.delete(sound);
    sound.start(at);
    return sound;
  };

  const player = {
    get runs() { return !left && context?.state === "running"; },
    open() {
      clearTimeout(idle);
      if (!context) {
        const Context = window.AudioContext || window.webkitAudioContext;
        if (!Context) return;
        try {
          context = new Context();
        } catch {
          return; // it has no more of them, or no sound card
        }
        context.addEventListener("statechange", changed);
        level = context.createGain();
        level.gain.value = part ** 2; // squared, since half of that sounds like half as loud
        level.connect(context.destination);
        buffer = webSdrBuffer(context.sampleRate);
      }
      if (player.runs) return;
      const from = left;
      context.resume().then(() => {
        if (left !== from) return; // it was let go of again
        left = null;
        changed();
      }).catch(() => {}); // refused: then it just doesn't run
    },
    volume(to) {
      part = to;
      level?.gain.setTargetAtTime(part ** 2, context.currentTime, WEB_SDR_GLIDE);
    },
    play(samples) {
      if (!player.runs) return;
      const next = buffer(samples, context.currentTime);
      if (!next) return;
      const fade = Math.round(WEB_SDR_FADE * context.sampleRate);
      let { samples: all, at } = next;
      if (next.joined && last) {
        last.sound.stop();
        all = new Float32Array(last.samples.length + next.samples.length);
        all.set(last.samples);
        all.set(next.samples, last.samples.length);
        at -= last.samples.length / context.sampleRate;
      } else {
        if (!edge) {
          edge = context.createGain();
          edge.connect(level);
        }
        all = all.map((sample, index) => sample * Math.min(1, index / fade));
      }
      const rest = Math.max(0, all.length - fade);
      if (rest) plan(all.subarray(0, rest), at);
      const end = all.slice(rest);
      last = end.length ? { samples: end, sound: plan(end.map((sample, index) => sample * (1 - (index + 1) / end.length)), at + rest / context.sampleRate) } : null;
    },
    silence() {
      if (!context) return;
      const now = context.currentTime;
      edge?.gain.setValueAtTime(1, now);
      edge?.gain.linearRampToValueAtTime(0, now + WEB_SDR_FADE);
      for (const sound of playing) sound.stop(now + WEB_SDR_FADE);
      edge = last = null;
      buffer = webSdrBuffer(context.sampleRate);
    },
    rest() {
      player.silence();
      clearTimeout(idle);
      if (!context) return;
      idle = setTimeout(() => {
        left = {};
        context.suspend().catch(() => {});
      }, WEB_SDR_IDLE);
    },
    close() {
      clearTimeout(idle);
      context?.removeEventListener("statechange", changed);
      context?.close().catch(() => {});
      context = level = buffer = edge = last = left = null;
      playing.clear();
    },
  };
  return player;
}
