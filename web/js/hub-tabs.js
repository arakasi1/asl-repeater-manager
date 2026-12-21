// Fork feature (network map, arakasi1/sm-elite#183): the List and Map tabs. With the network map on (network_map in
// [site]) and hubs on the page (hubTabsOn), the hubs with something linked share one card, "Network", whose Map tab is the
// one map of them all and whose List tab has each hub's table. The card's buttons and the day's counts are in the hub's box,
// on the map and at the top of its part of List (js/hub-box.js, arakasi1/sm-elite#211). A site without hubs, and the
// map-only page, have the Network map section instead (js/netmap.js). With the map off no card changes.
//
// Fork feature (one Network map, arakasi1/sm-elite#271): one canvas, not a card and a map for each hub. Its bands are the
// linked hubs in config order, each joined hub below the one it is joined to (js/hub-panels.js keeps a join's grace), so a
// hub joining or leaving another, and a repeater moving from one hub to another, move within the map: nothing combines or
// splits. Each hub card stays in #hub-cards, hidden, so that all that finds a hub by its card still does; its table goes
// to the hub's part of the Network card's List, under its box and its repeaters' cards.
//
// Fork feature (idle hubs on the one map, arakasi1/sm-elite#272): every hub on the page is on the map, so the card comes
// with the first and stays. A hub with nothing linked is a slim band after the others (js/netmap-layout.js), its box
// without the day's stats (js/hub-box.js), and a band "Not on a hub" ends the map with the repeaters this page follows
// that are in none of its hubs: the Nothing linked row and the standalone section are gone. A hub that loses its last
// link, or gets its first, and a repeater that leaves the hubs or joins one, move within the map, the same box or card.
// The map-only page without `hub=` (Pop out) draws the same (hubNetworkPanel).
//
// Fork feature (one Map/List switch, arakasi1/sm-elite#273): List is the map as lists, in the map's order: each hub's part
// (its box, which is a compact row there: name, ⋯, schedule line and the day's stats; then its repeaters' cards and its
// table, or "No links"), idle hubs after the others, then "Not on a hub" with the cards of the repeaters in none
// (js/repeater-sections.js). A part moves only when the map's band would, and as the same element, so a menu open in it
// stays open. The tab is one setting for the page; the old one for each hub is read once (any hub on List: List) and
// dropped. The hubTabs names are from when each hub card had its own tabs: hubTabs now holds each hub's part of List.
//
// Fork feature (a slimmer panel, arakasi1/sm-elite#212): the card's header is its title and the tabs; under the map is its
// footer, the key. Fork feature (map while talking, arakasi1/sm-elite#261): the Linked nodes and App users filters and
// Pop out are the map's, in the header before the tabs while Map is open. Who keys up is read out to screen readers
// (sayHubAir), since no card has an "On the air" line.
//
// Loaded after the netmap files and before app.js, and uses their functions, network.js's (originParts, networkRole,
// networkLive, alignWho) and app.js's (state, $, nodeName, compareNodes) only when called. network.js
// calls renderHubTabs and paintMapItem on each draw of a card or tile, and dropHubTabs for a card that goes; netmap.js
// calls openHubMap and hubNetworkPanel; js/hub-panels.js and js/repeater-sections.js call hubNetworkSync.
// css/hub-tabs.css styles it.

const NETWORK_TAB_KEY = "smelite-network-tab"; // "list" or "map": the tab the Network card opens on (arakasi1/sm-elite#273)
const HUB_LIST_KEY = "smelite-hub-list"; // before #273, the hubs on List, by number, with commas: read once, then dropped
const HUB_TABS = { map: "Map", list: "List" }; // Fork feature (a slimmer panel): in this order, as the header reads
// By hub: its card, its part of List (panels.list) and whether anything is linked.
const hubTabs = new Map();
// The Network card (arakasi1/sm-elite#271): the card, its map, the tab it is on, its buttons and panels, and the hubs on
// it now, in config order: every hub the node choice keeps (arakasi1/sm-elite#272).
// loose: List's "Not on a hub" (arakasi1/sm-elite#273).
const hubNetwork = { card: null, map: null, tab: "map", buttons: {}, panels: {}, hubs: [], sign: null, loose: null };

// Whether the hub cards hold the maps, instead of the section.
function hubTabsOn() {
  return Boolean(state.boot?.network_map) && !netmapOnly && netmapAfterHubs();
}

