// Fork feature (traffic lines, #286): on a map with cards (body.map-main, and the map-only page of a site
// with hubs) every node has a line of its own to its hub, and no line carries audio both ways, but one between two joined hubs
// with a talker on each side. A talker's line runs from whoever is talking to the hub that hears them, in the talking
// colors; a listeners' line runs from the hub out to who gets its audio, in the listeners' color, --hear-edge, which falls back
// to the theme's Network color (GLOSSARY.md).
// Color, width and arrowheads are css/netmap-lines.css's. The arrowheads say the way with reduced motion too.
//
// Fork feature (traffic lines, #287): a hub's repeater and bridge cards, on its left, each have one
// straight line to it, halfway down the card: the card's `line` in js/netmap-layout.js, drawn in the card's own item, so
// it slides with it. It is one item in one place, whose state gives its color and direction: thin and gray at rest, the
// listeners' line while the card gets the hub's audio, the talker's while the card sends its own. A bridge kept out of the
// hub has no line. The node a hub dialed out to alone (js/netmap-dialed.js) has the same kind of line, on the right.
//
// Fork feature (traffic lines, #288): a hub's boxes of pills (Linked nodes, App users, and Linked out with
// two or more) are `lined`. The listeners' line of such a box runs along under each row, with a stub up into each pill. The
// top-most one, under the first row that holds someone who isn't talking, goes straight on through the box's edge to the
// hub; the lower ones hang off a line down the box's left padding, which starts there. Nothing of it is above that row, and
// talkers are at the front of their box, so their own lines (js/netmap-traffic.js) are all above it and none crosses it:
// the first talker of a row leaves by its left end, each further one through its top and left above the row. A talker has
// no stub, on a hub that doesn't hear them either, so nobody has two lines, and a box with only talkers in it has no
// listeners' line.
//
// The listeners' line is cut at each stub and each row, and each piece is an item of its own that knows who is beyond it
// (netmapLineSides), so it is lit only as far as someone gets the audio. A stub is placed at its pill's place, so it
// slides with it. In a box that scrolls (js/netmap-crowd.js) the pieces are in the scrolling drawing with the pills, and
// only the rows wholly in view have theirs (#280), so there the top-most is the first such row; the way on
// to the hub is in the map's drawing, and follows it as the box scrolls.
//
// Fork feature (traffic lines, #289): two joined hubs next to each other have a straight line between
// their boxes, as long as a card's, so the gap between the two is wider than between other bands. It is thin and gray at
// rest, and a talker's line, in the talking colors, while audio passes between the two. A join of two that aren't next to
// each other is a bracket round the side (js/netmap-layout.js's netmapPlaceJoins) that looks the same. Both are drawn in the
// lower hub's item, so they slide with it.
//
// The phone's form has them down both sides of a hub's band instead (js/netmap-spine.js, #290), where
// netmapDrawGroupLine draws the listeners' line too.
//
// Loaded after netmap-spine.js and before netmap.js; uses netmap.js's, netmap-layout.js's, netmap-crowd.js's, netmap-far.js's
// and netmap-spine.js's functions only when called. The layout half changes neither the page nor netmapState.

const NETMAP_LINE = {
  clear: 4, // from the end of a line, or its arrowhead's tip, to the card or pill there
  head: { long: 8, wide: 10 }, // the arrowhead into a card or pill
  // A lined box, for netmapPlaceBox. lane: its left padding is this much wider, for the line down it; lead: its name is this
  // much higher above its first row, for a second talker's line; rows: between two rows; foot: from the last row's foot to
  // the box's. The last two hold a row's drop and room under its line.
  lane: 9, lead: 14, rows: 34, foot: 28,
  drop: 18, // from a row's foot to its line: an arrowhead, and enough of the stub under it to see it turn
  stub: 16, // from a pill's left edge to its stub, past an app user's round end
  below: 8, // from a row's line to the foot of a box that scrolls, at least
  over: 10, // from a row's top up to the line of its second talker
  apart: 12, // between the lines of two talkers above a row or at a box's edge, and so between their joints on the hub
  branch: 16, // the room for branches' lines over a row, all there is under the line above it, and under a row's talkers
};

