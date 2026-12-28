// Fork feature (network map, #99): where everything on the
// network map goes. js/netmap.js keeps the map's data and selection
// and draws what netmapLayout returns, without knowing how it was worked out;
// every other function here is the layout's own (#169).
//
// The map is bands, one per hub, stacked in the page's node order
// (#160). A band reads left to right: the hub's repeaters as
// cards, the hub as a rail as tall as its band, then a box of linked nodes and
// a box of app users. Every line is horizontal and meets the rail at the height
// of its own card or box, so a line belongs to that card or box and moves with
// it. A talker in a box has one of its own beside the box's (js/netmap-traffic.js). On a map with cards how a card's line
// is drawn, and the lines of a hub's boxes, are js/netmap-lines.js's (#287, #288).
// A hub joined to another of our hubs sits below it, with a bracket between
// their rails (#161), or on a map with cards a straight line
// where they are neighbors (#289). Our repeaters that are in no hub come
// last, in a group without a rail. A stage too narrow for the columns gets a form that reads down instead:
// js/netmap-phone.js (#167).
//
// A card or a rail is one of our nodes and is drawn once. A pill is one link,
// so a station linked to two of our hubs has a pill on each.
//
// Loaded before netmap.js; uses its netmapKind, netmap-phone.js's
// netmapPhoneBelow and netmapPhoneLayout, netmap-traffic.js's netmapTalkerLines and netmapTurn, netmap-crowd.js's netmapCrowd, netmap-timer.js's NETMAP_TX, netmap-far.js's netmapPlaceBranches and netmap-dialed.js's netmapHubKinds, netmapPlaceHubBox and netmapBoxWire and netmap-lines.js's netmapGroupLines, netmapLinedRoom and netmapPlaceStraightJoins, only when called. It changes
// neither the page nor netmapState, and reads only its arguments (#328), so the same ones always give the same layout:
// tests/test_map_layout.py runs it without a page, and fails on anything else it reads.

// All in CSS pixels: the drawing is laid out at its own size, so text never scales down.
const NETMAP_PAD = 14; // from the stage's edges
const NETMAP_WIRE = 30; // the length of a line between two columns; a card's meets the rail at least 23 from either end
const NETMAP_BAND_GAP = 22;
const NETMAP_STACK = 10; // between the cards, and between the boxes, of a band
const NETMAP_CARD = { height: 46, note: 15, min: 150, max: 200 };
// count: the first hidden box's count's baseline; timer: the middle of a talker's timer, above the counts; talking: the
// height it needs.
const NETMAP_RAIL = { height: 64, min: 96, max: 170, count: 60, step: 15, timer: 59, talking: 74 };
const NETMAP_PILL = { height: 26, gap: 6, max: 210, usual: 1.4 }; // usual: times the middle width, at most one column
// title: the box's name above its pills, level with its line. min: the width the columns leave it; least: what brackets
// side by side may squeeze it to.
const NETMAP_BOX = { pad: 9, title: 26, min: 190, least: 128 };
const NETMAP_HEADING = 24; // the heading over the repeaters that are in no hub
// Their lines, beside such a card: step, from one to the next down its side; turn, from the boxes to where the first turns;
// lane, from there to the next.
const NETMAP_LOOSE = { step: 7, turn: 7, lane: 9 };
const NETMAP_COMPACT = 12; // a box with more pills than this shows callsigns alone
const NETMAP_INDENT = 22; // a repeater's own links hang under its card, this far in
const NETMAP_HANG = 14; // and their box's line this far, with room left of it for a talker's (NETMAP_TALKER.own)
// A bracket between two joined rails. reach: from the rail to the nearest one; lane: from one to the next, side by side
// or along a rail's edge; end: from a rail's end to the first; clear: from one to a card's line, or past the last lane; turn:
// between two that cross the gap between two bands.
const NETMAP_JOIN = { reach: 16, lane: 9, end: 8, clear: 6, turn: 6 };

