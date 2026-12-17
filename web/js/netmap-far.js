// Fork feature (network map far rings, arakasi1/sm-elite#100): with network_map =
// asl, the network beyond our links, drawn as branches a visitor opens
// (arakasi1/sm-elite#166). The server adds to the map's message what AllStarLink's
// stats say (smelite/netmap_far.py): on a node, how many of its links lead beyond
// the map ("more") and when its stats were read ("asof"); and for each open branch
// its far nodes ("far": true), each with the node it hangs from ("via").
//
// A "+N" at the end of a pill opens that node's branch, for every page that shows
// the map (the server keeps which are open), and a second click closes it. The
// branch is a dimmed box to the right of everything live in its band, named after
// its node and joined to it by a line, and its nodes have a "+N" of their own. The
// rail stands between a repeater's own links and that box: its name says whose link
// it is instead of a line.
// The live part never moves sideways for a branch; a band only gets taller when
// its branches are taller than it. A branch past the stage's edge is scrolled to,
// on the page that opened it. On a phone it goes under the box of its pill instead,
// set in, with a line down to it (js/netmap-phone.js, arakasi1/sm-elite#186).
//
// Far nodes are never live. One whose stats say it is keyed gets a dotted ring: it
// is no talker, has no glow and no audio runs to it.
//
// Loaded after netmap.js, whose functions it uses, and before app.js; netmap.js and
// netmap-layout.js call in here for anything far, only when called.

const NETMAP_FAR_NODE = { height: 22, gap: 5, max: 180, rows: 10, columns: [2, 4] }; // columns: as many as keep to `rows`
const NETMAP_BRANCH = { pad: 8, title: 24, lane: 5 }; // title: as a live box's; lane: between two lines side by side
// The "+N" inside a pill's end, and the room it takes there: kept whether there is one or not, since the stats come in
// one node at a time and each would otherwise widen its pill and wrap the box again.
const NETMAP_MORE = { width: 32, inset: 3, room: 32 };
const NETMAP_OPENING = 5000; // how long a click waits for its branch before it no longer scrolls the map, ms
const NETMAP_CLICKS = 1100; // between two clicks sent: the server drops a second one within a second (its MORE_GAP), ms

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

// The live node a far node's branch goes back to: another far node's branch can be between them.
function netmapFarRoot(data, id) {
  const via = new Map(data.nodes.filter((node) => node.far).map((node) => [node.id, node.via]));
  let root = id;
  for (let left = via.size; left && via.has(root); left -= 1) root = via.get(root);
  return root;
}

function netmapMoreRoom(node) {
  return state.boot?.network_map === "asl" && netmapKind(node) === "outside" ? NETMAP_MORE.room : 0;
}

// That room as far as it is empty: words that would be cut may run into it.
function netmapMoreSpare(node, branches) {
  return node.more || branches.has(node.id) ? 0 : netmapMoreRoom(node);
}

// A pill's parts, and how far they are too wide for it. Where a "+N" would cut the callsign (a repeater's own links
// hang in a narrow box) the number goes instead: it is in the pill's name and the details.
function netmapMoreParts(node, parts, over) {
  const number = parts.find(([role]) => role === "number");
  if (!over || !number || !netmapMoreRoom(node)) return [parts, over];
  return [parts.filter((part) => part !== number), Math.max(0, over - netmapPartWidth(number) - NETMAP_FACE.part)];
}

// ---- Layout ----

