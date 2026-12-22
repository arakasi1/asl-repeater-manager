// Fork feature (map while talking, arakasi1/sm-elite#259): the phone's form of a map with cards (body.map-main, and the
// map-only page of a site with hubs) as an indented tree. The section map's phone form is js/netmap-phone.js's, as before.
//
// One spine runs down the left of a band, with a short stub from it to each card: its repeaters, its bridge, and last its
// hub. The hub's boxes, the node it dialed out to first, hang one step in on a spine of their own, from the hub's foot. A
// repeater's own links hang under its card the same way, and an open branch under the box its node is in. No line runs
// round a card or on its border, and none crosses another. A join runs in a lane left of the spines, from the foot of one
// hub to the foot of the other, below where their spines end.
//
// A spine is cut at each stub, and each piece is a line of its own (out.spines, keyed by the stop below or above it), so
// each says which way the audio goes along it: away from where it gets onto the spine, down from a talker above and up
// from one below. A stub carries its card's or box's audio onto the spine or off it; a talker in a box has no line of
// its own. Direction shows in arrowheads, with the moving dashes under them (css/netmap-spine.css).
//
// Fork feature (bus lines, arakasi1/sm-elite#276): the spine is a bus, as on the desktop (js/netmap-bus.js). The cards'
// stubs are bus stubs, and the spine between two cards is lit only where it carries a talker's audio to the hub; a card
// that gets the audio has an arrowhead into it. The hub's boxes have a bus in them, with a stub to each pill.
//
// Loaded after netmap-phone.js and before netmap.js; uses their functions, netmap-layout.js's, netmap-dialed.js's,
// netmap-bus.js's and netmap-lines.js's only when called. The layout half changes neither the page nor netmapState, and reads only what netmap-layout.js's does.

const NETMAP_SPINE = {
  spine: 4, // from the joins' lanes, or the stage's padding, to the first spine
  stub: 16, // from a spine to what hangs on it
  indent: 18, // from a hub's or card's left edge to the spine of what hangs under it
  gap: 12, // between two things on a spine
  under: 20, // from a hub's or card's foot to the first thing under it
  arrow: 24, stubArrow: 10, // the shortest piece of spine, and of a stub, that gets an arrowhead
};

// ---- Layout ----

// netmapPhoneLayout's answer where the map has cards. `net` is netmapGroups's and `joins` netmapPlanJoins's.
function netmapSpineLayout(net, joins, data, stage, size) {
  const { least, pad, edge } = NETMAP_PHONE;
  const hidden = netmapHiding(stage);
  const width = Math.max(stage.width, least);
  const out = { phone: true, spine: true, ...netmapBlank(stage, width), spines: new Map() };
  // By the site's hubs and not by the joins there are now, so nothing moves sideways when two hubs join.
  const spine = (net.hubs.length > 1 ? edge : pad) + NETMAP_PHONE_JOIN.lane * Math.max(0, ...joins.map((join) => join.lane)) + NETMAP_SPINE.spine;
  const x = spine + NETMAP_SPINE.stub;
  const space = { x, spine, room: width - x - pad, hidden, size, data };
  let y = pad + netmapBannerStrip(); // Fork feature (map while talking, arakasi1/sm-elite#260): the talker banner's room
  net.bands.forEach((band, index) => {
    const bottom = band.hub ? netmapSpineBand(out, band, index, joins, y, space) : netmapSpineLoose(out, band, y + NETMAP_HEADING, space);
    out.bands.push({ id: band.id, y, height: bottom - y, ...(band.hub ? {} : { title: { x, y: y + 12 } }) });
    y = bottom + NETMAP_BAND_GAP;
  });
  netmapSpineJoins(out, joins, spine);
  out.height = out.bands.length ? y - NETMAP_BAND_GAP + pad : 0;
  return out;
}

// A hub's band from `top`: its cards on the spine, the hub at its end, then the hub's boxes. Returns where it ends.
function netmapSpineBand(out, band, index, joins, top, space) {
  const { x, spine, room, hidden, size, data } = space;
  const { gap, under, indent, stub } = NETMAP_SPINE;
  const { id } = band;
  const stops = []; // on the spine, top to bottom
  const on = []; // Fork feature (bus lines, arakasi1/sm-elite#276): the cards with a stub, for netmapSpineStubs
  let y = top;
  for (const item of band.repeaters) {
    const card = netmapSpineCard(out, item, id, y, space);
    if (!item.out) { // Fork feature (bridges, arakasi1/sm-elite#230): no line to a bridge out of the hub
      const level = card.y + card.height / 2;
      on.push([item.node.id, card]);
      stops.push({ key: item.node.id, ids: [item.node.id], y: level });
    }
    y = netmapSpineOwn(out, item, card, space) + gap;
  }
  const shut = netmapShut(band.stations, hidden);
  const marked = joins.filter(({ link, lower }) => lower === index && netmapMode(link, id)).length;
  const slim = netmapSlim(band); // Fork feature (idle hubs on the one map, arakasi1/sm-elite#272): js/netmap-layout.js
  const height = size.railHeight?.(band.hub, { phone: true, width: room, idle: !band.linked, slim, hidden: shut, marked }) || NETMAP_PHONE.line;
  out.rails.set(id, {
    phone: true, spine: true, x, y, width: room, height, band: id, hidden: shut, idle: band.linked ? null : { x, y }, slim,
    joins: [], // netmapSpineJoins fills it
  });
  const level = y + height / 2;
  out.rails.get(id).bus = netmapSpineStubs(id, on, spine, [x, level]); // Fork feature (bus lines, arakasi1/sm-elite#276): js/netmap-bus.js
  netmapSpineRun(out, { band: id, hub: id, name: `${id}:up`, x: spine, stops, end: [[spine, level], [x, level]], cards: true });
  const foot = y + height;
  // The hub's boxes, one step in.
  const lane = x + indent;
  const left = lane + stub;
  const wide = x + room - left;
  const below = [];
  y = foot;
  netmapHubKinds(band.stations, hidden, true).forEach(([kind, list], nth) => {
    y += nth ? gap : under;
    // Fork feature (bus lines, arakasi1/sm-elite#276): a box's pills hang off a bus, as on the desktop (js/netmap-bus.js).
    const box = netmapPlaceHubBox(out, { owner: id, band: id, kind, list, x: left, y, room: wide, shape: NETMAP_PHONE.pill, fill: true, bus: true }, size);
    Object.assign(box, { phone: true, spine: true }, box.alone ? {} : { width: wide });
    const wire = y + netmapBoxWire(box);
    box.line = [[box.onBus ? netmapBusSpine(box) : left, wire], [lane - 5, wire]];
    if (box.onBus) netmapBusLines(out, box);
    below.push({ key: `${id}:${kind}`, ids: box.pills.map((key) => out.pills.get(key).id), y: wire });
    y = netmapPhoneBranches(out, box, { band: id, on: "", x: left, y: y + box.height, room: wide }, { size, data });
  });
  netmapSpineRun(out, { band: id, hub: id, name: `${id}:down`, x: lane, stops: below.reverse(), end: [[lane, foot]] });
  return y;
}

