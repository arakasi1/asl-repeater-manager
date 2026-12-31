// Fork feature (network map, #167): the map where it is too narrow for its columns, on a phone or in
// a narrow column of the page. A band reads top to bottom, the way the audio flows (#186): its repeaters'
// cards across the top, the hub as a bar under them, then its boxes. Nothing scrolls sideways. It is the same map: the
// same message, bands, boxes, pills and selection, drawn by the same elements, so turning a phone only moves them.
//
// The lines are the wide form's, with the same marks and the same dashes, and none crosses a card, a box or another line:
// - a card's goes straight down to the bar. With more cards than fit in a row, an upper row's turn once, into the gap
//   right of the card under them;
// - a repeater's own links are in a box above its card, with a line down to it;
// - the first box under a bar hangs from its middle, and the second from a lane left of the first;
// - a talker in a box has one of its own, up the box's left or right padding, or the lane left of the second box's line
//   (js/netmap-traffic.js); one in a repeater's own links goes down beside that box's line;
// - a join runs down the left edge, from bar to bar;
// - an open branch is under the box its node is in, with a line down that box's left padding.
// Each is the `line` of the card, box, branch or join it belongs to, as in the wide form.
//
// Loaded after netmap-layout.js and before netmap-traffic.js, netmap-crowd.js, netmap-timer.js and netmap.js, and uses their
// functions and netmap-far.js's only when called.
// netmapLayout hands over to netmapPhoneLayout; what it returns is marked `phone`, and so is each card, bar and box in
// it, which netmap.js then draws with the functions here. The layout half changes neither the page nor
// netmapState, and reads only what netmap-layout.js's does.

const NETMAP_PHONE = {
  least: 200, // a stage narrower than any phone (a window being dragged shut) still gets a drawing this wide
  pad: 8, edge: 14, // from the stage's edges; from its left one where hubs can be joined, with room for a join
  gap: 8, wire: 20, // between a box and what is under it; the length of a line, and between two rows of cards
  beside: 10, lane: 9, // between two cards side by side, with room for one line; what each further line there adds
  clear: 6, // from a line to a box beside it
  own: 124, // the least width of a box of own links that has only its card's column
  // How far in the boxes are where there are two, and left of them the second one's line and its talkers'.
  second: { inset: 19, lane: 14, talker: 5 },
  talker: 9, // from the line of a box of own links to its talkers'
  past: 3, // that line and its talkers' past an open branch: each so far from where the box's runs alone, as there is room for no more
  line: 44, more: 4, note: 15, // a bar's height: with its name alone, more with a first line under it, and for each after it
  pill: { height: 36, gap: 8, under: true }, // as NETMAP_PILL: taller, for a finger, and 44 from one row to the next; a talker's timer goes under its words
  far: { height: 32, gap: 12 }, // as NETMAP_FAR_NODE: smaller than a live pill, and 44 again
  indent: 12, // a branch, from what it hangs from
  tap: 44, // a "+N", each way, and the least height of a card
  // A card's words: each line of its name, and the timer. tower: what it takes above them. face and end: left and right of
  // them beside the tower; side: each way under it; rim: above and below.
  name: 16, timer: 18, tower: 22, face: 30, end: 6, side: 4, rim: 4,
};
// A join's brackets (NETMAP_JOIN), closer to the bars: the first is inside the stage's edge.
const NETMAP_PHONE_JOIN = { ...NETMAP_JOIN, reach: 9, lane: 9 };

// ---- Layout ----

// The stage width under which a band is stacked: what its columns need with the box at its narrowest, so anything wider
// shows the columns without scrolling them sideways. That is 524 to 648, by how long the site's labels are. A site with
// no repeaters is measured as if it had a card's column: without one its columns would still squeeze onto a phone. `wire`
// is the line between two columns, longer on a map with cards (NETMAP_HTML_WIRE, #257).
function netmapPhoneBelow(card, rail, wire = NETMAP_WIRE) {
  return 2 * NETMAP_PAD + Math.max(card, NETMAP_CARD.min) + rail + 2 * wire + NETMAP_BOX.min;
}

