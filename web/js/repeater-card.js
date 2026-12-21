// Fork feature (full repeater cards on the map, arakasi1/sm-elite#209): the one function that builds a repeater's card,
// wherever it shows, and the one that paints it from a snapshot, so the strip, the map and (later) the List tab and the
// standalone section can't differ.
//
//   repeaterCard(id, { where, controls })   build a card. where: "strip" (today's tile, which a site with the map off
//                                           keeps) or "map", "list", "alone" (the card the map main view shows). controls:
//                                           false leaves out the ⚠, the ⋯ menu and its question slot, and the health
//                                           dot is no button (Pop out's page).
//   repeaterCards(id)                       every live card of a repeater: its tile, and one per map, list or section
//                                           that shows it. Never a measuring sample (js/netmap-cards.js).
//   paintRepeaterCard(card, snap)           patch one card from a snapshot; renderTile calls it for each.
//   paintRepeaterUnwatched(card, node)      the same without a snapshot: a repeater a map draws that this page isn't
//                                           following (left out in Settings → Nodes). Lamps and meter go neutral.
//
// A card is built once and patched in place, never rebuilt: an open menu, a focused button, a question in its slot and
// a running meter survive every snapshot and map message. The strip's tile keeps today's markup exactly (data-repeater,
// which pruneNetwork goes by). The other cards carry data-card instead, so that pruning to the node choice doesn't
// take a card a map still draws; they add the tower, the number beside the lamps, a meter row that is always there (a thin
// line at rest) with the talker's timer, the day's counts across, and a note line in place of "In <hub>".
//
// "Talking", for the amber top and the timer, is one thing: the repeater's own receiver is keyed. The snapshot says so
// (the RX lamp); for a repeater this page isn't following, the map's message does (repeaterTalking).
//
// Loaded after network.js and before the netmap files and app.js; uses their functions (network.js's tile helpers,
// verbs.js's menus, schedule-flags.js, scheduled-links.js, isp.js, talk-time.js, netmap.js's netmapTower) only when
// called. css/repeater-card.css styles the new card.

const REPEATER_COUNTS = [
  ["keyups", "Key-ups", "Key-ups on its own receiver today, kerchunks not among them"],
  ["kerchunks", "Kerchunks", "Very short key-ups on its own receiver today"],
  ["unanswered", "Unanswered", ""],
  ["rx-time", "RX time", "How long its own receiver was keyed by RF today (its own receiver only)"],
  ["tx-time", "TX time", "How long its transmitter was keyed today for any reason: repeating, network audio, IDs. From app_rpt's own count, updated about once a minute"],
];

