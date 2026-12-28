// Fork feature (network map, #187): the traffic on the network map, so that it is clear at a glance who
// is talking and where the audio goes. Three marks, which differ without their color too:
// - the talker is filled, with a glow and its timer (js/netmap-timer.js);
// - the audio's path is thick, with dashes running from the talker to its hub and out again;
// - what receives the audio (a card, a rail, a box) has an outline in its color and keeps its own fill.
// All of it comes from the message's `talkers` and `audio`; the page works out nothing about who hears whom.
//
// A card has a line of its own already. A talker in a box gets one here, from its pill to the hub or repeater that hears
// it, beside the box's line, which is for the audio going out to the box. It is the pill's `line` in the layout, and
// netmapTalkerLines is the only place that works one out; on the map it is an item of its own, under the pills, since
// nothing that cuts off a pill may cut off its line (js/netmap-crowd.js). A box a filter hides has no pills: the count on its
// rail or card names the talker, and the path starts there. Fork feature (traffic lines, #288): in a
// hub's box on a map with cards js/netmap-lines.js says where it leaves its pill, above the box's listeners' line.
//
// Loaded after netmap-phone.js and before netmap-crowd.js, netmap-timer.js and netmap.js, whose functions it uses only when called. The
// layout half changes neither the page nor netmapState, and reads only what netmap-layout.js's does.

const NETMAP_TALKER = {
  corner: 10, // from a pill's corner to where its line leaves through its top or bottom
  own: 5, // the lane of a talker in a repeater's own links, from its card's left edge; the box's own is NETMAP_HANG
};
// How far an arrowhead on the path reaches past the line's end: the line is as wide as the head is near its tip.
const NETMAP_TIP = 5;

// ---- Layout ----

// Give each talker in `box` its line. `way(leave, pill, index)` returns it, from the pill to the hub: leave("left") or
// leave("right") is the line's start, out of the pill and level with where it crosses that side of the box.
// js/netmap-layout.js and js/netmap-phone.js know the way on from there. `taken`: the heights between two rows where another line is.
function netmapTalkerLines(out, box, way, taken = new Set()) {
  const pills = box.pills.map((key) => out.pills.get(key));
  const talking = pills.filter((pill) => pill.sends);
  const exits = new Map();
  talking.forEach((pill, index) => {
    pill.line = way((side) => {
      if (box.lined) return netmapLinedExit(pill, box, pills); // in a hub's box on a map with cards (js/netmap-lines.js)
      const exit = netmapTalkerExit(pill, pills, side, box.gap, taken);
      exits.set(pill, { side, exit });
      return exit;
    }, pill, index);
  });
  if (!box.scroll || box.lined) return;
  // Where one starts in a box that scrolls depends on the others, so all their exits have to be known first.
  const starts = netmapCrowdTalkers(box, exits);
  talking.forEach((pill, index) => {
    pill.line = way(() => starts.get(pill), pill, index);
  });
}

// Straight out of the pill at that end of its row. Any other leaves through its top into the space above the row, or
// through its bottom where another talker's line has that one, so no line runs over a pill.
function netmapTalkerExit(pill, pills, side, gap, taken) {
  const left = side === "left";
  const edge = left ? pill.x : pill.x + pill.width;
  const last = !pills.some((other) => other.y === pill.y && (left ? other.x < pill.x : other.x > pill.x));
  if (last) return [[edge, pill.y + pill.height / 2]];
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

const netmapTethers = new WeakMap(); // a talker's line to the frame it is drawn again in

// The line of the pill `key`, an item in its box's place, so it goes with it when the whole band slides. A talker's pill
// slides to the front of its box, and its line belongs to both ends: until the pill is in its place, the line is drawn
// again each frame, from where the pill is now to the same spot at the hub. The last drawing is of the line in its own
// place, with nothing left of the slide in it.
function netmapDrawTalkerLine(map, element, key, layout) {
  cancelAnimationFrame(netmapTethers.get(element));
  const at = layout.pills.get(key);
  const box = layout.boxes.get(at.box);
  const draw = () => {
    const stray = netmapStray(map, element, key, at, box);
    const sliding = Math.max(...stray.map(Math.abs)) > 0.5;
    const [dx, dy] = sliding ? stray : [0, 0];
    let start = at.line[0][1] + dy;
    if (box.scroll) { // no further than the box shows its pill
      const { top, bottom } = netmapCrowdSight(box);
      start = Math.min(Math.max(start, top - box.gap / 2), bottom + box.gap / 2);
    }
    // Fork feature (traffic lines, #290): on a phone it goes straight across to its lane from where the pill is.
    if (box.sided) netmapDrawSpineTalker(map, element, box, at, at.away ? at.line : at.line.map(([x, y], index) => (index < 2 ? [x + (index ? 0 : dx), y + dy] : [x, y])));
    else netmapWire(map, element, box, at.line, { flow: "in", moved: at.away ? [0, 0] : [dx, start - at.line[0][1]] });
    if (sliding) netmapTethers.set(element, requestAnimationFrame(() => element.isConnected && draw()));
  };
  draw();
}

// How far a pill still is from its place in its box.
function netmapStray(map, line, key, at, box) {
  const pill = netmapItem(map, `pill ${key}`); // made here if the line is drawn first
  if (Boolean(pill.closest(".netmap-crowd")) !== Boolean(box.scroll)) return [0, 0]; // about to go to its place at once
  if (box.scroll) return netmapOffset(pill, netmapCrowdSpot(box, at));
  const [own, frame] = [netmapOffset(pill, at), netmapOffset(line, box)];
  return [own[0] - frame[0], own[1] - frame[1]];
}

// How far an item still is from its place, while it slides there.
function netmapOffset(element, { x, y }) {
  if (!element.isConnected) return [0, 0];
  const { m41, m42 } = new DOMMatrixReadOnly(getComputedStyle(element).transform);
  return [m41 - x, m42 - y];
}