// The network map's layout: what netmap.js's netmapDraw draws. `data` is the server's netmap message with the far nodes
// apart from the rest, in `branches`, and each node with what the page knows of it (netmapNear): everything live is placed
// without them, then the open branches go
// beside it or below (js/netmap-far.js, #189), never past `stage.width`; `stage` the width to fill; `center` the node the page was asked for, or "". `size` measures without drawing (netmap.js's netmapSizes):
// cards says whether the map has cards, the one answer to that for all of the layout, and crawls whether the site asks AllStarLink;
// card(node), rail(node) and pill(node, link, compact) give the width each needs, title(kind, count) the width
// of a box's name, timed(node, width, under) what a talker's pill needs with its timer; far(node, link) and branch(node, on, count) do the same for a branch. docs/features.md says what each case does.
// With cards, which are HTML (js/netmap-cards.js, #209), size also has cardBounds, the least and most a card's column may be, and cardHeight(node, card), the height of a card placed
// at card.width in its form (card.phone), with its links (also) and hidden boxes (hidden). Its line meets it halfway down.
// Fork feature (map while talking, #257): there size.wire is the line between two columns, in NETMAP_WIRE's
// place.
// Without them a card is the SVG one: NETMAP_CARD tall, its line level with its first two lines.
// With cards it also has railBounds (#211), the least and most a rail's column may be, and railHeight(node, rail), the least height of a hub's box placed at rail.width in its form (rail.phone), with its
// note lines (idle, hidden, and on a phone `marked` joins); 0 for a rail drawn as before.
// stage.hidden is the set of kinds the page's filters hide ("nodes", "apps"): their boxes aren't drawn, and the rail or
// card they belong to carries a count in their place (#164). On a map with cards a station talking in a hidden box
// keeps its pill there (#212), in a box of its own talkers, so a filter never hides who is on the air; the count stays as it was.
// stage.hub is the hub to draw for, or "" for the whole map (#182): its band comes first, then those of
// the hubs joined to it, directly or through another, and nothing else. Both forms get it through netmapGroups.
// Fork feature (joined hubs share one map, #213): stage.panel, where given, says which: { hubs, joins },
// the hubs of the panel the map is on, first hub first, and the joins that hold them together (js/hub-panels.js). Then
// exactly those hubs are drawn, each though it has no link left, in an order the joins' coming and going doesn't change.
// Fork feature (idle hubs on the one map, #272): on a panel's map a repeater is in a hub of the panel or
// in none. A panel's `loose`, where given, is the set of ids of the repeaters the band of those in no hub may have; such a
// panel has every hub on the page, so the bands of the hubs with nothing linked come after the others, each a slim one:
// its hub's box without the day's stats (js/hub-box.js).
// stage.scrolled is how far each crowded box is scrolled, by its key, or null where every box shows all its pills
// (js/netmap-crowd.js, #190).
function netmapLayout(data, stage, center, size) {
  const hidden = netmapHiding(stage, size);
  const net = netmapGroups(data, center, stage.hub, stage.panel);
  // Fork feature (traffic lines, #289): on a map with cards two joined neighbors have a straight line
  // between them, and any other join a bracket spaced as those lines are (js/netmap-lines.js).
  const lines = size.cards;
  const joins = netmapPlanJoins(net, lines);
  const brackets = joins.filter((join) => !join.straight);
  const spacing = lines ? NETMAP_JOIN_LINE : NETMAP_JOIN;
  const rails = net.hubs.map((hub) => size.rail(hub));
  const cards = net.repeaters.map((node) => size.card(node));
  // Every hub and repeater counts, shown or not, so the columns stay put when a hub gets its first link or a repeater moves.
  const card = cards.length ? netmapClamp(Math.max(...cards), size.cardBounds || NETMAP_CARD) : 0;
  const rail = rails.length ? netmapClamp(Math.max(...rails), size.railBounds || NETMAP_RAIL) : 0;
  const { left, reach } = netmapJoinRoom(brackets, spacing);
  const cardX = NETMAP_PAD + left;
  const wire = size.wire || NETMAP_WIRE; // Fork feature (map while talking, #257): longer with cards
  const railX = card ? cardX + card + Math.max(wire, reach) : Math.max(NETMAP_PAD, reach);
  const boxX = railX + rail + wire;
  const room = stage.width - NETMAP_PAD - boxX;
  // The form goes by the site's nodes and not by who is joined, so every card's map changes at the same width. Brackets
  // side by side take their room from the boxes; only with more than those can spare does a map change sooner.
  if (stage.width < netmapPhoneBelow(card, rail, wire) || room < NETMAP_BOX.least) return netmapPhoneLayout(net, lines ? netmapPlanJoins(net) : joins, data, stage, size);
  const columns = { card, rail, cardX, railX, boxX, room, wire, spacing };
  const out = netmapBlank(stage, stage.width);
  let y = NETMAP_PAD;
  net.bands.forEach((band, index) => {
    const live = band.hub ? netmapHubBand(out, band, y, columns, size, hidden) : netmapLooseBand(out, band, y, columns, size, hidden);
    const placed = Math.max(live, netmapPlaceBranches(out, band.id, y, columns, data, size));
    out.bands.push({ id: band.id, y, height: placed, ...(band.hub ? {} : { title: { x: cardX, y: y + 12 } }) });
    // Open branches can reach below the hub's box, and then there is already room for the line between the two boxes.
    const beside = joins.some((join) => join.straight && join.upper === index);
    y += Math.max(placed + netmapBandGap(brackets, index, spacing), beside ? live + wire : 0);
  });
  netmapPlaceStraightJoins(out, joins, columns);
  netmapPlaceJoins(out, brackets, columns, spacing);
  out.height = out.bands.length ? y - NETMAP_BAND_GAP + NETMAP_PAD : 0;
  return out;
}

// A layout with nothing in it yet, for both forms to fill.
function netmapBlank({ scrolled }, width) {
  return {
    scrolled, width, height: 0, bands: [],
    cards: new Map(), rails: new Map(), boxes: new Map(), pills: new Map(), branches: new Map(), far: new Map(),
  };
}

