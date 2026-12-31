// How long the talker has been talking (#163), and how near a node of ours is to its time-out.
//
// Each talker on the map has a timer, "2:41", on its card, rail or pill and in the section's "On the air" line above the
// map, counting up from the start of its key-up. How long they have talked, the words and the tick are
// js/talk-time.js's, shared with Last heard's Now row.
//
// The time-out is the node's, not the talker's (#377): app_rpt counts how long a node has transmitted without a break,
// whoever is talking. The server keeps that count (asl_rm/timeout_watch.py) for each node of ours with a `timeout` in nodes.ini,
// and the node's own card says when it runs out: "0:24 left" for the last 30 s (half of a limit of 30 s or less), and "Timed
// out" while the node says it is. `tot` on a node is that; a node with no count has none.
//
// Both count by their text alone: nothing is drawn or measured again, so each has room for the widest thing the warning says, and
// the warning takes the place of what its mark covers (`tot-under`, hidden while it shows). Screen readers get who is
// talking from the names and the line above the map, and that a node is timed out from its name, never the seconds.
//
// Loaded after netmap-layout.js and before netmap.js; uses netmap.js's and talk-time.js's functions
// and netmap-watch.js's netmapOnScreen only when called. `size` is netmap.js's netmapSizes: what the map measures with.

// widest: also the warning's, which can take a timer's place.
const NETMAP_TX = { height: 17, pad: 6, over: 6, call: 110, widest: ["00:00 left", "timed out?"] };

// The map's nodes, each talker's with `tx`: who it is and when it keyed up. One of ours with a count toward its time-out, or
// timed out, has `tot`: since when it counts, its limit in seconds, whether it is timed out, and whether that is a guess.
function netmapTimed(data, nodes) {
  const since = new Map((data.talkers || []).filter((talker) => talker.since).map((talker) => [talker.node, talker.since]));
  return nodes.map((node) => {
    const { id, timeout: limit, tx_since: from, timed_out: out = false, unread = false } = node;
    return {
      ...node, ...(since.has(id) ? { tx: { node: id, since: since.get(id) } } : {}),
      ...(limit && (from || out) ? { tot: { limit, since: from ?? null, out, unread } } : {}),
    };
  });
}

// ---- The time-out warning ----

const NETMAP_TOT_WARN = 30; // seconds before a time-out that its warning starts

// What the warning says at `now`, and its tone: nothing until it is near. A limit no longer than the warning itself warns for
// its second half. At zero it waits for the node to say it is timed out, or guesses where the node can't be asked.
function netmapTotText({ limit, since, out, unread }, now) {
  if (out) return ["Timed out", "over"];
  const left = limit - Math.max(0, Math.floor(now - since));
  if (left > (limit > NETMAP_TOT_WARN ? NETMAP_TOT_WARN : Math.floor(limit / 2))) return ["", ""];
  return left <= 0 && unread ? ["timed out?", "over"] : [`${talkUp(Math.max(0, left))} left`, "warn"];
}

let netmapTotSkew = 0; // how far this browser's clock is ahead of the server's, in seconds, by the last map message

// The map's message says what time it is at the server, where a node has a time-out.
function netmapTotClock(now) {
  if (typeof now === "number") netmapTotSkew = Date.now() / 1000 - now;
}

// The server's clock: a live key-up says it best (js/talk-time.js), but a node can count with nobody in Last heard.
function netmapTotNow() {
  return talk.skew === null ? Date.now() / 1000 - netmapTotSkew : talkNow();
}

// Make an element a node's warning: its text, or that of the SVG text in it.
function netmapTotMark(mark, tot) {
  mark.classList.add("netmap-tot");
  mark.setAttribute("aria-hidden", "true");
  mark.netmapTot = tot;
  netmapTotShow(mark, netmapTotNow());
  return mark;
}

function netmapTotShow(mark, now) {
  const [text, tone] = netmapTotText(mark.netmapTot, now);
  const words = mark.querySelector("text") || mark;
  if (words.textContent !== text) words.textContent = text;
  mark.classList.toggle("on", text !== "");
  mark.classList.toggle("warn", tone === "warn");
  mark.classList.toggle("over", tone === "over");
}

// The warnings of the maps on the screen, for talkTick: moved on, and how long until the next one turns; null with none counting.
function netmapTotTick() {
  const now = netmapTotNow();
  let wait = null;
  for (const mark of netmapOnScreen().flatMap(({ panel }) => [...panel.querySelectorAll(".netmap-tot")])) {
    netmapTotShow(mark, now);
    const { since, out } = mark.netmapTot;
    if (!out) wait = Math.min(wait ?? 1, 1 - ((((now - since) % 1) + 1) % 1));
  }
  return wait;
}

