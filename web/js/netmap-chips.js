// Fork feature (map while talking, arakasi1/sm-elite#258): on a map with cards (the maps of js/netmap-dialed.js) a
// branch is a chip, "+22 · 1 keyed", where the "+N" was: beside its pill, as tall as the pill's words, its line leaving
// from it, with an arrow that turns down while it is open. Branches start closed. A chip opens and closes its branch
// through the server's `expand`, as the "+N" did.
//
// The keyed count is only ever from stats the crawl fetched, and shows only where it is above 0: on a hub's Linked link
// the server's `far_talker` count (#254), open or closed, so the chip, its open branch's name and the "via" line always
// agree; on any other, the far nodes' flags while its branch is open, and none while it is closed. A chip in a box has
// room for "+99" only: there the open branch's name has the count ("Beyond 1985 N0VLT 2 · 1 keyed"). The far node the
// "via" line names has a solid edge.
//
// A far node in an open branch keeps its "+N" inside its end (words there would halve the columns a big branch gets).
// The branch it opens is an indented list in the same box, under the row of its node, with its name and a rule down from
// the node; one opened in that list is indented again. It never gets a box and a line of its own, so the map only grows
// where a list opens. The section map (no cards) keeps the "+N" and its nested boxes.
//
// Loaded after netmap-far.js, whose functions it uses and which calls in here only when called.

// pad: inside the chip, left and right of its words; arrow: the room its arrow takes; gap: from its pill. indent: a list
// in a list; title: a list's name.
const NETMAP_CHIP = { pad: 7, arrow: 13, gap: 4, indent: 14, title: 20 };

// ---- Layout ----

// Whether a layout's branches are chips: on a map with cards (its size has the hub box's bounds, js/netmap-cards.js).
function netmapChipsLaid(size) {
  return Boolean(size?.railBounds);
}

// The far nodes of a branch box whose own branches get places of their own: none where they are chips, whose branches
// are lists in the box.
function netmapChipOpeners(out, box, size) {
  return netmapChipsLaid(size) ? [] : box.nodes.map((node) => [node, out.far.get(node)]);
}

// The room a chip takes: `narrow` beside a pill in a box, which holds "+99"; `wide` beside the node a hub dialed out to
// alone, which also holds "· 9 keyed"; `keyed` is " · 9 keyed" in a branch box's name. Measured in their fonts once
// those are known.
function netmapChipRooms() {
  const font = netmapState.measure?.fonts["far-title"] || "";
  const cache = netmapChipRooms.cache;
  if (cache?.font === font) return cache;
  const { pad, arrow, gap } = NETMAP_CHIP;
  const room = (text) => Math.ceil(netmapWidth("far-title", text)) + 2 * pad + arrow + gap;
  netmapChipRooms.cache = font
    ? { font, narrow: room("+99"), wide: room("+99 · 9 keyed"), keyed: Math.ceil(netmapWidth("far-number", " · 9 keyed")) }
    : { font, narrow: 50, wide: 100, keyed: 70 };
  return netmapChipRooms.cache;
}

// How much more a pill alone takes for its wide chip (js/netmap-dialed.js's netmapPlaceDialed).
function netmapChipWider(node) {
  if (!netmapCardsPage() || !netmapMoreRoom(node)) return 0;
  const { narrow, wide } = netmapChipRooms();
  return wide - narrow;
}

// How far in the deepest list of a branch box is: the box is that much wider, so its lists' nodes are as wide as its own.
function netmapChipDepth(of, data, size) {
  if (!netmapChipsLaid(size)) return 0;
  const deepest = (id, seen) => Math.max(0, ...data.branches.get(id).filter(({ node }) => data.branches.has(node.id) && !seen.has(node.id))
    .map(({ node }) => 1 + deepest(node.id, new Set([...seen, node.id]))));
  return deepest(of, new Set([of])) * NETMAP_CHIP.indent;
}

// The room a branch box's name keeps for " · 9 keyed" (netmapChipBranchKeyed), whether it shows or not, so the box
// doesn't change its width as the stats come and go.
function netmapChipTitleKeyed(size) {
  return netmapChipsLaid(size) ? netmapChipRooms().keyed : 0;
}

