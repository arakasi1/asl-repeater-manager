// Fork feature (network map far rings, #100): with network_map =
// asl, the network beyond our links, drawn as branches a visitor opens
// (#166). The server adds to the map's message what AllStarLink's
// stats say (asl_rm/netmap_far.py): on a node, how many of its links lead beyond
// the map ("more") and when its stats were read ("asof"); and for each open branch
// its far nodes ("far": true), each with the node it hangs from ("via").
//
// A "+N" at the end of a pill opens that node's branch, for every page that shows
// the map (the server keeps which are open), and a second click closes it. The
// branch is a dimmed box to the right of everything live in its band, or on a new
// row below where the map isn't wide enough for that (#189), named
// after its node and joined to it by a line, and its nodes have a "+N" of their own.
// The rail stands between a repeater's own links and that box: its name says whose
// link it is instead of a line.
// The live part of a band never moves for a branch, and nothing is ever wider than
// the map: a band only gets taller when its branches reach further down than it. The
// page that opened one scrolls to it if it is off the screen. On a phone it goes
// under the box of its pill instead, set in, with a line down to it
// (js/netmap-phone.js, #186).
//
// Far nodes are never live. One whose stats say it is keyed gets a dotted ring: it
// is no talker, has no glow and no audio runs to it.
//
// Loaded after netmap.js, whose functions it uses, and before app.js; netmap.js and
// netmap-layout.js call in here for anything far, only when called.

const NETMAP_FAR_NODE = { height: 22, gap: 5, max: 180, rows: 10, columns: [2, 4] }; // columns: as many as keep to `rows`
// title: as a live box's; lane: between two lines side by side; clear: from a box to a line that passes it. With more than a
// `few` open, their lines (netmapBranchesSpread): edge: from one to the map's edge; close: between two, before the boxes they
// pass give up `spare` of their right padding.
const NETMAP_BRANCH = { pad: 8, title: 24, lane: 5, clear: 8, few: 2, edge: 4, close: 3, spare: 4 };
// The "+N" inside a pill's end, and the room it takes there: kept whether there is one or not, since the stats come in
// one node at a time and each would otherwise widen its pill and wrap the box again.
const NETMAP_MORE = { width: 32, inset: 3, room: 32, gap: 4 }; // gap: #255's, netmapMoreApart
const NETMAP_OPENING = 5000; // how long a click waits for its branch before it no longer scrolls the page, ms
const NETMAP_CLICKS = 1100; // between two clicks sent: the server drops a second one within a second (its MORE_GAP), ms
const NETMAP_FOLLOWING = 3000; // how long a branch just opened is kept in view, ms

// ---- What the message says ----

// The far nodes by the node whose branch they are in, each as a { node, link } like the layout's other stations.
function netmapBranches(data) {
  const links = new Map();
  for (const link of data.links) {
    if (!link.far) continue;
    links.set(`${link.a}|${link.b}`, link);
    links.set(`${link.b}|${link.a}`, link);
  }
  const branches = new Map();
  for (const node of data.nodes) {
    if (!node.far) continue;
    if (!branches.has(node.via)) branches.set(node.via, []);
    branches.get(node.via).push({ node, link: links.get(`${node.via}|${node.id}`) || { mode: "transceive" } });
  }
  return branches;
}

// The room a node's pill keeps for a "+N", whether there is one or not: 0 where there never is.
function netmapMoreRoom(node, { cards, crawls, chip }) {
  if (!crawls || netmapKind(node) !== "outside") return 0;
  return cards ? chip.narrow : NETMAP_MORE.room; // #258: a chip's, js/netmap-chips.js
}

// What a pill's place says of that, for the lines and the drawing: moreRoom, netmapMoreRoom's, and chipRoom, that of the chip
// beside it on a map with cards, else 0. `wide` is for a pill alone's (#258).
function netmapMoreRooms(node, size, wide = false) {
  return { moreRoom: netmapMoreRoom(node, size), chipRoom: size.cards ? size.chip[wide ? "wide" : "narrow"] : 0 };
}

function netmapMoreRoomAt(at) {
  return at.chipRoom || NETMAP_MORE.room;
}

