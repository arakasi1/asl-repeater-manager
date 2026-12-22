// Fork feature (map while talking, arakasi1/sm-elite#259): the phone's form of a map with cards (body.map-main, and the
// map-only page of a site with hubs), one column that reads down. The section map's phone form is js/netmap-phone.js's.
//
// Fork feature (traffic lines, arakasi1/sm-elite#290): a hub's band is its repeaters' and its bridge's cards, the hub, then
// its boxes, all in one column, with the lines down both sides of it: the talkers' on the left, the listeners' on the right.
// Both meet the hub's box on their own side, and go up from there to the cards and down to the pills, so nothing goes in
// under the hub's foot and the two never meet.
//
// - The listeners' line goes straight across into the right end of each card and pill, with an arrowhead while it carries
//   the audio. It is thin and gray at rest. It is cut at each of those, and each piece knows who is beyond it, so a stretch
//   is lit only where the audio goes on to someone. A pill that talks has none, on a hub that doesn't hear it either, nor
//   has a card its hub hears, and the line down the side ends at the last of the others.
// - A talker's line leaves its card's or pill's left end and turns along the side to the hub. With two talking on one side
//   of the hub the further one's line ends where the nearer one's comes in.
//
// A join of two hubs has a lane left of the talkers' lines, and meets each hub's box between where the talkers above it and
// those below come in, so it crosses neither. A repeater's own links hang under its card, from its foot. A box has one pill
// to a row, and an open branch is right under its pill, in the box: beside it there is no way down but across the lines.
//
// In a box that scrolls (js/netmap-crowd.js) only the pills wholly in view have a listeners' line, and a talker's starts at
// the box's edge once its pill is out of view. These lines are in the map's drawing, so they are worked out and drawn again
// as it scrolls (netmapSpineScrolled).
//
// Loaded after netmap-phone.js and before netmap.js; uses their functions, netmap-layout.js's, netmap-dialed.js's,
// netmap-crowd.js's and netmap-lines.js's only when called. The layout half changes neither the page nor netmapState, and reads only what netmap-layout.js's does.

const NETMAP_SPINE = {
  edge: 9, // from the stage's edge to the lane beside it
  apart: 15, // between two lanes side by side, and two joints on a hub's box
  lane: 22, // from a lane to the column: an arrowhead, clear of its card, and enough of the line to see where it comes from
  least: 260, tight: { apart: 12, lane: 18 }, // where the column would be narrower than a card's words need, the lanes take less
  inside: 13, // how much wider a box's right padding is, for the arrowheads into its pills
  gap: 12, // between two things in the column, and round an open branch
  indent: 18, stub: 16, under: 20, // a repeater's own links: their line, from the card's left edge, their box, from it, and from the card's foot
  corner: 14, // from the end of a hub's box to the first of its joints
  arrow: 24, // the shortest piece of a line that gets an arrowhead
  small: 0.73, // the size of an arrowhead with another line 12 beside it, to its full one: 4 clear
};

// ---- Layout ----

// netmapPhoneLayout's answer where the map has cards. `net` is netmapGroups's and `joins` netmapPlanJoins's.
function netmapSpineLayout(net, joins, data, stage, size) {
  const { least, pad } = NETMAP_PHONE;
  const { edge } = NETMAP_SPINE;
  const hidden = netmapHiding(stage);
  const width = Math.max(stage.width, least);
  const out = { phone: true, spine: true, ...netmapBlank(stage, width) };
  // By the site's hubs and not by the joins there are now, so nothing moves sideways when two hubs join.
  const lanes = net.hubs.length > 1 ? 1 + Math.max(0, ...joins.map((join) => join.lane)) : 0;
  const room = ({ apart, lane }) => width - 2 * (edge + lane) - apart * lanes;
  const { apart, lane } = room(NETMAP_SPINE) < NETMAP_SPINE.least ? NETMAP_SPINE.tight : NETMAP_SPINE;
  const talk = edge + apart * lanes;
  const hear = width - edge;
  const x = talk + lane;
  const audio = new Set((data.audio || []).map(([from, to]) => `${from}>${to}`));
  const space = { x, talk, hear, room: room({ apart, lane }), apart, lane, hidden, size, data, audio };
  let y = pad + netmapBannerStrip(); // Fork feature (map while talking, arakasi1/sm-elite#260): the talker banner's room
  net.bands.forEach((band, index) => {
    const bottom = band.hub ? netmapSpineBand(out, band, index, joins, y, space) : netmapSpineLoose(out, band, y + NETMAP_HEADING, space);
    out.bands.push({ id: band.id, y, height: bottom - y, ...(band.hub ? {} : { title: { x, y: y + 12 } }) });
    y = bottom + NETMAP_BAND_GAP;
  });
  netmapSpineJoins(out, joins, talk, apart);
  for (const rail of out.rails.values()) netmapSpineLines(out, rail);
  out.height = out.bands.length ? y - NETMAP_BAND_GAP + pad : 0;
  return out;
}