// netmapLayout's answer for a narrow stage: the same shapes. `net` is netmapGroups's and `joins` netmapPlanJoins's.
// size.phone.needs(node) is the width a card's words need `beside` its tower and with it `above` them, and
// size.phone.lines(node, card) how many lines its name and its notes take on that card.
function netmapPhoneLayout(net, joins, data, stage, size) {
  if (size.cards) return netmapSpineLayout(net, joins, data, stage, size); // #259
  const { least, pad, edge, wire } = NETMAP_PHONE;
  const hidden = netmapHiding(stage, size); // js/netmap-layout.js
  const width = Math.max(stage.width, least);
  const out = { phone: true, ...netmapBlank(stage, width) };
  // By the site's hubs and not by the joins there are now, so nothing moves sideways when two hubs join.
  const x = (net.hubs.length > 1 ? edge : pad) + NETMAP_PHONE_JOIN.lane * Math.max(0, ...joins.map((join) => join.lane));
  const space = { x, room: width - x - pad, hidden, size, data };
  const bands = net.bands.map((band) => ({
    ...band, repeaters: band.repeaters.map((item) => ({ ...item, own: item.stations.filter((station) => netmapShows(station, hidden)) })),
  }));
  const needs = net.repeaters.map((node) => size.phone.needs(node));
  const grid = netmapPhoneGrid(bands, { beside: Math.max(0, ...needs.map((need) => need.beside)), above: Math.max(0, ...needs.map((need) => need.above)) }, space.room);
  let y = pad;
  bands.forEach((band, index) => {
    const top = y;
    let bottom = netmapPhoneCards(out, band, band.hub ? y : y + NETMAP_HEADING, grid, space);
    if (band.hub) {
      const marked = joins.filter(({ link, lower }) => lower === index && netmapMode(link, band.id)).length;
      bottom = netmapPhoneBar(out, band, marked, band.repeaters.length ? bottom + wire : y, space);
      bottom = netmapPhoneBoxes(out, band, bottom, space);
    }
    out.bands.push({ id: band.id, y: top, height: bottom - top, ...(band.hub ? {} : { title: { x, y: top + 12 } }) });
    y = bottom + NETMAP_BAND_GAP;
  });
  // Down the left edge no card is in the way, so none has to go round.
  netmapPlaceJoins(out, joins.map((join) => ({ ...join, round: false })), { railX: x, cardX: x }, NETMAP_PHONE_JOIN);
  out.height = out.bands.length ? y - NETMAP_BAND_GAP + pad : 0;
  return out;
}

// The columns the cards stand in, the same for every band so a card keeps its width when it moves, and whether their
// towers go `above` the names: only where that gets the hub with the most repeaters onto fewer rows.
function netmapPhoneGrid(bands, needs, room) {
  const hubs = bands.filter((band) => band.hub);
  const most = (list) => Math.max(0, ...list.map((band) => band.repeaters.length));
  const crowd = most(hubs) || most(bands);
  const beside = netmapPhoneFit(hubs, needs.beside, room);
  const above = netmapPhoneFit(hubs, needs.above, room, crowd);
  const rows = ({ count }) => Math.ceil(crowd / count);
  return rows(above) < rows(beside) ? { ...above, above: true } : { ...beside, above: false };
}

// As many columns as fit, `most` at most, with gaps wide enough for the lines of the rows above to pass through.
function netmapPhoneFit(hubs, need, room, most = Infinity) {
  const { beside, lane, own } = NETMAP_PHONE;
  for (let count = Math.max(1, Math.min(most, Math.floor((room + beside) / (need + beside)))); ; count -= 1) {
    const lanes = Math.max(0, ...hubs.map(({ repeaters }) => Math.ceil(repeaters.length / count) - 2));
    const gap = beside + lane * lanes;
    // With one full row over another the line of the last card passes right of them all.
    const margin = hubs.some(({ repeaters }) => repeaters.length >= 2 * count) ? beside / 2 + lane * (lanes + 1) : 0;
    const width = Math.floor((room - margin + gap) / count) - gap;
    const deep = hubs.some(({ repeaters }) => repeaters.filter((item) => item.own.length).length > netmapPhoneTop(repeaters.length, count));
    if (count === 1 || width >= (deep ? Math.max(need, own) : need)) return { count, width, gap };
  }
}

