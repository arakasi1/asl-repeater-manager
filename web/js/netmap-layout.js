// Fork feature (network map, arakasi1/sm-elite#99): where everything on the
// network map goes. js/netmap.js keeps the map's data, selection and details
// and draws what netmapLayout returns, without knowing how it was worked out;
// every other function here is the layout's own (arakasi1/sm-elite#169).
//
// The layout spreads out from one node: at first the hub with the most links;
// a tile's or hub card's "Network map" item centres that node. The
// centre's links go all the way round it; every other node's fan out beyond
// it, away from the node before, each branch's slice as wide as the nodes
// below it need, so a branch stays together. Groups the centre doesn't reach
// sit beside its own, below it on a phone.
//
// Loaded before netmap.js; uses its netmapKind, NETMAP_HALO and NETMAP_GLOW,
// only when called. It touches neither the page nor netmapState, so the same
// arguments always give the same layout.

// Bubble radii in CSS pixels: the drawing is laid out at the stage's own size, so text never scales down.
const NETMAP_RADIUS = { hub: 20, ours: 15, outside: 9, far: 7, app: 5 };
// A label keeps this many pixels past its own node's glow and from other labels and bubbles, more than its halo (the
// stage-coloured stroke round its letters) reaches (#119).
const NETMAP_CLEAR = 3;
// How far out past the near ring a label may go, in rings (pixels), when nearer spots are taken; and how far past it
// a label gets a leader line to its bubble, so it can't be read as a neighbour's.
const NETMAP_RINGS = [0, 8, 18, 30, 44, 60, 78];
const NETMAP_LEADER = 6;
// A leader line crossing a label or a link line (or coming within NETMAP_CLEAR of a link) counts as much as this much
// overlap (square pixels) when a label's spot is scored, about a small corner of a label; one through another bubble
// counts twice that.
const NETMAP_CROSSING = 40;
const NETMAP_MARGIN = { x: 64, y: 46 };
const NETMAP_MAX_SCALE = 170; // pixels per link at the most, so a small network doesn't sprawl

// Lays the map out. Takes the netmap message (data), the stage's size in pixels ({ width, height }), the node to
// centre on ("" for the layout's own choice) and ink(node), which measures a node's label: how many lines it has, and
// the box its ink takes, [x1, y1, x2, y2] from the first line's baseline, for each text-anchor (start, middle, end).
//
// Returns, in stage pixels, a line being [x1, y1, x2, y2]:
//   root   the node it is centred on: the one asked for, or the layout's own choice when that isn't on the map
//   nodes  by id: { x, y, radius, label: { x, y, anchor }, leader }; the label's spot is its first line's baseline,
//          from the node's centre, and leader is a line from the node to a label further off, or null
//   links  { link, line } for each of data.links to draw; a listen-only link's line ends at the listener
//   audio  { from, to, line } for each hop of data.audio to draw, the way the audio goes
//   more   by id: { x, y, width, height }, the centre and size of each "+N" pill
// A node, link, hop or pill with no place is left out, and isn't drawn.
function netmapLayout(data, { width, height }, centre, ink) {
  const { root, place, byId } = netmapSpread(data, width, height, centre);
  const links = netmapLinkLines(data, place, byId);
  const more = netmapMoreSpots(data, place, byId);
  const labels = data.nodes.filter((node) => place.has(node.id)).map((node) => {
    const radius = netmapRadius(node);
    // A label clears its own node's glow (the halo's radius, scaled, and half its 2 px stroke), and other labels
    // clear the node's selection ring (its radius and half its stroke), which the centre always shows.
    const glow = (radius + NETMAP_HALO) * NETMAP_GLOW + 1;
    return { id: node.id, at: place.get(node.id), radius, rim: radius + NETMAP_HALO, gap: Math.ceil(glow) + NETMAP_CLEAR, ink: ink(node) };
  });
  const pills = [...more.values()].map(({ x, y, width: wide, height: high }) => netmapRect(x - wide / 2, y - high / 2, x + wide / 2, y + high / 2));
  const picks = netmapPlaceLabels(labels, width, height, pills, links.map(({ line }) => line));
  const nodes = new Map(labels.map(({ id, at, radius }, index) => {
    const { spot, leader } = picks[index];
    return [id, { x: at.x, y: at.y, radius, label: { x: spot.x, y: spot.y, anchor: spot.anchor }, leader }];
  }));
  return { root, nodes, links, audio: netmapAudioLines(data, place, byId), more };
}

