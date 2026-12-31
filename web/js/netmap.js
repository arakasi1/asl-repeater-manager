// Fork feature (network map, #99). With [site] network_map set,
// a map on the Network card's Map tab (js/hub-tabs.js, #183, #271), or on
// a site without hubs a "Network map" section after the node cards, draws our nodes and their direct
// links, live, in bands (#160): for each hub a rail, with the
// repeaters in it as cards on its left and the stations linked to it as pills in
// two boxes on its right. Two chips above the map, Linked nodes and App users,
// hide those boxes on every band (#164): each box shrinks to a
// count on its rail, or on its repeater's card for a repeater's own links.
// A hub joined to another of our hubs is drawn below it, a bracket between the
// two rails (#161) or a line (js/netmap-lines.js).
// The section opens and closes in place, closed at first, and each browser keeps its
// choice (#117). Pop out, in its heading or beside a card's tabs, opens the map alone in
// a window of its own, /?view=map (js/netmap-only.js, #165).
// The server builds the map (asl_rm/netmap.py)
// and sends it as "netmap" messages while the page says the map is open, which
// it does only while a map is on the screen and the page is visible, and for 30 s after the last one scrolls off it
// (js/netmap-watch.js, #184), so a page nobody looks at
// costs no polls and no far-ring crawl. It carries our nodes,
// the nodes and app users linked to them, each link's mode, the talkers and the
// links the audio crosses. The talker is filled with the Transmitting color and glows, with
// a timer of how long it has talked (js/netmap-timer.js, #163),
// thick dashes in that color run along the audio's path from the talker outward, and
// what receives it is outlined in it (js/netmap-traffic.js, #187); a listen-only link
// gets an arrowhead at the end that listens. With prefers-reduced-motion the path
// is a solid line and nothing moves (css/netmap.css). On a map with cards a card and a box of pills have a
// listeners' line from the hub, in a color of its own while it carries the audio, and whoever talks a talker's line to it
// (js/netmap-lines.js, #286); on a phone they run down both sides (js/netmap-spine.js, #290).
//
// With network_map = asl the server adds nodes from AllStarLink's stats
// ("far": true, #100). js/netmap-far.js draws them, in branches
// that open beside or below the live map (#166); netmapNear keeps them
// apart, so nothing here counts or draws one as live.
//
// js/netmap-layout.js decides where everything goes (#169);
// this file draws it there. Everything is SVG, at the page's own scale. Elements
// are kept per card, rail, box and pill and moved in place, so a repeater that
// changes hub slides there and a running animation isn't restarted. A card and a
// box each carry their own line to the rail, so it can't come apart from them,
// and the lower of two joined rails carries their bracket or line. On a phone the same elements and lines run from top to
// bottom, and what differs in drawing them is in js/netmap-phone.js (#186).
//
// A box with too many rows of pills scrolls inside itself, except on the map-only page: js/netmap-crowd.js
// (#190).
//
// The page can hold several maps (#182): the Network card's, or the section's. They share the last message,
// the filters and, in the message, the open branches. Each map keeps its own drawing, width, form, selected node and
// pending scrolls, in the object netmapCreate returns:
//   const map = netmapCreate({ panel, hub, shown, here, around });  then put map.stage on the page, inside `panel`
//   netmapDraw(map, true);   once it shows, and netmapSync() whenever what shown() answers may have changed
//   netmapCenter(map, id);   go to a node: select it, scroll to it and mark it
// panel: the element the map stands in, with its heading: what a scroll to the map goes to. hub: draw this hub's part of
// the network only, that hub first (js/netmap-layout.js), or "" for all of it. shown(): whether the map has its place on
// the page now, on the screen or scrolled off it; one that hasn't isn't drawn. here(): whether it is there to come back
// to while it doesn't show, as behind a card's List tab; optional, and yes when left out. around(map, { data, layout,
// talkers, count }): called after each draw, for what the page shows around the map; optional. cards: our repeaters are
// their full HTML cards (js/netmap-cards.js, #209), with their buttons unless controls is false. hubs():
// the hubs to draw and the joins that hold them together, { hubs, joins, loose }, for a map of some hubs only (the Network
// card's, js/hub-tabs.js, #271, whose `loose` is a set of ids, #272; the map-only page's
// `hub=`, js/hub-panels.js); optional. Every new message and filter click draws all the maps on the screen; one off it
// catches up when it comes back. A function that draws an item has its map in `live.map`.
//
// Hovering a node shows its details beside it, and a click keeps them open: js/netmap-details.js
// (#188).
//
// Loaded after netmap-layout.js, netmap-phone.js, netmap-traffic.js, netmap-crowd.js, netmap-timer.js and netmap-lines.js and before netmap-far.js and app.js; uses app.js's globals
// (state, $, networkNode, nodeLabel, nodeName, nodeTag, endsInNumber,
// allNodeIds) and network.js's (outsideName, tintSiteTag, networkRole),
// netmap-details.js's, hub-tabs.js's, bridge-card.js's bridgeOutOf, and verbs.js's menuItem and actionsMenu, only when
// called. app.js calls wireNetmap, onNetmap and netmapResume, and inserts
// node cards before netmapBelowCards(); network.js calls netmapMenu once per
// tile and hub card. js/netmap-watch.js tells the server whether a map is open.

const NETMAP_SVG = "http://www.w3.org/2000/svg";
const NETMAP_OPEN_KEY = "asl-rm-netmap-open";
const NETMAP_HIDE_KEY = "asl-rm-netmap-hide";
// What all the maps share. data: the last message. maps: every map on the page. section: the section's element, and
// sectionMap its map, both null where the hub cards hold the maps. hidden: the kinds the chips hide ("nodes", "apps"), read through netmapHidden. clicked: when the
// last click on a "+N" was sent, or will be. made: how many maps there have been, for their markers' ids.
const netmapState = {
  data: null, maps: new Set(), section: null, sectionMap: null, frame: 0, measure: null, hidden: new Set(), clicked: 0, made: 0,
};

