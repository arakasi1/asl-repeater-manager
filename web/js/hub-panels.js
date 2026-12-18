// Fork feature (joined hubs share one map, arakasi1/sm-elite#213): on a site whose maps are the main view (hubTabsOn),
// hubs joined to each other, directly or through another, share one panel. A panel is the card of its first hub in
// config order, titled "Hub + Event 1", with one pair of tabs and one map that draws all its hubs. Each hub keeps its own
// parts there: its ⚠ after its name in the title, its "Next:" line (which then names it), and on List its box, its
// repeaters' cards and its table, one hub under the other. The other hubs' cards stay in #hub-cards, hidden, and get
// their parts back when the panel splits. A hub alone is a panel of one, and its card is as it was.
//
// Panels combine once a join is established, never while it is connecting, and split 5 seconds after it drops unless it
// is up again by then; meanwhile the map keeps the join's bracket as it was, so a short drop doesn't move it. The groups
// come from the hubs' snapshots, since the map's message stops while no map is on the screen. Only hubs the node choice
// keeps count: one it leaves out is in no panel and on no map, and its repeaters are standalone (js/repeater-sections.js).
// The map-only page groups the same way for its `hub=`, so Pop out shows the panel's hubs.
//
//   hubGroups(now)      the groups now: arrays of hub ids in config order, from the snapshots and the joins in grace.
//   hubJoined(id)       whether a hub is grouped with others, so is linked though it has no link of its own left (a join
//                       in its grace). Ask it before calling a hub empty.
//   hubPanelLead(id)    the first hub of the panel a hub is in: itself when alone.
//   hubPanelHubs(id)    what a map drawn for that hub draws: its panel's hubs and the joins between them.
//   hubPanelShared(id)  whether its panel has other hubs.
//   hubParts(card)      a hub card's own name, ⚠, "Next:" line and table, wherever they are now.
//   hubPanelsSync(now)  look again, and combine or split what changed. renderHubTabs calls it for each hub's snapshot,
//                       pruneNetwork for a new node choice, and a timer when a grace runs out.
//
// Parts are moved, never rebuilt, so a question or a menu open in one survives; the hidden card's own map closes what was
// open on it. Loaded after hub-tabs.js and before app.js; uses its functions, network.js's, the netmap files' and
// app.js's (state, compareNodes, renderSnapshot) only when called. css/hub-tabs.css styles it.

const HUB_SPLIT_AFTER = 5000; // ms a dropped join keeps its hubs in one panel
// down: when each join in grace was first seen down, by its key. counted: the joins that group hubs now. lead: by hub, the
// first hub of its panel, as the page has them. panels: by first hub, its hubs. away: by hub, the tabs of each hub whose
// parts are in another's panel, kept here since a card the node choice drops loses its tabs first. sign: what was last
// put on the page.
const hubPanels = {
  down: new Map(), counted: new Set(), lead: new Map(), panels: new Map(), away: new Map(), sign: "", timer: 0, busy: false,
};

function hubJoinKey(a, b) {
  return [String(a), String(b)].sort().join(" ");
}

// ---- The groups ----

// The joins between these hubs that are up: each end the page has a snapshot of lists it as established. One end polled
// before the other only holds a new join back until the other's poll.
function hubJoinsUp(hubs) {
  const ours = new Set(hubs);
  const read = hubs.filter((id) => state.nodes.get(id)?.online);
  const up = (id, other) => state.nodes.get(id).conns?.some((conn) => String(conn.node) === other
    && String(conn.state || "").toUpperCase() === "ESTABLISHED");
  const joins = new Set();
  for (const id of read) {
    for (const conn of state.nodes.get(id).conns || []) {
      const other = String(conn.node);
      if (other === id || !ours.has(other)) continue;
      if (up(id, other) && (!read.includes(other) || up(other, id))) joins.add(hubJoinKey(id, other));
    }
  }
  return joins;
}

// The joins that count: those up, and those that were counted and dropped less than HUB_SPLIT_AFTER before `now`, between
// hubs still on the page. `down` holds when each of those was first seen down, and gives the new one.
function hubJoinsCounted(hubs, up, before, down, now) {
  const ours = new Set(hubs);
  const counted = new Set(up);
  const still = new Map();
  for (const key of before) {
    if (up.has(key) || !key.split(" ").every((id) => ours.has(id))) continue;
    const since = down.get(key) ?? now;
    if (now - since >= HUB_SPLIT_AFTER) continue;
    counted.add(key);
    still.set(key, since);
  }
  return { counted, down: still };
}

// The hubs, in groups joined by these joins: each group in config order, the groups in the order of their first hubs.
function hubGroupsOf(hubs, counted) {
  const group = new Map(hubs.map((id) => [id, [id]]));
  for (const key of counted) {
    const [one, two] = key.split(" ").map((id) => group.get(id));
    if (!one || !two || one === two) continue;
    one.push(...two);
    for (const id of two) group.set(id, one);
  }
  return [...new Set(group.values())].map((ids) => ids.sort(compareNodes)).sort((a, b) => compareNodes(a[0], b[0]));
}

