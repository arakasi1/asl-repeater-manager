// Fork feature (network map, arakasi1/sm-elite#163): how long the talker has been talking. Each talker on the map has a
// timer, "2:41", on its card, rail or pill and in the section's "On the air" line above the map, counting from the start
// of its key-up. With a `timeout` in nodes.ini it warns before that node's own
// time-out cuts the talker off: for the last 30 s (half of a limit of 30 s or less) it says how long is left, and then
// "timed out?" until the key drops. How long they have talked, the words and the tick are js/talk-time.js's, shared
// with Last heard's Now row.
//
// The limit is the talker's own node's: one of ours has its own, and a station has that of the node of ours that hears
// it, the lowest where several do, since the first to time out cuts it off there. So a station shows one time
// wherever it is drawn.
//
// A timer counts by its text alone: nothing is drawn or measured again, so each has room for the widest thing it says.
// Screen readers get who is talking from the names and the line above the map, not the seconds.
//
// Loaded after netmap-layout.js and before netmap.js; uses netmap.js's and talk-time.js's functions,
// netmap-watch.js's netmapOnScreen and netmap-dialed.js's netmapCardsPage only when called.

const NETMAP_TX = { height: 17, pad: 6, over: 6, call: 110, widest: ["00:00 left", "timed out?"] };

// The map's nodes, each talker's with `tx`: who it is, when it keyed up, and its limit in seconds (0 for none).
function netmapTimed(data, nodes) {
  const since = new Map((data.talkers || []).filter((talker) => talker.since).map((talker) => [talker.node, talker.since]));
  const limits = new Map(nodes.map((node) => [node.id, node.timeout || 0]));
  const limit = (node) => {
    if (node.ours) return limits.get(node.id);
    const heard = (data.audio || []).filter(([from]) => from === node.id).map(([, to]) => limits.get(to)).filter(Boolean);
    return heard.length ? Math.min(...heard) : 0;
  };
  return nodes.map((node) => (since.has(node.id) ? { ...node, tx: { node: node.id, since: since.get(node.id), limit: limit(node) } } : node));
}

// ---- Drawing ----

function netmapTxWidth() {
  const pad = netmapCardsPage() ? 0 : 2 * NETMAP_TX.pad; // Fork feature (map while talking, arakasi1/sm-elite#255): no frame
  return Math.ceil(Math.max(...NETMAP_TX.widest.map((text) => netmapWidth("tx-text", text)))) + pad;
}

// How wide a talker's pill has to be, from the width it needs without its timer: that goes after its words, or `under`
// them in the phone's taller pills. There it may reach NETMAP_TX.over past a narrow pill's sides, into the gap to the
// next one, so a key-up doesn't wrap the box again; with a "+N" on its right, only past the left. A plain timer
// (arakasi1/sm-elite#255) is that much narrower than a framed one, and stays on the fill.
function netmapTxPillWidth(node, width, under) {
  if (!under) return width + netmapTxWidth() + NETMAP_FACE.part;
  const more = netmapMoreRoom(node);
  const over = netmapCardsPage() ? 0 : NETMAP_TX.over;
  return Math.max(width, netmapTxWidth() + more - (more ? 1 : 2) * over);
}

// Where a timer under a pill's words starts: level with them, or in the middle of a pill too narrow for that.
function netmapTxUnder(node, width) {
  const more = netmapMoreRoom(node);
  return Math.min(NETMAP_FACE.pill, (width - more - netmapTxWidth()) / (more ? 1 : 2));
}

// A timer on the map, in a frame of its own on the panel's color: the warning colors don't read on the talker's fill.
// Fork feature (map while talking, arakasi1/sm-elite#255): on a page whose maps have cards it is plain bold text on the
// fill, from `x`, and near a time-out its warning color has a rim of the panel's color (css/netmap-talk.css) instead.
function netmapTxMark(tx, x, middle) {
  if (netmapCardsPage()) {
    const plain = netmapSvg("g", { class: "netmap-tx plain" });
    plain.append(netmapText("tx-text", "", x, middle + 4));
    return talkMark(plain, tx);
  }
  const mark = netmapSvg("g", { class: "netmap-tx" });
  const width = netmapTxWidth();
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

// The timers on show, for talkTick: those of the maps on the screen (the section's line above its map included).
function netmapTxMarks() {
  return new Set(netmapOnScreen().flatMap(({ panel }) => [...panel.querySelectorAll(".netmap-tx")]));
}