// Our repeaters in no hub: a heading, then their cards, each with its own links under it. No spine: nothing joins them.
function netmapSpineLoose(out, band, top, space) {
  let y = top;
  for (const item of band.repeaters) {
    const card = netmapSpineCard(out, item, "", y, space);
    y = netmapSpineOwn(out, item, card, space) + NETMAP_SPINE.gap;
  }
  return y - NETMAP_SPINE.gap;
}

// A repeater's card at `y`, as wide as the spine leaves, and as tall as it is at that width.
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

// A spine at `x`, cut at each of its `stops` (outermost first), the innermost piece going on along `end` to the hub.
// Each piece knows who gets onto the spine beyond it, which is all its direction needs. `cards`: the cards' spine, lit only
// toward the hub (Fork feature (bus lines, arakasi1/sm-elite#276)).
function netmapSpineRun(out, { band, hub, name, x, stops, end, cards = false }) {
  stops.forEach((stop, index) => {
    const next = stops[index + 1];
    const line = [[x, stop.y], ...(next ? [[x, next.y]] : end)];
    out.spines.set(`spine ${name}:${stop.key}`, {
      band, hub, line, last: !next, cards,
      x: Math.min(...line.map(([px]) => px)), y: Math.min(...line.map(([, py]) => py)),
      beyond: stops.slice(0, index + 1).flatMap(({ ids }) => ids),
    });
  });
}

// Each join, in its lane left of the spines, from the foot of the lower hub to the foot of the upper, where no spine is.
function netmapSpineJoins(out, joins, spine) {
  const { reach, lane, end } = NETMAP_PHONE_JOIN;
  const rail = (index) => out.rails.get(out.bands[index].id);
  const taken = new Map();
  const spot = (index) => {
    taken.set(index, (taken.get(index) ?? -1) + 1);
    return end + taken.get(index) * lane;
  };
  for (const join of joins) {
    const [lower, upper] = [rail(join.lower), rail(join.upper)];
    const head = lower.y + lower.height - spot(join.lower);
    const foot = upper.y + upper.height - spot(join.upper);
    const x = spine - reach - lane * join.lane;
    lower.joins.push({ link: join.link, to: out.bands[join.upper].id, line: [[lower.x, head], [x, head], [x, foot], [upper.x, foot]] });
  }
}

// ---- Drawing ----

// A piece of spine. Only the innermost has a joint, against the hub. Fork feature (bus lines, arakasi1/sm-elite#276): which
// way the audio goes along it is netmapLineSides's (js/netmap-lines.js). The cards' spine is their talkers' way to the hub,
// lit only toward it; their listeners have a lane of their own. The spine down to the hub's boxes carries both, as the
// desktop's lines to the boxes do: toward the hub with a talker beyond it, else out to the listeners, in their color.
function netmapDrawSpine(element, at, live) {
  element.setAttribute("class", "netmap-spine");
  const wire = element.querySelector(":scope > .wire");
  const { inward, outward } = netmapLineSides(at, live);
  const flow = inward ? "in" : !at.cards && outward ? "out" : "";
  wire.classList.toggle("hear", flow === "out");
  const points = at.line.map(([x, y]) => [x - at.x, y - at.y]);
  const line = at.last ? netmapShort(points, 5) : points;
  const way = flow === "out" ? [...line].reverse() : line;
  netmapDrawWire(live.map, wire, netmapPath(way), { mode: "transceive", flow, arrow: false });
  const joint = wire.children[2];
  joint.classList.toggle("none", !at.last);
  if (at.last) netmapAttrs(joint, { cx: line.at(-1)[0], cy: line.at(-1)[1] });
  netmapSpineArrow(wire, way, flow, NETMAP_SPINE.arrow);
}

// An arrowhead halfway along the longest straight piece of a line drawn along `way`, pointing the way the audio goes, over
// its dashes, which stand still with reduced motion (css/netmap-spine.css). Only on a piece `least` long.
function netmapSpineArrow(wire, way, flow, least) {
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
  arrow.setAttribute("transform", `translate(${(ax + bx) / 2} ${(ay + by) / 2}) rotate(${turn})`);
}

function netmapSpineLength([[ax, ay], [bx, by]]) {
  return Math.hypot(bx - ax, by - ay);
}