function repeaterCard(id, { where = "strip", controls = true } = {}) {
  const strip = where === "strip";
  const card = document.createElement("article");
  card.className = strip ? "tile" : "tile rcard";
  if (strip) card.dataset.repeater = id;
  else {
    card.dataset.card = id;
    card.dataset.where = where;
  }
  card.innerHTML = strip ? `
    <header><div class="tile-title"><h3 class="tile-name"></h3><p class="tile-number"></p></div></header>
    <p class="tile-hubs"></p>
    <p class="lamps">${REPEATER_LAMPS}</p>
    ${REPEATER_METER}
    <dl class="tile-counts" title="Today, since midnight" hidden>
      ${REPEATER_COUNTS.map(([figure, label, title]) => (figure === "unanswered"
    ? '<dt data-label="unanswered" hidden>Unanswered</dt><dd data-figure="unanswered" hidden></dd>'
    : `<dt title="${title}">${label}</dt><dd data-figure="${figure}"></dd>`)).join("\n      ")}
    </dl>
    <div class="tile-actions"></div>` : `
    <header><div class="tile-title"><h3 class="tile-name"></h3></div></header>
    <p class="rcard-note" hidden></p>
    <p class="lamps">${REPEATER_LAMPS}<span class="tile-number"></span></p>
    <div class="rcard-meter">${REPEATER_METER}<span class="rcard-timer" aria-hidden="true"></span></div>
    <dl class="tile-counts" title="Today, since midnight">
      ${REPEATER_COUNTS.map(([figure, label, title]) => (figure === "unanswered"
    ? '<div><dt data-label="unanswered" hidden>Unanswered</dt><dd data-figure="unanswered" hidden></dd></div>'
    : `<div><dt title="${title}">${label}</dt><dd data-figure="${figure}"></dd></div>`)).join("")}
    </dl>
    ${controls ? '<div class="tile-actions"></div>' : ""}`;
  // The name and the number on lines of their own, so a long name never wraps away from its number.
  const name = nameParts(id, "", labelBesideFrequency(id, nodeTag(id), id));
  const badge = siteTag(id);
  card.querySelector(".tile-name").replaceChildren(...(name.length ? name : [id]), ...(badge ? [" ", badge] : []));
  card.querySelector(".tile-number").textContent = name.length ? id : "";
  const header = card.querySelector("header");
  if (strip) {
    tileRadioLine(card, id);
  } else {
    const frequency = frequencyLine(id);
    if (frequency) card.querySelector(".tile-title").append(Object.assign(document.createElement("p"), { className: "tile-frequency", textContent: frequency }));
    header.prepend(repeaterTower());
    card.querySelector(".rx-meter").hidden = false;
    card.querySelector(".rx-meter").classList.add("rest");
    cardScheduleSlot(card); // Fork feature (a repeater's own line, arakasi1/sm-elite#284): js/hub-schedule.js
  }
  header.append(...(controls ? [scheduleFlag(id)] : []), healthDot(id, { bare: !controls })); // scheduleFlag: js/schedule-flags.js
  if (controls) {
    fillTileVerbs(card, id); // Fork feature (manager verbs): js/verbs.js
    scheduledLinksMenu(card, id, "tile"); // Fork feature (scheduled links): js/scheduled-links.js
    if (strip) netmapMenu(card, id, "tile"); // Fork feature (network map): js/netmap.js; a card on the map is there already
    // Fork feature (ISP in parentheses): AllStarLink's pages, off its hub rows. Fork feature (fewer menus,
    // arakasi1/sm-elite#216): a visitor who isn't logged in has them in the map's details instead, and no ⋯ for them.
    if (strip || loggedIn()) tileStatsMenu(card, id);
    if (!strip) statsFoldAdd(card, id, card.querySelector(".lamps")); // Fork feature (stats fold on phones, arakasi1/sm-elite#215): js/stats-fold.js
  }
  if (!strip) paintCardSchedule(card); // js/hub-schedule.js (arakasi1/sm-elite#284)
  return card;
}

const REPEATER_LAMPS = `
      <span class="lamp lamp-rx" title="Someone is keyed on its input">RX</span>
      <span class="lamp lamp-tx"><span>TX</span> <span class="reason"></span></span>
    `;
const REPEATER_METER = `<div class="rx-meter" role="meter" aria-label="Receive level above the carrier" aria-valuemin="${RX_SCALE_LOW}" aria-valuemax="0" hidden>
      <span class="rx-track"><span class="rx-fill"></span><span class="rx-peak"></span></span>
      <span class="rx-read"></span><span class="rx-clip" hidden>CLIP</span>
    </div>`;

// The map's tower on its mountain, in a small drawing of its own.
function repeaterTower() {
  const svg = netmapSvg("svg", { class: "rcard-tower", viewBox: "6 4 32 33", "aria-hidden": "true" });
  svg.append(netmapTower()); // js/netmap.js
  return svg;
}

function repeaterCardId(card) {
  return card.dataset.card || card.dataset.repeater || card.dataset.sampleOf; // sampleOf: js/netmap-cards.js
}

function repeaterCards(id) {
  const value = nodeAttr(id);
  return [...document.querySelectorAll(`#strip .tile[data-repeater="${value}"], .rcard[data-card="${value}"]`)];
}