// The saved tab. Fork feature (one Map/List switch, arakasi1/sm-elite#273): the old setting, one for each hub, is read
// the first time: with any hub on List the page starts on List.
function networkTabSaved() {
  let tab = localStorage.getItem(NETWORK_TAB_KEY);
  const old = localStorage.getItem(HUB_LIST_KEY);
  if (old !== null) {
    if (!tab && old.split(",").some(Boolean)) localStorage.setItem(NETWORK_TAB_KEY, tab = "list");
    localStorage.removeItem(HUB_LIST_KEY);
  }
  return tab === "list" ? "list" : "map";
}

// After each draw of a card: its part of List, built with its first draw (arakasi1/sm-elite#273: idle hubs are on List
// too), and its place there.
function renderHubTabs(card) {
  hubPanelsSync(); // Fork feature (joined hubs share one map, arakasi1/sm-elite#213): js/hub-panels.js
  if (!hubTabsOn()) return;
  hubNetworkSync(); // Fork feature (idle hubs on the one map, arakasi1/sm-elite#272): with its first hub, idle or not
  const linked = !card.classList.contains("hub-empty");
  const tabs = hubTabs.get(card.dataset.hub) || buildHubTabs(card);
  paintHubNone(tabs);
  if (tabs.linked !== linked) {
    tabs.linked = linked;
    paintHubTabs(tabs);
    for (const item of $("network").querySelectorAll(".tile")) paintMapItem(item); // a repeater's goes by its hub's
  }
  paintMapItem(card);
  sayHubAir();
}

// A hub's part of List: its box, its repeaters' cards (js/repeater-sections.js), "No links" and its table. Fork feature
// (one Map/List switch, arakasi1/sm-elite#273): on List from the start, idle or not; paintNetworkList puts it in its place.
function buildHubTabs(card) {
  const hub = card.dataset.hub;
  hubNetworkCard();
  const part = netmapEl("div", "hub-panel-list");
  part.dataset.part = hub; // not data-hub, which is a hub card's (pruneNetwork)
  const none = netmapEl("p", "hub-list-none muted");
  none.hidden = true;
  part.append(none, hubParts(card).conns); // js/hub-panels.js
  hubNetwork.panels.list.append(part);
  const tabs = { card, hub, linked: false, panels: { list: part } };
  hubTabs.set(hub, tabs);
  placeHubBox(tabs); // Fork feature (stats and buttons in the hub box, arakasi1/sm-elite#211): js/hub-box.js
  return tabs;
}

// A hub whose last link has dropped or whose first has come: its part goes after the hubs with something linked, or among
// them, as its band does on the map.
function paintHubTabs(tabs) {
  if (tabs.linked && hubNetwork.tab === "list") alignWho(hubParts(tabs.card).conns);
  hubNetworkSync();
  paintNetworkList();
}

// Fork feature (one Map/List switch, arakasi1/sm-elite#273): a part with no rows says why in place of its table's head,
// as the hub's box on the map does.
function paintHubNone(tabs) {
  const table = hubParts(tabs.card).conns;
  const empty = !table.querySelector("tbody tr");
  const none = tabs.panels.list.querySelector(":scope > .hub-list-none");
  const snap = state.nodes.get(tabs.hub);
  const text = snap && !snap.online ? snap.error || "offline" : "No links";
  if (none.textContent !== text) none.textContent = text;
  none.hidden = !empty;
  if (table.hidden === empty) return;
  table.hidden = empty;
  if (!empty && hubNetwork.tab === "list") alignWho(table); // js/network.js: it can't be measured while hidden
}

// What goes out of sight closes its menus and answers Cancel to a question open in it.
function hubTabsQuiet(host) {
  host.querySelectorAll(".verb-ask").forEach((ask) => ask.dispatchEvent(new Event("cancel")));
  host.querySelectorAll("details[open]").forEach((menu) => { menu.open = false; });
}

// ---- The Network card (arakasi1/sm-elite#271) ----

