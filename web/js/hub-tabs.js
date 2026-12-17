// Fork feature (network map, arakasi1/sm-elite#183): the List and Map tabs on each hub card. With the network map on
// (network_map in [site]), a card with something linked has its table on one tab and that hub's own map on the other:
// the hub first, then every hub joined to it. Map opens first, and the browser keeps each hub's choice. What the card
// says above the tabs (its buttons, the "on the air" line, the next scheduled link, the day's counts) is there on both.
// A site with hubs has these maps in place of the Network map section (js/netmap.js), which a site without hubs, and the
// map-only page, still have. A card with nothing linked stays short, with no tabs; with the map off no card changes.
//
// The card's "on the air" line gets each talker's timer (js/netmap-timer.js). When the key-up started, and the node's
// time-out, come only with the map's message, which the server sends while a map is open on the page: so the timers show
// on every card, on either tab, while any card is on Map, and on none when all are on List.
//
// Loaded after the netmap files and before app.js, and uses their functions, network.js's (originParts, renderOnAir,
// networkRole, networkLive, alignWho) and app.js's (state, $, nodeName) only when called. network.js calls renderHubTabs
// and paintMapItem on each draw of a card or tile, hubAirTimer for each talker, and dropHubTabs for a card that goes;
// netmap.js calls openHubMap and paintHubAir. css/hub-tabs.css styles it.

const HUB_LIST_KEY = "smelite-hub-list"; // the hubs whose card is on List, by number, with commas: any other is on Map
const HUB_TABS = { list: "List", map: "Map" };
// By hub, once its card has had tabs: the card, its map (netmapCreate's), the parts below, the tab it is on, and
// whether anything is linked, so the tabs show.
const hubTabs = new Map();

// Whether the hub cards hold the maps, instead of the section.
function hubTabsOn() {
  return Boolean(state.boot?.network_map) && !netmapOnly && netmapAfterHubs();
}

function hubsOnList() {
  return new Set((localStorage.getItem(HUB_LIST_KEY) || "").split(",").filter(Boolean));
}

// After each draw of a card: its tabs come with its first link and go with its last.
function renderHubTabs(card) {
  if (!hubTabsOn()) return;
  const linked = !card.classList.contains("hub-empty");
  const tabs = hubTabs.get(card.dataset.hub) || (linked ? buildHubTabs(card) : null);
  if (tabs && tabs.linked !== linked) {
    tabs.linked = linked;
    paintHubTabs(tabs);
    for (const item of $("network").querySelectorAll(".tile")) paintMapItem(item); // a repeater's goes by its hub's card
  }
  paintMapItem(card);
  netmapTick(); // the card's line was just written again
  sayHubAir();
}

function buildHubTabs(card) {
  const hub = card.dataset.hub;
  const tabs = { card, hub, tab: hubsOnList().has(hub) ? "list" : "map", linked: false, buttons: {}, panels: {} };
  const strip = netmapEl("div", "hub-tablist");
  strip.setAttribute("role", "tablist");
  strip.setAttribute("aria-label", `${nodeName(hub)}, list or map`);
  for (const [name, label] of Object.entries(HUB_TABS)) {
    const button = netmapEl("button", "hub-tab", label);
    const panel = netmapEl("div", `hub-panel-${name}`);
    button.type = "button";
    button.id = `hub-tab-${hub}-${name}`;
    panel.id = `hub-panel-${hub}-${name}`;
    button.setAttribute("role", "tab");
    button.setAttribute("aria-controls", panel.id);
    panel.setAttribute("role", "tabpanel");
    panel.setAttribute("aria-labelledby", button.id);
    button.addEventListener("click", () => pickHubTab(tabs, name));
    tabs.buttons[name] = button;
    tabs.panels[name] = panel;
    strip.append(button);
  }
  strip.addEventListener("keydown", (event) => hubTabKey(tabs, event));
  tabs.tools = netmapEl("div", "hub-map-tools");
  tabs.tools.append(netmapFilters(), hubKeyMenu(), netmapPopOutButton()); // Pop out: js/netmap-only.js
  tabs.bar = netmapEl("div", "hub-tabbar");
  tabs.bar.append(strip, tabs.tools);
  const table = card.querySelector(".hub-conns");
  table.before(tabs.bar, tabs.panels.list, tabs.panels.map);
  tabs.panels.list.append(table);
  tabs.map = netmapCreate({ panel: card, hub, shown: () => tabs.linked && tabs.tab === "map", around: hubMapAround });
  tabs.map.selected = hub;
  const info = netmapEl("section", "netmap-info");
  info.setAttribute("aria-label", "Selected node");
  tabs.panels.map.append(tabs.map.stage, netmapEl("p", "netmap-asof muted"), info);
  hubTabs.set(hub, tabs);
  return tabs;
}

