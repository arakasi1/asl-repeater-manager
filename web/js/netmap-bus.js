// Fork feature (bus lines, arakasi1/sm-elite#274): on a map with cards (body.map-main, and the map-only page of a site
// with hubs), a hub's boxes of pills (Linked nodes, App users, and Linked out with two or more) draw the audio as a bus,
// like a wiring diagram, so each station has a line of its own and no line crosses another however many rows there are.
// The hub's line comes into the box level with its name, as before, and turns down a spine in the box's left padding;
// from the spine a bus runs along under each row of pills, with a short stub up into each pill: the talkers' way to the
// hub. The audio going out to the listeners has a line of its own on the other side of each row, above it, with a short
// stub down into each pill, so both show at once.
//
// The bus is cut at each stub and at each row, and each piece is an item of its own, as the phone's spines are
// (js/netmap-spine.js), so each knows who is beyond it and which way the audio goes along it (netmapBusSides). A talker's
// stub and the bus back to the hub are in the talking color, the dashes running toward the hub. Each listener's stub and
// the line above its row out to it are in the listeners' color, --hear-edge, which falls back to the theme's Network
// color, thinner, the dashes running out, with an arrowhead into the pill that says the way with reduced motion too. A
// listeners' line shows only while it carries audio, and its room is kept at rest, so nothing moves for it. The spine
// and the box's line to the hub carry both: the talking color while a talker beyond them sends, else the listeners'
// (with an arrowhead the way the audio goes). The rest of the bus stays quiet. A talker in such a box has no line of its
// own (js/netmap-traffic.js), and chips don't move for it beyond what a key-up did before: a talker's pill still goes to
// the front of its box, and its stubs, placed at the pill's place, slide with it. Whatever gets the audio is outlined in
// the listeners' color (css/netmap-bus.css).
//
// In a box that scrolls (js/netmap-crowd.js) the spine, rows and stubs are in the scrolling drawing with the pills, so
// they scroll with them; only the neck from the box's line down to the top of that drawing stays in the map's.
//
// A repeater's own links, the band of repeaters in no hub, the phone's form and the section map draw as before.
//
// Loaded after netmap-spine.js and before netmap.js; uses their functions, netmap-layout.js's and netmap-crowd.js's only
// when called. The layout half changes neither the page nor netmapState, and reads only what netmap-layout.js's does.

const NETMAP_BUS = {
  lane: 6, // the box's left padding is this much wider, for the spine
  rows: 21, // between two rows of pills, in NETMAP_PILL.gap's place: the bus under one, the next one's listeners' line, room between
  lead: 7, // the box's name is this much higher above its first row, for that row's listeners' line
  drop: 7, // from a row's foot to its bus: what shows of a stub
  hear: 5, // from a row's top up to its listeners' line
  foot: 14, // from the last row's foot to the box's, in NETMAP_BOX.pad's place
  stub: 16, // from a pill's left edge to its stub, past an app user's round end
  named: 20, // from a box's top to the foot of its name, which a branch's line above the first row stays below
  lit: 3, // how far a lit bus reaches below its level: half its width, rounded up
};

// ---- Layout ----

// Where a bus box's spine runs: down the middle of its left padding.
function netmapBusSpine(box) {
  return box.x + (NETMAP_BOX.pad + NETMAP_BUS.lane) / 2;
}

// How much room a branch's line has above the listeners' line of `pill`'s row in a bus box, of all `pills` ([key, pill]),
// for js/netmap-far.js's netmapBranchExit: up to the bus of the row above, and in the first row up to the foot of the box's
// name. The line crosses the listeners' line once, and runs between the two.
function netmapBusAbove(pill, pills) {
  const first = Math.min(...pills.filter(([, other]) => other.box === pill.box).map(([, other]) => other.y));
  const { rows, drop, hear, lead, named } = NETMAP_BUS;
  return pill.y > first ? rows - drop - hear : NETMAP_BOX.title + lead - named - hear;
}

