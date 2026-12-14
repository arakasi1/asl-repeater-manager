// Fork feature (network map, arakasi1/sm-elite#99). With [site] network_map set,
// a "Network map" section right after the hub cards, above any node cards
// (after the node cards on a site without hubs), draws our nodes and their direct links as a bubble map, live.
// It opens and closes in place, closed at first, and each browser keeps its
// choice (arakasi1/sm-elite#117). The server builds the map (smelite/netmap.py)
// and sends it as "netmap" messages while the page says the map is open, which
// it does only while the section is open and the tab is visible, so a page in
// the background costs no polls and no far-ring crawl. It carries our nodes,
// the nodes linked to them (app users as small satellite dots), each link's
// mode, the talkers and the links the audio crosses. The talker's bubble
// glows in the Transmitting colour and dashes run along the audio's path from
// its source outward; a monitor link gets an arrowhead at the end that listens. With prefers-reduced-motion the path is
// highlighted and nothing moves (css/netmap.css).
//
// Far rings (arakasi1/sm-elite#100), with network_map = asl: the server adds
// nodes and links from AllStarLink's stats ("far": true), each node with when
// its stats were read ("asof") and, where its stats list links beyond the map,
// how many ("more"). They are drawn dimmer, under the live layer; a far node's
// keyed flag is a dotted amber ring, never a glow or an audio path, since it's
// a minute or more old. "+N" beside a node asks the server to draw that branch
// (it only queues it within the shared budget). Past the server's node cap the
// map says so and links to AllStarLink's own chart.
//
// The layout spreads out from one node: at first the hub with the most links;
// a tile's or hub card's "Network map" item opens the section and centres that node. The
// centre's links go all the way round it; every other node's fan out beyond
// it, away from the node before, each branch's slice as wide as the nodes
// below it need, so a branch stays together. Groups the centre doesn't reach
// sit beside its own, below it on a phone. Elements are kept per node and per
// link and moved in place, so a running animation isn't restarted.
//
// Loaded before app.js; uses its globals (state, $, networkNode, nodeLabel,
// nodeName, labelled, whenLabel, allNodeIds) and network.js's (outsideName,
// statsLinks, classTag, tag, STATS_BASE, networkRole), and verbs.js's menuItem
// and actionsMenu, only when called. app.js calls wireNetmap, onNetmap and netmapResume, and
// inserts node cards before netmapBelowCards(); network.js calls netmapMenu
// once per tile and hub card. js/shown-report.js tells the server whether the
// map is open.

const NETMAP_SVG = "http://www.w3.org/2000/svg";
// Bubble radii in CSS pixels: the drawing is laid out at the stage's own size, so text never scales down.
const NETMAP_RADIUS = { hub: 20, ours: 15, outside: 9, far: 7, app: 5 };
const NETMAP_HIT = 14; // a 28 px target round the small bubbles (WCAG 2.5.8)
// The farthest a node draws past its bubble: a talker's glow, with reduced motion a steady ring this many times its
// halo's radius (css/netmap.css). A label keeps NETMAP_CLEAR pixels past its own node's glow and from other labels
// and bubbles, more than its halo (the stage-coloured stroke round its letters) reaches (#119).
const NETMAP_GLOW = 1.15;
const NETMAP_CLEAR = 3;
// How far out past the near ring a label may go, in rings (pixels), when nearer spots are taken; and how far past it
// a label gets a leader line to its bubble, so it can't be read as a neighbour's.
const NETMAP_RINGS = [0, 8, 18, 30, 44, 60, 78];
const NETMAP_LEADER = 6;
// A leader line crossing a label or a link line (or coming within NETMAP_CLEAR of a link) counts as much as this much
// overlap (square pixels) when a label's spot is scored, about a small corner of a label; one through another bubble
// counts twice that.
const NETMAP_CROSSING = 40;
const NETMAP_MARGIN = { x: 64, y: 46 };
const NETMAP_MAX_SCALE = 170; // pixels per link at the most, so a small network doesn't sprawl
const NETMAP_OPEN_KEY = "smelite-netmap-open";
const netmapState = {
  data: null, root: "", selected: "", section: null, frame: 0, nodes: new Map(), links: new Map(),
  audio: new Map(), more: new Map(), leaders: new Map(), measure: null,
};

function wireNetmap() {
  if (!state.boot?.network_map) return;
  const section = netmapSection();
  section.open = localStorage.getItem(NETMAP_OPEN_KEY) === "yes";
  section.addEventListener("toggle", () => {
    if (section.open) localStorage.setItem(NETMAP_OPEN_KEY, "yes");
    else localStorage.removeItem(NETMAP_OPEN_KEY);
    netmapSync();
    netmapDraw();
  });
}

// A "Network map" item in a tile's ⋯ or a hub card's More, which listeners get too (js/verbs.js's actionsMenu).
function netmapMenu(host, id, kind) {
  if (!state.boot?.network_map) return;
  const name = nodeLabel(id) || id;
  const menu = actionsMenu(host, id, kind, `Network map of ${name}`);
  menu.querySelector(".menu-panel").append(menuItem("Network map", `Network map centred on ${name}`, menu, () => openNetmap(id)));
}

// ---- The section ----

