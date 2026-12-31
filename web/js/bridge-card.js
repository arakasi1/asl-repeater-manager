// Fork feature (bridges, #223): a bridge (role = bridge, a DVSwitch node that carries a talkgroup into
// a hub) is drawn in the hub it is in, as a card of its own: on the hub's map beside its repeaters, in its List tab, in
// the map's "Not on a hub" band while it is in no hub (#272), and in the strip with the map off. One function builds it wherever it
// shows and one paints it, so the places can't differ. Like a repeater's card it is built once and patched in place,
// never rebuilt.
//
//   bridgeCard(id, { where, controls })   build a card. where: "strip" (a site with the map off), "map", "list" or
//                               "alone", as a repeater's card (js/repeater-card.js). controls: false leaves out the ⋯
//                               and its question slot (Pop out's page).
//   bridgeCards(id)             every live card of a bridge. Never a measuring sample (js/netmap-cards.js).
//   paintBridgeCard(card, snap) patch one card from its snapshot, or from what the map knows ({ id, online }).
//   renderBridge(snap)          network.js's renderNetworkSnapshot for a bridge.
//   onBridgeTunes(tunes)        the socket's bridge_tunes message: each bridge's mode and talkgroup.
//   paintBridgeLines()          every card's talkgroup line again; network.js calls it as the hubs' talkers change.
//
// Its slots: the header's .tile-name (its name and tag) and .tile-number ("Bridge · 1988"); .bcard-about, what the site
// says it carries (#285); .bcard-lines, for the talkgroup it is on (#228) and why it
// is out; .bcard-note, one line: its hub in the strip, the links the map has no line for, offline; and .tile-actions, for
// the questions of its ⋯, as on a repeater's card.
//
// Its ⋯ (#316), for operators and admins who may control it: Link to…, which offers our hubs only and is the server's
// Add asked from the bridge's side, then Disconnect, then Scheduled links… (#320), then DVSwitch… on a bridge with a
// DVSwitch side. A ⚠ before it says that a scheduled link of the bridge failed or was skipped (js/schedule-flags.js).
//
// What it carries (#285): nodes.ini's network, carries and bridged_to on the bridge, from the startup
// data. A line naming the modes it carries and the network, "DMR link to Demo Net" ("DMR/YSF link" with no network,
// "Link to Demo Net" with no carries), then a line per carries entry, "DMR TG 64999", and one per bridged_to entry,
// "Bridged to YSF DG-ID 20". They never change, so the card is built with them and its map sample measures them; they
// wrap rather than widen the column. On the map, the List tab, Pop out and phones, not in the strip with the map off;
// a bridge without the keys has no such lines.
//
// Why it is out (#230): while the dashboard keeps the bridge out of its hub, a line after the
// talkgroup's says so, from the network message's out: "Out while Hub is linked to 1986", "Out of Hub while Event 1 is
// linked to 1983" when a hub joined to it linked out, and "On its way back to Hub" once none does. Every page gets it, as
// it gets the map that shows those links. It is there only while it says something, on a bridge with no DVSwitch side
// too, and the map measures the card with it (NETMAP_SAMPLES.bridge). Though in no hub then, it is still drawn as its
// hub's (bridgeOutOf): in that hub's band on the map, with no line to it and a dashed edge, and in its List tab's row,
// not in the "Not on a hub" band; in the strip its note says "Out of Hub". onBridgeNetwork draws the maps again as that
// changes, since the map's own message comes apart from it.
// The same line says what it is kept in for, by someone's choice (#317), from the message's kept: "Kept in while Hub is
// linked to 1983". It is in its hub then, so nothing else on the card or the map changes.
//
// The talkgroup line (#228): on a bridge with a DVSwitch side (the startup data's dvswitch), always
// there, so a card never changes height as its talkgroup comes, goes or changes. An RX lamp, lit while someone on the
// talkgroup talks, which every page knows from the hubs' talkers (network_view's on_air), followed or not, and one that
// follows the bridge from its own receiver;
// then its mode and talkgroup, "DMR 64999", or that DVSwitch isn't answering. Someone who isn't logged in with
// public = limited is told the mode and talkgroup only, so a bridge that doesn't answer says nothing to them. Operators
// and admins who may control it get its DVSwitch panel from its ⋯; a bridge kept for admins shows operators its status.
//
// Who talks (#227): on a bridge that names its talkers (the startup data's names_talkers, from nodes.ini's
// talkers), that line says who instead of the talkgroup while they talk: "N0CALL via DMR". The name comes with the hubs'
// talkers (network_view's talkers) and goes with the lamp. Such a bridge has the line without a DVSwitch side too, and its
// map sample keeps room for a name in it, so a key-up neither resizes nor moves the card. digitalTalker makes the words for
// every place that names a talker: Last heard, a hub's on-the-air line, the map's, and an alert.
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
    <div class="bcard-about"></div>
    <div class="bcard-lines"></div>
    <p class="bcard-note" hidden></p>
    ${controls ? '<div class="tile-actions"></div>' : ""}`;
  const name = nameParts(id); // js/network.js
  const badge = siteTag(id);
  card.querySelector(".tile-name").replaceChildren(...(name.length ? name : [id]), ...(badge ? [" ", badge] : []));
  card.querySelector(".tile-number").textContent = `Bridge · ${id}`;
  if (where !== "strip") {
    card.querySelector(".bcard-about").replaceChildren(...bridgeAbout(id).map(({ text, kind }) =>
      Object.assign(document.createElement("p"), { className: kind, textContent: text })));
  }
  if (bridgeDvswitch(id) || networkNode(id)?.names_talkers) {
    card.querySelector(".bcard-lines").innerHTML = `
      <p class="bcard-tune"><span class="lamp lamp-rx" title="Someone on the talkgroup is talking">RX</span><span class="bcard-tg"></span></p>`;
    paintBridgeLine(card);
  }
  if (controls) fillBridgeMenu(card, id);
  return card;
}

function fillBridgeMenu(card, id) {
  if (!canCommand(id)) return;
  const label = nodeLabel(id) || id;
  const slot = card.querySelector(".tile-actions");
  const dvswitch = bridgeDvswitch(id);
  card.querySelector("header").append(scheduleFlag(id)); // js/schedule-flags.js
  const menu = actionsMenu(card, id, "tile", `Link or disconnect ${label}${dvswitch ? ", or its DVSwitch" : ""}`); // js/verbs.js
  menu.querySelector(".menu-panel").append(
    menuItem("Link to…", `Link ${label} to another of our hubs instead`, menu,
      () => openPicker({ kind: "bridge", node: id, title: `Link ${nodeName(id)} to…`, host: slot })),
    menuItem("Disconnect", `Take ${label} off every link, until someone links it again`, menu,
      (item) => runVerb("disconnect", { node: id }, slot, item)),
  );
  scheduledLinksMenu(card, id, "tile"); // js/scheduled-links.js
  if (!dvswitch) return;
  menu.querySelector(".menu-panel").append(
    menuItem("DVSwitch…", `The mode, talkgroup and status of ${label}`, menu, () => openDvswitchOn(id))); // js/app.js
}

// The hubs its Link to… offers: ours, partners' included, without the one it is in and those the person may not control
// (the server refuses those). One that links out is listed too: the server's question says where the bridge will be heard (#318).
function bridgePicks(id) {
  const linked = linkedTo(id); // js/verbs.js; a bridge this page doesn't follow has its hubs from the network message
  for (const hub of state.network?.bridges?.[String(id)]?.hubs || []) linked.add(String(hub));
  return (state.network?.hubs || []).filter((hub) => !linked.has(hub) && canCommand(hub));
}

// What the site says it carries, one entry per line ({ text, kind }, kind its class), or [] where it says nothing.
function bridgeAbout(id) {
  const { network_name: network = "", carries = [], bridged_to: bridged = [] } = networkNode(id) || {}; // js/app.js
  const modes = [...new Set(carries.map((entry) => entry.split(" ")[0]))];
  const kind = modes.length ? `${modes.join("/")} link` : network ? "Link" : "";
  return [
    ...(kind ? [{ text: network ? `${kind} to ${network}` : kind, kind: "bcard-kind" }] : []),
    ...carries.map((text) => ({ text, kind: "bcard-carries" })),
    ...bridged.map((text) => ({ text: `Bridged to ${text}`, kind: "bcard-bridged" })),
  ];
}

function bridgeDvswitch(id) {
  return (state.boot?.dvswitch || []).includes(String(id));
}

// Whether talk that came in on a node's own side is "RF in": not a bridge's, which has no radio, only the talkgroup.
// Last heard, a hub's on-the-air line and the map's talker line ask (js/network.js, js/netmap.js).
function onRadio(id) {
  return networkRole(id) !== "bridge";
}

// Who talks on a bridge's digital side, "N0CALL via DMR", from what the server says of them ({ talker, talker_mode }: a
// Last heard row, or an entry of network_view's talkers): "" where it names nobody. It comes from the bridge's log, so it
// goes on the page as text only.
function digitalTalker(entry) {
  return entry?.talker ? `${entry.talker}${entry.talker_mode ? ` via ${entry.talker_mode}` : ""}` : "";
}

function digitalTalkerOn(id) {
  return digitalTalker(networkLive.view?.talkers?.[String(id)]);
}

// The same as a part of a line, after the bridge's name: " · N0CALL via DMR", kept on one line; [] for nobody.
function digitalTalkerParts(entry) {
  const text = digitalTalker(entry);
  if (!text) return [];
  const who = document.createElement("span");
  who.className = "digital-talker";
  who.textContent = text;
  who.title = "Talking on the bridge's digital side";
  return [" · ", who];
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
  paintBridgeOut(card);
  const line = card.querySelector(".bcard-tune");
  if (!line) return;
  const id = card.dataset.card || card.dataset.bridge || card.dataset.sampleOf;
  const talking = bridgeTalking(id);
  // A map sample measures the room for the longest usual name, a seven-digit ID.
  const talker = networkNode(id)?.names_talkers && card.dataset.sampleOf ? digitalTalker({ talker: "0000000", talker_mode: "DMR" })
    : talking ? digitalTalkerOn(id) : "";
  const { text, offline } = talker ? { text: talker, offline: false } : bridgeTuneText(id);
  const tg = line.querySelector(".bcard-tg");
  tg.textContent = text;
  tg.title = text;
  line.classList.toggle("offline", offline);
  line.querySelector(".lamp").classList.toggle("on", talking);
}

// The hub the dashboard keeps a bridge out of, from the network message: "" while it isn't.
function bridgeOutOf(id) {
  return String(state.network?.bridges?.[String(id)]?.out?.hub || "");
}

// The socket's network message: every bridge's card says why it is out, and the maps are drawn again when the hub one
// is out of changed, as it moves the card into that hub's band or out of it.
let bridgeOutHubs = "";

function onBridgeNetwork() {
  paintBridgeLines();
  const hubs = JSON.stringify(Object.keys(state.network?.bridges || {}).map((id) => [id, bridgeOutOf(id)]));
  if (hubs === bridgeOutHubs) return;
  bridgeOutHubs = hubs;
  if (netmapState.data) netmapDrawAll(); // js/netmap.js
}

// Why it is out, from the network message: "" while the dashboard isn't keeping it out.
function bridgeOutText(id) {
  const out = state.network?.bridges?.[String(id)]?.out;
  if (!out) return "";
  const hub = nodeLabel(out.hub) || out.hub;
  if (!out.remote) return `On its way back to ${hub}`;
  if (out.source === out.hub) return `Out while ${hub} is linked to ${out.remote}`;
  return `Out of ${hub} while ${nodeLabel(out.source) || out.source} is linked to ${out.remote}`;
}

// Which outside links it is kept in for, from the network message: "" for none.
function bridgeKeptText(id) {
  const kept = state.network?.bridges?.[String(id)]?.kept || [];
  const links = kept.map(({ source, remote }) => `${nodeLabel(source) || source} is linked to ${remote}`);
  return links.length ? `Kept in while ${links.join(" and ")}` : "";
}

// The line after the talkgroup's, made and dropped as the reason comes and goes, so .bcard-lines with nothing in it hides.
function paintBridgeOut(card) {
  const id = card.dataset.card || card.dataset.bridge || card.dataset.sampleOf;
  const lines = card.querySelector(".bcard-lines");
  let line = lines.querySelector(".bcard-out");
  const text = bridgeOutText(id) || bridgeKeptText(id);
  if (!text) {
    line?.remove();
  } else {
    if (!line) {
      line = document.createElement("p");
      line.className = "bcard-out";
      lines.append(line);
    }
    line.textContent = text;
    line.title = text;
  }
  bridgeCardCheck(card);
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

// Where a bridge is, from the network message: "In Hub", "Out of Hub" while the dashboard keeps it out, "Not in a
// hub", or "" while that is unknown.
function bridgeHubsText(id) {
  const hubs = state.network?.bridges?.[String(id)]?.hubs;
  if (!hubs) return "";
  const out = bridgeOutOf(id);
  if (!hubs.length && out) return `Out of ${nodeLabel(out) || out}`;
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
  card.classList.toggle("out", Boolean(at.out));
  netmapTotCard(card.querySelector(".tile-number"), node.tot); // js/netmap-timer.js (#377)
  const label = live.map.items.get(`node ${id}`)?.getAttribute("aria-label");
  // What it carries is on the card only, so its spoken name says it too (#285).
  if (label) card.setAttribute("aria-label", [label, ...bridgeAbout(id).map((line) => line.text)].join(", "));
}

function bridgeCardShape(card) {
  return `${card.querySelector(".bcard-note").hidden ? "0" : "1"}${card.querySelector(".bcard-out") ? "1" : "0"}`;
}

// A card whose note line, or its reason for being out, came or went since its map was laid out: draw that map again,
// once for each change.
function bridgeCardCheck(card) {
  if (!card.netmapMap || card.dataset.shape === undefined) return;
  const shape = bridgeCardShape(card);
  if (shape === card.dataset.shape || shape === card.dataset.asked) return;
  card.dataset.asked = shape;
  netmapDrawSoon(card.netmapMap);
}

// bridge: a bridge's card, measured as netmap-cards.js measures a repeater's. Its width is what its name needs on one
// line; its height, at the column's width, with its note line or without, and with its reason for being out as the
// real card has it.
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
    paintBridgeLine(sample); // its talkgroup, for its width, and why it is out
    const out = sample.querySelector(".bcard-out");
    if (out) out.hidden = !width; // a long reason never widens the column: it is cut short
    sample.querySelector(".bcard-about").hidden = !width; // nor what it carries: that wraps (#285)
    return bridgeCardShape(sample);
  },
  shape: bridgeCardShape,
};