// On a map with cards a pill's "+N" is not in the pill but beside it (#255), in that room, where its branch's line leaves; the pill's plate stops short of it, so the talker's
// fill holds only its own marks, words and time. `gap` is between the two. A far node's stays inside its own.
function netmapMoreApart(at) {
  return Boolean(at.chipRoom);
}

// Where a "+N" is in the place `at` of its pill or far node: from its left, and how wide.
function netmapMoreSpot(at) {
  const { width, inset, gap } = NETMAP_MORE;
  const room = netmapMoreRoomAt(at);
  return netmapMoreApart(at) ? { x: at.width - room + gap, width: room - gap } : { x: at.width - width - inset, width };
}

// A pill's place, short of a "+N" beside it: where its plate, glow and ring go.
function netmapMorePlate(node, at, branches) {
  const beside = netmapMoreApart(at) && at.moreRoom && (node.more || branches.has(node.id));
  return beside ? { ...at, width: at.width - netmapMoreRoomAt(at) } : at;
}

// That room as far as it is empty: words that would be cut may run into it.
function netmapMoreSpare(node, at, branches) {
  return node.more || branches.has(node.id) ? 0 : at.moreRoom;
}

// A pill's parts, and how far they are too wide for it. Where a "+N" would cut the callsign (a repeater's own links
// hang in a narrow box) the number goes instead: it is in the pill's name and the details.
function netmapMoreParts(at, parts, over, size) {
  const number = parts.find(([role]) => role === "number");
  if (!over || !number || !at.moreRoom) return [parts, over];
  return [parts.filter((part) => part !== number), Math.max(0, over - netmapPartWidth(number, size) - NETMAP_FACE.part)];
}

// ---- Layout ----

// The open branches of a band's pills (#189). Each goes right of what it hangs from where it fits the
// map's width, and else on a new row below, from the left edge of the boxes, with its own branches beside it or on rows
// below in turn. Returns how far below `top` they reach. A pill on two of our hubs has its branch beside both, as it has
// a pill on both.
//
// No line crosses another. Those going down run right of everything they pass, the one that starts highest outermost, so
// the rows take them from the inside out: the lowest node's branch is the nearest, as on a phone.
function netmapPlaceBranches(out, band, top, { railX, boxX, room }, data, size) {
  const inBand = (at) => at.band === band;
  const live = [...out.rails.values(), ...out.boxes.values()].filter(inBand);
  const limit = boxX + room;
  const at = { band, top, limit };
  // Only the boxes are in the way of a row; the cards and the rail are left of it.
  const first = netmapBranchesBeside(out, at, [...out.pills].filter(([, pill]) => inBand(out.boxes.get(pill.box))), {
    edge: Math.max(...live.map((item) => item.x + Math.max(item.width, item.most || 0))), // the same during a key-up
    bottom: Math.max(top - NETMAP_STACK, ...live.filter((item) => item.pills && item.x > railX).map((item) => item.y + item.height)),
  }, data, size);
  const { clear, lane, few } = NETMAP_BRANCH;
  // Each row's right edge, and where the line down to it is: a line goes right of the row it starts in, and of every row
  // it passes with that row's line.
  const rows = [{ edge: first.edge, down: 0 }];
  const waiting = first.below.map((item) => ({ ...item, from: 0 }));
  const lines = [];
  let { bottom } = first;
  while (waiting.length) {
    const { key, pill, on, from, line, box: source } = waiting.pop();
    const box = netmapPlaceBranch(out, { key, of: pill.id, on, band, x: boxX, y: bottom + NETMAP_STACK, room }, data, size);
    const least = Math.max(...rows.slice(from).map((row) => row.edge + clear));
    const down = on ? 0 : Math.max(least, ...rows.slice(from + 1).map((row) => row.down + lane));
    if (!on) lines.push({ box, source, line, least, down });
    const row = netmapBranchesBeside(out, { ...at, top: box.y }, netmapChipOpeners(out, box, size),
      { edge: box.x + box.width, bottom: box.y + box.height }, data, size);
    waiting.push(...row.below.map((item) => ({ ...item, from: rows.length })));
    rows.push({ edge: row.edge, down });
    bottom = row.bottom;
  }
  // A site without roles keeps its drawing (ADR 0003).
  if (data.branches.size > few && data.nodes.some(({ role }) => role)) netmapBranchesSpread(lines, limit, [...out.boxes.values(), ...out.branches.values()].filter(inBand));
  netmapBranchesDown(lines, limit);
  return Math.ceil(bottom - top);
}

