// Fork feature (network map, arakasi1/sm-elite#99). With [site] network_map set,
// a map on each hub card's Map tab (js/hub-tabs.js, arakasi1/sm-elite#183), or on
// a site without hubs a "Network map" section after the node cards, draws our nodes and their direct
// links, live, in bands (arakasi1/sm-elite#160): for each hub a rail, with the
// repeaters in it as cards on its left and the stations linked to it as pills in
// two boxes on its right. Two chips above the map, Linked nodes and App users,
// hide those boxes on every band (arakasi1/sm-elite#164): each box shrinks to a
// count on its rail, or on its repeater's card for a repeater's own links.
// A hub joined to another of our hubs is drawn below it, a bracket between the
// two rails (arakasi1/sm-elite#161).
// The section opens and closes in place, closed at first, and each browser keeps its
// choice (arakasi1/sm-elite#117). Pop out, in its heading or beside a card's tabs, opens the map alone in
// a window of its own, /?view=map (js/netmap-only.js, arakasi1/sm-elite#165).
// The server builds the map (smelite/netmap.py)
// and sends it as "netmap" messages while the page says the map is open, which
// it does only while the section or a card's Map tab is open and the page is visible, so a page in
// the background costs no polls and no far-ring crawl. It carries our nodes,
// the nodes and app users linked to them, each link's mode, the talkers and the
// links the audio crosses. The talker alone glows in the Transmitting color, with
// a timer of how long it has talked (js/netmap-timer.js, arakasi1/sm-elite#163), and
// dashes run along the audio's path from its source outward; a listen-only link
// gets an arrowhead at the end that listens. With prefers-reduced-motion the path
// is highlighted and nothing moves (css/netmap.css).
//
// With network_map = asl the server adds nodes from AllStarLink's stats
// ("far": true, arakasi1/sm-elite#100). js/netmap-far.js draws them, in branches
// that open beside the live map (arakasi1/sm-elite#166); netmapNear keeps them
// apart, so nothing here counts or draws one as live.
//
// js/netmap-layout.js decides where everything goes (arakasi1/sm-elite#169);
// this file draws it there. Everything is SVG, at the page's own scale. Elements
// are kept per card, rail, box and pill and moved in place, so a repeater that
// changes hub slides there and a running animation isn't restarted. A card and a
// box each carry their own line to the rail, so it can't come apart from them,
// and the lower of two joined rails carries their bracket. On a phone the same elements are stacked with no lines, and
// what differs in drawing them is in js/netmap-phone.js (arakasi1/sm-elite#167).
//
// The page can hold several maps (arakasi1/sm-elite#182): one on each hub card, or the section's. They share the last message,
// the filters and, in the message, the open branches. Each map keeps its own drawing, width, form, selected node and
// pending scrolls, in the object netmapCreate returns:
//   const map = netmapCreate({ panel, hub, shown, around });  then put map.stage on the page, inside `panel`
//   netmapDraw(map, true);   once it shows, and netmapSync() whenever what shown() answers may have changed
//   netmapCenter(map, id);   go to a node: select it, scroll to it and mark it
//   netmapRemove(map);       take it off the page for good
// panel: the element the map stands in, with its heading: what a scroll to the map goes to. hub: draw this hub's part of
// the network only, that hub first (js/netmap-layout.js), or "" for all of it. shown(): whether anyone can see the map;
// one that nobody can isn't drawn, and the server is told a map is open while any is. around(map, { data, layout,
// talkers, count }): called after each draw, for what the page shows around the map; optional. Every new message and
// filter click draws all the maps that show. A function that draws an item has its map in `live.map`.
//
// Loaded after netmap-layout.js, netmap-phone.js and netmap-timer.js and before netmap-far.js and app.js; uses app.js's globals
// (state, $, networkNode, nodeLabel, nodeName, nodeTag, endsInNumber, labeled,
// allNodeIds) and network.js's (outsideName, statsLinks, classTag, tag, tintSiteTag,
// toneText, networkRole), hub-tabs.js's, and verbs.js's menuItem and actionsMenu, only when
// called. app.js calls wireNetmap, onNetmap and netmapResume, and inserts
// node cards before netmapBelowCards(); network.js calls netmapMenu once per
// tile and hub card. js/shown-report.js tells the server whether the map is open.

const NETMAP_SVG = "http://www.w3.org/2000/svg";
const NETMAP_OPEN_KEY = "smelite-netmap-open";
const NETMAP_HIDE_KEY = "smelite-netmap-hide";
// What all the maps share. data: the last message. maps: every map on the page. section: the section's element, and
// sectionMap its map, both null where the hub cards hold the maps. hidden: the kinds the chips hide ("nodes", "apps"), read through netmapHidden. clicked: when the
// last click on a "+N" was sent, or will be. made: how many maps there have been, for their markers' ids.
const netmapState = {
  data: null, maps: new Set(), section: null, sectionMap: null, frame: 0, measure: null, hidden: new Set(), clicked: 0, made: 0,
};

function wireNetmap() {
  if (!state.boot?.network_map) return;
  netmapState.hidden = netmapOnlyHidden() || netmapStoredHidden();
  if (hubTabsOn()) return; // each hub card brings its own map
  const section = netmapSection();
  section.open = netmapOnly || localStorage.getItem(NETMAP_OPEN_KEY) === "yes"; // Fork feature (map-only page): always open
  section.addEventListener("toggle", () => {
    if (!netmapOnly) { // Fork feature (map-only page): its opening is no choice of the browser's
      if (section.open) localStorage.setItem(NETMAP_OPEN_KEY, "yes");
      else localStorage.removeItem(NETMAP_OPEN_KEY);
    }
    netmapSync();
    netmapDraw(netmapState.sectionMap, true);
  });
}

// Which kinds of box the page hides: the only place the draw asks. The browser's stored choice is netmapStoredHidden's
// business, so a page can set netmapState.hidden itself without touching it.
function netmapHidden() {
  return netmapState.hidden;
}

function netmapStoredHidden() {
  return netmapKindsIn(localStorage.getItem(NETMAP_HIDE_KEY) || "");
}

// A chip's click: show or hide that kind and keep the choice.
function netmapToggle(kind) {
  const hidden = new Set(netmapHidden());
  if (!hidden.delete(kind)) hidden.add(kind);
  netmapState.hidden = hidden;
  if (!netmapOnly) { // Fork feature (map-only page): its chips change this page only
    if (hidden.size) localStorage.setItem(NETMAP_HIDE_KEY, [...hidden].join(","));
    else localStorage.removeItem(NETMAP_HIDE_KEY);
  }
  netmapChips();
  netmapDrawAll(true);
}

// Pressed means shown. Every chip on the page, since they are one choice for all the maps.
function netmapChips() {
  for (const chip of document.querySelectorAll(".netmap-chip")) {
    chip.setAttribute("aria-pressed", String(!netmapHidden().has(chip.dataset.kind)));
  }
}

