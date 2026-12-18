// Fork feature (bridges, arakasi1/sm-elite#223): a bridge (role = bridge, a DVSwitch node that carries a talkgroup into
// a hub) is drawn in the hub it is in, as a card of its own: on the hub's map beside its repeaters, in its List tab, in
// the standalone section while it is in no hub, and in the strip with the map off. One function builds it wherever it
// shows and one paints it, so the places can't differ. Like a repeater's card it is built once and patched in place,
// never rebuilt.
//
//   bridgeCard(id, { where, controls })   build a card. where: "strip" (a site with the map off), "map", "list" or
//                               "alone", as a repeater's card (js/repeater-card.js). controls: false leaves out the ⋯
//                               (Pop out's page).
//   bridgeCards(id)             every live card of a bridge. Never a measuring sample (js/netmap-cards.js).
//   paintBridgeCard(card, snap) patch one card from its snapshot, or from what the map knows ({ id, online }).
//   renderBridge(snap)          network.js's renderNetworkSnapshot for a bridge.
//   onBridgeTunes(tunes)        the socket's bridge_tunes message: each bridge's mode and talkgroup.
//   paintBridgeLines()          every card's talkgroup line again; network.js calls it as the hubs' talkers change.
//
// Its slots: the header's .tile-name (its name and tag) and .tile-number ("Bridge · 1988"); .bcard-lines, for what the
// bridge carries (arakasi1/sm-elite#228), and later why it is out; and .bcard-note, one line: its hub in the strip, the
// links the map has no line for, offline.
//
// The talkgroup line (arakasi1/sm-elite#228): on a bridge with a DVSwitch side (the startup data's dvswitch), always
// there, so a card never changes height as its talkgroup comes, goes or changes. An RX lamp, lit while someone on the
// talkgroup talks, which every page knows from the hubs' talkers (network_view's on_air), followed or not, and one that
// follows the bridge from its own receiver;
// then its mode and talkgroup, "DMR 64999", or that DVSwitch isn't answering. Someone who isn't logged in with
// public = limited is told the mode and talkgroup only, so a bridge that doesn't answer says nothing to them. Operators
// and admins who may control it get its DVSwitch panel from the ⋯; a bridge kept for admins shows operators its status.
//
// A strip card carries data-bridge (pruneNetwork goes by it, as by a tile's data-repeater); the others data-card, which
// the rows of repeater cards order and prune by (js/repeater-sections.js). It is never an .rcard, so nothing that paints
// a repeater's lamps, meter or counts reaches it. In the strip and the rows of cards, bridges come after the repeaters
// (bridgesLast).
//
// Loaded after netmap-cards.js, whose NETMAP_SAMPLES it adds its sample to, and before app.js; uses network.js's,
// repeater-sections.js's and the netmap files' functions only when called. css/bridge-card.css.

function bridgeCard(id, { where = "strip", controls = true } = {}) {
  const card = document.createElement("article");
  card.className = "bcard";
  if (where === "strip") card.dataset.bridge = id;
  else card.dataset.card = id;
  card.dataset.where = where;
  card.innerHTML = `
    <header><div class="tile-title"><h3 class="tile-name"></h3><p class="tile-number"></p></div></header>
    <div class="bcard-lines"></div>
    <p class="bcard-note" hidden></p>`;
  const name = nameParts(id); // js/network.js
  const badge = siteTag(id);
  card.querySelector(".tile-name").replaceChildren(...(name.length ? name : [id]), ...(badge ? [" ", badge] : []));
  card.querySelector(".tile-number").textContent = `Bridge · ${id}`;
  if (bridgeDvswitch(id)) {
    card.querySelector(".bcard-lines").innerHTML = `
      <p class="bcard-tune"><span class="lamp lamp-rx" title="Someone on the talkgroup is talking">RX</span><span class="bcard-tg"></span></p>`;
    paintBridgeLine(card);
    if (controls && canCommand(id)) {
      const label = nodeLabel(id) || id;
      const menu = actionsMenu(card, id, "tile", `DVSwitch on ${label}`); // js/verbs.js
      menu.querySelector(".menu-panel").append(menuItem("DVSwitch…", `The mode, talkgroup and status of ${label}`, menu,
        () => openDvswitchOn(id))); // js/app.js
    }
  }
  return card;
}