// The branches that fit right of `edge`, in columns: those of `from`, then those of the far nodes in them, and so on.
// Returns the right `edge` and the `bottom` of it all, and the ones that go `below`, the last to be placed first. The line
// of one of those passes between the boxes of each column, in a place of its own as if it had a box there, and comes out
// at the edge.
function netmapBranchesBeside(out, { band, top, limit }, from, { edge, bottom }, data, size) {
  const below = [];
  let open = netmapOpenBranches(out, from, data);
  for (;;) {
    const x = edge + NETMAP_WIRE + NETMAP_BRANCH.lane * (open.length - 1);
    const fits = ({ pill, on }) => x + netmapBranchShape({ of: pill.id, on }, data, size).width <= limit;
    const beside = new Set(open.filter(fits));
    // One of a repeater's own links has no line to take along, and its row comes after the others'.
    below.unshift(...open.filter((item) => item.on && !beside.has(item)).reverse());
    if (!beside.size) return { edge, bottom, below: [...below, ...open.filter((item) => !item.on)] };
    const passing = [];
    const opened = [];
    let y = top;
    open.forEach((item, index) => {
      const { key, pill, on, line, level } = item;
      const from = line.at(-1)[1]; // its level, or higher where its box is scrolled (js/netmap-crowd.js)
      const turn = x - NETMAP_WIRE / 2 - NETMAP_BRANCH.lane * index; // the upper a line starts, the further right it turns down
      const down = (to) => [...line, ...(to === from ? [] : [[turn, from], [turn, to]])];
      if (beside.has(item)) {
        const box = netmapPlaceBranch(out, { key, of: pill.id, on, band, x, y: Math.max(y, level - NETMAP_BRANCH.title / 2) }, data, size);
        const wire = box.y + NETMAP_BRANCH.title / 2;
        box.line = on ? null : [...down(wire), [x, wire]];
        y = box.y + box.height;
        edge = Math.max(edge, x + box.width);
        opened.push(...netmapChipOpeners(out, box, size)); // Fork feature (#258): none where they are chips
      } else if (!on) {
        y = Math.max(y, level);
        passing.push({ ...item, line: down(y), level: y });
      }
      bottom = Math.max(bottom, y);
      y += NETMAP_STACK;
    });
    open = [...passing, ...netmapOpenBranches(out, opened, data)].sort((a, b) => a.level - b.level);
  }
}

// The open ones of these pills or far nodes, each with the start of its line, from the highest down; those of repeaters'
// own links last, with `on` the repeater.
function netmapOpenBranches(out, spots, data) {
  const found = spots.filter(([, pill]) => data.branches.has(pill.id)).map(([key, pill], index, open) => {
    const box = out.boxes.get(pill.box);
    const line = netmapBranchExit(pill, spots, open);
    return { key, pill, box, line, level: line.at(-1)[1], on: box?.kind === "own" ? box.owner : "" };
  });
  netmapCrowdBranches(found); // js/netmap-crowd.js
  return found.sort((a, b) => Boolean(a.on) - Boolean(b.on) || a.level - b.level);
}