// The widest a pill may be: a chip's room beside it is on top of what its words may take.
function netmapChipMax(node) {
  return NETMAP_PILL.max + Math.max(0, netmapMoreRoom(node) - NETMAP_MORE.room);
}

// A spot's words' row: the pill short of a far talker's line under it (js/netmap-via.js). A far node's `via` is
// something else: the node whose branch it is in.
function netmapChipRow(at) {
  return at.height - (at.via === true ? NETMAP_VIA.height : 0);
}

// Whether the server counts who is keyed beyond the pill `at` (`far_talker`, #254): the node a hub dialed out to, which
// is in its hub's "dialed" box (js/netmap-dialed.js), as it is in any rail's that isn't a hub's.
function netmapChipCounted(at) {
  return Boolean(at?.box?.endsWith(":dialed")) && networkRole(at.owner) === "hub";
}

// The keyed count a chip shows, from fetched stats only: beyond the node a hub dialed out to the server's count, open or
// closed, as its "via" line has it; else the far nodes' flags in its open branch. 0 where nobody is keyed or nothing is
// known.
function netmapChipKeyed(node, at, data) {
  if (netmapChipCounted(at)) return at.link.far_talker?.count || 0;
  return data.branches.has(node.id) ? data.branches.get(node.id).filter(({ node: far }) => far.keyed).length : 0;
}

// The ids of the far nodes the server names as talkers beyond a Linked link, highlighted where they are drawn.
function netmapFarTalkers() {
  return new Set((netmapState.data?.links || []).map((link) => link.far_talker?.id).filter(Boolean));
}

// A branch box's nodes and the lists of the branches opened inside it: under the row of the node each is opened from, set in by NETMAP_CHIP.indent, with its name and then its nodes in as many columns as fit. Returns the
// box's nodes (each list's after its row's, the reading and Tab order), its lists, how many of its own nodes there are and
// are keyed, and its height.
function netmapChipRows(out, { key, of, x, y, width, list, columns, cell }, data, size, phone) {
  const { pad, title } = NETMAP_BRANCH;
  const { height, gap } = phone ? NETMAP_PHONE.far : NETMAP_FAR_NODE;
  const nodes = [];
  const lists = [];
  const inner = width - 2 * pad;
  const place = (items, from, left, top, count, prefix) => {
    let row = top;
    for (let start = 0; start < items.length; start += count) {
      const here = items.slice(start, start + count);
      const named = here.map(({ node, link }, index) => {
        const name = `${prefix}|${node.id}`;
        out.far.set(name, { id: node.id, node, link, via: from, box: key, width: Math.min(cell, inner - (left - x - pad)), height, x: left + index * (cell + gap), y: row });
        nodes.push(name);
        return [name, node];
      });
      row += height + gap;
      for (const [name, node] of named) {
        if (!data.branches.has(node.id)) continue;
        const inside = [...data.branches.get(node.id)].sort(netmapPillOrder);
        const set = left + NETMAP_CHIP.indent - x;
        const room = inner - (set - pad);
        const fit = Math.max(1, Math.min(columns, Math.floor((room + gap) / (cell + gap))));
        const at = { x: set, y: row - y, of: data.known.get(node.id), count: inside.length, parent: out.far.get(name) };
        lists.push(at);
        row = place(inside, node.id, x + set, row + NETMAP_CHIP.title, fit, name);
        at.height = row - gap - (at.y + y);
      }
    }
    return row;
  };
  const bottom = place(list, of, x + pad, y + title, columns, key);
  return { nodes, lists, count: list.length, keyed: list.filter(({ node }) => node.keyed).length, height: bottom - gap + pad - y };
}

// A branch's line in the phone's spine form (js/netmap-spine.js), from the chip of the pill `at` in `box` to the top of
// the branch under the box: straight down from a pill alone; else out of the chip's end into the box's right padding,
// the `place`th of `count` lanes there, the last one's the outermost, and down that.
function netmapChipPhoneLine(box, at, branch, place, count) {
  const more = netmapMoreSpot(at);
  const middle = at.y + netmapChipRow(at) / 2;
  if (box.alone) {
    const x = at.x + more.x + more.width / 2;
    return [[x, at.y + netmapChipRow(at) - NETMAP_MORE.inset], [x, branch.y]];
  }
  const lane = box.x + box.width - (NETMAP_BOX.pad * (place + 1)) / (count + 1);
  const exit = netmapCrowdPhoneExit(box, [[at.x + more.x + more.width, middle], [lane, middle]], lane);
  return [...exit, [lane, branch.y]];
}