// A bus's pieces, and a function that adds one, keyed "line bus <bus> <name>", with `base`'s fields. A piece's `line`
// runs from its far end toward the hub; `beyond` are those of `ids` who get onto the bus beyond it, and the rest are
// `nearer` the hub (netmapSpineFlow). Its place is where its line starts, unless `more` says otherwise.
function netmapBusPieces(bus, base, ids) {
  const pieces = [];
  const piece = (name, line, beyond, more = {}) => pieces.push({
    key: `line bus ${bus} ${name}`, ...base, line, beyond, nearer: ids.filter((id) => !beyond.includes(id)),
    x: Math.min(...line.map(([x]) => x)), y: Math.min(...line.map(([, y]) => y)), ...more,
  });
  return { pieces, piece };
}

// The pieces of the bus of `box`, placed by netmapPlaceBox, in box.bus: the spine from the box's line down to each row,
// then each row's bus from the spine out to each stub, then each stub. Each piece's `line` runs from its far end toward
// the hub, and `beyond` and `nearer` say who gets onto the bus beyond it and who nearer the hub (netmapSpineFlow).
// `inside`: drawn in the box's scrolling drawing. A stub is placed at its pill's place, so it slides along with it.
function netmapBusLines(out, box) {
  const key = out.pills.get(box.pills[0]).box;
  const spine = netmapBusSpine(box);
  const wire = box.y + netmapBoxWire(box);
  const pills = box.pills.map((pill) => [pill, out.pills.get(pill)]);
  const ids = pills.map(([, pill]) => pill.id);
  const rows = [...new Set(pills.map(([, pill]) => pill.y))].sort((a, b) => a - b)
    .map((y) => pills.filter(([, pill]) => pill.y === y).sort(([, a], [, b]) => a.x - b.x));
  const levels = rows.map((row) => row[0][1].y + row[0][1].height + NETMAP_BUS.drop);
  const ears = rows.map(([[, pill]]) => pill.y - NETMAP_BUS.hear); // each row's listeners' line
  const inside = Boolean(box.scroll);
  const top = inside ? netmapCrowdView(box).y : wire; // where the scrolling drawing begins
  const { pieces, piece } = netmapBusPieces(key, { band: box.band, hub: box.owner, inside }, ids);
  if (inside) piece("neck", [[spine, top + 1], [spine, wire]], ids, { inside: false, role: "trunk" });
  rows.forEach((row, index) => {
    const level = levels[index];
    const here = row.map(([, pill]) => pill.id);
    const after = rows.slice(index + 1).flat().map(([, pill]) => pill.id);
    // The spine down to the row's listeners' line, then on to its bus: the row's listeners are beyond only the first.
    piece(`spine ${index}`, [[spine, ears[index]], [spine, index ? levels[index - 1] : top]], [...here, ...after], { role: "trunk" });
    piece(`spine ${index} on`, [[spine, level], [spine, ears[index]]], [...here, ...after], { role: "trunk", hearing: after });
    row.forEach(([name, pill], nth) => {
      const at = pill.x + NETMAP_BUS.stub;
      const before = nth ? row[nth - 1][1].x + NETMAP_BUS.stub : spine;
      piece(`row ${index} ${nth}`, [[at, level], [before, level]], row.slice(nth).map(([, other]) => other.id));
      piece(`stub ${name}`, [[at, pill.y + pill.height - 2], [at, level]], [pill.id], {
        x: pill.x, y: pill.y, stub: { height: pill.height, mode: pill.link.mode === "connecting" ? "connecting" : "" },
      });
      piece(`hear ${index} ${nth}`, [[at, ears[index]], [before, ears[index]]], row.slice(nth).map(([, other]) => other.id), { role: "hear" });
      piece(`ear ${name}`, [[at, pill.y + 2], [at, ears[index]]], [pill.id], { x: pill.x, y: pill.y, role: "hear", stub: { mode: pill.link.mode === "connecting" ? "connecting" : "" } });
    });
  });
  box.bus = { pieces };
}

// ---- Drawing ----

// Which ways the audio goes along a piece: `inward`, one of those beyond it sends to the hub; `outward`, one of those it
// carries the hub's audio out to (`hearing`, where that isn't `beyond`) gets it.
function netmapBusSides({ hub, beyond, hearing = beyond }, { audio }) {
  return { inward: beyond.some((id) => audio.has(`${id}>${hub}`)), outward: hearing.some((id) => audio.has(`${hub}>${id}`)) };
}

