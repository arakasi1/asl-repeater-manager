// Fork feature (network map, arakasi1/sm-elite#163): how long the talker has been talking. Each talker on the map has a
// timer, "TX 2:41", on its card, rail or pill and in the line above the map (a hub card's own "on the air" line,
// js/hub-tabs.js), counting from the start of its key-up (the
// server's `since`). With a `timeout` in nodes.ini it warns before that node's own time-out cuts the talker off: for the
// last 30 s (half of a limit of 30 s or less) it says how long is left, and then "timed out?" until the key drops.
//
// The limit is the talker's own node's: one of ours has its own, and a station has that of the node of ours that hears
// it, the lowest where several do, since the first to time out cuts it off there. So a station shows one time
// wherever it is drawn.
//
// A timer counts by its text alone: nothing is drawn or measured again, so each has room for the widest thing it says.
// Screen readers get who is talking from the names and the line above the map, not the seconds.
//
// Loaded after netmap-layout.js and before netmap.js; uses netmap.js's functions, netmap-watch.js's netmapOnScreen and
// app.js's state only when called.

const NETMAP_TX = { height: 17, pad: 6, warn: 30, over: 6, call: 110, widest: ["TX 00:00", "00:00 left", "timed out?"] };
const netmapTx = { timeout: 0, skew: 0 };

document.addEventListener("visibilitychange", netmapTick);

// The map's nodes, each talker's with `tx`: when it keyed up, and its limit in seconds (0 for none).
function netmapTimed(data, nodes) {
  const since = new Map((data.talkers || []).filter((talker) => talker.since).map((talker) => [talker.node, talker.since]));
  const limits = new Map(nodes.map((node) => [node.id, node.timeout || 0]));
  const limit = (node) => {
    if (node.ours) return limits.get(node.id);
    const heard = (data.audio || []).filter(([from]) => from === node.id).map(([, to]) => limits.get(to)).filter(Boolean);
    return heard.length ? Math.min(...heard) : 0;
  };
  return nodes.map((node) => (since.has(node.id) ? { ...node, tx: { since: since.get(node.id), limit: limit(node) } } : node));
}

// What a timer says, and its state: "" counting, "warn" near the limit, "over" past it. A limit no longer than
// the warning itself warns for its second half, or it would do nothing else.
function netmapTxText({ since, limit }, now) {
  const time = (seconds) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  const up = Math.max(0, Math.floor(now - since));
  const left = limit - up;
  const warn = limit > NETMAP_TX.warn ? NETMAP_TX.warn : Math.floor(limit / 2);
  if (!limit || left > warn) return [`TX ${time(up)}`, ""];
  return left > 0 ? [`${time(left)} left`, "warn"] : ["timed out?", "over"];
}

// The server's clock, in seconds. A live row of Last heard says how long it has run by that clock, which gives this
// browser's difference; until one has come it is taken as none.
function netmapTxNow() {
  const live = state.heardLive.find((row) => row.live && row.receivedAt);
  if (live) netmapTx.skew = live.receivedAt / 1000 - live.started - live.seconds;
  return Date.now() / 1000 - netmapTx.skew;
}

// ---- Drawing ----

function netmapTxWidth() {
  return Math.ceil(Math.max(...NETMAP_TX.widest.map((text) => netmapWidth("tx-text", text)))) + 2 * NETMAP_TX.pad;
}

// How wide a talker's pill has to be, from the width it needs without its timer: that goes after its words, or `under`
// them in the phone's taller pills. There it may reach NETMAP_TX.over past a narrow pill's sides, into the gap to the
// next one, so a key-up doesn't wrap the box again; with a "+N" on its right, only past the left.
function netmapTxPillWidth(node, width, under) {
  if (!under) return width + netmapTxWidth() + NETMAP_FACE.part;
  const more = netmapMoreRoom(node);
  return Math.max(width, netmapTxWidth() + more - (more ? 1 : 2) * NETMAP_TX.over);
}

// Where a timer under a pill's words starts: level with them, or in the middle of a pill too narrow for that.
function netmapTxUnder(node, width) {
  const more = netmapMoreRoom(node);
  return Math.min(NETMAP_FACE.pill, (width - more - netmapTxWidth()) / (more ? 1 : 2));
}

// A timer on the map, in a frame of its own on the panel's color: the warning colors don't read on the talker's fill.
function netmapTxMark(tx, x, middle) {
  const mark = netmapSvg("g", { class: "netmap-tx" });
  const width = netmapTxWidth();
  mark.append(netmapSvg("rect", { x, y: middle - NETMAP_TX.height / 2, width, height: NETMAP_TX.height, rx: 4 }),
    netmapText("tx-text", "", x + width / 2, middle + 4));
  return netmapTxStart(mark, tx);
}

// The same in the line above the map. Hidden from screen readers: the line is a live region, and would be read every second.
function netmapTxLine(tx) {
  const mark = netmapEl("span", "netmap-tx");
  mark.setAttribute("aria-hidden", "true");
  return netmapTxStart(mark, tx);
}

function netmapTxStart(mark, tx) {
  mark.dataset.since = tx.since;
  mark.dataset.limit = tx.limit;
  (mark.querySelector("text") || mark).append(document.createTextNode(""));
  netmapTxShow(mark, netmapTxNow());
  return mark;
}

function netmapTxShow(mark, now) {
  const [text, tone] = netmapTxText({ since: Number(mark.dataset.since), limit: Number(mark.dataset.limit) }, now);
  const words = (mark.querySelector("text") || mark).firstChild;
  if (words.data !== text) words.data = text;
  mark.classList.toggle("warn", tone === "warn");
  mark.classList.toggle("over", tone === "over");
}

// A pill too narrow for its timer gives up its number or "app" mark first, which its name and the details have, and then
// the timer, not its callsign: the line above the map has every talker's. A name longer than any callsign is cut as it
// always is. Returns its parts and how far they are still too wide.
function netmapTxParts(parts, over) {
  if (over <= 0 || !parts.some(([role]) => role === "tx")) return [parts, over];
  const without = (...roles) => {
    const kept = parts.filter(([role]) => !roles.includes(role));
    const freed = parts.filter((part) => !kept.includes(part)).reduce((sum, part) => sum + netmapPartWidth(part) + NETMAP_FACE.part, 0);
    return [kept, Math.max(0, over - freed)];
  };
  const timed = without("number", "app");
  const [, call] = parts.find(([role]) => role === "call");
  return timed[1] && netmapWidth("call", call) <= NETMAP_TX.call ? without("tx") : timed;
}

// ---- Counting ----

// Move every timer on, and come back as the next second of the key-ups turns (they all start on a whole one). It stops
// by itself with nobody talking, no map on the screen, the tab hidden or the connection lost, when nobody knows whether
// the talker still is; netmapDraw starts it again, and so does each draw of a hub card's line. Those lines have timers
// on either of the card's tabs, and for a while after the last map went off the screen (js/netmap-watch.js).
function netmapTick() {
  clearTimeout(netmapTx.timeout);
  if (document.hidden || state.socket?.readyState !== WebSocket.OPEN) return;
  const maps = netmapOnScreen().flatMap(({ panel }) => [...panel.querySelectorAll(".netmap-tx")]);
  const marks = new Set([...maps, ...document.querySelectorAll(".on-air .netmap-tx")]);
  if (!marks.size) return;
  const now = netmapTxNow();
  marks.forEach((mark) => netmapTxShow(mark, now));
  netmapTx.timeout = setTimeout(netmapTick, 1000 * (1 - (((now % 1) + 1) % 1)) + 10);
}
