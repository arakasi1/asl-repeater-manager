// Fork feature (repeater strip and hub cards). With node roles configured, hubs
// and repeaters leave the card list: each repeater gets a tile in the strip,
// each hub a card listing its repeaters, then its outside connections. A
// repeater keeps its full card only while the server says something about it is
// out of the ordinary (network_view "cards"). Nodes with no role keep their cards.
//
// Loaded before app.js, and uses app.js globals (state, $, nodeAttr, networkNode,
// nodeLabel, labeled, hubsText, compareNodes, clock, lengthLabel, ...) only when
// called. Tiles, hub cards and rows are built once and patched in place; the
// actions slots are left for a later feature. Repeaters' tiles and cards carry
// a health dot (healthDot) when the server sends their machine stats. Hub rows
// and Last heard carry each link's class (classTag), which the server decides.

const networkLive = { view: null, today: null };

const TX_REASON = { local: "Repeating", network: "Network", telemetry: "ID", playback: "Playback" };
const TX_REASON_TITLE = {
  local: "Repeating its own receiver",
  network: "Sending audio from the hub",
  telemetry: "Sending an ID or telemetry",
  playback: "Playing audio from a linked node",
};
// A conn's state and mode show only when they are not the usual ones.
const USUAL_STATE = "ESTABLISHED";
const USUAL_MODE = "Transceive";
const SINCE_CONNECTING = "Not since connecting"; // Fork feature (not since connecting)
const CALLSIGN = /^(?:[A-Z]{1,2}|\d[A-Z]|[A-Z]\d)\d[A-Z]{1,4}$/i;
// Fork feature (link classes): the classes the server puts on links, by direction.
const LINK_CLASSES = {
  club: ["Club", "One of this site's own nodes"],
  partner: ["Partner", "A partner's hub or repeater"],
  linked: ["Linked", "An outside node this hub or repeater dialed out to"],
  member: ["Member", "Dialed in, and on a club hub's allowlist"],
  visitor: ["Visitor", "Dialed in, and not on an allowlist"],
};

function networkRole(id) {
  // Fork feature (bridges, arakasi1/sm-elite#223): bridges alone make no network, so there a bridge is a plain node.
  return (state.boot?.network && networkNode(id)?.role) || "";
}

// A repeater or a bridge: a node that sits in one of our hubs, with a card of its own.
function isRepeaterOrBridge(id) {
  return ["repeater", "bridge"].includes(networkRole(id));
}

// Called first by renderSnapshot: true when this snapshot is fully shown here.
function renderNetworkSnapshot(snap) {
  const role = networkRole(snap.node);
  if (!role) return false;
  $("network").hidden = false;
  if (role === "hub") {
    renderHubCard(snap);
    return true;
  }
  if (role === "bridge") { // Fork feature (bridges, arakasi1/sm-elite#223): js/bridge-card.js
    renderBridge(snap);
    document.querySelector(`.card[data-node="${nodeAttr(snap.node)}"]`)?.remove();
    return true;
  }
  renderTile(snap);
  // Fork feature (the strip goes, arakasi1/sm-elite#210): a standalone repeater's card says what a full one would.
  if (networkLive.view?.cards?.includes(String(snap.node)) && !standaloneShows(snap.node)) return false;
  document.querySelector(`.card[data-node="${nodeAttr(snap.node)}"]`)?.remove();
  return true;
}

// The websocket's network and network_view messages: redraw every hub and repeater shown.
function onNetworkView(view) {
  networkLive.view = view;
  redrawNetwork();
  paintBridgeLines(); // Fork feature (bridges, arakasi1/sm-elite#228): js/bridge-card.js, followed or not
}

function redrawNetwork() {
  for (const id of state.selected) {
    if (networkRole(id) && state.nodes.has(id)) renderSnapshot(state.nodes.get(id));
  }
}

function pruneNetwork() {
  for (const item of $("network").querySelectorAll("[data-repeater], [data-hub], [data-bridge]")) { // bridges: js/bridge-card.js
    if (state.selected.includes(item.dataset.repeater || item.dataset.hub || item.dataset.bridge)) continue;
    dropHubTabs(item); // Fork feature (network map): js/hub-tabs.js
    item.remove();
  }
  hubPanelsSync(); // Fork feature (joined hubs share one map, arakasi1/sm-elite#213): js/hub-panels.js
  paintStandalone(); // Fork feature (the strip goes, arakasi1/sm-elite#210): js/repeater-sections.js
  // Fork feature (idle hubs on the one map, arakasi1/sm-elite#272): the Network card, with repeaters in no hub on it.
  $("network").hidden = !$("network").querySelector("[data-repeater], [data-hub], [data-bridge], #network-map:not([hidden])");
}

function insertInOrder(host, element, id, key) {
  const later = [...host.children].find((other) => compareNodes(id, other.dataset[key]) < 0);
  host.insertBefore(element, later || null);
}

// ---- Repeater tiles ----

function networkTile(id) {
  return $("strip").querySelector(`.tile[data-repeater="${nodeAttr(id)}"]`);
}

function tileFor(id) {
  let tile = networkTile(id);
  if (tile) return tile;
  tile = repeaterCard(id, { where: "strip" }); // Fork feature (full repeater cards on the map): js/repeater-card.js
  insertInOrder($("strip"), tile, id, "repeater");
  paintTileCounts(tile);
  return tile;
}

// Fork feature (repeater frequency, tone): the frequency and tone on a line of their own above the number
// ("146.940 · PL 100.0"), so neither is cut short to fit the number.
function tileRadioLine(tile, id) {
  const text = frequencyLine(id);
  if (!text) return;
  const line = document.createElement("p");
  line.className = "tile-frequency";
  line.textContent = text;
  tile.querySelector(".tile-number").before(line);
}

// Fork feature (repeater frequency, tone): one of our nodes' frequency as written, then its tone; "" for neither.
function frequencyLine(id) {
  const node = networkNode(id);
  return [node?.frequency, toneText(node?.tone)].filter(Boolean).join(" · ");
}

// Fork feature (frequency in Last heard, arakasi1/sm-elite#104): one of our nodes' frequency alone, in the tile's quieter
// mono style, after its name in Last heard and on the on-air line, so two repeaters on one hill can be told apart.
// The tone stays on the tile. Nothing for a node without a frequency.
function frequencyParts(id) {
  const frequency = networkNode(id)?.frequency;
  if (!frequency) return [];
  const span = document.createElement("span");
  span.className = "node-frequency";
  span.textContent = frequency;
  return [" ", span];
}

