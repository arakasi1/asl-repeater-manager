// Puts the map's layout in each of the map check's states and holds rules to it: the map check's own (tools/map-check/rules.js)
// that say where things are, and those of LAYOUT_RULES. test_map_layout.py says which site, maps and widths.

// What the browser measures of a repeater's card and a hub's box, on a map with cards: how wide it needs to be, and how tall it
// is in the wide form and on a phone.
const CARD = { width: 290, wide: 148, phone: 121 };
const HUB_BOX = { width: 169, wide: 242, phone: 116 };

// The section map is drawn closer than LEAST, which is for the traffic lines of a map with cards: pills are 6 px apart, and the
// lines of up to two neighbors share that; a bracket is 6 px from a card's line.
const SECTION_LEAST = { beside: 2, edge: 4, lines: 6, branch: 7 };

// How wide a character is in each of the map's fonts: about its average in the default theme.
const CHARACTER = {
  name: 7, number: 6.9, note: 5.3, tag: 6.9, call: 8, app: 6, title: 6.4, count: 6.6, "tx-text": 6.2,
  "far-number": 6.3, "far-call": 6.7, "far-title": 6.1, via: 4.9,
};

const SCROLL_STEP = 97; // px: no multiple of a row of pills, so rows are seen whole, cut and gone
const CLOSE_STEP = 7; // px: on the section map, where a line starts at its pill or at the box's edge by a few px of scrolling

const LAYOUT_RULES = {
  // Nothing sticks out of the map, and nothing is on top of something else: what is in a box or branch is wholly in it, and on
  // nothing else in it.
  places({ nodes, hubs, boxes, branches, far, stage }, expected, fail) {
    const shown = ({ rect, view }) => (view ? { ...rect, t: Math.max(rect.t, view.t), b: Math.min(rect.b, view.b) } : rect);
    const solid = [
      ...nodes.filter(({ shows }) => shows !== "none").map((node) => ({ name: `${node.id} on ${node.hub || "no hub"}`, rect: shown({ ...node, rect: node.reach }), within: node.box })),
      ...hubs.map(({ name, rect }) => ({ name: `hub ${name}`, rect })),
      ...far.map(({ name, of, rect }) => ({ name: `${name} beyond ${of}`, rect, within: of })),
    ];
    const frames = [...boxes.map(({ name, rect }) => ({ name, rect })), ...branches.map(({ key, rect }) => ({ name: key, rect }))];
    const inside = (one, other) => one.l >= other.l && one.r <= other.r && one.t >= other.t && one.b <= other.b;
    const meet = (one, other) => overlap(one.l, one.r, other.l, other.r) > 0 && overlap(one.t, one.b, other.t, other.b) > 0;
    // On a phone with cards an open branch is in the box of its pill, and so is what is in it.
    const holds = (box, { name }) => boxes.some((item) => item.name === box.name) && branches.some(({ key }) => key === name) && inside(frames.find((item) => item.name === name).rect, box.rect);
    for (const { name, rect } of [...solid, ...frames]) if (!inside(rect, stage)) fail(`${name} sticks out of the map`);
    solid.forEach((one, index) => {
      for (const other of solid.slice(index + 1)) if (meet(one.rect, other.rect)) fail(`${one.name} is on top of ${other.name}`);
      const own = frames.find(({ name }) => name === one.within);
      if (own && !inside(one.rect, own.rect)) fail(`${one.name} isn't inside ${own.name}`);
      for (const frame of frames) {
        if (frame !== own && !(own && holds(frame, own)) && meet(one.rect, frame.rect)) fail(`${one.name} is on top of ${frame.name}`);
      }
    });
    frames.forEach((one, index) => {
      for (const other of frames.slice(index + 1)) if (meet(one.rect, other.rect) && !holds(one, other)) fail(`${one.name} is on top of ${other.name}`);
    });
  },

  // A join's line goes from the one hub to the other, and a branch's from its pill, or the box that pill is scrolled out of
  // sight in, to the branch.
  "both ends"({ lines, nodes, hubs, boxes, branches }, expected, fail) {
    const rectOf = (list, name) => list.find((item) => item.name === name)?.rect;
    for (const line of lines.filter(({ role }) => role === "join")) {
      const [to, from] = line.name.replace("join ", "").split("-");
      leads(line, [rectOf(hubs, from)], [rectOf(hubs, to)], fail);
    }
    for (const line of lines.filter(({ role }) => role === "branch")) {
      const [owner, id, ...further] = line.name.replace("branch ", "").split("|");
      if (further.length) continue; // one opened in a branch starts at a far node, whose place the box's `far` has
      const from = nodes.filter((node) => node.id === id && node.hub === owner).flatMap(({ reach, view, box }) => (view ? [reach, rectOf(boxes, box)] : [reach]));
      leads(line, from, [branches.find(({ key }) => key === `${owner}|${id}`)?.rect], fail);
    }
  },
};