// The open branches of a band's pills, in columns right of everything live in it: those of its pills, then those of
// the far nodes in them, and so on. Returns how far below `top` they reach. A pill on two of our hubs has its branch
// beside both, as it has a pill on both.
function netmapPlaceBranches(out, band, top, data, size) {
  const inBand = (at) => at.band === band;
  let from = [...out.pills].filter(([, pill]) => inBand(out.boxes.get(pill.box)));
  let edge = Math.max(...[...out.rails.values(), ...out.boxes.values()].filter(inBand).map((at) => at.x + at.width));
  let reach = 0;
  for (;;) {
    const open = from.filter(([, pill]) => data.branches.has(pill.id)).map(([key, pill]) => {
      const box = out.boxes.get(pill.box);
      return { key, pill, exit: netmapBranchExit(pill, from), on: box?.kind === "own" ? box.owner : "" };
    }).sort((a, b) => Boolean(a.on) - Boolean(b.on) || a.exit.at(-1)[1] - b.exit.at(-1)[1]);
    if (!open.length) return reach;
    const x = edge + NETMAP_WIRE + NETMAP_BRANCH.lane * (open.length - 1);
    let y = top;
    from = [];
    open.forEach(({ key, pill, exit, on }, index) => {
      const level = exit.at(-1)[1];
      const box = netmapPlaceBranch(out, { key, of: pill.id, on, band, x, y: Math.max(y, level - NETMAP_BRANCH.title / 2) }, data, size);
      const wire = box.y + NETMAP_BRANCH.title / 2;
      // The upper a line starts, the further right it turns down: so none crosses another.
      const turn = x - NETMAP_WIRE / 2 - NETMAP_BRANCH.lane * index;
      box.line = on ? null : [...exit, ...(wire === level ? [] : [[turn, level], [turn, wire]]), [x, wire]];
      y = box.y + box.height + NETMAP_STACK;
      edge = Math.max(edge, x + box.width);
      from.push(...box.nodes.map((node) => [node, out.far.get(node)]));
    });
    reach = Math.max(reach, y - NETMAP_STACK - top);
  }
}

// Where a branch's line leaves its pill: straight out of the last one in a row; from under the "+N" of any other, into
// the space between two rows, so it runs past its neighbors and not through them.
function netmapBranchExit(pill, pills) {
  const right = pill.x + pill.width;
  const last = !pills.some(([, other]) => other.box === pill.box && other.y === pill.y && other.x > pill.x);
  if (last) return [[right, pill.y + pill.height / 2]];
  const x = right - NETMAP_MORE.inset - NETMAP_MORE.width / 2;
  return [[x, pill.y + pill.height], [x, pill.y + pill.height + 3]];
}

// `on` is the repeater whose own link the branch hangs from, else "".
// `room` is the width it has and fills in the phone's form (js/netmap-phone.js); beside the live map it takes what it needs.
function netmapPlaceBranch(out, { key, of, on, band, x, y, room = 0 }, data, size) {
  const { pad, title } = NETMAP_BRANCH;
  const { max, rows, columns: [fewest, most] } = NETMAP_FAR_NODE;
  const { height, gap } = room ? NETMAP_PHONE.far : NETMAP_FAR_NODE;
  const list = [...data.branches.get(of)].sort(netmapPillOrder);
  const widest = Math.min(Math.ceil(Math.max(...list.map(({ node, link }) => size.far(node, link)))), max);
  const { count: columns, width } = room ? netmapPhoneColumns(widest, gap, room - 2 * pad)
    : { count: Math.min(Math.max(Math.ceil(list.length / rows), fewest), most, list.length), width: widest };
  const nodes = list.map(({ node, link }, index) => {
    const name = `${key}|${node.id}`;
    out.far.set(name, {
      id: node.id, node, link, via: of, box: key, width, height,
      x: x + pad + (index % columns) * (width + gap), y: y + title + Math.floor(index / columns) * (height + gap),
    });
    return name;
  });
  const opener = data.known.get(of);
  const box = {
    x, y, band, of: opener, on, nodes, line: null,
    width: room || Math.max(columns * (width + gap) - gap, Math.ceil(size.branch(opener, on, list.length))) + 2 * pad,
    height: title + Math.ceil(list.length / columns) * (height + gap) - gap + pad,
  };
  out.branches.set(key, box);
  return box;
}

// ---- Drawing ----