// NETMAP_JOIN (js/netmap-layout.js) for the brackets here. clear: also from one to a card beside it; end: past the round
// corner of a hub's box; head: above a hub's first card line, from the first of the brackets that meet it there to the last.
const NETMAP_JOIN_LINE = { reach: 16, lane: 12, end: 14, clear: 8, turn: 12, head: 36, lined: true };
// The arrowheads on a join's line. phone: how wide on a phone, beside another lane, and slim: with the lanes closest;
// apart: between the two of them with a talker on each side.
const NETMAP_JOIN_WAY = { long: 11, wide: 15, phone: 13, slim: 11, apart: 6 };

// ---- Layout ----

// The straight line of each join of two neighbors, down the middle of the hubs' column, where none of their cards, boxes,
// branches or lines are: from the lower one's head to the upper one's foot, kept with the lower one as a bracket is.
function netmapPlaceStraightJoins(out, joins, { railX, rail }) {
  const x = railX + rail / 2;
  for (const { link, lower, upper } of joins.filter(({ straight }) => straight)) {
    const [below, above] = [lower, upper].map((index) => out.rails.get(out.bands[index].id));
    below.joins.push({ link, to: above.band, lined: true, line: [[x, below.y], [x, above.y + above.height]] });
  }
}

// These pills by row, from the top.
function netmapPillRows(pills) {
  return [...new Set(pills.map(({ y }) => y))].sort((a, b) => a - b).map((y) => pills.filter((pill) => pill.y === y));
}

// Make room in `box`, just placed, above a row for all its talkers' lines: between two rows there is always room for two of
// them, above the first for one, so only a third or fourth talker in one row moves anything.
function netmapLinedRoom(out, box) {
  let down = 0;
  netmapPillRows(box.pills.map((name) => out.pills.get(name))).forEach((row, index) => {
    const further = row.filter(({ sends }) => sends).length - 1;
    down += NETMAP_LINE.apart * Math.max(0, further - (index ? 2 : 1));
    for (const pill of row) pill.y += down;
  });
  box.height += down;
}

// The pieces of the listeners' line of the lined `box`, in box.lines; `hub` is where the hub's edge is. A piece's `line`
// runs from its far end toward the hub, and its place is where that starts, unless it slides with its pill. `crop`: what
// must be in view for it to show.
function netmapGroupLines(out, box, hub) {
  const { drop, stub, below, lane } = NETMAP_LINE;
  const inside = Boolean(box.scroll);
  const spine = box.x + (NETMAP_BOX.pad + lane) / 2;
  const names = new Map(box.pills.map((name) => [out.pills.get(name), name]));
  const group = out.pills.get(box.pills[0]).box;
  const rows = netmapPillRows([...names.keys()].filter(({ talks }) => !talks));
  const spots = rows.map(([{ y, height }]) => ({ level: y + height + drop, crop: { top: y, bottom: y + height + drop + below } }));
  box.lines = [];
  const piece = (name, line, beyond, more = {}) => box.lines.push({
    key: `line hear ${group} ${name}`, band: box.band, hub: box.owner, inside, line, beyond: beyond.map(({ id }) => id),
    mode: beyond.every(({ link }) => link.mode === "connecting") ? "connecting" : "", // dotted, as any such line is
    x: Math.min(...line.map(([x]) => x)), y: Math.min(...line.map(([, y]) => y)), ...more,
  });
  if (!rows.length) return;
  // In a box that scrolls it is drawn level with the box's top, and moved down to its row (netmapLinedView).
  const from = inside ? box.y : spots[0].level;
  piece("out", [[spine, from], [hub, from]], rows.flat(), { inside: false, out: true, lined: true, ...(inside ? { spots } : {}) });
  rows.forEach((row, index) => {
    const { level, crop } = spots[index];
    if (index) piece(`down ${index}`, [[spine, level], [spine, spots[index - 1].level]], rows.slice(index).flat(), { crop: { ...crop, top: spots[index - 1].crop.top } });
    row.forEach((pill, nth) => {
      const x = pill.x + stub;
      piece(`row ${index} ${nth}`, [[x, level], [nth ? row[nth - 1].x + stub : spine, level]], row.slice(nth), { crop });
      piece(`stub ${names.get(pill)}`, [[x, pill.y + pill.height], [x, level]], [pill], { crop, x: pill.x, y: pill.y, stub: true });
    });
  });
  if (inside) netmapLinedView(box, box.scroll.by);
}