// ---- Nodes ----

// The default centre: the hub (or, with no roles, the node) of ours with the most links.
function netmapDefaultRoot(data, degree) {
  const ours = data.nodes.filter((node) => node.ours);
  const hubs = ours.filter((node) => netmapKind(node) === "hub");
  const pool = hubs.length ? hubs : ours;
  let best = pool[0]?.id || data.nodes[0]?.id || "";
  for (const node of pool) if ((degree.get(node.id) || 0) > (degree.get(best) || 0)) best = node.id;
  return best;
}

// Each node's place, with the way its branch heads (angle), how many links out it is (ring) and where its label would
// best go (labelAt).
function netmapSpread(data, width, height, centre) {
  const byId = new Map(data.nodes.map((node) => [node.id, node]));
  const near = new Map(data.nodes.map((node) => [node.id, []]));
  const satellites = new Map();
  const degree = new Map();
  for (const link of data.links) {
    const a = byId.get(link.a);
    const b = byId.get(link.b);
    if (!a || !b) continue;
    degree.set(link.a, (degree.get(link.a) || 0) + 1);
    degree.set(link.b, (degree.get(link.b) || 0) + 1);
    if (a.app || b.app) {
      const [user, owner] = a.app ? [a, b] : [b, a];
      if (!satellites.has(user.id)) satellites.set(user.id, owner.id);
      continue;
    }
    near.get(link.a).push(link.b);
    near.get(link.b).push(link.a);
  }
  const order = new Map(data.nodes.map((node, index) => [node.id, index]));
  for (const list of near.values()) list.sort((x, y) => order.get(x) - order.get(y));
  const root = byId.has(centre) && !byId.get(centre).app ? centre : netmapDefaultRoot(data, degree);
  // Breadth first from the centre, then from each node it doesn't reach: one tree per group of linked nodes.
  const parent = new Map();
  const depth = new Map();
  const children = new Map(data.nodes.map((node) => [node.id, []]));
  const walk = (start) => {
    parent.set(start, null);
    depth.set(start, 0);
    const queue = [start];
    while (queue.length) {
      const id = queue.shift();
      for (const next of near.get(id) || []) {
        if (parent.has(next)) continue;
        parent.set(next, id);
        depth.set(next, depth.get(id) + 1);
        children.get(id).push(next);
        queue.push(next);
      }
    }
  };
  const trees = [];
  for (const id of [root, ...data.nodes.map((node) => node.id)]) {
    if (!id || byId.get(id)?.app || parent.has(id)) continue;
    walk(id);
    trees.push(id);
  }
  const weight = new Map();
  const weigh = (id) => {
    const total = children.get(id).reduce((sum, child) => sum + weigh(child), 0);
    weight.set(id, Math.max(1, total));
    return weight.get(id);
  };
  // Each node's children fan out around it, away from its own parent: all the way round a tree's first node,
  // elsewhere a slice that widens with the nodes below them. Laid out in units, then fitted to the stage.
  const fan = (unit, id, x, y, from, to) => {
    const kids = children.get(id);
    const total = kids.reduce((sum, kid) => sum + weight.get(kid), 0);
    let start = from;
    for (const kid of kids) {
      const share = ((to - from) * weight.get(kid)) / total;
      const angle = start + share / 2;
      const reach = 1 / (1 + 0.15 * (depth.get(kid) - 1));
      const at = { x: x + Math.cos(angle) * reach, y: y + Math.sin(angle) * reach, angle, ring: depth.get(kid) };
      unit.set(kid, at);
      const span = Math.min(1.7 * Math.PI, 0.8 * weight.get(kid));
      fan(unit, kid, at.x, at.y, angle - span / 2, angle + span / 2);
      start += share;
    }
  };
  // The centre's tree in the middle; the others, which it doesn't reach, beside it in a row below it on a tall
  // stage, or a column to its right on a wide one.
  const unit = new Map();
  const tall = height > width;
  let main = null;
  let cursor = 0; // where the next group goes along the current row (tall) or column (wide)
  let lane = 0; // where the current row or column starts across
  let reach = 0; // how far the current row or column reaches across
  let limit = 0; // a row or column wraps past the centre's group, or 2.5 units if that's smaller
  for (const top of trees) {
    weigh(top);
    const tree = new Map([[top, { x: 0, y: 0, angle: 0, ring: 0 }]]);
    fan(tree, top, 0, 0, -Math.PI / 2, (3 * Math.PI) / 2);
    const box = netmapBox(tree.values(), 0.45);
    let dx = 0;
    let dy = 0;
    if (!main) {
      main = box;
      cursor = tall ? main.left : main.top;
      lane = reach = tall ? main.bottom : main.right;
      limit = tall ? Math.max(main.right, main.left + 2.5) : Math.max(main.bottom, main.top + 2.5);
    } else {
      const start = tall ? main.left : main.top;
      const size = tall ? box.right - box.left : box.bottom - box.top;
      if (cursor > start && cursor + size > limit) {
        cursor = start;
        lane = reach;
      }
      dx = tall ? cursor - box.left : lane - box.left;
      dy = tall ? lane - box.top : cursor - box.top;
      reach = Math.max(reach, lane + (tall ? box.bottom - box.top : box.right - box.left));
      cursor += size;
    }
    for (const [id, at] of tree) unit.set(id, { ...at, x: at.x + dx, y: at.y + dy });
  }
  const xs = [...unit.values()].map((at) => at.x);
  const ys = [...unit.values()].map((at) => at.y);
  const [left, right, top, bottom] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  // One scale both ways where it fits, stretched a little to use a tall phone or a wide desk; never sprawling.
  const sx = (width - 2 * NETMAP_MARGIN.x) / Math.max(right - left, 0.01);
  const sy = (height - 2 * NETMAP_MARGIN.y) / Math.max(bottom - top, 0.01);
  const scale = Math.min(sx, sy);
  const fx = Math.min(sx, scale * 1.4, NETMAP_MAX_SCALE);
  const fy = Math.min(sy, scale * 1.4, NETMAP_MAX_SCALE);
  const place = new Map();
  for (const [id, at] of unit) {
    place.set(id, { ...at, x: width / 2 + (at.x - (left + right) / 2) * fx, y: height / 2 + (at.y - (top + bottom) / 2) * fy });
  }
  // A label goes outward from the centre on a node at the end of a branch, else in the widest gap between its links.
  const around = (id) => (near.get(id) || []).filter((other) => place.has(other))
    .map((other) => Math.atan2(place.get(other).y - place.get(id).y, place.get(other).x - place.get(id).x));
  for (const [id, at] of place) {
    at.labelAt = at.ring && !children.get(id).length ? at.angle : netmapGap(around(id), at.ring ? at.angle : Math.PI / 2);
  }
  // App users orbit the node they're on, in the widest gap left between its links and its label.
  const orbiting = new Map();
  for (const [user, owner] of satellites) {
    if (!place.has(owner)) continue;
    const list = orbiting.get(owner) || [];
    list.push(user);
    orbiting.set(owner, list);
  }
  for (const [owner, users] of orbiting) {
    const at = place.get(owner);
    const out = netmapGap([...around(owner), at.labelAt - 0.5, at.labelAt, at.labelAt + 0.5], at.labelAt + Math.PI);
    const reach = netmapRadius(byId.get(owner)) + 13;
    users.forEach((user, index) => {
      const angle = out + (index - (users.length - 1) / 2) * 0.55;
      place.set(user, { x: at.x + Math.cos(angle) * reach, y: at.y + Math.sin(angle) * reach, angle, labelAt: angle, ring: at.ring });
    });
  }
  return { root, place, byId };
}