function hubGroups(now = Date.now()) {
  const hubs = state.selected.filter((id) => networkRole(id) === "hub").sort(compareNodes);
  const { counted, down } = hubJoinsCounted(hubs, hubJoinsUp(hubs), hubPanels.counted, hubPanels.down, now);
  hubPanels.counted = counted;
  hubPanels.down = down;
  return hubGroupsOf(hubs, counted);
}

function hubJoined(id) {
  return hubTabsOn() && (hubGroups().find((group) => group.includes(String(id)))?.length || 0) > 1;
}

function hubPanelLead(id) {
  return hubPanels.lead.get(String(id)) || String(id);
}

function hubPanelShared(id) {
  return (hubPanels.panels.get(hubPanelLead(id))?.length || 0) > 1;
}

// The page's panel on a site with the maps; on the map-only page, the group as it is now, with its `hub=` first.
function hubPanelHubs(id) {
  const group = hubTabsOn() ? hubPanels.panels.get(String(id)) : hubGroups().find((ids) => ids.includes(String(id)));
  const hubs = [String(id), ...(group || []).filter((other) => other !== String(id))];
  const inside = new Set(hubs);
  const joins = [...hubPanels.counted].map((key) => key.split(" "))
    .filter((ends) => ends.every((end) => inside.has(end))).map(([a, b]) => ({ a, b }));
  return { hubs, joins };
}

// A panel's map draws a join in its grace as it was last drawn, so its brackets and bands hold still.
function hubPanelData(map, data) {
  if (!map.hubs) return data;
  const seen = map.joinsSeen || (map.joinsSeen = new Map());
  const there = new Set();
  for (const link of data.links) {
    if (networkRole(link.a) !== "hub" || networkRole(link.b) !== "hub") continue;
    there.add(hubJoinKey(link.a, link.b));
    seen.set(hubJoinKey(link.a, link.b), link);
  }
  const held = map.hubs().joins.map(({ a, b }) => hubJoinKey(a, b)).filter((key) => !there.has(key) && seen.has(key));
  return held.length ? { ...data, links: [...data.links, ...held.map((key) => seen.get(key))] } : data;
}

// ---- On the page ----

function hubParts(card) {
  return card.hubParts || (card.hubParts = {
    name: card.querySelector(":scope > header > .hub-name"), flag: card.querySelector(":scope > header > .schedule-flag"),
    next: card.querySelector(":scope > .hub-next"), conns: card.querySelector(".hub-conns"),
  });
}

// `now` is the time to judge the graces by: the clock's, but a check can give its own.
function hubPanelsSync(now = Date.now()) {
  if (!state.boot?.network_map || hubPanels.busy) return;
  // A hub with no snapshot yet has no card: it joins its panel with its first one.
  const groups = hubGroups(now).map((group) => (hubTabsOn() ? group.filter((id) => hubCard(id)) : group)).filter((group) => group.length);
  clearTimeout(hubPanels.timer);
  const left = [...hubPanels.down.values()].map((since) => since + HUB_SPLIT_AFTER - now);
  if (left.length) hubPanels.timer = setTimeout(hubPanelsSync, Math.max(0, Math.min(...left)) + 20);
  const sign = JSON.stringify([groups, [...hubPanels.counted].sort()]);
  if (sign === hubPanels.sign) return;
  hubPanels.sign = sign;
  if (!hubTabsOn()) {
    netmapDrawAll(); // the map-only page: its map draws its hub's group
    return;
  }
  hubPanels.busy = true;
  // A part moved to another panel loses the focus with the move, though it is the same element: give it back, so a
  // keyboard user's place (a menu, a question's Yes) survives a combine or split.
  const focused = document.activeElement;
  const hub = hubPanelFocusHub(focused);
  try {
    // A hub that joined a panel or left one is linked or empty by that: its card is drawn again.
    for (const id of hubPanelsApply(groups)) if (state.nodes.has(id)) renderSnapshot(state.nodes.get(id));
  } finally {
    hubPanels.busy = false;
  }
  if (focused && focused !== document.body && focused !== document.activeElement && focused.isConnected
    && focused.getClientRects().length) focused.focus({ preventScroll: true });
  if (hub) hubPanelRefocus(hub, focused);
}

// The hub a focused element on a map or in a hub's box is about: its box's, or its band's.
function hubPanelFocusHub(element) {
  if (!element || element === document.body) return "";
  const box = element.closest(".hub-box[data-hub-box]");
  if (box) return box.dataset.hubBox;
  const node = netmapDetails.box?.contains(element) ? netmapDetails.element : element; // js/netmap-details.js
  return node?.closest?.(".netmap-stage [data-band]")?.dataset.band || "";
}

