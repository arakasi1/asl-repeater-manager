// Fork feature (network map, arakasi1/sm-elite#183): the List and Map tabs on each hub card. With the network map on
// (network_map in [site]), a card with something linked has its table on one tab and that hub's own map on the other:
// the hub first, then every hub joined to it. Map opens first, and the browser keeps each hub's choice. The card's buttons
// and the day's counts are in the hub's box, on the map and at the top of List (js/hub-box.js, arakasi1/sm-elite#211).
// A site with hubs has these maps in place of the Network map section (js/netmap.js), which a site without hubs, and the
// map-only page, still have. A card with nothing linked has no tabs, and is hidden: the hub is in the row below the maps
// (js/idle-hubs.js, arakasi1/sm-elite#214). With the map off no card changes.
//
// Fork feature (a slimmer panel, arakasi1/sm-elite#212): the card's header is its title, its ⚠, the "Next:" line and the
// tabs; under the map is its footer, the key. Fork feature (map while talking, arakasi1/sm-elite#261): the Linked nodes
// and App users filters and Pop out are the map's, in the header before the tabs while Map is open. The "N connected"
// count and the "On the air" line are gone from these cards, since the map shows both; who keys up is still read out to
// screen readers (sayHubAir).
//
// Fork feature (joined hubs share one map, arakasi1/sm-elite#213): joined hubs share the tabs and the map of the first of
// them in config order, whose card is then their panel; the others' cards hide (js/hub-panels.js).
//
// Loaded after the netmap files and before app.js, and uses their functions, network.js's (originParts, networkRole,
// networkLive, alignWho) and app.js's (state, $, nodeName) only when called. network.js calls renderHubTabs and
// paintMapItem on each draw of a card or tile, and dropHubTabs for a card that goes; netmap.js calls openHubMap.
// css/hub-tabs.css styles it.

const HUB_LIST_KEY = "smelite-hub-list"; // the hubs whose card is on List, by number, with commas: any other is on Map
const HUB_TABS = { map: "Map", list: "List" }; // Fork feature (a slimmer panel): in this order, as the header reads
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
  hubPanelsSync(); // Fork feature (joined hubs share one map, arakasi1/sm-elite#213): js/hub-panels.js
  if (!hubTabsOn()) return;
  const linked = !card.classList.contains("hub-empty");
  const tabs = hubTabs.get(card.dataset.hub) || (linked ? buildHubTabs(card) : null);
  if (tabs && tabs.linked !== linked) {
    tabs.linked = linked;
    paintHubTabs(tabs);
    for (const item of $("network").querySelectorAll(".tile")) paintMapItem(item); // a repeater's goes by its hub's card
  }
  paintMapItem(card);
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
  tabs.strip = strip;
  // Fork feature (map while talking, arakasi1/sm-elite#261): the map's buttons before the tabs, the two ending the row as one.
  tabs.tools = hubMapTools(hub);
  const end = netmapEl("div", "hub-head-end");
  end.append(tabs.tools, strip);
  card.querySelector(":scope > header").append(end);
  const table = card.querySelector(".hub-conns");
  table.before(tabs.panels.list, tabs.panels.map);
  tabs.panels.list.append(table);
  // Fork feature (joined hubs share one map, arakasi1/sm-elite#213): a hub in another's panel has no map of its own, and
  // the map of one at the head of a panel draws all its hubs (js/hub-panels.js).
  const leads = () => tabs.linked && hubPanelLead(hub) === hub;
  tabs.map = netmapCreate({
    panel: card, hub, shown: () => leads() && tabs.tab === "map", here: leads, around: netmapAround, hubs: () => hubPanelHubs(hub),
    cards: true, // Fork feature (full repeater cards on the map, arakasi1/sm-elite#209): js/netmap-cards.js
  });
  tabs.panels.map.append(tabs.map.stage, hubMapFoot(), netmapEl("p", "netmap-asof muted"));
  hubTabs.set(hub, tabs);
  return tabs;
}

// Show the tab a card is on. Its map may have gone or come, which js/netmap-watch.js looks at, and the timers follow.
function paintHubTabs(tabs) {
  const joined = hubPanelLead(tabs.hub) !== tabs.hub; // Fork feature (joined hubs): its List part is in that panel's
  tabs.strip.hidden = !tabs.linked;
  // Fork feature (map while talking, arakasi1/sm-elite#261): the map's buttons, out of sight but keeping their room on List.
  tabs.tools.hidden = joined || !tabs.linked;
  tabs.tools.classList.toggle("off", tabs.tab !== "map");
  for (const name of Object.keys(HUB_TABS)) {
    const on = name === tabs.tab;
    tabs.buttons[name].setAttribute("aria-selected", String(on));
    tabs.buttons[name].tabIndex = on ? 0 : -1;
    tabs.panels[name].hidden = joined ? name !== "list" : !on || !tabs.linked;
  }
  placeHubBox(tabs); // Fork feature (stats and buttons in the hub box, arakasi1/sm-elite#211): js/hub-box.js
  tabs.panels.list.querySelectorAll(".hub-conns").forEach(alignWho); // they can't be measured while hidden
  netmapSync();
  netmapDraw(tabs.map, true);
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

// The map's footer: its key, of what the map shows (js/netmap-key.js).
function hubMapFoot() {
  const foot = netmapEl("footer", "hub-map-foot");
  foot.append(netmapKey(true));
  return foot;
}

// The map's own buttons, in the card's header: the filters and Pop out (js/netmap-only.js).
function hubMapTools(hub) {
  const tools = netmapEl("div", "hub-map-tools");
  tools.append(netmapFilters(), netmapPopOutButton(hub));
  return tools;
}

// A card about to leave the page: its map goes too, so that it counts as open no longer.
function dropHubTabs(card) {
  const tabs = hubTabs.get(card.dataset.hub);
  if (!tabs) return;
  hubTabs.delete(card.dataset.hub);
  netmapRemove(tabs.map);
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

// The tabs of the hub whose map has this node, if its card has them now: a hub's own, or those of the hub a repeater is in.
function hubTabsFor(id) {
  const hubs = networkRole(id) === "hub" ? [id] : state.network?.repeaters?.[id]?.hubs || [];
  return hubs.map((hub) => hubTabs.get(hubPanelLead(hub))).find((tabs) => tabs?.linked) || null; // js/hub-panels.js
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