// Add the pieces of a bus box's bus to the map before its pills, so they are under them: add for the map's drawing,
// put for the box's scrolling one (js/netmap.js's netmapDrawBands). A listeners' piece is netmapDrawHear's.
function netmapAddBus(add, put, at, live) {
  for (const item of at.bus?.pieces || []) (item.inside ? put : add)(at.band, item.key, item, (element) => (item.role === "hear" ? netmapDrawHear : netmapDrawBus)(element, item, live));
}

// A piece of the listeners' way out: shown, and lit in the listeners' color, only while it carries the hub's audio out to
// one beyond it; a stub then has its arrowhead into its pill or card, which says so without motion.
function netmapDrawHear(element, at, live) {
  const flow = netmapBusSides(at, live).outward ? "out" : "";
  element.setAttribute("class", `netmap-bus ear-line${at.stub ? " stub" : ""}${at.tap ? " tap" : ""}${flow ? "" : " idle"}`);
  const wire = element.querySelector(":scope > .wire");
  if (at.tap) {
    netmapWire(live.map, element, at, at.line, { link: at.tap.link, flow });
    wire.classList.toggle("hear", Boolean(flow));
    return;
  }
  const line = at.line.map(([x, y]) => [x - at.x, y - at.y]);
  const out = [...line].reverse();
  netmapDrawWire(live.map, wire, netmapPath(out), { mode: at.stub?.mode, flow, arrow: false });
  wire.classList.toggle("hear", Boolean(flow));
  if (at.arrow) netmapSpineArrow(wire, out, flow, at.arrow);
  if (!at.stub) return;
  element.classList.toggle("hears", Boolean(flow));
  let head = element.querySelector(":scope > .bus-in");
  if (!head) {
    head = netmapSvg("path", { class: "bus-in" });
    element.append(head);
  }
  // Pointing into its pill or card, just clear of its edge, from the stub's end there.
  const [[ax, ay], [bx, by]] = line;
  const length = Math.hypot(bx - ax, by - ay);
  const [ux, uy] = [(bx - ax) / length, (by - ay) / length];
  const point = (along, aside) => `${ax + ux * along - uy * aside} ${ay + uy * along + ux * aside}`;
  head.setAttribute("d", `M${point(8.5, 4)}L${point(2.5, 0)}L${point(8.5, -4)}z`);
}

// A piece of a bus: lit while it carries a talker's audio toward the hub; a stub that gets the audio has its arrowhead.
function netmapDrawBus(element, at, live) {
  element.setAttribute("class", `netmap-bus${at.stub ? " stub" : ""}`);
  const wire = element.querySelector(":scope > .wire");
  const flow = netmapSpineFlow(at, live);
  const lit = flow === "in" || flow === "both" ? flow : "";
  const way = at.line.map(([x, y]) => [x - at.x, y - at.y]);
  netmapDrawWire(live.map, wire, netmapPath(way), { mode: at.stub?.mode, flow: lit, arrow: false });
  if (!at.stub) return;
  element.classList.toggle("hears", flow === "out");
  let head = element.querySelector(":scope > .bus-in");
  if (!head) {
    head = netmapSvg("path", { class: "bus-in" });
    element.append(head);
  }
  const [x, y] = [NETMAP_BUS.stub, at.stub.height];
  head.setAttribute("d", `M${x - 4} ${y + 6.5}L${x} ${y + 0.5}L${x + 4} ${y + 6.5}z`);
}

// The key's entries (js/netmap-key.js): the bus with a stub to each; the talker's way in; the listeners' line, with its
// arrowhead into what gets the audio.
function netmapBusKey(item) {
  return [
    item("Bus: a stub to each", "bus", netmapSvg("path", { class: "key-bus", d: "M2 12H26M9 12V3M20 12V3" })),
    item("Talker's way to the hub", "send", netmapSvg("path", { class: "key-send", d: "M7 2V9H27" })),
    item("Out to who gets it", "hear", netmapSvg("path", { class: "key-hear", d: "M2 4H20V9" }), netmapSvg("path", { class: "key-bus-in", d: "M16.5 9L20 13L23.5 9z" })),
  ];
}
