// Fork feature (network map, arakasi1/sm-elite#167): the map where it is too narrow for its columns, on a phone or in
// a narrow column of the page. A band's columns are stacked: the hub as a bar across the top, its repeaters' cards
// (the tower and the label) in rows under it, then each box at full width. Nothing scrolls sideways. It is the same
// map: the same message, bands, boxes, pills and selection, drawn by the same elements, so turning a phone only moves
// them.
//
// There are no lines, so what they say is written or marked instead: a hub joined to another says so on its bar, a
// repeater's card says when it only listens or is still connecting, and a small loudspeaker stands on every bar, card
// and box the audio reaches. It is in the text's own colour: the Transmitting colour is the talker's.
//
// Loaded after netmap-layout.js and before netmap-timer.js and netmap.js, and uses their functions and netmap-far.js's
// only when called.
// netmapLayout hands over to netmapPhoneLayout; what it returns is marked `phone`, and so is each card, bar and box in
// it, which netmap.js then draws with the functions here. The layout half touches neither the page nor netmapState.

const NETMAP_PHONE = {
  least: 200, // a stage narrower than any phone (a window being dragged shut) still gets a drawing this wide
  pad: 8, // from the stage's edges
  gap: 8, beside: 6, // between a bar, row or box and the one under it; between two cards side by side
  line: 44, more: 4, note: 15, // a bar's or card's height: with its name alone, more with a first line under it, and for each after it
  pill: { height: 36, gap: 8, under: true }, // as NETMAP_PILL: taller, for a finger, and 44 from one row to the next; a talker's timer goes under its words
  far: { height: 32, gap: 12 }, // as NETMAP_FAR_NODE: smaller than a live pill, and 44 again
  indent: 14, deepest: 3, // a branch, from what it hangs from; one further in than this is level with the last
  tap: 44, // a "+N", each way
  timed: 18, // the name's line on a card with the talker's timer under it
  face: 30, end: 6, mark: 14, // a card's words, right of its tower; what's kept right of them; the loudspeaker's width
};

// ---- Layout ----

// The stage width under which a band is stacked: what its columns need with the box at its narrowest, so anything wider
// shows the columns without scrolling them sideways. That is 524 to 648, by how long the site's labels are. A site with
// no repeaters is measured as if it had a card's column: without one its columns would still squeeze onto a phone.
function netmapPhoneBelow(card, rail) {
  return 2 * NETMAP_PAD + Math.max(card, NETMAP_CARD.min) + rail + 2 * NETMAP_WIRE + NETMAP_BOX.min;
}

// netmapLayout's answer for a narrow stage: the same shapes, with no line on anything. `net` is netmapGroups's and
// `joins` netmapPlanJoins's. size.phone(node, at) is the width a card's words need and how many lines go under its label.
function netmapPhoneLayout(net, joins, data, stage, size) {
  const { least, pad, gap } = NETMAP_PHONE;
  const hidden = stage.hidden || new Set();
  const width = Math.max(stage.width, least);
  const out = { phone: true, width, height: 0, bands: [], cards: new Map(), rails: new Map(), boxes: new Map(), pills: new Map(), branches: new Map(), far: new Map() };
  const space = { x: pad, room: width - 2 * pad, hidden, size };
  // By every repeater's label, in this band or not, so a card keeps its width when it moves.
  const needs = net.repeaters.map((node) => size.phone(node).width);
  const columns = netmapPhoneColumns(netmapPhoneUsual(needs), NETMAP_PHONE.beside, space.room);
  let y = pad;
  net.bands.forEach((band, index) => {
    const top = y;
    if (band.hub) y = netmapPhoneBar(out, band, joins.filter((join) => join.lower === index).map(({ link, upper }) => ({ link, to: net.bands[upper].id, line: null })), y, space);
    else y += NETMAP_HEADING;
    y = netmapPhoneCards(out, band, y, columns, space);
    const boxes = band.repeaters.flatMap(({ node, stations }) => {
      const own = stations.filter((item) => !hidden.has(netmapStation(item.node)));
      return (band.hub ? [["own", own]] : netmapKinds(stations, hidden)).map(([kind, list]) => ({ owner: node.id, kind, list }));
    });
    if (band.hub) boxes.push(...netmapKinds(band.stations, hidden).map(([kind, list]) => ({ owner: band.id, kind, list })));
    for (const { owner, kind, list } of boxes) {
      if (!list.length) continue;
      const box = netmapPlaceBox(out, { owner, band: band.id, kind, list, x: pad, y, room: space.room, shape: NETMAP_PHONE.pill, fill: true }, size);
      Object.assign(box, { phone: true, width: space.room });
      y = netmapPhoneBranches(out, box.pills, { band: band.id, on: kind === "own" ? owner : "", y: y + box.height + gap, level: 1 }, data, space);
    }
    out.bands.push({ id: band.id, y: top, height: y - gap - top, ...(band.hub ? {} : { title: { x: pad, y: top + 12 } }) });
    y += NETMAP_BAND_GAP - gap;
  });
  out.height = out.bands.length ? y - NETMAP_BAND_GAP + pad : 0;
  return out;
}

