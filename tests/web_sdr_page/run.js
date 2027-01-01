// What test_web_sdr_page.py runs: the Web SDR's scripts that don't touch the page, in plain node. There is no page here and
// nothing in its place, so a script that reads one is an error.
//
// Reads { constants: [name, ...], calls: [[function, ...arguments], ...], links: [steps, ...], visits: [{ steps, ... }, ...],
// checks: [{ steps, ... }, ...] } as JSON, where { base64 } stands for bytes, and writes { constants: [each one's value, a pattern
// as its text], calls: [what each gave], links: [what each connection did], visits: [what each page did], checks: [what each tab
// did] }. A connection's steps, in order:
//   ["open"]              the socket opens
//   ["text", message]     a text message comes
//   ["binary", base64]    a binary one
//   ["wait", ms]          the clock goes on
//   ["send", type, ...]   the page sends something
//   ["close"]             the page closes it
//   ["lost"]              the other side does
//
// A visit is a page with a dock, over all its connections (js/web-sdr-when.js). The steps that come from the other side are
// for its newest connection, and it has these of its own:
//   ["start"], ["stop"]   the dock opens, or is hidden
//   ["try"]               someone clicks Try now
//   ["visible", yes]      the tab shows, or is hidden
//   ["pick", id]          someone picks a radio
//   ["touch"]             someone uses the page
//   ["listens", yes]      someone listens, or no longer does
//   ["sleep", ms]         the computer sleeps: the clock goes on, and what was to be done by then wasn't
//   ["frozen", ms]        the browser froze the page: what was to be done by then is done first of all now, late, and what came
//                         in the meantime is only read after it
//   ["ahead", ms]         the dashboard's clock is this much ahead of the browser's from now on
// And these, for listening (js/web-sdr-listen.js):
//   ["click", hertz, mode]  someone clicks a frequency; in FM, if no mode is given. { is: key } is one of the page's
//   ["listen"], ["hush"]  they press Listen, or Stop
//   ["mode", mode]        they pick another mode for what is tuned
//   ["squelch", level]    they move the squelch's slider, or press Auto: null
//   ["volume", part]      they move the slider, from 0 to 1
//   ["browser", does]     the browser "stops" the sound, "plays" it again, or "refuses" from now on to start any
//   ["back"]              they come back to the page
//   ["set clock", ms]     the computer's clock is set, forward or back, and nothing waits for longer or shorter
// Its `random` is used for every random number, and `radio` is the one the browser remembers. `ahead` is how far the
// dashboard's clock is ahead from the start; without it that isn't known, and there are no breaks.
//
// A check is an open Web SDR tab of the Admin page (js/web-sdr-check.js), over all its checks. It has these of its own:
//   ["check"]             someone presses Check
//   ["copy", radio]       someone asks for the Web SDR's own bookmarks (js/web-sdr-copy.js), of a radio if they picked one
//   ["leave"]             the tab is left
//   ["answers", yes]      the plain web request gets an answer, or fails
// Its `url` and `page` are the Web SDR's address and the page's.
//
// { ticks: [...] } is somebody at the checklist of the Web SDR's own bookmarks (runTicks).
//
// { crowds: [...] } is many pages on one Web SDR, which has its own part of this, crowd.js. { sounds: [{ compression, messages },
// ...] } is each connection's audio, decoded, { stretches } the same at a sound card's rate, and { buffers } hours of it. { players } is the
// browser's sound itself, started and stopped (runPlayer).

const fs = require("fs");
const path = require("path");
const vm = require("vm");
const { runCrowd } = require("./crowd.js");

const SCRIPTS = ["lines", "band", "link", "radio", "when", "check", "modes", "bookmarks", "copy", "squelch", "sound", "call", "listen", "player"].map((name) => `web/js/web-sdr-${name}.js`);

// What a browser has too, and no part of the page. `window` and the timers are js/web-sdr-player.js's, which runPlayer makes up.
const scope = vm.createContext({ URL, window: {} });
for (const name of SCRIPTS) {
  vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "..", name), "utf8"), scope, { filename: name });
}