function wireNetmap() {
  if (!state.boot?.network_map) return;
  netmapCardsWire(); // Fork feature (full repeater cards on the map): js/netmap-cards.js
  netmapState.hidden = netmapOnlyHidden() || netmapStoredHidden();
  if (hubTabsOn()) return; // the Network card brings its own map (js/hub-tabs.js)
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
  const map = netmapCreate({
    panel: section, hub: netmapOnlyHub(), shown: () => section.open, around: netmapSectionAround,
    // Fork feature (joined hubs): js/hub-panels.js. Fork feature (idle hubs on the one map, #272): without
    // `hub=`, the map-only page of a site with hubs draws what the Network card's map does (js/hub-tabs.js).
    hubs: netmapOnlyHub() ? () => hubPanelHubs(netmapOnlyHub()) : netmapOnlyCards() ? hubNetworkPanel : null,
    cards: netmapOnlyCards(), controls: false, // Fork feature (a slimmer panel, #212): js/netmap-only.js
  });
  const summary = netmapEl("summary", "netmap-summary");
  summary.append(netmapEl("h2", "", "Network map"));
  const popOut = netmapPopOutButton(); // Fork feature (map-only page): js/netmap-only.js
  if (popOut) summary.append(popOut);
  const head = netmapEl("header", "netmap-head");
  const air = netmapEl("p", `netmap-air${map.cards ? " visually-hidden" : ""}`, "Quiet"); // beside cards it is only read out (#212)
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
  section.append(summary, head, netmapFilters(), map.stage, netmapKey(map.cards)); // #261: js/netmap-key.js
  map.screen.observe(head); // who is talking is in there, so it counts as the map's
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
// drawn: the data and the layout of the last draw. width: the stage's, at that draw. phone: whether that was the phone's form. holder: a hidden station's id to the id
// of the rail or card that holds its count. opening: the "+N" clicked on this map, until its branch is drawn. mark: what
// its markers' ids start with: an id is the whole page's, and a url() takes the first of two alike.
// inView: its parts that are on the screen, which `screen` keeps (js/netmap-watch.js). crowds: the elements of the boxes that
// scroll, by the box's key. talking: the key-ups those have gone to their talker for (js/netmap-crowd.js).
// cards: whether it has cards, the one answer to that: the layout has it as size.cards. size: what its last layout measured with
// (netmapSizes), which the drawing goes by too.
function netmapCreate({ panel, hub = "", shown, here = () => true, around = null, cards = false, controls = true, hubs = null }) {
  netmapState.made += 1;
  const map = {
    panel, hub, shown, here, around, cards, controls, hubs, stage: netmapEl("div", "netmap-stage"), inView: new Set(), mark: `netmap-${netmapState.made}-arrow`,
    root: "", selected: "", reveal: "", drawn: null, width: 0, phone: false, items: new Map(), bands: new Map(), holder: new Map(), opening: null,
    crowds: new Map(), talking: new Set(), size: null,
  };
  const svg = netmapSvg("svg", { class: "netmap-svg", role: "group" });
  const defs = netmapSvg("defs");
  const arrows = [[map.mark, "netmap-arrow", 9, 9], [`${map.mark}-hot`, "netmap-arrow hot", 13, 10 - (10 * NETMAP_TIP) / 13]];
  for (const [id, className, size, refX] of arrows) {
    const marker = netmapSvg("marker", {
      id, class: className, viewBox: "0 0 10 10", refX, refY: "5", markerWidth: size, markerHeight: size,
      markerUnits: "userSpaceOnUse", orient: "auto",
    });
    marker.append(netmapSvg("path", { d: "M0 0 L10 5 L0 10 z" }));
    defs.append(marker);
  }
  svg.append(defs, netmapProbe(), netmapSvg("g", { class: "netmap-bands" }));
  map.stage.append(svg, netmapEl("p", "netmap-empty muted"));
  if (cards) netmapOverlay(map); // Fork feature (full repeater cards on the map): js/netmap-cards.js
  // Only for a new width: the drawing sets the stage's height itself.
  map.observer = new ResizeObserver(() => {
    if (map.stage.clientWidth !== map.width) netmapDraw(map, true);
  });
  map.observer.observe(map.stage);
  map.screen = netmapObserve(map);
  netmapDetailsWatch(map); // js/netmap-details.js
  netmapState.maps.add(map);
  return map;
}

function netmapShown() {
  return [...netmapState.maps].filter((map) => map.shown());
}

// One off the screen keeps its last drawing, but has to have one: without it the page would grow when it comes up.
function netmapDrawAll(still = false) {
  for (const map of netmapShown()) if (map.inView.size || !map.width) netmapDraw(map, still);
}

// The key below the map, drawn with the map's own marks. Fork feature (map while talking, #261): on a map
// with `cards` each entry says what state it shows, and the key lists only those drawn, behind a "Key" button
// (js/netmap-key.js).
function netmapKey(cards = false) {
  const key = netmapEl("p", "netmap-key muted");
  const item = (text, shows, ...marks) => {
    const swatch = netmapSvg("svg", { class: "netmap-swatch", viewBox: "0 0 28 14", "aria-hidden": "true" });
    swatch.append(...marks);
    const span = netmapEl("span", "netmap-key-item");
    if (cards) span.dataset.shows = shows;
    span.append(swatch, text);
    key.append(span);
    return span;
  };
  item("Talking, and for how long", "talker", netmapSvg("rect", { x: 3, y: 1, width: 22, height: 12, rx: 3, class: "key-talker" }));
  item("The audio's path", "path", ...["key-path", "key-audio"].map((name) => netmapSvg("path", { d: "M1 7H27", class: name })));
  item("Gets the audio", "hears", netmapSvg("rect", { x: 3, y: 1, width: 22, height: 12, rx: 3, class: "key-hears" }));
  item("Listens only", "listens", netmapListens(5, 7, false, cards));
  if (allNodeIds().some(networkRole)) item("Dialed out", "leads", netmapLeads(6, 7, cards)); // only a site with roles has link classes
  item("Connecting", "connecting", netmapSvg("rect", { x: 3, y: 1, width: 22, height: 12, rx: 3, class: "key-connecting" }));
  item("Node", "node", netmapSvg("rect", { x: 3, y: 1, width: 22, height: 12, rx: 3, class: "key-pill" }));
  item("App user", "app", netmapSvg("rect", { x: 3, y: 1, width: 22, height: 12, rx: 6, class: "key-pill" }));
  if (state.boot?.network_map === "asl") netmapFarKey(item);
  return cards ? netmapKeyFits(key, item) : key;
}

// The listen-only mark, 18 wide from `x`: an arrow toward the pill's own station when it is the one that only listens,
// away from it when the hub only listens to it.
function netmapListens(x, y, away, cards) {
  if (cards) return netmapPhones(x, y, away); // #256: headphones
  return netmapSvg("path", {
    class: "listens", d: away ? `M${x + 18} ${y}H${x + 7}M${x} ${y}l8 -4.5v9z` : `M${x} ${y}H${x + 11}M${x + 18} ${y}l-8 -4.5v9z`,
  });
}

// The mark of a node ours dialed out to, 13 wide from `x`: before its name, with an open head, so it doesn't read as the
// listen-only mark that follows one.
function netmapLeads(x, y, cards) {
  if (cards) return netmapUpRight(x, y); // #256: a small ↗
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
function netmapReveal(map, id) {
  const { panel, stage, holder } = map;
  // A station whose pill is hidden by a chip is reached at the rail or card that holds its count.
  const named = (name) => stage.querySelector(`.netmap-node[data-id="${CSS.escape(name)}"]`);
  const element = named(id) || named(holder.get(id) || "");
  if (!element) return;
  element.focus({ preventScroll: true });
  netmapCrowdShow(element); // js/netmap-crowd.js
  const box = netmapFrame(element).getBoundingClientRect(); // js/netmap-cards.js: a card is its own frame
  const behavior = netmapStill() ? "auto" : "smooth";
  if (box.bottom - panel.getBoundingClientRect().top > innerHeight) {
    element.scrollIntoView({ block: box.height > innerHeight ? "start" : "center", inline: "nearest", behavior });
  } else {
    panel.scrollIntoView({ block: "start", behavior });
  }
  if (!netmapStill()) {
    netmapRing(map, element)?.animate([{ strokeWidth: "7px" }, { strokeWidth: "2px" }], { duration: 1200, easing: "ease-out" });
  }
}

// The websocket's netmap message.
function onNetmap(data) {
  netmapState.data = data;
  netmapWatch.fresh = netmapOpen() && !document.hidden;
  if (netmapState.frame || !netmapWatch.fresh) return;
  netmapState.frame = requestAnimationFrame(() => {
    netmapState.frame = 0;
    netmapDrawAll();
  });
}

// "repeater" (and "bridge") is a card; "hub", or "node" for one of ours with no role, is a rail; "outside" and "app" are pills.
function netmapKind(node) {
  if (node.app) return "app";
  if (!node.ours) return "outside";
  return node.role || "node";
}

// What the page knows of a node of the message, or of one a link names, and the layout can't look up. role: ours, by nodes.ini.
// call: what its pill, or a rail without a label, says beside its number: its callsign, "" when its description has none. name,
// number, tag and frequency: what a card or rail says, by its label, else by its number with its callsign after it. outOf: the
// hub the dashboard keeps this bridge out of, or "" (js/bridge-card.js).
function netmapAbout({ id, desc, app }) {
  const label = nodeLabel(id);
  const call = app ? id : outsideName(id, desc)[1] || "";
  return {
    role: networkRole(id), call, name: label || id, number: !label ? call : endsInNumber(label, id) ? "" : id, tag: label ? nodeTag(id) : "",
    frequency: networkNode(id)?.frequency || "", outOf: bridgeOutOf(id),
  };
}

// ---- Drawing ----

// Where everything on the map goes, for a stage this wide.
function netmapPlan(map, data, width) {
  const panel = map.hubs?.() || null; // Fork feature (joined hubs share one map, #213): js/hub-panels.js
  map.size = netmapSize(map);
  return netmapLayout(data, { width, hidden: netmapHidden(), hub: map.hub, panel, scrolled: netmapScrolled(map) }, map.root, map.size);
}

// `still` places everything without sliding: a new width, or a map that just came to show.
function netmapDraw(map, still = false) {
  if (!map.shown()) {
    netmapDetailsDrawn(map);
    return;
  }
  const { stage } = map;
  const svg = stage.querySelector(":scope > svg"); // Fork feature (full repeater cards on the map): not a card's tower
  const width = stage.clientWidth;
  const empty = stage.querySelector(".netmap-empty");
  if (!netmapState.data?.nodes?.length || !width) {
    empty.hidden = false;
    empty.textContent = "Waiting for the nodes' first polls…";
    return;
  }
  const data = hubPanelData(map, netmapNear(netmapState.data, netmapAbout)); // js/hub-panels.js
  const layout = netmapPlan(map, data, width);
  const phone = Boolean(layout.phone);
  // A message can be drawn before the ResizeObserver tells of a new width: that places everything too, as any change of form does.
  const placed = still || width !== map.width || phone !== map.phone;
  stage.classList.toggle("still", placed);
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
  if (!map.reveal && !drawn.has(map.selected) && !data.known.get(map.selected)?.far) map.selected = "";
  const links = data.links.filter((link) => drawn.has(link.a) && drawn.has(link.b)); // one hub's map hasn't all of them
  const count = `${netmapPlural(drawn.size, "node")}, ${netmapPlural(links.length, "link")}`;
  svg.setAttribute("aria-label", `Network map${map.hub ? ` of ${nodeName(map.hub)}` : ""}: ${count}`);
  // One hub's map names only who is on it. Fork feature (one Network map, #271): so does a map of some
  // hubs, which leaves out those with nothing linked and the repeaters in no hub.
  const talkers = new Map((data.talkers || []).filter((item) => (!map.hub && !map.hubs) || drawn.has(item.node)).map((item) => [item.node, item.kind]));
  const audio = data.audio || [];
  const live = {
    map, size: map.size, nodes: new Map(data.nodes.map((node) => [node.id, node])), branches: data.branches, talkers,
    carrying: new Set(audio.flat()), audio: new Set(audio.map(([from, to]) => `${from}>${to}`)), hearing: new Set(audio.map(([, to]) => to)),
  };
  netmapDrawBands(svg.querySelector(".netmap-bands"), data, layout, live);
  netmapPlaceOverlay(map, layout, live); // Fork feature (full repeater cards on the map): js/netmap-cards.js
  netmapCrowdFollow(map, layout, data, placed); // js/netmap-crowd.js
  map.around?.(map, { data, layout, talkers, count });
  map.drawn = { data, layout };
  netmapDetailsDrawn(map);
  netmapFollowBranch(map, layout);
  if (map.reveal && netmapWatch.fresh) { // the node may have come since an old message: wait for the new one
    netmapReveal(map, map.reveal);
    map.reveal = "";
  }
  talkTick();
}

// The heading of the band of our repeaters in no hub. Fork feature (idle hubs on the one map, #272): on
// a map with hubs(), "Not on a hub": the Network map and Pop out, which have every hub (a map of one hub, `hub=`, has no
// such band).
function netmapLooseName(map) {
  return map.hubs ? "Not on a hub" : "Not in a hub";
}

function netmapPlural(count, noun) {
  return `${count} ${noun}${count === 1 ? "" : "s"}`;
}

// The map without the far nodes AllStarLink's stats add with network_map = asl, so nothing live counts or draws them.
// They are in `branches`, by the node each hangs from (js/netmap-far.js); `known` has every node, far ones too.
// Each node, and who is keyed beyond a link, also has what `about(node)` says of it (netmapAbout).
function netmapNear(data, about) {
  const told = (node) => ({ ...node, ...about(node) });
  const nodes = data.nodes.map(told);
  const links = data.links.map((link) => (link.far_talker ? { ...link, far_talker: told(link.far_talker) } : link));
  return {
    ...data, nodes: netmapTimed(data, nodes.filter((node) => !node.far)), links: links.filter((link) => !link.far),
    branches: netmapBranches({ nodes, links }), known: new Map(nodes.map((node) => [node.id, node])),
  };
}

// The rail with the most links, or the first card: what the link to AllStarLink's chart is for (js/netmap-far.js).
function netmapBusiest(data, layout) {
  const links = (id) => data.links.filter((link) => link.a === id || link.b === id).length;
  const [first, ...rest] = layout.rails.size ? layout.rails.keys() : layout.cards.keys();
  return rest.reduce((best, id) => (links(id) > links(best) ? id : best), first) || "";
}

// Draw each band's cards, rail, boxes and pills in reading order, which is the Tab order too, and drop what's gone. The
// pills of a box that scrolls are in its own element, after the rest of the map.
function netmapDrawBands(host, data, layout, live) {
  const { map } = live;
  const nodes = new Map(data.nodes.map((node) => [node.id, node]));
  const keep = new Set();
  const groups = new Map();
  const crowds = new Map(); // the items in each box that scrolls
  for (const band of layout.bands) groups.set(band.id, { band, items: [] });
  const add = (bandId, key, at, draw) => {
    keep.add(key);
    groups.get(bandId).items.push({ key, at, draw });
  };
  const box = (key) => {
    const at = layout.boxes.get(key);
    add(at.band, `box ${key}`, at, (element) => netmapDrawBox(element, at, layout, live));
    for (const pill of at.pills) {
      if (layout.pills.get(pill).line) add(at.band, `line ${pill}`, at, (element) => netmapDrawTalkerLine(map, element, pill, layout));
    }
    const inside = [];
    if (at.scroll) crowds.set(key, inside);
    const put = !at.scroll ? add : (_band, item, spot, draw) => {
      keep.add(item);
      inside.push({ key: item, at: netmapCrowdSpot(at, spot), draw });
    };
    netmapAddGroupLines(add, put, at, live); // Fork feature (traffic lines, #288): js/netmap-lines.js, under the pills
    for (const pill of at.pills) {
      const spot = layout.pills.get(pill);
      put(at.band, `pill ${pill}`, spot, (element) => netmapDrawPill(element, nodes.get(spot.id), spot, live));
      netmapAddMore(put, at.band, pill, spot, nodes.get(spot.id), data, layout.phone);
      if (at.sided) netmapAddBranches(map, put, layout, [pill], data); // right under it (Fork feature (traffic lines, #290))
    }
    if (!at.sided) netmapAddBranches(map, add, layout, at.pills, data);
  };
  const boxes = (owner) => [...layout.boxes].filter(([, at]) => at.owner === owner).map(([key]) => key);
  // Fork feature (traffic lines, #290): on a phone, a hub's listeners' line, under what it leads to (js/netmap-spine.js).
  for (const at of layout.rails.values()) netmapAddGroupLines(add, add, at, live);
  for (const [items, draw] of [[layout.cards, netmapDrawCard], [layout.rails, netmapDrawRail]]) {
    for (const [id, at] of items) {
      const first = layout.phone && !layout.spine && items === layout.cards; // on a phone a repeater's own links are above its card (#259: under it on a spine)
      if (first) boxes(id).forEach(box);
      add(at.band, `node ${id}`, at, (element) => draw(element, nodes.get(id), at, live));
      if (!first) boxes(id).forEach(box);
    }
  }
  netmapPrune(map.items, keep);
  const bands = [];
  const loose = netmapLooseName(map);
  for (const [id, { band, items }] of groups) {
    let group = map.bands.get(id);
    if (!group) {
      group = netmapSvg("g", { class: "netmap-band", role: "group" });
      group.dataset.band = id;
      if (!id) group.append(netmapSvg("text", { class: "netmap-band-title" }));
      map.bands.set(id, group);
    }
    group.setAttribute("aria-label", id ? nodeName(id) : loose);
    bands.push(group);
    const title = group.querySelector(".netmap-band-title");
    if (title) {
      title.textContent = loose;
      netmapMove(title, band.title);
    }
  }
  netmapOrder(host, bands);
  netmapPlaceCrowds(map, layout); // js/netmap-crowd.js
  const fill = (group, items) => {
    const title = group.querySelector(".netmap-band-title");
    const place = ({ key, at, draw }) => {
      netmapMove(netmapItem(map, key), at);
      draw(netmapItem(map, key));
    };
    // A pill whose box begins or stops to scroll goes from one drawing to the other, where places count from elsewhere.
    const here = (element) => element.isConnected && element.ownerSVGElement === group.ownerSVGElement;
    const fresh = new Set(items.filter(({ key }) => !here(netmapItem(map, key))));
    fresh.forEach(place); // before they're on the page, or they would slide in from its corner
    netmapOrder(group, [...(title ? [title] : []), ...items.map(({ key }) => netmapItem(map, key))]);
    items.filter((item) => !fresh.has(item)).forEach(place);
  };
  for (const [id, { items }] of groups) fill(map.bands.get(id), items);
  for (const [key, items] of crowds) fill(map.crowds.get(key).querySelector(".netmap-band"), items);
  netmapPrune(map.bands, new Set(groups.keys()));
  netmapPrune(map.crowds, new Set(crowds.keys()));
}

function netmapPrune(store, keep) {
  for (const [key, element] of store) {
    if (!keep.has(key)) {
      element.remove();
      store.delete(key);
    }
  }
}

// The kept element of a card or rail ("node 1990"), a box ("box 1993:nodes"), a pill ("pill 1993|1981") or its line while
// it talks ("line 1993|1981"), made the first time. css/netmap.css styles the parts; netmapPlate sizes the three rects.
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
  } else if (kind === "line") {
    element.append(wire);
  } else {
    const id = kind === "pill" ? name.slice(name.indexOf("|") + 1) : name;
    element.dataset.id = id;
    element.append(...(kind === "pill" ? [] : [wire]), netmapSvg("rect", { class: "halo" }), netmapSvg("rect", { class: "ring" }),
      netmapSvg("rect", { class: "plate" }), netmapSvg("g", { class: "body" }));
    // Fork feature (full repeater cards on the map): a repeater's HTML card over it takes the focus and the clicks.
    if (map.cards && kind === "node" && netmapBoxed(id)) return netmapUnderCard(map, key, element); // a hub's box too (#211)
    element.setAttribute("tabindex", "0");
    element.setAttribute("role", "button");
    netmapPress(element, () => netmapDetailsKeep(map, element)); // js/netmap-details.js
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
    const seen = element.isConnected && element.ownerSVGElement === host.ownerSVGElement ? parts.map((part) => [part, getComputedStyle(part).transform]).filter(([, was]) => was !== "none") : [];
    const focused = element.contains(document.activeElement) ? document.activeElement : null;
    host.insertBefore(element, next);
    if (focused) netmapDetailsFocus(focused); // js/netmap-details.js: details closed with Escape stay closed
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

// These points as a path, ending `by` short of the last one.
function netmapPath(points, by = 0) {
  return `M${netmapShort(points, by).map((point) => point.join(" ")).join("L")}`;
}

// By the last piece's own direction, which is askew while a talker's pill slides (js/netmap-traffic.js), so the new end stays
// on the line.
function netmapShort(points, by) {
  const [[px, py], [x, y]] = points.slice(-2);
  const length = Math.hypot(px - x, py - y) || 1;
  return [...points.slice(0, -1), [x + ((px - x) / length) * by, y + ((py - y) / length) * by]];
}

// A line from a card, a box or a talker's pill to what it is linked to, drawn in `element`, whose place is `at`. `line` runs
// from the item to the hub, in the map's coordinates; `flow` is which way the audio goes along it: "in" to the hub, "out"
// from it, or "". `moved` is how far its first point is from its place, the others being in theirs (js/netmap-traffic.js).
// `id` is the node at the item's end, where that isn't the element's own (a pill alone's box, js/netmap-dialed.js).
function netmapWire(map, element, at, line, { link = null, flow = "", moved: [dx, dy] = [0, 0], id = element.dataset.id } = {}) {
  const wire = element.querySelector(":scope > .wire");
  const joint = wire.children[2];
  // The joint sits against the rail's edge, not under it, and an arrowhead's tip stops short of the joint. It goes by the
  // line's place, so it stays put while the first point moves.
  const points = netmapShort(line.map(([x, y]) => [x - at.x, y - at.y]), 5).map(([x, y], index) => (index ? [x, y] : [x + dx, y + dy]));
  const hub = points.at(-1);
  const listener = link?.mode === "monitor" && link.listener ? (link.listener === id ? "item" : "hub") : "";
  const way = flow === "in" || (!flow && listener === "hub") ? netmapShort(points, 4) : [...points].reverse();
  const d = netmapPath(way, listener && flow ? NETMAP_TIP : 0);
  netmapDrawWire(map, wire, d, { mode: link?.mode, flow, arrow: Boolean(listener) });
  netmapAttrs(joint, { cx: hub[0], cy: hub[1] });
  wire.classList.remove("merges"); // the phone's (js/netmap-spine.js)
  // Fork feature (map while talking, #259), and for `lined` (traffic lines, #288)
  if (at.spine || at.lined) netmapSpineArrow(wire, way, flow, NETMAP_SPINE.arrow);
}

// A line and the dashes over it, both along `d`, with an arrowhead at its end on a listen-only link.
function netmapDrawWire(map, wire, d, { mode, flow, arrow }) {
  const [path, dashes] = wire.children;
  wire.classList.toggle("live", Boolean(flow));
  netmapAttrs(path, { class: `link mode-${mode || "transceive"}`, d, "marker-end": arrow && !flow ? `url(#${map.mark})` : null });
  netmapAttrs(dashes, { class: `flow${flow ? ` ${flow}` : ""}`, d, "marker-end": arrow && flow ? `url(#${map.mark}-hot)` : null });
}

// Which way the audio goes between a hub and a repeater in it, or a hub it is joined to. Where it goes both ways, with two
// people talking, the line runs to the hub, as the talker's does.
function netmapFlow(audio, hub, id) {
  if (audio.has(`${id}>${hub}`)) return "in";
  return audio.has(`${hub}>${id}`) ? "out" : "";
}

// A card's, rail's or pill's classes and spoken name. `facts` follow its names and what it is.
function netmapDescribe(element, node, shape, names, facts, { map, talkers, carrying, hearing }) {
  const talking = talkers.has(node.id);
  const offline = node.ours && !node.online;
  element.setAttribute("class", [
    `netmap-node netmap-${shape} kind-${netmapKind(node)}`, offline && "offline", talking && "talker", talkers.get(node.id) === "rf" && "own-rf",
    !talking && shape !== "pill" && hearing.has(node.id) && "hears", // a pill's box has the mark for all in it
    node.id === map.selected && "selected",
  ].filter(Boolean).join(" "));
  const doing = talking ? (talkers.get(node.id) === "rf" ? "talking on its own receiver" : "talking")
    : offline ? "offline" : carrying.has(node.id) ? "carrying the audio" : "";
  const label = [...names, netmapRole(node), ...facts, doing, netmapTotSaid(node)].filter(Boolean).join(", ");
  netmapSay(element, label);
}

// An item's spoken name, and the tooltip of one without details of its own (a "+N").
function netmapSay(element, label) {
  element.setAttribute("aria-label", label);
  const title = element.querySelector(":scope > title");
  if (title && title.textContent !== label) title.textContent = label;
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

// A repeater's card has two lines: its name, then its number and, where there's room, its frequency (netmapAbout).
function netmapDrawCard(element, node, at, live) {
  if (live.map.cards) { // the card is HTML, over its line, glow and ring
    netmapPlate(element, at, 8);
    netmapDrawCardLine(element, node, at, live);
    element.classList.add("under-card");
    return;
  }
  if (at.phone) {
    netmapDrawPhoneCard(element, node, at, live);
    return;
  }
  const { name, number, frequency } = node;
  const room = at.width - NETMAP_FACE.card - NETMAP_FACE.end;
  const second = [number, frequency].filter(Boolean).join("  ");
  const note = netmapNote(node, at, live);
  // The talker's timer takes the end of the second line: the frequency goes where there isn't room for both, then the
  // number, which the name and the details have.
  const left = room - (node.tx ? netmapTxWidth(live.size) + NETMAP_FACE.part : 0);
  const sub = netmapWidth("number", second) <= left ? second : node.tx && netmapWidth("number", number) > left ? "" : number;
  // The time-out warning (#377) covers the second line: the number, and the timer too where there isn't room for both.
  const beside = Boolean(node.tot) && netmapTotWidth(live.size) <= left;
  const timerX = sub || beside ? at.width - NETMAP_FACE.end - netmapTxWidth(live.size) : NETMAP_FACE.card;
  const timer = () => (beside ? netmapTxMark(node.tx, timerX, 33, live.size) : netmapTotUnder(netmapTxMark(node.tx, timerX, 33, live.size)));
  netmapPlate(element, at, 8);
  netmapBody(element, JSON.stringify([name, sub, note, at.width, node.tx, node.tot]), () => [
    ...(node.tot ? [netmapTotDraw(node.tot, NETMAP_FACE.card, 33, live.size)] : []),
    netmapTower(),
    netmapText("name", netmapFit("name", name, room), NETMAP_FACE.card, 20),
    netmapTotUnder(netmapText("number", netmapFit("number", sub, left), NETMAP_FACE.card, 36)),
    ...(node.tx ? [timer()] : []),
    ...(note.parts.length ? [netmapNoteText(note, at.width - 2 * NETMAP_FACE.end)] : []),
  ]);
  netmapDrawCardLine(element, node, at, live);
}

// What a card has in both forms: its spoken name, and its line to its hub.
function netmapDrawCardLine(element, node, at, live) {
  netmapDescribeCard(element, node, at, live);
  element.querySelector(":scope > .wire").classList.toggle("none", !at.line);
  if (!at.line) return;
  if (at.spine) netmapDrawSpineTalker(live.map, element, at, at); // Fork feature (traffic lines, #290): js/netmap-spine.js
  else if (live.map.cards) netmapDrawCardTraffic(element, node.id, at, live); // #287: js/netmap-lines.js
  else netmapWire(live.map, element, at, at.line, { link: at.link, flow: netmapFlow(live.audio, at.band, node.id) });
}

function netmapDescribeCard(element, node, at, live) {
  const { name, number, frequency } = node;
  // Fork feature (bridges, #230): a bridge the dashboard keeps out is drawn in its hub's band.
  const inHub = at.band ? `${at.out ? "out of" : "in"} ${nodeLabel(at.band) || at.band}` : "not in a hub";
  netmapDescribe(element, node, "card", [name, number, frequency], [inHub, netmapMode(at.link, node.id), netmapNote(node, at, live).said], live);
}

// A link a repeater's band draws no line for, in words. Two hubs at once is a fault (ADR 0006).
function netmapAlso(band, { node: { name, role }, link }) {
  if (link.mode === "connecting") return { said: `connecting to ${name}`, warn: false };
  // Fork feature (bridges, #223): a link to a bridge is no second hub either. Fork feature (idle hubs on
  // the one map, #272): one in no hub on the map is in a hub that the page leaves out.
  return ["repeater", "bridge"].includes(role) ? { said: `linked to ${name}`, warn: false } : { said: `${band ? "also in" : "in"} ${name}`, warn: Boolean(band) };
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

// The words for a hidden box's count: "6 apps", or the callsign of whoever in it is keyed, in the Transmitting color,
// unless they have a pill of their own (`shown`).
function netmapCounts(hidden, { talkers, nodes }) {
  return hidden.map(({ kind, ids, shown }) => {
    const said = netmapPlural(ids.length, kind === "apps" ? "app" : "node");
    const talker = shown ? null : ids.find((id) => talkers.has(id));
    return { text: talker ? nodes.get(talker).call || talker : said, said: talker ? `${said}, ${talker} talking` : said, keyed: Boolean(talker) };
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

// A rail's two lines: its name, then its tag and number (netmapAbout).
function netmapRailFace({ name, tag, number, online }) {
  return { name, tag, number: online ? number : "offline" };
}

function netmapDrawRail(element, node, at, live) {
  if (live.map.cards && netmapBoxed(node.id)) { // #211: the box says it all, over its brackets
    netmapPlate(element, at, HUB_BOX_ROUND); // js/hub-box.js (#257)
    element.querySelector(":scope > .wire").classList.add("none");
    netmapDrawJoins(element, at, live);
    netmapDescribeRail(element, node, at, netmapCounts(at.hidden, live), live);
    element.classList.add("under-card");
    return;
  }
  if (at.phone) {
    netmapDrawBar(element, node, at, live);
    return;
  }
  const { name, tag: mark, number } = netmapRailFace(node);
  const room = at.width - NETMAP_FACE.rail - NETMAP_FACE.end;
  netmapPlate(element, at, 8);
  const counts = netmapCounts(at.hidden, live);
  netmapBody(element, JSON.stringify([name, mark, number, at.width, at.idle !== null, counts, node.tx, node.tot]), () => {
    const [badge, taken] = mark ? netmapTag(mark, NETMAP_FACE.rail, 42, room) : [null, 0];
    const left = room - taken;
    return [
      ...(node.tot ? [netmapTotDraw(node.tot, NETMAP_FACE.rail, 38, live.size)] : []), // over the tag and number (#377)
      netmapText("name", netmapFit("name", name, room), NETMAP_FACE.rail, 23),
      ...(badge ? [netmapTotUnder(badge)] : []),
      ...(netmapWidth("number", number) <= left ? [netmapTotUnder(netmapText("number", number, NETMAP_FACE.rail + taken, 42))] : []),
      ...(at.idle ? [netmapText("note apart", "No links", at.idle.x - at.x, at.idle.y - at.y + 4)] : []), // beside the rail, not on it
      ...(node.tx ? [netmapTxMark(node.tx, NETMAP_FACE.rail, NETMAP_RAIL.timer, live.size)] : []),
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

// One bracket: a joint against each rail, or an arrowhead at the one that only listens. Fork feature (traffic lines,
// #289): or, on a map with cards (`lined`), a traffic line (js/netmap-lines.js).
function netmapDrawJoin(wire, id, at, join, { map, audio }) {
  const { link, to, line, lined = false } = join;
  const [, , ...joints] = wire.children;
  const listener = link.mode === "monitor" ? link.listener : "";
  // Clear of the rail's edge, as on a card's line.
  const clear = (hub) => (hub !== listener ? 5 : lined ? NETMAP_LINE.clear : 2);
  const points = netmapShort(netmapShort(line.map(([x, y]) => [x - at.x, y - at.y]).reverse(), clear(id)).reverse(), clear(to));
  const both = audio.has(`${id}>${to}`) && audio.has(`${to}>${id}`); // a talker on each side
  const flow = both ? "both" : netmapFlow(audio, to, id);
  for (const [end, hub] of [[0, id], [points.length - 1, to]]) {
    const joint = joints[end ? 1 : 0];
    netmapAttrs(joint, { cx: points[end][0], cy: points[end][1] });
    joint.classList.toggle("none", hub === listener);
  }
  if (listener ? listener === id : flow !== "in") points.reverse(); // the way the audio goes
  netmapDrawWire(map, wire, netmapPath(points, listener && flow ? NETMAP_TIP : 0), { mode: link.mode, flow, arrow: Boolean(listener) });
  wire.classList.toggle("lined", lined);
  netmapDrawJoinWay(wire, points, listener ? "" : flow, { ...join, gap: join.gap?.map((y) => y - at.y) });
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
  const { call } = node;
  const parts = compact || !call ? [["call", call || node.id]] : node.app ? [["call", call], ["app", "app"]] : [["number", node.id], ["call", call]];
  if (link.class === "linked") parts.unshift(["leads", ""]);
  if (link.mode === "monitor" && link.listener) parts.push(["listens", link.listener === node.id ? "to" : "away"]);
  if (node.tx) parts.push(["tx", node.tx]);
  return parts;
}

// A part's width: the arrows' are fixed, and "app" has its frame's padding.
function netmapPartWidth([role, text], size) {
  if (role === "leads") return 13;
  if (role === "tx") return netmapTxWidth(size);
  return role === "listens" ? 18 : size.width(role, text) + (role === "app" ? netmapAppFrame(size).pad : 0); // #256
}

function netmapPillWidth(node, link, compact, size) {
  const parts = netmapPillParts(node, link, compact).map((part) => netmapPartWidth(part, size));
  const words = parts.reduce((sum, width) => sum + width + NETMAP_FACE.part, 2 * NETMAP_FACE.pill - NETMAP_FACE.part);
  return Math.max(words, netmapViaWidth(link, size) + 2 * NETMAP_FACE.pill) + netmapMoreRoom(node, size); // a far talker's line: #254
}

function netmapDrawPill(element, node, at, live) {
  const { link, compact } = at;
  const { size } = live;
  // On a phone a talker's timer is under its words, so they have the top of the pill.
  const under = at.under && Boolean(node.tx);
  const worded = under ? { ...node, tx: null } : node;
  // Fork feature (map while talking, #255): short of a "+N" beside it (js/netmap-far.js).
  netmapPlate(element, netmapMorePlate(node, at, live.branches), node.app ? at.height / 2 : 5);
  const spare = netmapMoreSpare(node, at, live.branches);
  // Fork feature (map while talking, #254): the line naming a far talker, under the words (js/netmap-via.js).
  const via = at.via ? netmapViaParts(link) : null;
  netmapBody(element, JSON.stringify([netmapPillParts(node, link, compact), at.width, at.height, spare, under, via]), () => {
    const wide = Math.max(0, netmapPillWidth(worded, via ? { ...link, far_talker: null } : link, compact, size) - at.width - spare);
    const [parts, over] = netmapMoreParts(at, ...netmapTxParts(netmapPillParts(worded, link, compact), wide, size), size);
    const middle = under ? 10 : (at.height - (via ? NETMAP_VIA.height : 0)) / 2;
    const app = netmapAppFrame(size); // #256: smaller on maps with cards
    const frame = under ? app.under : app.height; // clear of the timer
    let x = NETMAP_FACE.pill;
    const words = parts.flatMap(([role, text]) => {
      // Only a callsign is ever cut, for a name longer than a pill may be.
      const shown = role === "call" && over ? netmapFit(role, text, netmapWidth(role, text) - over) : text;
      const from = x;
      const width = netmapPartWidth([role, shown], size);
      x += width + NETMAP_FACE.part;
      if (role === "leads") return [netmapLeads(from, middle, size.cards)];
      if (role === "tx") return [netmapTxMark(text, from, middle, size)];
      if (role === "listens") return [netmapListens(from, middle, text === "away", size.cards)];
      if (role !== "app") return [netmapText(role, shown, from, middle + 4)];
      return [netmapSvg("rect", { class: "netmap-app-frame", x: from, y: middle - frame / 2, width, height: frame, rx: 4 }), netmapText(role, shown, from + app.pad / 2, middle + 4)];
    });
    const line = via ? [netmapViaLine(link, at.width, at.height, at.moreRoom && netmapMoreRoomAt(at))] : []; // #258: its chip's
    return under ? [...words, netmapTxMark(node.tx, netmapTxUnder(at, size), 26, size), ...line] : [...words, ...line];
  });
  const { call } = node;
  const owner = nodeLabel(at.owner) || at.owner;
  netmapDescribe(element, node, "pill", node.app ? [node.id] : [node.id, call],
    [`on ${owner}`, link.class === "linked" ? `${owner} dialed it` : "", netmapMode(link, node.id), via ? netmapViaSaid(link) : ""], live);
  element.classList.toggle("connecting", link.mode === "connecting");
  netmapDialedPill(element, node, at, live); // Fork feature (map while talking, #256): js/netmap-dialed.js
}

// A link's mode in words, for the node `id` at one end of it; nothing for a plain one.
function netmapMode(link, id) {
  if (link?.mode === "connecting") return "connecting";
  if (link?.mode !== "monitor") return "";
  return !link.listener ? "listen-only link" : link.listener === id ? "listens only" : "only listened to";
}

const NETMAP_BOX_NAMES = { nodes: "Linked nodes", apps: "App users", own: "Its own links", dialed: "Linked out" }; // dialed: #256

function netmapDrawBox(element, at, layout, live) {
  element.classList.toggle("alone", Boolean(at.alone)); // Fork feature (map while talking, #256)
  // Its line stays under its frame. Fork feature (traffic lines, #288): a lined box has none, but its
  // listeners' (js/netmap-lines.js), nor has a pill alone that talks on another hub only, nor a hub's box on a phone (`sided`,
  // #290, js/netmap-spine.js).
  const plate = element.querySelector(":scope > .plate");
  const wire = element.querySelector(":scope > .wire");
  wire.classList.toggle("none", !at.line);
  if (!at.alone || at.spine) wire.classList.remove("card-line", "pointed", "hear"); // what it had as the line of a pill alone
  if (at.alone) return netmapDrawDialed(element, at, layout, live);
  const count = at.pills.length;
  const room = at.width - 20 - NETMAP_FACE.part - netmapWidth("count", String(count));
  const title = at.phone ? netmapPhoneBoxTitle(at, room) : NETMAP_BOX_NAMES[at.kind];
  netmapAttrs(plate, { x: 0, y: 0, width: at.width, height: at.height });
  const left = 10 + (at.lined ? NETMAP_LINE.lane : 0);
  netmapBody(element, `${title} ${count} ${left}`, () => [
    netmapText("title", title, left, 17),
    netmapText("count", count, left + netmapWidth("title", title) + NETMAP_FACE.part, 17),
  ]);
  const pills = at.pills.map((pill) => layout.pills.get(pill));
  // In a hub's box, which has no line of its own here, whoever talks is no listener, though another hub that hears them may
  // send their audio back out to them through this one.
  const hears = pills.some((pill) => (at.line || !pill.talks) && live.audio.has(`${at.owner}>${pill.id}`));
  element.classList.toggle("hears", hears);
  if (!at.line) return;
  // Every link in it still connecting: so is the line.
  const link = pills.every((pill) => pill.link.mode === "connecting") ? { mode: "connecting" } : null;
  // A talker in it has a line of its own, except in a repeater's own links on a phone, where the box's carries its audio in
  // (Fork feature (map while talking, #259)).
  const sends = at.spine && pills.some((pill) => live.audio.has(`${pill.id}>${at.owner}`));
  netmapWire(live.map, element, at, at.line, { link, flow: sends ? "in" : hears ? "out" : "" });
}

// ---- Measuring ----

const NETMAP_FONTS = ["name", "number", "note", "tag", "call", "app", "title", "count", "tx-text", "far-number", "far-call", "far-title", "via"];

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
  const base = netmapSizes({ cards: map.cards, crawls: state.boot?.network_map === "asl", width: netmapWidth });
  return map.cards ? { ...base, ...netmapCardSizes(map, base) } : base; // js/netmap-cards.js
}

// The same from its arguments alone, but for what a map with `cards` measures its own by (js/netmap-cards.js's netmapCardSizes).
// crawls: whether the site asks AllStarLink, so a pill can get a "+N". width(role, text): how wide a text is in one of
// NETMAP_FONTS. The drawing cuts and places its words by these three too.
function netmapSizes({ cards, crawls, width }) {
  const size = {
    cards, crawls, width, chip: cards ? netmapChipRooms(width) : null, // js/netmap-chips.js
    card: ({ name, number, frequency }) => {
      const second = [number, frequency].filter(Boolean).join("  ");
      return NETMAP_FACE.card + Math.max(width("name", name), width("number", second)) + NETMAP_FACE.end;
    },
    rail: (node) => {
      const { name, tag: mark, number } = netmapRailFace(node);
      const second = (mark ? width("tag", mark) + 10 + NETMAP_FACE.part : 0) + width("number", number);
      return NETMAP_FACE.rail + Math.max(width("name", name), second) + NETMAP_FACE.end;
    },
    pill: (node, link, compact) => netmapPillWidth(node, link, compact, size),
    timed: (node, silent, under) => netmapTxPillWidth(node, silent, under, size),
    title: (kind, count) => width("title", NETMAP_BOX_NAMES[kind]) + NETMAP_FACE.part + width("count", String(count)),
    far: (node, link) => netmapFarWidth(node, link, size),
    branch: (node, on, count) => width("far-title", netmapBranchTitle(node, on)) + NETMAP_FACE.part + width("far-number", netmapBranchCount(node, count)),
  };
  size.phone = netmapPhoneSize(size);
  return size;
}

// A text's width in one of the map's fonts, as a canvas of the page has it.
function netmapWidth(role, text) {
  const { context, fonts } = netmapState.measure;
  context.font = fonts[role];
  return context.measureText(text).width;
}

// As much of a text as fits, cut with an ellipsis; its whole text is in the item's name and its details.
function netmapFit(role, text, room, width = netmapWidth) {
  if (width(role, text) <= room) return text;
  let cut = text.length - 1;
  while (cut > 1 && width(role, `${text.slice(0, cut)}…`) > room) cut -= 1;
  return `${text.slice(0, cut).trimEnd()}…`;
}

// ---- Around the map ----

// What the section and a hub card both show around their map, brought up to date after each draw: the phone form's
// controls, and the age of AllStarLink's stats. A card says who is talking in a line of its own.
function netmapAround(map, { data, layout, talkers }) {
  map.panel.classList.toggle("netmap-phone", map.phone);
  netmapFarLine(map, data, layout);
  netmapBanner(map, data, talkers); // Fork feature (map while talking, #260): js/netmap-banner.js
  if (map.cards) netmapKeyShown(map); // #261: js/netmap-key.js
}

function netmapSectionAround(map, drawn) {
  netmapHead(map, drawn.data, drawn.talkers, drawn.count);
  netmapAround(map, drawn);
}

function netmapRole(node) {
  if (node.app) return "app user";
  if (node.far) return "beyond our links";
  if (!node.ours) return "outside node";
  return networkRole(node.id) || "our node";
}

// The talker line, with each one's timer, and what the map shows. Fork feature (a slimmer panel, #212):
// beside cards the line is only read out, so it has no timer, whose seconds a screen reader would read.
function netmapHead({ panel, root, hub, cards }, data, talkers, count) {
  const air = panel.querySelector(".netmap-air");
  const names = [...talkers].map(([id, kind]) => {
    const node = data.nodes.find((item) => item.id === id) || { id };
    const name = node.ours ? nodeLabel(id) || id : node.app ? id : outsideName(id, node.desc).join(" ");
    // Fork feature (bridges, #228): a bridge's talk didn't come in on a radio (js/bridge-card.js).
    // Fork feature (digital talkers, #227): who that is, where the bridge's log says.
    const digital = digitalTalker(data.talkers.find((item) => item.node === id)?.digital);
    return [digital ? `${name} · ${digital}` : kind === "rf" && onRadio(id) ? `${name} RF in` : name, cards ? null : node.tx];
  });
  const sign = JSON.stringify(names);
  if (air.dataset.names !== sign) {
    air.dataset.names = sign;
    air.replaceChildren(names.length ? "On the air: " : "Quiet",
      ...names.flatMap(([name, tx], index) => [`${index ? ", " : ""}${name}`, ...(tx ? [" ", netmapTxLine(tx)] : [])]));
  }
  air.classList.toggle("live", names.length > 0);
  // An idle hub is on the map only because someone asked for it, so it can be put away again, unless the map is its own.
  const asked = hub || root;
  const idle = networkRole(asked) === "hub" && !data.links.some((link) => link.a === asked || link.b === asked);
  panel.querySelector(".netmap-shown").textContent = idle ? `${nodeLabel(asked) || asked} has no links.` : count;
  panel.querySelector(".netmap-whole").hidden = !idle || Boolean(hub);
}
