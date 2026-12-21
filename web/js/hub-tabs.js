// Fork feature (network map, arakasi1/sm-elite#183): the List and Map tabs. With the network map on (network_map in
// [site]) and hubs on the page (hubTabsOn), the hubs with something linked share one card, "Network", whose Map tab is the
// one map of them all and whose List tab has each hub's table. The card's buttons and the day's counts are in the hub's box,
// on the map and at the top of its part of List (js/hub-box.js, arakasi1/sm-elite#211). A site without hubs, and the
// map-only page, have the Network map section instead (js/netmap.js). A hub with nothing linked is in the row below the
// maps (js/idle-hubs.js, arakasi1/sm-elite#214). With the map off no card changes.
//
// Fork feature (one Network map, arakasi1/sm-elite#271): one canvas, not a card and a map for each hub. Its bands are the
// linked hubs in config order, each joined hub below the one it is joined to (js/hub-panels.js keeps a join's grace), so a
// hub joining or leaving another, and a repeater moving from one hub to another, move within the map: nothing combines or
// splits. Each hub card stays in #hub-cards, hidden, so that all that finds a hub by its card still does; its table goes
// to the hub's part of the Network card's List, under its box and its repeaters' cards, in config order, and back to the
// card while nothing is linked. The tab is one choice for the card, kept in the browser as before (any hub on List: List).
//
// Fork feature (a slimmer panel, arakasi1/sm-elite#212): the card's header is its title and the tabs; under the map is its
// footer, the key. Fork feature (map while talking, arakasi1/sm-elite#261): the Linked nodes and App users filters and
// Pop out are the map's, in the header before the tabs while Map is open. Who keys up is read out to screen readers
// (sayHubAir), since no card has an "On the air" line.
//
// Loaded after the netmap files and before app.js, and uses their functions, network.js's (originParts, networkRole,
// networkLive, alignWho, insertInOrder) and app.js's (state, $, nodeName, compareNodes) only when called. network.js
// calls renderHubTabs and paintMapItem on each draw of a card or tile, and dropHubTabs for a card that goes; netmap.js
// calls openHubMap; js/hub-panels.js calls hubNetworkSync. css/hub-tabs.css styles it.

const HUB_LIST_KEY = "smelite-hub-list"; // the hubs on List, by number, with commas: with any, the Network card opens on List
const HUB_TABS = { map: "Map", list: "List" }; // Fork feature (a slimmer panel): in this order, as the header reads
// By hub, once it has had a link: its card, its part of List (panels.list) and whether anything is linked.
const hubTabs = new Map();
// The Network card (arakasi1/sm-elite#271): the card, its map, the tab it is on, its buttons and panels, and the hubs on
// it now, in config order: those with something linked.
const hubNetwork = { card: null, map: null, tab: "map", buttons: {}, panels: {}, hubs: [], sign: null };

// Whether the hub cards hold the maps, instead of the section.
function hubTabsOn() {
  return Boolean(state.boot?.network_map) && !netmapOnly && netmapAfterHubs();
}

function hubsOnList() {
  return new Set((localStorage.getItem(HUB_LIST_KEY) || "").split(",").filter(Boolean));
}

// After each draw of a card: its part of List comes with its first link and goes back with its last.
function renderHubTabs(card) {
  hubPanelsSync(); // Fork feature (joined hubs share one map, arakasi1/sm-elite#213): js/hub-panels.js
  if (!hubTabsOn()) return;
  const linked = !card.classList.contains("hub-empty");
  const tabs = hubTabs.get(card.dataset.hub) || (linked ? buildHubTabs(card) : null);
  if (tabs && tabs.linked !== linked) {
    tabs.linked = linked;
    paintHubTabs(tabs);
    for (const item of $("network").querySelectorAll(".tile")) paintMapItem(item); // a repeater's goes by its hub's
  }
  paintMapItem(card);
  sayHubAir();
}

