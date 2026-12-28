// Fork feature (network map, #190): crowded boxes scroll. A Linked nodes or App users box with more than
// NETMAP_CROWD.rows rows of pills stops growing there and scrolls inside itself, so a busy session doesn't push the rest
// of the map off the screen. The row it ends in is cut in half, which shows that there is more. A repeater's own links are
// never cut, and neither is any box on the map-only page: nobody may be there to scroll it.
//
// The browser does the scrolling: the pills of such a box, with their "+N", are in a drawing of their own, in an element
// that scrolls, laid over the box's frame in the map's drawing. So the wheel, a finger, the arrow keys and the Tab key
// work as in any scrolling element, a swipe or wheel past its end moves the page, and it stays where it is when the map
// is drawn again. Only a key-up moves it: back to its top, or as far down as it takes to have the talker in view, since
// the nodes the hub dialed come before the talker.
//
// The lines stay in the map's drawing, as they leave the box: a talker's and an open branch's start at the pill, and with
// that scrolled out of sight at the box's edge. So the layout knows how far each box is scrolled (netmapLayout's
// stage.scrolled), and works the lines out again as it scrolls. Nothing else on the map depends on it: a pill's place in
// the layout is where it is with its box at the top, and a branch is placed by that too.
//
// Loaded after netmap-traffic.js and before netmap.js, whose functions it uses only when called. The layout half touches
// neither the page nor netmapState.

// rows: how many are whole; lead: what shows above the first row, for its ring and glow; bar: more room for the scroll bar
// than the box's padding has; apart: between the lines of two talkers at the box's edge, and so between their joints on the hub.
const NETMAP_CROWD = { rows: 5, lead: 5, bar: 5, apart: 10 };

// ---- Layout ----

// Cut a box that is too tall, and note how far it is scrolled (`by`) and how tall all of it is (`full`).
function netmapCrowd(box, shape, scrolled) {
  const { title } = NETMAP_BOX;
  const height = title + (shape.lead || 0) + NETMAP_CROWD.rows * (shape.height + shape.gap) + shape.height / 2;
  const full = box.height - title + NETMAP_CROWD.lead;
  Object.assign(box, { height, scroll: { by: 0, full } });
  box.scroll.by = netmapCrowdBy(box, scrolled);
}

// How far such a box can be scrolled, up to `scrolled`.
function netmapCrowdBy(box, scrolled) {
  return Math.min(Math.max(scrolled, 0), box.scroll.full - netmapCrowdView(box).height);
}

// Where the scrolling element goes: under the box's name, inside its frame.
function netmapCrowdView({ x, y, width, height }) {
  const top = NETMAP_BOX.title - NETMAP_CROWD.lead;
  return { x: x + 1, y: y + top, width: width - 2, height: height - top - 1 };
}

// A pill's place in it.
function netmapCrowdSpot(box, at) {
  const view = netmapCrowdView(box);
  return { ...at, x: at.x - view.x, y: at.y - view.y };
}

// Between which heights a line can leave such a box level with its pill. The rest of its sides is for the pills out of sight.
function netmapCrowdSight({ y, height }) {
  return { top: y + NETMAP_BOX.title, bottom: y + height - NETMAP_BOX.pad };
}

// The starts of the talkers' lines of a box that scrolls, as it is scrolled, by pill. `exits` has the `side` each leaves by
// and its `exit` there with the box at its top (netmapTalkerExit). With the pill out of sight, or no room left for the line
// beside its row, it is a point on that side of the box, by its name or at its foot: a line held in view would run behind the
// pills of the row. Those on one side keep their order and their distance there.
function netmapCrowdTalkers(box, exits) {
  const { lead, apart } = NETMAP_CROWD;
  const { top, bottom } = netmapCrowdSight(box);
  const { by } = box.scroll;
  const starts = new Map();
  for (const side of ["left", "right"]) {
    const levels = [...exits].filter(([, leaves]) => leaves.side === side)
      .map(([pill, { exit }]) => ({ pill, exit, level: exit.at(-1)[1] - by })).sort((a, b) => a.level - b.level);
    levels.forEach(({ pill, exit, level }, nth) => {
      const highest = top - lead + apart * nth;
      const lowest = bottom + NETMAP_BOX.pad / 2 - apart * (levels.length - 1 - nth);
      const middle = pill.y + pill.height / 2 - by;
      const held = middle < top ? highest : middle > bottom ? lowest : Math.min(Math.max(level, highest), lowest);
      // Straight out of its pill it can leave anywhere down the pill's end; over or under the row only at its own height.
      const reach = exit.length > 1 ? 0 : pill.height / 2 - lead;
      pill.away = middle < top || middle > bottom || Math.abs(held - level) > reach;
      starts.set(pill, pill.away ? [[side === "left" ? box.x : box.x + box.width, held]] : exit.map(([x, y]) => [x, y - by + held - level]));
    });
  }
  return starts;
}

// The same for the `open` branches of the wide form (netmapOpenBranches): those of one box keep their order down its side,
// each with a height of its own, so their lines don't meet. Each `level`, which says where the branch goes, is the one
// with the box at its top: scrolling only ever moves a line's start up from there, and the branch stays where it is.
function netmapCrowdBranches(open) {
  for (const box of new Set(open.map((item) => item.box))) {
    if (!box?.scroll) continue;
    const { by } = box.scroll;
    const items = open.filter((item) => item.box === box).sort((a, b) => a.level - b.level);
    const levels = items.map(({ level }) => level);
    const places = netmapCrowdLevels(box, levels, 0);
    netmapCrowdLevels(box, levels, by).forEach(({ level, away }, index) => {
      const item = items[index];
      item.line = away ? [[box.x + box.width, level]] : item.line.map(([x, y]) => [x, y - by]);
      item.level = places[index].level;
    });
  }
}