// The warning on an SVG item, always in a frame on the panel's color, with its left end at `x`.
function netmapTotDraw(tot, x, middle, size) {
  const mark = netmapSvg("g");
  const width = netmapTotWidth(size);
  mark.append(netmapSvg("rect", { x, y: middle - NETMAP_TX.height / 2, width, height: NETMAP_TX.height, rx: 4 }),
    netmapText("tx-text", "", x + width / 2, middle + 4));
  return netmapTotMark(mark, tot);
}

// A part of an item's body that a warning before it covers while it shows (css/netmap.css).
function netmapTotUnder(part) {
  part.classList.add("tot-under");
  return part;
}

function netmapTotWidth({ width }) {
  return Math.ceil(Math.max(...NETMAP_TX.widest.map((text) => width("tx-text", text)))) + 2 * NETMAP_TX.pad;
}

// The same on a card in HTML, in `row`: made when the node has a count and gone with it, so a site with no time-out has none.
function netmapTotCard(row, tot) {
  let mark = row.querySelector(":scope > .netmap-tot");
  if (!tot) {
    mark?.remove();
    return;
  }
  if (!mark) {
    mark = netmapEl("span");
    row.append(mark);
  }
  netmapTotMark(mark, tot);
}

// What is said of it to a screen reader, in the node's name.
function netmapTotSaid({ tot }) {
  return tot?.out ? "timed out" : "";
}

// ---- Drawing ----

function netmapTxWidth({ cards, width }) {
  const pad = cards ? 0 : 2 * NETMAP_TX.pad; // #255: no frame
  return Math.ceil(Math.max(...NETMAP_TX.widest.map((text) => width("tx-text", text)))) + pad;
}

// How wide a talker's pill has to be, from the width it needs without its timer: that goes after its words, or `under`
// them in the phone's taller pills. There it may reach NETMAP_TX.over past a narrow pill's sides, into the gap to the
// next one, so a key-up doesn't wrap the box again; with a "+N" on its right, only past the left. A plain timer
// (#255) is that much narrower than a framed one, and stays on the fill.
function netmapTxPillWidth(node, width, under, size) {
  if (!under) return width + netmapTxWidth(size) + NETMAP_FACE.part;
  const more = netmapMoreRoom(node, size);
  const over = size.cards ? 0 : NETMAP_TX.over;
  return Math.max(width, netmapTxWidth(size) + more - (more ? 1 : 2) * over);
}

// Where a timer under the words of the pill `at` starts: level with them, or in the middle of a pill too narrow for that.
function netmapTxUnder({ width, moreRoom }, size) {
  return Math.min(NETMAP_FACE.pill, (width - moreRoom - netmapTxWidth(size)) / (moreRoom ? 1 : 2));
}

// A timer on the map, in a frame of its own on the panel's color. On a map with cards it is plain bold text on the
// talker's fill (#255), from `x`.
function netmapTxMark(tx, x, middle, size) {
  if (size.cards) {
    const plain = netmapSvg("g", { class: "netmap-tx plain" });
    plain.append(netmapText("tx-text", "", x, middle + 4));
    return talkMark(plain, tx);
  }
  const mark = netmapSvg("g", { class: "netmap-tx" });
  const width = netmapTxWidth(size);
  mark.append(netmapSvg("rect", { x, y: middle - NETMAP_TX.height / 2, width, height: NETMAP_TX.height, rx: 4 }),
    netmapText("tx-text", "", x + width / 2, middle + 4));
  return talkMark(mark, tx);
}

// The same in the line above the map. Hidden from screen readers: the line is a live region, and would be read every second.
function netmapTxLine(tx) {
  const mark = netmapEl("span", "netmap-tx");
  mark.setAttribute("aria-hidden", "true");
  return talkMark(mark, tx);
}

// A pill too narrow for its timer gives up its number or "app" mark first, which its name and the details have, and then
// the timer, not its callsign: the line above the map has every talker's. A name longer than any callsign is cut as it
// always is. Returns its parts and how far they are still too wide.
function netmapTxParts(parts, over, size) {
  if (over <= 0 || !parts.some(([role]) => role === "tx")) return [parts, over];
  const without = (...roles) => {
    const kept = parts.filter(([role]) => !roles.includes(role));
    const freed = parts.filter((part) => !kept.includes(part)).reduce((sum, part) => sum + netmapPartWidth(part, size) + NETMAP_FACE.part, 0);
    return [kept, Math.max(0, over - freed)];
  };
  const timed = without("number", "app");
  const [, call] = parts.find(([role]) => role === "call");
  return timed[1] && netmapWidth("call", call) <= NETMAP_TX.call ? without("tx") : timed;
}

// The timers on show, for talkTick: those of the maps on the screen (the section's line above its map included).
function netmapTxMarks() {
  return new Set(netmapOnScreen().flatMap(({ panel }) => [...panel.querySelectorAll(".netmap-tx")]));
}