// A hub's part of List: its box, its repeaters' cards (js/repeater-sections.js) and its table.
function buildHubTabs(card) {
  const hub = card.dataset.hub;
  hubNetworkCard();
  const part = netmapEl("div", "hub-panel-list");
  part.dataset.part = hub; // not data-hub, which is a hub card's (pruneNetwork)
  const table = hubParts(card).conns; // js/hub-panels.js
  table.before(part);
  part.append(table);
  const tabs = { card, hub, linked: false, panels: { list: part } };
  hubTabs.set(hub, tabs);
  return tabs;
}

// A hub's part goes to the Network card's List while something is linked, and back to its hidden card while not.
function paintHubTabs(tabs) {
  const part = tabs.panels.list;
  if (tabs.linked && part.parentElement !== hubNetwork.panels.list) insertInOrder(hubNetwork.panels.list, part, tabs.hub, "part"); // js/network.js
  else if (!tabs.linked && part.parentElement !== tabs.card) {
    hubTabsQuiet(part);
    tabs.card.append(part);
  }
  placeHubBox(tabs); // Fork feature (stats and buttons in the hub box, arakasi1/sm-elite#211): js/hub-box.js
  if (tabs.linked && hubNetwork.tab === "list") part.querySelectorAll(".hub-conns").forEach(alignWho);
  hubNetworkSync();
}

// What goes out of sight closes its menus and answers Cancel to a question open in it.
function hubTabsQuiet(host) {
  host.querySelectorAll(".verb-ask").forEach((ask) => ask.dispatchEvent(new Event("cancel")));
  host.querySelectorAll("details[open]").forEach((menu) => { menu.open = false; });
}

// ---- The Network card (arakasi1/sm-elite#271) ----

// Built once, with the page's first hub card, before the hub cards: its title, the map's buttons and the tabs, then List
// and Map.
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
  strip.addEventListener("keydown", hubTabKey);
  // Fork feature (map while talking, arakasi1/sm-elite#261): the map's buttons before the tabs, the two ending the row as one.
  hubNetwork.tools = hubMapTools();
  const end = netmapEl("div", "hub-head-end");
  end.append(hubNetwork.tools, strip);
  header.append(title, end);
  hubNetwork.tab = hubsOnList().size ? "list" : "map";
  const on = () => hubNetwork.hubs.length > 0;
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

// What the map draws: the hubs on it, each joined one below the one it is joined to (js/netmap-layout.js's panel), and
// not the repeaters in no hub, which have their section (js/repeater-sections.js).
function hubNetworkHubs() {
  return { hubs: hubNetwork.hubs, joins: hubPanelJoins(hubNetwork.hubs), loose: false }; // js/hub-panels.js
}

// Look again at which hubs have something linked: the card shows while any does, and the map draws them.
function hubNetworkSync() {
  if (!hubNetwork.card) return;
  // A hub the node choice leaves out has no card, so no part (dropHubTabs).
  const hubs = [...hubTabs.values()].filter((tabs) => tabs.linked).map((tabs) => tabs.hub).sort(compareNodes);
  const sign = hubs.join(",");
  if (sign === hubNetwork.sign) return;
  hubNetwork.sign = sign;
  hubNetwork.hubs = hubs;
  hubNetwork.card.hidden = !hubs.length;
  netmapSync();
  netmapDraw(hubNetwork.map); // not still: the bands below one that comes or goes slide to their places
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
  if (name === "list") localStorage.setItem(HUB_LIST_KEY, state.selected.filter((id) => networkRole(id) === "hub").join(","));
  else localStorage.removeItem(HUB_LIST_KEY);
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

// Whether the Network map has this node now: a hub on it, or a repeater in a hub on it.
function hubTabsFor(id) {
  const hubs = networkRole(id) === "hub" ? [id] : state.network?.repeaters?.[id]?.hubs || [];
  return hubs.some((hub) => hubNetwork.hubs.includes(String(hub)));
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