// Which pieces of a lined `box` that scrolls are left out with it scrolled `by`, and how far down its way to the hub is:
// level with its first row wholly in view.
function netmapLinedView(box, by) {
  for (const at of box.lines) {
    if (!at.out) {
      at.cut = netmapRowCut(box, at.crop, by);
      continue;
    }
    const first = at.spots.find(({ crop }) => !netmapRowCut(box, crop, by));
    at.cut = !first;
    at.down = first ? first.level - by - box.y : 0;
  }
}

// Fork fix (crowded boxes, #280): whether these heights aren't all in view in `box`, which scrolls, with it
// scrolled `by`.
function netmapRowCut(box, { top, bottom }, by) {
  const view = netmapCrowdView(box);
  return top < view.y + by || bottom > view.y + view.height + by;
}

// The nearest height to `level` where a talker's line can leave a `box` that scrolls, the `nth` from the top of `count`, which
// keep their order and their distance there. `spare`: how far it may be past where the pills show.
function netmapHeldLevel(box, level, nth, count, spare = 0) {
  const { apart } = NETMAP_LINE;
  const { top, bottom } = netmapCrowdSight(box);
  return Math.min(Math.max(level, top - spare + apart * nth), bottom + spare - apart * (count - 1 - nth));
}

// Where the line of a talker in a lined `box`, of all its `pills`, starts (netmapTalkerExit for the other boxes). In a box
// that scrolls it stays with its pill, and with that out of view is at the box's edge (netmapHeldLevel).
function netmapLinedExit(pill, box, pills) {
  const { clear, over, apart } = NETMAP_LINE;
  const talking = pills.filter(({ sends }) => sends);
  const row = talking.filter(({ y }) => y === pill.y);
  const nth = row.indexOf(pill);
  const x = pill.x + NETMAP_TALKER.corner;
  const exit = nth ? [[x, pill.y - clear], [x, pill.y - over - apart * (nth - 1)]] : [[pill.x - clear, pill.y + pill.height / 2]];
  if (!box.scroll) return exit;
  const { by } = box.scroll;
  const higher = talking.filter(({ y }) => y < pill.y).length + row.length - 1 - nth; // how many have their line above it
  const level = exit.at(-1)[1] - by;
  const held = netmapHeldLevel(box, level, higher, talking.length, box.gap / 2);
  const beside = held - (pill.y - by);
  pill.away = nth ? held !== level : beside < clear || beside > pill.height - clear;
  return pill.away ? [[box.x, held]] : exit.map(([px, py]) => [px, nth ? py - by : held]);
}

// Where a branch's line leaves a pill of a lined box that isn't the last in its row (netmapBranchExit): up from its chip and
// over the row, where no line is but those of the row's further talkers, which go left. With one of those right of it, whose
// line is in its way, it goes under the talkers instead, which have no stubs, and up between the last of them and the next.
// With several `open` in a row the order of their heights keeps them apart.
function netmapLinedBranch(pill, pills, open) {
  const inRow = (list) => list.map(([, other]) => other).filter((other) => other.box === pill.box && other.y === pill.y).sort((a, b) => a.x - b.x);
  const row = inRow(pills);
  const last = row.findLastIndex(({ sends }) => sends);
  const going = inRow(open).filter((other) => other !== row.at(-1));
  const under = going.filter((other) => row.indexOf(other) < last);
  const over = [...going.filter((other) => other === row[last]), ...[...under].reverse(), ...going.filter((other) => row.indexOf(other) > last)];
  const share = (list, at) => (list.length - list.indexOf(at)) / (list.length + 1);
  const { branch } = NETMAP_LINE;
  const { clear, lane, few } = NETMAP_BRANCH;
  // Over a box's first row there is only its name, further up: with more than a few open they keep clear of the row there.
  const first = !pills.some(([, other]) => other.box === pill.box && other.y < pill.y);
  const step = Math.min(lane, (branch - clear) / Math.max(1, over.length - 1));
  const higher = first && open.length > few ? clear + step * (over.length - 1 - over.indexOf(pill)) : branch * share(over, pill);
  const level = pill.y - higher;
  const more = netmapMoreSpot(pill);
  const x = pill.x + more.x + more.width / 2;
  if (!under.includes(pill)) return [[x, pill.y + NETMAP_MORE.inset], [x, level]];
  const low = pill.y + pill.height + branch * share(under, pill);
  const down = [[x, pill.y + netmapChipRow(pill) - NETMAP_MORE.inset], [x, low]];
  const next = row[last + 1];
  if (!next) return down;
  const end = row[last].x + row[last].width;
  const up = end + (next.x - end) * share(under, pill);
  return [...down, [up, low], [up, level]];
}

