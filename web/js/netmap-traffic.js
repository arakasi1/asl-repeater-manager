// Fork feature (network map, arakasi1/sm-elite#187): the traffic on the network map, so that it is clear at a glance who
// is talking and where the audio goes. Three marks, which differ without their color too:
// - the talker is filled, with a glow and its timer (js/netmap-timer.js);
// - the audio's path is thick, with dashes running from the talker to its hub and out again;
// - what receives the audio (a card, a rail, a box) has an outline in its color and keeps its own fill.
// All of it comes from the message's `talkers` and `audio`; the page works out nothing about who hears whom.
//
// A card has a line of its own already. A talker in a box gets one here, from its pill to the hub or repeater that hears
// it, beside the box's line, which is for the audio going out to the box. It is the pill's `line`, like any other
// item's, and netmapTalkerLines is the only place that works one out. A box a filter hides has no pills: the count on its
// rail or card names the talker, and the path starts there.
//
// Loaded after netmap-phone.js and before netmap-timer.js and netmap.js, whose functions it uses only when called. The
// layout half touches neither the page nor netmapState.

const NETMAP_TALKER = {
  corner: 10, // from a pill's corner to where its line leaves through its top or bottom
  own: 5, // the lane of a talker in a repeater's own links, from its card's left edge; the box's own is NETMAP_HANG
};
// How far an arrowhead on the path reaches past the line's end: the line is as wide as the head is near its tip.
const NETMAP_TIP = 5;

// ---- Layout ----

// Give each talker in `box` its line. `way(leave, pill, index)` returns it, from the pill to the hub: leave("left") or
// leave("right") is the line's start, out of the pill and level with where it crosses that side of the box.
// js/netmap-layout.js and js/netmap-phone.js know the way on from there.
function netmapTalkerLines(out, box, way) {
  const pills = box.pills.map((key) => out.pills.get(key));
  const taken = new Set();
  pills.filter((pill) => pill.sends).forEach((pill, index) => {
    pill.line = way((side) => netmapTalkerExit(pill, pills, side, box.gap, taken), pill, index);
  });
}

// Straight out of the pill at that end of its row. Any other leaves through its top into the space above the row, or
// through its bottom where another talker's line has that one, so no line runs over a pill.
function netmapTalkerExit(pill, pills, side, gap, taken) {
  const left = side === "left";
  const edge = left ? pill.x : pill.x + pill.width;
  if (!pills.some((other) => other.y === pill.y && (left ? other.x < pill.x : other.x > pill.x))) return [[edge, pill.y + pill.height / 2]];
  const ways = [[pill.y, pill.y - gap / 2], [pill.y + pill.height, pill.y + pill.height + gap / 2]];
  const [from, level] = ways.find(([, to]) => !taken.has(to)) || ways[0];
  taken.add(level);
  const x = edge + (left ? NETMAP_TALKER.corner : -NETMAP_TALKER.corner);
  return [[x, from], [x, level]];
}

// On from `exit` to the lane at `x`, and along it to the height `end`.
function netmapTurn(exit, x, end) {
  return [...exit, [x, exit.at(-1)[1]], [x, end]];
}

// ---- Drawing ----

const netmapTethers = new WeakMap(); // a talker's pill to the frame its line is drawn again in

// A pill's line, if it has one. A talker's pill slides to the front of its box, and its line belongs to both ends: until
// the pill is in its place, the line is drawn again each frame, from where the pill is now to the same spot at the hub.
function netmapDrawTalkerLine(element, at, layout, live) {
  cancelAnimationFrame(netmapTethers.get(element));
  element.querySelector(":scope > .wire").classList.toggle("none", !at.line);
  if (!at.line) return;
  const box = live.map.items.get(`box ${at.box}`);
  const draw = () => {
    // Against its box: when the whole band slides, the line goes with it.
    const [pill, frame] = [netmapOffset(element, at), netmapOffset(box, layout.boxes.get(at.box))];
    const moved = [pill[0] - frame[0], pill[1] - frame[1]];
    netmapWire(live.map, element, at, at.line, { flow: "in", moved });
    if (moved.some((by) => Math.abs(by) > 0.5)) netmapTethers.set(element, requestAnimationFrame(draw));
  };
  draw();
}

// How far an item still is from its place, while it slides there.
function netmapOffset(element, { x, y }) {
  if (!element.isConnected) return [0, 0];
  const { m41, m42 } = new DOMMatrixReadOnly(getComputedStyle(element).transform);
  return [m41 - x, m42 - y];
}
