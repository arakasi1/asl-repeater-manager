// Fork feature (the repeater strip goes, arakasi1/sm-elite#210): on a site whose maps are the main view (hubs and the
// map on, hubTabsOn), every repeater in a hub is a card on that hub's map, so the strip above the maps goes. A repeater's
// card shows in two more places, built and painted as on the map (js/repeater-card.js):
//
//   - the List tab: the cards of the hub's repeaters in a row above its table (where "list").
//   - Fork feature (idle hubs on the one map, arakasi1/sm-elite#272): the Network map's last band, "Not on a hub"
//     (js/hub-tabs.js), in place of the standalone section that was below the maps: a repeater this page follows that is
//     in no hub on the page. It is in no hub, or no hub it is in has it on this page: the node choice leaves the hub out,
//     or the hub can't be read. Its card there is the map's (where "map"), which names a hub it is in that the page
//     leaves out ("in Hub"). Fork feature (one Map/List switch, arakasi1/sm-elite#273): List's "Not on a hub" has a card
//     for each too (where "alone"), whose note is standaloneNote: its hubs ("In Hub") or its links ("On 1986 N0SWN").
//
// A full card for a repeater that is out of the ordinary in a hub on the page stays as before (network_view "cards"),
// after the maps; a repeater in no hub on the page has none, its card on the map standing for it (standaloneShows).
// A site with the map off keeps the strip, and this file does nothing there.
//
// Their timer counts from Last heard's live row, so it runs with no map on the screen. It only counts up: the node's
// time-out comes only with the map's message, which isn't sent while no map is on the screen, so these cards never warn.
//
// Cards here are reconciled by repeater, never rebuilt: an open menu or a question in one survives every snapshot.
//
// Loaded after the netmap files and hub-tabs.js, before app.js; uses their functions, network.js's and repeater-card.js's
// only when called. network.js calls placeHubRepeaters for each draw of a hub card and paintStandalone for each
// repeater's snapshot and node choice; netmap-cards.js asks standaloneNote for an "alone" card's note. css/repeater-sections.css.

// After each draw of a hub card: the cards of its repeaters on its List tab, those its table lists, and the repeaters in
// no hub, which its snapshot can change.
function placeHubRepeaters(card) {
  paintStandalone();
  const tabs = hubTabsOn() ? hubTabs.get(card.dataset.hub) : null; // js/hub-tabs.js
  if (!tabs) return;
  let row = tabs.panels.list.querySelector(":scope > .rcard-row");
  if (!row) {
    row = netmapEl("div", "rcard-row");
    tabs.panels.list.querySelector(":scope > .hub-list-none").before(row); // after the hub's box (js/hub-box.js, #211), before "No links" and the table (#273)
  }
  const snap = state.nodes.get(card.dataset.hub);
  // Fork feature (bridges, arakasi1/sm-elite#223): a bridge in the hub has its card here too (js/bridge-card.js), and
  // (#230) one the dashboard keeps out of it.
  const ids = (snap?.online ? snap.conns || [] : []).map((conn) => String(conn.node)).filter(isRepeaterOrBridge);
  ids.push(...Object.keys(state.network?.bridges || {}).filter((id) => !ids.includes(id) && bridgeOutOf(id) === card.dataset.hub));
  placeRepeaterCards(row, ids, "list", card.dataset.hub);
}

// The repeaters in no hub: every repeater and bridge this page follows that no hub card on the page has. Fork feature
// (idle hubs on the one map, arakasi1/sm-elite#272): they are in the Network map's last band, which draws them from the
// map's message; here the card only has to be on the page for them, where the node choice keeps no hub. Fork feature (one
// Map/List switch, arakasi1/sm-elite#273): and List's "Not on a hub" has their cards (where "alone"), which say what hub
// they are in that the page leaves out, or what they are linked to.
function paintStandalone() {
  hubNetworkSync(); // js/hub-tabs.js
  const loose = hubNetwork.loose;
  if (!loose) return;
  const ids = state.selected.filter((id) => networkRole(id) === "repeater" && repeaterWatched(id) && repeaterStandalone(id));
  // Fork feature (bridges, arakasi1/sm-elite#223): and every bridge in no hub, after them. (#230) One the dashboard keeps
  // out of a hub on the page is in that hub's part instead (placeHubRepeaters).
  const bridges = state.selected.filter((id) => networkRole(id) === "bridge" && repeaterWatched(id) && repeaterStandalone(id)
    && !state.selected.includes(bridgeOutOf(id)));
  placeRepeaterCards(loose.querySelector(".rcard-row"), [...ids, ...bridges], "alone");
  loose.hidden = !ids.length && !bridges.length;
}