// A hub's band from `top`: its cards, the hub, then the hub's boxes. Returns where it ends.
function netmapSpineBand(out, band, index, joins, top, space) {
  const { x, talk, hear, room, apart, lane, hidden, size, data, audio } = space;
  const { gap, inside, corner } = NETMAP_SPINE;
  const { id } = band;
  // Who has a line to the hub, from the one nearest to it outward: over it, and under it. A pill that talks
  // on another hub only neither `sends` nor `listens` here.
  const above = [];
  const below = [];
  let y = top;
  for (const item of band.repeaters) {
    const card = netmapSpineCard(out, item, id, y, space);
    const sends = audio.has(`${item.node.id}>${id}`);
    // Fork feature (bridges, arakasi1/sm-elite#230): no line to a bridge out of the hub
    if (!item.out) above.unshift({ id: item.node.id, at: card, sends, listens: !sends });
    y = netmapSpineOwn(out, item, card, space) + gap;
  }
  const shut = netmapShut(band.stations, hidden);
  const marked = joins.filter(({ link, lower }) => lower === index && netmapMode(link, id)).length;
  const slim = netmapSlim(band); // Fork feature (idle hubs on the one map, arakasi1/sm-elite#272): js/netmap-layout.js
  const joints = 1 + joins.filter(({ lower, upper }) => lower === index || upper === index).length;
  const least = 2 * corner + apart * joints;
  const height = Math.max(least, size.railHeight?.(band.hub, { phone: true, width: room, idle: !band.linked, slim, hidden: shut, marked }) || NETMAP_PHONE.line);
  out.rails.set(id, {
    phone: true, spine: true, x, y, width: room, height, band: id, hidden: shut, idle: band.linked ? null : { x, y }, slim,
    joins: [], // netmapSpineJoins fills it
    lanes: { talk, hear, apart, lane, above, below }, // for netmapSpineLines
  });
  y += height;
  for (const [kind, list] of netmapHubKinds(band.stations, hidden, true)) {
    y += gap;
    const box = netmapPlaceHubBox(out, { owner: id, band: id, kind, list, x, y, room: room - inside, shape: NETMAP_PHONE.pill, fill: true, single: true }, size);
    Object.assign(box, { phone: true, spine: true, sided: true, width: room });
    const pills = box.pills.map((key) => [key, out.pills.get(key)]);
    if (box.alone) pills[0][1].width = room; // as wide as the boxes, so its arrowhead is over theirs
    y = netmapSpineBranches(out, box, pills, data, size);
    below.push(...pills.map(([key, pill]) => ({ id: pill.id, at: pill, box, key, sends: pill.sends, listens: !pill.talks })));
  }
  return y;
}