// A "Network map" item in a tile's ⋯ or a hub card's More, which listeners get too (js/verbs.js's actionsMenu).
// js/hub-tabs.js's paintMapItem hides it while the node is on no card's map.
function netmapMenu(host, id, kind) {
  if (!state.boot?.network_map) return;
  const name = nodeLabel(id) || id;
  const menu = actionsMenu(host, id, kind, `Network map of ${name}`);
  const item = menuItem("Network map", `Show ${name} on the network map`, menu, () => openNetmap(id));
  item.classList.add("netmap-item");
  item.dataset.node = id;
  menu.querySelector(".menu-panel").append(item);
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

// Built once, last in the nodes column, after the node cards; on the map-only page of a site with hubs, right after the
// hub cards, which are hidden there. app.js's pruning leaves it alone.
function netmapSection() {
  const section = netmapEl("details", "netmap-section panel");
  section.id = "netmap-section";
  const map = netmapCreate({ panel: section, shown: () => section.open, around: netmapAround });
  const summary = netmapEl("summary", "netmap-summary");
  summary.append(netmapEl("h2", "", "Network map"));
  const popOut = netmapPopOutButton(); // Fork feature (map-only page): js/netmap-only.js
  if (popOut) summary.append(popOut);
  const head = netmapEl("header", "netmap-head");
  const air = netmapEl("p", "netmap-air", "Quiet");
  air.setAttribute("aria-live", "polite");
  const scope = netmapEl("p", "netmap-scope muted");
  const whole = netmapEl("button", "ghost netmap-whole", "Hide it");
  whole.type = "button";
  whole.addEventListener("click", () => {
    map.root = "";
    map.selected = "";
    netmapDraw(map);
  });
  scope.append(netmapEl("span", "netmap-shown"), whole, netmapEl("span", "netmap-asof"));
  head.append(air, scope);
  const info = netmapEl("section", "netmap-info");
  info.setAttribute("aria-label", "Selected node");
  section.append(summary, head, netmapFilters(), map.stage, info, netmapKey());
  if (netmapAfterHubs()) $("network").after(section);
  else $("nodes").append(section);
  netmapState.section = section;
  netmapState.sectionMap = map;
  return section;
}

// The chips that hide a kind of box, one set for each map; netmapChips keeps them alike.
function netmapFilters() {
  const filters = netmapEl("div", "netmap-filters");
  filters.setAttribute("role", "group");
  filters.setAttribute("aria-label", "Show on the map");
  for (const kind of NETMAP_KINDS) {
    const chip = netmapEl("button", "netmap-chip", NETMAP_BOX_NAMES[kind]);
    chip.type = "button";
    chip.dataset.kind = kind;
    chip.setAttribute("aria-pressed", String(!netmapHidden().has(kind)));
    chip.addEventListener("click", () => netmapToggle(kind));
    filters.append(chip);
  }
  return filters;
}

function netmapAfterHubs() {
  return allNodeIds().some((id) => networkRole(id) === "hub");
}

// app.js inserts a node card that sorts last before this: the section on a site without hubs, so the cards stay
// above it; nothing (the end of the column) on a site with hubs.
function netmapBelowCards() {
  return netmapState.section && !netmapAfterHubs() ? netmapState.section : null;
}

// ---- The maps ----

// A map, which the file's head describes. root: the node the page was asked to go to, which keeps an idle hub on the map.
// reveal: one still to be scrolled to, when it is drawn. items: the drawn cards, rails, boxes and pills, by kind and key.
// width: the stage's, at the last draw. phone: whether that was the phone's form. holder: a hidden station's id to the id
// of the rail or card that holds its count. opening: the "+N" clicked on this map, until its branch is drawn. mark: what
// its markers' ids start with: an id is the whole page's, and a url() takes the first of two alike.
function netmapCreate({ panel, hub = "", shown, around = null }) {
  netmapState.made += 1;
  const map = {
    panel, hub, shown, around, stage: netmapEl("div", "netmap-stage"), mark: `netmap-${netmapState.made}-arrow`,
    root: "", selected: "", reveal: "", width: 0, phone: false, items: new Map(), bands: new Map(), holder: new Map(), opening: null,
  };
  const svg = netmapSvg("svg", { class: "netmap-svg", role: "group" });
  const defs = netmapSvg("defs");
  for (const [id, className] of [[map.mark, "netmap-arrow"], [`${map.mark}-hot`, "netmap-arrow hot"]]) {
    const marker = netmapSvg("marker", {
      id, class: className, viewBox: "0 0 10 10", refX: "9", refY: "5", markerWidth: "9", markerHeight: "9",
      markerUnits: "userSpaceOnUse", orient: "auto",
    });
    marker.append(netmapSvg("path", { d: "M0 0 L10 5 L0 10 z" }));
    defs.append(marker);
  }
  svg.append(defs, netmapProbe(), netmapSvg("g", { class: "netmap-bands" }));
  map.stage.append(svg, netmapEl("p", "netmap-empty muted"));
  // Only for a new width: the drawing sets the stage's height itself.
  map.observer = new ResizeObserver(() => {
    if (map.stage.clientWidth !== map.width) netmapDraw(map, true);
  });
  map.observer.observe(map.stage);
  netmapState.maps.add(map);
  return map;
}

function netmapRemove(map) {
  netmapState.maps.delete(map);
  map.observer.disconnect();
  map.stage.remove();
  map.items.clear(); // a scroll that follows one of them stops
  netmapSync();
}

function netmapShown() {
  return [...netmapState.maps].filter((map) => map.shown());
}

function netmapDrawAll(still = false) {
  for (const map of netmapShown()) netmapDraw(map, still);
}

// The key below the map, drawn with the map's own marks.
function netmapKey() {
  const key = netmapEl("p", "netmap-key muted");
  const item = (text, ...marks) => {
    const swatch = netmapSvg("svg", { class: "netmap-swatch", viewBox: "0 0 28 14", "aria-hidden": "true" });
    swatch.append(...marks);
    const span = netmapEl("span", "netmap-key-item");
    span.append(swatch, text);
    key.append(span);
    return span;
  };
  item("Talking, and for how long", netmapSvg("rect", { x: 3, y: 1, width: 22, height: 12, rx: 3, class: "key-talker" }));
  item("Audio", netmapSvg("path", { d: "M2 7H26", class: "key-audio" })).classList.add("netmap-key-lines");
  item("Gets the audio", netmapReached(7, 7)).classList.add("netmap-key-phone");
  item("Listens only", netmapListens(5, 7, false));
  if (allNodeIds().some(networkRole)) item("Dialed out", netmapLeads(6, 7)); // only a site with roles has link classes
  item("Connecting", netmapSvg("rect", { x: 3, y: 1, width: 22, height: 12, rx: 3, class: "key-connecting" }));
  item("Node", netmapSvg("rect", { x: 3, y: 1, width: 22, height: 12, rx: 3, class: "key-pill" }));
  item("App user", netmapSvg("rect", { x: 3, y: 1, width: 22, height: 12, rx: 6, class: "key-pill" }));
  if (state.boot?.network_map === "asl") netmapFarKey(item);
  return key;
}

// The listen-only mark, 18 wide from `x`: an arrow toward the pill's own station when it is the one that only listens,
// away from it when the hub only listens to it.
function netmapListens(x, y, away) {
  return netmapSvg("path", {
    class: "listens", d: away ? `M${x + 18} ${y}H${x + 7}M${x} ${y}l8 -4.5v9z` : `M${x} ${y}H${x + 11}M${x + 18} ${y}l-8 -4.5v9z`,
  });
}

// The mark of a node ours dialed out to, 13 wide from `x`: before its name, with an open head, so it doesn't read as the
// listen-only mark that follows one.
function netmapLeads(x, y) {
  return netmapSvg("path", { class: "leads", d: `M${x} ${y}h12M${x + 7.5} ${y - 4.5}l4.5 4.5l-4.5 4.5` });
}

// A tile's or hub card's Network map item: open its hub's Map tab, or the section (kept open, like a click on its
// heading), and go to the node.
function openNetmap(id) {
  if (hubTabsOn()) {
    openHubMap(id);
    return;
  }
  const section = netmapState.section;
  if (!section) return;
  section.open = true; // its toggle event keeps the choice
  netmapSync();
  section.querySelector("summary").focus({ preventScroll: true }); // the menu that had focus has closed
  section.scrollIntoView({ block: "start", behavior: netmapStill() ? "auto" : "smooth" });
  netmapCenter(netmapState.sectionMap, id);
}

// Go to a node: select it, bring it into view and mark it, on this draw or, with no map yet, on the first one.
function netmapCenter(map, id) {
  map.root = id;
  map.selected = id;
  map.reveal = id;
  netmapDraw(map);
}

function netmapStill() {
  return matchMedia("(prefers-reduced-motion: reduce)").matches;
}

// Bring a node's card, rail or (first) pill into view, focus it and flash its ring. A node the panel's top already
// shows on the screen keeps the panel where it is, with its heading.
function netmapReveal({ panel, stage, holder }, id) {
  // A station whose pill is hidden by a chip is reached at the rail or card that holds its count.
  const named = (name) => stage.querySelector(`.netmap-node[data-id="${CSS.escape(name)}"]`);
  const element = named(id) || named(holder.get(id) || "");
  if (!element) return;
  element.focus({ preventScroll: true });
  const box = element.querySelector(".plate").getBoundingClientRect();
  const behavior = netmapStill() ? "auto" : "smooth";
  if (box.bottom - panel.getBoundingClientRect().top > innerHeight) {
    element.scrollIntoView({ block: box.height > innerHeight ? "start" : "center", inline: "nearest", behavior });
  } else {
    panel.scrollIntoView({ block: "start", behavior });
    const left = box.left - stage.getBoundingClientRect().left;
    if (left < 0 || left + box.width > stage.clientWidth) stage.scrollBy({ left: left - 14, behavior });
  }
  if (!netmapStill()) {
    element.querySelector(".ring").animate([{ strokeWidth: "7px" }, { strokeWidth: "2px" }], { duration: 1200, easing: "ease-out" });
  }
}

// Tell the server the map is open only while a map shows and the tab is visible, so a page nobody
// looks at stops counting as a viewer (local polls, the far rings' crawl). Sent only on a change (js/shown-report.js).
const netmapSync = shownReport("netmap", "open", () => netmapShown().length > 0);

// A new socket starts with the map closed: ask again while a map shows and is in view.
function netmapResume() {
  netmapSync(true);
}

// The websocket's netmap message.
function onNetmap(data) {
  netmapState.data = data;
  if (netmapState.frame || !netmapShown().length) return;
  netmapState.frame = requestAnimationFrame(() => {
    netmapState.frame = 0;
    netmapDrawAll();
    paintHubAir(); // the timers on the hub cards' own lines: js/hub-tabs.js
  });
}

// "repeater" is a card; "hub", or "node" for one of ours with no role, is a rail; "outside" and "app" are pills.
function netmapKind(node) {
  if (node.app) return "app";
  if (!node.ours) return "outside";
  return networkRole(node.id) || "node";
}

// What a node's pill, or an unlabeled rail, calls it beside its number: its callsign, "" when its description has none.
function netmapCall(node) {
  return node.app ? node.id : outsideName(node.id, node.desc)[1] || "";
}

// ---- Drawing ----

// `still` places everything without sliding: a new width, or a map that just came to show.
function netmapDraw(map, still = false) {
  if (!map.shown()) return;
  const { stage } = map;
  const svg = stage.querySelector("svg");
  const width = stage.clientWidth;
  const empty = stage.querySelector(".netmap-empty");
  if (!netmapState.data?.nodes?.length || !width) {
    empty.hidden = false;
    empty.textContent = "Waiting for the nodes' first polls…";
    return;
  }
  const data = netmapNear(netmapState.data);
  const layout = netmapLayout(data, { width, hidden: netmapHidden(), hub: map.hub }, map.root, netmapSize(map));
  const phone = Boolean(layout.phone);
  // A message can be drawn before the ResizeObserver tells of a new width: that places everything too, as any change of form does.
  svg.classList.toggle("still", still || width !== map.width || phone !== map.phone);
  // The forms differ in height, which a body's sign leaves out: its words have to be placed again.
  if (phone !== map.phone) map.items.forEach((element) => delete element.dataset.body);
  map.width = width;
  map.phone = phone;
  svg.setAttribute("viewBox", `0 0 ${layout.width} ${layout.height}`);
  svg.setAttribute("width", layout.width);
  svg.setAttribute("height", layout.height);
  empty.hidden = layout.bands.length > 0;
  empty.textContent = "No links right now. A hub shows here while something is linked to it.";
  // A station in a hidden box is still on the map, as a count: filters change neither the selection nor the tally.
  map.holder = new Map();
  for (const [holder, at] of [...layout.rails, ...layout.cards]) {
    for (const { ids } of at.hidden) ids.forEach((id) => map.holder.has(id) || map.holder.set(id, holder));
  }
  const drawn = new Set([
    ...layout.cards.keys(), ...layout.rails.keys(), ...[...layout.pills.values()].map((pill) => pill.id), ...map.holder.keys(),
  ]);
  const root = netmapFarRoot(netmapState.data, map.selected);
  const isFar = data.known.get(map.selected)?.far && drawn.has(root); // its hub can have left this hub's map
  if (isFar) map.holder.set(map.selected, map.holder.get(root) || "");
  if (!isFar && !drawn.has(map.selected)) map.selected = netmapBusiest(data, layout);
  const links = data.links.filter((link) => drawn.has(link.a) && drawn.has(link.b)); // one hub's map hasn't all of them
  const count = `${netmapPlural(drawn.size, "node")}, ${netmapPlural(links.length, "link")}`;
  svg.setAttribute("aria-label", `Network map${map.hub ? ` of ${nodeName(map.hub)}` : ""}: ${count}`);
  const talkers = new Map((data.talkers || []).map((item) => [item.node, item.kind]));
  const audio = data.audio || [];
  const live = {
    map, nodes: new Map(data.nodes.map((node) => [node.id, node])), branches: data.branches, talkers,
    carrying: new Set(audio.flat()), audio: new Set(audio.map(([from, to]) => `${from}>${to}`)),
  };
  netmapDrawBands(svg.querySelector(".netmap-bands"), data, layout, live);
  map.around?.(map, { data, layout, talkers, count });
  netmapFollowBranch(map, layout);
  if (map.reveal) netmapReveal(map, map.reveal);
  map.reveal = "";
  netmapTick();
}

function netmapPlural(count, noun) {
  return `${count} ${noun}${count === 1 ? "" : "s"}`;
}

// The map without the far nodes AllStarLink's stats add with network_map = asl, so nothing live counts or draws them.
// They are in `branches`, by the node each hangs from (js/netmap-far.js); `known` has every node, far ones too.
function netmapNear(data) {
  return {
    ...data, nodes: netmapTimed(data, data.nodes.filter((node) => !node.far)), links: data.links.filter((link) => !link.far),
    branches: netmapBranches(data), known: new Map(data.nodes.map((node) => [node.id, node])),
  };
}

// What the details show until something is picked: the rail with the most links, or the first card.
function netmapBusiest(data, layout) {
  const links = (id) => data.links.filter((link) => link.a === id || link.b === id).length;
  const [first, ...rest] = layout.rails.size ? layout.rails.keys() : layout.cards.keys();
  return rest.reduce((best, id) => (links(id) > links(best) ? id : best), first) || "";
}

// Draw each band's cards, rail, boxes and pills in reading order, which is the Tab order too, and drop what's gone.
function netmapDrawBands(host, data, layout, live) {
  const { map } = live;
  const nodes = new Map(data.nodes.map((node) => [node.id, node]));
  const keep = new Set();
  const groups = new Map();
  for (const band of layout.bands) groups.set(band.id, { band, items: [] });
  const add = (bandId, key, at, draw) => {
    keep.add(key);
    groups.get(bandId).items.push({ key, at, draw });
  };
  const box = (key) => {
    const at = layout.boxes.get(key);
    add(at.band, `box ${key}`, at, (element) => netmapDrawBox(element, at, layout, live));
    for (const pill of at.pills) {
      const spot = layout.pills.get(pill);
      add(at.band, `pill ${pill}`, spot, (element) => netmapDrawPill(element, nodes.get(spot.id), spot, live));
      netmapAddMore(map, add, at.band, pill, spot, nodes.get(spot.id), data, layout.phone);
    }
    netmapAddBranches(map, add, layout, at.pills, data);
  };
  const boxes = (owner) => [...layout.boxes].filter(([, at]) => at.owner === owner).map(([key]) => key);
  // The phone's form reads down: the bar, its cards, then all the boxes as they were placed.
  const columns = [[layout.cards, netmapDrawCard], [layout.rails, netmapDrawRail]];
  for (const [items, draw] of layout.phone ? columns.reverse() : columns) {
    for (const [id, at] of items) {
      add(at.band, `node ${id}`, at, (element) => draw(element, nodes.get(id), at, live));
      if (!layout.phone) boxes(id).forEach(box);
    }
  }
  if (layout.phone) [...layout.boxes.keys()].forEach(box);
  netmapPrune(map.items, keep);
  const bands = [];
  for (const [id, { band, items }] of groups) {
    let group = map.bands.get(id);
    if (!group) {
      group = netmapSvg("g", { class: "netmap-band", role: "group" });
      group.dataset.band = id;
      if (!id) group.append(netmapSvg("text", { class: "netmap-band-title" }));
      map.bands.set(id, group);
    }
    group.setAttribute("aria-label", id ? nodeName(id) : "Not in a hub");
    bands.push(group);
    const title = group.querySelector(".netmap-band-title");
    if (title) {
      title.textContent = "Not in a hub";
      netmapMove(title, band.title);
    }
  }
  netmapOrder(host, bands);
  for (const [id, { items }] of groups) {
    const group = map.bands.get(id);
    const title = group.querySelector(".netmap-band-title");
    const place = ({ key, at, draw }) => {
      netmapMove(netmapItem(map, key), at);
      draw(netmapItem(map, key));
    };
    const fresh = new Set(items.filter(({ key }) => !netmapItem(map, key).isConnected));
    fresh.forEach(place); // before they're on the page, or they would slide in from its corner
    netmapOrder(group, [...(title ? [title] : []), ...items.map(({ key }) => netmapItem(map, key))]);
    items.filter((item) => !fresh.has(item)).forEach(place);
  }
  netmapPrune(map.bands, new Set(groups.keys()));
}

function netmapPrune(store, keep) {
  for (const [key, element] of store) {
    if (!keep.has(key)) {
      element.remove();
      store.delete(key);
    }
  }
}

// The kept element of a card or rail ("node 1990"), a box ("box 1993:nodes") or a pill ("pill 1993|1981"), made the
// first time. css/netmap.css styles the parts; netmapPlate sizes the three rects.
function netmapItem(map, key) {
  const known = map.items.get(key);
  if (known) return known;
  const [kind, name] = key.split(/ (.*)/s);
  const far = netmapFarItem(map, kind, name);
  if (far) {
    map.items.set(key, far);
    return far;
  }
  const element = netmapSvg("g");
  const wire = netmapSvg("g", { class: "wire" });
  wire.append(netmapSvg("path", { class: "link" }), netmapSvg("path", { class: "flow" }), netmapSvg("circle", { class: "joint", r: 3.5 }));
  if (kind === "box") {
    element.setAttribute("class", "netmap-box");
    element.dataset.box = name;
    element.append(wire, netmapSvg("rect", { class: "plate", rx: 8 }), netmapSvg("g", { class: "body" }));
  } else {
    const id = kind === "pill" ? name.slice(name.indexOf("|") + 1) : name;
    element.setAttribute("tabindex", "0");
    element.setAttribute("role", "button");
    element.dataset.id = id;
    element.append(wire, netmapSvg("rect", { class: "halo" }), netmapSvg("rect", { class: "ring" }), netmapSvg("rect", { class: "plate" }),
      netmapSvg("g", { class: "body" }), netmapSvg("title"));
    netmapPress(element, () => netmapSelect(map, id));
  }
  map.items.set(key, element);
  return element;
}

// What a click on an item does, and Enter or Space with the focus on it.
function netmapPress(element, act) {
  element.addEventListener("click", act);
  element.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    act();
  });
}