function netmapClamp(value, { min, max }) {
  return Math.min(Math.max(Math.ceil(value), min), max);
}

// Who goes in which band. The data's nodes are in the page's order (nodes.ini's, on a site with roles), and so are the
// bands and the cards in each. `only` is the hub to draw for, if one was asked for: `repeaters` and `hubs` still have all
// of them, since the columns and the width that stacks them go by every one, so each hub's map has the same.
function netmapGroups(data, center, only = "", panel = null) {
  const nodes = new Map(data.nodes.map((node) => [node.id, node]));
  const ours = data.nodes.filter((node) => node.ours);
  // Fork feature (bridges, #223): a bridge is a card in the band of the hub it is in, as a repeater is,
  // after the repeaters.
  const repeaters = ["repeater", "bridge"].flatMap((kind) => ours.filter((node) => netmapKind(node) === kind));
  const hubs = ours.filter((node) => !repeaters.includes(node));
  const isRepeater = new Set(repeaters.map((node) => node.id));
  const order = new Map(hubs.map((hub, index) => [hub.id, index]));
  const links = new Map(ours.map((node) => [node.id, []]));
  for (const link of data.links) {
    links.get(link.a)?.push({ link, node: nodes.get(link.b) });
    links.get(link.b)?.push({ link, node: nodes.get(link.a) });
  }
  const talkers = new Set((data.talkers || []).map((item) => item.node));
  const audio = new Set((data.audio || []).map(([from, to]) => `${from}>${to}`));
  // A node's own pills: its links to nodes that aren't ours. `sends`: the node hears this one, which then has a line of
  // its own to it (js/netmap-traffic.js). One can be `talking` and not be heard here, but on another of our nodes.
  const stations = (id) => links.get(id).filter(({ node }) => node && !node.ours)
    .map((item) => ({ ...item, talking: talkers.has(item.node.id), sends: audio.has(`${item.node.id}>${id}`) }));
  const home = new Map();
  // Fork feature (one Network map, #271): on a panel's map, a hub of the panel before any other, so a
  // repeater moving from a hub that has just left the map to one on it stays on the map, rather than leaving it for a
  // moment and coming back as a new card. Fork feature (idle hubs on the one map, #272): and only a hub of
  // the panel, so one whose hubs the page leaves out is in no hub there, with those hubs named on its card.
  const away = (item) => Number(Boolean(panel) && !panel.hubs.includes(item.node.id));
  const homes = (id) => order.has(id) && (!panel || panel.hubs.includes(id));
  for (const node of repeaters) {
    // Established links first: a repeater still calling one hub while it sits in another is in the one it has.
    const found = links.get(node.id).filter((item) => order.has(item.node?.id)).sort((a, b) => away(a) - away(b)
      || (a.link.mode === "connecting") - (b.link.mode === "connecting") || order.get(a.node.id) - order.get(b.node.id));
    const into = found.filter((item) => homes(item.node.id)).slice(0, 1);
    const peers = links.get(node.id).filter((item) => isRepeater.has(item.node?.id));
    // Fork feature (bridges, #230): a bridge the dashboard keeps out of its hub stays in that hub's band,
    // with no line to it (js/bridge-card.js).
    const out = found.length || !homes(node.outOf) ? "" : node.outOf;
    home.set(node.id, {
      node, hub: into[0]?.node.id || out, link: into[0]?.link || null, out: Boolean(out),
      // Links a band has no line for, named on the card instead: a second hub (ADR 0006), another repeater.
      also: [...found.filter((item) => !into.includes(item)), ...peers].map(({ node: other, link }) => ({ node: other, link })),
      stations: stations(node.id),
    });
  }
  const joins = data.links.filter((link) => order.has(link.a) && order.has(link.b));
  const bands = [];
  const roles = ours.some(({ role }) => role);
  const sorted = panel ? netmapPanelOrder(panel, hubs, order) : only ? netmapJoined(only, hubs, joins, order, roles) : netmapNest(hubs, joins, order, roles);
  const listed = new Set(panel ? sorted.map((hub) => hub.id) : []);
  const idle = [];
  for (const hub of sorted) {
    const linked = links.get(hub.id).length > 0;
    // Fork feature (bridges, #230): nor is a hub with a bridge out of it hidden, so the bridge shows.
    const holds = repeaters.some((node) => home.get(node.id).out && home.get(node.id).hub === hub.id);
    // An idle hub is hidden unless the page asked for it. A node with no role isn't one people come and go from, so
    // it always shows, and so does the hub the map is for, and every hub of its panel.
    if (!linked && !holds && netmapKind(hub) === "hub" && hub.id !== center && hub.id !== only && !listed.has(hub.id)) continue;
    const band = {
      id: hub.id, hub, linked, feet: 0, stations: stations(hub.id),
      repeaters: repeaters.map((node) => home.get(node.id)).filter((item) => item.hub === hub.id),
    };
    // Fork feature (idle hubs on the one map, #272): on a panel's map an idle hub's band comes after
    // those of the hubs with something linked, in the same order.
    if (panel?.loose && !linked && !holds) idle.push(band);
    else bands.push(band);
  }
  bands.push(...idle);
  // Fork feature (idle hubs on the one map): a panel's `loose` says which repeaters the band of those in no hub may have.
  const loose = repeaters.map((node) => home.get(node.id)).filter((item) => !item.hub && (!panel?.loose || panel.loose.has(item.node.id)));
  if (loose.length && !only) bands.push({ id: "", hub: null, repeaters: loose });
  if (panel) return { repeaters, hubs, bands, joins: joins.filter((link) => listed.has(link.a) && listed.has(link.b)) };
  return { repeaters, hubs, bands, joins: only ? joins.filter((link) => sorted.some((hub) => hub.id === link.a)) : joins };
}