function netmapEl(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function netmapSvg(tag, attrs = {}) {
  const node = document.createElementNS(NETMAP_SVG, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  return node;
}

// Built once, right after the hub cards, so a full node card shown below them doesn't push it down; on a site
// without hubs, last in the nodes column, after the node cards. app.js's pruning leaves it alone.
function netmapSection() {
  const section = netmapEl("details", "netmap-section panel");
  section.id = "netmap-section";
  const summary = netmapEl("summary", "netmap-summary");
  summary.append(netmapEl("h2", "", "Network map"));
  const head = netmapEl("header", "netmap-head");
  const air = netmapEl("p", "netmap-air", "Quiet");
  air.setAttribute("aria-live", "polite");
  const scope = netmapEl("p", "netmap-scope muted");
  const whole = netmapEl("button", "ghost netmap-whole", "Whole network");
  whole.type = "button";
  whole.addEventListener("click", () => netmapCentre(""));
  scope.append(netmapEl("span", "netmap-centre"), whole, netmapEl("span", "netmap-far"));
  head.append(air, scope);
  const stage = netmapEl("div", "netmap-stage");
  const svg = netmapSvg("svg", { class: "netmap-svg", role: "group" });
  const defs = netmapSvg("defs");
  for (const [id, className] of [["netmap-arrow", "netmap-arrow"], ["netmap-arrow-hot", "netmap-arrow hot"]]) {
    const marker = netmapSvg("marker", {
      id, class: className, viewBox: "0 0 10 10", refX: "9", refY: "5", markerWidth: "9", markerHeight: "9",
      markerUnits: "userSpaceOnUse", orient: "auto",
    });
    marker.append(netmapSvg("path", { d: "M0 0 L10 5 L0 10 z" }));
    defs.append(marker);
  }
  svg.append(defs, netmapSvg("g", { class: "netmap-links" }), netmapSvg("g", { class: "netmap-audio" }),
    netmapSvg("g", { class: "netmap-leaders" }), // Fork fix (arakasi1/sm-elite#119)
    netmapSvg("g", { class: "netmap-more" }), netmapSvg("g", { class: "netmap-nodes" }));
  const empty = netmapEl("p", "netmap-empty muted", "Waiting for the nodes' first polls…");
  stage.append(svg, empty);
  const info = netmapEl("section", "netmap-info");
  info.setAttribute("aria-label", "Selected node");
  section.append(summary, head, stage, info, netmapKey());
  if (netmapAfterHubs()) $("network").after(section);
  else $("nodes").append(section);
  new ResizeObserver(() => netmapDraw()).observe(stage);
  netmapState.section = section;
  return section;
}

function netmapAfterHubs() {
  return allNodeIds().some((id) => networkRole(id) === "hub");
}

// app.js inserts a node card that sorts last before this: the section on a site without hubs, so the cards stay
// above it; nothing (the end of the column) on a site with hubs, where the section sits above the cards.
function netmapBelowCards() {
  return netmapState.section && !netmapAfterHubs() ? netmapState.section : null;
}

// The key below the map, drawn with the map's own marks.
function netmapKey() {
  const key = netmapEl("p", "netmap-key muted");
  const item = (text, draw) => {
    const swatch = netmapSvg("svg", { class: "netmap-swatch", viewBox: "0 0 28 14", "aria-hidden": "true" });
    swatch.append(...draw());
    const span = netmapEl("span", "netmap-key-item");
    span.append(swatch, text);
    key.append(span);
  };
  item("Talking", () => [netmapSvg("circle", { cx: 14, cy: 7, r: 5, class: "key-talker" })]);
  item("Audio", () => [netmapSvg("line", { x1: 2, y1: 7, x2: 26, y2: 7, class: "key-audio" })]);
  item("Listens only", () => [netmapSvg("line", { x1: 2, y1: 7, x2: 24, y2: 7, class: "key-link", "marker-end": "url(#netmap-arrow)" })]);
  item("Connecting", () => [netmapSvg("line", { x1: 2, y1: 7, x2: 26, y2: 7, class: "key-connecting" })]);
  item("App user", () => [netmapSvg("circle", { cx: 14, cy: 7, r: 3.5, class: "key-app" })]);
  if (state.boot?.network_map === "asl") {
    item("Beyond our links (AllStarLink, delayed)", () => [
      netmapSvg("line", { x1: 2, y1: 7, x2: 18, y2: 7, class: "key-far-link" }),
      netmapSvg("circle", { cx: 22, cy: 7, r: 4, class: "key-far" }),
    ]);
    item("Keyed, delayed", () => [netmapSvg("circle", { cx: 14, cy: 7, r: 4.5, class: "key-far-keyed" })]);
  }
  return key;
}

// A tile's or hub card's Network map item: open the section (kept open, like a click on its heading), centre the node, go there.
function openNetmap(root) {
  const section = netmapState.section;
  if (!section) return;
  netmapState.root = root;
  netmapState.selected = root;
  section.open = true; // its toggle event keeps the choice
  netmapSync();
  netmapDraw();
  const summary = section.querySelector("summary");
  summary.focus({ preventScroll: true }); // the menu that had focus has closed
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  section.scrollIntoView({ block: "start", behavior: still ? "auto" : "smooth" });
}

function netmapCentre(id) {
  netmapState.root = id;
  netmapState.selected = id;
  netmapDraw();
}

// Tell the server the map is open only while the section is open and the tab is visible, so a page nobody
// looks at stops counting as a viewer (local polls, the far rings' crawl). Sent only on a change (js/shown-report.js).
const netmapSync = shownReport("netmap", "open", () => Boolean(netmapState.section?.open));

// A new socket starts with the map closed: ask again while the section is open and in view.
function netmapResume() {
  netmapSync(true);
}

// The websocket's netmap message.
function onNetmap(data) {
  netmapState.data = data;
  if (!netmapState.section?.open || netmapState.frame) return;
  netmapState.frame = requestAnimationFrame(() => {
    netmapState.frame = 0;
    netmapDraw();
  });
}

// ---- Layout ----

function netmapKind(node) {
  if (node.app) return "app";
  if (node.far) return "far";
  if (!node.ours) return "outside";
  return networkNode(node.id)?.role === "repeater" ? "ours" : "hub";
}

// The default centre: the hub (or, with no roles, the node) of ours with the most links.
function netmapDefaultRoot(data, degree) {
  const ours = data.nodes.filter((node) => node.ours);
  const hubs = ours.filter((node) => netmapKind(node) === "hub");
  const pool = hubs.length ? hubs : ours;
  let best = pool[0]?.id || data.nodes[0]?.id || "";
  for (const node of pool) if ((degree.get(node.id) || 0) > (degree.get(best) || 0)) best = node.id;
  return best;
}

function netmapLayout(data, width, height) {
  const byId = new Map(data.nodes.map((node) => [node.id, node]));
  const near = new Map(data.nodes.map((node) => [node.id, []]));
  const satellites = new Map();
  const degree = new Map();
  for (const link of data.links) {
    const a = byId.get(link.a);
    const b = byId.get(link.b);
    if (!a || !b) continue;
    degree.set(link.a, (degree.get(link.a) || 0) + 1);
    degree.set(link.b, (degree.get(link.b) || 0) + 1);
    if (a.app || b.app) {
      const [user, owner] = a.app ? [a, b] : [b, a];
      if (!satellites.has(user.id)) satellites.set(user.id, owner.id);
      continue;
    }
    near.get(link.a).push(link.b);
    near.get(link.b).push(link.a);
  }
  const order = new Map(data.nodes.map((node, index) => [node.id, index]));
  for (const list of near.values()) list.sort((x, y) => order.get(x) - order.get(y));
  const root = byId.has(netmapState.root) && !byId.get(netmapState.root).app ? netmapState.root : netmapDefaultRoot(data, degree);
  // Breadth first from the centre, then from each node it doesn't reach: one tree per group of linked nodes.
  const parent = new Map();
  const depth = new Map();
  const children = new Map(data.nodes.map((node) => [node.id, []]));
  const walk = (start) => {
    parent.set(start, null);
    depth.set(start, 0);
    const queue = [start];
    while (queue.length) {
      const id = queue.shift();
      for (const next of near.get(id) || []) {
        if (parent.has(next)) continue;
        parent.set(next, id);
        depth.set(next, depth.get(id) + 1);
        children.get(id).push(next);
        queue.push(next);
      }
    }
  };
  const trees = [];
  for (const id of [root, ...data.nodes.map((node) => node.id)]) {
    if (!id || byId.get(id)?.app || parent.has(id)) continue;
    walk(id);
    trees.push(id);
  }
  const weight = new Map();
  const weigh = (id) => {
    const total = children.get(id).reduce((sum, child) => sum + weigh(child), 0);
    weight.set(id, Math.max(1, total));
    return weight.get(id);
  };
  // Each node's children fan out around it, away from its own parent: all the way round a tree's first node,
  // elsewhere a slice that widens with the nodes below them. Laid out in units, then fitted to the stage.
  const fan = (unit, id, x, y, from, to) => {
    const kids = children.get(id);
    const total = kids.reduce((sum, kid) => sum + weight.get(kid), 0);
    let start = from;
    for (const kid of kids) {
      const share = ((to - from) * weight.get(kid)) / total;
      const angle = start + share / 2;
      const reach = 1 / (1 + 0.15 * (depth.get(kid) - 1));
      const at = { x: x + Math.cos(angle) * reach, y: y + Math.sin(angle) * reach, angle, ring: depth.get(kid) };
      unit.set(kid, at);
      const span = Math.min(1.7 * Math.PI, 0.8 * weight.get(kid));
      fan(unit, kid, at.x, at.y, angle - span / 2, angle + span / 2);
      start += share;
    }
  };
  // The centre's tree in the middle; the others, which it doesn't reach, beside it in a row below it on a tall
  // stage, or a column to its right on a wide one.
  const unit = new Map();
  const tall = height > width;
  let main = null;
  let cursor = 0; // where the next group goes along the current row (tall) or column (wide)
  let lane = 0; // where the current row or column starts across
  let reach = 0; // how far the current row or column reaches across
  let limit = 0; // a row or column wraps past the centre's group, or 2.5 units if that's smaller
  for (const top of trees) {
    weigh(top);
    const tree = new Map([[top, { x: 0, y: 0, angle: 0, ring: 0 }]]);
    fan(tree, top, 0, 0, -Math.PI / 2, (3 * Math.PI) / 2);
    const box = netmapBox(tree.values(), 0.45);
    let dx = 0;
    let dy = 0;
    if (!main) {
      main = box;
      cursor = tall ? main.left : main.top;
      lane = reach = tall ? main.bottom : main.right;
      limit = tall ? Math.max(main.right, main.left + 2.5) : Math.max(main.bottom, main.top + 2.5);
    } else {
      const start = tall ? main.left : main.top;
      const size = tall ? box.right - box.left : box.bottom - box.top;
      if (cursor > start && cursor + size > limit) {
        cursor = start;
        lane = reach;
      }
      dx = tall ? cursor - box.left : lane - box.left;
      dy = tall ? lane - box.top : cursor - box.top;
      reach = Math.max(reach, lane + (tall ? box.bottom - box.top : box.right - box.left));
      cursor += size;
    }
    for (const [id, at] of tree) unit.set(id, { ...at, x: at.x + dx, y: at.y + dy });
  }
  const xs = [...unit.values()].map((at) => at.x);
  const ys = [...unit.values()].map((at) => at.y);
  const [left, right, top, bottom] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  // One scale both ways where it fits, stretched a little to use a tall phone or a wide desk; never sprawling.
  const sx = (width - 2 * NETMAP_MARGIN.x) / Math.max(right - left, 0.01);
  const sy = (height - 2 * NETMAP_MARGIN.y) / Math.max(bottom - top, 0.01);
  const scale = Math.min(sx, sy);
  const fx = Math.min(sx, scale * 1.4, NETMAP_MAX_SCALE);
  const fy = Math.min(sy, scale * 1.4, NETMAP_MAX_SCALE);
  const place = new Map();
  for (const [id, at] of unit) {
    place.set(id, { ...at, x: width / 2 + (at.x - (left + right) / 2) * fx, y: height / 2 + (at.y - (top + bottom) / 2) * fy });
  }
  // A label goes outward from the centre on a node at the end of a branch, else in the widest gap between its links.
  const around = (id) => (near.get(id) || []).filter((other) => place.has(other))
    .map((other) => Math.atan2(place.get(other).y - place.get(id).y, place.get(other).x - place.get(id).x));
  for (const [id, at] of place) {
    at.labelAt = at.ring && !children.get(id).length ? at.angle : netmapGap(around(id), at.ring ? at.angle : Math.PI / 2);
  }
  // App users orbit the node they're on, in the widest gap left between its links and its label.
  const orbiting = new Map();
  for (const [user, owner] of satellites) {
    if (!place.has(owner)) continue;
    const list = orbiting.get(owner) || [];
    list.push(user);
    orbiting.set(owner, list);
  }
  for (const [owner, users] of orbiting) {
    const at = place.get(owner);
    const out = netmapGap([...around(owner), at.labelAt - 0.5, at.labelAt, at.labelAt + 0.5], at.labelAt + Math.PI);
    const reach = netmapRadius(byId.get(owner)) + 13;
    users.forEach((user, index) => {
      const angle = out + (index - (users.length - 1) / 2) * 0.55;
      place.set(user, { x: at.x + Math.cos(angle) * reach, y: at.y + Math.sin(angle) * reach, angle, labelAt: angle, ring: at.ring });
    });
  }
  return { root, place, byId };
}

// The middle of the widest gap between some directions (radians), or ``fallback`` with none.
function netmapGap(angles, fallback) {
  if (!angles.length) return fallback;
  const turn = 2 * Math.PI;
  const sorted = angles.map((angle) => ((angle % turn) + turn) % turn).sort((a, b) => a - b);
  let best = { size: -1, at: fallback };
  sorted.forEach((angle, index) => {
    const next = index + 1 < sorted.length ? sorted[index + 1] : sorted[0] + turn;
    if (next - angle > best.size) best = { size: next - angle, at: (angle + next) / 2 };
  });
  return best.at;
}

// The units a tree takes, with room round it for labels.
function netmapBox(points, pad) {
  const list = [...points];
  const xs = list.map((at) => at.x);
  const ys = list.map((at) => at.y);
  return {
    left: Math.min(...xs) - pad, right: Math.max(...xs) + pad, top: Math.min(...ys) - pad, bottom: Math.max(...ys) + pad,
  };
}

function netmapRadius(node) {
  return NETMAP_RADIUS[netmapKind(node)];
}

// ---- Drawing ----

function netmapDraw() {
  const section = netmapState.section;
  if (!section?.open) return;
  const data = netmapState.data;
  const stage = section.querySelector(".netmap-stage");
  const svg = stage.querySelector("svg");
  const width = stage.clientWidth;
  const height = stage.clientHeight;
  stage.querySelector(".netmap-empty").hidden = Boolean(data?.nodes?.length);
  if (!data || !width || !height) return;
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.setAttribute("width", width);
  svg.setAttribute("height", height);
  const { root, place, byId } = netmapLayout(data, width, height);
  if (!byId.has(netmapState.selected)) netmapState.selected = root;
  const talkers = new Map((data.talkers || []).map((item) => [item.node, item.kind]));
  const carrying = new Set((data.audio || []).flat());
  svg.setAttribute("aria-label", `Network map: ${data.nodes.length} nodes, ${data.links.length} links`);
  const links = netmapDrawLinks(svg, data, place, byId);
  netmapDrawAudio(svg, data, place, byId);
  const extras = netmapDrawMore(svg, data, place, byId);
  netmapDrawNodes(svg, data, place, root, talkers, carrying, extras, links);
  netmapHead(section, data, root, talkers);
  netmapInfo(section, data, root, talkers);
}

// Where a line between two bubbles starts and ends: at their edges, so an arrowhead lands on the rim.
function netmapEnds(place, byId, from, to) {
  const a = place.get(from);
  const b = place.get(to);
  if (!a || !b) return null;
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const length = Math.hypot(dx, dy) || 1;
  const ra = netmapRadius(byId.get(from)) + 1;
  const rb = netmapRadius(byId.get(to)) + 2;
  if (length <= ra + rb) return null;
  return { x1: a.x + (dx * ra) / length, y1: a.y + (dy * ra) / length, x2: b.x - (dx * rb) / length, y2: b.y - (dy * rb) / length };
}

function netmapLine(group, store, key, attrs) {
  let line = store.get(key);
  if (!line) {
    line = netmapSvg("line");
    store.set(key, line);
    group.append(line);
  }
  for (const [name, value] of Object.entries(attrs)) {
    if (value === null) line.removeAttribute(name);
    else line.setAttribute(name, typeof value === "number" ? value.toFixed(1) : value);
  }
  return line;
}

function netmapPrune(store, keep) {
  for (const [key, element] of store) {
    if (!keep.has(key)) {
      element.remove();
      store.delete(key);
    }
  }
}

// Returns the lines drawn ([x1, y1, x2, y2]), for the labels' leaders to keep off (arakasi1/sm-elite#119).
function netmapDrawLinks(svg, data, place, byId) {
  const group = svg.querySelector(".netmap-links");
  const keep = new Set();
  const lines = [];
  for (const link of data.links) {
    // A monitor link is drawn toward the end that listens, for its arrowhead.
    const listener = link.mode === "monitor" ? link.listener : "";
    const [from, to] = listener === link.a ? [link.b, link.a] : [link.a, link.b];
    const ends = netmapEnds(place, byId, from, to);
    if (!ends) continue;
    const key = `${link.a}|${link.b}`;
    keep.add(key);
    lines.push([ends.x1, ends.y1, ends.x2, ends.y2]);
    netmapLine(group, netmapState.links, key, {
      ...ends,
      class: `netmap-link mode-${link.mode}${link.far ? " far" : ""}`,
      "marker-end": listener ? "url(#netmap-arrow)" : null,
    });
  }
  netmapPrune(netmapState.links, keep);
  return lines;
}

function netmapDrawAudio(svg, data, place, byId) {
  const group = svg.querySelector(".netmap-audio");
  const keep = new Set();
  const listens = new Set(data.links.filter((link) => link.mode === "monitor" && link.listener)
    .map((link) => (link.listener === link.a ? `${link.b}>${link.a}` : `${link.a}>${link.b}`)));
  for (const [from, to] of data.audio || []) {
    const ends = netmapEnds(place, byId, from, to);
    if (!ends) continue;
    const key = `${from}>${to}`;
    keep.add(key);
    netmapLine(group, netmapState.audio, key, {
      ...ends, class: "netmap-flow", "marker-end": listens.has(key) ? "url(#netmap-arrow-hot)" : null,
    });
  }
  netmapPrune(netmapState.audio, keep);
}

// The "+N" beside a node whose stats list links beyond the map, outward from the node before it. Returns the
// rectangles they take, for the labels to keep clear of.
function netmapDrawMore(svg, data, place, byId) {
  const group = svg.querySelector(".netmap-more");
  const keep = new Set();
  const taken = [];
  for (const node of data.nodes) {
    const at = place.get(node.id);
    if (!node.more || !at) continue;
    keep.add(node.id);
    let button = netmapState.more.get(node.id);
    if (!button) {
      button = netmapSvg("g", { class: "netmap-more-btn", tabindex: "0", role: "button" });
      button.append(netmapSvg("circle", { class: "hit", r: NETMAP_HIT }), netmapSvg("rect", { class: "pill" }),
        netmapSvg("text", { class: "count", "text-anchor": "middle", y: 3.5 }), netmapSvg("title"));
      button.addEventListener("click", () => netmapMore(node.id));
      button.addEventListener("keydown", (event) => {
        if (event.key !== "Enter" && event.key !== " ") return;
        event.preventDefault();
        netmapMore(node.id);
      });
      netmapState.more.set(node.id, button);
      group.append(button);
    }
    const [hit, pill, count, title] = button.children;
    const text = `+${node.more}`;
    const wide = 8 + 6 * text.length;
    const angle = at.ring ? at.angle : -Math.PI / 2;
    const reach = netmapRadius(byId.get(node.id)) + 4 + wide / 2;
    const x = at.x + Math.cos(angle) * reach;
    const y = at.y + Math.sin(angle) * reach;
    button.setAttribute("transform", `translate(${x.toFixed(1)} ${y.toFixed(1)})`);
    hit.setAttribute("r", NETMAP_HIT);
    for (const [name, value] of Object.entries({ x: -wide / 2, y: -8, width: wide, height: 16, rx: 8 })) {
      pill.setAttribute(name, value);
    }
    count.textContent = text;
    const label = data.capped
      ? `${netmapLinks(node.more)} beyond ${node.id}; the map is full`
      : `Show ${netmapLinks(node.more)} beyond ${node.id}`;
    button.setAttribute("aria-label", label);
    title.textContent = label;
    taken.push(netmapRect(x - wide / 2, y - 8, x + wide / 2, y + 8));
  }
  netmapPrune(netmapState.more, keep);
  return taken;
}

// A "+N": ask the server to draw that branch (it is fetched in turn, within the shared budget), and show the node.
// On a full map the info under it links to AllStarLink's chart instead.
function netmapMore(id) {
  if (!netmapState.data?.capped && state.socket?.readyState === WebSocket.OPEN) {
    state.socket.send(JSON.stringify({ action: "netmap-more", node: id }));
  }
  netmapSelect(id);
}

function netmapLinks(count) {
  return `${count} more ${count === 1 ? "link" : "links"}`;
}

// AllStarLink's own bubble chart of a node's whole tree, for a map past its node cap.
function netmapChartLink(id, text) {
  const link = netmapEl("a", "stats-link", text);
  link.href = `${STATS_BASE}${id}/networkMap`;
  link.target = "_blank";
  link.rel = "noopener";
  return link;
}

function netmapNodeEl(group, id) {
  let node = netmapState.nodes.get(id);
  if (node) return node;
  node = netmapSvg("g", { tabindex: "0", role: "button" });
  node.dataset.id = id;
  node.append(
    netmapSvg("circle", { class: "halo" }),
    netmapSvg("circle", { class: "ring" }),
    netmapSvg("circle", { class: "bubble" }),
    netmapSvg("circle", { class: "hit" }),
    netmapSvg("text", { class: "name" }),
    netmapSvg("text", { class: "sub" }),
    netmapSvg("title"),
  );
  node.addEventListener("click", () => netmapSelect(id));
  node.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    netmapSelect(id);
  });
  netmapState.nodes.set(id, node);
  group.append(node);
  return node;
}