// Put `elements` in this order under `host`, stepping past the ones about to leave it and moving only those out of
// place: moving an element restarts its animations and drops its focus, which is given back. One that comes from
// elsewhere on the map starts from where it was seen last, so it still slides.
function netmapOrder(host, elements) {
  const wanted = new Set(elements);
  const staying = (element) => {
    while (element && !wanted.has(element)) element = element.nextElementSibling;
    return element;
  };
  let next = staying(host.firstElementChild);
  for (const element of elements) {
    // One that went further down the list is passed here and moved when its turn comes, not everything after it.
    if (next && element !== next && staying(next.nextElementSibling) === element) next = element;
    if (element === next) {
      next = staying(next.nextElementSibling);
      continue;
    }
    // A band has no place of its own: what's in it does, and slides when a join moves the band.
    const parts = element.matches(".netmap-band") ? [...element.children] : [element];
    const seen = element.isConnected ? parts.map((part) => [part, getComputedStyle(part).transform]).filter(([, was]) => was !== "none") : [];
    const focused = element.contains(document.activeElement) ? document.activeElement : null;
    host.insertBefore(element, next);
    focused?.focus({ preventScroll: true });
    if (!seen.length) continue;
    for (const [part, was] of seen) {
      part.style.transition = "none";
      part.style.transform = was;
    }
    element.getBoundingClientRect(); // without this the browser never sees the old place, and nothing slides
    for (const [part] of seen) part.style.transition = "";
  }
}