// These heights, from the highest down, with the box scrolled `by`. The ones out of sight share the side of the box beside
// its name, or what is below the last one in sight.
function netmapCrowdLevels(box, levels, by) {
  const { top, bottom } = netmapCrowdSight(box);
  const at = levels.map((level) => level - by);
  const above = at.filter((level) => level < top).length;
  const below = at.filter((level) => level > bottom).length;
  return at.map((level, index) => {
    if (level < top) return { away: true, level: box.y + (NETMAP_BOX.title * (index + 1)) / (above + 1) };
    if (level > bottom) return { away: true, level: bottom + (NETMAP_BOX.pad * (index + 1 - at.length + below)) / (below + 1) };
    return { away: false, level };
  });
}

// And on a phone (netmapPhoneExit's `exit`), where the line runs down the box's left padding in its `lane`: a pill out of
// sight has no more of it than what leaves the box's foot.
function netmapCrowdPhoneExit(box, exit, lane) {
  if (!box.scroll) return exit;
  const { top, bottom } = netmapCrowdSight(box);
  const level = exit.at(-1)[1] - box.scroll.by;
  if (level < top || level > bottom) return [[lane, box.y + box.height]];
  return exit.map(([x, y]) => [x, y - box.scroll.by]);
}

// ---- Drawing ----

// How far each of a map's boxes is scrolled now, for the layout; null where none may be.
function netmapScrolled(map) {
  return netmapOnly ? null : new Map([...map.crowds].map(([key, crowd]) => [key, crowd.scrollTop]));
}

// The element of each box that scrolls, in its place and at its size, kept in map.crowds. One whose box no longer scrolls
// goes with netmapPrune, once its pills are elsewhere.
function netmapPlaceCrowds(map, layout) {
  let next = null;
  for (const [key, box] of [...layout.boxes].filter(([, at]) => at.scroll).reverse()) {
    const crowd = map.crowds.get(key) || netmapCrowdElement(map);
    const view = netmapCrowdView(box);
    const svg = crowd.firstChild;
    netmapMove(crowd, view);
    Object.assign(crowd.style, { width: `${view.width}px`, height: `${view.height}px` });
    netmapAttrs(svg, { width: view.width, height: box.scroll.full, "aria-label": `${NETMAP_BOX_NAMES[box.kind]} on ${nodeName(box.owner)}` });
    if (!map.crowds.has(key)) map.stage.insertBefore(crowd, next); // never moved again: that would scroll it to its top
    map.crowds.set(key, crowd);
    next = crowd;
  }
}

function netmapCrowdElement(map) {
  const crowd = netmapEl("div", "netmap-crowd");
  const svg = netmapSvg("svg", { class: "netmap-svg", role: "group" });
  svg.append(netmapSvg("g", { class: "netmap-band" })); // a pill is drawn and slides as in any band
  crowd.append(svg);
  crowd.addEventListener("scroll", () => netmapCrowdScrolled(map), { passive: true });
  return crowd;
}

// After each draw: a box someone has keyed up in since the last one goes to its top, or to the talker if that isn't enough.
// map.talking has the key-ups it has gone to already, so that it can be scrolled away from them.
function netmapCrowdFollow(map, layout, data, still) {
  const since = new Map((data.talkers || []).map((talker) => [talker.node, talker.since]));
  const talking = new Set();
  for (const [key, crowd] of map.crowds) {
    const box = layout.boxes.get(key);
    const fresh = box.pills.filter((pill) => {
      const { id } = layout.pills.get(pill);
      if (!since.has(id)) return false;
      talking.add(`${pill} ${since.get(id)}`);
      return !map.talking.has(`${pill} ${since.get(id)}`);
    }).map((pill) => layout.pills.get(pill));
    if (!fresh.length) continue;
    const lowest = Math.max(...fresh.map((pill) => pill.y + pill.height));
    crowd.scrollTo({ top: Math.max(0, lowest - netmapCrowdSight(box).bottom), behavior: still || netmapStill() ? "auto" : "smooth" });
  }
  map.talking = talking;
}

// A box scrolled, so the lines of the pills in it have moved: the only thing drawn again.
function netmapCrowdScrolled(map) {
  if (!map.drawn || !map.shown()) return;
  const { data, layout: last } = map.drawn;
  if (last.spine) { // Fork feature (traffic lines, #290): js/netmap-spine.js
    netmapSpineScrolled(map);
    return;
  }
  netmapLinedScrolled(map, last); // Fork feature (traffic lines, #288): js/netmap-lines.js
  const lined = (pill) => last.pills.get(pill).line || last.branches.has(pill);
  if (![...last.boxes.values()].some((box) => box.scroll && box.pills.some(lined))) return;
  const layout = netmapPlan(map, data, map.width);
  map.drawn.layout = layout;
  for (const [key, { line }] of layout.pills) {
    const element = line && map.items.get(`line ${key}`);
    if (element) netmapDrawTalkerLine(map, element, key, layout);
  }
  for (const [key, at] of layout.branches) {
    const element = map.items.get(`branch ${key}`);
    if (element) netmapDrawBranch(element, at);
  }
}

// Scroll the box this node is in, if it is in one that scrolls, until it shows.
function netmapCrowdShow(element) {
  const crowd = element.closest(".netmap-crowd");
  if (!crowd) return;
  const [at, view] = [element.querySelector(":scope > .plate"), crowd].map((item) => item.getBoundingClientRect());
  const above = at.top - view.top - NETMAP_CROWD.lead;
  const below = at.bottom - view.bottom + NETMAP_BOX.pad;
  if (above < 0) crowd.scrollTop += above;
  else if (below > 0) crowd.scrollTop += below;
}
