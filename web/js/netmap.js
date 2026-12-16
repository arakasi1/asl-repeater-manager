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
// js/netmap-layout.js decides where everything goes (arakasi1/sm-elite#169);
// this file draws it there. A tile's or hub card's "Network map" item opens the
// section and centres that node. Elements are kept per node and per link and
// moved in place, so a running animation isn't restarted.
//
// Loaded after netmap-layout.js and before app.js; uses app.js's globals
// (state, $, networkNode, nodeLabel, nodeName, labelled, whenLabel,
// allNodeIds) and network.js's (outsideName, statsLinks, classTag, tag,
// STATS_BASE, networkRole), and verbs.js's menuItem and actionsMenu, only when
// called. app.js calls wireNetmap, onNetmap and netmapResume, and inserts
// node cards before netmapBelowCards(); network.js calls netmapMenu once per
// tile and hub card. js/shown-report.js tells the server whether the map is open.

const NETMAP_SVG = "http://www.w3.org/2000/svg";
const NETMAP_HIT = 14; // a 28 px target round the small bubbles (WCAG 2.5.8)
// How far a talker's glow draws past its bubble: the halo's radius is this much more than the bubble's, and with reduced
// motion the glow is a steady ring this many times that radius (css/netmap.css). The layout keeps labels past it (#119).
const NETMAP_HALO = 5;
const NETMAP_GLOW = 1.15;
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
    netmapSvg("g", { class: "netmap-more" }), netmapSvg("g", { class: "netmap-nodes" }), netmapProbe());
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

function netmapKind(node) {
  if (node.app) return "app";
  if (node.far) return "far";
  if (!node.ours) return "outside";
  return networkNode(node.id)?.role === "repeater" ? "ours" : "hub";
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
  const layout = netmapLayout(data, { width, height }, netmapState.root, netmapInk);
  const { root } = layout;
  if (!data.nodes.some((node) => node.id === netmapState.selected)) netmapState.selected = root;
  const talkers = new Map((data.talkers || []).map((item) => [item.node, item.kind]));
  const carrying = new Set((data.audio || []).flat());
  svg.setAttribute("aria-label", `Network map: ${data.nodes.length} nodes, ${data.links.length} links`);
  netmapDrawLinks(svg, layout);
  netmapDrawAudio(svg, data, layout);
  netmapDrawMore(svg, data, layout);
  netmapDrawNodes(svg, data, layout, talkers, carrying);
  netmapHead(section, data, root, talkers);
  netmapInfo(section, data, root, talkers);
}