// The middle of the widest gap between some directions (radians), or ``fallback`` with none.
function netmapGap(angles, fallback) {
  if (!angles.length) return fallback;
  const turn = 2 * Math.PI;
  const sorted = angles.map((angle) => ((angle % turn) + turn) % turn).sort((a, b) => a - b);
  let best = { size: -1, at: fallback };
  sorted.forEach((angle, index) => {
    const next = index + 1 < sorted.length ? sorted[index + 1] : sorted[0] + turn;
    if (next - angle > best.size) best = { size: next - angle, at: (angle + next) / 2 };
  });
  return best.at;
}

// The units a tree takes, with room round it for labels.
function netmapBox(points, pad) {
  const list = [...points];
  const xs = list.map((at) => at.x);
  const ys = list.map((at) => at.y);
  return {
    left: Math.min(...xs) - pad, right: Math.max(...xs) + pad, top: Math.min(...ys) - pad, bottom: Math.max(...ys) + pad,
  };
}

function netmapRadius(node) {
  return NETMAP_RADIUS[netmapKind(node)];
}

// ---- Links, audio and "+N" ----

// Where a line between two bubbles starts and ends: at their edges, so an arrowhead lands on the rim.
function netmapEnds(place, byId, from, to) {
  const a = place.get(from);
  const b = place.get(to);
  if (!a || !b) return null;
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const length = Math.hypot(dx, dy) || 1;
  const ra = netmapRadius(byId.get(from)) + 1;
  const rb = netmapRadius(byId.get(to)) + 2;
  if (length <= ra + rb) return null;
  return [a.x + (dx * ra) / length, a.y + (dy * ra) / length, b.x - (dx * rb) / length, b.y - (dy * rb) / length];
}