// The widest that isn't far wider than the rest, as in a box (netmapPlaceBox).
function netmapPhoneUsual(widths) {
  const middle = [...widths].sort((a, b) => a - b)[widths.length >> 1];
  return Math.max(0, ...widths.filter((width) => width <= middle * NETMAP_PILL.usual));
}

// As many columns as fit, and the width of each once they share all the room.
function netmapPhoneColumns(width, gap, room) {
  const count = Math.max(1, Math.floor((room + gap) / (width + gap)));
  return { count, width: Math.floor((room + gap) / count) - gap };
}

// A bar's or a card's height with this many lines under its name.
function netmapPhoneHeight(lines) {
  const { line, more, note } = NETMAP_PHONE;
  return line + (lines ? more + note * (lines - 1) : 0);
}

// A hub's bar, at `y`; returns where the next thing goes, as the others below do.
function netmapPhoneBar(out, band, joins, y, { x, room, hidden }) {
  const shut = netmapShut(band.stations, hidden);
  const height = netmapPhoneHeight(joins.length + (shut.length ? 1 : 0) + (band.linked ? 0 : 1));
  out.rails.set(band.id, { phone: true, x, y, width: room, height, band: band.id, hidden: shut, idle: band.linked ? null : { x, y }, joins });
  return y + height + NETMAP_PHONE.gap;
}

// A band's cards in rows. One whose label or lines need more than a column takes two or more.
function netmapPhoneCards(out, band, y, { count, width }, { x, room, hidden, size }) {
  const { gap, beside } = NETMAP_PHONE;
  let row = [];
  let used = 0;
  const close = () => {
    const height = Math.max(0, ...row.map((card) => card.height));
    for (const card of row) card.height = height; // a row of cards is level
    if (row.length) y += height + gap;
    [row, used] = [[], 0];
  };
  for (const item of band.repeaters) {
    const card = { phone: true, band: band.id, link: item.link, also: item.also, hidden: netmapShut(item.stations, hidden), line: null };
    const needs = size.phone(item.node, card);
    const span = Math.min(Math.ceil((needs.width + beside) / (width + beside)), count);
    if (used + span > count) close();
    Object.assign(card, { x: x + used * (width + beside), y, width: Math.min(span * (width + beside) - beside, room), height: netmapPhoneHeight(needs.lines) });
    out.cards.set(item.node.id, card);
    row.push(card);
    used += span;
  }
  close();
  return y;
}

// The open branches of these pills or far nodes, one under the other, each followed by the ones opened inside it.
function netmapPhoneBranches(out, keys, { band, on, y, level }, data, space) {
  const { gap, indent, deepest } = NETMAP_PHONE;
  const inset = indent * Math.min(level, deepest);
  for (const key of keys) {
    const { id } = out.pills.get(key) || out.far.get(key);
    if (!data.branches.has(id)) continue;
    const box = netmapPlaceBranch(out, { key, of: id, on, band, x: space.x + inset, y, room: space.room - inset }, data, space.size);
    y = netmapPhoneBranches(out, box.nodes, { band, on: "", y: y + box.height + gap, level: level + 1 }, data, space);
  }
  return y;
}

// ---- Drawing ----

// The loudspeaker on what the audio reaches, NETMAP_PHONE.mark wide from `x`.
function netmapReached(x, y) {
  const mark = netmapSvg("g", { class: "netmap-reached", "aria-hidden": "true" });
  mark.append(
    netmapSvg("path", { class: "cone", d: `M${x} ${y - 2.5}h3l4.5 -3.5v12l-4.5 -3.5h-3z` }),
    netmapSvg("path", { class: "wave", d: `M${x + 10} ${y - 2.5}a3.6 3.6 0 0 1 0 5M${x + 11.8} ${y - 4.8}a6.8 6.8 0 0 1 0 9.6` }),
  );
  return mark;
}

