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
// Fork fix (crowded bus boxes, arakasi1/sm-elite#280): there only the rows wholly in view have their bus, stubs and
// listeners' line, and the spine ends at the last of them, so the box's edge cuts no part of the bus and no stub leads to
// a row out of view; the half row at its foot still says there is more. Above the view the spine runs on to the neck.
//
// Fork feature (bus lines, arakasi1/sm-elite#275): a hub's repeater and bridge cards, on its left, hang off a bus of the
// same kind down the hub's side, each on a stub of its own, in place of a line each to the hub. The bus runs in the lane of
// the bracket nearest the hub, so the buses of two joined hubs and the bracket between their hubs line up into one; it
// runs only between its first card's line and its last, where no bracket ever does, and taps the hub level with the first.
// An RF talker's stub and the bus back to the hub are lit as an app user's are. Beside it, nearer the cards, the
// listeners' lane taps the hub a little above it and runs down to a listeners' stub into each card, a little under its
// talker's stub; the cards' edge leaves no room for it on their other side. A card's talker's stub crosses that lane.
//
// Fork feature (bus lines, arakasi1/sm-elite#276): in the phone's form (js/netmap-spine.js) the spine down a band's left is
// the cards' bus: a card's line to it is a stub of the same kind, and the spine is lit only on a talker's way to the hub,
// as the bus beside the desktop's cards is. The listeners' lane runs beside it, nearer the cards, from the hub up to a
// listeners' stub into each card, as on the desktop. The spine down to the hub's boxes and each box's line from it carry
// both, as the desktop's lines to the boxes do. The hub's boxes have their bus as on the desktop.
//
// A repeater's own links, the band of repeaters in no hub and the section map draw as before.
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
  head: { clear: 2.5, long: 6, wide: 8 }, // the arrowhead into a stub's pill or card: tip clear of its edge, length, base
  ear: 10, // from a card's talker's stub down to its listeners' stub
  lanes: 8, // from the cards' bus to their listeners' lane, nearer the cards; the lane taps the hub this much above the bus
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
// runs from its far end toward the hub; `beyond` are those who get onto the bus beyond it (netmapBusSides). `role`: "send",
// the talkers' way in (the default); "hear", the listeners' way out; "trunk", both. Its place is where its line starts,
// unless `more` says otherwise.
function netmapBusPieces(bus, base) {
  const pieces = [];
  const piece = (name, line, beyond, more = {}) => pieces.push({
    key: `line bus ${bus} ${name}`, ...base, line, beyond,
    x: Math.min(...line.map(([x]) => x)), y: Math.min(...line.map(([, y]) => y)), ...more,
  });
  return { pieces, piece };
}

// A stub's mode: dotted while its link is still connecting, as any line is. Its pill or card has the other modes' marks.
function netmapStubMode(link) {
  return link?.mode === "connecting" ? "connecting" : "";
}

// The pieces of the bus of `box`, placed by netmapPlaceBox, in box.bus: the spine from the box's line down to each row's
// listeners' line and on to its bus, then each row's bus from the spine out to each stub, each stub, and the same above the
// row for its listeners. `inside`: drawn in the box's scrolling drawing. A stub is placed at its pill's place, so it slides
// along with it.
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
  const { pieces, piece } = netmapBusPieces(key, { band: box.band, hub: box.owner, inside });
  if (inside) piece("neck", [[spine, top + 1], [spine, wire]], ids, { inside: false, role: "trunk" });
  rows.forEach((row, index) => {
    const level = levels[index];
    const here = row.map(([, pill]) => pill.id);
    const after = rows.slice(index + 1).flat().map(([, pill]) => pill.id);
    // #280: what of the row must be in view for its pieces to show; the spine needs only its foot.
    const bottom = level + NETMAP_BUS.lit;
    const [whole, foot] = inside ? [{ crop: { top: ears[index] - NETMAP_BUS.lit, bottom } }, { crop: { bottom } }] : [{}, {}];
    // The spine down to the row's listeners' line, then on to its bus: the row's listeners are beyond only the first.
    piece(`spine ${index}`, [[spine, ears[index]], [spine, index ? levels[index - 1] : top]], [...here, ...after], { role: "trunk", ...foot });
    piece(`spine ${index} on`, [[spine, level], [spine, ears[index]]], [...here, ...after], { role: "trunk", hearing: after, ...foot });
    row.forEach(([name, pill], nth) => {
      const at = pill.x + NETMAP_BUS.stub;
      const before = nth ? row[nth - 1][1].x + NETMAP_BUS.stub : spine;
      piece(`row ${index} ${nth}`, [[at, level], [before, level]], row.slice(nth).map(([, other]) => other.id), whole);
      piece(`stub ${name}`, [[at, pill.y + pill.height - 2], [at, level]], [pill.id], {
        x: pill.x, y: pill.y, stub: { mode: netmapStubMode(pill.link) }, ...whole,
      });
      piece(`hear ${index} ${nth}`, [[at, ears[index]], [before, ears[index]]], row.slice(nth).map(([, other]) => other.id), { role: "hear", ...whole });
      piece(`ear ${name}`, [[at, pill.y + 2], [at, ears[index]]], [pill.id], { x: pill.x, y: pill.y, role: "hear", stub: { mode: netmapStubMode(pill.link) }, ...whole });
    });
  });
  if (inside) for (const at of pieces) at.cut = netmapBusCut(box, at, box.scroll.by);
  box.bus = { pieces };
}