// Fork feature (shared labels, arakasi1/sm-elite#168): one of our nodes' label for a place that always shows its
// frequency too, if it has one. The suffix that tells nodes with the same label apart (nodeLabel) is left out where
// that place says it already: one made from the frequency (" .94", " 146.94"), or a tag or number (" · VRA", " · 1990")
// that is among the texts also shown there. A node without a frequency keeps its suffix.
function labelBesideFrequency(id, ...shown) {
  const { label, display_label: full, frequency } = networkNode(id) || {};
  if (!full || !frequency) return nodeLabel(id);
  const suffix = full.slice(label.length);
  const said = suffix.startsWith(" · ") ? shown.includes(suffix.slice(3)) : frequency.includes(suffix.trim());
  return said ? label : full;
}

// Fork feature (repeater tone): a served tone as hams write it, CTCSS "100.0" as "PL 100.0", DCS "D023" as "DCS 023",
// kept on one line where a narrow tile wraps.
function toneText(tone) {
  if (!tone) return "";
  return tone.startsWith("D") ? `DCS\u00a0${tone.slice(1)}` : `PL\u00a0${tone}`;
}

// Fork feature (full repeater cards on the map, arakasi1/sm-elite#209): the strip's tile and every other card of the
// repeater are painted alike (js/repeater-card.js).
function renderTile(snap) {
  if (hubTabsOn()) paintStandalone(); // Fork feature (the strip goes, arakasi1/sm-elite#210): js/repeater-sections.js
  else tileFor(snap.node);
  for (const card of repeaterCards(snap.node)) paintRepeaterCard(card, snap);
  if (!(snap.online && snap.rx_keyed)) clearRxLevel(snap.node);
}

// ---- RX level meter (arakasi1/sm-elite#36) ----

// The bar starts at the key-up's carrier floor (its quietest frame: CTCSS tone and noise) and runs to 0 dBFS,
// so voice shows as its rise above the carrier rather than a few dB on a fixed scale. The bottom is kept
// between RX_SCALE_LOW and RX_SCALE_HIGH, so a quiet input or a hot carrier still leaves a usable bar, and
// RX_SCALE_LOW stands in until the floor is known. The reading is measured from the same bottom.
// The ASL USB-interface targets: average ≤ −12, peak ≤ −3, no clips. The shade marks the peak target, so the
// tick (the held peak) in the shade means amber.
const RX_SCALE_LOW = -60;
const RX_SCALE_HIGH = -18;
const RX_AVG_TARGET = -12;
const RX_PEAK_TARGET = -3;
const RX_PEAK_HOLD_MS = 1500;
const RX_CLIP_HOLD_MS = 2000;
// Per repeater: the held peak and when it was set, and when it last clipped.
const rxHeld = new Map();

function rxPercent(db, bottom) {
  return Math.max(0, Math.min(100, ((db - bottom) / -bottom) * 100));
}

function dbText(db, digits = 0) {
  return db.toFixed(digits).replace(/^-/, "\u2212");
}

// The websocket's rx_level message: a reading while RX is keyed, or null when it ends. The hold is the repeater's, so
// it is worked out once and then shown on each of its cards.
function onRxLevel(id, level) {
  const cards = repeaterCards(id).filter((card) => !card.classList.contains("unwatched"));
  if (!cards.length) return;
  if (!level) {
    clearRxLevel(id);
    return;
  }
  const now = performance.now();
  const held = rxHeld.get(id) || { peak: -Infinity, peakAt: 0, clipAt: -Infinity };
  if (level.peak >= held.peak || now - held.peakAt > RX_PEAK_HOLD_MS) {
    held.peak = level.peak;
    held.peakAt = now;
  }
  if (level.clips > 0) held.clipAt = now;
  rxHeld.set(id, held);
  for (const card of cards) paintRxLevel(card.querySelector(".rx-meter"), level, held, now);
}

function paintRxLevel(meter, level, held, now) {
  const clipping = now - held.clipAt < RX_CLIP_HOLD_MS;
  const floor = Number.isFinite(level.floor) ? level.floor : RX_SCALE_LOW;
  const bottom = Math.max(RX_SCALE_LOW, Math.min(RX_SCALE_HIGH, floor));
  const loudest = Math.max(bottom, level.max);
  const above = Math.round(loudest - bottom);
  meter.hidden = false;
  meter.classList.remove("rest"); // Fork feature (full repeater cards on the map): js/repeater-card.js
  meter.classList.toggle("hot", level.avg > RX_AVG_TARGET || held.peak > RX_PEAK_TARGET);
  meter.classList.toggle("clipping", clipping);
  meter.style.setProperty("--rx-target", `${rxPercent(RX_PEAK_TARGET, bottom)}%`);
  meter.style.setProperty("--rx-level", `${rxPercent(loudest, bottom)}%`);
  meter.style.setProperty("--rx-peak", `${rxPercent(held.peak, bottom)}%`);
  meter.setAttribute("aria-valuemin", String(Math.round(bottom)));
  meter.setAttribute("aria-valuenow", String(Math.round(loudest)));
  meter.setAttribute("aria-valuetext", `${above} dB above the carrier, peak ${dbText(held.peak, 1)} dBFS${clipping ? ", clipping" : ""}`);
  const carrier = Number.isFinite(level.floor) ? `carrier ${dbText(level.floor)} dBFS` : "carrier not measured yet";
  meter.title = `${above} dB above the bar's start (${dbText(bottom)} dBFS): loudest 20 ms ${dbText(level.max)} dBFS, ${carrier}\n`
    + `Average ${dbText(level.avg)} dBFS · peak ${dbText(level.peak, 1)} dBFS · ${level.clips} clipped samples in the last second\n`
    + `Targets: average ${dbText(RX_AVG_TARGET)}, peak ${dbText(RX_PEAK_TARGET)} dBFS or lower, no clips`;
  meter.querySelector(".rx-read").textContent = `+${above} dB`;
  meter.querySelector(".rx-clip").hidden = !clipping;
}