// How many cards go in the first row: the short row is on top, so the ones under it are full and all have the same gaps.
function netmapPhoneTop(cards, count) {
  return cards % count || Math.min(cards, count);
}

// A band's cards in rows, each with the boxes of its own links above it. Returns where they end, as the others below do.
function netmapPhoneCards(out, band, top, { count, width, gap, above }, { x, hidden, size, ...space }) {
  const { beside, lane, wire } = NETMAP_PHONE;
  if (!band.repeaters.length) return top;
  const first = netmapPhoneTop(band.repeaters.length, count);
  // In a first row a box of own links can be wider than its card, with no line in its way.
  const list = band.repeaters.length > count ? [...band.repeaters].sort((a, b) => !a.own.length - !b.own.length) : band.repeaters;
  const last = Math.ceil(list.length / count) - 1;
  const spare = (gap - beside - lane * (last - 1)) / 2; // this band can have fewer lines in a gap than the gap has room for
  const down = []; // the lines on their way to the bar
  let y = top;
  for (let row = 0; row <= last; row += 1) {
    const items = row ? list.slice(first + (row - 1) * count, first + row * count) : list.slice(0, first);
    const left = x + ((count - items.length) * (width + gap)) / 2;
    const cards = items.map((item, index) => {
      const card = {
        phone: true, above, band: band.id, link: item.link, also: item.also, hidden: netmapShut(item.stations, hidden), line: null,
        out: item.out, // Fork feature (bridges, #230): js/bridge-card.js
        x: left + index * (width + gap), y, width, height: 0,
      };
      const lines = size.phone.lines(item.node, card);
      card.height = netmapPhoneHeight(lines.name, lines.notes, above, item.node.online);
      return { item, card };
    });
    y = netmapPhoneOwn(out, cards, y, down.map((line) => line.at(-1)[0]), { x, hidden, size, ...space });
    const height = Math.max(...cards.map(({ card }) => card.height)); // a row of cards is level
    for (const { item, card } of cards) {
      Object.assign(card, { y, height });
      out.cards.set(item.node.id, card);
      if (!band.hub || item.out) continue; // Fork feature (bridges, #230): no line to a bridge out of it
      const middle = card.x + width / 2;
      card.line = [[middle, y + height]];
      down.push(card.line);
      if (row === last) continue;
      // Into the gap right of the card under it, or the one it is over already. The higher its row, the further right its
      // lane, so the lines that join it there from the rows below don't cross it.
      const column = Math.floor((middle - x) / (width + gap));
      const way = x + column * (width + gap) + width + spare + beside / 2 + lane * (last - 1 - row);
      if (Math.abs(way - middle) >= 1) card.line.push([middle, y + height + wire / 2], [way, y + height + wire / 2]);
    }
    y += height + (row < last ? (band.hub ? wire : NETMAP_PHONE.gap) : 0);
  }
  for (const line of down) line.push([line.at(-1)[0], y + wire]);
  return y;
}

// A card's height, with room for its timer whether it talks or not, so a key-up moves nothing.
function netmapPhoneHeight(name, notes, above, online) {
  const { tap, tower, timer, rim, name: line, note } = NETMAP_PHONE;
  return Math.max(tap, 2 * rim + (above ? tower : 0) + line * name + note * notes + (online ? timer : 0));
}