// A panel's hubs in band order: its first hub, then each below the one it is joined to, by the panel's joins, which hold
// through a join's seconds of grace. Any of them the message doesn't have isn't drawn.
function netmapPanelOrder({ hubs: ids, joins }, hubs, order) {
  const known = joins.filter(({ a, b }) => order.has(a) && order.has(b));
  const sorted = [];
  for (const id of ids) {
    if (order.has(id) && !sorted.some((hub) => hub.id === id)) sorted.push(...netmapJoined(id, hubs, known, order));
  }
  return sorted;
}

// ---- Joined hubs (#161) ----

// The hubs in band order: the page's, but one joined to another goes below it, under any that joined it earlier in the
// order and whatever is joined to those. The hub that dialed is the one below; with that unknown, the later of the two.
// `roles`: whether the site has any; one without keeps the page's order whatever crosses (ADR 0003), here and below.
function netmapNest(hubs, joins, order, roles) {
  const over = new Map();
  const ends = joins.map((link) => {
    const [first, second] = [link.a, link.b].sort((a, b) => order.get(a) - order.get(b));
    return { link, below: link.dialer || second, above: link.dialer === first ? second : first };
  });
  // One in two others sits below the first, and one it has reached before one it is still connecting to.
  ends.sort((a, b) => (a.link.mode === "connecting") - (b.link.mode === "connecting") || order.get(a.above) - order.get(b.above));
  for (const { below, above } of ends) if (!over.has(below)) over.set(below, above);
  // Hubs joined in a ring are each below another: its first hub is put on top instead.
  for (const { id } of hubs) {
    const seen = new Set();
    let at = over.get(id);
    while (at && at !== id && !seen.has(at)) {
      seen.add(at);
      at = over.get(at);
    }
    if (at === id) over.delete(id);
  }
  const under = new Map(hubs.map(({ id }) => [id, hubs.filter((hub) => over.get(hub.id) === id).map((hub) => hub.id)]));
  const tops = hubs.filter(({ id }) => !over.has(id)).map(({ id }) => id);
  return netmapUncross(tops, under, roles ? joins : []).map((id) => hubs[order.get(id)]);
}

// One hub, then every hub joined to it, each below the one it is reached through, whoever dialed; none for an id that
// isn't one of ours. As in netmapNest, one it can reach over a finished join isn't put under one still connecting.
function netmapJoined(only, hubs, joins, order, roles = true) {
  if (!order.has(only)) return [];
  const places = ({ a, b }) => [order.get(a), order.get(b)].sort((x, y) => x - y);
  const ends = [...joins].sort((a, b) => (a.mode === "connecting") - (b.mode === "connecting")
    || places(a)[0] - places(b)[0] || places(a)[1] - places(b)[1]);
  const under = new Map([[only, []]]);
  for (;;) {
    const next = ends.find(({ a, b }) => under.has(a) !== under.has(b));
    if (!next) break;
    const [above, below] = under.has(next.a) ? [next.a, next.b] : [next.b, next.a];
    under.get(above).push(below);
    under.set(below, []);
  }
  return netmapUncross([only], under, roles ? joins : []).map((id) => hubs[order.get(id)]);
}

// The hubs of `tops` in band order, each followed by those `under` it, as they are listed there. Where brackets would cross,
// hubs under the same one change places as far as that leaves fewer crossings: beside the rails there is no way round one.
function netmapUncross(tops, under, joins) {
  const down = (id) => [id, ...under.get(id).flatMap(down)];
  const crossings = () => {
    const place = new Map(tops.flatMap(down).map((id, index) => [id, index]));
    const ends = joins.filter(({ a, b }) => place.has(a) && place.has(b)).map(({ a, b }) => [place.get(a), place.get(b)].sort((x, y) => x - y));
    return ends.reduce((sum, [upper, lower]) => sum + ends.filter(([other, foot]) => upper < other && other < lower && lower < foot).length, 0);
  };
  let least = crossings();
  for (let moved = true; moved && least; ) {
    moved = false;
    for (const [id, list] of under) {
      let best = list;
      for (const from of list.keys()) for (const to of list.keys()) {
        const next = [...list];
        next.splice(to, 0, ...next.splice(from, 1));
        under.set(id, next);
        const count = crossings();
        if (count < least) [least, best, moved] = [count, next, true];
      }
      under.set(id, best);
    }
  }
  return tops.flatMap(down);
}

