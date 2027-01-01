// Many pages on one Web SDR, for test_web_sdr_letting_go.py: each page with its own dock (js/web-sdr-when.js) and random
// numbers, and a Web SDR that counts its viewers, has visitors of its own, and is a little late in everything, each
// connection by another amount.

const GREETING = "CLIENT DE SERVER server=openwebrx version=v1.2.135";
const LINE_MS = 10_000; // a real one sends nine lines a second, but one now and then does the same for the page
const BAND = { sdr_id: "vhf", profile_id: "2m", center_freq: 146_900_000, samp_rate: 2_400_000, fft_size: 64, fft_compression: "none" };

// Random numbers that are the same for the same seed (mulberry32).
function seeded(seed) {
  let at = seed;
  return () => {
    at = (at + 0x6D2B79F5) | 0;
    let mixed = Math.imul(at ^ (at >>> 15), 1 | at);
    mixed = (mixed + Math.imul(mixed ^ (mixed >>> 7), 61 | mixed)) ^ mixed;
    return ((mixed ^ (mixed >>> 14)) >>> 0) / 4294967296;
  };
}

// `pages` open within the first minute and stay for `seconds`. `visitors` is how many of the Web SDR's own want to be there:
// [[from second, how many], ...]. The dashboard's clock is `ahead` of the browsers' (ms), and each page is off by up to
// `off` more. Gives what each page said, [second, state], how many places were taken, [second, taken], and the seconds at
// which a visitor found no place.
function runCrowd(scope, clock, { places, pages, visitors = [], seconds, seed, ahead = null, off = 0 }) {
  const random = seeded(seed);
  const second = () => clock.now() / 1000;
  const viewers = new Set(); // each a function that sends to it
  let guests = 0;
  const taken = [];
  const refused = [];
  const count = () => {
    taken.push([second(), viewers.size + guests]);
    for (const send of viewers) send(JSON.stringify({ type: "clients", value: viewers.size + guests }));
  };

  const open = () => {
    const delay = 20 + 280 * random(); // ms, one way
    const socket = { send: () => clock.after(delay, greet), close: () => clock.after(delay + 30, leave) };
    let sent = 0; // messages arrive in the order they were sent
    const send = (data) => {
      sent = Math.max(sent, clock.now() + delay * (1 + random()));
      clock.after(sent - clock.now(), () => socket.onmessage({ data }));
    };
    const lines = () => {
      if (!viewers.has(send)) return;
      send(new Uint8Array(1 + 64 * 4).fill(1, 0, 1).buffer);
      clock.after(LINE_MS, lines);
    };
    const greet = () => {
      send(GREETING);
      if (viewers.size + guests >= places) {
        send(JSON.stringify({ type: "backoff", reason: "Too many clients" }));
        return;
      }
      viewers.add(send);
      send(JSON.stringify({ type: "config", value: { ...BAND, max_clients: places } }));
      count();
      clock.after(200 + 2000 * random(), lines);
    };
    const leave = () => {
      if (viewers.delete(send)) count();
    };
    clock.after(3 * delay, () => socket.onopen());
    return socket;
  };

  const said = [];
  for (let index = 0; index < pages; index += 1) {
    const mine = [];
    said.push(mine);
    const wrong = off * (2 * random() - 1);
    const when = scope.webSdrWhen((on) => scope.webSdrConnect("ws://sdr.example/ws/", on, { open, clock }), {
      state() { if (mine.at(-1)?.[1] !== when.state) mine.push([second(), when.state]); },
      band() {},
      line() {},
      radios() {},
    }, { clock, random, time: ahead === null ? null : () => clock.now() + ahead + wrong });
    clock.after(60_000 * random(), when.start);
  }
  for (const [from, wanted] of visitors) {
    clock.after(from * 1000, () => {
      for (; guests < wanted; guests += 1) {
        if (viewers.size + guests >= places) {
          refused.push(second());
          break;
        }
      }
      guests = Math.min(guests, wanted);
      count();
    });
  }
  clock.wait(seconds * 1000);
  return { said, taken, refused };
}

module.exports = { runCrowd };
