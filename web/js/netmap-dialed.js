// Fork feature (map while talking, arakasi1/sm-elite#256): on a map with cards (body.map-main, and the map-only page of a
// site with hubs), the node a hub dialed out to (class Linked: the net or hub it is visiting) is drawn on its own, first
// right of the hub's rail, as a taller pill with no box round it and a line of its own. Two or more of them share one
// "Linked out" box there. The Linked nodes box then holds those who dialed in; our repeaters are on their cards as ever.
// A repeater's own links, the phone form and the section map are as before.
//
// The pill alone is still in a box, of kind "dialed" with that one pill and `alone` set, whose plate and name aren't
// drawn, so everything that finds a pill's box (its branch, the details box, the Tab order) still does. Its line is the
// box's, from the pill's middle, and carries its talker's audio too: it has no talker's line of its own.
//
// The newer marks are here as well, for the same maps: a small ↗ before a node ours dialed out to, headphones for a
// listen-only link, and a smaller "app" (css/netmap-dialed.css). The ↗ and the headphones take the old marks' places and
// classes, so nothing else is measured or colored differently.
//
// Loaded after netmap-layout.js and before netmap.js; uses their functions, hub-tabs.js's hubTabsOn and netmap-only.js's
// netmapOnlyCards only when called. The layout half changes neither the page nor netmapState, and reads only what
// netmap-layout.js's does.

const NETMAP_DIALED = { height: 34 }; // the pill alone: taller than a box's (NETMAP_PILL), as wide as its words need

// ---- Layout ----

// Whether a station of a hub's (netmapGroups's) is a node the hub dialed out to. A link still connecting has no class
// yet, so it is among the Linked nodes until it is up.
function netmapDialed({ node, link }) {
  return link.class === "linked" && !node.app;
}

// A hub's boxes right of its rail, in order, as [kind, list] (netmapKinds): with `apart` (a map with cards), the nodes it
// dialed out to come first, as kind "dialed", and the Linked nodes box keeps the rest. While the filters hide the Linked
// nodes they hide those too, as before.
function netmapHubKinds(stations, hidden, apart) {
  if (!apart || hidden.has("nodes")) return netmapKinds(stations, hidden);
  const dialed = stations.filter(netmapDialed);
  const rest = netmapKinds(stations.filter((station) => !dialed.includes(station)), hidden);
  return dialed.length ? [["dialed", dialed], ...rest] : rest;
}

// One of a hub's boxes, placed as netmapPlaceBox places it, except that one node the hub dialed out to is a pill alone.
function netmapPlaceHubBox(out, spec, size) {
  const { kind, list } = spec;
  if (kind !== "dialed" || list.length > 1) return netmapPlaceVia(out, spec, size); // js/netmap-via.js (#254)
  return netmapPlaceDialed(out, { ...spec, station: list[0] }, size);
}

// The one node a hub dialed out to, as a pill at (x, y) in a box that is only that pill. It is as wide as its words, and
// its timer while it talks; `most` is that, so a key-up doesn't move a branch open beside it (js/netmap-far.js).
function netmapPlaceDialed(out, { owner, band, station, x, y, room }, size) {
  const { node, link, sends = false, talking = false } = station;
  const quiet = node.tx ? { ...node, tx: null } : node;
  const wider = netmapChipWider(node); // Fork feature (#258): its chip has a keyed count (js/netmap-chips.js)
  const silent = Math.min(Math.ceil(size.pill(quiet, link, false)) + wider, netmapChipMax(node) + wider, room);
  const most = Math.min(Math.ceil(size.timed(quiet, silent, false)), room);
  const width = node.tx ? most : silent;
  const via = netmapViaOn(station, size) ? NETMAP_VIA.height : 0; // its far talker's line (js/netmap-via.js, #254)
  const height = NETMAP_DIALED.height + via;
  const key = `${owner}:dialed`;
  const pill = `${owner}|${node.id}`;
  out.pills.set(pill, { id: node.id, owner, link, box: key, compact: false, under: false, sends, talks: talking, line: null, width, height, x, y, alone: true, via: Boolean(via), wide: Boolean(wider) });
  // Fork feature (traffic lines, arakasi1/sm-elite#288): talking, but on another hub, it has no line to this one.
  const unheard = talking && !sends;
  const box = { x, y, owner, band, kind: "dialed", pills: [pill], gap: NETMAP_PILL.gap, line: null, width, height, most, alone: true, via, unheard };
  out.boxes.set(key, box);
  return box;
}