// Each join as a bracket from its upper band to its lower, and how many leave each band's foot. One that would cross
// the card lines of a band in between goes `round`, left of the cards. `lane` counts outward from the rail, and `side`
// outward from the cards: a bracket round others lies outside them. With `lines` one between neighbors is `straight` and
// takes none of the brackets' room (Fork feature (traffic lines, #289)).
function netmapPlanJoins({ bands, joins }, lines = false) {
  const place = new Map(bands.map((band, index) => [band.id, index]));
  const plan = joins.map((link) => {
    const [upper, lower] = [place.get(link.a), place.get(link.b)].sort((a, b) => a - b);
    const straight = lines && lower - upper === 1;
    if (!straight) bands[upper].feet += 1;
    return { link, upper, lower, straight, round: bands.slice(upper + 1, lower).some((band) => band.repeaters.length > 0), lane: 0, side: 0 };
  }).sort((a, b) => a.lower - a.upper - (b.lower - b.upper) || a.upper - b.upper);
  const spread = (list, key) => list.forEach((join, index) => {
    const beside = list.slice(0, index).filter((other) => other.upper < join.lower && join.upper < other.lower);
    join[key] = Math.max(-1, ...beside.map((other) => other[key])) + 1;
  });
  spread(plan.filter((join) => !join.straight), "lane");
  spread(plan.filter((join) => join.round), "side");
  return plan;
}

// What the brackets need: `reach` left of the rails, and `left` of the cards beyond the edge's own padding, which has
// room for one. `spacing` is NETMAP_JOIN or, on a map with cards, NETMAP_JOIN_LINE (js/netmap-lines.js), here and below.
function netmapJoinRoom(joins, spacing) {
  if (!joins.length) return { left: 0, reach: 0 };
  const { reach, lane, clear } = spacing;
  return { left: lane * Math.max(0, ...joins.map((join) => join.side)), reach: reach + lane * Math.max(...joins.map((join) => join.lane)) + clear };
}

// From a rail's last card line to its end, for this many brackets to leave below it.
function netmapFoot(count, { clear, lane, end }) {
  return count ? clear + (count - 1) * lane + end : 0;
}

// Each bracket's line, from its lower rail's head to its upper rail's foot, kept with the lower rail so it slides along.
// `spacing` can also be the phone's (js/netmap-phone.js). On a map with cards it is `lined` (js/netmap-lines.js).
function netmapPlaceJoins(out, joins, columns, spacing) {
  const { reach, lane, end, clear, lined = false, head: above = NETMAP_CARD.height / 2 - clear - end } = spacing;
  const rail = (index) => out.rails.get(out.bands[index].id);
  const heads = new Map();
  const feet = new Map();
  // The joins come nearest lane first; a bracket outside another meets the rail further from its end.
  const spot = (store, index, step) => {
    store.set(index, (store.get(index) ?? -1) + 1);
    return end + store.get(index) * step;
  };
  for (const join of joins) {
    const coming = joins.filter((other) => other.lower === join.lower).length;
    // Above a rail's first card line there is room for two, or more closer together.
    const step = Math.min(lane, above / Math.max(1, coming - 1));
    const [lower, upper] = [rail(join.lower), rail(join.upper)];
    const head = lower.y + spot(heads, join.lower, step);
    const foot = upper.y + upper.height - spot(feet, join.upper, lane);
    const x = columns.railX - reach - lane * join.lane;
    const past = columns.cardX - clear - lane * join.side;
    let middle = [];
    if (join.round) {
      const [down, back] = [join.upper, join.lower - 1].map((index) => netmapJoinGap(out, joins, join, index));
      middle = [[x, back], [past, back], [past, down], [x, down]];
    }
    lower.joins.push({
      link: join.link, to: out.bands[join.upper].id, lined, round: join.round,
      line: [[columns.railX, head], [x, head], ...middle, [x, foot], [columns.railX, foot]],
    });
  }
}

// The brackets that cross the gap below band `index` on their way round the cards.
function netmapThrough(joins, index) {
  return joins.filter((join) => join.round && (join.upper === index || join.lower === index + 1));
}

// How tall that gap is: more than usual where its brackets, evenly spaced in it, would be too close together.
function netmapBandGap(joins, index, { turn }) {
  const through = netmapThrough(joins, index).length;
  return through > 1 ? Math.max(NETMAP_BAND_GAP, turn * (through + 1)) : NETMAP_BAND_GAP;
}

// How far down a bracket crosses the gap below band `index` on its way round the cards. The ones that leave the rail
// above turn first, outermost highest; the ones going to the rail below follow, outermost lowest, so none cross.
function netmapJoinGap(out, joins, join, index) {
  const through = netmapThrough(joins, index);
  const rank = ({ upper, side }) => (upper === index ? -side - 1 : side + 1);
  through.sort((a, b) => rank(a) - rank(b));
  const { y, height } = out.bands[index];
  return y + height + ((through.indexOf(join) + 1) * (out.bands[index + 1].y - y - height)) / (through.length + 1);
}

