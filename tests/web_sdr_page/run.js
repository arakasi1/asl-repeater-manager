// What test_web_sdr_page.py runs: the Web SDR's scripts that don't touch the page, in plain node. There is no page here and
// nothing in its place, so a script that reads one is an error.
//
// Reads { calls: [[function, ...arguments], ...], links: [steps, ...] } as JSON, where { base64 } stands for bytes, and
// writes { calls: [what each gave], links: [what each connection did] }. A connection's steps, in order:
//   ["open"]              the socket opens
//   ["text", message]     a text message comes
//   ["binary", base64]    a binary one
//   ["wait", ms]          the clock goes on
//   ["send", type, ...]   the page sends something
//   ["close"]             the page closes it
//   ["lost"]              the other side does

const fs = require("fs");
const path = require("path");
const vm = require("vm");

const SCRIPTS = ["lines", "band", "link"].map((name) => `web/js/web-sdr-${name}.js`);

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

// A connection's log, in order: [what, ...]. "asked", "sent" and "hung up" are what reached the socket; the others are
// what the connection told the page.
function runLink(steps) {
  const log = [];
  const timers = new Map();
  let now = 0;
  let last = 0;
  const clock = {
    after: (ms, act) => { timers.set(last += 1, { at: now + ms, act }); return last; },
    cancel: (timer) => timers.delete(timer),
  };
  const socket = {
    send: (text) => log.push(["sent", text]),
    close: () => log.push(["hung up"]),
  };
  const open = (address) => { log.push(["asked", address]); return socket; };
  const link = scope.webSdrConnect("ws://sdr.example/ws/", {
    band: (band) => log.push(["band", plain(band)]),
    line: (levels) => log.push(["line", levels.length]),
    closed: () => log.push(["closed"]),
  }, { open, clock });
  for (const [step, ...given] of steps) {
    if (step === "open") socket.onopen();
    else if (step === "text") socket.onmessage({ data: typeof given[0] === "string" ? given[0] : JSON.stringify(given[0]) });
    else if (step === "binary") socket.onmessage({ data: bytes(given[0]).buffer });
    else if (step === "lost") socket.onclose();
    else if (step === "close") link.close();
    else if (step === "send") {
      try { log.push(["send", link.send(...given)]); } catch (error) { log.push(["refused", error.message]); }
    } else if (step === "wait") {
      now += given[0];
      for (const [timer, { at, act }] of [...timers]) if (at <= now && timers.delete(timer)) act();
    } else throw new Error(`no step "${step}"`);
  }
  return { log, settings: link.settings, version: link.version };
}

const { calls = [], links = [] } = JSON.parse(fs.readFileSync(0, "utf8"), (_key, value) => (value?.base64 ? bytes(value.base64) : value));
process.stdout.write(JSON.stringify({
  calls: calls.map(([name, ...given]) => plain(scope[name](...given))),
  links: links.map(runLink),
}));