function netmapMove(element, { x, y }) {
  element.style.transform = `translate(${x}px, ${y}px)`; // a style, not the attribute: css/netmap.css slides it
}

function netmapSelect(map, id) {
  map.selected = id;
  netmapDraw(map);
}

function netmapAttrs(element, attrs) {
  for (const [name, value] of Object.entries(attrs)) {
    if (value === null) element.removeAttribute(name);
    else element.setAttribute(name, value);
  }
}

// A card's, rail's or pill's frame: the plate, the selection ring round it and the talker's glow round that.
function netmapPlate(element, { width, height }, radius) {
  for (const [part, out] of [["plate", 0], ["ring", 3], ["halo", 4]]) {
    const rect = element.querySelector(`:scope > .${part}`);
    if (!rect) continue; // a far node has no glow
    netmapAttrs(rect, { x: -out, y: -out, width: width + 2 * out, height: height + 2 * out, rx: radius + out });
  }
}

// A line from a card or box to what it is linked to. `line` runs from the item to the hub, in the map's coordinates;
// `flow` is which way the audio goes along it: "in" to the hub, "out" from it, or "".
function netmapWire(map, element, at, line, { link = null, flow = "" } = {}) {
  const [path, dashes, joint] = element.querySelector(":scope > .wire").children;
  const points = line.map(([x, y]) => [x - at.x, y - at.y]);
  const draw = (list) => `M${list.map((point) => point.join(" ")).join("L")}`;
  // The joint sits against the rail's edge, not under it, and an arrowhead's tip stops short of the joint.
  const short = ([x, y], [px, py], by) => [x + Math.sign(px - x) * by, y + Math.sign(py - y) * by];
  const hub = short(points.at(-1), points.at(-2), 5);
  points[points.length - 1] = hub;
  const toHub = [...points.slice(0, -1), short(hub, points.at(-2), 4)];
  const toItem = [...points].reverse();
  const listener = link?.mode === "monitor" && link.listener ? (link.listener === element.dataset.id ? "item" : "hub") : "";
  const way = flow === "in" || (!flow && listener === "hub") ? toHub : toItem;
  netmapAttrs(path, {
    class: `link mode-${link?.mode || "transceive"}`, d: draw(way), "marker-end": listener && !flow ? `url(#${map.mark})` : null,
  });
  netmapAttrs(dashes, {
    class: `flow${flow ? ` ${flow}` : ""}`, d: draw(way), "marker-end": listener && flow ? `url(#${map.mark}-hot)` : null,
  });
  netmapAttrs(joint, { cx: hub[0], cy: hub[1] });
}