// The boxes of the own links of a row's cards, from `top`, each with its line down to its card. They take turns from the
// outside in, so each has all the width between the lines already on their way down: those in `down`, from the rows above,
// and those of the boxes before it. Returns where the row goes.
function netmapPhoneOwn(out, cards, top, down, { x, room, size, data }) {
  const { gap, wire, clear, indent, pill, talker } = NETMAP_PHONE;
  const owners = cards.filter(({ item }) => item.own.length);
  if (!owners.length) return top;
  const lines = [...down];
  const placed = [];
  while (owners.length) {
    const { item, card } = placed.length % 2 ? owners.pop() : owners.shift();
    const middle = card.x + card.width / 2;
    const left = Math.ceil(Math.max(x, ...lines.filter((line) => line < middle).map((line) => line + clear)));
    const right = Math.floor(Math.min(x + room, ...lines.filter((line) => line > middle).map((line) => line - clear)));
    const y = Math.max(top, ...placed.filter((other) => other.left < right && left < other.right).map((other) => other.bottom + gap));
    const box = netmapPlaceBox(out, {
      owner: item.node.id, band: card.band, kind: "own", list: item.own, x: left, y, room: right - left, shape: pill, fill: true,
    }, size);
    Object.assign(box, { phone: true, width: right - left });
    const end = y + box.height;
    // Its line passes its open branches on their right.
    let bottom = netmapPhoneBranches(out, box, { band: card.band, on: item.node.id, x: left, y: end, room: right - left - indent }, { size, data });
    box.line = [[middle, end]];
    if (bottom > end) {
      bottom += gap;
      box.line = [[right - indent / 2, end], [right - indent / 2, bottom], [middle, bottom]];
    }
    lines.push(middle, middle + talker);
    placed.push({ left, right, bottom, box, middle, end });
  }
  const row = Math.max(...placed.map(({ bottom }) => bottom)) + wire;
  for (const { right, bottom, box, middle, end } of placed) {
    box.line.push([middle, row]);
    const lane = middle + talker;
    if (bottom > end) {
      netmapPhonePast(out, box, right - indent / 2, [lane, row]);
      continue;
    }
    const level = end - NETMAP_BOX.pad / 2;
    netmapTalkerLines(out, box, (leave, at) => {
      const foot = at.y + at.height;
      const x = Math.min(Math.max(lane, at.x + NETMAP_TALKER.corner), at.x + at.width - NETMAP_TALKER.corner);
      const exit = foot + NETMAP_BOX.pad >= end ? [[x, foot], [x, level]] : netmapTurn(leave("left"), box.x + NETMAP_BOX.pad / 2, level);
      return [...exit, [lane, level], [lane, row]];
    });
  }
  return row;
}

// The talkers' lines of a box of own links with open branches under it, to `to` at its card. The branches' own lines have the
// left, so these go right, and past the branches beside the box's line, which runs down at `x` and moves over for them.
function netmapPhonePast(out, box, x, to) {
  const { past } = NETMAP_PHONE;
  const pills = box.pills.map((key) => out.pills.get(key));
  if (!pills.some((pill) => pill.sends)) return;
  const [start, corner, over, foot] = box.line;
  box.line = [[x - past, start[1]], [x - past, corner[1] - past], [over[0], over[1] - past], foot];
  // Under a row where a branch's line leaves a pill there is no room for a talker's too.
  const taken = new Set(box.pills.flatMap((key, index) => {
    const under = pills[index].y + pills[index].height;
    const [[, from]] = out.branches.get(key)?.line || [[]];
    return from === under ? [under + box.gap / 2] : [];
  }));
  netmapTalkerLines(out, box, (leave) => [...netmapTurn(leave("right"), x + past, corner[1] + past), [to[0], corner[1] + past], to], taken);
}

// A hub's bar; `marked` is how many of its joins it has a line of words for.
function netmapPhoneBar(out, band, marked, y, { x, room, hidden }) {
  const { line, more, note } = NETMAP_PHONE;
  const shut = netmapShut(band.stations, hidden);
  const lines = marked + (shut.length ? 1 : 0) + (band.linked ? 0 : 1);
  const slim = netmapSlim(band); // Fork feature (idle hubs on the one map, #272): js/netmap-layout.js
  const height = line + (lines ? more + note * (lines - 1) : 0);
  out.rails.set(band.id, {
    phone: true, x, y, width: room, height, band: band.id, hidden: shut, idle: band.linked ? null : { x, y }, slim,
    joins: [], // netmapPlaceJoins fills it
  });
  return y + height;
}