// What follows a pill or far node: its "+N".
function netmapAddMore(map, add, band, key, at, node, data, phone) {
  const open = data.branches.has(node.id);
  if (!open && !node.more) return;
  const spot = { x: at.x + at.width - NETMAP_MORE.width - NETMAP_MORE.inset, y: at.y + NETMAP_MORE.inset, height: at.height - 2 * NETMAP_MORE.inset, phone };
  add(band, `more ${key}`, spot, (element) => netmapDrawMore(element, node, spot, open, data.capped));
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
      netmapAddMore(map, add, at.band, name, spot, spot.node, data, layout.phone);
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
    element.append(netmapSvg("rect", { class: "ring" }), netmapSvg("rect", { class: "plate" }), netmapSvg("g", { class: "body" }), netmapSvg("title"));
  }
  netmapPress(element, kind === "more" ? () => netmapMore(map, id, key) : () => netmapSelect(map, id));
  return element;
}

function netmapDrawMore(element, node, at, open, capped) {
  const { width } = NETMAP_MORE;
  netmapAttrs(element.querySelector(".plate"), { x: 0, y: 0, width, height: at.height, rx: at.height / 2 });
  const { tap } = NETMAP_PHONE;
  netmapAttrs(element.querySelector(".hit"), at.phone ? { x: width + NETMAP_MORE.inset + 3 - tap, y: (at.height - tap) / 2, width: tap, height: tap }
    : { x: -2, y: -5, width: width + NETMAP_MORE.inset + 4, height: at.height + 10 });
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
  return ["Beyond", node.id, netmapCall(node), on && `on ${nodeLabel(on) || on}`].filter(Boolean).join(" ");
}

// How many nodes a branch holds; on a full map also how many there are.
function netmapBranchCount(node, count) {
  return node.more ? `${count} of ${count + node.more}` : String(count);
}

function netmapDrawBranch(element, at) {
  const count = netmapBranchCount(at.of, at.nodes.length);
  // Only the phone's form is ever too narrow for it.
  const title = netmapFit("far-title", netmapBranchTitle(at.of, at.on), Math.ceil(at.width - 2 * NETMAP_BRANCH.pad - NETMAP_FACE.part - netmapWidth("far-number", count)));
  netmapAttrs(element.querySelector(":scope > .plate"), { x: 0, y: 0, width: at.width, height: at.height });
  netmapBody(element, `${title} ${count}`, () => [
    netmapText("far-title", title, NETMAP_BRANCH.pad, 16),
    netmapText("far-number", count, NETMAP_BRANCH.pad + netmapWidth("far-title", title) + NETMAP_FACE.part, 16),
  ]);
  element.querySelector(".wire").classList.toggle("none", !at.line);
  if (at.line) element.querySelector(".link").setAttribute("d", `M${at.line.map(([x, y]) => `${x - at.x} ${y - at.y}`).join("L")}`);
}

// A far node's parts, as a pill's (netmapPillParts), in the far rings' own smaller fonts.
function netmapFarParts(node, link) {
  const call = netmapCall(node);
  const parts = [["far-number", node.id]];
  if (call) parts.push(["far-call", call]);
  if (link.mode === "monitor" && link.listener) parts.push(["listens", link.listener === node.id ? "to" : "away"]);
  return parts;
}

function netmapFarWidth(node, link) {
  return netmapFarParts(node, link).reduce((sum, part) => sum + netmapPartWidth(part) + NETMAP_FACE.part, NETMAP_FACE.pill + NETMAP_MORE.width + NETMAP_MORE.inset);
}

function netmapDrawFar(map, element, at) {
  const { node, link } = at;
  netmapPlate(element, at, 5);
  netmapBody(element, JSON.stringify([netmapFarParts(node, link), at.width]), () => {
    const over = Math.max(0, netmapFarWidth(node, link) - at.width);
    let x = NETMAP_FACE.pill;
    return netmapFarParts(node, link).map(([role, text]) => {
      const shown = role === "far-call" && over ? netmapFit(role, text, netmapWidth(role, text) - over) : text;
      const from = x;
      x += netmapPartWidth([role, shown]) + NETMAP_FACE.part;
      return role === "listens" ? netmapListens(from, at.height / 2, text === "away") : netmapText(role, shown, from, at.height / 2 + 4);
    });
  });
  element.setAttribute("class", [
    "netmap-node netmap-far", link.mode === "connecting" && "connecting", node.keyed && "delayed-keyed",
    node.id === map.selected && "selected",
  ].filter(Boolean).join(" "));
  netmapSay(element, [
    node.id, netmapCall(node), netmapRole(node), `linked to ${at.via}`, netmapMode(link, node.id),
    node.keyed ? `keyed as of ${whenLabel(node.asof)}` : "",
  ].filter(Boolean).join(", "));
}