// What a combine or split closed on a map (a question, a menu, the details) took the focus with it, now or as the maps
// draw again: it goes to that hub's box where it is now, its ⋯ or Add, or the box itself, rather than to the page.
// Watched for a few frames, and only while nobody has put the focus anywhere else.
function hubPanelRefocus(hub, focused, frames = 10) {
  const now = document.activeElement;
  if (now && now !== document.body && (now !== focused || !frames)) return;
  if (!now || now === document.body) {
    const box = hubBoxes(hub).filter((item) => item.getClientRects().length && !item.closest("[inert]")) // js/hub-box.js
      .sort((a, b) => Number(b.dataset.where === "map") - Number(a.dataset.where === "map"))[0];
    const target = box && [box.querySelector(".hub-menu > summary"), box.querySelector(".hub-actions button"),
      box.tabIndex >= 0 ? box : null].find(Boolean);
    if (target) {
      netmapDetailsFocus(target); // js/netmap-details.js: without opening the box's details
      return;
    }
  }
  if (frames) requestAnimationFrame(() => hubPanelRefocus(hub, focused, frames - 1));
}

// Put each hub's parts in its panel. Returns the hubs that joined a panel of others or left one.
function hubPanelsApply(groups) {
  const before = hubPanels.lead;
  const shared = new Set([...hubPanels.panels.values()].filter((ids) => ids.length > 1).flat());
  const lead = new Map();
  const panels = new Map();
  for (const ids of groups) {
    for (const id of ids) lead.set(id, ids[0]);
    panels.set(ids[0], ids);
  }
  // Every part that moves goes home first, then to its new panel.
  for (const [id, was] of before) if (was !== id && lead.get(id) !== was) hubPanelHome(id);
  hubPanels.lead = lead;
  hubPanels.panels = panels;
  for (const [first, ids] of panels) hubPanelPaint(first, ids);
  const now = new Set([...panels.values()].filter((ids) => ids.length > 1).flat());
  return [...new Set([...shared, ...now])].filter((id) => shared.has(id) !== now.has(id));
}

// A hub's parts back on its own card, which shows again.
function hubPanelHome(id) {
  const tabs = hubPanels.away.get(id) || hubTabs.get(id);
  hubPanels.away.delete(id);
  const card = tabs?.card || hubCard(id);
  if (!card) return;
  const parts = hubParts(card);
  card.hidden = false;
  if (parts.flag.parentElement !== parts.name.parentElement) parts.name.after(parts.flag);
  if (parts.next.parentElement !== card) card.querySelector(":scope > header").after(parts.next);
  if (!tabs) return;
  const list = tabs.panels.list;
  list.setAttribute("role", "tabpanel");
  list.setAttribute("aria-labelledby", tabs.buttons.list.id);
  if (list.parentElement !== card) tabs.panels.map.before(list);
}

// A panel: its title names every hub, each with its ⚠; the "Next:" lines follow one another; the other hubs' List parts
// go under the first's, and their own cards hide. Then the tabs, the maps and the lines are painted again.
function hubPanelPaint(first, ids) {
  const card = hubCard(first);
  const parts = hubParts(card);
  const title = parts.name;
  title.querySelectorAll(":scope > .hub-also").forEach((also) => also.remove());
  const all = ids.length > 1 ? ids.map((id) => hubTabs.get(id) || buildHubTabs(hubCard(id))) : [hubTabs.get(first)].filter(Boolean);
  if (ids.length > 1) title.append(parts.flag);
  else if (parts.flag.parentElement !== title.parentElement) title.after(parts.flag);
  let next = parts.next;
  let list = parts.conns;
  for (const tabs of all.slice(1)) {
    const own = hubParts(tabs.card);
    hubPanels.away.set(tabs.hub, tabs);
    hubPanelQuiet(tabs);
    tabs.card.hidden = true;
    const also = netmapEl("span", "hub-also");
    also.append(" + ", ...labeled(tabs.hub, tabs.hub), own.flag);
    title.append(also);
    if (next.nextElementSibling !== own.next) next.after(own.next);
    next = own.next;
    const part = tabs.panels.list;
    part.removeAttribute("role");
    part.removeAttribute("aria-labelledby");
    if (list.nextElementSibling !== part) list.after(part);
    list = part;
  }
  if (all[0]) all[0].tab = hubsOnList().has(first) ? "list" : "map"; // the tab kept for the panel's first hub
  for (const id of ids) paintNextLink(hubCard(id)); // js/scheduled-links.js: each names its hub, or not
  all.forEach(paintHubTabs);
}

// A hub joining another's panel: its own map, now hidden, answers an open question Cancel and closes its menus.
function hubPanelQuiet(tabs) {
  if (tabs.card.hidden) return;
  tabs.map.stage.querySelectorAll(".verb-ask").forEach((ask) => ask.dispatchEvent(new Event("cancel")));
  tabs.map.stage.querySelectorAll("details[open]").forEach((menu) => { menu.open = false; });
}