// A mode as a step gives it: one of the page's own by { is: key }, or a whole one.
const ours = (mode) => (mode?.is ? vm.runInContext("WEB_SDR_MODES", scope).find(({ key }) => key === mode.is) : mode);
const bytes = (base64) => new Uint8Array(Buffer.from(base64, "base64"));
// Numbers that JSON has no word for come as text.
const plain = (value) => JSON.parse(JSON.stringify(value ?? null, (_key, one) => {
  if (ArrayBuffer.isView(one)) return Array.from(one);
  return typeof one === "number" && !Number.isFinite(one) ? String(one) : one;
}));

// A clock that goes on only when told, and does on the way what was asked of it, in order.
function madeUpClock() {
  const timers = new Map();
  let now = 0;
  let set = 0;
  let last = 0;
  return {
    now: () => now + set,
    set: (ms) => { set += ms; },
    after: (ms, act) => { timers.set(last += 1, { at: now + ms, act }); return last; },
    cancel: (timer) => timers.delete(timer),
    wait(ms) {
      const end = now + ms;
      for (;;) {
        let next = null;
        for (const one of timers) if (one[1].at <= end && !(next?.[1].at <= one[1].at)) next = one;
        if (!next) break;
        timers.delete(next[0]);
        now = Math.max(now, next[1].at);
        next[1].act();
      }
      now = end;
    },
    sleep(ms) {
      now += ms;
      for (const one of timers.values()) one.at += ms;
    },
    freeze(ms) {
      now += ms;
      const due = [...timers].filter(([, { at }]) => at <= now).sort(([, a], [, b]) => a.at - b.at);
      for (const [timer, { act }] of due) if (timers.delete(timer)) act();
    },
  };
}

function came(socket, step, given) {
  if (step === "open") socket.onopen();
  else if (step === "text") socket.onmessage({ data: typeof given[0] === "string" ? given[0] : JSON.stringify(given[0]) });
  else if (step === "binary") socket.onmessage({ data: bytes(given[0]).buffer });
  else if (step === "lost") socket.onclose();
  else return false;
  return true;
}

// A connection's log, in order: [what, ...]. "asked", "sent" and "hung up" are what reached the socket; the others are
// what the connection told the page.
function runLink(steps) {
  const log = [];
  const clock = madeUpClock();
  const socket = {
    send: (text) => log.push(["sent", text]),
    close: () => log.push(["hung up"]),
  };
  const open = (address) => {
    log.push(["asked", address]);
    if (steps[0]?.[0] === "barred") throw new Error("not from this page");
    return socket;
  };
  const link = scope.webSdrConnect("ws://sdr.example/ws/", {
    band: (band) => log.push(["band", plain(band)]),
    line: (levels) => log.push(["line", levels.length]),
    closed: () => log.push(["closed"]),
  }, { open, clock });
  for (const [step, ...given] of steps) {
    if (came(socket, step, given)) continue;
    if (step === "close") link.close();
    else if (step === "send") {
      try { log.push(["send", link.send(...given)]); } catch (error) { log.push(["refused", error.message]); }
    } else if (step === "wait") clock.wait(given[0]);
    else if (step !== "barred") throw new Error(`no step "${step}"`);
  }
  return { log, settings: link.settings, version: link.version, reached: link.reached, ended: link.ended, modes: link.modes };
}

