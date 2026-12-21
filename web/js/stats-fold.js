// Fork feature (stats fold behind an arrow on phones, arakasi1/sm-elite#215): on a phone, each repeater card and hub box
// has an arrow that shows or hides its stats (a card's Key-ups, Kerchunks, RX time and TX time; a box's QSOs to Talk), so
// that all the repeaters fit on the screen with little scrolling. The stats start hidden, and this browser remembers each
// one it opens, by node, for every copy of that card or box. The lamps, the timer and the meter always show.
//
// "A phone" is where the maps take their stacked form, so a card folds where its map stacks and nowhere else: on a map,
// the form the layout gave it (at.phone); on the List tab and in the standalone section, the form a map there has, or
// would have at that width (statsPhone). Wider, there is no arrow and the stats always show, whatever was remembered.
//
// A folded card is its own form for the map's measuring ("folded", beside "wide" and "phone"; js/netmap-cards.js), so a
// toggle lays the maps it is on out again with their lines right, and the page is scrolled back to where the arrow was.
// The arrow is one of the card's controls, so it never opens the map's details (netmapControl). A map without buttons
// (Pop out, the map-only page) never folds.
//
//   statsFoldAdd(element, id, host)   the arrow, in a card or box as it is built; hidden until it is on a phone.
//   statsForm(map, id, at)            "wide", "phone" or "folded": what a card or box placed at `at` on a map is.
//   statsFoldMark(element, form)      show a card or box in that form: data-fold "shut" or "open", the arrow's state.
//   statsFoldDrawn(map, layout)       after each draw of a map with cards: the width its maps stack at, and the rest follow.
//
// Loaded after hub-box.js and before app.js; uses the netmap files', repeater-card.js's, hub-box.js's and hub-tabs.js's
// functions only when called. css/stats-fold.css.

const STATS_SHOWN_KEY = "smelite-stats-shown"; // the repeaters and hubs whose stats this browser shows on a phone, by number, with commas
const statsShown = new Set((localStorage.getItem(STATS_SHOWN_KEY) || "").split(",").filter(Boolean));
let statsStackAt = 0; // the stage width under which the maps stack, from the last wide layout; 0 before one

function statsFoldAdd(element, id, host) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "stats-fold";
  button.hidden = true;
  button.setAttribute("aria-label", `Today's stats for ${nodeName(id)}`);
  button.innerHTML = '<span class="stats-fold-mark" aria-hidden="true"><svg viewBox="0 0 16 16"><path d="M4 6l4 4 4-4"/></svg></span>';
  button.addEventListener("click", () => statsFoldToggle(String(id), button));
  host.append(button);
  // A map's card or box gets its form from each draw; one in a place this file doesn't know keeps its stats.
  if (!["list", "alone"].includes(element.dataset.where)) return;
  statsFoldMark(element, statsPageForm(id));
  // Once it is on the page, and its section with it, the page's width says for sure.
  if (!statsFoldPaint.soon) statsFoldPaint.soon = requestAnimationFrame(statsFoldPaint);
}

function statsForm(map, id, at) {
  if (!at.phone) return "wide";
  return !map.controls || statsShown.has(String(id)) ? "phone" : "folded";
}

function statsFoldMark(element, form) {
  if (form === "wide") delete element.dataset.fold;
  else element.dataset.fold = form === "folded" ? "shut" : "open";
  const button = element.querySelector(".stats-fold");
  if (!button) return;
  button.hidden = form === "wide";
  button.setAttribute("aria-expanded", String(form !== "folded"));
  button.title = form === "folded" ? "Show today's stats" : "Hide today's stats";
}

// The form of a card or box that isn't on a map: as a map beside it would be.
function statsPageForm(id) {
  if (!statsPhone()) return "wide";
  return statsShown.has(String(id)) ? "phone" : "folded";
}

// Whether the maps are stacked: what a map on the screen did at its last draw, or, with none on the screen (every hub on
// List, or only standalone repeaters), whether a stage in the maps' column would be narrower than the width they stack at.
// Before any wide layout has said that width, the widest the cards' and boxes' columns can make it.
function statsPhone() {
  if (!hubTabsOn()) return false; // js/hub-tabs.js
  // One drawn at the width it has now: a resize reaches this before the map's own draw does.
  const drawn = [...netmapState.maps].find((map) => map.overlay && map.width && map.width === map.stage.clientWidth && map.shown());
  if (drawn) return drawn.phone;
  return statsStageWidth() < (statsStackAt || netmapPhoneBelow(NETMAP_HTML_CARD.max, NETMAP_HUB_BOX.max, NETMAP_HTML_WIRE));
}

// The width a map's stage has in the maps' column: the column's, less a panel's padding and borders and the stage's own.
function statsStageWidth() {
  const column = $("network");
  const panel = document.querySelector("#network-map, #standalone"); // the Network card: js/hub-tabs.js (arakasi1/sm-elite#271)
  if (!column?.clientWidth || !panel) return Infinity;
  const style = getComputedStyle(panel);
  const chrome = ["paddingLeft", "paddingRight", "borderLeftWidth", "borderRightWidth"].reduce((sum, side) => sum + parseFloat(style[side]), 0);
  return column.clientWidth - chrome - 2;
}

function statsFoldDrawn(map, layout) {
  if (!layout.phone) {
    // A wide layout's cards and rails all have their column's width, which is what the stacking width goes by.
    const card = layout.cards.values().next().value;
    const rail = layout.rails.values().next().value;
    if (card && rail) statsStackAt = netmapPhoneBelow(card.width, rail.width, NETMAP_HTML_WIRE); // js/netmap-phone.js
  }
  statsFoldPaint();
}

// Every card and box that isn't on a map, in the form the page now has.
function statsFoldPaint() {
  statsFoldPaint.soon = 0;
  if (!hubTabsOn()) return;
  for (const element of document.querySelectorAll('.rcard[data-card]:is([data-where="list"], [data-where="alone"]), .hub-box[data-hub-box][data-where="list"]')) {
    statsFoldMark(element, statsPageForm(element.dataset.card || element.dataset.hubBox));
  }
}

// Show or hide a node's stats in every card or box of it, and lay out again the maps they are on. The page keeps its place:
// once those maps are drawn, it scrolls by as much as the arrow moved.
function statsFoldToggle(id, button) {
  if (statsShown.has(id)) statsShown.delete(id);
  else statsShown.add(id);
  if (statsShown.size) localStorage.setItem(STATS_SHOWN_KEY, [...statsShown].join(","));
  else localStorage.removeItem(STATS_SHOWN_KEY);
  const before = button.getBoundingClientRect().top;
  const maps = new Set();
  for (const element of [...repeaterCards(id), ...hubBoxes(id)]) {
    if (!element.netmapMap) continue;
    maps.add(element.netmapMap);
    if (element.dataset.fold) statsFoldMark(element, statsShown.has(id) ? "phone" : "folded");
  }
  statsFoldPaint();
  maps.forEach(netmapDrawSoon); // js/netmap-cards.js: on the next frame, before the scroll below
  requestAnimationFrame(() => {
    const moved = button.getBoundingClientRect().top - before;
    if (moved) window.scrollBy(0, moved);
  });
}

// A window that changes width can change the form, with no map on the screen to draw.
addEventListener("resize", () => requestAnimationFrame(statsFoldPaint));