function clearRxLevel(id) {
  rxHeld.delete(String(id));
  for (const card of repeaterCards(id)) restRxMeter(card); // js/repeater-card.js
}

// ---- Health dot (arakasi1/sm-elite#49) ----

// The websocket's repeater_health message: a repeater's own machine stats with the header pill's levels, or null
// when it publishes none. The server sends it only to pages that may see the pill's figures, so a page without
// them never draws a dot. Hover the dot for the figures; click or tap it to open them.
const repeaterHealth = new Map();
const HEALTH_DOT_WORDS = { ok: "normal", warn: "high", crit: "very high" };

function onRepeaterHealth(id, health) {
  if (health) repeaterHealth.set(String(id), health);
  else repeaterHealth.delete(String(id));
  for (const menu of document.querySelectorAll(`.health-dot-menu[data-node="${nodeAttr(id)}"]`)) paintHealthDot(menu);
}

// A new socket replays only the dots that are set, so one cleared while it was down must go first.
function resetRepeaterHealth() {
  repeaterHealth.clear();
  repaintHealthDots();
}

// Every dot again, as after the Display setting for °F or °C changes.
function repaintHealthDots() {
  for (const menu of document.querySelectorAll(".health-dot-menu")) paintHealthDot(menu);
}

// Fork feature (a slimmer panel, arakasi1/sm-elite#212): bare, the dot alone, with its figures in its tooltip, on a card
// without buttons (Pop out, the map-only page).
function healthDot(id, { bare = false } = {}) {
  if (bare) {
    const dot = document.createElement("span");
    dot.className = "health-dot-menu bare";
    dot.dataset.node = id;
    dot.innerHTML = '<span class="health-dot" role="img"></span>';
    paintHealthDot(dot);
    return dot;
  }
  const menu = document.createElement("details");
  menu.className = "menu health-dot-menu";
  menu.dataset.node = id;
  menu.innerHTML = `<summary class="health-dot"></summary><div class="menu-panel health-detail"></div>`;
  menu.addEventListener("toggle", () => {
    if (!menu.open) return;
    // The panel hangs left from the dot; near the left edge (a phone's first column) slide it back on screen.
    const panel = menu.querySelector(".menu-panel");
    panel.style.right = "";
    const left = panel.getBoundingClientRect().left;
    if (left < 8) panel.style.right = `${left - 8}px`;
  });
  paintHealthDot(menu);
  return menu;
}

function healthDotRows(health) {
  const levels = health.levels || {};
  const rows = [];
  const add = (label, value, level) => rows.push({ label, value, level: level || "ok" });
  if (health.temp_c !== undefined) add("CPU temperature", healthTempLabel(health.temp_c), levels.temp);
  if (health.load) add("Load", `${health.load.join(" · ")} (${plural(health.cores || 1, "core")})`, levels.load);
  if (health.disk_pct !== undefined) add("Disk", `${health.disk_pct}% used`, levels.disk);
  if (health.uptime) add("Uptime", health.uptime);
  return rows;
}

function paintHealthDot(menu) {
  const health = repeaterHealth.get(menu.dataset.node);
  menu.hidden = !health;
  if (!health) {
    menu.open = false;
    return;
  }
  const level = health.levels?.level || "ok";
  const rows = healthDotRows(health);
  const dot = menu.querySelector(".health-dot");
  dot.className = `health-dot ${level}`;
  dot.setAttribute("aria-label", `Machine health ${HEALTH_DOT_WORDS[level] || "normal"}`);
  dot.title = ["Machine stats this node publishes",
    ...rows.map((row) => `${row.label}: ${row.value}${HEALTH_WORDS[row.level] ? ` (${HEALTH_WORDS[row.level]})` : ""}`)].join("\n");
  const panel = menu.querySelector(".menu-panel");
  if (!panel) return; // a bare dot (healthDot)
  const list = document.createElement("dl");
  for (const row of rows) {
    const term = document.createElement("dt");
    term.textContent = row.label;
    const value = document.createElement("dd");
    value.className = row.level;
    value.textContent = HEALTH_WORDS[row.level] ? `${row.value} · ${HEALTH_WORDS[row.level]}` : row.value;
    list.append(term, value);
  }
  const note = document.createElement("p");
  note.className = "muted small";
  note.textContent = "Machine stats this node publishes";
  panel.replaceChildren(list, note);
}

// ---- Hub cards ----

function hubCard(id) {
  return $("hub-cards").querySelector(`.hub-card[data-hub="${nodeAttr(id)}"]`);
}

function hubCardFor(id) {
  let card = hubCard(id);
  if (card) return card;
  card = document.createElement("article");
  card.className = "panel hub-card";
  card.dataset.hub = id;
  card.innerHTML = `
    <header><h2 class="hub-name"></h2><span class="hub-meta muted"></span><span class="hub-actions"></span></header>
    <p class="on-air"></p>
    <p class="hub-next" hidden></p>
    <p class="hub-counts" hidden></p>
    <table class="hub-conns">
      <thead><tr><th>Node</th><th>Connected</th><th>Last talked</th><th class="row-actions"></th></tr></thead>
      <tbody class="ours"></tbody>
      <tbody class="outside"></tbody>
    </table>`;
  card.querySelector(".hub-name").replaceChildren(...labeled(id, id));
  card.querySelector(".hub-name").after(scheduleFlag(id)); // Fork feature (failure flags): js/schedule-flags.js
  if (hubTabsOn()) { // Fork feature (stats and buttons in the hub box, arakasi1/sm-elite#211): js/hub-box.js
    card.querySelector(".hub-counts").remove();
    card.querySelector(".on-air").remove(); // Fork feature (a slimmer panel, arakasi1/sm-elite#212): the map shows who talks
    hubCardBox(card, id);
  } else {
    fillHubVerbs(card, id); // Fork feature (manager verbs): js/verbs.js
    fillHubMenu(card, id); // Fork feature (Advanced drawer): js/advanced.js
    scheduledLinksMenu(card, id, "hub"); // Fork feature (scheduled links): js/scheduled-links.js
    netmapMenu(card, id, "hub"); // Fork feature (network map): js/netmap.js
  }
  insertInOrder($("hub-cards"), card, id, "hub");
  paintNextLink(card); // Fork feature (next scheduled link): js/scheduled-links.js
  paintHubCounts(card);
  return card;
}