// The lines of more than a few open branches, where the outermost would be too near the map's edge: move them in, with as
// much between them as there is room for. Beside boxes that leave too little, those give up some of their right padding, so
// what is in them stays where it is. `least`: the nearest a line may be to the boxes it passes.
function netmapBranchesSpread(lines, limit, boxes) {
  const { clear, lane, edge, close, spare } = NETMAP_BRANCH;
  const end = limit + NETMAP_PAD - edge;
  const lanes = [...new Set(lines.map(({ down }) => down))].sort((a, b) => b - a); // the outermost first
  if (!lanes.length || lanes[0] <= end) return;
  // The most there can be between two lanes with every line at its least place, or up to `more` past it.
  const step = (more) => Math.min(lane, ...lines.filter(({ down }) => down < lanes[0]).map(({ least, down }) => (end - least + more) / lanes.indexOf(down)));
  const apart = step(0) >= close ? step(0) : Math.min(close, step(spare));
  for (const item of lines) {
    item.down = Math.min(item.down, end - apart * lanes.indexOf(item.down));
    const [from, most] = [item.line.at(-1)[1], item.down - clear];
    for (const box of boxes) {
      const right = box.x + box.width;
      if (right <= most || box.y >= item.box.y || box.y + box.height <= from) continue;
      box.width = most - box.x;
      // One whose pill is scrolled out of sight starts at that edge.
      for (const { source, line } of lines) if (source === box && line[0][0] === right) line[0] = [most, line[0][1]];
    }
  }
}

// The lines to the rows below: each has come out of its box and goes `down` to its branch. Past `limit` there is only the
// map's padding, for all of them.
function netmapBranchesDown(lines, limit) {
  const { clear, title } = NETMAP_BRANCH;
  const past = Math.max(0, ...lines.map(({ down }) => down - limit));
  const squeeze = Math.min(1, (NETMAP_PAD - 3) / past);
  for (const { box, line, down } of lines) {
    const x = down > limit ? limit + (down - limit) * squeeze : down;
    const right = box.x + box.width;
    // Straight into its top where the box reaches that far, and else back to its right edge, level with its name.
    const end = x <= right - clear ? [[x, box.y]] : [[x, box.y + title / 2], [right, box.y + title / 2]];
    box.line = [...line, [x, line.at(-1)[1]], ...end];
  }
}

// Where a branch's line leaves its pill, in either place: straight out of the last one in a row; from under the "+N" of
// any other, into the space between two rows, so it runs past its neighbors and not through them. With several `open` in
// a row, the further left the lower, so they don't meet there. The rest of the line follows from its last point.
function netmapBranchExit(pill, pills, open) {
  const right = pill.x + pill.width;
  const row = pills.filter(([, other]) => other.box === pill.box && other.y === pill.y).map(([, other]) => other.x);
  const last = Math.max(...row);
  const words = netmapChipRow(pill); // Fork feature (#258): its words' row, above a far talker's line
  if (pill.x === last) return [[right, pill.y + words / 2]];
  // Fork feature (traffic lines, #288): under a lined row are its neighbors' stubs (js/netmap-lines.js).
  if (pill.lined) return netmapLinedBranch(pill, pills, open);
  const sharing = open.filter(([, other]) => other.box === pill.box && other.y === pill.y && other.x < last);
  const place = sharing.filter(([, other]) => other.x >= pill.x).length;
  const more = netmapMoreSpot(pill); // Fork feature (map while talking, #255): from under it, wherever it is
  const x = pill.x + more.x + more.width / 2;
  const bottom = pill.y + pill.height;
  const start = netmapMoreApart(pill) ? pill.y + words - NETMAP_MORE.inset : bottom; // from the chip's foot
  return [[x, start], [x, bottom + (NETMAP_PILL.gap * place) / (sharing.length + 1)]];
}

// How a branch lays its nodes out in at most `room`: the `list` of them, in `columns` as wide as a `cell`, and the
// `width` of its box. In the phone's form (js/netmap-phone.js) it fills the room; elsewhere it takes what it needs.
function netmapBranchShape({ of, on }, data, size, room = Infinity, phone = false) {
  const { max, rows, columns: [fewest, most] } = NETMAP_FAR_NODE;
  const { gap } = phone ? NETMAP_PHONE.far : NETMAP_FAR_NODE;
  const inner = room - 2 * NETMAP_BRANCH.pad;
  const list = [...data.branches.get(of)].sort(netmapPillOrder);
  const widest = Math.min(Math.ceil(Math.max(...list.map(({ node, link }) => size.far(node, link)))), max, inner);
  if (phone) {
    const { count, width } = netmapPhoneColumns(widest, gap, inner);
    return { list, columns: count, cell: width, width: room };
  }
  const wanted = Math.min(Math.max(Math.ceil(list.length / rows), fewest), most, list.length);
  const columns = Math.max(1, Math.min(wanted, Math.floor((inner + gap) / (widest + gap))));
  const title = Math.ceil(size.branch(data.known.get(of), netmapBranchOn(on, data), list.length)) + netmapChipTitleKeyed(size); // #258
  const lists = netmapChipDepth(of, data, size); // Fork feature (#258): room for the lists opened in it
  return { list, columns, cell: widest, width: Math.min(Math.max(columns * (widest + gap) - gap + lists, title), inner) + 2 * NETMAP_BRANCH.pad };
}