// The open branches of a hub's `box`, each right under its pill, which moves the pills below it down. Returns where it ends.
function netmapSpineBranches(out, box, pills, data, size) {
  const { gap } = NETMAP_SPINE;
  let down = 0;
  pills.forEach(([key, pill], index) => {
    pill.y += down;
    if (!data.branches.has(pill.id)) return;
    const foot = pill.y + pill.height;
    const branch = netmapPlaceBranch(out, { key, of: pill.id, on: "", band: box.band, x: pill.x, y: foot + gap, room: pill.width }, data, size);
    const more = netmapMoreSpot(pill);
    const x = pill.x + more.x + more.width / 2;
    branch.line = [[x, pill.y + netmapChipRow(pill) - NETMAP_MORE.inset], [x, branch.y]];
    down += gap + branch.height + (index < pills.length - 1 ? gap - box.gap : 0);
  });
  if (box.alone) return box.y + box.height + down;
  if (box.scroll) { // it stays as tall as it was cut, and has more to scroll
    box.scroll.full += down;
    box.scroll.by = netmapCrowdBy(box, out.scrolled.get(pills[0][1].box) || 0);
  } else box.height += down;
  return box.y + box.height;
}

// Our repeaters in no hub: a heading, then their cards, each with its own links under it. No lanes: nothing joins them.
function netmapSpineLoose(out, band, top, space) {
  let y = top;
  for (const item of band.repeaters) {
    const card = netmapSpineCard(out, item, "", y, space);
    y = netmapSpineOwn(out, item, card, space) + NETMAP_SPINE.gap;
  }
  return y - NETMAP_SPINE.gap;
}

// A repeater's card at `y`, as wide as the lanes leave, and as tall as it is at that width.
function netmapSpineCard(out, item, band, y, { x, room, hidden, size }) {
  const card = {
    phone: true, spine: true, above: false, band, link: item.link, also: item.also, hidden: netmapShut(item.stations, hidden),
    line: null, out: item.out, x, y, width: room, height: 0,
  };
  card.height = Math.ceil(size.cardHeight(item.node, card));
  out.cards.set(item.node.id, card);
  return card;
}

// A repeater's own links, in a box one step in under its card, on a line from the card's foot. Returns where it ends.
function netmapSpineOwn(out, item, card, { x, room, hidden, size, data }) {
  const foot = card.y + card.height;
  const list = item.stations.filter((station) => netmapShows(station, hidden));
  if (!list.length) return foot;
  const { under, indent, stub } = NETMAP_SPINE;
  const lane = x + indent;
  const left = lane + stub;
  const wide = x + room - left;
  const y = foot + under;
  const box = netmapPlaceBox(out, { owner: item.node.id, band: card.band, kind: "own", list, x: left, y, room: wide, shape: NETMAP_PHONE.pill, fill: true }, size);
  Object.assign(box, { phone: true, spine: true, width: wide });
  const wire = y + NETMAP_BOX.title / 2;
  box.line = [[left, wire], [lane, wire], [lane, foot]];
  return netmapPhoneBranches(out, box, { band: card.band, on: item.node.id, x: left, y: y + box.height, room: wide }, { size, data });
}

// Each join, from the lower hub's box to the upper's, down its lane left of the talkers'. Also where the lines of the
// talkers over and under each hub meet its box: over and under those of its joins, round its middle.
function netmapSpineJoins(out, joins, talk, apart) {
  const rails = out.bands.map(({ id }) => out.rails.get(id));
  const joints = rails.map((rail, index) => {
    if (!rail) return null;
    // Those going up first, the innermost lane's highest, then those going down, the outermost's highest: none cross.
    const up = joins.filter(({ lower }) => lower === index).sort((a, b) => a.lane - b.lane);
    const down = joins.filter(({ upper }) => upper === index).sort((a, b) => b.lane - a.lane);
    const spots = ["over", ...up, ...down, "under"];
    const first = rail.y + rail.height / 2 - (apart * (spots.length - 1)) / 2;
    return new Map(spots.map((spot, place) => [spot, first + apart * place]));
  });
  rails.forEach((rail, index) => rail && Object.assign(rail.lanes, { over: joints[index].get("over"), under: joints[index].get("under") }));
  for (const join of joins) {
    const [lower, upper] = [rails[join.lower], rails[join.upper]];
    const x = talk - apart * (join.lane + 1);
    const [head, foot] = [joints[join.lower].get(join), joints[join.upper].get(join)];
    // Its arrowhead goes between two bands, where no talker's line is beside it, and clear of one in the next join's lane.
    const over = out.bands[join.lower - 1];
    const gap = [over.y + over.height, out.bands[join.lower].y].map((y) => y + (join.lane % 2) * NETMAP_LINE.apart);
    lower.joins.push({
      link: join.link, to: upper.band, lined: true, line: [[lower.x, head], [x, head], [x, foot], [upper.x, foot]],
      slim: apart < NETMAP_SPINE.apart, gap,
    });
  }
}