// A hub's band, from `top`; returns its height.
function netmapHubBand(out, band, top, columns, size, hidden) {
  const { id } = band.hub;
  const edge = { left: columns.railX, right: columns.railX + columns.rail };
  let left = top;
  let last = top; // the last card's line
  for (const item of band.repeaters) {
    const card = netmapPlaceCard(out, item, id, left, columns, hidden, size);
    const mid = netmapCardLine(card);
    if (!item.out) { // Fork feature (bridges, #230): a bridge out of the hub has no line to it
      card.line = [[card.x + card.width, mid], [edge.left, mid]];
      last = mid;
    }
    left += card.height + NETMAP_STACK;
    left = netmapHangBox(out, item, card, left, columns, size, hidden);
  }
  let right = top;
  // Fork feature (map while talking, #256): on a map with cards the nodes it dialed come first, one alone.
  for (const [kind, list] of netmapHubKinds(band.stations, hidden, size.cards)) {
    // Fork feature (traffic lines, #288): on a map with cards a box of pills has a listeners' line under
    // each row in place of the box's one line (js/netmap-lines.js).
    const box = netmapPlaceHubBox(out, { owner: id, band: id, kind, list, x: columns.boxX, y: right, room: columns.room, lined: size.cards }, size);
    const wire = right + netmapBoxWire(box);
    if (box.lined) netmapGroupLines(out, box, edge.right);
    else if (!box.unheard) box.line = [[box.x, wire], [edge.right, wire]];
    if (!box.alone) netmapTalkerLines(out, box, (leave) => {
      const exit = leave("left");
      return [...exit, [edge.right, exit.at(-1)[1]]];
    });
    right += box.height + NETMAP_STACK;
  }
  // The counts of hidden boxes go under the rail's number, so it has to be tall enough for them.
  const shut = netmapShut(band.stations, hidden);
  const counts = shut.length ? netmapRailCount(band.hub) + NETMAP_RAIL.step * (shut.length - 1) + 8 : 0;
  // A node with no role talks on its own receiver all the time, so its rail keeps the room; a hub's rarely needs it.
  const least = band.hub.tx || netmapKind(band.hub) === "node" ? NETMAP_RAIL.talking : NETMAP_RAIL.height;
  // Fork feature (hub box, #211): a hub's box is at least as tall as its content, and runs the band's height.
  const slim = netmapSlim(band); // Fork feature (idle hubs on the one map, #272)
  const box = size.railHeight?.(band.hub, { width: columns.rail, idle: !band.linked, slim, hidden: shut }) || 0;
  const height = Math.max(least, box, counts, left - top - NETMAP_STACK, right - top - NETMAP_STACK, last - top + netmapFoot(band.feet, columns.spacing));
  out.rails.set(id, {
    x: columns.railX, y: top, width: columns.rail, height, band: id, hidden: shut,
    // Where "No links" goes, level with a box's line.
    idle: band.linked ? null : { x: columns.boxX - columns.wire / 2, y: top + NETMAP_BOX.title / 2 }, slim,
    joins: [], // netmapPlaceJoins fills it
  });
  return height;
}

// Fork feature (idle hubs on the one map, #272): whether a hub's box is slim, without the day's stats
// (js/hub-box.js): its band has nothing linked and no card, not even a bridge kept out of the hub.
function netmapSlim(band) {
  return !band.linked && !band.repeaters.length;
}

// The first count's baseline on a rail, below its timer while it talks.
function netmapRailCount(hub) {
  return NETMAP_RAIL.count + (hub.tx ? NETMAP_TX.height + 4 : 0);
}

// Our repeaters in no hub: a heading, then a row each, its own boxes beside it with no rail between.
function netmapLooseBand(out, band, top, columns, size, hidden) {
  let y = top + NETMAP_HEADING;
  for (const item of band.repeaters) {
    const card = netmapPlaceCard(out, item, "", y, columns, hidden, size);
    const mid = netmapCardLine(card);
    let right = mid - NETMAP_BOX.title / 2; // the first box's line leaves the card level
    // Each other line has a place of its own further down the card's side, its talkers' before the next box's, and the
    // lower it meets the card the nearer to it it turns, so none crosses another.
    const meet = (exit, place) => {
      const level = mid + NETMAP_LOOSE.step * place;
      return [...netmapTurn(exit, columns.boxX - NETMAP_LOOSE.turn - NETMAP_LOOSE.lane * place, level), [card.x + card.width, level]];
    };
    netmapKinds(item.stations, hidden).forEach(([kind, list], index) => {
      const box = netmapPlaceBox(out, { owner: item.node.id, band: "", kind, list, x: columns.boxX, y: right, room: columns.room }, size);
      const wire = right + NETMAP_BOX.title / 2;
      box.line = index ? meet([[box.x, wire]], 2 * index) : [[box.x, mid], [card.x + card.width, mid]];
      netmapTalkerLines(out, box, (leave) => meet(leave("left"), 2 * index + 1));
      right += box.height + NETMAP_STACK;
    });
    y = Math.max(y + card.height, right - NETMAP_STACK) + NETMAP_STACK;
  }
  return y - NETMAP_STACK - top;
}