// Fork fix (crowded bus boxes, arakasi1/sm-elite#280): whether a piece of the bus of `box`, a box that scrolls, is left
// out with the box scrolled `by`: its `crop`, the heights of the row it belongs to, isn't all in view. A piece of the spine
// has no `top`, as it runs on up to the neck.
function netmapBusCut(box, { crop }, by) {
  if (!crop) return false;
  const view = netmapCrowdView(box);
  return (crop.top !== undefined && crop.top < view.y + by) || crop.bottom > view.y + view.height + by;
}

// The same as such a box scrolls (js/netmap-crowd.js's netmapCrowdScrolled), for the boxes of the map's last `layout`:
// only the pieces' class changes, as nothing else about them does.
function netmapBusScrolled(map, layout) {
  for (const [key, crowd] of map.crowds) {
    const box = layout.boxes.get(key);
    for (const at of box?.bus?.pieces || []) {
      if (!at.crop) continue;
      at.cut = netmapBusCut(box, at, crowd.scrollTop);
      map.items.get(at.key)?.classList.toggle("cut", at.cut);
    }
  }
}

// Fork feature (bus lines, arakasi1/sm-elite#275): the bus of hub `hub`'s cards, for its rail's `bus`: `cards` are the
// [id, card] of those with a line to it, top first, and `rail` is the hub's left edge. The bus taps the hub level with the
// first card's line, runs down to the last, and has a stub from it to each card, in place of the card's own line. The
// listeners' lane, NETMAP_BUS.lanes nearer the cards, taps the hub that much higher and runs down to a listeners' stub
// into each card. The pieces are keyed by card, so a card coming or going re-keys none of the others'.
function netmapCardBus(hub, cards, rail) {
  if (!cards.length) return null;
  const { lanes, ear } = NETMAP_BUS;
  const x = rail - NETMAP_JOIN.reach;
  const lane = x - lanes;
  const ids = cards.map(([id]) => id);
  const levels = cards.map(([, card]) => netmapCardLine(card));
  const ears = levels.map((level) => level + ear);
  const { pieces, piece } = netmapBusPieces(`${hub}:cards`, { band: hub, hub });
  // Every link on it still connecting: so is each tap, as a box's line is.
  const link = cards.every(([, card]) => netmapStubMode(card.link)) ? { mode: "connecting" } : null;
  piece("tap", [[x, levels[0]], [rail, levels[0]]], ids, { tap: { link } });
  piece("hear tap", [[lane, levels[0] - lanes], [rail, levels[0] - lanes]], ids, { tap: { link }, role: "hear" });
  cards.forEach(([id, card], index) => {
    const mode = netmapStubMode(card.link);
    if (index) piece(`run ${id}`, [[x, levels[index]], [x, levels[index - 1]]], ids.slice(index), { arrow: NETMAP_SPINE.arrow });
    piece(`hear run ${id}`, [[lane, ears[index]], [lane, index ? ears[index - 1] : levels[0] - lanes]], ids.slice(index), {
      arrow: NETMAP_SPINE.arrow, role: "hear",
    });
    piece(`stub ${id}`, [[card.x + card.width, levels[index]], [x, levels[index]]], [id], {
      x: card.x, y: card.y, arrow: NETMAP_SPINE.arrow, stub: { mode, link: card.link, id },
    });
    piece(`ear ${id}`, [[card.x + card.width, ears[index]], [lane, ears[index]]], [id], { x: card.x, y: card.y, role: "hear", stub: { mode } });
    card.line = null;
  });
  return { pieces };
}