// A hub's boxes, under its bar, which ends at `bar`.
function netmapPhoneBoxes(out, band, bar, { x, room, hidden, size, data }) {
  const { gap, wire, second, pill } = NETMAP_PHONE;
  const kinds = netmapKinds(band.stations, hidden);
  const inset = kinds.length > 1 ? second.inset : 0;
  let y = bar;
  kinds.forEach(([kind, list], index) => {
    const at = { x: x + inset, y: y + (index ? gap : wire), room: room - inset };
    const box = netmapPlaceVia(out, { owner: band.id, band: band.id, kind, list, ...at, shape: pill, fill: true }, size); // js/netmap-via.js (#254)
    const level = at.y + NETMAP_BOX.title / 2;
    Object.assign(box, {
      phone: true, width: at.room,
      line: index ? [[at.x, level], [x + second.lane, level], [x + second.lane, bar]] : [[at.x + at.room / 2, at.y], [at.x + at.room / 2, bar]],
    });
    // A branch's line starts down the left padding, so where one is open the first talker's goes up the right.
    const open = list.some(({ node }) => data.branches.has(node.id));
    netmapTalkerLines(out, box, (leave, _pill, nth) => {
      if (index) return netmapTurn(leave("left"), x + second.talker, bar);
      const left = (nth % 2 === 0) !== open;
      const lane = NETMAP_BOX.pad / 2;
      return netmapTurn(leave(left ? "left" : "right"), left ? at.x + lane : at.x + at.room - lane, bar);
    });
    y = netmapPhoneBranches(out, box, { band: band.id, on: "", x: at.x, y: at.y + box.height, room: at.room }, { size, data });
  });
  return y;
}

// The open branches of the pills or far nodes in `box`, from its end at `y`, each followed by the ones opened inside it.
// The last one's is the nearest and has the innermost lane, so the lines lie inside one another and none cross.
function netmapPhoneBranches(out, box, { band, on, x, y, room }, { size, data }) {
  const { gap, indent } = NETMAP_PHONE;
  const spots = (box.pills || box.nodes).map((key) => [key, out.pills.get(key) || out.far.get(key)]);
  const open = spots.filter(([, at]) => data.branches.has(at.id)).reverse();
  const inner = spots[0][1].x - x; // the box's left padding, which the lanes share
  open.forEach(([key, at], index) => {
    const branch = netmapPlaceBranch(out, { key, of: at.id, on, band, x: x + indent, y: y + gap, room: room - indent }, data, size);
    const lane = x + (inner * (open.length - index)) / (open.length + 1);
    const level = branch.y + NETMAP_BRANCH.title / 2;
    const exit = netmapCrowdPhoneExit(box, netmapPhoneExit(at, x + inner, open.map(([, other]) => other)), lane);
    branch.line = [...exit, [lane, exit.at(-1)[1]], [lane, level], [branch.x, level]];
    if (out.spine) branch.line = netmapChipPhoneLine(box, at, branch, index, open.length); // Fork feature (#258): js/netmap-chips.js
    // Fork feature (map while talking, #258): where branches are chips, one opened in a branch is in its box.
    y = size.cards ? branch.y + branch.height
      : netmapPhoneBranches(out, branch, { band, on: "", x: branch.x, y: branch.y + branch.height, room: room - indent }, { size, data });
  });
  return y;
}

// Where a branch's line leaves its node on the way left: straight out of the first in a row, and under any other into the
// space below the row, the further left the higher. Fork feature (map while talking, #255): a pill whose
// "+N" is beside it (netmapMoreApart) has its line from under that, the first in a row's too.
function netmapPhoneExit(at, first, open) {
  const bottom = at.y + at.height;
  const apart = netmapMoreApart(at);
  if (at.x <= first && !apart) return [[at.x, at.y + at.height / 2]];
  const row = open.filter((other) => other.y === at.y && (apart || other.x > first)).map((other) => other.x).sort((a, b) => a - b);
  const level = bottom + (NETMAP_PHONE.gap * (row.indexOf(at.x) + 1)) / (row.length + 1);
  const more = netmapMoreSpot(at);
  const x = apart ? at.x + more.x + more.width / 2 : at.x + 12;
  return [[x, bottom], [x, level]];
}

// As many columns as fit, and the width of each once they share all the room.
function netmapPhoneColumns(width, gap, room) {
  const count = Math.max(1, Math.floor((room + gap) / (width + gap)));
  return { count, width: Math.floor((room + gap) / count) - gap };
}

// ---- Drawing ----

// Where a bar's lines go: its name's, and the one at `index` under it.
function netmapPhoneLine(lines, index = -1) {
  return index < 0 ? (lines ? 20 : 27) : 37 + NETMAP_PHONE.note * index;
}