// `on` is the repeater whose own link the branch hangs from, else "". What the branch's name calls it is the box's `on`.
function netmapBranchOn(on, data) {
  return on && data.known.get(on).name;
}

// `room` is the width it may take, all of which it fills in the phone's form.
function netmapPlaceBranch(out, { key, of, on, band, x, y, room }, data, size) {
  const { pad, title } = NETMAP_BRANCH;
  const { height, gap } = out.phone ? NETMAP_PHONE.far : NETMAP_FAR_NODE;
  const { list, columns, cell, width } = netmapBranchShape({ of, on }, data, size, room, out.phone);
  if (size.cards) { // #258: js/netmap-chips.js
    const { nodes, lists, count, keyed: flags, height: tall } = netmapChipRows(out, { key, of, x, y, width, list, columns, cell }, data, size, out.phone);
    const pill = out.pills.get(key); // beyond the node a hub dialed out to, the count its chip and "via" line have
    const keyed = netmapChipCounted(pill, data) ? pill.link.far_talker?.count || 0 : flags;
    const box = { x, y, band, of: data.known.get(of), on: netmapBranchOn(on, data), nodes, lists, count, keyed, line: null, width, height: tall };
    out.branches.set(key, box);
    return box;
  }
  const nodes = list.map(({ node, link }, index) => {
    const name = `${key}|${node.id}`;
    out.far.set(name, {
      id: node.id, node, link, via: of, box: key, width: cell, height,
      x: x + pad + (index % columns) * (cell + gap), y: y + title + Math.floor(index / columns) * (height + gap),
    });
    return name;
  });
  const box = {
    x, y, band, of: data.known.get(of), on: netmapBranchOn(on, data), nodes, line: null, width,
    height: title + Math.ceil(list.length / columns) * (height + gap) - gap + pad,
  };
  out.branches.set(key, box);
  return box;
}

// ---- Drawing ----

// What follows a pill or far node: its "+N".
function netmapAddMore(add, band, key, at, node, data, phone) {
  const open = data.branches.has(node.id);
  if (!open && !node.more) return;
  const { x, width } = netmapMoreSpot(at); // Fork feature (map while talking, #255)
  // Fork feature (map while talking, #258): beside a pill, a chip as tall as its words (js/netmap-chips.js).
  const apart = netmapMoreApart(at);
  const spot = { x: at.x + x, y: at.y + NETMAP_MORE.inset, width, height: netmapChipRow(at) - 2 * NETMAP_MORE.inset, phone, apart };
  if (!apart) {
    add(band, `more ${key}`, spot, (element) => netmapDrawMore(element, node, spot, open, data.capped));
    return;
  }
  const total = (open ? data.branches.get(node.id).length : 0) + (node.more || 0);
  add(band, `more ${key}`, spot, (element) => netmapDrawChip(element, node, spot, open, data.capped, netmapChipKeyed(node, at, data), total));
}

// The open branches of these pills or far nodes, each followed by the ones opened inside it.
// On a phone the last one's is the nearest.
function netmapAddBranches(map, add, layout, keys, data) {
  for (const key of layout.phone ? [...keys].reverse() : keys) {
    const at = layout.branches.get(key);
    if (!at) continue;
    add(at.band, `branch ${key}`, at, (element) => netmapDrawBranch(element, at));
    for (const name of at.nodes) {
      const spot = layout.far.get(name);
      add(at.band, `far ${name}`, spot, (element) => netmapDrawFar(map, element, spot));
      netmapAddMore(add, at.band, name, spot, spot.node, data, layout.phone);
    }
    netmapAddBranches(map, add, layout, at.nodes, data);
  }
}