function netmapSelect(id) {
  netmapState.selected = id;
  netmapDraw();
}

// A bubble's two lines: ours by label then number, an outside node by number then callsign, an app user by callsign.
function netmapNames(node) {
  if (node.app) return [node.id, ""];
  if (node.ours) {
    const label = nodeLabel(node.id);
    return label ? [label, node.id] : [node.id, netmapShort(node.desc || "")];
  }
  const [, extra] = outsideName(node.id, node.desc);
  return [node.id, extra || ""];
}

function netmapShort(text) {
  return text.length > 18 ? `${text.slice(0, 17)}…` : text;
}

function netmapDrawNodes(svg, data, place, root, talkers, carrying, extras = [], links = []) {
  const group = svg.querySelector(".netmap-nodes");
  const keep = new Set();
  const labels = [];
  for (const node of data.nodes) {
    const at = place.get(node.id);
    if (!at) continue;
    keep.add(node.id);
    const kind = netmapKind(node);
    const radius = NETMAP_RADIUS[kind];
    const element = netmapNodeEl(group, node.id);
    const talking = talkers.has(node.id);
    const classes = ["netmap-node", `kind-${kind}`];
    if (node.ours && !node.online) classes.push("offline");
    if (node.far) classes.push("far");
    // Keyed by its stats (a minute or more old), as far as we know only that: the live layer's talker wins.
    if (node.keyed && !talking) classes.push("delayed-keyed");
    if (talking) classes.push("talker");
    else if (carrying.has(node.id)) classes.push("carrying");
    if (node.id === root) classes.push("root");
    if (node.id === netmapState.selected) classes.push("selected");
    element.setAttribute("class", classes.join(" "));
    element.setAttribute("transform", `translate(${at.x.toFixed(1)} ${at.y.toFixed(1)})`);
    const [halo, ring, bubble, hit, name, sub, title] = element.children;
    halo.setAttribute("r", radius + 5);
    ring.setAttribute("r", radius + 4);
    bubble.setAttribute("r", radius);
    hit.setAttribute("r", Math.max(radius, NETMAP_HIT));
    const [first, second] = netmapNames(node);
    name.textContent = first;
    sub.textContent = node.ours && !node.online ? "offline" : second;
    // A label clears its own node's glow (the halo's radius, scaled, and half its 2 px stroke), and other labels
    // clear the node's selection ring (its radius and half its stroke), which the centre always shows.
    const glow = (radius + 5) * NETMAP_GLOW + 1;
    labels.push({ id: node.id, at, radius, rim: radius + 5, gap: Math.ceil(glow) + NETMAP_CLEAR, name, sub });
    const doing = talking ? (talkers.get(node.id) === "rf" ? "talking on its own receiver" : "talking")
      : node.ours && !node.online ? "offline" : carrying.has(node.id) ? "carrying the audio"
        : node.keyed ? `keyed as of ${whenLabel(node.asof)}` : "";
    const label = [first, second, netmapRole(node), doing].filter(Boolean).join(", ");
    element.setAttribute("aria-label", label);
    title.textContent = label;
  }
  netmapPrune(netmapState.nodes, keep);
  const leaders = netmapPlaceLabels(labels, Number(svg.getAttribute("width")), Number(svg.getAttribute("height")), extras, links);
  const lines = svg.querySelector(".netmap-leaders");
  for (const [id, [x1, y1, x2, y2]] of leaders) {
    netmapLine(lines, netmapState.leaders, id, { x1, y1, x2, y2, class: "netmap-leader", "data-id": id });
  }
  netmapPrune(netmapState.leaders, new Set(leaders.keys()));
}

