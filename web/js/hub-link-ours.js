// Fork feature (Link to replaces Add, #270): on a site with node roles and the map on (hubTabsOn), a
// hub has no Add button, since people read it as adding a favorite or a user. Its Link to… lists Our nodes first (our
// repeaters, bridges and other hubs not linked to it, that the person may control), then favorites, then the search.
// One of our nodes, picked from the list or typed in the search, goes to the server's Add, which works out which side
// calls (a repeater, bridge or partner hub moves into the hub, a club hub dials this one) and asks so: "Ridge Hill will
// call into Hub. Go ahead?" Any other node goes to the hub's Link to, as before. A site with the map off keeps Add and
// its pickers, which leave bridges out (a bridge moves between hubs since #277).
//
// Loaded after verbs.js and before app.js; uses its functions, network.js's and app.js's only when called. verbs.js
// calls these as a hub's buttons are built and as its picker opens, searches and picks.

// Whether a hub's Link to brings in our nodes, in place of an Add button.
function hubLinkTakesOurs() {
  return hubTabsOn(); // js/hub-tabs.js: the map on, with hubs
}

// One of the nodes Add takes: our repeaters, bridges and hubs.
function addTakes(id) {
  const network = state.network || {};
  return Object.hasOwn(network.repeaters || {}, id) || Object.hasOwn(network.bridges || {}, id)
    || (network.hubs || []).includes(id);
}

// What Our nodes says when it has none to offer.
const OURS_NONE = "Every repeater, bridge and hub you may bring in is already linked here.";

// Our nodes for a hub's Link to, as Add's picker had them: our repeaters, then our bridges, then our other hubs, leaving
// out those already linked to it and those the person may not control (the server refuses a change on any of our nodes
// it touches). A hub that links out lists the bridges too: the server's question says where they will be heard (#318).
function ourPicks(hub, linked) {
  const hubs = (state.network?.hubs || []).filter((id) => id !== hub);
  return [...Object.keys(state.network?.repeaters || {}), ...Object.keys(state.network?.bridges || {}), ...hubs]
    .filter((id) => !linked.has(id) && canCommand(id))
    .map((id) => ({ id, parts: labeled(id, `${id} · ${ourDesc(id)}`) }));
}

// A search in a hub's Link to: Our nodes whose number or name matches come first, so typing one leads to Add as picking
// it does; the directory's hits follow, without our nodes, which the directory may not even have.
function ourFound(job, query, found) {
  const wanted = query.toLowerCase();
  const ours = ourPicks(job.node, linkedTo(job.node))
    .filter((item) => item.id.startsWith(query) || (nodeLabel(item.id) || "").toLowerCase().includes(wanted));
  return [...ours, ...found.filter((item) => !addTakes(item.id))];
}

// The request for a pick: for one of our nodes in a hub's Link to, Add, asking for the question that says which node
// calls which (Add's own stays where the page has Add); for a bridge's own Link to the same, on the hub picked; else the
// picker's own verb.
function pickRequest(job, target) {
  if (job.kind === "bridge") return { verb: "add", body: { node: target, target: job.node, say_who_calls: true } };
  const body = { node: job.node, target };
  return job.ours && addTakes(target) ? { verb: "add", body: { ...body, say_who_calls: true } } : { verb: job.kind, body };
}

// The picker's sections as named groups for screen readers, in a hub's Link to; any other picker is left as it was.
function pickGroups(dialog, on) {
  for (const [selector, name] of [[".pick-ours", "Our nodes"], [".pick-favorites", "Favorites"], [".pick-results", "Search"]]) {
    const host = dialog.querySelector(selector);
    if (on) {
      host.setAttribute("role", "group");
      host.setAttribute("aria-label", name);
    } else {
      host.removeAttribute("role");
      host.removeAttribute("aria-label");
    }
  }
}