// A visit's log: [when, what, ...], with the time in seconds. "connects" and "hangs up" are connections, "says" is the state
// and the words for it, "line" the first of those that came in a row, and "radio" what the switch has: the radios, the
// one picked, and the one that stopped working; "missed" is one that was picked and didn't come. "left" is a countdown's next second. "listen" is the state of listening and
// the words for it, "opens" and "silence" what the browser's sound was told, and "sound" each message that could be heard.
// "calls" is what shows of the digital calls that are on (js/web-sdr-call.js), a line for each, and "speaks" what a screen
// reader is told of them.
function runVisit({ steps, random = 0.5, radio = "", visible = true, ahead = null }) {
  const log = [];
  const clock = madeUpClock();
  const write = (...entry) => log.push([clock.now() / 1000, ...entry]);
  let socket = null;
  let listens = false;
  let said = "";
  let heard = JSON.stringify(["listen", "off", ""]);
  let calls = "[]";
  let spoken = "";
  // In place of the browser's sound. It starts a moment after it is asked to.
  let lets = true;
  let volume = 0;
  const player = {
    runs: false,
    open() {
      write("opens");
      clock.after(50, () => runs(lets));
    },
    volume: (part) => { volume = part; },
    play(samples) { if (player.runs && volume) write("sound", samples.length); },
    silence: () => write("silence"),
    rest: () => write("silence"),
  };
  const runs = (yes) => {
    if (yes === player.runs) return;
    player.runs = yes;
    listen.browser();
  };
  const open = () => {
    const mine = { send: (text) => write("sends", text), close: () => write("hangs up") };
    write("connects");
    socket = mine;
    return mine;
  };
  const when = scope.webSdrWhen((on) => scope.webSdrConnect("ws://sdr.example/ws/", on, { open, clock }), {
    state() {
      if (when.state !== said) write("says", said = when.state, when.words);
      if (when.left) write("left", when.left);
    },
    gone: () => listen.gone(),
    sound: (data) => listen.sound(data),
    meter: (level) => listen.meter(level),
    metadata: (value) => listen.metadata(value),
    // Each is drawn as the dock draws it, which mustn't fail whatever came.
    band(band) {
      listen.band(band);
      if (!band) return;
      scope.webSdrRange(band);
      scope.webSdrTicks(band, 1440);
      write("band", band.name);
    },
    line(levels) {
      scope.webSdrColors(levels, 100, when.link.settings);
      listen.line(levels);
      if (log.at(-1)[1] !== "line") write("line");
    },
    radios: () => {
      listen.radios();
      const now = ["radio", plain(when.radio.list.map(({ name }) => name)), when.radio.picked, when.radio.lost];
      if (JSON.stringify(log.findLast(([, what]) => what === "radio")?.slice(1)) !== JSON.stringify(now)) write(...now);
      if ((log.findLast(([, what]) => what === "missed")?.[2] ?? "") !== when.radio.missed) write("missed", when.radio.missed);
    },
  }, { radio, visible, clock, random: () => random, listening: () => listens || listen.active, time: ahead === null ? null : () => clock.now() + ahead });
  const listen = scope.webSdrListen(when, player, () => {
    const now = ["listen", listen.state, listen.words];
    if (JSON.stringify(now) !== heard) write(...now);
    heard = JSON.stringify(now);
    const on = listen.calls.map(({ whole }) => whole);
    if (JSON.stringify(on) !== calls) write("calls", on);
    calls = JSON.stringify(on);
    if (listen.spoken !== spoken) write("speaks", spoken = listen.spoken);
  }, { clock, volume: 0.5 });
  for (const [step, ...given] of steps) {
    if (came(socket, step, given)) continue;
    if (step === "click") listen.tune(given[0], ours(given[1]));
    else if (step === "mode") listen.mode(ours(given[0]));
    else if (step === "squelch") listen.squelchTo(given[0]);
    else if (step === "listen") listen.play();
    else if (step === "hush") listen.stop();
    else if (step === "volume") listen.turn(given[0]);
    else if (step === "back") listen.back();
    else if (step === "set clock") clock.set(given[0]);
    else if (step === "browser") {
      lets = given[0] !== "refuses";
      if (lets) runs(given[0] === "plays");
    } else if (step === "start") when.start();
    else if (step === "stop") when.stop();
    else if (step === "try") when.tryNow();
    else if (step === "visible") when.see(given[0]);
    else if (step === "pick") when.radio.pick(given[0]);
    else if (step === "touch") when.touch();
    else if (step === "listens") listens = given[0];
    else if (step === "ahead") ahead = given[0];
    else if (step === "sleep") clock.sleep(given[0]);
    else if (step === "frozen") clock.freeze(given[0]);
    else if (step === "wait") clock.wait(given[0]);
    else throw new Error(`no step "${step}"`);
  }
  return log;
}