// Each label goes beside, above or below its bubble, toward labelAt first: the first spot that clears every bubble
// and its selection ring, the other labels and leaders, the "+N" pills and the stage's edges. Fork fix
// (arakasi1/sm-elite#119): on a crowded stage all four could be taken, and the label went on the first anyway. It
// now tries the corners too, then spots further out all the way round, nearest first, and where none is clear takes
// the one that covers least. Labels are placed in turn (ours first); any that still cover something are placed
// again against the others' final places. A label placed away from its bubble gets a leader line to it, which
// mustn't cross another label or a link line (links) either. Returns the leaders, by node.
function netmapPlaceLabels(labels, width, height, extras = [], links = []) {
  const circles = labels.map(({ at, rim }) => ({ x: at.x, y: at.y, r: rim, box: netmapRect(at.x - rim, at.y - rim, at.x + rim, at.y + rim) }));
  const spots = labels.map((label) => netmapKeep(netmapLabelSpots(label))); // most labels need only the first few
  const choose = (index, picked) => {
    const { at, radius, gap } = labels[index];
    const taken = [...extras, ...picked.map(({ rect }) => rect)];
    const around = { taken, circles, links, leaders: picked.map(({ leader }) => leader).filter(Boolean) };
    let best = null;
    for (const spot of spots[index]) {
      const [x1, y1, x2, y2] = spot.box;
      const rect = netmapRect(at.x + x1, at.y + y1, at.x + x2, at.y + y2);
      const inside = rect.x1 >= 0 && rect.y1 >= 0 && rect.x2 <= width && rect.y2 <= height;
      if (!inside && best?.inside) continue;
      const leader = netmapLeader(at, radius, rect, gap);
      // A spot that can't beat the best one so far needn't be scored in full.
      const covers = netmapScore(rect, leader, index, around, best && inside === best.inside ? best.covers : Infinity);
      const item = { spot, rect, leader, covers, inside };
      if (!covers && inside) return item;
      if (!best || (inside && !best.inside) || (inside === best.inside && covers < best.covers)) best = item;
    }
    return best;
  };
  const picks = [];
  labels.forEach((_, index) => picks.push(choose(index, picks)));
  picks.forEach((pick, index) => {
    if (pick.covers) picks[index] = choose(index, picks.filter((_, other) => other !== index));
  });
  const leaders = new Map();
  labels.forEach(({ id, name, sub }, index) => {
    const { spot, leader } = picks[index];
    for (const [line, dy] of [[name, 0], [sub, 13]]) {
      line.setAttribute("x", spot.x);
      line.setAttribute("y", spot.y + dy);
      line.setAttribute("text-anchor", spot.anchor);
    }
    if (leader) leaders.set(id, leader);
  });
  return leaders;
}