// Fork feature (bus lines, arakasi1/sm-elite#276): on the phone's spine at `spine`, the stub of each of hub `hub`'s
// `cards` ([id, card] of those with a line to it, top first), from the card's left edge, in place of the card's own line,
// and the listeners' lane beside the spine, from the hub's left edge at `[x, level]` up to a listeners' stub into each card.
// The spine's pieces are js/netmap-spine.js's; these are keyed as the desktop's card stubs are, so a change of form keeps
// them.
function netmapSpineStubs(hub, cards, spine, [x, level]) {
  if (!cards.length) return null;
  const { lanes, ear } = NETMAP_BUS;
  const lane = spine + lanes;
  const ids = cards.map(([id]) => id);
  const { pieces, piece } = netmapBusPieces(`${hub}:cards`, { band: hub, hub });
  const tap = level - lanes; // over the spine's way into the hub
  const link = cards.every(([, card]) => netmapStubMode(card.link)) ? { mode: "connecting" } : null;
  piece("hear tap", [[lane, tap], [x, tap]], ids, { tap: { link }, role: "hear" });
  cards.forEach(([id, card], index) => {
    const middle = card.y + card.height / 2;
    const mode = netmapStubMode(card.link);
    const next = cards[index + 1];
    piece(`stub ${id}`, [[card.x, middle], [spine, middle]], [id], {
      x: card.x, y: card.y, arrow: NETMAP_SPINE.stubArrow, stub: { mode, link: card.link, id },
    });
    piece(`hear run ${id}`, [[lane, middle + ear], [lane, next ? next[1].y + next[1].height / 2 + ear : tap]], ids.slice(0, index + 1), {
      arrow: NETMAP_SPINE.arrow, role: "hear",
    });
    piece(`ear ${id}`, [[card.x, middle + ear], [lane, middle + ear]], [id], { x: card.x, y: card.y, role: "hear", stub: { mode } });
    card.line = null;
  });
  return { pieces };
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
// Fork feature (bus lines, arakasi1/sm-elite#275): the cards' listeners' lane taps the hub with a joint, as their bus does.
function netmapDrawHear(element, at, live) {
  const flow = netmapBusSides(at, live).outward ? "out" : "";
  element.setAttribute("class", `netmap-bus ear-line${at.stub ? " stub" : ""}${at.tap ? " tap" : ""}${flow ? "" : " idle"}${at.cut ? " cut" : ""}`);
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
  const { clear, long, wide } = NETMAP_BUS.head;
  head.setAttribute("d", `M${point(clear + long, wide / 2)}L${point(clear, 0)}L${point(clear + long, -wide / 2)}z`);
}

// A piece of the talkers' bus: lit while it carries a talker's audio toward the hub. A piece both ways share (a box's
// spine) is lit the listeners' way too, in their color, while it carries the audio out only.
// Fork feature (bus lines, arakasi1/sm-elite#275): the cards' bus taps the hub as a box's line does, with its joint; its
// pieces have an arrowhead the way the audio goes where they are long enough, as there is no room for one on the tap; and
// a card's stub keeps the arrowhead of a listen-only link at the end that listens.
function netmapDrawBus(element, at, live) {
  element.setAttribute("class", `netmap-bus${at.stub ? " stub" : ""}${at.tap ? " tap" : ""}${at.cut ? " cut" : ""}`);
  const wire = element.querySelector(":scope > .wire");
  const { inward, outward } = netmapBusSides(at, live);
  const flow = inward ? "in" : at.role === "trunk" && outward ? "out" : "";
  if (at.tap) {
    netmapWire(live.map, element, at, at.line, { link: at.tap.link, flow });
    return;
  }
  const { link, id } = at.stub || {};
  const listener = link?.mode === "monitor" && link.listener ? (link.listener === id ? "item" : "hub") : "";
  const line = at.line.map(([x, y]) => [x - at.x, y - at.y]);
  const out = flow === "out" ? [...line].reverse() : line;
  const way = listener === "item" ? [...line].reverse() : out;
  netmapDrawWire(live.map, wire, netmapPath(way, listener && flow ? NETMAP_TIP : 0), { mode: at.stub?.mode, flow, arrow: Boolean(listener) });
  wire.classList.toggle("hear", flow === "out");
  if (at.arrow) netmapSpineArrow(wire, out, flow, at.arrow); // `arrow`: how long a piece needs to be for one
}

// The key's entries (js/netmap-key.js): the bus with a stub to each; the talker's way in; the listeners' line, with its
// arrowhead into what gets the audio. Fork fix (bus key, arakasi1/sm-elite#281): the talker's way in is that bus with one
// stub and the bus from it toward the hub (on the left) lit as the map lights them, so it can't be taken for the audio's
// path.
function netmapBusKey(item) {
  const lit = ["key-path", "key-audio"].map((name) => netmapSvg("path", { class: `${name} key-send`, d: "M20 3V12H2" }));
  return [
    item("Bus: a stub to each", "bus", netmapSvg("path", { class: "key-bus", d: "M2 12H26M9 12V3M20 12V3" })),
    item("Talker's way to the hub", "send", netmapSvg("path", { class: "key-bus", d: "M2 12H26M9 12V3" }), ...lit),
    item("Out to who gets it", "hear", netmapSvg("path", { class: "key-hear", d: "M2 4H20V9" }), netmapSvg("path", { class: "key-bus-in", d: "M16.5 9L20 13L23.5 9z" })),
  ];
}