// The elements of a "+N" ("more 1993|1981"), a branch ("branch 1993|1981") and a far node ("far 1993|1981|1801"), by
// the pill they hang from; null for any other kind (netmap.js's netmapItem).
function netmapFarItem(map, kind, key) {
  const element = netmapSvg("g");
  const id = key.slice(key.lastIndexOf("|") + 1);
  if (kind === "branch") {
    const wire = netmapSvg("g", { class: "wire" });
    wire.append(netmapSvg("path", { class: "link" }));
    element.setAttribute("class", "netmap-branch");
    element.dataset.of = id;
    element.append(wire, netmapSvg("rect", { class: "plate", rx: 8 }), netmapSvg("g", { class: "body" }));
    return element;
  }
  if (kind !== "more" && kind !== "far") return null;
  element.setAttribute("tabindex", "0");
  element.setAttribute("role", "button");
  if (kind === "more") {
    element.setAttribute("class", "netmap-more");
    element.dataset.of = id;
    element.append(netmapSvg("rect", { class: "hit" }), netmapSvg("rect", { class: "plate" }), netmapSvg("g", { class: "body" }), netmapSvg("title"));
  } else {
    element.dataset.id = id;
    element.append(netmapSvg("rect", { class: "ring" }), netmapSvg("rect", { class: "plate" }), netmapSvg("g", { class: "body" }));
  }
  netmapPress(element, kind === "more" ? () => netmapMore(map, id, key) : () => netmapDetailsKeep(map, element));
  return element;
}

function netmapDrawMore(element, node, at, open, capped) {
  const { width } = at;
  netmapAttrs(element.querySelector(".plate"), { x: 0, y: 0, width, height: at.height, rx: at.height / 2 });
  const { tap } = NETMAP_PHONE;
  const inset = at.apart ? 0 : NETMAP_MORE.inset; // Fork feature (map while talking, #255): to the pill's end
  netmapAttrs(element.querySelector(".hit"), at.phone ? { x: at.apart ? (width - tap) / 2 : width + inset + 3 - tap, y: (at.height - tap) / 2, width: tap, height: tap }
    : { x: -2, y: -5, width: width + inset + 4, height: at.height + 10 });
  const text = open ? "−" : `+${Math.min(node.more, 999)}`;
  netmapBody(element, text, () => [netmapText("far-number", text, width / 2, at.height / 2 + 4)]);
  element.classList.toggle("open", open);
  element.setAttribute("aria-expanded", String(open));
  netmapSay(element, open ? `Close the branch beyond ${node.id}`
    : `${netmapMoreLinks(node.more)} beyond ${node.id}: ${capped ? "the map is full" : "open the branch"}`);
}

function netmapMoreLinks(count) {
  return `${count} more ${count === 1 ? "link" : "links"}`;
}

function netmapBranchTitle(node, on) {
  return ["Beyond", node.id, node.call, on && `on ${on}`].filter(Boolean).join(" ");
}

// How many nodes a branch holds; on a full map also how many there are.
function netmapBranchCount(node, count) {
  return node.more ? `${count} of ${count + node.more}` : String(count);
}

function netmapDrawBranch(element, at) {
  // Fork feature (#258): its own nodes, not its lists', and how many of them are keyed, which a chip may have no room for.
  const count = netmapBranchCount(at.of, at.count ?? at.nodes.length) + netmapChipBranchKeyed(at);
  const title = netmapFit("far-title", netmapBranchTitle(at.of, at.on), Math.ceil(at.width - 2 * NETMAP_BRANCH.pad - NETMAP_FACE.part - netmapWidth("far-number", count)));
  netmapAttrs(element.querySelector(":scope > .plate"), { x: 0, y: 0, width: at.width, height: at.height });
  // Fork feature (map while talking, #258): with the lists of the branches opened in it.
  const lists = netmapChipListParts(at);
  netmapBody(element, JSON.stringify([title, count, lists]), () => [
    netmapText("far-title", title, NETMAP_BRANCH.pad, 16),
    netmapText("far-number", count, NETMAP_BRANCH.pad + netmapWidth("far-title", title) + NETMAP_FACE.part, 16),
    ...netmapChipLists(lists),
  ]);
  element.querySelector(".wire").classList.toggle("none", !at.line);
  if (at.line) element.querySelector(".link").setAttribute("d", `M${at.line.map(([x, y]) => `${x - at.x} ${y - at.y}`).join("L")}`);
}