// How much of label index's box (rect), with NETMAP_CLEAR round it, lands on what's around it: 0 is clear. The other
// labels and the "+N" pills (taken) and the bubbles it comes within NETMAP_CLEAR of count by the area covered; a leader
// crossing it, and its own leader (or null) crossing a label or a link line, NETMAP_CROSSING each, and another bubble
// twice that (a leader into a bubble reads as a link to it; one on a link could be read as one too). It stops
// counting, and returns what it has, once that reaches enough (the best spot's score so far, which this one then
// can't beat): on a crowded stage most spots are out of the running after the first sum.
function netmapScore(rect, leader, index, { taken, circles, links, leaders }, enough = Infinity) {
  const near = netmapRect(rect.x1 - NETMAP_CLEAR, rect.y1 - NETMAP_CLEAR, rect.x2 + NETMAP_CLEAR, rect.y2 + NETMAP_CLEAR);
  const boxes = taken.reduce((sum, other) => sum + netmapCovers(near, other), 0);
  if (boxes >= enough) return boxes;
  let covers = boxes + circles.reduce((sum, { x, y, r, box }, other) => {
    const area = other === index ? 0 : netmapCovers(near, box); // a bubble it doesn't overlap can't be near it
    return area && netmapDistance(rect, x, y) < r + NETMAP_CLEAR ? sum + area : sum;
  }, 0);
  if (covers >= enough) return covers;
  covers += NETMAP_CROSSING * leaders.filter((line) => netmapCrosses(line, near)).length;
  if (leader && covers < enough) {
    covers += NETMAP_CROSSING * taken.filter((other) => netmapCrosses(leader, other)).length
      + 2 * NETMAP_CROSSING * circles.filter(({ x, y, r, box }, other) => other !== index && netmapCrosses(leader, box)
        && netmapToLine(leader, x, y) < r).length;
    if (covers < enough) covers += NETMAP_CROSSING * links.filter((line) => netmapMeets(leader, line, NETMAP_CLEAR)).length;
  }
  return covers;
}