// ---- Drawing ----

// Which ways the audio goes along a line: `inward`, one of those beyond it sends to the hub; `outward`, one of those it
// carries the hub's audio out to gets it.
function netmapLineSides({ hub, beyond }, { audio }) {
  return { inward: beyond.some((id) => audio.has(`${id}>${hub}`)), outward: beyond.some((id) => audio.has(`${hub}>${id}`)) };
}

// An arrowhead's shape, pointing at the start of the straight piece [[ax, ay], [bx, by]], its tip `clear` short of it.
function netmapLineHead([[ax, ay], [bx, by]], { clear, long, wide }) {
  const length = Math.hypot(bx - ax, by - ay);
  const [ux, uy] = [(bx - ax) / length, (by - ay) / length];
  const point = (along, aside) => `${ax + ux * along - uy * aside} ${ay + uy * along + ux * aside}`;
  return `M${point(clear + long, wide / 2)}L${point(clear, 0)}L${point(clear + long, -wide / 2)}z`;
}

// The arrowhead of a line into what is at the start of `piece`, shown while its wire is `pointed`.
function netmapLineTip(wire, piece) {
  const { clear, head } = NETMAP_LINE;
  let tip = wire.querySelector(":scope > .line-in");
  if (!tip) {
    tip = netmapSvg("path", { class: "line-in" });
    wire.append(tip);
  }
  tip.setAttribute("d", netmapLineHead(piece, { clear, ...head }));
}

// Which of its two nodes only listens, on a listen-only `link`, or "".
function netmapListener(link) {
  return (link?.mode === "monitor" && link.listener) || "";
}

// The line to its hub of a card, or of a pill alone in its box (js/netmap-dialed.js), in that item. A listen-only link has
// an arrowhead at the end that listens, at rest too: at the card's end it is the one the listeners' line has there, so a
// line never has two.
function netmapDrawCardTraffic(element, id, at, live, link = at.link) {
  const wire = element.querySelector(":scope > .wire");
  const { inward, outward } = netmapLineSides({ hub: at.band, beyond: [id] }, live);
  const flow = inward ? "in" : outward ? "out" : "";
  const listener = netmapListener(link);
  const pointed = flow === "out" || (listener === id && !flow);
  const { clear, head } = NETMAP_LINE;
  const [[x, y], hub] = at.line;
  // Under an arrowhead the line stops inside its base, or it would show round the tip.
  const line = [[x + Math.sign(hub[0] - x) * (clear + (pointed ? head.long - 1 : 0)), y], hub];
  netmapWire(live.map, element, at, line, { link: listener === id ? null : link, flow, id });
  wire.classList.add("card-line");
  wire.classList.toggle("hear", flow === "out");
  wire.classList.toggle("pointed", pointed);
  netmapLineTip(wire, [[x - at.x, y - at.y], [hub[0] - at.x, y - at.y]]);
  // A talker's line has its arrowhead halfway, over its dashes, where a listen-only link's at the hub doesn't say the way. A
  // listeners' line has the one into the card.
  const way = line.map(([px, py]) => [px - at.x, py - at.y]);
  netmapSpineArrow(wire, way, flow === "in" && !listener ? "in" : "", NETMAP_SPINE.arrow);
}

// The arrowhead of a join's line, along `points` the way the audio goes: halfway, and one each way with a talker on each
// side. On a bracket it is on the longest piece, or on one `round` some cards on the piece in the gap below its upper hub,
// as there is less room beside the cards. None on a join that isn't a traffic line (the section map's), or with a listen-only
// join's own arrowhead (`flow` is "" for it).
function netmapDrawJoinWay(wire, points, flow, { lined, round, gap, slim }) {
  let way = wire.querySelector(":scope > .join-way");
  if (!lined || !flow) {
    way?.remove();
    return;
  }
  if (!way) {
    way = netmapSvg("path", { class: "join-way" });
    wire.append(way);
  }
  const from = round ? (flow === "in" ? 4 : 2) : points.length / 2 - 1;
  let [start, end] = points.slice(from, from + 2);
  const { long, apart } = NETMAP_JOIN_WAY;
  const wide = NETMAP_JOIN_WAY[slim ? "slim" : gap ? "phone" : "wide"];
  if (gap) [start, end] = (end[1] > start[1] ? gap : [...gap].reverse()).map((y) => [start[0], y]);
  const half = netmapSpineLength([start, end]) / 2;
  const heads = flow === "both" ? [[start, end], [end, start]] : [[end, start]];
  const clear = flow === "both" ? half - long - apart / 2 : half - long / 2;
  way.setAttribute("d", heads.map((piece) => netmapLineHead(piece, { clear, long, wide })).join(""));
}