function renderHubCard(snap) {
  const card = hubCardFor(snap.node);
  const conns = snap.online ? snap.conns || [] : [];
  // Fork feature (joined hubs share one map, arakasi1/sm-elite#213): a join in its seconds of grace keeps it linked.
  const empty = !conns.length && !hubJoined(snap.node);
  card.classList.toggle("hub-empty", empty);
  // Fork feature (a slimmer panel, arakasi1/sm-elite#212): with the maps, a linked hub's count and line are its map's.
  card.querySelector(".hub-meta").textContent = !snap.online
    ? snap.error || "offline"
    : empty ? "No connections" : hubTabsOn() ? "" : `${conns.length} connected`;
  const air = card.querySelector(".on-air");
  if (air) renderOnAir(air, networkLive.view?.on_air?.[snap.node] || []);
  const seen = new Set();
  const favorites = favoriteNodes(); // Fork feature (favorite rows): once for the card's rows
  for (const conn of conns) {
    const id = String(conn.node);
    seen.add(id);
    renderHubRow(card, snap.node, conn, favorites);
  }
  const table = hubParts(card).conns; // Fork feature (joined hubs): another hub's table may be in this card (js/hub-panels.js)
  for (const row of table.querySelectorAll("tbody tr")) {
    if (!seen.has(row.dataset.node)) row.remove();
  }
  alignWho(table); // Fork feature (name columns)
  paintOpenHubUnplaced(card); // Fork feature (open hubs, arakasi1/sm-elite#248): js/open-hub-marks.js
  renderHubTabs(card); // Fork feature (network map): js/hub-tabs.js
  placeHubRepeaters(card); // Fork feature (the strip goes, arakasi1/sm-elite#210): js/repeater-sections.js
}

function renderOnAir(line, origins) {
  line.classList.toggle("live", origins.length > 0);
  if (!origins.length) {
    line.textContent = "Quiet";
    return;
  }
  // Fork feature (app and RF in tags): an RF origin and an app user carry the same tags as the hub table.
  const parts = ["On the air: "];
  origins.forEach((origin, index) => parts.push(...(index ? [", "] : []), ...originParts(origin)));
  line.replaceChildren(...parts);
}

function originParts(origin) {
  // Fork feature (bridges, arakasi1/sm-elite#228): a bridge's talk didn't come in on a radio (js/bridge-card.js).
  // Fork feature (digital talkers, arakasi1/sm-elite#227): who that is, where the bridge's log says.
  const digital = digitalTalkerParts(networkLive.view?.talkers?.[String(origin.node)]);
  const rf = onRadio(origin.node) ? [" ", rfInTag()] : digital;
  if (origin.kind === "rf") return [labelBesideFrequency(origin.node) || origin.node, ...frequencyParts(origin.node), ...rf];
  const label = nodeLabel(origin.node);
  if (label) return [label, ...digital];
  const [name, extra] = outsideName(origin.node, origin.desc);
  return extra === "app" ? [name, " ", tag("app", "app-tag")] : [extra ? `${name} ${extra}` : name];
}

// Fork feature (tags first, arakasi1/sm-elite#109, #112): hub rows and Last heard read the same way on every row: who
// it is (the site or partner tag, or the link class), the node number, the name, then the rest (frequency and tone,
// the description, the ISP, the stats links, a link note; #113), then how the audio came in (RF in, app). Each tag is
// followed by a space; a missing one (null) leaves nothing.
function tagsFirst(...tags) {
  return tags.filter(Boolean).flatMap((item) => [item, " "]);
}

// Fork feature (one tag for who it is, arakasi1/sm-elite#112): a node's site or partner tag already says it's
// Club or Partner, so that class is left out beside it. Linked, Member and Visitor say how it's linked and stay.
function whoTags(id, linkClass) {
  const site = siteTag(id);
  return [site, site && (linkClass === "club" || linkClass === "partner") ? null : classTag(linkClass)];
}

// Fork feature (app last, arakasi1/sm-elite#112): an app user's tag ends the row's first line, where RF in sits.
function appTagLast() {
  return ["\u00a0", tag("app", "app-tag")];
}

// What follows one of our nodes', or a partner's, number: its label as the strong text, then the rest
// ("Ridge Hill · 147.300 · PL 100.0"). A node with no label is the rest alone, or nothing. Where its frequency shows
// as well, the caller gives the label to use (labelBesideFrequency).
function nameParts(id, rest = "", label = nodeLabel(id)) {
  if (!label) return rest ? [rest] : [];
  const name = document.createElement("strong");
  name.textContent = label;
  return [name, ...(rest ? [` · ${rest}`] : [])];
}

// Fork feature (name columns, arakasi1/sm-elite#114): a hub row's or Last heard's From cell in three parts: the tags,
// the number, then the name and everything after it. Wider than 640 px they line up in columns down the table
// (css/network.css, with alignWho below); on a phone they stack (#115). The key's samples run them on as one line,
// except on a phone.
// An app user has no number, so their callsign starts the name part.
function whoColumns(tags, number, name) {
  const box = document.createElement("span");
  box.className = "who-cols";
  for (const [className, parts] of [["who-tags", tags], ["who-number", number], ["who-name", name]]) {
    const part = document.createElement("span");
    part.className = className;
    part.append(...parts);
    box.append(part);
  }
  return box;
}

// Fork feature (stacked rows, arakasi1/sm-elite#115): the name part in groups: the name and what reads with it
// (frequency and tone, a description), the rest (the ISP, the stats links, a link note), and how the audio came in
// (RF in, app), last on a phone too. On a phone the row stacks, and the stylesheet hides the dot that would start the
// name's line. An empty group is left out.
function whoGroups(main, more, how) {
  return [["who-main", main], ["who-more", more], ["who-how", how]].filter(([, parts]) => parts.length).map(([className, parts]) => {
    const group = document.createElement("span");
    group.className = className;
    group.append(...parts);
    return group;
  });
}

// The dot between a number and what follows it, which stays with the number in a narrow column. In columns, where
// it would start the name column, the stylesheet hides it.
function whoDot() {
  const dot = document.createElement("span");
  dot.className = "who-dot";
  dot.textContent = "\u00a0· ";
  return dot;
}