function netmapPlaceCard(out, item, band, y, columns, hidden, size) {
  const shut = netmapShut(item.stations, hidden);
  const noted = item.also.length > 0 || !item.node.online || shut.length > 0;
  const card = {
    x: columns.cardX, y, width: columns.card, height: NETMAP_CARD.height + (noted ? NETMAP_CARD.note : 0),
    band, link: item.link, also: item.also, hidden: shut, line: null, out: item.out, // out: js/bridge-card.js
  };
  if (size.cards) { // measured, as they are HTML (#209)
    card.height = Math.ceil(size.cardHeight(item.node, card));
    card.middle = card.height / 2;
  }
  out.cards.set(item.node.id, card);
  return card;
}

// The height at which a card's line leaves it (Fork feature (full repeater cards on the map)).
function netmapCardLine(card) {
  return card.y + (card.middle ?? NETMAP_CARD.height / 2);
}

// A repeater in a hub can have links of its own too. They aren't the hub's, so they don't go in its boxes: they hang in
// one under the repeater's card. Returns where the next card goes.
function netmapHangBox(out, item, card, y, columns, size, hidden) {
  // It mixes both kinds: a filter drops that kind's pills, and the box goes when none are left.
  const list = item.stations.filter((station) => netmapShows(station, hidden));
  if (!list.length) return y;
  const box = netmapPlaceBox(out, {
    owner: item.node.id, band: card.band, kind: "own", list,
    x: card.x + NETMAP_INDENT, y: y - NETMAP_STACK / 2, room: columns.card - NETMAP_INDENT,
  }, size);
  const wire = box.y + NETMAP_BOX.title / 2;
  box.line = netmapTurn([[box.x, wire]], card.x + NETMAP_HANG, card.y + card.height);
  netmapTalkerLines(out, box, (leave) => netmapTurn(leave("left"), card.x + NETMAP_TALKER.own, card.y + card.height));
  return box.y + box.height + NETMAP_STACK;
}

