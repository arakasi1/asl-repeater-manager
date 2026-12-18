// Fork feature (hubs with nothing linked share one row, arakasi1/sm-elite#214): on a site whose maps are the main view
// (hubs and the map on, hubTabsOn), a hub with nothing linked has no card of its own. One row at the foot of the left
// column, after the maps, the standalone repeaters and the full node cards, holds every such hub: its box (js/hub-box.js) in a slim form, with its name, tag and number,
// Add and ⋯ for those who may use them, its ⚠, its "Next:" line, and the error or "offline" while it can't be read. The
// stats are left out. The row shows only while it has a hub.
//
// A hub's card comes back with its first link and its entry here goes, and the other way round when the last link
// drops. An entry is a box of its own (one per hub per place, as on the maps), built once and patched. Whichever of
// the two goes out of sight closes its menus and answers Cancel to a question open in it: the card's List tab, where
// its other box is, may not be the tab showing, and a question left in a hidden card would come back with it.
//
// The card stays in #hub-cards, hidden while nothing is linked (css/idle-hubs.css), so that all that finds a hub by its
// card still does. A site with the map off keeps its short cards, and this file does nothing there.
//
// Loaded after hub-box.js and before app.js; uses its functions, network.js's, schedule-flags.js's and
// scheduled-links.js's only when called. network.js calls paintIdleHubs after each draw of a hub card and each node
// choice, scheduled-links.js for each next_links message. css/idle-hubs.css styles it.

function paintIdleHubs() {
  if (!hubTabsOn()) return; // js/hub-tabs.js
  const ids = [...$("hub-cards").querySelectorAll(":scope > .hub-card.hub-empty")].map((card) => card.dataset.hub);
  const section = $("idle-hubs") || idleHubsSection();
  const list = section.querySelector(".idle-hubs-list");
  const keep = new Set(ids);
  for (const box of list.querySelectorAll(":scope > .hub-box")) {
    if (!keep.has(box.dataset.hubBox)) dropIdleHub(box);
  }
  for (const id of ids) paintIdleHub(list.querySelector(`:scope > .hub-box[data-hub-box="${nodeAttr(id)}"]`) || idleHubBox(list, id));
  section.hidden = !ids.length;
}

function idleHubsSection() {
  const section = document.createElement("section");
  section.id = "idle-hubs";
  section.className = "panel idle-hubs";
  section.setAttribute("aria-labelledby", "idle-hubs-title");
  section.innerHTML = '<h2 id="idle-hubs-title">Nothing linked</h2><div class="idle-hubs-list"></div>';
  section.hidden = true;
  // Last in the column: app.js puts a node card before it (netmapBelowCards, js/netmap.js).
  $("nodes").append(section);
  return section;
}

function idleHubBox(list, id) {
  idleHubClose(hubCard(id)); // js/network.js
  const box = hubBox(id, { where: "row" }); // js/hub-box.js
  box.querySelector("header").append(scheduleFlag(id)); // js/schedule-flags.js
  box.querySelector(".hub-box-stats").before(netmapEl("p", "idle-hub-next"));
  insertInOrder(list, box, id, "hubBox"); // js/network.js
  return box;
}

// Whether it can be read, and its next scheduled link, as its card's header and "Next:" line say them.
function paintIdleHub(box) {
  const id = box.dataset.hubBox;
  const snap = state.nodes.get(id);
  const said = snap && !snap.online ? snap.error || "offline" : "";
  const note = box.querySelector(".hub-box-note");
  if (note.textContent !== said) note.textContent = said;
  note.hidden = !said;
  box.classList.toggle("offline", Boolean(said));
  const next = nextLinks[id]; // js/scheduled-links.js
  const line = box.querySelector(".idle-hub-next");
  line.hidden = !next;
  line.textContent = next ? `Next: ${next.name}, ${next.start}` : "";
}

function dropIdleHub(box) {
  idleHubClose(box);
  box.remove();
}

function idleHubClose(host) {
  for (const menu of host?.querySelectorAll("details[open]") || []) menu.open = false;
  for (const ask of host?.querySelectorAll(".verb-ask") || []) ask.dispatchEvent(new Event("cancel"));
}
