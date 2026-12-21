// Fork feature (joined hubs share one map, arakasi1/sm-elite#213): which of our hubs are joined to each other, directly
// or through another, so a map draws them next to each other with a bracket between their rails.
//
// A join counts once it is established, never while it is connecting, and for 5 seconds after it drops unless it is up
// again by then; meanwhile a map keeps the join's bracket as it was, so a short drop doesn't move it. The groups come from
// the hubs' snapshots, since the map's message stops while no map is on the screen. Only hubs the node choice keeps count.
//
// Fork feature (one Network map, arakasi1/sm-elite#271): on a site whose map is the main view (hubTabsOn) every hub is on
// the one Network map (js/hub-tabs.js), so hubs no longer share a card that combines and splits; a hub whose only link is
// a join in its grace still counts as linked there. The map-only page groups the same way for its `hub=`, so an old Pop
// out of one hub shows its joined hubs too. The hubPanel names are from those shared cards; here they now mean the groups
// of joined hubs and the joins that hold them.
//
//   hubGroups(now)      the groups now: arrays of hub ids in config order, from the snapshots and the joins in grace.
//   hubJoined(id)       whether a hub is grouped with others, so is linked though it has no link of its own left (a join
//                       in its grace). Ask it before calling a hub empty.
//   hubPanelHubs(id)    what the map-only page's map of that hub draws: its group's hubs and the joins between them.
//   hubPanelJoins(ids)  the joins that count between these hubs, as { a, b }.
//   hubParts(card)      a hub card's "Next:" line and table, wherever they are now.
//   hubPanelsSync(now)  look again: a hub that joined others or left them is drawn again, and so are the maps.
//                       renderHubTabs calls it for each hub's snapshot, pruneNetwork for a new node choice, and a timer
//                       when a grace runs out.
//
// Loaded after hub-tabs.js and before app.js; uses its functions, network.js's, the netmap files' and app.js's (state,
// compareNodes, renderSnapshot) only when called.

const HUB_JOIN_GRACE = 5000; // ms a dropped join keeps its hubs grouped
// down: when each join in grace was first seen down, by its key. counted: the joins that group hubs now. joined: the hubs
// grouped with others at the last look. sign: what was last put on the page.
const hubPanels = { down: new Map(), counted: new Set(), joined: new Set(), sign: "", timer: 0, busy: false };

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

// The joins that count: those up, and those that were counted and dropped less than HUB_JOIN_GRACE before `now`, between
// hubs still on the page. `down` holds when each of those was first seen down, and gives the new one.
function hubJoinsCounted(hubs, up, before, down, now) {
  const ours = new Set(hubs);
  const counted = new Set(up);
  const still = new Map();
  for (const key of before) {
    if (up.has(key) || !key.split(" ").every((id) => ours.has(id))) continue;
    const since = down.get(key) ?? now;
    if (now - since >= HUB_JOIN_GRACE) continue;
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

// The map-only page's map of one hub (js/netmap-only.js): that hub first, then the others of its group as it is now.
function hubPanelHubs(id) {
  const group = hubGroups().find((ids) => ids.includes(String(id)));
  const hubs = [String(id), ...(group || []).filter((other) => other !== String(id))];
  return { hubs, joins: hubPanelJoins(hubs) };
}

function hubPanelJoins(ids) {
  const inside = new Set(ids);
  return [...hubPanels.counted].map((key) => key.split(" "))
    .filter((ends) => ends.every((end) => inside.has(end))).map(([a, b]) => ({ a, b }));
}

// A map of joined hubs draws a join in its grace as it was last drawn, so its brackets and bands hold still.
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
    next: card.querySelector(":scope > .hub-next"), conns: card.querySelector(".hub-conns"),
  });
}

// `now` is the time to judge the graces by: the clock's, but a check can give its own.
function hubPanelsSync(now = Date.now()) {
  if (!state.boot?.network_map || hubPanels.busy) return;
  const groups = hubGroups(now);
  clearTimeout(hubPanels.timer);
  const left = [...hubPanels.down.values()].map((since) => since + HUB_JOIN_GRACE - now);
  if (left.length) hubPanels.timer = setTimeout(hubPanelsSync, Math.max(0, Math.min(...left)) + 20);
  const sign = JSON.stringify([groups, [...hubPanels.counted].sort()]);
  if (sign === hubPanels.sign) return;
  hubPanels.sign = sign;
  const before = hubPanels.joined;
  hubPanels.joined = new Set(groups.filter((group) => group.length > 1).flat());
  if (hubTabsOn()) {
    // A hub that joined others or left them is linked or empty by that: its card is drawn again (js/network.js).
    hubPanels.busy = true;
    try {
      for (const id of new Set([...before, ...hubPanels.joined])) {
        if (before.has(id) !== hubPanels.joined.has(id) && state.nodes.has(id)) renderSnapshot(state.nodes.get(id));
      }
    } finally {
      hubPanels.busy = false;
    }
    hubNetworkSync(); // js/hub-tabs.js
  }
  netmapDrawAll(); // the brackets, and on the map-only page its hub's group
}