// A leader from a bubble's rim to a label more than NETMAP_LEADER past the near ring (gap), else null.
function netmapLeader(at, radius, rect, gap) {
  const x = Math.max(rect.x1, Math.min(at.x, rect.x2));
  const y = Math.max(rect.y1, Math.min(at.y, rect.y2));
  const length = Math.hypot(x - at.x, y - at.y);
  if (length <= gap + NETMAP_LEADER) return null;
  const [dx, dy] = [(x - at.x) / length, (y - at.y) / length];
  return [at.x + dx * (radius + 2), at.y + dy * (radius + 2), x - dx * 2, y - dy * 2];
}

// Whether a line ([x1, y1, x2, y2]) crosses a rectangle (Liang-Barsky clipping).
function netmapCrosses([x1, y1, x2, y2], rect) {
  // Most lines are nowhere near: skip the clipping for them.
  if (Math.max(x1, x2) < rect.x1 || Math.min(x1, x2) > rect.x2 || Math.max(y1, y2) < rect.y1 || Math.min(y1, y2) > rect.y2) return false;
  let [from, to] = [0, 1];
  for (const [p, q] of [[x1 - x2, x1 - rect.x1], [x2 - x1, rect.x2 - x1], [y1 - y2, y1 - rect.y1], [y2 - y1, rect.y2 - y1]]) {
    if (!p) {
      if (q < 0) return false;
      continue;
    }
    const t = q / p;
    if (p < 0) from = Math.max(from, t);
    else to = Math.min(to, t);
    if (from > to) return false;
  }
  return true;
}

