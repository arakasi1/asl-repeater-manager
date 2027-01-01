// What test_web_sdr_page.py runs: the Web SDR's scripts that don't touch the page, in plain node. There is no page here and
// nothing in its place, so a script that reads one is an error.
//
// Reads { calls: [[function, ...arguments], ...], links: [steps, ...], visits: [{ steps, ... }, ...], checks: [{ steps, ... },
// ...] } as JSON, where { base64 } stands for bytes, and writes { calls: [what each gave], links: [what each connection did],
// visits: [what each page did], checks: [what each tab did] }. A connection's steps, in order:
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
//   ["ahead", ms]         the dashboard's clock is this much ahead of the browser's from now on
// Its `random` is used for every random number, and `radio` is the one the browser remembers. `ahead` is how far the
// dashboard's clock is ahead from the start; without it that isn't known, and there are no breaks.
//
// A check is an open Web SDR tab of the Admin page (js/web-sdr-check.js), over all its checks. It has these of its own:
//   ["check"]             someone presses Check
//   ["leave"]             the tab is left
//   ["answers", yes]      the plain web request gets an answer, or fails
// Its `url` and `page` are the Web SDR's address and the page's.
//
// { crowds: [...] } is many pages on one Web SDR, which has its own part of this, crowd.js.

const fs = require("fs");
const path = require("path");
const vm = require("vm");
const { runCrowd } = require("./crowd.js");

const SCRIPTS = ["lines", "band", "link", "radio", "when", "check"].map((name) => `web/js/web-sdr-${name}.js`);

const scope = vm.createContext({ URL }); // a browser's too, and no part of the page
for (const name of SCRIPTS) {
  vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "..", name), "utf8"), scope, { filename: name });
}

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
  let last = 0;
  return {
    now: () => now,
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
  return { log, settings: link.settings, version: link.version, reached: link.reached, ended: link.ended };
}

// A visit's log: [when, what, ...], with the time in seconds. "connects" and "hangs up" are connections, "says" is the state
// and the words for it, "line" the first of those that came in a row, and "radio" what the switch has: the radios, the
// one picked, and the one that stopped working. "left" is a countdown's next second.
function runVisit({ steps, random = 0.5, radio = "", visible = true, ahead = null }) {
  const log = [];
  const clock = madeUpClock();
  const write = (...entry) => log.push([clock.now() / 1000, ...entry]);
  let socket = null;
  let listens = false;
  let said = "";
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
    // Each is drawn as the dock draws it, which mustn't fail whatever came.
    band(band) {
      if (!band) return;
      scope.webSdrRange(band);
      scope.webSdrTicks(band, 1440);
      write("band", band.name);
    },
    line(levels) {
      scope.webSdrColors(levels, 100, when.link.settings);
      if (log.at(-1)[1] !== "line") write("line");
    },
    radios: () => {
      const now = ["radio", plain(when.radio.list.map(({ name }) => name)), when.radio.picked, when.radio.lost];
      if (JSON.stringify(log.findLast(([, what]) => what === "radio")?.slice(1)) !== JSON.stringify(now)) write(...now);
    },
  }, { radio, visible, clock, random: () => random, listening: () => listens, time: ahead === null ? null : () => clock.now() + ahead });
  for (const [step, ...given] of steps) {
    if (came(socket, step, given)) continue;
    if (step === "start") when.start();
    else if (step === "stop") when.stop();
    else if (step === "try") when.tryNow();
    else if (step === "visible") when.see(given[0]);
    else if (step === "pick") when.radio.pick(given[0]);
    else if (step === "touch") when.touch();
    else if (step === "listens") listens = given[0];
    else if (step === "ahead") ahead = given[0];
    else if (step === "sleep") clock.sleep(given[0]);
    else if (step === "wait") clock.wait(given[0]);
    else throw new Error(`no step "${step}"`);
  }
  return log;
}

// A check's log: [when, what, ...], in seconds. "connects" and "hangs up" are connections, "asks" and "stops asking" the plain
// web request, and "finds" what came of it: the outcome, its words and the facts.
function runCheck({ steps, url = "http://sdr.example:8073/", page = "http://club.example/asl-rm/?view=admin" }) {
  const log = [];
  const clock = madeUpClock();
  const write = (...entry) => log.push([clock.now() / 1000, ...entry]);
  let socket = null;
  let said = null;
  let leave = null;
  const open = (address) => {
    write("connects", address);
    if (steps.some(([step]) => step === "barred")) throw new Error("not from this page");
    return socket = { send() {}, close: () => write("hangs up") };
  };
  const checks = scope.webSdrChecks(url, page, (address, answer) => {
    write("asks", address);
    said = answer;
    return () => write("stops asking");
  }, { open, clock });
  for (const [step, ...given] of steps) {
    if (step === "check") leave = checks.run(({ outcome, link, band }) => write("finds", outcome, scope.webSdrFinds(outcome, link), plain(scope.webSdrFacts(link, band))));
    else if (step === "leave") leave();
    else if (step === "answers") said(given[0]);
    else if (step === "wait") clock.wait(given[0]);
    else if (step !== "barred" && !came(socket, step, given)) throw new Error(`no step "${step}"`);
  }
  return { log, mixed: checks.mixed };
}

const { calls = [], links = [], visits = [], checks = [], crowds = [] } = JSON.parse(fs.readFileSync(0, "utf8"), (_key, value) => (value?.base64 ? bytes(value.base64) : value));
process.stdout.write(JSON.stringify({
  calls: calls.map(([name, ...given]) => plain(scope[name](...given))),
  links: links.map(runLink),
  visits: visits.map(runVisit),
  checks: checks.map(runCheck),
  crowds: crowds.map((given) => runCrowd(scope, madeUpClock(), given)),
}));