// Built once, with the page's first hub card (or a repeater in no hub where the node choice keeps no hub), before the hub
// cards: its title, the map's buttons and the tabs, then List and Map.
function hubNetworkCard() {
  if (hubNetwork.card) return hubNetwork.card;
  const card = netmapEl("article", "panel network-map");
  hubNetwork.card = card;
  card.id = "network-map";
  card.setAttribute("aria-labelledby", "network-map-title");
  card.hidden = true;
  const header = netmapEl("header");
  const title = netmapEl("h2", "", "Network");
  title.id = "network-map-title";
  const strip = netmapEl("div", "hub-tablist");
  strip.setAttribute("role", "tablist");
  strip.setAttribute("aria-label", "Network, list or map");
  for (const [name, label] of Object.entries(HUB_TABS)) {
    const button = netmapEl("button", "hub-tab", label);
    const panel = netmapEl("div", `hub-panel-${name}`);
    button.type = "button";
    button.id = `network-tab-${name}`;
    panel.id = `network-panel-${name}`;
    button.setAttribute("role", "tab");
    button.setAttribute("aria-controls", panel.id);
    panel.setAttribute("role", "tabpanel");
    panel.setAttribute("aria-labelledby", button.id);
    button.addEventListener("click", () => pickHubTab(name));
    hubNetwork.buttons[name] = button;
    hubNetwork.panels[name] = panel;
    strip.append(button);
  }
  hubNetwork.panels.list.classList.add("network-list");
  hubNetwork.loose = hubLooseList(); // Fork feature (one Map/List switch, arakasi1/sm-elite#273)
  hubNetwork.panels.list.append(hubNetwork.loose);
  strip.addEventListener("keydown", hubTabKey);
  // Fork feature (map while talking, arakasi1/sm-elite#261): the map's buttons before the tabs, the two ending the row as one.
  hubNetwork.tools = hubMapTools();
  const end = netmapEl("div", "hub-head-end");
  end.append(hubNetwork.tools, strip);
  header.append(title, end);
  hubNetwork.tab = networkTabSaved();
  const on = () => !card.hidden;
  hubNetwork.map = netmapCreate({
    panel: card, shown: () => on() && hubNetwork.tab === "map", here: on, around: netmapAround, hubs: hubNetworkHubs,
    cards: true, // Fork feature (full repeater cards on the map, arakasi1/sm-elite#209): js/netmap-cards.js
  });
  hubNetwork.panels.map.append(hubNetwork.map.stage, hubMapFoot(), netmapEl("p", "netmap-asof muted"));
  card.append(header, hubNetwork.panels.list, hubNetwork.panels.map);
  $("hub-cards").before(card); // never in #hub-cards, whose children are all hub cards
  paintNetworkTabs();
  return card;
}

// What the map draws: the hubs on it, each joined one below the one it is joined to (js/netmap-layout.js's panel), then
// the hubs with nothing linked (arakasi1/sm-elite#272), then the repeaters in no hub that this page follows.
function hubNetworkHubs() {
  return hubNetworkPanelOf(hubNetwork.hubs);
}

// Fork feature (idle hubs on the one map, arakasi1/sm-elite#272): the same for the map-only page without `hub=` (Pop out),
// which has no Network card: every hub the node choice keeps, in config order, as on the card's map, so the two agree.
function hubNetworkPanel() {
  return hubNetworkPanelOf(hubNetworkIds());
}

// The panel of these hubs (js/netmap-layout.js): the joins that count between them (js/hub-panels.js), and as `loose` the
// repeaters and bridges the node choice keeps, which also puts the hubs with nothing linked last.
function hubNetworkPanelOf(hubs) {
  return { hubs, joins: hubPanelJoins(hubs), loose: hubNetworkLoose() };
}

// The hubs the node choice keeps, in config order, idle or not: those the map has a band for.
function hubNetworkIds() {
  return state.selected.filter((id) => networkRole(id) === "hub").sort(compareNodes);
}

// The repeaters and bridges the node choice keeps: those of them in no hub on the map are in its last band, as they
// were in the standalone section. Another is on the map only while it is in one of its hubs.
function hubNetworkLoose() {
  return new Set(state.selected.filter(isRepeaterOrBridge));
}