// A hub's lines, from what netmapSpineBand found: the pieces of the listeners' in rail.lines, but those in a box in
// box.lines, over its frame, and each talker's line in its card's or pill's `line`. As its boxes are scrolled now, so it is
// called again when they are. A piece's `line` runs from its far end toward the hub, and its place is its card's or pill's,
// with which it slides, or the hub's.
function netmapSpineLines(out, rail) {
  const { talk, hear, apart, lane, above, below, over, under } = rail.lanes;
  const { clear } = NETMAP_LINE;
  const middle = rail.y + rail.height / 2;
  rail.lines = [];
  for (const { box } of below) if (box) box.lines = [];
  const base = { band: rail.band, hub: rail.band };
  const mode = (list) => (list.length && list.every(({ at }) => at.link?.mode === "connecting") ? "connecting" : "");
  const reached = [];
  for (const side of [above, below]) {
    const listening = side.filter(({ listens }) => listens).map((stop) => ({ ...stop, ...netmapSpineLevel(stop) }));
    const shown = listening.filter(({ cut }) => !cut);
    reached.push(...shown);
    for (const { id, at, box, level, cut } of listening) {
      const place = shown.findIndex((stop) => stop.at === at);
      const beyond = shown.slice(Math.max(place, 0));
      const right = at.x + at.width;
      const listener = !box || box.alone ? netmapListener(at.link) : ""; // as js/netmap-lines.js's cards
      const points = listener && (listener === id ? "in" : "out");
      (box ? box.lines : rail.lines).push({
        key: `line lane ${rail.band} to ${id}`, ...base, x: at.x, y: at.y, line: [[right, level], [hear, level]], beyond: [id], mode: mode([{ at }]), stub: true, lane: true, points, cut,
      });
      rail.lines.push({
        key: `line lane ${rail.band} by ${id}`, ...base, x: rail.x, y: rail.y, line: [[hear, level], [hear, place > 0 ? shown[place - 1].level : middle]],
        beyond: beyond.map((stop) => stop.id), mode: mode(beyond), cut,
      });
    }
    const joint = side === above ? over : under;
    let end = [[talk, joint], [rail.x, joint]];
    for (const stop of side.filter(({ sends }) => sends)) {
      const { level, away } = netmapSpineTalker(stop, side);
      const { at, box } = stop;
      Object.assign(at, { line: [[away ? box.x : at.x - clear, level], [talk, level], ...end], away, merges: end.length === 1, gutter: lane, small: apart < NETMAP_SPINE.apart });
      end = [[talk, level]];
    }
  }
  if (!above.concat(below).some(({ listens }) => listens)) return;
  rail.lines.unshift({
    key: `line lane ${rail.band} hub`, ...base, x: rail.x, y: rail.y, line: [[hear, middle], [rail.x + rail.width, middle]],
    beyond: reached.map(({ id }) => id), mode: mode(reached), out: true, lane: true, cut: !reached.length,
  });
}

// The height of the line to a card or pill, and whether it is `cut`: its pill isn't wholly in view in a box that scrolls.
function netmapSpineLevel({ at, box }) {
  const level = at.y + at.height / 2;
  if (!box?.scroll) return { level, cut: false };
  const { by } = box.scroll;
  return { level: level - by, cut: netmapRowCut(box, { top: at.y, bottom: at.y + at.height }, by) };
}

// The height of a talker's line, and whether its pill is out of view (`away`) so that it starts at its box's edge
// (js/netmap-lines.js's netmapHeldLevel).
function netmapSpineTalker({ at, box }, side) {
  const level = at.y + at.height / 2;
  if (!box?.scroll) return { level, away: false };
  const talking = side.filter((stop) => stop.box === box && stop.sends);
  const nth = talking.findIndex((stop) => stop.at === at);
  const here = level - box.scroll.by;
  const held = netmapHeldLevel(box, here, nth, talking.length);
  return { level: held, away: Math.abs(held - here) > at.height / 2 - NETMAP_LINE.clear };
}

