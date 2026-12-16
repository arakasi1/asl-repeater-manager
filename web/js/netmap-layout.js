// Fork feature (network map, arakasi1/sm-elite#99): where everything on the
// network map goes. js/netmap.js keeps the map's data, selection and details
// and draws what netmapLayout returns, without knowing how it was worked out;
// every other function here is the layout's own (arakasi1/sm-elite#169).
//
// The map is bands, one per hub, stacked in the page's node order
// (arakasi1/sm-elite#160). A band reads left to right: the hub's repeaters as
// cards, the hub as a rail as tall as its band, then a box of linked nodes and
// a box of app users. Every line is horizontal and meets the rail at the height
// of its own card or box, so a line belongs to that card or box and moves with
// it. Our repeaters that are in no hub come last, in a group without a rail.
//
// A card or a rail is one of our nodes and is drawn once. A pill is one link,
// so a station linked to two of our hubs has a pill on each.
//
// Loaded before netmap.js; uses its netmapKind and netmapCall, and netmap-far.js's
// netmapPlaceBranches, only when called. It touches
// neither the page nor netmapState, so the same arguments always give the same
// layout.

// All in CSS pixels: the drawing is laid out at its own size, so text never scales down.
const NETMAP_PAD = 14; // from the stage's edges
const NETMAP_WIRE = 30; // the length of a line between two columns; a card's meets the rail at least 23 from either end
const NETMAP_BAND_GAP = 22;
const NETMAP_STACK = 10; // between the cards, and between the boxes, of a band
const NETMAP_CARD = { height: 46, note: 15, min: 150, max: 200 };
const NETMAP_RAIL = { height: 64, min: 96, max: 170, count: 60, step: 15 }; // count: the first hidden box's count's baseline
const NETMAP_PILL = { height: 26, gap: 6, max: 210, usual: 1.4 }; // usual: times the middle width, at most one column
const NETMAP_BOX = { pad: 9, title: 26, min: 190 }; // title: the box's name above its pills, level with its line
const NETMAP_HEADING = 24; // the heading over the repeaters that are in no hub
const NETMAP_INDENT = 22; // a repeater's own links hang under its card, this far in

// The network map's layout: what netmap.js's netmapDraw draws. `data` is the server's netmap message with the far nodes
// apart from the rest, in `branches` (netmapNear): everything live is placed without them, then the open branches go
// beside it (js/netmap-far.js, arakasi1/sm-elite#166); `stage` the width to fill; `centre` the node the page was asked for, or "". `size` measures without drawing:
// card(node), rail(node) and pill(node, link) give the width each needs, title(kind, count) the width of a box's
// name; far(node, link) and branch(node, on, count) do the same for a branch. docs/fork-features.md says what each case does.
// stage.hidden is the set of kinds the page's filters hide ("nodes", "apps"): their boxes aren't drawn, and the rail or
// card they belong to carries a count in their place (arakasi1/sm-elite#164).
function netmapLayout(data, stage, centre, size) {
  const hidden = stage.hidden || new Set();
  const net = netmapGroups(data, centre);
  const rails = net.hubs.map((hub) => size.rail(hub));
  const cards = net.repeaters.map((node) => size.card(node));
  // Every hub and repeater counts, shown or not, so the columns stay put when a hub gets its first link or a repeater moves.
  const card = cards.length ? netmapClamp(Math.max(...cards), NETMAP_CARD) : 0;
  const rail = rails.length ? netmapClamp(Math.max(...rails), NETMAP_RAIL) : 0;
  const railX = NETMAP_PAD + (card ? card + NETMAP_WIRE : 0);
  const boxX = railX + rail + NETMAP_WIRE;
  const room = Math.max(stage.width - NETMAP_PAD - boxX, NETMAP_BOX.min);
  const columns = { card, rail, railX, boxX, room };
  const out = { width: boxX + room + NETMAP_PAD, height: 0, bands: [], cards: new Map(), rails: new Map(), boxes: new Map(), pills: new Map(), branches: new Map(), far: new Map() };
  let y = NETMAP_PAD;
  for (const band of net.bands) {
    const live = band.hub ? netmapHubBand(out, band, y, columns, size, hidden) : netmapLooseBand(out, band, y, columns, size, hidden);
    const placed = Math.max(live, netmapPlaceBranches(out, band.id, y, data, size));
    out.bands.push({ id: band.id, y, height: placed, ...(band.hub ? {} : { title: { x: NETMAP_PAD, y: y + 12 } }) });
    y += placed + NETMAP_BAND_GAP;
  }
  out.width = Math.max(out.width, ...[...out.branches.values()].map((box) => box.x + box.width + NETMAP_PAD));
  out.height = out.bands.length ? y - NETMAP_BAND_GAP + NETMAP_PAD : 0;
  return out;
}

function netmapClamp(value, { min, max }) {
  return Math.min(Math.max(Math.ceil(value), min), max);
}