// Which way the audio goes between a hub (or a card with boxes of its own) and the nodes at the other end of one line.
// A box can hold the talker and people hearing them: the line then runs the talker's way, from the source outward.
function netmapFlow(audio, hub, ids) {
  if (ids.some((id) => audio.has(`${id}>${hub}`))) return "in";
  return ids.some((id) => audio.has(`${hub}>${id}`)) ? "out" : "";
}

// A card's, rail's or pill's classes and spoken name. `facts` follow its names and what it is.
function netmapDescribe(element, node, shape, names, facts, { map, talkers, carrying }) {
  const talking = talkers.has(node.id);
  const offline = node.ours && !node.online;
  element.setAttribute("class", [
    `netmap-node netmap-${shape} kind-${netmapKind(node)}`, offline && "offline", talking && "talker", talkers.get(node.id) === "rf" && "own-rf",
    node.id === map.selected && "selected",
  ].filter(Boolean).join(" "));
  const doing = talking ? (talkers.get(node.id) === "rf" ? "talking on its own receiver" : "talking")
    : offline ? "offline" : carrying.has(node.id) ? "carrying the audio" : "";
  const label = [...names, netmapRole(node), ...facts, doing].filter(Boolean).join(", ");
  netmapSay(element, label);
}

// An item's spoken name, and its tooltip.
function netmapSay(element, label) {
  element.setAttribute("aria-label", label);
  const title = element.querySelector(":scope > title");
  if (title.textContent !== label) title.textContent = label;
}

// What's written on an item, rebuilt only when it changes: `parts` are elements, `sign` what they show.
function netmapBody(element, sign, parts) {
  if (element.dataset.body === sign) return;
  element.dataset.body = sign;
  element.querySelector(":scope > .body").replaceChildren(...parts());
}

function netmapText(role, text, x, y) {
  const element = netmapSvg("text", { class: `netmap-${role}`, x, y });
  element.textContent = text;
  return element;
}

// Where a card's and a rail's words go, and the space kept right of them.
const NETMAP_FACE = { card: 46, rail: 11, pill: 9, end: 10, part: 6 };

// A repeater's two lines: its label, then its number and, where there's room, its frequency. One with no label goes by
// its number, and its callsign follows.
function netmapCardFace(node) {
  const label = nodeLabel(node.id);
  const number = !label ? netmapCall(node) : endsInNumber(label, node.id) ? "" : node.id;
  return { name: label || node.id, number, frequency: networkNode(node.id)?.frequency || "" };
}

function netmapDrawCard(element, node, at, live) {
  if (at.phone) {
    netmapDrawPhoneCard(element, node, at, live);
    return;
  }
  const { name, number, frequency } = netmapCardFace(node);
  const room = at.width - NETMAP_FACE.card - NETMAP_FACE.end;
  const second = [number, frequency].filter(Boolean).join("  ");
  const note = netmapNote(node, at, live);
  // The talker's timer takes the end of the second line: the frequency goes where there isn't room for both, then the
  // number, which the name and the details have.
  const left = room - (node.tx ? netmapTxWidth() + NETMAP_FACE.part : 0);
  const sub = netmapWidth("number", second) <= left ? second : node.tx && netmapWidth("number", number) > left ? "" : number;
  netmapPlate(element, at, 8);
  netmapBody(element, JSON.stringify([name, sub, note, at.width, node.tx]), () => [
    netmapTower(),
    netmapText("name", netmapFit("name", name, room), NETMAP_FACE.card, 20),
    netmapText("number", netmapFit("number", sub, left), NETMAP_FACE.card, 36),
    ...(node.tx ? [netmapTxMark(node.tx, sub ? at.width - NETMAP_FACE.end - netmapTxWidth() : NETMAP_FACE.card, 33)] : []),
    ...(note.parts.length ? [netmapNoteText(note, at.width - 2 * NETMAP_FACE.end)] : []),
  ]);
  netmapDescribeCard(element, node, at, live);
  element.querySelector(":scope > .wire").classList.toggle("none", !at.line);
  if (at.line) netmapWire(live.map, element, at, at.line, { link: at.link, flow: netmapFlow(live.audio, at.band, [node.id]) });
}

function netmapDescribeCard(element, node, at, live) {
  const { name, number, frequency } = netmapCardFace(node);
  const inHub = at.band ? `in ${nodeLabel(at.band) || at.band}` : "not in a hub";
  netmapDescribe(element, node, "card", [name, number, frequency], [inHub, netmapMode(at.link, node.id), netmapNote(node, at, live).said], live);
}