// ---- Drawing ----

// The line of a talker at `at`, a card or a pill, along `line`, in `element`, whose place is `place`. Where it joins a
// nearer talker's it has no joint: that is at the hub. Its arrowhead is on the lane, or beside it where it joins too
// soon for one, as with both pills scrolled out of view.
function netmapDrawSpineTalker(map, element, place, at, line = at.line) {
  const wire = element.querySelector(":scope > .wire");
  const points = line.map(([x, y]) => [x - place.x, y - place.y]);
  const way = at.merges ? points : netmapShort(points, 5);
  netmapDrawWire(map, wire, netmapPath(way), { flow: "in", arrow: false });
  wire.classList.remove("card-line", "hear", "pointed"); // the wide form's
  wire.classList.toggle("merges", at.merges);
  netmapAttrs(wire.querySelector(":scope > .joint"), { cx: way.at(-1)[0], cy: way.at(-1)[1] });
  const { arrow, small } = NETMAP_SPINE;
  const [[, y], [lane]] = way;
  if (netmapSpineLength(way.slice(1, 3)) >= arrow) netmapSpineArrow(wire, way.slice(1), "in", arrow, at.small ? small : 1);
  else netmapSpineArrow(wire, [[lane + at.gutter, y], [lane, y]], "in", 0, small);
}

// A box scrolled: the lines of its hub, as they are now. Nothing else on the map depends on it.
function netmapSpineScrolled(map) {
  const { data, layout } = map.drawn;
  const live = { map, audio: new Set((data.audio || []).map(([from, to]) => `${from}>${to}`)) };
  const moved = new Set();
  for (const [key, crowd] of map.crowds) {
    const box = layout.boxes.get(key);
    const by = netmapCrowdBy(box, crowd.scrollTop);
    if (by === box.scroll.by) continue;
    box.scroll.by = by;
    moved.add(layout.rails.get(box.owner));
  }
  for (const rail of moved) {
    netmapSpineLines(layout, rail);
    const boxes = new Set(rail.lanes.below.map(({ box }) => box));
    for (const item of [...rail.lines, ...[...boxes].flatMap(({ lines }) => lines)]) {
      const element = map.items.get(item.key);
      if (element) netmapDrawGroupLine(element, item, live);
    }
    for (const { key, at } of rail.lanes.below) {
      const element = at.line && map.items.get(`line ${key}`);
      if (element) netmapDrawTalkerLine(map, element, key, layout);
    }
  }
}

// An arrowhead halfway along the longest straight piece of a line drawn along `way`, pointing the way the audio goes, over
// its dashes, which stand still with reduced motion (css/netmap-spine.css). Only on a piece `least` long. `size`: to its
// full size.
function netmapSpineArrow(wire, way, flow, least, size = 1) {
  let arrow = wire.querySelector(":scope > .spine-arrow");
  if (!arrow) {
    arrow = netmapSvg("path", { class: "spine-arrow", d: "M-7.5 -5.5L0 5.5L7.5 -5.5z" });
    wire.append(arrow);
  }
  const pieces = way.slice(1).map((point, index) => [way[index], point]);
  const [[ax, ay], [bx, by]] = pieces.reduce((best, piece) => (netmapSpineLength(piece) > netmapSpineLength(best) ? piece : best));
  const shown = (flow === "in" || flow === "out") && netmapSpineLength([[ax, ay], [bx, by]]) >= least;
  arrow.classList.toggle("on", shown);
  const turn = (Math.atan2(by - ay, bx - ax) * 180) / Math.PI - 90;
  arrow.setAttribute("transform", `translate(${(ax + bx) / 2} ${(ay + by) / 2}) rotate(${turn})${size === 1 ? "" : ` scale(${size})`}`);
}

function netmapSpineLength([[ax, ay], [bx, by]]) {
  return Math.hypot(bx - ax, by - ay);
}