// Who goes in which band. The data's nodes are in the page's order (nodes.ini's, on a site with roles), and so are the
// bands and the cards in each.
function netmapGroups(data, centre) {
  const nodes = new Map(data.nodes.map((node) => [node.id, node]));
  const ours = data.nodes.filter((node) => node.ours);
  const repeaters = ours.filter((node) => netmapKind(node) === "repeater");
  const hubs = ours.filter((node) => netmapKind(node) !== "repeater");
  const isRepeater = new Set(repeaters.map((node) => node.id));
  const order = new Map(hubs.map((hub, index) => [hub.id, index]));
  const links = new Map(ours.map((node) => [node.id, []]));
  for (const link of data.links) {
    links.get(link.a)?.push({ link, node: nodes.get(link.b) });
    links.get(link.b)?.push({ link, node: nodes.get(link.a) });
  }
  // A node's own pills: its links to nodes that aren't ours.
  const stations = (id) => links.get(id).filter(({ node }) => node && !node.ours);
  const home = new Map();
  for (const node of repeaters) {
    // Established links first: a repeater still calling one hub while it sits in another is in the one it has.
    const found = links.get(node.id).filter((item) => order.has(item.node?.id)).sort((a, b) => (
      (a.link.mode === "connecting") - (b.link.mode === "connecting") || order.get(a.node.id) - order.get(b.node.id)));
    const peers = links.get(node.id).filter((item) => isRepeater.has(item.node?.id));
    home.set(node.id, {
      node, hub: found[0]?.node.id || "", link: found[0]?.link || null,
      // Links a band has no line for, named on the card instead: a second hub (ADR 0006), another repeater.
      also: [...found.slice(1), ...peers].map(({ node: other, link }) => ({ id: other.id, link })),
      stations: stations(node.id),
    });
  }
  const bands = [];
  for (const hub of hubs) {
    const linked = links.get(hub.id).length > 0;
    // An idle hub is hidden unless the page asked for it. A node with no role isn't one people come and go from, so
    // it always shows.
    if (!linked && netmapKind(hub) === "hub" && hub.id !== centre) continue;
    bands.push({
      id: hub.id, hub, linked, stations: stations(hub.id),
      repeaters: repeaters.map((node) => home.get(node.id)).filter((item) => item.hub === hub.id),
    });
  }
  const loose = repeaters.map((node) => home.get(node.id)).filter((item) => !item.hub);
  if (loose.length) bands.push({ id: "", hub: null, repeaters: loose });
  return { repeaters, hubs, bands };
}

// A hub's band, from `top`; returns its height.
function netmapHubBand(out, band, top, columns, size, hidden) {
  const { id } = band.hub;
  const edge = { left: columns.railX, right: columns.railX + columns.rail };
  let left = top;
  for (const item of band.repeaters) {
    const card = netmapPlaceCard(out, item, id, left, columns, hidden);
    const mid = left + NETMAP_CARD.height / 2;
    card.line = [[card.x + card.width, mid], [edge.left, mid]];
    left += card.height + NETMAP_STACK;
    left = netmapHangBox(out, item, card, left, columns, size, hidden);
  }
  let right = top;
  for (const [kind, list] of netmapKinds(band.stations, hidden)) {
    const box = netmapPlaceBox(out, { owner: id, band: id, kind, list, x: columns.boxX, y: right, room: columns.room }, size);
    const wire = right + NETMAP_BOX.title / 2;
    box.line = [[box.x, wire], [edge.right, wire]];
    right += box.height + NETMAP_STACK;
  }
  // The counts of hidden boxes go under the rail's number, so it has to be tall enough for them.
  const shut = netmapShut(band.stations, hidden);
  const counts = shut.length ? NETMAP_RAIL.count + NETMAP_RAIL.step * (shut.length - 1) + 8 : 0;
  const height = Math.max(NETMAP_RAIL.height, counts, left - top - NETMAP_STACK, right - top - NETMAP_STACK);
  out.rails.set(id, {
    x: columns.railX, y: top, width: columns.rail, height, band: id, hidden: shut,
    // Where "No links" goes, level with a box's line.
    idle: band.linked ? null : { x: columns.boxX - NETMAP_WIRE / 2, y: top + NETMAP_BOX.title / 2 },
  });
  return height;
}

// Our repeaters in no hub: a heading, then a row each, its own boxes beside it with no rail between.
function netmapLooseBand(out, band, top, columns, size, hidden) {
  let y = top + NETMAP_HEADING;
  for (const item of band.repeaters) {
    const card = netmapPlaceCard(out, item, "", y, columns, hidden);
    const mid = y + NETMAP_CARD.height / 2;
    let right = y + (NETMAP_CARD.height - NETMAP_BOX.title) / 2; // the first box's line leaves the card level
    for (const [kind, list] of netmapKinds(item.stations, hidden)) {
      const box = netmapPlaceBox(out, { owner: item.node.id, band: "", kind, list, x: columns.boxX, y: right, room: columns.room }, size);
      const wire = right + NETMAP_BOX.title / 2;
      const bend = box.x - NETMAP_WIRE / 2;
      box.line = wire === mid ? [[box.x, mid], [card.x + card.width, mid]]
        : [[box.x, wire], [bend, wire], [bend, mid], [card.x + card.width, mid]];
      right += box.height + NETMAP_STACK;
    }
    y = Math.max(y + card.height, right - NETMAP_STACK) + NETMAP_STACK;
  }
  return y - NETMAP_STACK - top;
}