// Whether the audio's path leads to this node: it hears the talker, or passes it on.
function netmapReaches(audio, id) {
  return [...audio].some((way) => way.endsWith(`>${id}`));
}

// Where a bar's or card's lines go: its name's, and the one at `index` under it.
function netmapPhoneLine(lines, index = -1) {
  return index < 0 ? (lines ? 20 : 27) : 37 + NETMAP_PHONE.note * index;
}

function netmapDrawBar(element, node, at, live) {
  const { name, tag: mark, number } = netmapRailFace(node);
  const { gap, mark: speaker } = NETMAP_PHONE;
  const counts = netmapCounts(at.hidden, live);
  const reached = netmapReaches(live.audio, node.id);
  const left = NETMAP_FACE.rail;
  const room = at.width - left - NETMAP_FACE.end;
  const joins = at.joins.map((join) => netmapJoinLine(node.id, join, room));
  const lines = joins.length + (at.idle ? 1 : 0) + (counts.length ? 1 : 0);
  const timer = node.tx ? netmapTxWidth() + gap : 0;
  netmapPlate(element, at, 8);
  netmapBody(element, JSON.stringify(["bar", name, mark, number, at.width, joins, at.idle !== null, counts, reached, node.tx]), () => {
    const base = netmapPhoneLine(lines);
    // The name is cut to leave the tag and number whole. The loudspeaker's place is kept free, so the words don't change when it comes.
    const line = room - gap - speaker - timer;
    const [badge, taken] = mark ? netmapTag(mark, 0, base, line / 3) : [null, 0];
    const shown = netmapFit("name", name, line - gap - taken - netmapWidth("number", number));
    const next = left + netmapWidth("name", shown) + gap;
    badge?.setAttribute("transform", `translate(${next} 0)`);
    const notes = [...joins, ...(at.idle ? ["No links"] : [])];
    return [
      netmapText("name", shown, left, base), ...(badge ? [badge] : []), netmapText("number", number, next + taken, base),
      ...notes.map((text, index) => netmapText("note", text, left, netmapPhoneLine(lines, index))),
      ...(counts.length ? [netmapHiddenLine(counts, left, netmapPhoneLine(lines, notes.length), room)] : []),
      ...(node.tx ? [netmapTxMark(node.tx, at.width - NETMAP_FACE.end - speaker - timer, base - 4)] : []),
      ...(reached ? [netmapReached(at.width - NETMAP_FACE.end - speaker, base - 5)] : []),
    ];
  });
  element.querySelector(":scope > .wire").classList.add("none");
  netmapDrawJoins(element, { ...at, joins: [] }, live); // the bar's words say it
  netmapDescribeRail(element, node, at, counts, live);
}

// "↳ joined to Hub, listens only": where it doesn't fit, the hub's name is cut and not what follows it.
function netmapJoinLine(id, join, room) {
  const name = nodeLabel(join.to) || join.to;
  const said = (shown) => `↳ ${netmapJoinSaid(id, join, shown)}`;
  const spare = room - netmapWidth("note", said(""));
  return said(netmapFit("note", name, spare));
}

// The counts of the boxes the chips hide, on one line: "Hidden: 6 nodes, 4 apps". A talker's callsign in place of its
// box's count is in its own colour, and each has its share of the room, so a long name can't push one off.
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

// What the layout needs to know of a card: the width of its words, and how many lines go under its label. The counts of
// hidden boxes have a line each but no say in the width, since one changes to a callsign whenever somebody keys up.
function netmapPhoneNeeds(node, at = { also: [], hidden: [] }) {
  const { face, end, mark } = NETMAP_PHONE;
  const notes = netmapPhoneNotes(node, at);
  const widths = [netmapWidth("name", netmapCardFace(node).name) + NETMAP_FACE.part + mark, ...notes.map(({ text }) => netmapWidth("note", text))];
  // A timer always has room, so a card is no wider while its repeater talks.
  return { width: Math.ceil(face + Math.max(netmapTxWidth(), ...widths) + end), lines: notes.length + at.hidden.length };
}