// Whether two lines ([x1, y1, x2, y2]) cross or come within margin of each other.
function netmapMeets(a, b, margin) {
  const [ax1, ay1, ax2, ay2] = a;
  const [bx1, by1, bx2, by2] = b;
  // Most lines are nowhere near: skip the rest for them.
  if (Math.max(ax1, ax2) + margin < Math.min(bx1, bx2) || Math.max(bx1, bx2) + margin < Math.min(ax1, ax2)
    || Math.max(ay1, ay2) + margin < Math.min(by1, by2) || Math.max(by1, by2) + margin < Math.min(ay1, ay2)) return false;
  const side = ([x1, y1, x2, y2], x, y) => Math.sign((x2 - x1) * (y - y1) - (y2 - y1) * (x - x1));
  if (side(a, bx1, by1) * side(a, bx2, by2) < 0 && side(b, ax1, ay1) * side(b, ax2, ay2) < 0) return true;
  return Math.min(netmapToLine(a, bx1, by1), netmapToLine(a, bx2, by2), netmapToLine(b, ax1, ay1), netmapToLine(b, ax2, ay2)) < margin;
}

// How far a point is from a line ([x1, y1, x2, y2]).
function netmapToLine([x1, y1, x2, y2], x, y) {
  const [dx, dy] = [x2 - x1, y2 - y1];
  const along = Math.max(0, Math.min(1, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy || 1)));
  return Math.hypot(x1 + along * dx - x, y1 + along * dy - y);
}