// The section map: a card and a box have one line each, straight to their hub, and so has whoever the hub hears in a box.
// The others in it have none, as the box's is for them.
const SECTION_RULES = {
  "own lines"({ lines, nodes, hubs, boxes }, expected, fail) {
    const known = new Set();
    const check = (name, wanted, from, hub) => {
      const found = lines.filter((line) => line.name === `line of ${name}`);
      found.forEach((line) => known.add(line));
      if (found.length !== wanted) fail(`${name} has ${found.length} lines, not ${wanted}`, ...found);
      const to = [...hubs.map(({ name: id, rect }) => ({ id, rect })), ...nodes.filter(({ box }) => !box)].find(({ id }) => id === hub)?.rect;
      for (const line of found) leads(line, from, [to], fail);
    };
    for (const { name, rect } of boxes) check(name, 1, [rect], name.split(":")[0]);
    for (const { id, hub, box, reach, view } of nodes) {
      if (!box) check(id, hub ? 1 : 0, [reach], hub);
      else check(`${hub}|${id}`, expected.audio.includes(`${id}>${hub}`) ? 1 : 0, view ? [reach, boxes.find(({ name }) => name === box).rect] : [reach], hub);
    }
    for (const line of lines) if (["node", "box", "listeners"].includes(line.role) && !known.has(line)) fail("leads to nobody", line);
  },
};

// Whether a line starts at one of the rects `from` and ends at one of `to`.
function leads(line, from, to, fail) {
  const [start, end] = ends(line);
  for (const [point, rects, how] of [[start, from, "start"], [end, to, "end"]]) {
    if (!rects.some((rect) => rect && distanceTo(point, rect) <= NETMAP_LINE.clear)) fail(`doesn't ${how} at what it is for`, line);
  }
}

// "one line" and "talker listens" are about traffic lines, which only a map with cards has.
const CARDS_CHECKS = { ...pick(RULES, "set up", "crossing", "gap", "one line", "talker listens"), ...LAYOUT_RULES };
const SECTION_CHECKS = {
  ...LAYOUT_RULES, ...SECTION_RULES,
  // A repeater with links of its own is to them what a hub is to its own.
  "set up": (drawing, ...rest) => {
    const cards = drawing.nodes.filter(({ box }) => !box).map(({ id, rect }) => ({ name: id, rect, words: "" }));
    RULES["set up"]({ ...drawing, hubs: [...drawing.hubs, ...cards] }, ...rest);
  },
  crossing: (drawing, ...rest) => RULES.crossing(withoutSharedLane(drawing), ...rest),
  gap: (drawing, ...rest) => RULES.gap(withoutSharedLane(drawing), ...rest),
};

// On a phone the talkers in a hub's second box have one lane between them (docs/features.md, "The path"), from where their
// lines meet up to the hub, and nothing else. So all but the one that comes in nearest to the hub end just short of the next here.
function withoutSharedLane(drawing) {
  if (!drawing.phone) return drawing;
  const lines = [...drawing.lines];
  for (const { name } of drawing.hubs) {
    const [, second] = drawing.boxes.filter((box) => box.name.startsWith(`${name}:`));
    if (!second) continue;
    const talkers = drawing.nodes.filter(({ box }) => box === second.name).map(({ id }) => `line of ${name}|${id}`);
    const lane = (line) => line.points.at(-1);
    const turn = (line) => line.points.at(-2)[1];
    const sharing = lines.filter((line) => talkers.includes(line.name)).sort((a, b) => turn(a) - turn(b));
    sharing.slice(1).forEach((line, index) => {
      const nearer = sharing[index];
      if (lane(line).join() !== lane(nearer).join()) return;
      const end = [lane(line)[0], Math.min(turn(line), turn(nearer) + SECTION_LEAST.lines)];
      const last = line.pieces.at(-1);
      lines[lines.indexOf(line)] = { ...line, points: [...line.points.slice(0, -1), end], pieces: [...line.pieces.slice(0, -1), [last[0], end]] };
    });
  }
  return { ...drawing, lines };
}