function netmapLine(group, store, key, [x1, y1, x2, y2], attrs) {
  let line = store.get(key);
  if (!line) {
    line = netmapSvg("line");
    store.set(key, line);
    group.append(line);
  }
  for (const [name, value] of Object.entries({ x1, y1, x2, y2, ...attrs })) {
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

function netmapDrawLinks(svg, layout) {
  const group = svg.querySelector(".netmap-links");
  const keep = new Set();
  for (const { link, line } of layout.links) {
    const key = `${link.a}|${link.b}`;
    keep.add(key);
    netmapLine(group, netmapState.links, key, line, {
      class: `netmap-link mode-${link.mode}${link.far ? " far" : ""}`,
      "marker-end": link.mode === "monitor" && link.listener ? "url(#netmap-arrow)" : null,
    });
  }
  netmapPrune(netmapState.links, keep);
}

function netmapDrawAudio(svg, data, layout) {
  const group = svg.querySelector(".netmap-audio");
  const keep = new Set();
  const listens = new Set(data.links.filter((link) => link.mode === "monitor" && link.listener)
    .map((link) => (link.listener === link.a ? `${link.b}>${link.a}` : `${link.a}>${link.b}`)));
  for (const { from, to, line } of layout.audio) {
    const key = `${from}>${to}`;
    keep.add(key);
    netmapLine(group, netmapState.audio, key, line, {
      class: "netmap-flow", "marker-end": listens.has(key) ? "url(#netmap-arrow-hot)" : null,
    });
  }
  netmapPrune(netmapState.audio, keep);
}

// The "+N" beside a node whose stats list links beyond the map.
function netmapDrawMore(svg, data, layout) {
  const group = svg.querySelector(".netmap-more");
  const keep = new Set();
  for (const node of data.nodes) {
    const at = layout.more.get(node.id);
    if (!at) continue;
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
    button.setAttribute("transform", `translate(${at.x.toFixed(1)} ${at.y.toFixed(1)})`);
    hit.setAttribute("r", NETMAP_HIT);
    for (const [name, value] of Object.entries({ x: -at.width / 2, y: -at.height / 2, width: at.width, height: at.height, rx: at.height / 2 })) {
      pill.setAttribute(name, value);
    }
    count.textContent = `+${node.more}`;
    const label = data.capped
      ? `${netmapLinks(node.more)} beyond ${node.id}; the map is full`
      : `Show ${netmapLinks(node.more)} beyond ${node.id}`;
    button.setAttribute("aria-label", label);
    title.textContent = label;
  }
  netmapPrune(netmapState.more, keep);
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

function netmapDrawNodes(svg, data, layout, talkers, carrying) {
  const group = svg.querySelector(".netmap-nodes");
  const keep = new Set();
  const lines = svg.querySelector(".netmap-leaders");
  const leaders = new Set();
  for (const node of data.nodes) {
    const at = layout.nodes.get(node.id);
    if (!at) continue;
    keep.add(node.id);
    const element = netmapNodeEl(group, node.id);
    const talking = talkers.has(node.id);
    const classes = [netmapLook(node)];
    if (node.ours && !node.online) classes.push("offline");
    // Keyed by its stats (a minute or more old), as far as we know only that: the live layer's talker wins.
    if (node.keyed && !talking) classes.push("delayed-keyed");
    if (talking) classes.push("talker");
    else if (carrying.has(node.id)) classes.push("carrying");
    if (node.id === layout.root) classes.push("root");
    if (node.id === netmapState.selected) classes.push("selected");
    element.setAttribute("class", classes.join(" "));
    element.setAttribute("transform", `translate(${at.x.toFixed(1)} ${at.y.toFixed(1)})`);
    const [halo, ring, bubble, hit, name, sub, title] = element.children;
    halo.setAttribute("r", at.radius + NETMAP_HALO);
    ring.setAttribute("r", at.radius + 4);
    bubble.setAttribute("r", at.radius);
    hit.setAttribute("r", Math.max(at.radius, NETMAP_HIT));
    const [first, second] = netmapNames(node);
    [name.textContent, sub.textContent] = netmapLabelText(node);
    for (const [text, dy] of [[name, 0], [sub, 13]]) {
      text.setAttribute("x", at.label.x);
      text.setAttribute("y", at.label.y + dy);
      text.setAttribute("text-anchor", at.label.anchor);
    }
    if (at.leader) {
      leaders.add(node.id);
      netmapLine(lines, netmapState.leaders, node.id, at.leader, { class: "netmap-leader", "data-id": node.id });
    }
    const doing = talking ? (talkers.get(node.id) === "rf" ? "talking on its own receiver" : "talking")
      : node.ours && !node.online ? "offline" : carrying.has(node.id) ? "carrying the audio"
        : node.keyed ? `keyed as of ${whenLabel(node.asof)}` : "";
    const label = [first, second, netmapRole(node), doing].filter(Boolean).join(", ");
    element.setAttribute("aria-label", label);
    title.textContent = label;
  }
  netmapPrune(netmapState.nodes, keep);
  netmapPrune(netmapState.leaders, leaders);
}

// The classes that set how a node and its label look whatever it is doing.
function netmapLook(node) {
  return `netmap-node kind-${netmapKind(node)}${node.far ? " far" : ""}`;
}

// The two lines a node's label shows.
function netmapLabelText(node) {
  const [first, second] = netmapNames(node);
  return [first, node.ours && !node.online ? "offline" : second];
}

// An undrawn label, for netmapInk to read the stylesheet's fonts from before the nodes are drawn.
function netmapProbe() {
  const probe = netmapSvg("g", { class: "netmap-probe", visibility: "hidden", "aria-hidden": "true" });
  const node = netmapSvg("g");
  node.append(netmapSvg("text", { class: "name" }), netmapSvg("text", { class: "sub" }));
  probe.append(node);
  return probe;
}

// A node's label for the layout: how many lines it has, and the ink they take in the font each is drawn in, as its box
// relative to the anchor point (the first line's baseline) for a text-anchor of start, middle or end.
function netmapInk(node) {
  netmapState.measure ||= document.createElement("canvas").getContext("2d");
  const context = netmapState.measure;
  const probe = netmapState.section.querySelector(".netmap-probe > g");
  probe.setAttribute("class", netmapLook(node)); // css/netmap.css sets a label's fonts by these
  const lines = netmapLabelText(node).map((text, index) => {
    const style = getComputedStyle(probe.children[index]);
    context.font = `${style.fontStyle} ${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
    return { text, dy: index * 13, metrics: context.measureText(text) };
  }).filter(({ text }) => text);
  const box = (shift) => lines.reduce(([x1, y1, x2, y2], { dy, metrics }) => {
    const start = -shift * metrics.width;
    return [
      Math.min(x1, start - metrics.actualBoundingBoxLeft), Math.min(y1, dy - metrics.actualBoundingBoxAscent),
      Math.max(x2, start + metrics.actualBoundingBoxRight), Math.max(y2, dy + metrics.actualBoundingBoxDescent),
    ];
  }, [Infinity, Infinity, -Infinity, -Infinity]);
  return { lines: lines.length, start: box(0), middle: box(0.5), end: box(1) };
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