function netmapPlaceCard(out, item, band, y, columns, hidden) {
  const shut = netmapShut(item.stations, hidden);
  const noted = item.also.length > 0 || !item.node.online || shut.length > 0;
  const card = {
    x: NETMAP_PAD, y, width: columns.card, height: NETMAP_CARD.height + (noted ? NETMAP_CARD.note : 0),
    band, link: item.link, also: item.also, hidden: shut, line: null,
  };
  out.cards.set(item.node.id, card);
  return card;
}

// A repeater in a hub can have links of its own too. They aren't the hub's, so they don't go in its boxes: they hang in
// one under the repeater's card. Returns where the next card goes.
function netmapHangBox(out, item, card, y, columns, size, hidden) {
  // It mixes both kinds: a filter drops that kind's pills, and the box goes when none are left.
  const list = item.stations.filter(({ node }) => !hidden.has(netmapStation(node)));
  if (!list.length) return y;
  const box = netmapPlaceBox(out, {
    owner: item.node.id, band: card.band, kind: "own", list,
    x: card.x + NETMAP_INDENT, y: y - NETMAP_STACK / 2, room: columns.card - NETMAP_INDENT,
  }, size);
  const wire = box.y + NETMAP_BOX.title / 2;
  const drop = card.x + NETMAP_INDENT / 2;
  box.line = [[box.x, wire], [drop, wire], [drop, card.y + card.height]];
  return box.y + box.height + NETMAP_STACK;
}

// A node's stations by box: linked nodes, then app users; a box with nobody in it isn't drawn.
// A kind the page's filters hide is left out.
function netmapKinds(stations, hidden) {
  return [["nodes", stations.filter(({ node }) => !node.app)], ["apps", stations.filter(({ node }) => node.app)]]
    .filter(([kind, list]) => list.length && !hidden.has(kind));
}

// The kinds a filter can hide, and the ones named in a list of them ("apps,nodes"), as the stored choice has it. A name
// that isn't a kind is ignored.
const NETMAP_KINDS = ["nodes", "apps"];

function netmapKindsIn(list) {
  const named = list.split(",").map((kind) => kind.trim());
  return new Set(NETMAP_KINDS.filter((kind) => named.includes(kind)));
}

// Which of them a station is under.
function netmapStation(node) {
  return node.app ? "apps" : "nodes";
}

// The kinds the filters hide, and who is in each, as counts for the rail or card in place of their boxes.
function netmapShut(stations, hidden) {
  return NETMAP_KINDS
    .map((kind) => ({ kind, ids: stations.filter(({ node }) => netmapStation(node) === kind).map(({ node }) => node.id) }))
    .filter(({ kind, ids }) => hidden.has(kind) && ids.length);
}

// A box and its pills, wrapped into as many columns as fit in `room`. A column is as wide as the widest usual pill; one
// much wider (a long app user name) takes two or more, so it doesn't cost every other pill its place.
function netmapPlaceBox(out, { owner, band, kind, list, x, y, room }, size) {
  const { pad, title } = NETMAP_BOX;
  const { gap, height } = NETMAP_PILL;
  const inner = room - 2 * pad;
  const sorted = [...list].sort(netmapPillOrder);
  const widths = sorted.map(({ node, link }) => Math.min(Math.ceil(size.pill(node, link)), NETMAP_PILL.max, inner));
  const middle = [...widths].sort((a, b) => a - b)[widths.length >> 1];
  const column = Math.max(...widths.filter((width) => width <= middle * NETMAP_PILL.usual)) + gap;
  const fit = Math.max(1, Math.floor((inner + gap) / column));
  const key = `${owner}:${kind}`;
  const pills = [];
  let [row, at, used] = [0, 0, 0];
  sorted.forEach(({ node, link }, index) => {
    const span = Math.min(Math.ceil((widths[index] + gap) / column), fit);
    if (at + span > fit) [row, at] = [row + 1, 0];
    const pill = `${owner}|${node.id}`;
    out.pills.set(pill, {
      id: node.id, owner, link, box: key, width: Math.min(span * column - gap, inner), height,
      x: x + pad + at * column, y: y + title + row * (height + gap),
    });
    pills.push(pill);
    at += span;
    used = Math.max(used, at);
  });
  const box = {
    x, y, owner, band, kind, pills, line: null,
    width: Math.max(Math.min(used * column - gap, inner), Math.min(Math.ceil(size.title(kind, list.length)), inner)) + 2 * pad,
    height: title + (row + 1) * (height + gap) - gap + pad,
  };
  out.boxes.set(key, box);
  return box;
}

// By callsign, then the nodes whose description has none, by number.
function netmapPillOrder(a, b) {
  const [first, second] = [a, b].map(({ node }) => netmapCall(node));
  return !first - !second || first.localeCompare(second) || a.node.id.localeCompare(b.node.id, undefined, { numeric: true });
}