function pick(rules, ...names) {
  return Object.fromEntries(names.map((name) => [name, rules[name]]));
}

// ---- A state's layout ----

// What no state of the map check has: links of a repeater's own with a branch open, a repeater without a label (`plain`) or
// `offline`, a bridge the dashboard keeps `out` of a hub, who is keyed `beyond` the node a hub dialed out to, and the map of one
// `hub` alone. The map check's rules are about the lines of hubs, so these are laid out for placesOf only.
const ownLinks = (group) => ({ hubs: { 1993: { cards: ["1991", "1992"], dialed: ["1983"], nodes: ["1981"] }, 1991: group } });
const OWN = ownLinks({ nodes: ["1957", "1958"], apps: ["N0XAA"] });
const MORE_STATES = {
  "own-links": { ...OWN, talk: ["1957"], open: { 1957: ["1975", "1980"] }, plain: ["1991"], offline: ["1992"] },
  "bridge-out": { ...OWN, out: { 1988: "1993" }, beyond: { 1983: { id: "1950", desc: "N0NET", count: 2 } }, talk: ["1983"] },
  "one-hub": { ...OWN, hub: "1993" },
};
// What the rules are held to on the section map alone: two talkers in a box that is the hub's only one, two that are out of view at
// either end of the box or both at its foot, and one with somebody before them in their row. Whoever the hub dialed comes first.
const SECTION_STATES = {
  "crowd-only": { ...only({ apps: crowdOf(60) }), scroll: "1993:apps", talk: ["N0XGA", "N0XHA"] },
  "crowd-apart": { ...only({ ...HUB, apps: crowdOf(60).slice(30), dialed: crowdOf(30) }), scroll: "1993:apps", talk: ["N0XGA", "N0XHB"] },
  "crowd-below": { ...only({ ...HUB, apps: crowdOf(60).slice(30), dialed: crowdOf(30) }), scroll: "1993:apps", talk: ["N0XGB", "N0XHB"] },
  "crowd-after": { ...only({ ...HUB, apps: crowdOf(60).slice(1), dialed: crowdOf(1) }), scroll: "1993:apps", talk: ["N0XGA"] },
  // Someone talks in a repeater's own links with a branch open there: their own, the one of who is beside them, of who is above
  // them, and with nobody after them in the box. Only on a phone (`narrow`) does such a branch have a line.
  "own-talks": { narrow: true, ...OWN, talk: ["1957"], open: { 1957: ["1975", "1980"] } },
  "own-beside": { narrow: true, ...OWN, talk: ["N0XAA"], open: { 1957: ["1975", "1980"] } },
  "own-above": { narrow: true, ...ownLinks({ dialed: ["1957", "1958"], nodes: ["1959", "1974"] }), talk: ["1959"], open: { 1958: ["1975", "1980"] } },
  "own-last": { narrow: true, ...ownLinks({ dialed: ["1957", "1958"], nodes: ["1959"] }), talk: ["1959"], open: { 1957: ["1975"], 1958: ["1980"] } },
};
const ALL_STATES = { ...STATES, ...MORE_STATES, ...SECTION_STATES };

// What a map measures with, on a site that `crawls` AllStarLink or not, which decides if its pills keep room for a +N.
function mapSizes(cards, crawls) {
  const size = netmapSizes({ cards, crawls, width: (font, text) => CHARACTER[font] * text.length });
  if (!cards) return size;
  const height = (box) => (_node, at) => (at.phone ? box.phone : box.wide);
  return {
    ...size, wire: NETMAP_HTML_WIRE, cardBounds: NETMAP_HTML_CARD, card: () => CARD.width, cardHeight: height(CARD),
    railBounds: NETMAP_HUB_BOX, rail: () => HUB_BOX.width, railHeight: height(HUB_BOX),
  };
}