// The tags' and numbers' columns are as wide as their widest in the table, so every name starts at one place.
// Where that leaves the name too little room (Last heard beside the hub cards), the name starts a line of its own
// under the tags and number instead. Run after a table's rows are drawn; a phone stacks the parts instead.
const WHO_COLUMNS = matchMedia("(min-width: 641px)");
const WHO_NAME_MIN = 8; // rem

function alignWho(table) {
  if (!WHO_COLUMNS.matches || !table?.getClientRects().length) return;
  const boxes = table.querySelectorAll(".who-cols");
  if (!boxes.length) return;
  let tags = 0;
  let number = 0;
  for (const box of boxes) {
    tags = Math.max(tags, box.children[0].getBoundingClientRect().width);
    number = Math.max(number, box.children[1].getBoundingClientRect().width);
  }
  for (const [name, width] of [["--who-tags", tags], ["--who-number", number]]) {
    const value = `${Math.ceil(width)}px`;
    if (table.style.getPropertyValue(name) !== value) table.style.setProperty(name, value);
  }
  table.classList.remove("who-stacked");
  const room = boxes[0].children[2].getBoundingClientRect().width;
  const rem = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
  table.classList.toggle("who-stacked", room < WHO_NAME_MIN * rem);
}

function alignAllWho() {
  for (const table of document.querySelectorAll(".hub-conns")) alignWho(table);
  if (document.querySelector("#heard .who-cols")) renderHeard(); // Last heard's rows are fitted to its column after
}

WHO_COLUMNS.addEventListener("change", alignAllWho);
document.fonts?.addEventListener?.("loadingdone", alignAllWho); // a theme's font changes the tags' widths
// A wider or narrower window changes the room for names, and a quiet page draws no rows to notice it.
let whoWidth = innerWidth;
let whoQueued = false;
addEventListener("resize", () => {
  if (whoQueued || !WHO_COLUMNS.matches) return;
  whoQueued = true;
  requestAnimationFrame(() => {
    whoQueued = false;
    if (innerWidth === whoWidth) return;
    whoWidth = innerWidth;
    alignAllWho();
  });
});

// Fork feature (site tag): a labeled node's site or partner tag as the page draws it, or null.
function siteTag(id) {
  const text = nodeLabel(id) && nodeTag(id);
  if (!text) return null;
  const badge = tag(text, "op-tag");
  tintSiteTag(badge); // Fork feature (site tag colors)
  // The site's own tag is its own tooltip; "run by" is for partners.
  // Fork feature (bridges, arakasi1/sm-elite#223): a partner's bridge says so.
  const kind = { hub: "Hub", bridge: "Bridge" }[networkNode(id)?.role] || "Repeater";
  badge.title = networkNode(id)?.operator ? `${kind} run by ${text}` : text;
  return badge;
}

// A Last heard row for a repeater's own receiver, also the key's sample of one: "[HDC] 1990 · Ridge Hill 147.300 RF in".
// RF in stays on the frequency's line in a narrow column.
function rfOriginParts(id, digital = []) {
  const label = labelBesideFrequency(id, nodeTag(id), id);
  // Fork feature (stacked rows; bridges, arakasi1/sm-elite#228: no RF in on a bridge's, js/bridge-card.js)
  const name = whoGroups([whoDot(), ...nameParts(id, "", label), ...frequencyParts(id)], [], onRadio(id) ? ["\u00a0", rfInTag()] : digital);
  return [whoColumns(tagsFirst(siteTag(id)), [id], name)]; // Fork feature (name columns)
}

// Fork feature (tags first, arakasi1/sm-elite#109, #112): Last heard's From cell with roles is who it is, its number
// and name, the rest, then how the audio came in (RF in, app). Called by app.js's heardOriginCells.
function heardWho(entry) {
  // Fork feature (site tag, frequency in Last heard, RF in tag; digital talkers, arakasi1/sm-elite#227: js/bridge-card.js)
  if (entry.kind === "local") return rfOriginParts(entry.node, digitalTalkerParts(entry));
  const source = String(entry.source);
  // Fork feature (app and RF in tags): an app user wears the hub table's "app" tag, not "Direct client".
  const app = outsideName(source, entry.desc)[1] === "app";
  // Fork feature (name columns, arakasi1/sm-elite#114): the tags, the number, then the name and the rest, in three
  // parts. The label is the button, or the number (an app user's callsign) when there is none.
  const node = (text, pick) => {
    const span = document.createElement("span");
    span.className = "node";
    span.append(text);
    ownerTitle(span, entry.source); // Fork feature (callsign names)
    const [target] = pick ? pickTarget(span) : [span]; // Fork fix (keyboard targets): the handler goes on the button
    target.addEventListener("click", () => chooseTarget(entry.source));
    return target;
  };
  const label = nameParts(source);
  const id = [node(source, !label.length)];
  const rest = label.length ? [whoDot(), node(label[0], true)] : [];
  if (app) rest.push(...id);
  // Fork feature (linked wording): a Linked node can be many stations, not one: "1983 (+12 linked)".
  if (entry.class === "linked" && entry.linked > 0) rest.push(tag(` (+${entry.linked} linked)`, "linked-count"));
  if (!app && entry.desc) {
    const dot = whoDot();
    dot.classList.add("muted");
    rest.push(dot, tag(entry.desc, "muted"));
  }
  // Fork feature (link ISPs, ISP in parentheses: js/isp.js; stats links; app last; stacked rows)
  const name = whoGroups(rest, [...heardIspParts(entry, true), ...statsLinks(entry.source)], app ? appTagLast() : []);
  name.push(...nameLine(entry.source, entry.class)); // Fork feature (callsign names): js/callsigns.js
  // Fork feature (site tag, link classes, one tag for who it is)
  return [whoColumns(tagsFirst(...whoTags(source, entry.class)), app ? [] : id, name)];
}

// Fork fix (Last heard's Length, arakasi1/sm-elite#121): Last heard's When on every site, whenLabel's text with an
// older row's date in an element of its own, so a role site's Last heard beside the hub cards can put the date on a
// line above the time (css/network.css). Called by app.js's renderHeard.
function whenParts(epoch) {
  const label = whenLabel(epoch);
  const day = new Date(epoch * 1000).toLocaleDateString([], { month: "short", day: "numeric" });
  if (!label.startsWith(`${day} `)) return [label];
  const date = document.createElement("span");
  date.className = "when-date";
  date.textContent = day;
  return [date, label.slice(day.length)];
}