// Look again at which hubs the page has: the card shows while it has a hub or a repeater, and the map draws them. Called
// for each hub's snapshot, a join's coming or going, each repeater's snapshot and each node choice.
function hubNetworkSync() {
  if (!hubTabsOn()) return;
  const hubs = hubNetworkIds();
  const loose = [...hubNetworkLoose()];
  const shown = hubs.length > 0 || loose.length > 0;
  if (!hubNetwork.card && !shown) return;
  hubNetworkCard();
  const sign = `${hubs.join(",")}|${loose.join(",")}`; // a repeater the node choice drops leaves the last band at once
  if (sign !== hubNetwork.sign) {
    hubNetwork.sign = sign;
    hubNetwork.hubs = hubs;
    hubNetwork.card.hidden = !shown;
    netmapSync();
    netmapDraw(hubNetwork.map); // not still: the bands below one that comes or goes slide to their places
  }
  paintNetworkList(); // arakasi1/sm-elite#273: a join that came or went moves a hub's part, as it does its band
}

// ---- List (arakasi1/sm-elite#273) ----

// "Not on a hub": a heading and the cards of the repeaters in no hub on the page (js/repeater-sections.js fills it). It
// shows while it has one.
function hubLooseList() {
  const loose = netmapEl("section", "network-loose");
  loose.id = "network-loose";
  loose.hidden = true;
  const title = netmapEl("h3", "network-loose-title", "Not on a hub");
  title.id = "network-loose-title";
  loose.setAttribute("aria-labelledby", title.id);
  loose.append(title, netmapEl("div", "rcard-row"));
  return loose;
}

// The hubs in the map's order: config order, each joined hub below the one it is joined to (js/netmap-layout.js's
// netmapPanelOrder, with the joins js/hub-panels.js counts), then those with nothing linked, as the map has their bands.
// List goes by the hubs' snapshots, since the map's message stops while no map is on the screen.
function hubListOrder() {
  const ids = hubNetwork.hubs.filter((id) => hubTabs.has(id));
  const order = new Map(ids.map((id, index) => [id, index]));
  const sorted = netmapPanelOrder({ hubs: ids, joins: hubPanelJoins(ids) }, ids.map((id) => ({ id })), order).map(({ id }) => id);
  // A hub with nothing linked that holds a bridge it keeps out has its full band (js/bridge-card.js), so it is not idle.
  const active = (id) => hubTabs.get(id).linked || Object.keys(state.network?.bridges || {}).some((bridge) => bridgeOutOf(bridge) === id);
  return [...sorted.filter(active), ...sorted.filter((id) => !active(id))];
}

// Put List's parts in the map's order, then "Not on a hub". Parts already in that order stay where they are; a part that
// moves keeps its element, so a menu open in it stays open, and the focus goes back to where it was.
function paintNetworkList() {
  const host = hubNetwork.panels.list;
  if (!host) return;
  const want = [...hubListOrder().map((id) => hubTabs.get(id).panels.list), hubNetwork.loose];
  const focus = document.activeElement;
  let next = null;
  for (const part of want.reverse()) {
    if (part.parentElement !== host || part.nextElementSibling !== next) host.insertBefore(part, next);
    next = part;
  }
  if (focus && focus !== document.activeElement && host.contains(focus)) focus.focus({ preventScroll: true });
}

// Show the tab the card is on. Its map may have gone or come, which js/netmap-watch.js looks at, and the timers follow.
function paintNetworkTabs() {
  // Fork feature (map while talking, arakasi1/sm-elite#261): the map's buttons, out of sight but keeping their room on List.
  hubNetwork.tools.classList.toggle("off", hubNetwork.tab !== "map");
  for (const name of Object.keys(HUB_TABS)) {
    const on = name === hubNetwork.tab;
    hubNetwork.buttons[name].setAttribute("aria-selected", String(on));
    hubNetwork.buttons[name].tabIndex = on ? 0 : -1;
    hubNetwork.panels[name].hidden = !on;
  }
  if (hubNetwork.tab === "list") hubNetwork.panels.list.querySelectorAll(".hub-conns").forEach(alignWho); // they can't be measured while hidden
  netmapSync();
  netmapDraw(hubNetwork.map, true);
}

function pickHubTab(name) {
  localStorage.setItem(NETWORK_TAB_KEY, name); // Fork feature (one Map/List switch, arakasi1/sm-elite#273)
  if (name === hubNetwork.tab) return;
  hubNetwork.tab = name;
  paintNetworkTabs();
}