// Whether a repeater this page follows is in no hub on the page, so that its card on the Network map stands for its full
// card: that is only for a repeater in a hub on the page that is out of the ordinary there (in two hubs, an outside link).
function standaloneShows(id) {
  return hubTabsOn() && repeaterStandalone(String(id));
}

// Its hubs are known, and none of them has it on this page (none, for a repeater in no hub).
function repeaterStandalone(id) {
  const hubs = (state.network?.repeaters?.[id] || state.network?.bridges?.[id])?.hubs; // bridges: arakasi1/sm-elite#223
  return Array.isArray(hubs) && !hubs.some((hub) => hubHasRepeater(String(hub), id));
}

// A hub the node choice keeps whose card lists the repeater, as its table and map do. Until the hub's first snapshot
// it is taken to, so that no full card comes and goes as the page loads.
function hubHasRepeater(hub, id) {
  if (!state.selected.includes(hub)) return false;
  const snap = state.nodes.get(hub);
  return !snap || Boolean(snap.online && snap.conns?.some((conn) => String(conn.node) === id));
}

// Make a row hold these repeaters' cards, in config order: those gone leave (a question open in one is answered Cancel),
// new ones are built, and each is painted.
function placeRepeaterCards(row, ids, where, hub = "") {
  const keep = new Set(ids);
  for (const card of row.querySelectorAll(":scope > :is(.rcard, .bcard)")) {
    if (!keep.has(card.dataset.card)) netmapOverlayDrop(card); // js/netmap-cards.js
  }
  for (const id of ids) {
    let card = row.querySelector(`:scope > [data-card="${nodeAttr(id)}"]`);
    if (!card) {
      // Fork feature (bridges, arakasi1/sm-elite#223): a bridge's card, after the repeaters' (js/bridge-card.js).
      card = networkRole(id) === "bridge" ? bridgeCard(id, { where }) : repeaterCard(id, { where });
      bridgesLast(row, card, id, "card");
    }
    paintPlacedCard(card, hub);
  }
}

// A snapshot of a repeater this page follows; for one it doesn't (on a List tab), what the map last said of it, or
// that it is linked, which the hub's table says, and whether its hub has it on the air from its own receiver.
function paintPlacedCard(card, hub) {
  const id = card.dataset.card;
  if (card.matches(".bcard")) { // Fork feature (bridges, arakasi1/sm-elite#223)
    paintBridgeCard(card, state.nodes.get(id) || netmapState.data?.nodes?.find((node) => node.id === id) || { id, online: true });
    return;
  }
  if (repeaterWatched(id)) {
    paintRepeaterCard(card, state.nodes.get(id));
    return;
  }
  paintRepeaterUnwatched(card, netmapState.data?.nodes?.find((node) => node.id === id) || { id, online: true });
  const air = networkLive.view?.on_air?.[hub] || [];
  paintRepeaterTalking(card, air.some((origin) => origin.kind === "rf" && String(origin.node) === id));
}

// An "alone" card's note: the hubs it is in, which the node choice leaves out, or the links it has; "" for none, since
// the section's heading already says it is in no hub.
function standaloneNote(id) {
  if (state.network?.repeaters?.[id]?.hubs?.length) return hubsText(id, scheduledIntoHub); // js/scheduled-links.js
  const conns = state.nodes.get(String(id))?.conns || [];
  const dialed = linkedOnText(id); // "On 1986 N0SWN": the links it dialed, as its tile says
  const others = conns.filter((conn) => conn.class !== "linked")
    .map((conn) => nodeLabel(String(conn.node)) || outsideName(String(conn.node), conn.desc).join(" "));
  return [dialed, others.length ? `linked to ${others.join(", ")}` : ""].filter(Boolean).join(" · ");
}