function netmapLinkLines(data, place, byId) {
  const lines = [];
  for (const link of data.links) {
    // A monitor link runs toward the end that listens, for its arrowhead.
    const [from, to] = link.mode === "monitor" && link.listener === link.a ? [link.b, link.a] : [link.a, link.b];
    const line = netmapEnds(place, byId, from, to);
    if (line) lines.push({ link, line });
  }
  return lines;
}

function netmapAudioLines(data, place, byId) {
  return (data.audio || []).map(([from, to]) => ({ from, to, line: netmapEnds(place, byId, from, to) })).filter(({ line }) => line);
}

// A node's "+N" goes outward from the node before it.
function netmapMoreSpots(data, place, byId) {
  const spots = new Map();
  for (const node of data.nodes) {
    const at = place.get(node.id);
    if (!node.more || !at) continue;
    const width = 8 + 6 * `+${node.more}`.length;
    const angle = at.ring ? at.angle : -Math.PI / 2;
    const reach = netmapRadius(byId.get(node.id)) + 4 + width / 2;
    spots.set(node.id, { x: at.x + Math.cos(angle) * reach, y: at.y + Math.sin(angle) * reach, width, height: 16 });
  }
  return spots;
}

// ---- Labels ----

// Each label goes beside, above or below its bubble, toward labelAt first: the first spot that clears every bubble
// and its selection ring, the other labels and leaders, the "+N" pills and the stage's edges. Fork fix
// (arakasi1/sm-elite#119): on a crowded stage all four could be taken, and the label went on the first anyway. It
// now tries the corners too, then spots further out all the way round, nearest first, and where none is clear takes
// the one that covers least. Labels are placed in turn (ours first); any that still cover something are placed
// again against the others' final places. A label placed away from its bubble gets a leader line to it, which
// mustn't cross another label or a link line (links) either. Returns each label's spot and leader, in turn.
function netmapPlaceLabels(labels, width, height, extras, links) {
  const circles = labels.map(({ at, rim }) => ({ x: at.x, y: at.y, r: rim, box: netmapRect(at.x - rim, at.y - rim, at.x + rim, at.y + rim) }));
  const spots = labels.map((label) => netmapKeep(netmapLabelSpots(label))); // most labels need only the first few
  const choose = (index, picked) => {
    const { at, radius, gap } = labels[index];
    const taken = [...extras, ...picked.map(({ rect }) => rect)];
    const around = { taken, circles, links, leaders: picked.map(({ leader }) => leader).filter(Boolean) };
    let best = null;
    for (const spot of spots[index]) {
      const [x1, y1, x2, y2] = spot.box;
      const rect = netmapRect(at.x + x1, at.y + y1, at.x + x2, at.y + y2);
      const inside = rect.x1 >= 0 && rect.y1 >= 0 && rect.x2 <= width && rect.y2 <= height;
      if (!inside && best?.inside) continue;
      const leader = netmapLeader(at, radius, rect, gap);
      // A spot that can't beat the best one so far needn't be scored in full.
      const covers = netmapScore(rect, leader, index, around, best && inside === best.inside ? best.covers : Infinity);
      const item = { spot, rect, leader, covers, inside };
      if (!covers && inside) return item;
      if (!best || (inside && !best.inside) || (inside === best.inside && covers < best.covers)) best = item;
    }
    return best;
  };
  const picks = [];
  labels.forEach((_, index) => picks.push(choose(index, picks)));
  picks.forEach((pick, index) => {
    if (pick.covers) picks[index] = choose(index, picks.filter((_, other) => other !== index));
  });
  return picks;
}