// Everything about a repeater that a snapshot says, on one of its cards.
function paintRepeaterCard(card, snap) {
  const strip = !card.classList.contains("rcard");
  if (card.classList.contains("unwatched")) card.removeAttribute("title"); // paintRepeaterUnwatched's, which no longer holds
  card.classList.remove("unwatched");
  card.classList.toggle("offline", !snap.online);
  if (strip) {
    const hubs = card.querySelector(".tile-hubs");
    const text = hubsText(snap.node, scheduledIntoHub); // Fork feature (scheduled links, arakasi1/sm-elite#178): js/scheduled-links.js
    hubs.textContent = text || "Hub unknown";
    hubs.classList.toggle("none", text === HUB_NONE);
    if (!snap.online) hubs.textContent += ` · ${snap.error || "offline"}`;
    hubs.append(...tileIspParts(snap)); // Fork feature (link ISPs): js/isp.js
  } else {
    netmapCardNote(card); // js/netmap-cards.js: the note line, which the map's layout makes room for
  }
  paintTileCounts(card); // Fork feature (unanswered key-ups): whether the card has them follows its hub
  const rx = card.querySelector(".lamp.lamp-rx");
  rx.classList.toggle("on", Boolean(snap.online && snap.rx_keyed));
  const mode = snap.online ? (snap.tx || "idle") : "idle";
  const tx = card.querySelector(".lamp.lamp-tx");
  tx.className = `lamp lamp-tx tx-${mode}`;
  tx.classList.toggle("on", mode !== "idle");
  tx.title = TX_REASON_TITLE[mode] || "Not transmitting";
  tx.querySelector(".reason").textContent = TX_REASON[mode] || "";
  if (strip) paintMapItem(card); // Fork feature (network map): js/hub-tabs.js
  else paintRepeaterTalking(card, Boolean(snap.online && snap.rx_keyed));
}

// A card for a repeater this page has no snapshot of: what the map's `node` knows. Its lamps say nothing rather than
// something old, as does a deselected node's last snapshot, which stays in state.nodes.
function paintRepeaterUnwatched(card, node) {
  card.classList.add("unwatched");
  card.classList.toggle("offline", !node.online);
  card.title = "Not followed on this page: pick it in Settings → Nodes for its lamps and meter";
  for (const lamp of card.querySelectorAll(".lamp")) lamp.classList.remove("on");
  const tx = card.querySelector(".lamp.lamp-tx");
  tx.className = "lamp lamp-tx tx-idle";
  tx.title = "Not followed on this page";
  tx.querySelector(".reason").textContent = "";
  restRxMeter(card);
  paintTileCounts(card);
  netmapCardNote(card);
}

// Whether a snapshot of this repeater is the one to paint from: one this page follows.
function repeaterWatched(id) {
  return state.selected.includes(String(id)) && state.nodes.has(String(id));
}

// The amber top and the timer, on a card whose repeater's own receiver is keyed (or not). The timer's start is Last
// heard's live row (js/talk-time.js); the map's message adds its own start and the time-out, when a map has it.
function paintRepeaterTalking(card, talking, tx = null) {
  card.classList.toggle("talking", talking);
  const timer = card.querySelector(".rcard-timer");
  const was = timer.classList.contains("talk-time");
  timer.classList.toggle("talk-time", talking); // talkTick counts only those
  timer.hidden = !talking;
  if (!talking) return;
  if (!timer.dataset.talker) talkMark(timer, { node: repeaterCardId(card) });
  if (tx?.since) timer.dataset.since = tx.since;
  else if (!was) delete timer.dataset.since;
  if (tx) timer.dataset.limit = tx.limit || 0;
  else if (!was) timer.dataset.limit = 0;
  if (!was) talkTick();
}

// ---- The meter on every card of a repeater ----

function restRxMeter(card) {
  const meter = card.querySelector(".rx-meter");
  if (!meter) return;
  if (card.classList.contains("rcard")) meter.classList.add("rest"); // the row keeps its height: a thin line
  else meter.hidden = true;
}