function bridgeDvswitch(id) {
  return (state.boot?.dvswitch || []).includes(String(id));
}

// Whether talk that came in on a node's own side is "RF in": not a bridge's, which has no radio, only the talkgroup.
// Last heard, a hub's on-the-air line and the map's talker line ask (js/network.js, js/netmap.js).
function onRadio(id) {
  return networkRole(id) !== "bridge";
}

// {bridge: {online, mode, talkgroup}}, from the websocket's bridge_tunes message; limited_view leaves only mode and
// talkgroup for someone who isn't logged in.
let bridgeTunes = {};

function onBridgeTunes(tunes) {
  bridgeTunes = tunes || {};
  paintBridgeLines();
}

function paintBridgeLines() {
  for (const card of document.querySelectorAll(".bcard")) paintBridgeLine(card);
}

// What the line says: "DMR 64999", "DMR, not tuned", that DVSwitch isn't answering, or nothing while that is unknown.
function bridgeTuneText(id) {
  const entry = bridgeTunes[String(id)];
  if (!entry) return { text: "", offline: false };
  if (entry.online === false) return { text: "DVSwitch not answering", offline: true };
  if (entry.talkgroup) return { text: `${entry.mode || ""} ${entry.talkgroup}`.trim(), offline: false };
  return { text: entry.mode ? `${entry.mode}, not tuned` : "", offline: false };
}

// Someone on the talkgroup talks into a hub: the hub names the bridge among its talkers. Or, on a page that follows the
// bridge, its own receiver is keyed, as it is in no hub too.
function bridgeTalking(id) {
  const own = repeaterWatched(id) ? state.nodes.get(String(id)) : null; // js/repeater-card.js
  return Boolean(own?.online && own.rx_keyed)
    || Object.values(networkLive.view?.on_air || {}).some((origins) => origins.some((origin) => String(origin.node) === String(id)));
}

function paintBridgeLine(card) {
  const line = card.querySelector(".bcard-tune");
  if (!line) return;
  const id = card.dataset.card || card.dataset.bridge || card.dataset.sampleOf;
  const { text, offline } = bridgeTuneText(id);
  const tg = line.querySelector(".bcard-tg");
  tg.textContent = text;
  tg.title = text;
  line.classList.toggle("offline", offline);
  line.querySelector(".lamp").classList.toggle("on", bridgeTalking(id));
}

function bridgeCards(id) {
  const value = nodeAttr(id);
  return [...document.querySelectorAll(`#strip .bcard[data-bridge="${value}"], .bcard[data-card="${value}"]`)];
}

function paintBridgeCard(card, snap) {
  card.classList.toggle("offline", !snap.online);
  paintBridgeLine(card);
  paintBridgeNote(card, snap);
}

function renderBridge(snap) {
  if (hubTabsOn()) paintStandalone(); // js/repeater-sections.js
  else bridgeTile(snap.node);
  for (const card of bridgeCards(snap.node)) paintBridgeCard(card, snap);
}

function bridgeTile(id) {
  const found = $("strip").querySelector(`.bcard[data-bridge="${nodeAttr(id)}"]`);
  if (found) return found;
  const card = bridgeCard(id, { where: "strip" });
  bridgesLast($("strip"), card, id, "bridge");
  return card;
}

// Put a card in a row in config order, every bridge's after every repeater's. `key` is the data attribute with the node.
function bridgesLast(row, card, id, key) {
  const bridge = card.matches(".bcard");
  const later = [...row.children].find((other) => (other.matches(".bcard")
    ? !bridge || compareNodes(id, other.dataset[key]) < 0
    : !bridge && compareNodes(id, other.dataset[key]) < 0));
  row.insertBefore(card, later || null);
}

