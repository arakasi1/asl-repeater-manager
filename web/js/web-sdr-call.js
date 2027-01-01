// What a Web SDR says of a digital call (#406): who talks, to whom, in which slot and through which repeater. Nothing here
// touches the page, and nothing is kept once a call is over. js/web-sdr-listen.js passes on what comes and has the calls that
// are on; js/web-sdr-controls.js shows them (webSdrCallsPart).
//
// All of it was sent over the air by strangers, so it is made into one short line of text, and a location in it is left out. The
// fields that are meant for one (lat, lon, dprs, and the city, state and country of an ID that was looked up) are never read,
// nor are those where people write what they like (D-STAR's message, YSF's radio).
//
// DMR and M17 were seen on a real OpenWebRX+ (tests/web_sdr/). The fields of the others are as its decoder, digiham, names
// them and as its own page reads them: nobody here has seen them come.
//
// Loaded after js/web-sdr-link.js and before js/web-sdr-listen.js. Tested by tests/test_web_sdr_calls.py.

// For each digital mode: its name in a message, and the fields that say who talks, to whom and through which repeater.
const WEB_SDR_PROTOCOLS = new Map([
  ["dmr", { protocol: "DMR", from: "source", to: "target", via: [] }],
  ["ysf", { protocol: "YSF", from: "source", to: "target", via: ["up", "down"] }], // where it came in, or else what sends it here
  ["dstar", { protocol: "DSTAR", from: "ourcall", to: "yourcall", via: ["departure"] }],
  ["nxdn", { protocol: "NXDN", from: "source", to: "destination", via: [] }],
  ["p25", { protocol: "P25", from: "source", to: "destination", via: [] }],
  ["m17", { protocol: "M17", from: "source", to: "destination", via: [] }],
]);
const WEB_SDR_NOBODY = /^(?:all|broadcast|direct|(?:cq)+|\*.*)$/i; // for everyone, or through no repeater: nothing to say
const WEB_SDR_CALLSIGN = /^(?=.*[A-Z])(?=.*\d)[A-Z\d]{3,10}(?:\/[A-Z\d]+)?$/;
const WEB_SDR_AIRED = 40; // characters of one of these texts, at most
// ms without sound or a word about it after which a call is over. A Web SDR says when one ends, but its word can be missing. A
// signal that fades for a moment keeps its name.
const WEB_SDR_CALL_QUIET = 5000;
// For a screen reader: ms until who talks is said, since a name comes a second after the number, and from one time to the next.
const WEB_SDR_CALL_KNOWN = 2000;
const WEB_SDR_CALL_APART = 10_000;