// A far node's parts, as a pill's (netmapPillParts), in the far rings' own smaller fonts.
function netmapFarParts(node, link) {
  const parts = [["far-number", node.id]];
  if (node.call) parts.push(["far-call", node.call]);
  if (link.mode === "monitor" && link.listener) parts.push(["listens", link.listener === node.id ? "to" : "away"]);
  return parts;
}

function netmapFarWidth(node, link, size) {
  return netmapFarParts(node, link).reduce((sum, part) => sum + netmapPartWidth(part, size) + NETMAP_FACE.part, NETMAP_FACE.pill + NETMAP_MORE.width + NETMAP_MORE.inset);
}

function netmapDrawFar(map, element, at) {
  const { node, link } = at;
  netmapPlate(element, at, 5);
  netmapBody(element, JSON.stringify([netmapFarParts(node, link), at.width]), () => {
    const over = Math.max(0, netmapFarWidth(node, link, map.size) - at.width);
    let x = NETMAP_FACE.pill;
    return netmapFarParts(node, link).map(([role, text]) => {
      const shown = role === "far-call" && over ? netmapFit(role, text, netmapWidth(role, text) - over) : text;
      const from = x;
      x += netmapPartWidth([role, shown], map.size) + NETMAP_FACE.part;
      return role === "listens" ? netmapListens(from, at.height / 2, text === "away", map.cards) : netmapText(role, shown, from, at.height / 2 + 4);
    });
  });
  const named = map.cards && netmapFarTalkers().has(node.id); // #258: the one a "via" line names
  element.setAttribute("class", [
    "netmap-node netmap-far", link.mode === "connecting" && "connecting", node.keyed && "delayed-keyed",
    node.id === map.selected && "selected", named && "far-talker",
  ].filter(Boolean).join(" "));
  netmapSay(element, [
    node.id, node.call, netmapRole(node), `linked to ${at.via}`, netmapMode(link, node.id),
    node.keyed ? `keyed as of ${whenLabel(node.asof)}` : "", named ? "named on the link it is beyond" : "",
  ].filter(Boolean).join(", "));
}

// ---- Opening and closing ----

// A click on a "+N", `key` its pill: ask the server to open or close the branch. On a full map there is nothing to
// open: the node's details open instead, with a link to AllStarLink's chart.
function netmapMore(map, id, key = "") {
  const data = netmapState.data;
  const open = !data.nodes.some((node) => node.via === id);
  if (!open || !data.capped) {
    const now = Date.now();
    netmapState.clicked = Math.max(now, netmapState.clicked + NETMAP_CLICKS); // a quick second click waits its turn
    map.opening = open ? { id, key, until: netmapState.clicked + NETMAP_OPENING } : null;
    setTimeout(() => {
      // Says which it wants, so two pages that click at once don't undo each other.
      if (state.socket?.readyState === WebSocket.OPEN) state.socket.send(JSON.stringify({ action: "netmap-more", node: id, open }));
    }, netmapState.clicked - now);
    return;
  }
  const element = map.items.get(`pill ${key}`) || map.items.get(`far ${key}`);
  if (element) netmapDetailsKeep(map, element);
}

// Once the branch just opened on this map is drawn, bring it into view.
function netmapFollowBranch(map, layout) {
  const { opening } = map;
  if (!opening) return;
  const key = layout.branches.has(opening.key) ? opening.key : [...layout.branches.keys()].find((name) => layout.branches.get(name).of.id === opening.id);
  // Fork feature (map while talking, #258): one opened in a branch is a list in its box, kept in view by
  // its last node.
  const listed = key ? "" : [...layout.far].findLast(([, spot]) => spot.via === opening.id)?.[0];
  if (!key && !listed && Date.now() < opening.until) return;
  map.opening = null;
  if ((!key && !listed) || Date.now() >= opening.until) return;
  if (listed) netmapKeepInView(map, listed, () => map.items.get(`far ${listed}`));
  else netmapKeepInView(map, key);
}