// What the server sends for a state, as the map's data, and what the map should show of it.
function stateData(name, nodes, cards) {
  const { out = {}, beyond = {}, plain = [], offline = [] } = ALL_STATES[name];
  const { messages, expected } = mapMessage(ALL_STATES[name], { nodes: nodes.map(({ id }) => ({ id, desc: "" })), snapshots: [] }, 1);
  const { data } = messages.find(({ type }) => type === "netmap");
  if (!cards) { // a filter hides a talker too, whom the count names in its place
    const kinds = new Map(expected.links.map(({ id, kind }) => [id, kind]));
    expected.talk = expected.talk.filter((id) => !expected.hide.includes(kinds.get(id)));
    expected.least = SECTION_LEAST;
  }
  for (const node of data.nodes) if (offline.includes(node.id)) node.online = false;
  for (const link of data.links) if (beyond[link.b]) link.far_talker = beyond[link.b];
  const site = nodes.map((node) => ({ ...node, label: plain.includes(node.id) ? "" : node.label, outOf: out[node.id] || "" }));
  return { data: netmapNear(data, (node) => aboutNode(node, site)), expected, hub: ALL_STATES[name].hub };
}

// What a page knows of a node of the message (js/netmap.js's netmapAbout), from the site's `nodes`.
function aboutNode({ id, desc = "", app = false }, nodes) {
  const { role = "", label = "", operator = "", outOf = "" } = nodes.find((node) => node.id === id) || {};
  const call = app ? id : desc.split(" ")[0];
  return { role, call, name: label || id, number: label ? id : call, tag: label && operator, frequency: "", outOf };
}

// The layout of it on a stage this wide, with its crowded box scrolled `by`: js/netmap.js's netmapPlan for the page's one map.
function stateLayout({ data, expected, hub = "" }, nodes, cards, size, width, by) {
  const hubs = nodes.filter(({ role }) => role === "hub").map(({ id }) => id);
  const joins = expected.joins.filter(({ a, b }) => data.links.some((link) => link.a === a && link.b === b && link.mode !== "connecting"));
  const panel = cards && !hub ? { hubs, joins, loose: new Set(nodes.map(({ id }) => id)) } : null;
  return netmapLayout(data, { width, hidden: new Set(expected.hide), hub, panel, scrolled: new Map([[expected.scroll, by]]) }, "", size);
}

// ---- Checking ----

// Every state, or those `names`, at each of `stages`, { name: how wide the stage is }. Returns { failures, forms }: { stage, state,
// rule, lines, why, at } for each thing wrong, `at` how far the box was scrolled at the first of it, and which form each stage gets.
function checkLayouts(nodes, cards, stages, names = Object.keys(cards ? STATES : { ...STATES, ...SECTION_STATES })) {
  const failures = [];
  const forms = {};
  for (const [stage, width] of Object.entries(stages)) {
    forms[stage] = new Set();
    for (const name of names) {
      const size = mapSizes(cards, Boolean(ALL_STATES[name].open)); // as in the map check (tools/map-check/run.js's prepareState)
      const asked = stateData(name, nodes, cards);
      const layoutAt = (by) => stateLayout(asked, nodes, cards, size, width, by);
      const found = new Map();
      const add = (at, rule, why, lines = []) => {
        const of = lines.map((line) => line.name).sort().join(" / ");
        const text = [rule, of, why].join(": ");
        if (!found.has(text)) found.set(text, { stage, state: name, rule, lines: of, why, at });
      };
      const first = layoutAt(0);
      forms[stage].add(first.phone ? "phone" : "wide");
      if (ALL_STATES[name].narrow && !first.phone) continue;
      const most = scrollMost(first, asked.expected.scroll);
      // At its top, with the first row cut, halfway and at its foot; on the section map all the way down.
      const close = cards ? [] : Array.from({ length: Math.ceil(most / CLOSE_STEP) }, (_, index) => CLOSE_STEP * index);
      for (const by of new Set([0, Math.min(9, most), Math.round(most / 2), most, ...close])) {
        const drawing = layoutDrawing(layoutAt(by), asked.data, asked.expected.talk);
        for (const [rule, check] of Object.entries(cards ? CARDS_CHECKS : SECTION_CHECKS)) check(drawing, asked.expected, (why, ...lines) => add(by, rule, why, lines));
      }
      if (most) checkScrolling(asked, first, layoutAt, most, (by, why) => add(by, "scrolling", why));
      failures.push(...found.values());
    }
    forms[stage] = [...forms[stage]];
  }
  return { failures, forms };
}