// ---- Drawing ----

// " · 1 keyed" after a branch box's count, on a map with cards, where its stats show any of its own nodes keyed.
function netmapChipBranchKeyed(at) {
  return netmapCardsPage() && at.keyed ? ` · ${at.keyed} keyed` : "";
}

// A chip: "+22 · 1 keyed", or "+22" where that doesn't fit, after an arrow that says open or closed.
// `total`: how many are beyond it, those drawn in its open branch with those left out.
function netmapDrawChip(element, node, at, open, capped, keyed, total) {
  const { width, height } = at;
  const { pad, arrow } = NETMAP_CHIP;
  element.classList.add("chip");
  netmapAttrs(element.querySelector(".plate"), { x: 0, y: 0, width, height, rx: Math.min(height / 2, 9) });
  const { tap } = NETMAP_PHONE;
  netmapAttrs(element.querySelector(".hit"), at.phone ? { x: 0, y: (height - tap) / 2, width, height: tap } : { x: -2, y: -5, width: width + 4, height: height + 10 });
  const count = Math.min(total, 999);
  const room = width - 2 * pad - arrow;
  const full = `+${count} · ${keyed} keyed`;
  const text = keyed && netmapWidth("far-title", full) <= room ? full : `+${count}`;
  const middle = height / 2;
  netmapBody(element, JSON.stringify([text, width, height, open]), () => {
    const [words, rest] = text.split(" · ");
    const from = pad + arrow;
    // A disclosure arrow before the words, as in a tree: right while closed, down while open.
    const d = open ? `M${pad} ${middle - 2}l3.5 3.5l3.5 -3.5` : `M${pad + 2} ${middle - 3.5}l3.5 3.5l-3.5 3.5`;
    const parts = [netmapSvg("path", { class: "chip-arrow", d }), netmapText("far-title", words, from, middle + 4)];
    if (rest) parts.push(netmapText("far-title chip-keyed", `· ${rest}`, from + netmapWidth("far-title", `${words} `), middle + 4));
    return parts;
  });
  element.classList.toggle("open", open);
  element.classList.toggle("keyed", Boolean(keyed));
  element.setAttribute("aria-expanded", String(open));
  const said = `${netmapMoreLinks(count)} beyond ${node.id}${keyed ? `, ${keyed} keyed by AllStarLink's stats` : ""}`;
  netmapSay(element, open ? `${said}: close the branch` : `${said}: ${capped ? "the map is full" : "open the branch"}`);
}

// What a branch box's lists draw, each as [name, count, x, top, bottom, from]: "Beyond 1950 N0NET", cut to fit the box
// beside its count ("3", or "3 of 25" on a full map, as a box's own), and a rule from its node's foot down its left.
// It is also the box's redraw signature for them.
function netmapChipListParts(at) {
  return (at.lists || []).map((list) => {
    const count = netmapBranchCount(list.of, list.count);
    const room = at.width - list.x - NETMAP_BRANCH.pad - NETMAP_FACE.part - netmapWidth("far-number", count);
    const name = netmapFit("far-title", netmapBranchTitle(list.of, ""), Math.ceil(room));
    return [name, count, list.x, list.y, list.y + list.height, list.parent.y - at.y + list.parent.height];
  });
}

// The lists in a branch box: each a name, "Beyond 1950 N0NET 3", and a rule down its left from its node.
function netmapChipLists(parts) {
  return parts.flatMap(([name, count, x, top, bottom, from]) => [
    netmapSvg("path", { class: "chip-rule", d: `M${x - NETMAP_CHIP.indent / 2} ${from}V${bottom}` }),
    netmapText("far-title", name, x, top + 14),
    netmapText("far-number", count, x + netmapWidth("far-title", name) + NETMAP_FACE.part, top + 14),
  ]);
}