// Bring the branch just opened on this map into view: it can be a long way under its pill in a busy box. A smooth scroll
// goes to where the branch was when it set off, and what is above it can change on the way or just after (someone leaves a
// box, a hub card loses a row). So whenever the page is at rest it goes the rest of the way, until the time is up or the
// visitor does something themselves.
function netmapKeepInView(map, key, find = () => map.items.get(`branch ${key}`)?.querySelector(":scope > .plate")) {
  const until = Date.now() + NETMAP_FOLLOWING;
  const done = new AbortController();
  let was = scrollY;
  const show = () => {
    // Its box alone: the line to it can start far above.
    const branch = find(); // Fork feature (#258): or a list's last node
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

// ---- Around the map ----

// Above the map (under a hub card's), while it draws anything the stats say: how old they are (the oldest of the answers it draws from),
// and on a full map a way to the rest.
function netmapFarLine({ panel, hub, root, cards }, data, layout) {
  const drawn = [...layout.pills.values(), ...layout.far.values()].map(({ id }) => data.known.get(id));
  const from = drawn.filter((node) => node.far || node.more || data.branches.has(node.id));
  const read = from.filter((node) => node.asof).map((node) => node.asof);
  const parts = read.length ? [`Beyond our links: AllStarLink stats as of ${whenLabel(Math.min(...read))}`] : [];
  if (read.length && data.capped) {
    const chart = hub || (/^\d+$/.test(root) ? root : netmapBusiest(data, layout));
    parts.push(` · Map full at ${data.known.size} nodes: `, netmapChartLink(chart, "AllStarLink's chart"));
  }
  panel.querySelector(".netmap-asof").replaceChildren(...parts);
  // Fork feature (map while talking, #261): a map with cards has its key's entries from js/netmap-key.js.
  if (!cards) for (const item of panel.querySelectorAll(".netmap-key-far")) item.hidden = !layout.far.size;
}

// The key's entries for what is in a branch, hidden while none is drawn.
function netmapFarKey(item) {
  const entries = [
    item("Beyond our links (AllStarLink, delayed)", "far", netmapSvg("rect", { x: 3, y: 1, width: 22, height: 12, rx: 3, class: "key-far" })),
    item("Keyed, delayed", "far-keyed", netmapSvg("rect", { x: 3, y: 1, width: 22, height: 12, rx: 3, class: "key-far-keyed" })),
  ];
  for (const entry of entries) {
    entry.classList.add("netmap-key-far");
    entry.hidden = true;
  }
}

// The details of what the stats say about a node, and when: never live.
function netmapFarFacts(node) {
  if (!node.asof) return node.far ? ["Waiting for AllStarLink stats"] : [];
  const when = whenLabel(node.asof);
  // A station linked to us is heard live, so an old flag would only contradict that.
  return [node.far && node.keyed ? `Keyed as of ${when} (AllStarLink, delayed)` : `AllStarLink stats as of ${when}`];
}

// The details' way to open or close a node's branch, or past a full map.
function netmapFarActions(map, node, data) {
  const button = (text) => {
    const element = netmapEl("button", "ghost tiny", text);
    element.type = "button";
    element.addEventListener("click", () => netmapMore(map, node.id));
    return element;
  };
  const actions = [];
  if (data.branches.has(node.id)) actions.push(button("Close its branch"));
  if (node.more && data.capped) {
    actions.push(netmapEl("span", "muted", `${netmapMoreLinks(node.more)}; the map is full:`), netmapChartLink(node.id, "AllStarLink's chart"));
  } else if (node.more && !actions.length) actions.push(button(`Show ${netmapMoreLinks(node.more)}`));
  return actions;
}

// AllStarLink's own bubble chart of a node's whole tree.
function netmapChartLink(id, text) {
  const link = netmapEl("a", "stats-link", text);
  link.href = `${STATS_BASE}${id}/networkMap`;
  link.target = "_blank";
  link.rel = "noopener";
  return link;
}