// The arrow keys go round the tabs, Home and End to the first and last, and each opens the tab it lands on.
function hubTabKey(event) {
  if (event.ctrlKey || event.altKey || event.metaKey || event.shiftKey) return;
  const names = Object.keys(HUB_TABS);
  const at = names.indexOf(hubNetwork.tab);
  const to = { ArrowLeft: at - 1, ArrowRight: at + 1, Home: 0, End: names.length - 1 }[event.key];
  if (to === undefined) return;
  event.preventDefault();
  const name = names[(to + names.length) % names.length];
  pickHubTab(name);
  hubNetwork.buttons[name].focus();
}

// The map's footer: its key, of what the map shows (js/netmap-key.js).
function hubMapFoot() {
  const foot = netmapEl("footer", "hub-map-foot");
  foot.append(netmapKey(true));
  return foot;
}

// The map's own buttons, in the card's header: the filters and Pop out of the whole map (js/netmap-only.js).
function hubMapTools() {
  const tools = netmapEl("div", "hub-map-tools");
  tools.append(netmapFilters(), netmapPopOutButton());
  return tools;
}

// A card about to leave the page: its part of List goes too.
function dropHubTabs(card) {
  const tabs = hubTabs.get(card.dataset.hub);
  if (!tabs) return;
  hubTabs.delete(card.dataset.hub);
  hubTabsQuiet(tabs.panels.list);
  tabs.panels.list.remove();
  hubNetworkSync();
}

// ---- Who keys up ----

// Who has just keyed up, for screen readers, since these cards have no "On the air" line: one region, out of sight, for
// all the cards, with no timers to count in it, and each talker once though joined hubs both have them. It
// gets only the talkers that weren't on any card at the last look, and is emptied when one stops, so the same one is read
// out again at their next key-up.
const hubAir = { region: null, on: new Set() };

function sayHubAir() {
  const origins = new Map([...$("hub-cards").querySelectorAll(":scope > .hub-card")]
    .flatMap((card) => networkLive.view?.on_air?.[card.dataset.hub] || []).map((origin) => [origin.node, origin]));
  const fresh = [...origins.values()].filter(({ node }) => !hubAir.on.has(node));
  const stopped = [...hubAir.on].some((node) => !origins.has(node));
  hubAir.on = new Set(origins.keys());
  if (!hubAir.region) {
    hubAir.region = netmapEl("p", "visually-hidden");
    hubAir.region.setAttribute("aria-live", "polite");
    $("hub-cards").before(hubAir.region);
  }
  if (!fresh.length && !stopped) return;
  hubAir.region.replaceChildren(...(fresh.length ? ["On the air: ", ...fresh.flatMap((origin, index) => [...(index ? [", "] : []), ...originParts(origin)])] : []));
}

// ---- The Network map items in the menus ----

// Whether the Network card is on the page and shows: it is hidden while the node choice keeps no hub and no repeater.
function hubNetworkShown() {
  return hubNetwork.card?.hidden === false;
}

// Whether the Network map has this node now: a hub on it, or a repeater in a hub on it or (arakasi1/sm-elite#272) one this
// page follows, which is in its hub's band or in the last.
function hubTabsFor(id) {
  if (!hubNetworkShown()) return false;
  if (networkRole(id) === "hub") return hubNetwork.hubs.includes(String(id));
  const hubs = state.network?.repeaters?.[id]?.hubs || [];
  return hubs.some((hub) => hubNetwork.hubs.includes(String(hub))) || state.selected.includes(String(id));
}

// A tile's or card's Network map item shows only while it leads somewhere, and a menu with nothing else in it goes too.
function paintMapItem(host) {
  const item = hubTabsOn() ? host.querySelector(".netmap-item") : null;
  if (!item) return;
  item.hidden = !hubTabsFor(item.dataset.node);
  const menu = item.closest("details");
  menu.hidden = [...menu.querySelectorAll(".menu-item")].every((other) => other.hidden);
  if (menu.hidden) menu.open = false;
}

// The item's click: the Network card's Map tab (kept, like a click on it), and the node on it.
function openHubMap(id) {
  if (!hubTabsFor(id)) return;
  pickHubTab("map");
  hubNetwork.buttons.map.focus({ preventScroll: true }); // the menu that had focus has closed
  hubNetwork.card.scrollIntoView({ block: "start", behavior: netmapStill() ? "auto" : "smooth" });
  netmapCenter(hubNetwork.map, id);
}