// How much of label index's box (rect), with NETMAP_CLEAR round it, lands on what's around it: 0 is clear. The other
// labels and the "+N" pills (taken) and the bubbles it comes within NETMAP_CLEAR of count by the area covered; a leader
// crossing it, and its own leader (or null) crossing a label or a link line, NETMAP_CROSSING each, and another bubble
// twice that (a leader into a bubble reads as a link to it; one on a link could be read as one too). It stops
// counting, and returns what it has, once that reaches enough (the best spot's score so far, which this one then
// can't beat): on a crowded stage most spots are out of the running after the first sum.
function netmapScore(rect, leader, index, { taken, circles, links, leaders }, enough = Infinity) {
  const near = netmapRect(rect.x1 - NETMAP_CLEAR, rect.y1 - NETMAP_CLEAR, rect.x2 + NETMAP_CLEAR, rect.y2 + NETMAP_CLEAR);
  const boxes = taken.reduce((sum, other) => sum + netmapCovers(near, other), 0);
  if (boxes >= enough) return boxes;
  let covers = boxes + circles.reduce((sum, { x, y, r, box }, other) => {
    const area = other === index ? 0 : netmapCovers(near, box); // a bubble it doesn't overlap can't be near it
    return area && netmapDistance(rect, x, y) < r + NETMAP_CLEAR ? sum + area : sum;
  }, 0);
  if (covers >= enough) return covers;
  covers += NETMAP_CROSSING * leaders.filter((line) => netmapCrosses(line, near)).length;
  if (leader && covers < enough) {
    covers += NETMAP_CROSSING * taken.filter((other) => netmapCrosses(leader, other)).length
      + 2 * NETMAP_CROSSING * circles.filter(({ x, y, r, box }, other) => other !== index && netmapCrosses(leader, box)
        && netmapToLine(leader, x, y) < r).length;
    if (covers < enough) covers += NETMAP_CROSSING * links.filter((line) => netmapMeets(leader, line, NETMAP_CLEAR)).length;
  }
  return covers;
}