// A node's stations by box: linked nodes, then app users; a box with nobody in it isn't drawn.
// A kind the page's filters hide is left out, apart from its talkers (netmapShows), whose box comes after the others so
// that they stay where they are while it comes and goes.
function netmapKinds(stations, hidden) {
  const shown = stations.filter((station) => netmapShows(station, hidden));
  return [["nodes", shown.filter(({ node }) => !node.app)], ["apps", shown.filter(({ node }) => node.app)]]
    .filter(([, list]) => list.length).sort(([a], [b]) => hidden.has(a) - hidden.has(b));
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

// The kinds the filters hide, and whether a talker among them still shows (with cards, #212).
function netmapHiding({ hidden = new Set() }, { cards }) {
  return Object.assign(new Set(hidden), { talking: cards });
}

// Whether a station of a node's (netmapGroups's) has its pill: its kind isn't hidden, or it talks where talkers show.
function netmapShows({ node, talking }, hidden) {
  return !hidden.has(netmapStation(node)) || Boolean(hidden.talking && talking);
}

// The kinds the filters hide, and who is in each, as counts for the rail or card in place of their boxes. shown: a talker
// in one has a pill of its own, so the count needn't name them.
function netmapShut(stations, hidden) {
  return NETMAP_KINDS
    .map((kind) => ({ kind, ids: stations.filter(({ node }) => netmapStation(node) === kind).map(({ node }) => node.id), shown: Boolean(hidden.talking) }))
    .filter(({ kind, ids }) => hidden.has(kind) && ids.length);
}

// A box and its pills, wrapped into as many columns as fit in `room`. A column is as wide as the widest usual pill; one
// much wider (a long app user name) takes two or more, so it doesn't cost every other pill its place. A busy box's pills
// are compact, and once they wrap its columns share all of `room`, as they always do with `fill`. `shape` is the pills'.
// One with too many rows is placed again with room for its scroll `bar`, and cut (js/netmap-crowd.js).
// Fork feature (traffic lines, #288): with `lined` it has room for its listeners' lines and its talkers'
// (js/netmap-lines.js), the same at rest and while someone talks, and those it hears come first, so their lines are above
// the others'. Fork feature (traffic lines, #290): with `single` each pill has a row of its own.
function netmapPlaceBox(out, spec, size) {
  const { owner, band, kind, list, x, y, room, shape = NETMAP_PILL, fill = false, bar = 0, lined = false, single = false } = spec;
  const { pad, title } = NETMAP_BOX;
  const { gap, height, under = false } = shape;
  const { lane, rows, foot, lead } = lined ? NETMAP_LINE : { lane: 0, rows: gap, foot: pad, lead: 0 };
  const inner = room - 2 * pad - lane - bar;
  const sorted = [...list].sort(netmapPillOrder);
  if (lined) sorted.sort((a, b) => Boolean(b.sends) - Boolean(a.sends)); // one talking on another hub isn't heard here
  const compact = !single && list.length > NETMAP_COMPACT; // one to a row has room for its number
  const measure = (node, link) => Math.min(Math.ceil(size.pill(node, link, compact)), netmapChipMax(node, size), inner); // #258
  // A talker's timer comes on top, and only its own pill pays for it: the columns stay as wide as they were.
  const quiet = sorted.map(({ node, link }) => ({ node: node.tx ? { ...node, tx: null } : node, link }));
  const silent = quiet.map(({ node, link }) => measure(node, link));
  const timed = quiet.map(({ node }, index) => Math.min(size.timed(node, silent[index], under), inner));
  const widths = silent.map((width, index) => (sorted[index].node.tx ? timed[index] : width));
  // Next to a bare callsign an arrow is a lot of width: in a compact box only its own pill pays for it.
  const bare = quiet.map(({ node, link }) => measure(node, compact ? {} : link));
  const middle = [...bare].sort((a, b) => a - b)[bare.length >> 1];
  const usual = Math.max(...bare.filter((width) => width <= middle * NETMAP_PILL.usual)) + gap;
  const fit = single ? 1 : Math.max(1, Math.floor((inner + gap) / usual));
  const column = fill || (compact && fit < list.length) ? Math.floor((inner + gap) / fit) : usual;
  const grid = widths.map((width) => Math.min(Math.ceil((width + gap) / column), fit) * column - gap);
  // With one column, or room for everyone in one row, a talker's pill takes just what it needs, so a key-up doesn't
  // start another row.
  const snug = grid.map((width, index) => (sorted[index].node.tx ? Math.max(widths[index], column - gap) : width));
  const placed = fit === 1 || snug.reduce((sum, width) => sum + width + gap, -gap) <= inner ? snug : grid;
  const key = `${owner}:${kind}`;
  const pills = [];
  let [row, left, used] = [0, 0, 0];
  sorted.forEach(({ node, link, sends = false, talking = false }, index) => {
    const width = Math.min(placed[index], inner);
    if (left + width > inner) [row, left] = [row + 1, 0];
    const pill = `${owner}|${node.id}`;
    out.pills.set(pill, { id: node.id, owner, link, box: key, compact, under, sends, talks: talking, line: null, width, height, x: x + pad + lane + left, y: y + title + lead + row * (height + rows), lined, ...netmapMoreRooms(node, size) });
    pills.push(pill);
    left += width + gap;
    used = Math.max(used, left - gap);
  });
  const box = {
    x, y, owner, band, kind, pills, gap, line: null, lined,
    width: Math.max(used, Math.min(Math.ceil(size.title(kind, list.length)), inner)) + 2 * pad + lane + bar,
    height: title + lead + (row + 1) * (height + rows) - rows + foot,
    most: netmapBoxMost(silent, timed, { column, fit, gap, inner }) + 2 * pad + lane,
  };
  if (lined) netmapLinedRoom(out, box);
  const crowded = out.scrolled && kind !== "own" && row >= NETMAP_CROWD.rows;
  if (crowded && !bar) return netmapPlaceBox(out, { ...spec, bar: NETMAP_CROWD.bar }, size);
  if (crowded) netmapCrowd(box, { ...shape, gap: rows, lead: lined ? lead : 0 }, out.scrolled.get(key) || 0);
  out.boxes.set(key, box);
  return box;
}

// The widest the pills above get with any one of them talking, or none: an open branch goes by this and not by the width
// now, so that a key-up doesn't move it (js/netmap-far.js). Once they wrap they are taken to fill their columns.
function netmapBoxMost(silent, timed, { column, fit, gap, inner }) {
  const cells = silent.map((width) => Math.min(Math.ceil((width + gap) / column), fit) * column - gap);
  const talking = timed.map((width) => Math.max(width, column - gap));
  if (fit === 1) return Math.min(Math.max(...cells, ...talking), inner);
  const row = cells.reduce((sum, width) => sum + width + gap, -gap);
  const rows = [row, ...cells.map((cell, index) => row - cell + talking[index])];
  return Math.max(...rows.map((width) => (width <= inner ? width : fit * column - gap)));
}

// A node ours dialed out to (class Linked) first, then who is talking, then who was heard last, newest first. The rest
// by callsign, then the nodes whose description has none, by number.
function netmapPillOrder(a, b) {
  const [first, second] = [a, b].map(({ node }) => node.call);
  return (b.link.class === "linked") - (a.link.class === "linked") || b.talking - a.talking
    || (b.node.heard || 0) - (a.node.heard || 0)
    || !first - !second || first.localeCompare(second) || a.node.id.localeCompare(b.node.id, undefined, { numeric: true });
}