// Where a bridge is, from the network message: "In Hub", "Not in a hub", or "" while that is unknown.
function bridgeHubsText(id) {
  const hubs = state.network?.bridges?.[String(id)]?.hubs;
  if (!hubs) return "";
  return hubs.length ? `In ${hubs.map((hub) => nodeLabel(hub) || hub).join(", ")}` : "Not in a hub";
}

// The note line. In the strip: its hub, as a tile says, and offline with its error. Elsewhere what a repeater's card says
// beside its own figures (netmapCardNoteParts): links the map has no line for, hidden boxes, offline; and in the
// standalone section the links it has (standaloneNote).
function paintBridgeNote(card, snap) {
  const id = card.dataset.card || card.dataset.bridge;
  const note = card.querySelector(".bcard-note");
  let parts;
  if (card.dataset.where === "strip") {
    parts = [bridgeHubsText(id) || "Hub unknown", ...(snap.online ? [] : [snap.error || "offline"])];
  } else {
    parts = netmapCardNoteParts(id, card.netmapAt, card.netmapLive).parts; // js/netmap-cards.js
    if (card.dataset.where === "alone") parts.unshift(...[standaloneNote(id)].filter(Boolean)); // js/repeater-sections.js
  }
  note.replaceChildren(...parts.flatMap((part, index) => (index ? [" · ", part] : [part])));
  note.hidden = !note.childNodes.length;
  note.title = note.textContent;
  bridgeCardCheck(card);
}

// ---- On the map (js/netmap-cards.js) ----

// What a draw says about a bridge's card: its snapshot's, or the map's for one this page doesn't follow, then what only
// the map knows. It talks when the talkgroup's audio comes in, and hears what its hub sends it.
function netmapBridgePaint(card, node, at, live) {
  const id = node.id;
  card.netmapAt = at;
  card.netmapLive = live;
  paintBridgeCard(card, repeaterWatched(id) ? state.nodes.get(id) : node); // js/repeater-card.js
  const talking = live.talkers.has(id);
  card.classList.toggle("talker", talking);
  card.classList.toggle("hears", !talking && live.hearing.has(id));
  card.classList.toggle("selected", id === live.map.selected);
  card.classList.toggle("connecting", at.link?.mode === "connecting");
  const label = live.map.items.get(`node ${id}`)?.getAttribute("aria-label");
  if (label) card.setAttribute("aria-label", label);
}

function bridgeCardShape(card) {
  return card.querySelector(".bcard-note").hidden ? "0" : "1";
}

// A card whose note line came or went since its map was laid out: draw that map again, once for each change.
function bridgeCardCheck(card) {
  if (!card.netmapMap || card.dataset.shape === undefined) return;
  const shape = bridgeCardShape(card);
  if (shape === card.dataset.shape || shape === card.dataset.asked) return;
  card.dataset.asked = shape;
  netmapDrawSoon(card.netmapMap);
}

// bridge: a bridge's card, measured as netmap-cards.js measures a repeater's. Its width is what its name needs on one
// line; its height, at the column's width, with its note line or without.
NETMAP_SAMPLES.bridge = {
  build: (id, { controls }) => {
    const card = bridgeCard(id, { where: "map", controls });
    delete card.dataset.card; // not a live card (bridgeCards)
    card.dataset.sampleOf = id;
    return card;
  },
  prepare: (sample, id, { form, width, noted }) => {
    sample.dataset.form = form;
    const note = sample.querySelector(".bcard-note");
    note.textContent = noted ? "offline" : "";
    note.hidden = !noted || !width;
    paintBridgeLine(sample); // its talkgroup, for its width
    return bridgeCardShape(sample);
  },
  shape: bridgeCardShape,
};