// Where the nodes are in each of MORE_STATES at each of `stages`: for each band its cards, those `unlinked` to its hub, and the
// boxes with their pills, a pill with a second line for who is keyed beyond it marked "via", and the open branches.
function placesOf(nodes, cards, stages) {
  const places = (layout) => ({
    bands: Object.fromEntries(layout.bands.map(({ id }) => [id, [...layout.cards].filter(([, at]) => at.band === id).map(([card]) => card)])),
    unlinked: [...layout.cards].filter(([card, at]) => at.band && !at.line && !layout.rails.get(at.band).lines?.some(({ beyond }) => beyond.includes(card))).map(([card]) => card),
    boxes: Object.fromEntries([...layout.boxes].map(([key, box]) => [key, box.pills.map((pill) => layout.pills.get(pill)).map(({ id, via }) => (via ? `${id} via` : id))])),
    branches: Object.fromEntries([...layout.branches].map(([key, { nodes: far }]) => [key, far.map((name) => layout.far.get(name).id)])),
  });
  return Object.fromEntries(Object.entries(stages).map(([stage, width]) => [stage, Object.fromEntries(Object.keys(MORE_STATES).map((name) => {
    const asked = stateData(name, nodes, cards);
    return [name, places(stateLayout(asked, nodes, cards, mapSizes(cards, true), width, 0))];
  }))]));
}

// The hubs of a state from the top band down, on a wide map, or on that of one `hub`.
function bandOrder(name, nodes, cards, hub) {
  return stateLayout({ ...stateData(name, nodes, cards), hub }, nodes, cards, mapSizes(cards, false), 922, 0).bands.map(({ id }) => id);
}

function scrollMost(layout, key) {
  const box = layout.boxes.get(key);
  return box?.scroll ? Math.floor(box.scroll.full - netmapCrowdView(box).height) : 0;
}

// Scrolling a box changes the lines of the layout the map was drawn from, in place. At each place, down to the box's foot and
// back to its top, they are those of a new layout there. The page makes that new layout itself for the lines of single pills
// and of branches (js/netmap-crowd.js's netmapCrowdScrolled), except on a phone with cards.
function checkScrolling({ data, expected }, layout, layoutAt, most, fail) {
  const crowd = { scrollTop: 0 };
  const map = { drawn: { data, layout }, crowds: new Map([[expected.scroll, crowd]]), items: new Map() };
  const linesOf = (from) => layoutDrawing(from, data, expected.talk).lines
    .filter(({ role, name }) => layout.spine || role === "listeners" || (role !== "branch" && !name.includes("|")))
    .map(({ name, points, merges }) => JSON.stringify([name, points, merges])).sort();
  const down = [...Array.from({ length: Math.ceil(most / SCROLL_STEP) }, (_, index) => SCROLL_STEP * index), most];
  const anew = new Map(down.map((by) => [by, linesOf(layoutAt(by))]));
  for (const by of [...down, ...[...down].reverse()]) {
    crowd.scrollTop = by;
    if (layout.spine) netmapSpineScrolled(map);
    else netmapLinedScrolled(map, layout);
    layout.boxes.get(expected.scroll).scroll.by = by; // how far its pills and the lines among them are moved up
    const [now, wanted] = [linesOf(layout), anew.get(by)];
    if (now.join() === wanted.join()) continue;
    const wrong = now.find((line) => !wanted.includes(line)) || wanted.find((line) => !now.includes(line));
    return fail(by, `the lines aren't those of a new layout: ${wrong}`);
  }
}