function netmapDrawBar(element, node, at, live) {
  const { name, tag: mark, number } = netmapRailFace(node);
  const { gap } = NETMAP_PHONE;
  const counts = netmapCounts(at.hidden, live);
  const left = NETMAP_FACE.rail;
  const room = at.width - left - NETMAP_FACE.end;
  const joins = at.joins.filter((join) => netmapMode(join.link, node.id)).map((join) => netmapJoinLine(node.id, join, room));
  const lines = joins.length + (at.idle ? 1 : 0) + (counts.length ? 1 : 0);
  const timer = node.tx ? netmapTxWidth(live.size) + gap : 0;
  netmapPlate(element, at, 8);
  netmapBody(element, JSON.stringify(["bar", name, mark, number, at.width, joins, at.idle !== null, counts, node.tx, node.tot]), () => {
    const base = netmapPhoneLine(lines);
    // The name is cut to leave the tag and number whole.
    const line = room - timer;
    const [badge, taken] = mark ? netmapTag(mark, 0, base, line / 3) : [null, 0];
    // So does the time-out warning, which covers them (#377).
    const end = Math.max(taken + netmapWidth("number", number), node.tot ? netmapTotWidth(live.size) : 0);
    const shown = netmapFit("name", name, line - gap - end);
    const next = left + netmapWidth("name", shown) + gap;
    badge?.setAttribute("transform", `translate(${next} 0)`);
    const notes = [...joins, ...(at.idle ? ["No links"] : [])];
    return [
      ...(node.tot ? [netmapTotDraw(node.tot, next, base - 4, live.size)] : []),
      netmapText("name", shown, left, base), ...(badge ? [netmapTotUnder(badge)] : []), netmapTotUnder(netmapText("number", number, next + taken, base)),
      ...notes.map((text, index) => netmapText("note", text, left, netmapPhoneLine(lines, index))),
      ...(counts.length ? [netmapHiddenLine(counts, left, netmapPhoneLine(lines, notes.length), room)] : []),
      ...(node.tx ? [netmapTxMark(node.tx, at.width - NETMAP_FACE.end - netmapTxWidth(live.size), base - 4, live.size)] : []),
    ];
  });
  element.querySelector(":scope > .wire").classList.add("none");
  netmapDrawJoins(element, at, live);
  netmapDescribeRail(element, node, at, counts, live);
}

// What the line of a join that isn't a plain one says in words too: "↳ joined to Hub, listens only". Where it doesn't fit,
// the hub's name is cut and not what follows it.
function netmapJoinLine(id, join, room) {
  const name = nodeLabel(join.to) || join.to;
  const said = (shown) => `↳ ${netmapJoinSaid(id, join, shown)}`;
  const spare = room - netmapWidth("note", said(""));
  return said(netmapFit("note", name, spare));
}

// The counts of the boxes the chips hide, on one line: "Hidden: 6 nodes, 4 apps". A talker's callsign in place of its
// box's count is in its own color, and each has its share of the room, so a long name can't push one off.
function netmapHiddenLine(counts, x, y, room) {
  const element = netmapText("note", "", x, y);
  const share = (room - netmapWidth("note", "Hidden: , ")) / counts.length;
  element.append("Hidden: ", ...counts.flatMap(({ text, keyed }, index) => {
    const part = netmapSvg("tspan", keyed ? { class: "keyed" } : {});
    part.textContent = netmapFit("note", text, share);
    return index ? [", ", part] : [part];
  }));
  return element;
}

// The lines under a card's label: what its line, or the third line of a card beside a rail, would say.
function netmapPhoneNotes(node, { band, link, also }) {
  const mode = netmapMode(link, node.id);
  return [
    ...(node.online ? [] : [{ text: "offline" }]), ...(mode ? [{ text: mode }] : []),
    ...also.map((other) => netmapAlso(band, other)).map(({ said, warn }) => ({ text: warn ? `⚠ ${said}` : said, warn })),
  ];
}

// The font of a card's name: a little smaller under its tower, where three cards share a narrow phone.
function netmapPhoneFont(above) {
  return above ? "call" : "name";
}

// The widths a card needs: its whole name beside the tower; under it the name's longest word, since there it can take
// several lines. Both have room for the timer, so a card is no wider while its repeater talks.
function netmapPhoneNeeds(node, size) {
  const { face, end, side } = NETMAP_PHONE;
  const timer = netmapTxWidth(size);
  const word = Math.max(...node.name.split(" ").map((part) => size.width(netmapPhoneFont(true), part)));
  return {
    beside: Math.ceil(face + Math.max(timer, size.width(netmapPhoneFont(false), node.name)) + end),
    above: Math.ceil(2 * side + Math.max(timer, word)),
  };
}

