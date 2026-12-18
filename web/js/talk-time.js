// Fork feature (one talk timer, arakasi1/sm-elite#204): how long someone has been talking. Last heard's Now row and the
// network map say it for the same key-up, so both ask talkSeconds here, and one tick (talkTick) draws both: they can't
// differ by a second.
//
// The start is that of the talker's live row in Last heard, to a tenth of a second. The map's own `since` is rounded to
// a whole second and can come from another poll, so it counts only when there is no such row: with Last heard off, or
// the node left out on this page. It is looked up each time the timer is drawn, since the row and the map's message
// come in either order.
//
// Used where the page has something to match: with node roles, or with the network map on. Elsewhere Last heard counts
// as upstream's does (app.js's liveSeconds).
//
// Loaded before the netmap files and app.js; uses app.js's state and netmap-timer.js's netmapTxMarks only when called.

// Seconds two records of one key-up may differ about its start: HEARD_SLACK in smelite/netmap.py, and the map's rounding.
const TALK_SLACK = 4;
const TALK_WARN = 30; // seconds before a time-out that its warning starts
// Seconds the two clocks' difference must grow by at once to be a clock that was set, rather than a row that came late.
const TALK_CLOCK = 10;
// skew: how far this browser's clock is ahead of the server's, in seconds; null until a live row has said.
// starts: by talker, the start its last live row gave. shown: by talker, the start and the count its timers last showed.
const talk = { timeout: 0, skew: null, starts: new Map(), shown: new Map() };

document.addEventListener("visibilitychange", talkTick);

// Whether Last heard's Now row shows this timer.
function talkTimed() {
  return Boolean(state.boot?.network || state.boot?.network_map);
}

// Who a row of Last heard is about, by the name the map has for them: the node itself on its own receiver, else the
// node or app user whose audio came in.
function talkerOf(entry) {
  return String(entry.kind === "local" ? entry.node : entry.source);
}

// The server's clock, in seconds. A live row says how long it has run by that clock, which gives this browser's
// difference; until one has come it is taken as none. The smallest difference seen is the one the network delayed
// least. A larger one is a row that came late, and taking it would step every timer back; only one larger by
// TALK_CLOCK is a clock that was set.
function talkNow() {
  const live = state.heardLive.find((row) => row.live && row.receivedAt);
  if (live) {
    const seen = live.receivedAt / 1000 - live.started - live.seconds;
    if (talk.skew === null || seen < talk.skew || seen > talk.skew + TALK_CLOCK) talk.skew = seen;
  }
  return Date.now() / 1000 - (talk.skew || 0);
}

// When this talker keyed up, by the server's clock; null when nothing says. `since` is the caller's own idea of it, if it has one.
function talkStart(talker, since = null) {
  const starts = state.heardLive.filter((row) => row.live && talkerOf(row) === talker).map((row) => row.started);
  if (!starts.length) {
    // The row goes as the key drops, the map's talker a poll later: until then it goes on as it was.
    const last = talk.starts.get(talker);
    return since !== null && Math.abs(last - since) <= TALK_SLACK ? last : since;
  }
  // Heard on two of our hubs they have a row for each, and have talked since the first of them heard it.
  const from = since ?? Math.max(...starts);
  const near = starts.reduce((best, start) => (Math.abs(start - from) < Math.abs(best - from) ? start : best));
  const start = Math.min(...starts.filter((other) => Math.abs(other - near) <= TALK_SLACK));
  talk.starts.set(talker, start);
  return start;
}

// How many whole seconds this talker has been keyed; null when nothing says. A timer never counts back: through a
// clock that was set back, or a start a row puts a little later than the map's, it holds until the count catches up.
// The hold is the talker's, not a timer's, so a timer drawn afresh agrees with the others.
function talkSeconds(talker, since = null, now = talkNow()) {
  const start = talkStart(talker, since);
  if (start === null) return null;
  const was = talk.shown.get(talker);
  // The same key-up: a start near the last one's, and before where its count had got to, which a key-up after it isn't.
  const same = was && Math.abs(was.start - start) <= TALK_SLACK && start < was.start + Math.max(was.up, 1);
  const up = Math.max(0, Math.floor(now - start), same ? was.up : 0);
  talk.shown.set(talker, { start, up });
  return up;
}

// What a timer says, and its state: "" counting, "warn" near the limit, "over" past it. A limit (the node's time-out,
// 0 for none) no longer than the warning itself warns for its second half, or it would do nothing else.
function talkText(up, limit = 0) {
  const time = (seconds) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  const left = limit - up;
  const warn = limit > TALK_WARN ? TALK_WARN : Math.floor(limit / 2);
  if (!limit || left > warn) return [time(up), ""];
  return left > 0 ? [`${time(left)} left`, "warn"] : ["timed out?", "over"];
}

// ---- Drawing and counting ----

// Make an element a talker's timer: its text, or that of the SVG text in it. An HTML one with the class talk-time is kept
// counting by talkTick; the maps' own are those netmapTxMarks gives.
function talkMark(mark, { node, since = null, limit = 0 }) {
  mark.dataset.talker = node;
  if (since !== null) mark.dataset.since = since;
  mark.dataset.limit = limit;
  (mark.querySelector("text") || mark).append(document.createTextNode(""));
  talkShow(mark, talkNow());
  return mark;
}

function talkSince(mark) {
  return mark.dataset.since === undefined ? null : Number(mark.dataset.since);
}

function talkShow(mark, now) {
  const up = talkSeconds(mark.dataset.talker, talkSince(mark), now);
  const [text, tone] = up === null ? ["", ""] : talkText(up, Number(mark.dataset.limit));
  const words = (mark.querySelector("text") || mark).firstChild;
  if (words.data !== text) words.data = text;
  mark.classList.toggle("warn", tone === "warn");
  mark.classList.toggle("over", tone === "over");
}

// Move every timer on at once, and come back as the next second of any of them turns: they start partway through one. It
// stops by itself with nobody talking, the tab hidden or the connection lost, when nobody knows whether the talker still
// is. Each draw of Last heard or a map, and a repeater card's timer that shows, start it again, and so does a new connection.
function talkTick() {
  clearTimeout(talk.timeout);
  if (document.hidden || state.socket?.readyState !== WebSocket.OPEN) return;
  const marks = [...document.querySelectorAll(".talk-time"), ...netmapTxMarks()];
  if (!marks.length) return;
  const now = talkNow();
  let wait = 1;
  for (const mark of marks) {
    talkShow(mark, now);
    const into = (now - (talkStart(mark.dataset.talker, talkSince(mark)) ?? now)) % 1;
    wait = Math.min(wait, 1 - ((into + 1) % 1));
  }
  talk.timeout = setTimeout(talkTick, 1000 * wait + 10);
}