// A check's log: [when, what, ...], in seconds. "connects" and "hangs up" are connections, "asks" and "stops asking" the plain
// web request, and "finds" what came of it: the outcome, its words and the facts. "sends" is what it asked for, and "copies"
// what a copy read, with the bookmarks' names alone or, with `sort`, sorted against an empty list.
function runCheck({ steps, sort = false, url = "http://sdr.example:8073/", page = "http://club.example/asl-rm/?view=admin" }) {
  const log = [];
  const clock = madeUpClock();
  const write = (...entry) => log.push([clock.now() / 1000, ...entry]);
  let socket = null;
  let said = null;
  let leave = null;
  const open = (address) => {
    write("connects", address);
    if (steps.some(([step]) => step === "barred")) throw new Error("not from this page");
    return socket = { send: (text) => { if (text.startsWith("{")) write("sends", JSON.parse(text)); }, close: () => write("hangs up") };
  };
  const checks = scope.webSdrChecks(url, page, (address, answer) => {
    write("asks", address);
    said = answer;
    return () => write("stops asking");
  }, { open, clock });
  for (const [step, ...given] of steps) {
    if (step === "check") leave = checks.run(({ outcome, link, band }) => write("finds", outcome, scope.webSdrFinds(outcome, link), plain(scope.webSdrFacts(link, band))));
    else if (step === "copy") {
      leave = scope.webSdrCopyRead(checks, given[0] ?? "", ({ words, radios, band, link }) => write("copies", plain({ words, radios, band,
        ...(sort ? { sorted: scope.webSdrCopySort(link, band, [], []) } : { names: link?.bookmarks.map((one) => one?.name) }) })));
    } else if (step === "leave") leave();
    else if (step === "answers") said(given[0]);
    else if (step === "wait") clock.wait(given[0]);
    else if (step !== "barred" && !came(socket, step, given)) throw new Error(`no step "${step}"`);
  }
  return { log, mixed: checks.mixed };
}

// What is ticked after each step of somebody who goes through the checklist of a copy: ["tick", name], ["all"], ["changed", list]
// where another admin was at the list, and ["send"], which gives what goes to the server.
function runTicks({ link, band, listed, placed, steps }) {
  const ticks = scope.webSdrCopyTicks(link, band, listed, placed);
  const now = () => plain({ names: ticks.ticked.map((one) => one.name), right: ticks.right, words: ticks.words });
  return [now(), ...steps.map(([step, given]) => {
    if (step === "send") return plain(ticks.sent);
    if (step === "tick") ticks.turn([...ticks.sorted.fresh, ...ticks.sorted.differ].find((one) => one.name === given));
    else if (step === "all") ticks.all();
    else if (step === "changed") ticks.changed(given);
    else throw new Error(`no step "${step}"`);
    return now();
  })];
}

// What each message of one connection's audio decodes to.
function runSound({ compression, messages }) {
  const sound = scope.webSdrSound();
  return messages.map((data) => Array.from(sound.hear(data, compression)));
}

// A connection's audio at the sound card's rate, its pieces joined.
function runStretch({ rate, pieces }) {
  const stretch = scope.webSdrStretch(12_000, rate);
  return pieces.flatMap((piece) => Array.from(stretch(Float32Array.from(piece))));
}