// The talker's timer goes under the label, where a card has a little room to spare, so its row stays as tall as it was. On
// one with other lines it takes the end of the first, which is cut for it.
function netmapDrawPhoneCard(element, node, at, live) {
  const { line, more, face, end, mark, timed } = NETMAP_PHONE;
  const { name } = netmapCardFace(node);
  const notes = [...netmapPhoneNotes(node, at), ...netmapCounts(at.hidden, live)];
  const reached = netmapReaches(live.audio, node.id);
  const room = at.width - face - end;
  netmapPlate(element, at, 8);
  netmapBody(element, JSON.stringify(["phone", name, notes, at.width, at.height, reached, node.tx]), () => {
    const base = notes.length ? netmapPhoneLine(notes.length) : node.tx ? timed : at.height / 2 + 5; // level with the others in its row
    const left = room - netmapTxWidth() - NETMAP_FACE.part;
    const cut = (text, index) => {
      if (!node.tx || index) return netmapFit("note", text, room);
      return left < netmapWidth("note", "…") * 3 ? "" : netmapFit("note", text, left);
    };
    const tower = netmapTower();
    tower.setAttribute("transform", `translate(4 ${Math.min(at.height, line + more) / 2 - 10}) scale(0.72)`);
    return [
      tower, netmapText("name", netmapFit("name", name, room - NETMAP_FACE.part - mark), face, base),
      ...notes.map(({ text, warn, keyed }, index) => netmapText(`note${warn ? " warn" : keyed ? " keyed" : ""}`, cut(text, index),
        face, netmapPhoneLine(notes.length, index))),
      ...(node.tx ? [notes.length ? netmapTxMark(node.tx, at.width - end - netmapTxWidth(), 33) : netmapTxMark(node.tx, face, 32)] : []),
      ...(reached ? [netmapReached(at.width - end - mark, base - 5)] : []),
    ];
  });
  netmapDescribeCard(element, node, at, live);
  element.classList.toggle("connecting", at.link?.mode === "connecting"); // as its line is
  element.querySelector(":scope > .wire").classList.add("none");
}

// A box's name on its own: one that isn't the hub's says whose it is, since it no longer hangs from its card.
function netmapPhoneBoxTitle({ kind, owner, band }) {
  const name = nodeLabel(owner) || owner;
  if (kind === "own") return `Linked to ${name}`;
  return band ? NETMAP_BOX_NAMES[kind] : `${NETMAP_BOX_NAMES[kind]} on ${name}`;
}

function netmapDrawPhoneBox(element, at, layout, live) {
  const { gap, mark } = NETMAP_PHONE;
  const count = at.pills.length;
  const title = netmapPhoneBoxTitle(at);
  const reached = at.pills.some((pill) => live.audio.has(`${at.owner}>${layout.pills.get(pill).id}`));
  netmapAttrs(element.querySelector(":scope > .plate"), { x: 0, y: 0, width: at.width, height: at.height });
  netmapBody(element, JSON.stringify(["phone", title, count, at.width, reached]), () => {
    const left = NETMAP_FACE.end;
    const shown = netmapFit("title", title, at.width - 2 * left - netmapWidth("count", String(count)) - NETMAP_FACE.part - gap - mark);
    return [
      netmapText("title", shown, left, 17), netmapText("count", count, left + netmapWidth("title", shown) + NETMAP_FACE.part, 17),
      ...(reached ? [netmapReached(at.width - left - mark, 13)] : []),
    ];
  });
  element.querySelector(":scope > .wire").classList.add("none");
}

const NETMAP_FOLLOWING = 3000; // how long a branch just opened is kept in view, ms

// Bring the branch this page just opened into view: it can be a long way under its pill in a busy box. A smooth scroll
// goes to where the branch was when it set off, and what is above it can change on the way or just after (someone leaves a
// box, a hub card loses a row). So whenever the page is at rest it goes the rest of the way, until the time is up or the
// visitor does something themselves.
function netmapFollowPhoneBranch(key) {
  const until = Date.now() + NETMAP_FOLLOWING;
  const done = new AbortController();
  let was = scrollY;
  const show = () => {
    const branch = netmapState.items.get(`branch ${key}`);
    if (!branch || Date.now() > until) done.abort();
    else if (scrollY !== was) was = scrollY;
    // One taller than the screen starts at its name; "nearest" would leave it wherever it fills the screen.
    else branch.scrollIntoView({
      block: branch.getBoundingClientRect().height > innerHeight ? "start" : "nearest", inline: "nearest", behavior: netmapStill() ? "auto" : "smooth",
    });
  };
  show();
  const timer = setInterval(show, 100);
  done.signal.addEventListener("abort", () => clearInterval(timer));
  for (const type of ["touchstart", "wheel", "pointerdown", "keydown"]) {
    addEventListener(type, () => done.abort(), { capture: true, passive: true, signal: done.signal });
  }
}