// Fork feature (app and RF in tags): audio that came in on a repeater's own receiver.
function rfInTag() {
  const span = tag("RF in", "rf-tag");
  span.title = "Came in on this repeater's own receiver";
  return span;
}

// An app user is a callsign with an "app" tag; a node is its number and its callsign when the description has one.
function outsideName(id, desc) {
  if (!/^\d+$/.test(id)) return [id, "app"];
  const call = String(desc || "").split(/\s+/)[0];
  return CALLSIGN.test(call) ? [id, call] : [id];
}

// Fork feature (stats links): small links from a node number to AllStarLink's stats page and
// bubble chart of the whole linked tree. Plain links, so the dashboard fetches nothing. Only a
// numeric id is an AllStar node; an app user's callsign has no stats page, so it gets no links.
const STATS_BASE = "https://stats.allstarlink.org/stats/";

function statsLinks(id) {
  const text = String(id);
  if (!/^\d+$/.test(text)) return [];
  const make = (label, path, title) => {
    const link = document.createElement("a");
    link.className = "stats-link";
    link.href = `${STATS_BASE}${text}${path}`;
    link.target = "_blank";
    link.rel = "noopener";
    link.textContent = label;
    link.title = title;
    // The row or cell underneath puts the node in Target on a click; a link only opens its page.
    link.addEventListener("click", (event) => event.stopPropagation());
    link.addEventListener("dblclick", (event) => event.stopPropagation());
    return link;
  };
  const box = document.createElement("span");
  box.className = "stats-links";
  box.append(
    make("stats", "", `AllStarLink's page for node ${text}, with its live connections`),
    " ",
    make("map", "/networkMap", `AllStarLink's bubble chart of everything linked to node ${text}`),
  );
  return [" ", box];
}

// Fork feature (ISP in parentheses, arakasi1/sm-elite#113): one of our own repeaters (role = repeater, with the site
// tag). Its hub rows have no stats links: everyone here knows it. A partner's keep theirs.
function ownRepeater(id) {
  return networkRole(id) === "repeater" && Boolean(networkNode(id)?.site_tag);
}

// Fork feature (ISP in parentheses, arakasi1/sm-elite#113): the links our own repeater's hub rows lost, in its tile's
// ⋯ menu, for everyone who saw them there. Named for AllStarLink so they don't read as the network map's own menu item.
function tileStatsMenu(tile, id) {
  const text = String(id);
  if (!ownRepeater(text) || !/^\d+$/.test(text)) return;
  const name = nodeLabel(text) || text;
  const menu = actionsMenu(tile, text, "tile", `AllStarLink's pages for ${name}`); // js/verbs.js
  const item = (label, path, title) => {
    const link = document.createElement("a");
    link.className = "menu-item";
    link.setAttribute("role", "menuitem");
    link.href = `${STATS_BASE}${text}${path}`;
    link.target = "_blank";
    link.rel = "noopener";
    link.textContent = label;
    link.title = title;
    link.addEventListener("click", () => {
      menu.open = false;
    });
    return link;
  };
  menu.querySelector(".menu-panel").append(
    item("AllStarLink stats", "", `AllStarLink's page for node ${text}, with its live connections (new tab)`),
    item("AllStarLink map", "/networkMap", `AllStarLink's bubble chart of everything linked to node ${text} (new tab)`),
  );
}

function renderHubRow(card, hub, conn, favorites = favoriteNodes()) {
  const id = String(conn.node);
  const kind = networkRole(id) || "outside";
  const table = hubParts(card).conns; // Fork feature (joined hubs): another hub's table may be in this card (js/hub-panels.js)
  let row = table.querySelector(`tbody tr[data-node="${nodeAttr(id)}"]`);
  if (row && row.dataset.kind !== kind) {
    row.remove();
    row = null;
  }
  if (!row) {
    row = document.createElement("tr");
    row.dataset.node = id;
    row.dataset.kind = kind;
    row.innerHTML = "<td class='who'></td><td class='for'></td><td class='talked'></td><td class='row-actions'></td>";
    row.title = "Click to put this node in Target";
    row.addEventListener("click", (event) => {
      if (event.target.closest(".row-actions")) return;
      if (operator()) setLocalNode(hub);
      chooseTarget(id);
    });
    fillRowVerbs(card, row, hub, id); // Fork feature (manager verbs): js/verbs.js
    if (kind === "outside") {
      table.querySelector("tbody.outside").append(row);
    } else {
      // Repeaters first, then any of our hubs linked in, each in config order.
      const ours = table.querySelector("tbody.ours");
      const rank = (item) => (item.dataset.kind === "repeater" ? 0 : 1);
      const later = [...ours.children].find((other) => rank(row) - rank(other) < 0
        || (rank(row) === rank(other) && compareNodes(id, other.dataset.node) < 0));
      ours.insertBefore(row, later || null);
    }
  }
  const who = row.querySelector(".who");
  const { columns, end } = hubRowWho(hub, conn);
  if (end) columns.append(end);
  who.replaceChildren(columns);
  ownerTitle(who, id);
  const { connected, talked, note } = hubRowTimes(hub, conn);
  row.querySelector(".for").textContent = connected;
  const cell = row.querySelector(".talked");
  cell.textContent = talked;
  if (note) cell.title = note;
  else cell.removeAttribute("title");
  row.classList.toggle("keyed", Boolean(conn.ptt));
  row.classList.toggle("favorite", favorites.has(id)); // Fork feature (favorite rows)
  row.classList.toggle("connecting", String(conn.state || "").toUpperCase() === "CONNECTING");
  row.classList.toggle("selected", id === state.target);
}