// The ink of a label's lines, from the font each is drawn in: its box relative to the anchor point (the first
// line's baseline) for a text-anchor of start, middle or end.
function netmapInk(name, sub) {
  netmapState.measure ||= document.createElement("canvas").getContext("2d");
  const context = netmapState.measure;
  const lines = [[name, 0], [sub, 13]].filter(([line]) => line.textContent).map(([line, dy]) => {
    const style = getComputedStyle(line);
    context.font = `${style.fontStyle} ${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
    return { dy, metrics: context.measureText(line.textContent) };
  });
  const box = (shift) => lines.reduce(([x1, y1, x2, y2], { dy, metrics }) => {
    const start = -shift * metrics.width;
    return [
      Math.min(x1, start - metrics.actualBoundingBoxLeft), Math.min(y1, dy - metrics.actualBoundingBoxAscent),
      Math.max(x2, start + metrics.actualBoundingBoxRight), Math.max(y2, dy + metrics.actualBoundingBoxDescent),
    ];
  }, [Infinity, Infinity, -Infinity, -Infinity]);
  return { start: box(0), middle: box(0.5), end: box(1) };
}

// Where a label may go round its bubble, in the order to try them, each with its text's anchor and the box its ink
// takes (relative to the bubble's centre). Every spot is at least gap from the centre, past the node's own glow.
// A generator: the spots further out are worked out only for a label that gets that far.
function* netmapLabelSpots({ at, gap, name, sub }) {
  const ink = netmapInk(name, sub);
  const two = Boolean(sub.textContent);
  const corner = Math.ceil(gap * 0.75); // a corner's label starts this far across and down, about gap out
  const spot = (x, y, anchor) => {
    const [x1, y1, x2, y2] = ink[anchor];
    return { x, y, anchor, box: [x + x1, y + y1, x + x2, y + y2] };
  };
  const named = {
    below: spot(0, gap + 11, "middle"),
    above: spot(0, -gap - (two ? 15 : 4), "middle"),
    right: spot(gap, two ? -2 : 4, "start"),
    left: spot(-gap, two ? -2 : 4, "end"),
    belowRight: spot(corner, corner + 11, "start"),
    belowLeft: spot(-corner, corner + 11, "end"),
    aboveRight: spot(corner, -corner - (two ? 15 : 4), "start"),
    aboveLeft: spot(-corner, -corner - (two ? 15 : 4), "end"),
  };
  const away = (angle) => Math.abs(Math.atan2(Math.sin(angle - at.labelAt), Math.cos(angle - at.labelAt)));
  const side = Math.cos(at.labelAt);
  const down = Math.sin(at.labelAt) >= 0;
  const vertical = down ? ["below", "above"] : ["above", "below"];
  const sides = side >= 0 ? ["right", "left"] : ["left", "right"];
  const order = Math.abs(side) > 0.55 ? [sides[0], ...vertical, sides[1]] : [vertical[0], ...sides, vertical[1]];
  // The corners after the sides, nearest labelAt first.
  const corners = { belowRight: Math.PI / 4, belowLeft: (3 * Math.PI) / 4, aboveLeft: (-3 * Math.PI) / 4, aboveRight: -Math.PI / 4 };
  order.push(...Object.keys(corners).sort((a, b) => away(corners[a]) - away(corners[b])));
  yield* order.map((key) => named[key]);
  // Then 24 ways round, nearest labelAt first, in rings further and further out: centred text whose box is gap from
  // the centre along the way (pushed out until its nearest corner is), then each ring further out.
  const [mx1, my1, mx2, my2] = ink.middle;
  const [wide, high] = [mx2 - mx1, my2 - my1];
  const ways = Array.from({ length: 24 }, (_, k) => (k * Math.PI) / 12).sort((a, b) => away(a) - away(b));
  const centreAt = (angle, reach) => [Math.cos(angle) * (reach + wide / 2), Math.sin(angle) * (reach + high / 2)];
  const boxAt = ([cx, cy]) => netmapRect(cx - wide / 2, cy - high / 2, cx + wide / 2, cy + high / 2);
  const reaches = ways.map((angle) => {
    let reach = gap;
    for (let near = netmapDistance(boxAt(centreAt(angle, reach)), 0, 0); near < gap; near = netmapDistance(boxAt(centreAt(angle, reach)), 0, 0)) {
      reach += gap - near + 1;
    }
    return reach;
  });
  for (const further of NETMAP_RINGS) {
    for (const [index, angle] of ways.entries()) {
      const [cx, cy] = centreAt(angle, reaches[index] + further);
      yield spot(cx - (mx1 + mx2) / 2, cy - (my1 + my2) / 2, "middle");
    }
  }
}

// A generator's values, each worked out when first asked for and kept, so they can be gone through again.
function netmapKeep(values) {
  const kept = [];
  return {
    *[Symbol.iterator]() {
      for (let index = 0; ; index += 1) {
        if (index === kept.length) {
          const next = values.next();
          if (next.done) return;
          kept.push(next.value);
        }
        yield kept[index];
      }
    },
  };
}

function netmapRect(x1, y1, x2, y2) {
  return { x1, y1, x2, y2 };
}

// The area two rectangles share (0 when they don't touch).
function netmapCovers(a, b) {
  return Math.max(0, Math.min(a.x2, b.x2) - Math.max(a.x1, b.x1)) * Math.max(0, Math.min(a.y2, b.y2) - Math.max(a.y1, b.y1));
}

// How far a rectangle is from a point (0 when the point is inside it).
function netmapDistance(rect, x, y) {
  return Math.hypot(Math.max(rect.x1 - x, 0, x - rect.x2), Math.max(rect.y1 - y, 0, y - rect.y2));
}

function netmapRole(node) {
  if (node.app) return "app user";
  if (node.far) return "beyond our links";
  if (!node.ours) return "outside node";
  const role = networkNode(node.id)?.role;
  return role === "hub" ? "hub" : role === "repeater" ? "repeater" : "our node";
}

// The talker line and what the map is centred on.
function netmapHead(section, data, root, talkers) {
  const air = section.querySelector(".netmap-air");
  const names = [...talkers].map(([id, kind]) => {
    const node = data.nodes.find((item) => item.id === id) || { id };
    const name = node.ours ? nodeLabel(id) || id : node.app ? id : outsideName(id, node.desc).join(" ");
    return kind === "rf" ? `${name} RF in` : name;
  });
  const text = names.length ? `On the air: ${names.join(", ")}` : "Quiet";
  if (air.textContent !== text) air.textContent = text;
  air.classList.toggle("live", names.length > 0);
  const centred = Boolean(netmapState.root) && netmapState.root === root;
  section.querySelector(".netmap-centre").textContent = centred
    ? `Centred on ${nodeName(root)}` : `${data.nodes.length} nodes, ${data.links.length} links`;
  section.querySelector(".netmap-whole").hidden = !centred;
  netmapFarLine(section, data, root);
}

// With far rings: when AllStarLink's stats were read (the oldest answer drawn), and a link out past the node cap.
function netmapFarLine(section, data, root) {
  const line = section.querySelector(".netmap-far");
  const read = data.nodes.filter((node) => node.asof).map((node) => node.asof);
  if (state.boot?.network_map !== "asl" || !data.nodes.some((node) => !node.ours && !node.app)) {
    line.replaceChildren();
    return;
  }
  const parts = [read.length
    ? `Beyond our links: AllStarLink stats as of ${whenLabel(Math.min(...read))}`
    : "Beyond our links: reading AllStarLink stats…"];
  const chart = /^\d+$/.test(root) ? root : data.nodes.find((node) => node.ours)?.id;
  if (data.capped && chart) parts.push(" · Map full at ", String(data.nodes.length), " nodes: ", netmapChartLink(chart, "AllStarLink's chart"));
  line.replaceChildren(...parts);
}

// What's known about the selected bubble, with its stats links and a button to centre it.
function netmapInfo(section, data, root, talkers) {
  const box = section.querySelector(".netmap-info");
  const id = netmapState.selected;
  const node = data.nodes.find((item) => item.id === id);
  if (!node) {
    box.replaceChildren();
    return;
  }
  const head = netmapEl("p", "netmap-info-name");
  if (node.ours && nodeLabel(id)) head.append(...labelled(id, id));
  else {
    const [first, second] = netmapNames(node);
    head.append(netmapEl("strong", "", first));
    // Ours with no label shows its description in full on the next line instead.
    if (second && !node.ours) head.append(" ", netmapEl("span", "sub", second));
  }
  head.append(" ", tag(netmapRole(node), "netmap-role"));
  const links = data.links.filter((link) => link.a === id || link.b === id);
  // An outside node's class is on its link to ours, as the hub table shows it.
  const badge = !node.ours ? classTag(links.find((link) => link.class)?.class) : null;
  if (badge) head.append(" ", badge);
  const facts = [];
  if (talkers.has(id)) facts.push(talkers.get(id) === "rf" ? "Talking on its own receiver" : "Talking");
  else if (node.ours && !node.online) facts.push("Offline");
  const frequency = node.ours ? networkNode(id)?.frequency : "";
  if (frequency) facts.push(frequency);
  const tone = netmapTone(node);
  if (tone) facts.push(toneText(tone)); // js/network.js: "PL 100.0" or "DCS 023"
  // Far rings: what AllStarLink's stats said, and when; never live.
  if (node.keyed && !talkers.has(id)) facts.push(`Keyed as of ${whenLabel(node.asof)} (AllStarLink, delayed)`);
  else if (node.asof) facts.push(`AllStarLink stats as of ${whenLabel(node.asof)}`);
  else if (node.far) facts.push("Waiting for AllStarLink stats");
  const detail = netmapEl("p", "netmap-info-detail muted");
  const desc = node.ours && nodeLabel(id) ? node.desc : node.app ? "" : node.desc;
  detail.textContent = [...facts, desc].filter(Boolean).join(" · ");
  const linkedTo = netmapEl("p", "netmap-info-links muted");
  const others = links.map((link) => (link.a === id ? link.b : link.a));
  linkedTo.textContent = others.length
    ? `Linked to ${others.map((other) => nodeLabel(other) || other).join(", ")}`
    : "No links";
  linkedTo.append(...statsLinks(id));
  box.replaceChildren(head, detail, linkedTo);
  const actions = netmapEl("p", "netmap-info-actions");
  if (id !== root && !node.app) {
    const centre = netmapEl("button", "ghost netmap-centre-btn", "Centre here");
    centre.type = "button";
    centre.addEventListener("click", () => netmapCentre(id));
    actions.append(centre);
  }
  if (node.more && data.capped) {
    actions.append(netmapEl("span", "muted", `${netmapLinks(node.more)}; the map is full:`), netmapChartLink(id, "AllStarLink's chart"));
  } else if (node.more) {
    const more = netmapEl("button", "ghost netmap-centre-btn", `Show ${netmapLinks(node.more)}`);
    more.type = "button";
    more.addEventListener("click", () => netmapMore(id));
    actions.append(more);
  }
  if (actions.childNodes.length) box.append(actions);
}

// A node's tone: its own tone setting (arakasi1/sm-elite#95), or a tone on the map's node (#98), when there is one.
function netmapTone(node) {
  return (node.ours && networkNode(node.id)?.tone) || node.tone || "";
}