// A leader from a bubble's rim to a label more than NETMAP_LEADER past the near ring (gap), else null.
function netmapLeader(at, radius, rect, gap) {
  const x = Math.max(rect.x1, Math.min(at.x, rect.x2));
  const y = Math.max(rect.y1, Math.min(at.y, rect.y2));
  const length = Math.hypot(x - at.x, y - at.y);
  if (length <= gap + NETMAP_LEADER) return null;
  const [dx, dy] = [(x - at.x) / length, (y - at.y) / length];
  return [at.x + dx * (radius + 2), at.y + dy * (radius + 2), x - dx * 2, y - dy * 2];
}

// Whether a line ([x1, y1, x2, y2]) crosses a rectangle (Liang-Barsky clipping).
function netmapCrosses([x1, y1, x2, y2], rect) {
  // Most lines are nowhere near: skip the clipping for them.
  if (Math.max(x1, x2) < rect.x1 || Math.min(x1, x2) > rect.x2 || Math.max(y1, y2) < rect.y1 || Math.min(y1, y2) > rect.y2) return false;
  let [from, to] = [0, 1];
  for (const [p, q] of [[x1 - x2, x1 - rect.x1], [x2 - x1, rect.x2 - x1], [y1 - y2, y1 - rect.y1], [y2 - y1, rect.y2 - y1]]) {
    if (!p) {
      if (q < 0) return false;
      continue;
    }
    const t = q / p;
    if (p < 0) from = Math.max(from, t);
    else to = Math.min(to, t);
    if (from > to) return false;
  }
  return true;
}

// Whether two lines ([x1, y1, x2, y2]) cross or come within margin of each other.
function netmapMeets(a, b, margin) {
  const [ax1, ay1, ax2, ay2] = a;
  const [bx1, by1, bx2, by2] = b;
  // Most lines are nowhere near: skip the rest for them.
  if (Math.max(ax1, ax2) + margin < Math.min(bx1, bx2) || Math.max(bx1, bx2) + margin < Math.min(ax1, ax2)
    || Math.max(ay1, ay2) + margin < Math.min(by1, by2) || Math.max(by1, by2) + margin < Math.min(ay1, ay2)) return false;
  const side = ([x1, y1, x2, y2], x, y) => Math.sign((x2 - x1) * (y - y1) - (y2 - y1) * (x - x1));
  if (side(a, bx1, by1) * side(a, bx2, by2) < 0 && side(b, ax1, ay1) * side(b, ax2, ay2) < 0) return true;
  return Math.min(netmapToLine(a, bx1, by1), netmapToLine(a, bx2, by2), netmapToLine(b, ax1, ay1), netmapToLine(b, ax2, ay2)) < margin;
}

// How far a point is from a line ([x1, y1, x2, y2]).
function netmapToLine([x1, y1, x2, y2], x, y) {
  const [dx, dy] = [x2 - x1, y2 - y1];
  const along = Math.max(0, Math.min(1, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy || 1)));
  return Math.hypot(x1 + along * dx - x, y1 + along * dy - y);
}