// A link a repeater's band draws no line for, in words. Two hubs at once is a fault (ADR 0006).
function netmapAlso(band, { id, link }) {
  const name = nodeLabel(id) || id;
  if (link.mode === "connecting") return { said: `connecting to ${name}`, warn: false };
  return networkRole(id) === "repeater" ? { said: `linked to ${name}`, warn: false } : { said: `also in ${name}`, warn: Boolean(band) };
}

// A card's third line, in parts: that it is offline, the links its band draws no line for, and the counts of the boxes
// the chips hide.
function netmapNote(node, { band, also, hidden }, live) {
  const parts = [];
  let said = "";
  let warn = false;
  if (also.length) {
    const links = also.map((other) => netmapAlso(band, other));
    warn = links.some((item) => item.warn);
    said = links.map((item) => item.said).join(", ");
    parts.push({ text: warn ? `⚠ ${said}` : said });
  }
  const counts = netmapCounts(hidden, live);
  parts.push(...counts);
  if (!node.online) parts.push({ text: "offline" });
  const hiding = counts.map((count) => `${count.said} hidden`).join(", ");
  return { parts, said: [said, hiding].filter(Boolean).join(", "), warn };
}

// The words for a hidden box's count: "6 apps", or the callsign of whoever in it is keyed, in the Transmitting color.
function netmapCounts(hidden, { talkers, nodes }) {
  return hidden.map(({ kind, ids }) => {
    const said = netmapPlural(ids.length, kind === "apps" ? "app" : "node");
    const talker = ids.find((id) => talkers.has(id));
    return { text: talker ? netmapCall(nodes.get(talker)) || talker : said, said: talker ? `${said}, ${talker} talking` : said, keyed: Boolean(talker) };
  });
}

// A note's words as one line, cut to `room`. The talkers in hidden boxes come first, in their own color, sharing the line
// if they have to: audio never plays to a card that doesn't say who is talking. What follows them is cut, or left out where
// next to nothing of it would show. Bold words are measured as a box's name, the bold font nearest their size.
function netmapNoteText(note, room) {
  const element = netmapText(`note${note.warn ? " warn" : ""}`, "", NETMAP_FACE.end, 53);
  const talkers = note.parts.filter(({ keyed }) => keyed);
  const comma = netmapWidth("title", ", ");
  let left = room;
  talkers.forEach(({ text }, index) => {
    const part = netmapSvg("tspan", { class: "keyed" });
    part.textContent = netmapFit("title", text, (room - comma * (talkers.length - 1)) / talkers.length);
    element.append(...(index ? [", "] : []), part);
    left -= netmapWidth("title", part.textContent) + comma;
  });
  const role = note.warn ? "title" : "note";
  const rest = note.parts.filter(({ keyed }) => !keyed).map(({ text }) => text).join(", ");
  if (!rest || left < netmapWidth(role, "…") * 3) return element;
  element.append(...(talkers.length ? [", "] : []), netmapFit(role, rest, left));
  return element;
}

// A radio tower on a mountain, 30 square, its arcs apart so they can move on their own.
function netmapTower() {
  const tower = netmapSvg("g", { class: "netmap-tower", transform: "translate(8 8)", "aria-hidden": "true" });
  tower.append(
    netmapSvg("path", { class: "hill", d: "M0 29L10.5 17.5L14 20L18 15.5L30 29z" }),
    netmapSvg("path", { class: "mast", d: "M11 18.6L15 6.5L19 16.6M12.6 13.9L17.8 13.7M13.7 10.4L18 13.7M11.9 16.2L17.8 13.7" }),
    netmapSvg("circle", { class: "tip", cx: 15, cy: 5.5, r: 1.7 }),
    netmapSvg("path", { class: "arc", d: "M11.6 2.1A4.8 4.8 0 0 0 11.6 8.9M18.4 2.1A4.8 4.8 0 0 1 18.4 8.9" }),
    netmapSvg("path", { class: "arc far-arc", d: "M8.8 -0.7A8.8 8.8 0 0 0 8.8 11.7M21.2 -0.7A8.8 8.8 0 0 1 21.2 11.7" }),
  );
  return tower;
}

// A rail's two lines: its label, then its tag and number. One with no label goes by its number and callsign.
function netmapRailFace(node) {
  const label = nodeLabel(node.id);
  const number = !label ? netmapCall(node) : endsInNumber(label, node.id) ? "" : node.id;
  return { name: label || node.id, tag: label ? nodeTag(node.id) : "", number: node.online ? number : "offline" };
}

function netmapDrawRail(element, node, at, live) {
  if (at.phone) {
    netmapDrawBar(element, node, at, live);
    return;
  }
  const { name, tag: mark, number } = netmapRailFace(node);
  const room = at.width - NETMAP_FACE.rail - NETMAP_FACE.end;
  netmapPlate(element, at, 8);
  const counts = netmapCounts(at.hidden, live);
  netmapBody(element, JSON.stringify([name, mark, number, at.width, at.idle !== null, counts, node.tx]), () => {
    const [badge, taken] = mark ? netmapTag(mark, NETMAP_FACE.rail, 42, room) : [null, 0];
    const left = room - taken;
    return [
      netmapText("name", netmapFit("name", name, room), NETMAP_FACE.rail, 23),
      ...(badge ? [badge] : []),
      ...(netmapWidth("number", number) <= left ? [netmapText("number", number, NETMAP_FACE.rail + taken, 42)] : []),
      ...(at.idle ? [netmapText("note", "No links", at.idle.x - at.x, at.idle.y - at.y + 4)] : []),
      ...(node.tx ? [netmapTxMark(node.tx, NETMAP_FACE.rail, NETMAP_RAIL.timer)] : []),
      // Under the number, where the hidden boxes' lines met the rail.
      ...counts.map(({ text, keyed }, index) => netmapText(`note${keyed ? " keyed" : ""}`, netmapFit("note", text, room),
        NETMAP_FACE.rail, netmapRailCount(node) + NETMAP_RAIL.step * index)),
    ];
  });
  element.querySelector(":scope > .wire").classList.add("none");
  netmapDrawJoins(element, at, live);
  netmapDescribeRail(element, node, at, counts, live);
}

function netmapDescribeRail(element, node, at, counts, live) {
  const { name, tag: mark, number } = netmapRailFace(node);
  netmapDescribe(element, node, "rail", [name, mark, number === "offline" ? node.id : number],
    [at.idle ? "no links" : "", ...at.joins.map((join) => netmapJoinSaid(node.id, join)), ...counts.map((count) => `${count.said} hidden`)], live);
}

// The brackets from a rail up to the hubs it is joined with, one for each, kept by the other hub.
function netmapDrawJoins(element, at, live) {
  const gone = new Map([...element.querySelectorAll(":scope > .netmap-join")].map((wire) => [wire.dataset.join, wire]));
  for (const join of at.joins) {
    let wire = gone.get(join.to);
    gone.delete(join.to);
    if (!wire) {
      wire = netmapSvg("g", { class: "wire netmap-join" });
      wire.dataset.join = join.to;
      wire.append(netmapSvg("path", { class: "link" }), netmapSvg("path", { class: "flow" }),
        netmapSvg("circle", { class: "joint", r: 3.5 }), netmapSvg("circle", { class: "joint", r: 3.5 }));
      element.querySelector(":scope > .halo").before(wire);
    }
    netmapDrawJoin(wire, element.dataset.id, at, join, live);
  }
  gone.forEach((wire) => wire.remove());
}