// A text in as many lines as its words need, of which one longer than a line is cut.
function netmapWrap(role, text, room, { width }) {
  const lines = [];
  for (const word of text.split(" ")) {
    const longer = `${lines.at(-1)} ${word}`;
    if (lines.length && width(role, longer) <= room) lines[lines.length - 1] = longer;
    else lines.push(word);
  }
  return lines.map((line) => netmapFit(role, line, room, width));
}

// A card's name and notes in lines, and the width they have. The counts of hidden boxes follow them, a line each.
function netmapPhoneWords(node, at, size) {
  const { face, end, side } = NETMAP_PHONE;
  const room = at.width - (at.above ? 2 * side : face + end);
  return {
    room, name: netmapWrap(netmapPhoneFont(at.above), node.name, room, size),
    notes: netmapPhoneNotes(node, at).flatMap((note) => netmapWrap("note", note.text, room, size).map((text) => ({ ...note, text }))),
  };
}

// What the layout needs to know of a card's words (netmapPhoneLayout).
function netmapPhoneSize(size) {
  return {
    needs: (node) => netmapPhoneNeeds(node, size),
    lines: (node, at) => {
      const { name, notes } = netmapPhoneWords(node, at, size);
      return { name: name.length, notes: notes.length + at.hidden.length };
    },
  };
}

// The words are in the middle of the card's height; the talker's timer comes between the name and the notes.
function netmapDrawPhoneCard(element, node, at, live) {
  const { name: line, note, timer, tower: mast, face, side } = NETMAP_PHONE;
  const { room, name, notes } = netmapPhoneWords(node, at, live.size);
  const lines = [...notes, ...netmapCounts(at.hidden, live).map((count) => ({ ...count, text: netmapFit("note", count.text, room) }))];
  netmapPlate(element, at, 8);
  netmapBody(element, JSON.stringify(["phone", at.above, name, lines, at.width, at.height, node.tx, node.tot]), () => {
    const timed = node.tx || node.tot; // one line for both: the warning covers the timer (#377)
    const tall = (at.above ? mast : 0) + line * name.length + (timed ? timer : 0) + note * lines.length;
    const top = (at.height - tall) / 2;
    const tower = netmapTower();
    tower.setAttribute("transform", at.above ? `translate(${at.width / 2 - 10.8} ${top}) scale(0.72)` : `translate(4 ${at.height / 2 - 10}) scale(0.72)`);
    const left = at.above ? side + room / 2 : face;
    const words = (role, text, y) => {
      const element = netmapText(role, text, left, y);
      if (at.above) element.setAttribute("text-anchor", "middle");
      return element;
    };
    const names = top + (at.above ? mast : 0);
    const under = names + line * name.length;
    const after = under + (timed ? timer : 0);
    const from = (width) => (at.above ? left - width / 2 : left);
    return [
      ...(node.tot ? [netmapTotDraw(node.tot, from(netmapTotWidth(live.size)), under + timer / 2 + 1, live.size)] : []),
      tower, ...name.map((text, index) => words(netmapPhoneFont(at.above), text, names + 12 + line * index)),
      ...(node.tx ? [netmapTotUnder(netmapTxMark(node.tx, from(netmapTxWidth(live.size)), under + timer / 2 + 1, live.size))] : []),
      ...lines.map(({ text, warn, keyed }, index) => words(`note${warn ? " warn" : keyed ? " keyed" : ""}`, text, after + 11 + note * index)),
    ];
  });
  netmapDrawCardLine(element, node, at, live);
  element.classList.toggle("connecting", at.link?.mode === "connecting"); // as its line is
}

// A box's name: one of a repeater's own links says whose they are where that fits, since it can be wider than its card.
function netmapPhoneBoxTitle({ kind, owner }, room) {
  const whose = `Linked to ${nodeLabel(owner) || owner}`;
  return kind === "own" && netmapWidth("title", whose) <= room ? whose : NETMAP_BOX_NAMES[kind];
}