// Where a label may go round its bubble, in the order to try them, each with its text's anchor and the box its ink
// takes (relative to the bubble's centre). Every spot is at least gap from the centre, past the node's own glow.
// A generator: the spots further out are worked out only for a label that gets that far.
function* netmapLabelSpots({ at, gap, ink }) {
  const two = ink.lines > 1;
  const corner = Math.ceil(gap * 0.75); // a corner's label starts this far across and down, about gap out
  const spot = (x, y, anchor) => {
    const [x1, y1, x2, y2] = ink[anchor];
    return { x, y, anchor, box: [x + x1, y + y1, x + x2, y + y2] };
  };
  const named = {
    below: spot(0, gap + 11, "middle"),
    above: spot(0, -gap - (two ? 15 : 4), "middle"),
    right: spot(gap, two ? -2 : 4, "start"),
    left: spot(-gap, two ? -2 : 4, "end"),
    belowRight: spot(corner, corner + 11, "start"),
    belowLeft: spot(-corner, corner + 11, "end"),
    aboveRight: spot(corner, -corner - (two ? 15 : 4), "start"),
    aboveLeft: spot(-corner, -corner - (two ? 15 : 4), "end"),
  };
  const away = (angle) => Math.abs(Math.atan2(Math.sin(angle - at.labelAt), Math.cos(angle - at.labelAt)));
  const side = Math.cos(at.labelAt);
  const down = Math.sin(at.labelAt) >= 0;
  const vertical = down ? ["below", "above"] : ["above", "below"];
  const sides = side >= 0 ? ["right", "left"] : ["left", "right"];
  const order = Math.abs(side) > 0.55 ? [sides[0], ...vertical, sides[1]] : [vertical[0], ...sides, vertical[1]];
  // The corners after the sides, nearest labelAt first.
  const corners = { belowRight: Math.PI / 4, belowLeft: (3 * Math.PI) / 4, aboveLeft: (-3 * Math.PI) / 4, aboveRight: -Math.PI / 4 };
  order.push(...Object.keys(corners).sort((a, b) => away(corners[a]) - away(corners[b])));
  yield* order.map((key) => named[key]);
  // Then 24 ways round, nearest labelAt first, in rings further and further out: centred text whose box is gap from
  // the centre along the way (pushed out until its nearest corner is), then each ring further out.
  const [mx1, my1, mx2, my2] = ink.middle;
  const [wide, high] = [mx2 - mx1, my2 - my1];
  const ways = Array.from({ length: 24 }, (_, k) => (k * Math.PI) / 12).sort((a, b) => away(a) - away(b));
  const centreAt = (angle, reach) => [Math.cos(angle) * (reach + wide / 2), Math.sin(angle) * (reach + high / 2)];
  const boxAt = ([cx, cy]) => netmapRect(cx - wide / 2, cy - high / 2, cx + wide / 2, cy + high / 2);
  const reaches = ways.map((angle) => {
    let reach = gap;
    for (let near = netmapDistance(boxAt(centreAt(angle, reach)), 0, 0); near < gap; near = netmapDistance(boxAt(centreAt(angle, reach)), 0, 0)) {
      reach += gap - near + 1;
    }
    return reach;
  });
  for (const further of NETMAP_RINGS) {
    for (const [index, angle] of ways.entries()) {
      const [cx, cy] = centreAt(angle, reaches[index] + further);
      yield spot(cx - (mx1 + mx2) / 2, cy - (my1 + my2) / 2, "middle");
    }
  }
}

// A generator's values, each worked out when first asked for and kept, so they can be gone through again.
function netmapKeep(values) {
  const kept = [];
  return {
    *[Symbol.iterator]() {
      for (let index = 0; ; index += 1) {
        if (index === kept.length) {
          const next = values.next();
          if (next.done) return;
          kept.push(next.value);
        }
        yield kept[index];
      }
    },
  };
}

function netmapRect(x1, y1, x2, y2) {
  return { x1, y1, x2, y2 };
}

// The area two rectangles share (0 when they don't touch).
function netmapCovers(a, b) {
  return Math.max(0, Math.min(a.x2, b.x2) - Math.max(a.x1, b.x1)) * Math.max(0, Math.min(a.y2, b.y2) - Math.max(a.y1, b.y1));
}

// How far a rectangle is from a point (0 when the point is inside it).
function netmapDistance(rect, x, y) {
  return Math.hypot(Math.max(rect.x1 - x, 0, x - rect.x2), Math.max(rect.y1 - y, 0, y - rect.y2));
}