// Fork feature (network map details, arakasi1/sm-elite#188): what a hub's row says about one of its links, for the row
// and for the details of the same link on the network map (js/netmap-details.js), so the two can't differ: who it is,
// in the three parts of a name column, and the line below it for a link a scheduled link made, or null. `pick` makes
// the name the row's button.
function hubRowWho(hub, conn, pick = pickTarget) {
  const id = String(conn.node);
  const kind = networkRole(id) || "outside";
  // Fork feature (tags first, arakasi1/sm-elite#109, #112): who it is, the number and name, the rest, then app.
  // Fork feature (name columns, arakasi1/sm-elite#114): in three parts, the number apart from the name.
  let number = id;
  let named;
  let app = false;
  if (kind === "outside") {
    const [name, extra] = outsideName(id, "");
    app = extra === "app";
    if (app) number = "";
    // Fork feature (directory tones): an outside node's tone from AllStarLink's directory, after its description.
    const rest = [app ? name : conn.desc, conn.tone && toneText(conn.tone)].filter(Boolean).join(" · ");
    named = rest ? [rest] : [];
  } else {
    // Fork feature (repeater frequency, tone): one of our nodes' frequency and tone follow its name.
    named = nameParts(id, frequencyLine(id), labelBesideFrequency(id, nodeTag(id), id));
  }
  const scheduled = conn.class === "linked" ? scheduledLinkTag(hub, id) : null; // Fork feature (scheduled links)
  const tags = tagsFirst(...(scheduled ? [scheduled] : whoTags(id, conn.class))); // Fork feature (one tag for who it is)
  // Fork feature (ISP in parentheses, arakasi1/sm-elite#113): the ISP follows the description, before the links.
  // Our own repeaters' rows have none; their tiles' menus do.
  const links = ownRepeater(id) ? [] : statsLinks(id); // Fork feature (stats links)
  // Fork fix (keyboard targets): the name is the button, or the number when nothing follows it.
  const numbered = !number ? [] : named.length ? [number] : pick(number);
  const shown = named.length ? [...(number ? [whoDot()] : []), ...pick(...named)] : [];
  const unusual = [conn.state, conn.mode]
    .filter((value) => value && value !== USUAL_STATE && value !== USUAL_MODE)
    .map((value) => value.toLowerCase());
  const notes = [...new Set(unusual)].flatMap((value) => [" ", tag(value, "conn-note")]);
  // Fork feature (app last, stacked rows): app ends the row, on a phone too.
  // Fork feature (open hubs, arakasi1/sm-elite#248): on an open hub, the count behind it after the notes (js/open-hub-marks.js).
  const name = whoGroups(shown, [...linkIspParts(hub, id), ...links, ...notes, ...openHubMark(hub, id)], app ? appTagLast() : []);
  // Fork feature (callsign names): an app user's or a node owner's name on a line of its own (js/callsigns.js).
  const columns = whoColumns(tags, numbered, [...name, ...nameLine(id, conn.class)]);
  // Fork feature (scheduled link countdown, arakasi1/sm-elite#172, #178): when it ends (js/link-ends.js); a row between two
  // of our own nodes has the name there too (js/scheduled-links.js).
  const end = kind === "outside" ? scheduled && scheduledLinkEnd(hub, id) : scheduledLinkLine(hub, conn);
  return { columns, end };
}

// The same for a link's times: how long it has been up, when its node last talked, and a note on that or "".
function hubRowTimes(hub, conn) {
  // Fork feature (not since joining): when a quiet link's node last talked on this hub, from Last heard.
  const before = conn.ptt ? null : networkLive.view?.last_keyup?.[hub]?.[String(conn.node)];
  const talked = conn.ptt ? "Talking" : lastTalked(conn.since_unkey, before);
  return {
    connected: connectedFor(conn.elapsed), talked,
    note: talked === SINCE_CONNECTING ? `Last talked here ${agoLabel(before)}, before this link joined` : "",
  };
}

// ---- Today's counters (fork feature: daily totals) ----

// The websocket's today message: {day, qso_quiet_seconds, nodes: {id: {keyups, kerchunks, talk_seconds, ...}}}.
function onToday(today) {
  networkLive.today = today;
  for (const tile of document.querySelectorAll("#strip .tile, .rcard[data-card]")) paintTileCounts(tile); // js/repeater-card.js
  for (const card of $("hub-cards").querySelectorAll(".hub-card")) paintHubCounts(card);
  for (const box of document.querySelectorAll(".hub-box[data-hub-box]")) paintHubBox(box); // Fork feature (hub box): js/hub-box.js
}

function todayFor(id) {
  return networkLive.today?.nodes?.[String(id)] || null;
}

// One figure per line: RX time is its receiver's talk time, TX time its transmitter's air time (tx_seconds).
function paintTileCounts(tile) {
  const counts = todayFor(repeaterCardId(tile)); // js/repeater-card.js
  const figures = tile.querySelector(".tile-counts");
  figures.hidden = !counts;
  if (!counts) return;
  const show = (name, text) => { figures.querySelector(`[data-figure="${name}"]`).textContent = text; };
  show("keyups", String(Number(counts.keyups) || 0));
  show("kerchunks", String(Number(counts.kerchunks) || 0));
  show("rx-time", talkClock(counts.talk_seconds));
  show("tx-time", talkClock(counts.tx_seconds));
  paintTileUnanswered(figures, repeaterCardId(tile), counts);
  netmapCardCheck(tile); // Fork feature (full repeater cards on the map): Unanswered makes a card on the map taller
}

// Fork feature (unanswered key-ups): a repeater has a figure of its own while it's in no hub; in one, the hub card has
// it. So the line shows while the repeater is in none, or when it was in none earlier today and calls went unanswered.
function paintTileUnanswered(figures, id, counts) {
  const hubs = state.network?.repeaters?.[id]?.hubs; // undefined or null until its links are known
  const label = figures.querySelector('[data-label="unanswered"]');
  const figure = figures.querySelector('[data-figure="unanswered"]');
  figure.textContent = String(Number(counts.unanswered) || 0);
  label.title = `Key-ups on its own receiver today while it was in no hub that nobody answered: ${unansweredNote(networkLive.today.qso_quiet_seconds)}. In a hub, they count on the hub's card`;
  label.hidden = figure.hidden = typeof counts.unanswered !== "number" || (!counts.unanswered && hubs?.length !== 0);
}

function paintHubCounts(card) {
  const counts = todayFor(card.dataset.hub);
  const line = card.querySelector(".hub-counts");
  if (!line) return; // Fork feature (hub box): the box has them
  line.hidden = !counts || counts.transmission_seconds === undefined; // only hubs have it
  if (line.hidden) return;
  line.textContent = `Today ${plural(counts.qsos, "QSO")}${qsoLengths(counts)}${unansweredLabel(counts)} · ${keyupsLabel(counts)} · ${talkClock(counts.transmission_seconds)} talk`;
  const quiet = networkLive.today.qso_quiet_seconds;
  line.title = `Since midnight: QSOs, unanswered key-ups, the key-ups and kerchunks this hub heard directly, outside talkers included, and how long they lasted. ${qsoNote(quiet)}. ${TYPICAL_QSO}. An unanswered key-up has ${unansweredNote(quiet)}.`;
}