// ---- Opening and closing ----

// A click on a "+N", `key` its pill: ask the server to open or close the branch, and show the node. On a full map
// there is nothing to open, and the details link to AllStarLink's chart instead.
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
  }
  netmapSelect(map, id);
}

// Scroll the stage sideways to the branch just opened on this map, as little as it takes and, where both fit, keeping
// its pill in view.
function netmapFollowBranch(map, layout) {
  const { stage, opening } = map;
  if (!opening) return;
  const key = layout.branches.has(opening.key) ? opening.key : [...layout.branches.keys()].find((name) => layout.branches.get(name).of.id === opening.id);
  if (!key && Date.now() < opening.until) return;
  map.opening = null;
  if (!key || Date.now() >= opening.until) return;
  if (layout.phone) {
    netmapFollowPhoneBranch(map, key);
    return;
  }
  const box = layout.branches.get(key);
  const left = Math.min(box.x + box.width + NETMAP_PAD - stage.clientWidth, box.x - NETMAP_PAD);
  if (left > stage.scrollLeft) stage.scrollTo({ left, behavior: netmapStill() ? "auto" : "smooth" });
  else if (box.x - NETMAP_PAD < stage.scrollLeft) stage.scrollTo({ left: box.x - NETMAP_PAD, behavior: netmapStill() ? "auto" : "smooth" });
}

// ---- Around the map ----

// Above the map (under a hub card's), while it draws anything the stats say: how old they are (the oldest of the answers it draws from),
// and on a full map a way to the rest.
function netmapFarLine({ panel, hub, root }, data, layout) {
  const drawn = [...layout.pills.values(), ...layout.far.values()].map(({ id }) => data.known.get(id));
  const from = drawn.filter((node) => node.far || node.more || data.branches.has(node.id));
  const read = from.filter((node) => node.asof).map((node) => node.asof);
  const parts = read.length ? [`Beyond our links: AllStarLink stats as of ${whenLabel(Math.min(...read))}`] : [];
  if (read.length && data.capped) {
    const chart = hub || (/^\d+$/.test(root) ? root : netmapBusiest(data, layout));
    parts.push(` · Map full at ${data.known.size} nodes: `, netmapChartLink(chart, "AllStarLink's chart"));
  }
  panel.querySelector(".netmap-asof").replaceChildren(...parts);
  for (const item of panel.querySelectorAll(".netmap-key-far")) item.hidden = !layout.far.size;
}

// The key's entries for what is in a branch, hidden while none is drawn.
function netmapFarKey(item) {
  const entries = [
    item("Beyond our links (AllStarLink, delayed)", netmapSvg("rect", { x: 3, y: 1, width: 22, height: 12, rx: 3, class: "key-far" })),
    item("Keyed, delayed", netmapSvg("rect", { x: 3, y: 1, width: 22, height: 12, rx: 3, class: "key-far-keyed" })),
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

// The details' way to open or close a node's branch, or past a full map. A branch opens for every page, so there is no
// button to open one this page wouldn't draw: that of a node in a box a filter hides, or in a branch from there.
// map.holder has the rail or card that counts it instead.
function netmapFarActions(map, node, data) {
  const button = (text) => {
    const element = netmapEl("button", "ghost netmap-center-btn", text);
    element.type = "button";
    element.addEventListener("click", () => netmapMore(map, node.id));
    return element;
  };
  const actions = [];
  if (data.branches.has(node.id)) actions.push(button("Close its branch"));
  if (node.more && data.capped) {
    actions.push(netmapEl("span", "muted", `${netmapMoreLinks(node.more)}; the map is full:`), netmapChartLink(node.id, "AllStarLink's chart"));
  } else if (node.more && !actions.length && !map.holder.get(node.id)) actions.push(button(`Show ${netmapMoreLinks(node.more)}`));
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