// Add the listeners' line of a lined box to the map before its pills, so it is under them: add for the map's drawing, put
// for the box's scrolling one (js/netmap.js's netmapDrawBands).
function netmapAddGroupLines(add, put, at, live) {
  for (const item of at.lines || []) (item.inside ? put : add)(at.band, item.key, item, (element) => netmapDrawGroupLine(element, item, live));
}

// A piece of it: thin and gray, or lit in the listeners' color while someone beyond it gets the hub's audio. A stub then
// has its arrowhead into its pill, and the way from the hub one halfway.
function netmapDrawGroupLine(element, at, live) {
  const flow = netmapLineSides(at, live).outward ? "out" : "";
  const wire = element.querySelector(":scope > .wire");
  element.setAttribute("class", `group-line${at.out ? " from-hub" : ""}${at.cut ? " cut" : ""}`);
  wire.classList.toggle("hear", Boolean(flow));
  const pointed = Boolean(at.stub && (flow || at.points)); // points: at rest, a listen-only link's (js/netmap-spine.js)
  wire.classList.toggle("pointed", pointed);
  if (at.out) {
    netmapAttrs(wire, { transform: netmapLinedDown(at) });
    netmapWire(live.map, element, at, netmapLaneEnd(at, flow, 0), { link: { mode: at.mode }, flow });
    return;
  }
  const line = netmapLaneEnd(at, flow, 1).map(([x, y]) => [x - at.x, y - at.y]);
  if (at.stub) {
    const [[ax, ay], [bx, by]] = line;
    netmapLineTip(wire, at.points === "out" && !flow ? [line[1], line[0]] : line);
    const { clear, head } = NETMAP_LINE;
    const short = clear + (pointed && at.points !== "out" ? head.long - 1 : 0); // under an arrowhead it stops inside its base, as a card's does
    line[0] = [ax + Math.sign(bx - ax) * short, ay + Math.sign(by - ay) * short];
  }
  netmapDrawWire(live.map, wire, netmapPath(line.reverse()), { mode: at.mode, flow, arrow: false });
}

// Its line, which on a phone ends against the one down the side at its `end`th point (js/netmap-spine.js), not over that one's
// dashes: by half its width, and as much for its own square end.
function netmapLaneEnd({ line, lane }, flow, end) {
  if (!lane) return line;
  return line.map((point, index) => (index === end ? [point[0] - (flow ? 3.5 : 2), point[1]] : point));
}

function netmapLinedDown({ spots, down }) {
  return spots ? `translate(0 ${down})` : null;
}

// As such a box scrolls (js/netmap-crowd.js's netmapCrowdScrolled), for the boxes of the map's last `layout`: which pieces
// show, and where the way to the hub is, are all that changes.
function netmapLinedScrolled(map, layout) {
  for (const [key, crowd] of map.crowds) {
    const box = layout.boxes.get(key);
    if (!box?.lines) continue;
    netmapLinedView(box, crowd.scrollTop);
    for (const at of box.lines) {
      const element = map.items.get(at.key);
      element?.classList.toggle("cut", at.cut);
      if (at.out && element) netmapAttrs(element.querySelector(":scope > .wire"), { transform: netmapLinedDown(at) });
    }
  }
}

// The key's entries (js/netmap-key.js), each a line as the map draws it with its arrowhead: a talker's halfway, a
// listeners' at what gets the audio.
function netmapLineKey(item) {
  const line = (className, d) => netmapSvg("path", { class: className, d });
  return [
    item("Talker's line", "send", line("key-path", "M1 7H27"), line("key-audio key-line", "M1 7H27"), line("key-way", "M10 0L18.5 7L10 14z")),
    item("Listeners' line", "hear", line("key-hear", "M1 7H19"), line("key-in", "M18 1.5L27 7L18 12.5z")),
  ];
}