// One bracket: a joint against each rail, or an arrowhead at the one that only listens.
function netmapDrawJoin(wire, id, at, { link, to, line }, { map, audio }) {
  const [path, dashes, ...joints] = wire.children;
  const points = line.map(([x, y]) => [x - at.x, y - at.y]);
  const listener = link.mode === "monitor" ? link.listener : "";
  const flow = netmapFlow(audio, to, [id]);
  for (const [end, hub] of [[0, id], [points.length - 1, to]]) {
    const joint = joints[end ? 1 : 0];
    points[end][0] -= hub === listener ? 2 : 5; // clear of the rail's edge, as on a card's line
    netmapAttrs(joint, { cx: points[end][0], cy: points[end][1] });
    joint.classList.toggle("none", hub === listener);
  }
  if (listener ? listener === id : flow !== "in") points.reverse(); // the way the audio goes
  const d = `M${points.map((point) => point.join(" ")).join("L")}`;
  netmapAttrs(path, { class: `link mode-${link.mode}${flow ? " live" : ""}`, d, "marker-end": listener && !flow ? `url(#${map.mark})` : null });
  netmapAttrs(dashes, { class: `flow${flow ? ` ${flow}` : ""}`, d, "marker-end": listener && flow ? `url(#${map.mark}-hot)` : null });
}

function netmapJoinSaid(id, { link, to }, name = nodeLabel(to) || to) {
  return link.mode === "connecting" ? `connecting to ${name}` : [`joined to ${name}`, netmapMode(link, id)].filter(Boolean).join(", ");
}

// A site or partner tag, filled with its color when it has one (network.js's tintSiteTag), and the width it takes.
function netmapTag(text, x, y, room) {
  const badge = netmapSvg("g", { class: "netmap-tag" });
  const shown = netmapFit("tag", text, room - 10);
  badge.append(netmapText("tag-text", text, x + 5, y));
  tintSiteTag(badge); // it goes by the whole text
  badge.firstChild.textContent = shown;
  const width = netmapWidth("tag", shown) + 10;
  badge.prepend(netmapSvg("rect", { x, y: y - 12, width, height: 16, rx: 4 }));
  return [badge, width + NETMAP_FACE.part];
}

// A pill's parts, left to right: the arrow of a node ours dialed out to, a node's number and callsign, or an app user's
// callsign and an "app" mark, then the listen-only arrow. A `compact` one has its callsign alone, or the number of a node
// without one; its box says which are nodes and which app users.
function netmapPillParts(node, link, compact) {
  const call = netmapCall(node);
  const parts = compact || !call ? [["call", call || node.id]] : node.app ? [["call", call], ["app", "app"]] : [["number", node.id], ["call", call]];
  if (link.class === "linked") parts.unshift(["leads", ""]);
  if (link.mode === "monitor" && link.listener) parts.push(["listens", link.listener === node.id ? "to" : "away"]);
  if (node.tx) parts.push(["tx", node.tx]);
  return parts;
}

// A part's width: the arrows' are fixed, and "app" has its frame's padding.
function netmapPartWidth([role, text]) {
  if (role === "leads") return 13;
  if (role === "tx") return netmapTxWidth();
  return role === "listens" ? 18 : netmapWidth(role, text) + (role === "app" ? 10 : 0);
}

function netmapPillWidth(node, link, compact) {
  const parts = netmapPillParts(node, link, compact).map(netmapPartWidth);
  return parts.reduce((sum, width) => sum + width + NETMAP_FACE.part, 2 * NETMAP_FACE.pill - NETMAP_FACE.part) + netmapMoreRoom(node);
}

function netmapDrawPill(element, node, at, live) {
  const { link, compact } = at;
  // On a phone a talker's timer is under its words, so they have the top of the pill.
  const under = at.under && Boolean(node.tx);
  const worded = under ? { ...node, tx: null } : node;
  netmapPlate(element, at, node.app ? at.height / 2 : 5);
  const spare = netmapMoreSpare(node, live.branches);
  netmapBody(element, JSON.stringify([netmapPillParts(node, link, compact), at.width, spare, under]), () => {
    const wide = Math.max(0, netmapPillWidth(worded, link, compact) - at.width - spare);
    const [parts, over] = netmapMoreParts(node, ...netmapTxParts(netmapPillParts(worded, link, compact), wide));
    const middle = under ? 10 : at.height / 2;
    let x = NETMAP_FACE.pill;
    const words = parts.flatMap(([role, text]) => {
      // Only a callsign is ever cut, for a name longer than a pill may be.
      const shown = role === "call" && over ? netmapFit(role, text, netmapWidth(role, text) - over) : text;
      const from = x;
      const width = netmapPartWidth([role, shown]);
      x += width + NETMAP_FACE.part;
      if (role === "leads") return [netmapLeads(from, middle)];
      if (role === "tx") return [netmapTxMark(text, from, middle)];
      if (role === "listens") return [netmapListens(from, middle, text === "away")];
      if (role !== "app") return [netmapText(role, shown, from, middle + 4)];
      return [netmapSvg("rect", { class: "netmap-app-frame", x: from, y: middle - 8, width, height: 16, rx: 4 }), netmapText(role, shown, from + 5, middle + 4)];
    });
    return under ? [...words, netmapTxMark(node.tx, netmapTxUnder(node, at.width), 26)] : words;
  });
  element.querySelector(":scope > .wire").classList.add("none");
  const call = netmapCall(node);
  const owner = nodeLabel(at.owner) || at.owner;
  netmapDescribe(element, node, "pill", node.app ? [node.id] : [node.id, call],
    [`on ${owner}`, link.class === "linked" ? `${owner} dialed it` : "", netmapMode(link, node.id)], live);
  element.classList.toggle("connecting", link.mode === "connecting");
}

// A link's mode in words, for the node `id` at one end of it; nothing for a plain one.
function netmapMode(link, id) {
  if (link?.mode === "connecting") return "connecting";
  if (link?.mode !== "monitor") return "";
  return !link.listener ? "listen-only link" : link.listener === id ? "listens only" : "only listened to";
}

const NETMAP_BOX_NAMES = { nodes: "Linked nodes", apps: "App users", own: "Its own links" };

function netmapDrawBox(element, at, layout, live) {
  if (at.phone) {
    netmapDrawPhoneBox(element, at, layout, live);
    return;
  }
  const count = at.pills.length;
  netmapAttrs(element.querySelector(":scope > .plate"), { x: 0, y: 0, width: at.width, height: at.height });
  netmapBody(element, `${at.kind} ${count}`, () => [
    netmapText("title", NETMAP_BOX_NAMES[at.kind], 10, 17),
    netmapText("count", count, 10 + netmapWidth("title", NETMAP_BOX_NAMES[at.kind]) + NETMAP_FACE.part, 17),
  ]);
  const pills = at.pills.map((pill) => layout.pills.get(pill));
  // Every link in it still connecting: so is the line.
  const link = pills.every((pill) => pill.link.mode === "connecting") ? { mode: "connecting" } : null;
  element.querySelector(":scope > .wire").classList.remove("none"); // the phone's form draws none
  netmapWire(live.map, element, at, at.line, { link, flow: netmapFlow(live.audio, at.owner, pills.map((pill) => pill.id)) });
}