// Show the tab a card is on. Whether its map shows may have changed, so the server is told and the timers follow.
function paintHubTabs(tabs) {
  tabs.bar.hidden = !tabs.linked;
  tabs.tools.hidden = tabs.tab !== "map";
  for (const name of Object.keys(HUB_TABS)) {
    const on = name === tabs.tab;
    tabs.buttons[name].setAttribute("aria-selected", String(on));
    tabs.buttons[name].tabIndex = on ? 0 : -1;
    tabs.panels[name].hidden = !on || !tabs.linked;
  }
  alignWho(tabs.card.querySelector(".hub-conns")); // it can't be measured while it is hidden
  netmapSync();
  netmapDraw(tabs.map, true);
  paintHubAir();
}

function pickHubTab(tabs, name) {
  const lists = hubsOnList();
  if (name === "list") lists.add(tabs.hub);
  else lists.delete(tabs.hub);
  if (lists.size) localStorage.setItem(HUB_LIST_KEY, [...lists].join(","));
  else localStorage.removeItem(HUB_LIST_KEY);
  if (name === tabs.tab) return;
  tabs.tab = name;
  paintHubTabs(tabs);
}

// The arrow keys go round the tabs, Home and End to the first and last, and each opens the tab it lands on.
function hubTabKey(tabs, event) {
  if (event.ctrlKey || event.altKey || event.metaKey || event.shiftKey) return;
  const names = Object.keys(HUB_TABS);
  const at = names.indexOf(tabs.tab);
  const to = { ArrowLeft: at - 1, ArrowRight: at + 1, Home: 0, End: names.length - 1 }[event.key];
  if (to === undefined) return;
  event.preventDefault();
  const name = names[(to + names.length) % names.length];
  pickHubTab(tabs, name);
  tabs.buttons[name].focus();
}

// The key, behind a button so that it isn't repeated under every hub's map. A menu: app.js closes it on a click outside
// and js/popups.js on Escape.
function hubKeyMenu() {
  const menu = netmapEl("details", "menu hub-map-key");
  const summary = netmapEl("summary", "", "Key");
  summary.title = "What the marks on the map mean";
  const panel = netmapEl("div", "menu-panel");
  panel.append(netmapKey());
  menu.append(summary, panel);
  menu.addEventListener("toggle", () => {
    if (!menu.open) return;
    // The panel hangs left from its button; near the left edge (a phone) slide it back on screen.
    panel.style.right = "";
    const left = panel.getBoundingClientRect().left;
    if (left < 8) panel.style.right = `${left - 8}px`;
  });
  return menu;
}

// What a card shows around its map, after each draw: the age of AllStarLink's stats, and the details. Who is talking is
// in the card's own line.
function hubMapAround(map, { data, layout, talkers }) {
  map.panel.classList.toggle("netmap-phone", map.phone);
  netmapFarLine(map, data, layout);
  netmapInfo(map, { ...data, nodes: netmapState.data.nodes, links: netmapState.data.links }, talkers);
}

// A card about to leave the page: its map goes too, or the server would go on being told that it is open.
function dropHubTabs(card) {
  const tabs = hubTabs.get(card.dataset.hub);
  if (!tabs) return;
  hubTabs.delete(card.dataset.hub);
  netmapRemove(tabs.map);
}

// ---- The line above the tabs ----

// A talker's timer on a card's "on the air" line; none while no map is open, when the last message is old.
function hubAirTimer(id) {
  const data = netmapState.data;
  if (!data || !hubTabsOn() || !netmapShown().length) return [];
  const tx = netmapTimed(data, data.nodes).find((node) => node.id === id)?.tx;
  return tx ? [" ", netmapTxLine(tx)] : [];
}

// Every card's line again, for a new map message or a map that opened or closed.
function paintHubAir() {
  if (!hubTabsOn()) return;
  for (const card of $("hub-cards").children) {
    renderOnAir(card.querySelector(".on-air"), networkLive.view?.on_air?.[card.dataset.hub] || []);
  }
  netmapTick();
}

// Who has just keyed up, for screen readers. The cards' own lines can't be live regions: each snapshot writes them again,
// their timers count, and joined hubs have the same talker on each. So there is one, out of sight, for all the cards. It
// gets only the talkers that weren't on any card at the last look, and is emptied when one stops, so the same one is read
// out again at their next key-up.
const hubAir = { region: null, on: new Set() };

function sayHubAir() {
  const origins = new Map([...$("hub-cards").children]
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

// The tabs of the hub whose map has this node, if its card has them now: a hub's own, or those of the hub a repeater is in.
function hubTabsFor(id) {
  const hubs = networkRole(id) === "hub" ? [id] : state.network?.repeaters?.[id]?.hubs || [];
  return hubs.map((hub) => hubTabs.get(hub)).find((tabs) => tabs?.linked) || null;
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

// The item's click: that hub's Map tab (kept, like a click on it), and the node on it.
function openHubMap(id) {
  const tabs = hubTabsFor(id);
  if (!tabs) return;
  pickHubTab(tabs, "map");
  tabs.buttons.map.focus({ preventScroll: true }); // the menu that had focus has closed
  tabs.card.scrollIntoView({ block: "start", behavior: netmapStill() ? "auto" : "smooth" });
  netmapCenter(tabs.map, id);
}