// How far down a box its line leaves it: level with its name, or the middle of a pill alone's words.
function netmapBoxWire(box) {
  return box.alone ? (box.height - (box.via || 0)) / 2 : NETMAP_BOX.title / 2;
}

// ---- Drawing ----

// Whether this page's maps have cards, and so the newer marks: every map on a page has them or none has
// (js/netmap-cards.js's netmapCardsWire).
function netmapCardsPage() {
  return hubTabsOn() || netmapOnlyCards();
}

// The box of a pill alone: no plate and no name, only the line to the rail, with the audio going in while the pill
// talks and out while the hub sends it the audio. A listen-only link has the arrowhead at the end that listens.
function netmapDrawDialed(element, at, layout, live) {
  const pill = layout.pills.get(at.pills[0]);
  netmapBody(element, "", () => []);
  element.classList.remove("hears"); // the pill has it (netmapDialedPill)
  if (!at.spine) { // Fork feature (traffic lines, arakasi1/sm-elite#288): as a card's (js/netmap-lines.js)
    if (at.line) netmapDrawCardTraffic(element, pill.id, at, live, pill.link);
    return;
  }
  const flow = live.audio.has(`${pill.id}>${at.owner}`) ? "in" : live.audio.has(`${at.owner}>${pill.id}`) ? "out" : "";
  netmapWire(live.map, element, at, at.line, { link: pill.link, flow, id: pill.id });
}

// A pill's classes for being alone, after netmapDescribe has set the rest: with no box round it, it has the box's mark
// for getting the audio.
function netmapDialedPill(element, node, at, live) {
  element.classList.toggle("alone", Boolean(at.alone));
  if (at.alone && !live.talkers.has(node.id) && live.audio.has(`${at.owner}>${node.id}`)) element.classList.add("hears");
}

// The mark of a node ours dialed out to, a small ↗ in the old arrow's 13 from `x`.
function netmapUpRight(x, y) {
  return netmapSvg("path", { class: "leads", d: `M${x + 2} ${y + 4.5}L${x + 9.5} ${y - 3}M${x + 4} ${y - 3}H${x + 9.5}V${y + 2.5}` });
}

// The listen-only mark, headphones in the old arrow's 18 from `x`, with an arrowhead that still says which end listens:
// right of them, pointing on, when the pill's own station only listens; left, pointing back, when the hub only listens
// to it.
function netmapPhones(x, y, away) {
  const at = away ? x + 5 : x;
  const head = away ? `M${x + 4} ${y - 3.5}l-4 3.5l4 3.5z` : `M${x + 14} ${y - 3.5}l4 3.5l-4 3.5z`;
  const mark = netmapSvg("g", { class: "listens" });
  mark.append(netmapSvg("path", { class: "band", d: `M${at + 1.5} ${y + 0.5}V${y - 0.5}a5 5 0 0 1 10 0V${y + 0.5}` }),
    netmapSvg("path", { class: "cups", d: `M${at} ${y - 0.75}h3v5.5h-3zM${at + 10} ${y - 0.75}h3v5.5h-3z${head}` }));
  return mark;
}

// The "app" mark's frame: its padding beside the word, and its height in a pill and over a phone's timer.
function netmapAppFrame() {
  return netmapCardsPage() ? { pad: 7, height: 13, under: 12 } : { pad: 10, height: 16, under: 14 };
}
