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
// a tile's or hub card's "Map" opens the section and centres that node. The
// centre's links go all the way round it; every other node's fan out beyond
// it, away from the node before, each branch's slice as wide as the nodes
// below it need, so a branch stays together. Groups the centre doesn't reach
// sit beside its own, below it on a phone. Elements are kept per node and per
// link and moved in place, so a running animation isn't restarted.
//
// Loaded before app.js; uses its globals (state, $, networkNode, nodeLabel,
// nodeName, labelled, whenLabel, allNodeIds) and network.js's (outsideName,
// statsLinks, classTag, tag, STATS_BASE, networkRole), and verbs.js's menuItem,
// only when called. app.js calls wireNetmap, onNetmap and netmapResume, and
// inserts node cards before netmapBelowCards(); network.js calls netmapMenu
// once per tile and hub card. js/shown-report.js tells the server whether the
// map is open.

const NETMAP_SVG = "http://www.w3.org/2000/svg";
// Bubble radii in CSS pixels: the drawing is laid out at the stage's own size, so text never scales down.
const NETMAP_RADIUS = { hub: 20, ours: 15, outside: 9, far: 7, app: 5 };
const NETMAP_HIT = 14; // a 28 px target round the small bubbles (WCAG 2.5.8)
const NETMAP_MARGIN = { x: 64, y: 46 };
const NETMAP_MAX_SCALE = 170; // pixels per link at the most, so a small network doesn't sprawl
const NETMAP_OPEN_KEY = "smelite-netmap-open";
const netmapState = {
  data: null, root: "", selected: "", section: null, frame: 0, nodes: new Map(), links: new Map(),
  audio: new Map(), more: new Map(),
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

// A "Map" item in a tile's ⋯ or a hub card's More, which listeners get too: built here when the verbs gave none.
function netmapMenu(host, id, kind) {
  if (!state.boot?.network_map) return;
  const name = nodeLabel(id) || id;
  let menu = host.querySelector(kind === "tile" ? ".tile-menu" : ".hub-menu");
  if (!menu) {
    menu = document.createElement("details");
    menu.className = `menu ${kind === "tile" ? "tile-menu" : "hub-menu"}`;
    const summary = document.createElement("summary");
    summary.textContent = kind === "tile" ? "⋯" : "More";
    summary.title = `Map of ${name}`;
    if (kind === "tile") summary.setAttribute("aria-label", `Actions for ${name}`);
    const panel = document.createElement("div");
    panel.className = "menu-panel";
    panel.setAttribute("role", "menu");
    menu.append(summary, panel);
    menu.addEventListener("click", (event) => event.stopPropagation());
    menu.addEventListener("toggle", () => {
      if (!menu.open) return;
      for (const other of document.querySelectorAll("details.menu[open]")) {
        if (other !== menu) other.open = false;
      }
      // The panel hangs left from its button; near the left edge (a phone's first column) slide it back on screen.
      panel.style.right = "";
      const left = panel.getBoundingClientRect().left;
      if (left < 8) panel.style.right = `${left - 8}px`;
    });
    (kind === "tile" ? host.querySelector("header") : host.querySelector(".hub-actions")).append(menu);
  }
  menu.querySelector(".menu-panel").append(menuItem("Map", `Network map centred on ${name}`, menu, () => openNetmap(id)));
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

// A tile's or hub card's Map: open the section (kept open, like a click on its heading), centre the node, go there.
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
  netmapDrawLinks(svg, data, place, byId);
  netmapDrawAudio(svg, data, place, byId);
  const extras = netmapDrawMore(svg, data, place, byId);
  netmapDrawNodes(svg, data, place, root, talkers, carrying, extras);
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

function netmapDrawLinks(svg, data, place, byId) {
  const group = svg.querySelector(".netmap-links");
  const keep = new Set();
  for (const link of data.links) {
    // A monitor link is drawn toward the end that listens, for its arrowhead.
    const listener = link.mode === "monitor" ? link.listener : "";
    const [from, to] = listener === link.a ? [link.b, link.a] : [link.a, link.b];
    const ends = netmapEnds(place, byId, from, to);
    if (!ends) continue;
    const key = `${link.a}|${link.b}`;
    keep.add(key);
    netmapLine(group, netmapState.links, key, {
      ...ends,
      class: `netmap-link mode-${link.mode}${link.far ? " far" : ""}`,
      "marker-end": listener ? "url(#netmap-arrow)" : null,
    });
  }
  netmapPrune(netmapState.links, keep);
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

function netmapDrawNodes(svg, data, place, root, talkers, carrying, extras = []) {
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
    labels.push({ at, radius, gap: radius + (kind === "app" ? 3 : 7), name, sub });
    const doing = talking ? (talkers.get(node.id) === "rf" ? "talking on its own receiver" : "talking")
      : node.ours && !node.online ? "offline" : carrying.has(node.id) ? "carrying the audio"
        : node.keyed ? `keyed as of ${whenLabel(node.asof)}` : "";
    const label = [first, second, netmapRole(node), doing].filter(Boolean).join(", ");
    element.setAttribute("aria-label", label);
    title.textContent = label;
  }
  netmapPrune(netmapState.nodes, keep);
  netmapPlaceLabels(labels, Number(svg.getAttribute("width")), Number(svg.getAttribute("height")), extras);
}

// Each label goes beside, above or below its bubble: toward labelAt first, then wherever it clears the bubbles,
// the labels placed before it (ours come first) and the stage's edges.
function netmapPlaceLabels(labels, width, height, extras = []) {
  const taken = labels.map(({ at, radius }) => netmapRect(at.x - radius, at.y - radius, at.x + radius, at.y + radius));
  taken.push(...extras); // the "+N" bubbles
  for (const { at, gap, name, sub } of labels) {
    const two = Boolean(sub.textContent);
    const wide = Math.max(name.getComputedTextLength(), two ? sub.getComputedTextLength() : 0);
    const tall = two ? 26 : 13;
    const spots = {
      below: { x: 0, y: gap + 11, anchor: "middle", box: [-wide / 2, gap, wide / 2, gap + tall + 2] },
      above: { x: 0, y: -gap - (two ? 15 : 4), anchor: "middle", box: [-wide / 2, -gap - tall - 2, wide / 2, -gap] },
      right: { x: gap, y: two ? -2 : 4, anchor: "start", box: [gap, -12, gap + wide, two ? 15 : 6] },
      left: { x: -gap, y: two ? -2 : 4, anchor: "end", box: [-gap - wide, -12, -gap, two ? 15 : 6] },
    };
    const side = Math.cos(at.labelAt);
    const down = Math.sin(at.labelAt) >= 0;
    const vertical = down ? ["below", "above"] : ["above", "below"];
    const sides = side >= 0 ? ["right", "left"] : ["left", "right"];
    const order = Math.abs(side) > 0.55 ? [sides[0], ...vertical, sides[1]] : [vertical[0], ...sides, vertical[1]];
    const boxes = order.map((key) => {
      const [x1, y1, x2, y2] = spots[key].box;
      return { key, rect: netmapRect(at.x + x1, at.y + y1, at.x + x2, at.y + y2) };
    });
    const inside = boxes.filter(({ rect }) => rect.x1 >= 0 && rect.y1 >= 0 && rect.x2 <= width && rect.y2 <= height);
    const pick = inside.find(({ rect }) => !taken.some((other) => netmapOverlap(rect, other))) || inside[0] || boxes[0];
    taken.push(pick.rect);
    const spot = spots[pick.key];
    for (const [line, dy] of [[name, 0], [sub, 13]]) {
      line.setAttribute("x", spot.x);
      line.setAttribute("y", spot.y + dy);
      line.setAttribute("text-anchor", spot.anchor);
    }
  }
}

function netmapRect(x1, y1, x2, y2) {
  return { x1, y1, x2, y2 };
}

function netmapOverlap(a, b) {
  return a.x1 < b.x2 && b.x1 < a.x2 && a.y1 < b.y2 && b.y1 < a.y2;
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