// Fork feature (QSO lengths): how long the hub's QSOs ran, after their count: " (longest 42:10, typical 3:20)", or just
// the length of the only one.
function qsoLengths(counts) {
  const longest = Number(counts.qso_longest_seconds) || 0;
  if (!longest) return "";
  if (Number(counts.qsos) === 1) return ` (${talkClock(longest)})`;
  return ` (longest ${talkClock(longest)}, typical ${talkClock(counts.qso_typical_seconds)})`;
}

const TYPICAL_QSO = "A typical QSO is the middle one by length: half ran longer, half shorter";

// Fork feature (unanswered key-ups): " · 3 unanswered"; nothing where today's weren't counted.
function unansweredLabel(counts) {
  return typeof counts.unanswered === "number" ? ` · ${counts.unanswered} unanswered` : "";
}

function unansweredNote(quiet) {
  return `no other key-up within ${quietSpan(quiet)} before or after it, kerchunks left out`;
}

// "37 key-ups · 10 kerchunks": never one figure holding both. A hub's are what it heard directly, any other
// node's its own receiver's.
function keyupsLabel(counts) {
  const counted = (count, noun) => {
    const value = Number(count) || 0;
    return `${value.toLocaleString()} ${noun}${value === 1 ? "" : "s"}`;
  };
  return `${counted(counts.keyups, "key-up")} · ${counted(counts.kerchunks, "kerchunk")}`;
}

// What a QSO is, with the site's quiet (the server sends it wherever there are hubs).
function qsoNote(quiet) {
  return `A QSO is a stretch of at least two key-ups with ${quietSpan(quiet)} of quiet on either side, kerchunks left out`;
}

// The quiet that ends a QSO as "5 minutes"; a site with repeaters and no hubs isn't sent it.
function quietSpan(quiet) {
  const seconds = Math.round(Number(quiet));
  if (!seconds) return "the QSO quiet time";
  return seconds % 60 ? plural(seconds, "second") : plural(seconds / 60, "minute");
}

function plural(count, noun) {
  const value = Number(count) || 0;
  return `${value} ${noun}${value === 1 ? "" : "s"}`;
}

// Talk time as a clock: 6:12, or 1:06:12 past an hour.
function talkClock(seconds) {
  const total = Math.max(0, Math.round(Number(seconds) || 0));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const rest = String(total % 60).padStart(2, "0");
  return hours ? `${hours}:${String(minutes).padStart(2, "0")}:${rest}` : `${minutes}:${rest}`;
}

function tag(text, className) {
  const span = document.createElement("span");
  span.className = className;
  span.textContent = text;
  return span;
}

// Fork feature (favorite rows, arakasi1/sm-elite#101): the nodes in the Favorites list, whose rows in the hub table
// and Last heard take the Favorite activity color, on sites with node roles. Favorites come only to people logged in.
function favoriteNodes() {
  if (!state.boot?.network) return new Set();
  return new Set(state.favorites.filter((item) => !item.header).map((item) => String(item.node || "")).filter(Boolean));
}

// When the Favorites list loads or changes: mark the hub rows again, and draw Last heard again.
function paintFavoriteRows() {
  if (!state.boot?.network) return;
  const favorites = favoriteNodes();
  for (const row of document.querySelectorAll(".hub-conns tr[data-node]")) {
    row.classList.toggle("favorite", favorites.has(row.dataset.node));
  }
  renderHeard();
}

// Fork feature (site tag colors, arakasi1/sm-elite#101): a site tag with a color in site_tag_colors is filled with it,
// in black or white ink, whichever reads better on it (at least 4.58:1 for any color), so it reads in any theme.
function tintSiteTag(tag) {
  const color = state.boot?.site_tag_colors?.[tag.textContent];
  if (!color) return;
  tag.classList.add("tinted");
  tag.style.setProperty("--tag-fill", color);
  tag.style.setProperty("--tag-ink", contrast("#000000", color) >= contrast("#ffffff", color) ? "#000000" : "#ffffff");
}

// A link's class as a small tag, or null for a link with none (a site without roles, a link still connecting).
function classTag(name) {
  const known = LINK_CLASSES[name];
  if (!known) return null;
  const badge = tag(known[0], `class-tag class-${name}`);
  badge.title = linkClassMeaning(name);
  return badge;
}

// What a class means, for its tooltip and the key. Fork feature (bridges, arakasi1/sm-elite#223): a partner's bridge is
// Partner too, which is said only where a partner has one.
function linkClassMeaning(name) {
  const partnerBridge = (state.boot?.nodes || []).some((node) => node.role === "bridge" && node.operator);
  return name === "partner" && partnerBridge ? "A partner's hub, repeater or bridge" : LINK_CLASSES[name][1];
}

function connectedFor(elapsed) {
  const parts = String(elapsed || "").split(":").map(Number);
  if (parts.length !== 3 || parts.some(Number.isNaN)) return elapsed || "";
  return lengthLabel(parts[0] * 3600 + parts[1] * 60 + parts[2]);
}

// A link's timers start when it joins: with no key-up since, "Never" only when this hub has none from it on record.
function lastTalked(seconds, before) {
  if (seconds === null || seconds === undefined || Number(seconds) < 0) return before ? SINCE_CONNECTING : "Never";
  return `${lengthLabel(seconds)} ago`;
}

// Fork feature (labeled node buttons, arakasi1/sm-elite#116): a repeater's button above the tiles reads like its rows,
// its site or partner tag, its label, then its frequency ("[HDC] Ridge Hill 147.300"), so two repeaters that share a
// label can be told apart. Hubs, menu groups and a site with no roles keep the label alone (null).
function navButtonParts(id) {
  const node = networkNode(id);
  if (node?.role !== "repeater") return null;
  const badge = siteTag(id);
  badge?.removeAttribute("title"); // the button's own title says what a click does
  return [...tagsFirst(badge), labelBesideFrequency(id, nodeTag(id)) || node.id, ...frequencyParts(id)];
}