// ---- Measuring ----

const NETMAP_FONTS = ["name", "number", "note", "tag", "call", "app", "title", "count", "tx-text", "far-number", "far-call", "far-title"];

// Undrawn text in each font the map writes in, for netmapSize to read them from the stylesheet.
function netmapProbe() {
  const probe = netmapSvg("g", { class: "netmap-probe", visibility: "hidden", "aria-hidden": "true" });
  probe.append(...NETMAP_FONTS.map((role) => netmapSvg("text", { class: `netmap-${role === "tag" ? "tag-text" : role}` })));
  return probe;
}

// What the layout measures with: the width each card, rail, pill and box name needs, in the fonts as they are now (a
// theme can bring its own).
function netmapSize(map) {
  const probe = map.stage.querySelector(".netmap-probe");
  netmapState.measure ||= { context: document.createElement("canvas").getContext("2d"), fonts: {} };
  NETMAP_FONTS.forEach((role, index) => {
    const { fontStyle, fontWeight, fontSize, fontFamily } = getComputedStyle(probe.children[index]);
    netmapState.measure.fonts[role] = `${fontStyle} ${fontWeight} ${fontSize} ${fontFamily}`;
  });
  return {
    card: (node) => {
      const { name, number, frequency } = netmapCardFace(node);
      const second = [number, frequency].filter(Boolean).join("  ");
      return NETMAP_FACE.card + Math.max(netmapWidth("name", name), netmapWidth("number", second)) + NETMAP_FACE.end;
    },
    rail: (node) => {
      const { name, tag: mark, number } = netmapRailFace(node);
      const second = (mark ? netmapWidth("tag", mark) + 10 + NETMAP_FACE.part : 0) + netmapWidth("number", number);
      return NETMAP_FACE.rail + Math.max(netmapWidth("name", name), second) + NETMAP_FACE.end;
    },
    pill: netmapPillWidth,
    phone: netmapPhoneNeeds,
    timed: netmapTxPillWidth,
    title: (kind, count) => netmapWidth("title", NETMAP_BOX_NAMES[kind]) + NETMAP_FACE.part + netmapWidth("count", String(count)),
    far: netmapFarWidth,
    branch: (node, on, count) => netmapWidth("far-title", netmapBranchTitle(node, on)) + NETMAP_FACE.part + netmapWidth("far-number", netmapBranchCount(node, count)),
  };
}

function netmapWidth(role, text) {
  const { context, fonts } = netmapState.measure;
  context.font = fonts[role];
  return context.measureText(text).width;
}

// As much of a text as fits, cut with an ellipsis; its whole text is in the item's name and the details panel.
function netmapFit(role, text, room) {
  if (netmapWidth(role, text) <= room) return text;
  let cut = text.length - 1;
  while (cut > 1 && netmapWidth(role, `${text.slice(0, cut)}…`) > room) cut -= 1;
  return `${text.slice(0, cut).trimEnd()}…`;
}

// ---- Around the map ----

// What the section shows around its map, brought up to date after each draw.
function netmapAround(map, { data, layout, talkers, count }) {
  map.panel.classList.toggle("netmap-phone", map.phone);
  netmapHead(map, data, talkers, count);
  netmapFarLine(map, data, layout);
  netmapInfo(map, { ...data, nodes: netmapState.data.nodes, links: netmapState.data.links }, talkers);
}

function netmapRole(node) {
  if (node.app) return "app user";
  if (node.far) return "beyond our links";
  if (!node.ours) return "outside node";
  return networkRole(node.id) || "our node";
}

// The talker line, with each one's timer, and what the map shows.
function netmapHead({ panel, root }, data, talkers, count) {
  const air = panel.querySelector(".netmap-air");
  const names = [...talkers].map(([id, kind]) => {
    const node = data.nodes.find((item) => item.id === id) || { id };
    const name = node.ours ? nodeLabel(id) || id : node.app ? id : outsideName(id, node.desc).join(" ");
    return [kind === "rf" ? `${name} RF in` : name, node.tx];
  });
  const sign = JSON.stringify(names);
  if (air.dataset.names !== sign) {
    air.dataset.names = sign;
    air.replaceChildren(names.length ? "On the air: " : "Quiet",
      ...names.flatMap(([name, tx], index) => [`${index ? ", " : ""}${name}`, ...(tx ? [" ", netmapTxLine(tx)] : [])]));
  }
  air.classList.toggle("live", names.length > 0);
  // An idle hub is on the map only because someone asked for it, so it can be put away again.
  const idle = networkRole(root) === "hub" && !data.links.some((link) => link.a === root || link.b === root);
  panel.querySelector(".netmap-shown").textContent = idle ? `${nodeLabel(root) || root} has no links.` : count;
  panel.querySelector(".netmap-whole").hidden = !idle;
}

// What's known about the selected node, with its stats links and a button that goes to it on the map.
function netmapInfo(map, data, talkers) {
  const box = map.panel.querySelector(".netmap-info");
  const id = map.selected;
  const node = data.nodes.find((item) => item.id === id);
  if (!node) {
    box.replaceChildren();
    return;
  }
  const head = netmapEl("p", "netmap-info-name");
  if (node.ours && nodeLabel(id)) head.append(...labeled(id, id));
  else {
    head.append(netmapEl("strong", "", id));
    // Ours with no label shows its description in full on the next line instead.
    if (!node.ours && !node.app && netmapCall(node)) head.append(" ", netmapEl("span", "sub", netmapCall(node)));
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
  facts.push(...netmapFarFacts(node));
  const detail = netmapEl("p", "netmap-info-detail muted");
  const desc = node.ours && nodeLabel(id) ? node.desc : node.app ? "" : node.desc;
  detail.textContent = [...facts, desc].filter(Boolean).join(" · ");
  const linkedTo = netmapEl("p", "netmap-info-links muted");
  const ends = (list) => list.map((link) => (link.a === id ? link.b : link.a));
  // What the stats add to a node linked to us is said apart from its live links.
  const others = ends(links.filter((link) => node.far || !link.far));
  const listed = node.far ? [] : ends(links.filter((link) => link.far));
  linkedTo.textContent = others.length
    ? `Linked to ${others.map((other) => nodeLabel(other) || other).join(", ")}`
    : "No links";
  if (listed.length) linkedTo.append(`. AllStarLink's stats add ${listed.join(", ")}`);
  linkedTo.append(...statsLinks(id));
  box.replaceChildren(head, detail, linkedTo);
  const actions = netmapEl("p", "netmap-info-actions");
  const center = netmapEl("button", "ghost netmap-center-btn", "Center here");
  center.type = "button";
  center.addEventListener("click", () => netmapCenter(map, id));
  actions.append(center, ...netmapFarActions(map, node, data));
  box.append(actions);
}

// A node's tone: its own tone setting (arakasi1/sm-elite#95), or a tone on the map's node (#98), when there is one.
function netmapTone(node) {
  return (node.ours && networkNode(node.id)?.tone) || node.tone || "";
}