// The browser's own sound (js/web-sdr-player.js) under js/web-sdr-listen.js, on a made-up clock and a made-up AudioContext, which as
// a real one does starts and stops a moment after it is asked to. Gives the state of listening after each step: ["click"],
// ["hush"], ["listen"], ["wait", ms], and ["browser", state] for what the browser does by itself.
function runPlayer({ steps, late = 20 }) {
  const clock = madeUpClock();
  let context = null;
  const gain = () => ({ gain: { setTargetAtTime() {}, setValueAtTime() {}, linearRampToValueAtTime() {} }, connect() {} });
  scope.setTimeout = (act, ms) => clock.after(ms, act);
  scope.clearTimeout = clock.cancel;
  scope.window.AudioContext = class {
    constructor() {
      context = this;
      Object.assign(this, { state: "suspended", sampleRate: 48_000, currentTime: 0, told: [] });
    }

    addEventListener(_kind, act) { this.told.push(act); }
    createGain() { return gain(); }
    goes(state) {
      if (this.state === state) return;
      this.state = state;
      for (const act of this.told) act();
    }

    // In place of a promise, whose turn would come only after all the steps.
    asked(state) {
      const then = [];
      clock.after(late, () => {
        this.goes(state);
        for (const act of then) act();
      });
      const promise = { then(act) { then.push(act); return promise; }, catch: () => promise };
      return promise;
    }

    resume() { return this.asked("running"); }
    suspend() { return this.asked("suspended"); }
  };
  const link = { radio: "vhf", settings: { center_freq: 146_900_000 }, send: () => true };
  const player = scope.webSdrPlayer(() => listen.browser());
  const listen = scope.webSdrListen({ live: true, link, radio: { moving: false }, tryNow() {} }, player, () => {}, { clock });
  listen.band({ name: "2 m", low: 145_700_000, high: 148_100_000 });
  return steps.map(([step, given]) => {
    if (step === "click") listen.tune(147_300_000);
    else if (step === "hush") listen.stop();
    else if (step === "listen") listen.play();
    else if (step === "wait") clock.wait(given);
    else if (step === "browser") context.goes(given);
    else throw new Error(`no step "${step}"`);
    return [listen.state, listen.words, context.state];
  });
}

// Hours of messages laid end to end for a sound card whose clock is `off` by this part of it. Each comes up to 60 ms late. In
// `gaps`, [from, for] in seconds, none are sent, and in `stalls` they are sent and wait. Says how often it started anew, how
// far ahead of the card it was at the least, at the most and at the end, and how fast it played.
function runBuffer({ rate, seconds, off = 0, gaps = [], stalls = [] }) {
  const buffer = scope.webSdrBuffer(rate);
  const piece = new Float32Array(750);
  const found = { starts: 0, least: Infinity, most: -Infinity, last: 0, whole: true, fastest: 0, slowest: Infinity };
  let end = 0;
  let late = 0;
  let free = 0; // messages come in order, so none before this
  for (let sent = 0; sent < seconds; sent += 750 / 12_000) {
    if (gaps.some(([from, lasts]) => sent >= from && sent < from + lasts)) continue;
    late = (late * 16_807 + 11) % 2_147_483_647;
    const stall = stalls.find(([from, lasts]) => sent >= from && sent < from + lasts);
    free = Math.max(free, sent + (late / 2_147_483_647) * 0.06, stall ? stall[0] + stall[1] : 0);
    const now = free * (1 + off);
    const next = buffer(piece, now);
    if (!next) continue;
    const frame = next.at * rate;
    if (!next.joined) found.starts += 1;
    else if (Math.abs(frame - end) > 1e-3) found.whole = false;
    if (Math.abs(frame - Math.round(frame)) > 1e-3) found.whole = false;
    end = Math.round(frame) + next.samples.length;
    const fast = (750 * rate) / 12_000 / next.samples.length;
    if (next.joined) [found.fastest, found.slowest] = [Math.max(found.fastest, fast), Math.min(found.slowest, fast)];
    found.last = next.at - now;
    [found.least, found.most] = [Math.min(found.least, found.last), Math.max(found.most, found.last)];
  }
  return found;
}

const { constants = [], calls = [], links = [], visits = [], checks = [], ticks = [], crowds = [], sounds = [], stretches = [], buffers = [], players = [] } = JSON.parse(fs.readFileSync(0, "utf8"), (_key, value) => (typeof value?.base64 === "string" ? bytes(value.base64) : value));
process.stdout.write(JSON.stringify({
  constants: constants.map((name) => vm.runInContext(name, scope)).map((value) => value.source ?? value),
  calls: calls.map(([name, ...given]) => plain(scope[name](...given))),
  links: links.map(runLink),
  visits: visits.map(runVisit),
  checks: checks.map(runCheck),
  ticks: ticks.map(runTicks),
  crowds: crowds.map((given) => runCrowd(scope, madeUpClock(), given)),
  sounds: sounds.map(runSound),
  stretches: stretches.map(runStretch),
  buffers: buffers.map(runBuffer),
  players: players.map(runPlayer),
}));