// A word that is a place or part of one: a number with decimals, a sign, a degree or a compass letter, or two in one word.
const WEB_SDR_WHERE = [
  /\d[.,](?:\d|$)/, /\d[°º˚'’′"”″]/, /^[-+−]\d/, /\d{2}[NSEW]?[,;/|][-+−]?[NSEW]?\d/i, /^(?:[NSEW]?\d{2,}[NSEW]|[NSEW]\d{2,})$/i,
];
const WEB_SDR_LOCATOR = /^[A-R]{2}\d{2}(?:[A-X]{1,2}|[A-X]{2}\d{1,2}(?:[A-X]{1,2})?)?$/i; // such as AA00aa, or as much of it as has come
const WEB_SDR_BESIDE_WHERE = /^\W*(?:[NSEW]|\d+|lat(?:itude)?|long?(?:gitude)?|lng|gps|grid|loc(?:ator)?|pos|qth)\W*$/i; // only next to one

// Text from the air as one short line without a location, or "".
function webSdrAired(value) {
  const line = webSdrText(value).replace(/\p{Cf}/gu, "").replace(/[\s\p{C}]+/gu, " ").trim();
  // D-STAR has the radio after the callsign, and many a radio is called like a locator.
  const words = line.replace(/^([A-Z\d]{3,10})\/(?=[A-Z]{2}\d{2})/, "$1 ").split(" ");
  const apart = (one, other) => /^(?:\d{2,} [NSEW]|[NSEW] \d{2,})$/i.test(`${one} ${other}`); // a number and its compass letter
  const where = words.map((word, index) => {
    if (WEB_SDR_WHERE.some((place) => place.test(word))) return true;
    if (index === 0 && /^[A-Z]{2}\d{2}[A-Z]{1,2}$/.test(word)) return false; // a callsign can look like a locator, and comes first
    if (word.split(/[^a-z\d]+/i).some((part) => WEB_SDR_LOCATOR.test(part))) return true;
    return apart(words[index - 1], word) || apart(word, words[index + 1]);
  });
  const beside = (index, next) => { where[index] ||= where[next] === true && WEB_SDR_BESIDE_WHERE.test(words[index]); };
  for (let index = 1; index < words.length; index += 1) beside(index, index - 1);
  for (let index = words.length - 2; index >= 0; index -= 1) beside(index, index + 1);
  const text = words.filter((_word, index) => !where[index]).join(" ");
  return text.length > WEB_SDR_AIRED ? `${text.slice(0, WEB_SDR_AIRED).replace(/[\ud800-\udbff]$/, "").trim()}…` : text;
}

// What a `metadata` message says of a call in one of those modes: { slot, from, who, to, via }, each text and "" where it says
// nothing. `text` is the talker's own. Null when there is no call any more, or nothing to say of it.
function webSdrCall(value, { from, to, via }, slot, text = value.talkeralias) {
  const source = webSdrAired(value[from]);
  const alias = webSdrAired(text);
  const [first, ...others] = alias.split(" ");
  const signed = WEB_SDR_CALLSIGN.test(first); // as people write it: the callsign, then the name
  const number = /^\d+$/.test(source);
  const callsign = webSdrAired(value.additional?.callsign) || (signed ? first : "") || (number ? "" : source);
  const name = webSdrAired(value.additional?.fname) || (signed ? others.join(" ") : alias);
  const who = [callsign, name].filter(Boolean).join(" ") || (number ? `ID ${source}` : "");
  if (!who && value.sync === "data") return null;
  const [target, through] = [[to], via].map((fields) => fields.map((field) => webSdrAired(value[field])).find((one) => one && !WEB_SDR_NOBODY.test(one)) ?? "");
  const group = /^\d+$/.test(target) && !["direct", "individual"].includes(value.type);
  const call = { slot: slot && `Slot ${slot}`, from: source, who, to: target && `${group ? "TG" : "to"} ${target}`, via: through && `via ${through}` };
  return [who, call.to, call.via].some(Boolean) ? call : null;
}

// The calls on the channel that is tuned. Only DMR can have two, one in each slot. `changed()` is told when `now` or `spoken` is
// another by itself or through hear(), but not by clear().
//   now      the calls, as webSdrCall gives them, each with `whole`, all of it in a line; in the order of their slots
//   spoken   what a screen reader is to say of them
function webSdrCalls(changed, clock = WEB_SDR_CLOCK) {
  const on = new Map(); // by slot, each with `since` and the talker's `text` as it came
  const told = new Map(); // by slot, who a screen reader was last told of
  let heard = 0; // when there was last a word or a sound
  let quiet = null; // the timers: until a silent call is over, and until the next thing to say
  let speaks = null;
  let spokeAt = -Infinity;

  const calls = {
    spoken: "",
    get now() { return [...on.keys()].sort().map((slot) => on.get(slot)); },
    // A `metadata` message, while somebody listens in `mode`. Each says all that is known of a slot by then.
    hear(value, mode) {
      const fields = WEB_SDR_PROTOCOLS.get(mode.key);
      if (!fields || value.protocol !== fields.protocol) return;
      const slotted = fields.protocol === "DMR";
      const slot = slotted ? { 0: 1, 1: 2 }[/^[01]$/.exec(webSdrText(value.slot))] ?? "" : "";
      if (slotted && !slot) return end([...on.keys()]); // all of it is over
      heard = clock.now();
      const before = on.get(slot);
      const same = Boolean(before?.from) && before.from === webSdrAired(value[fields.from]);
      // A talker's text comes in pieces, and is sent over and over: what has come already stays.
      let text = webSdrText(value.talkeralias);
      if (same && before.text.startsWith(text)) text = before.text;
      const call = webSdrCall(value, fields, slot, text);
      if (!call) return end([slot]);
      const whole = [call.slot, call.who, call.to, call.via].filter(Boolean).join(" · ");
      if (same && before.whole === whole) return void (before.text = text);
      on.set(slot, { ...call, whole, text, since: same ? before.since : clock.now() });
      quiet ??= clock.after(WEB_SDR_CALL_QUIET, hush);
      speak();
      changed();
    },
    // Sound came, which in these modes it does only while somebody talks.
    sound() { heard = clock.now(); },
    // Something else is tuned, or nothing.
    clear() {
      on.clear();
      told.clear();
      calls.spoken = "";
      clock.cancel(quiet);
      clock.cancel(speaks);
      quiet = speaks = null;
    },
  };

  const end = (slots) => {
    if (!slots.filter((slot) => on.delete(slot)).length) return;
    if (!on.size) {
      calls.spoken = "";
      clock.cancel(quiet);
      quiet = null;
    }
    changed();
  };
  const hush = () => {
    const left = WEB_SDR_CALL_QUIET - Math.abs(clock.now() - heard); // a clock that was set back mustn't keep it
    quiet = left > 0 ? clock.after(left, hush) : null;
    if (left <= 0) end([...on.keys()]);
  };
  const news = () => [...on].filter(([slot, { who, from }]) => who && told.get(slot) !== (from || who));
  const speak = () => {
    clock.cancel(speaks);
    speaks = null;
    const fresh = news();
    if (!fresh.length) return;
    const known = Math.max(...fresh.map(([, { since }]) => since + WEB_SDR_CALL_KNOWN));
    const ms = Math.min(WEB_SDR_CALL_APART, Math.max(known, spokeAt + WEB_SDR_CALL_APART) - clock.now());
    speaks = clock.after(Math.max(0, ms), () => {
      speaks = null;
      const say = news().sort(([one], [other]) => one - other);
      if (!say.length) return;
      spokeAt = clock.now();
      for (const [slot, { who, from }] of say) told.set(slot, from || who);
      calls.spoken = say.map(([, { who, to, via, slot }]) => [who, to.replace(/^TG /, "talkgroup "), via, slot.toLowerCase()].filter(Boolean).join(", ")).join(". ");
      changed();
    });
  };
  return calls;
}
