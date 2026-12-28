// What has to hold in the network map's drawing, whatever the state: tools/map-check.sh's rules. Add one to RULES.
//
// A rule is a function of what is drawn (drawing.js's readDrawing) and what the state asks for (`expected`,
// message.js) that calls fail(why, ...lines) for each thing wrong. The rules say nothing about how the page gets there, and
// the same ones hold in the wide form and on a phone.

// The least distances, in pixels from the middle of a line (spec #286), where `expected.least` doesn't have others: the layout's
// tests (tests/map_layout/check.js) hold these rules to the section map too.
const LEAST = {
  beside: 8, // to a card, box or pill that it runs along
  edge: 4, // to the map's edge
  lines: 12, // between two lines side by side, and `branch` where one is a branch's thin line; two of those can be nearer
  branch: 8,
  end: [3, 5], // from a line's end, or its arrowhead's tip, to the card or pill it is for
};
// How close counts as at a card or pill, at a hub's box, as two pieces meeting, and as straight. A line without the arrowhead
// it should have stops 11 px short, and is still that node's. A joint is up to `joint` past its line's end, or `tip` with an
// arrowhead between them, and no more than `aside` off its line.
const NEAR = { node: 12, hub: 10, meet: 4.5, askew: 2, slack: 0.1, joint: 4.5, tip: 9.5, aside: 0.5 };
// Under a pill in the wide form, its line and arrowhead need this much of a scrolling box in view; else the row has no line.
const ROW_FOOT = 27;

const RULES = {
  // Everyone the state names is on the map, talking if they talk.
  "set up"(drawing, expected, fail) {
    const { nodes, boxes, hubs, lines, branches } = drawing;
    const at = (hub, id) => nodes.filter((node) => node.hub === hub && node.id === id);
    for (const { hub, id, kind } of expected.links) {
      const talks = expected.talk.includes(id);
      const hidden = !talks && expected.hide.includes(kind);
      const found = at(hub, id);
      if (found.length !== (hidden ? 0 : 1)) fail(`${id} is on ${hub} ${found.length} times, not ${hidden ? "hidden" : "once"}`);
      else if (!hidden && found[0].talking !== talks) fail(`${id} on ${hub} ${talks ? "isn't marked as talking" : "is marked as talking"}`);
      if (hidden && !/\d+ (nodes?|apps?)/.test(hubs.find(({ name }) => name === hub)?.words || "")) fail(`${hub} has no count of what the filters hide`);
    }
    const wanted = new Set([...expected.links.map(({ hub }) => hub), ...expected.joins.flatMap(({ a, b }) => [a, b])]);
    for (const hub of wanted) if (!hubs.some(({ name }) => name === hub)) fail(`hub ${hub} isn't on the map`);
    for (const { a, b } of expected.joins) {
      const found = joinLines(lines, a, b);
      if (found.length !== 1) fail(`the join of ${a} and ${b} has ${found.length} lines, not one`, ...found);
    }
    for (const id of expected.open) {
      if (!branches.some(({ name }) => name === id)) fail(`the branch beyond ${id} isn't open`);
      if (!lines.some(({ role, name }) => role === "branch" && name.endsWith(`|${id}`))) fail(`the branch beyond ${id} has no line`);
    }
    if (expected.wraps && !drawing.phone) {
      const rows = new Set(nodes.filter(({ box }) => box === expected.wraps).map(({ rect }) => Math.round(rect.t)));
      if (rows.size < 2) fail(`${expected.wraps} has ${rows.size} row, so nothing wraps`);
    }
    if (expected.scroll && !(nodes.some(({ box, view }) => box === expected.scroll && view) && boxes.some(({ name }) => name === expected.scroll))) fail(`${expected.scroll} doesn't scroll`);
  },

  // Lines go straight across or down, and no two cross or share a stretch. Pieces of one listeners' line meet, and one
  // talker's line can end on another's.
  crossing({ lines }, expected, fail) {
    for (const [index, one] of lines.entries()) {
      if (one.pieces.some(([[ax, ay], [bx, by]]) => Math.min(Math.abs(ax - bx), Math.abs(ay - by)) > NEAR.askew)) fail("goes askew", one);
      for (const other of lines.slice(index + 1)) {
        for (const a of one.pieces) {
          for (const b of other.pieces) {
            const how = piecesMeet(a, b, one, other);
            if (how === "share a stretch" || how === "cross" || (how === "touch" && !mayMeet(one, other))) fail(how, one, other);
          }
        }
      }
    }
  },

  // No line runs too near a card, box or pill, over one, along the map's edge, or beside another line.
  gap(drawing, expected, fail) {
    const { lines, nodes, boxes, hubs, chips, branches, stage } = drawing;
    const limits = expected.least || LEAST;
    const solid = [
      ...nodes.filter(({ shows }) => shows !== "none").map(({ id, rect, view }) => ({ name: id, rect: view ? { ...rect, t: Math.max(rect.t, view.t), b: Math.min(rect.b, view.b) } : rect })),
      ...hubs, ...chips.map(({ name, rect }) => ({ name: `the +N of ${name}`, of: name, rect })),
    ];
    const frames = [...boxes, ...branches.map(({ name, rect }) => ({ name: `the branch beyond ${name}`, of: name, rect }))];
    const least = (line, distance, name, wanted = limits.beside) => {
      if (distance < wanted - NEAR.slack) fail(distance < 0 ? `runs over ${name}` : `${round(distance)} px from ${name}, under ${wanted}`, line);
    };
    for (const line of lines) {
      const from = line.role === "branch" ? line.name.split("|").at(-1) : ""; // a branch's line starts in its pill's +N
      for (const piece of line.pieces) {
        for (const { name, of, rect } of solid) {
          if (from && (name === from || of === from)) continue;
          const distance = distanceBeside(piece, rect);
          if (distance !== null) least(line, distance, name);
        }
        for (const { name, of, rect } of frames) {
          if (from && of === from) continue;
          const distance = distanceBeside(piece, rect);
          if (distance !== null) least(line, distance < 0 ? distanceInside(piece, rect) : distance, name);
        }
        least(line, distanceInside(piece, stage), "the map's edge", limits.edge);
      }
    }
    for (const [index, one] of lines.entries()) {
      for (const other of lines.slice(index + 1)) {
        const branches = [one, other].filter(({ role }) => role === "branch").length;
        if (mayMeet(one, other) || branches === 2) continue;
        const wanted = branches ? limits.branch : limits.lines;
        const distances = one.pieces.flatMap((a) => other.pieces.map((b) => distanceApart(a, b))).filter((distance) => distance !== null);
        const distance = Math.min(...distances);
        if (distance < wanted - NEAR.slack) fail(`${round(distance)} px apart, under ${wanted}`, one, other);
      }
    }
  },

  // Everyone linked to a hub has one line, and it leads to that hub. Whoever talks on another hub only has none.
  "one line"(drawing, expected, fail) {
    const used = new Set();
    for (const { node, lines, chain, talks, sends, spare } of waysToHub(drawing, expected)) {
      chain?.forEach((line) => used.add(line));
      if (talks && !sends) continue; // the next rule's
      if (lines.length > 1) fail(`${node.id} has ${lines.length} lines on ${node.hub}`, ...lines);
      else if (!lines.length && !spare) fail(`${node.id} has no line to ${node.hub}`);
      else if (lines.length && !chain) fail(`the line of ${node.id} doesn't lead to ${node.hub}`, ...lines);
    }
    for (const line of drawing.lines) {
      if ((line.role === "node" || line.role === "listeners") && !used.has(line)) fail("leads to nobody", line);
    }
  },

  // Whoever talks is no listener: none of the listeners' line is at them, and their frame isn't in its color.
  "talker listens"(drawing, expected, fail) {
    for (const { node, touching, own, talks } of waysToHub(drawing, expected)) {
      if (!talks) continue;
      const wrong = touching.filter((line) => line !== own);
      if (wrong.length) fail(`${node.id} talks, and has a listener's line on ${node.hub}`, ...wrong);
      if (node.edge === drawing.colors.listener && node.edge !== drawing.colors.talker) fail(`${node.id} talks, and is outlined as a listener on ${node.hub}`);
    }
  },

  // A line is lit in its color, running the way the audio goes, exactly where there is audio, and whoever gets it has a frame
  // in the listeners' color: a card's or lone pill's own, or its box's.
  color(drawing, expected, fail) {
    const { colors } = drawing;
    const wanted = new Map(); // for each line, what it carries: "talker" or "listener", or "quiet"
    for (const { node, chain, sends, hears } of waysToHub(drawing, expected)) {
      const frame = node.box ? drawing.boxes.find(({ name }) => name === node.box) : node;
      if (hears && frame.edge !== colors.listener) fail(`${node.id} gets the audio, in a frame that is ${frame.edge}, not the listeners' ${colors.listener}`);
      if (!chain) continue;
      const carries = sends ? "talker" : hears ? "listener" : "quiet";
      chain.forEach((line, index) => {
        if (carries !== "quiet" || !wanted.has(line)) wanted.set(line, carries);
        if (carries === "quiet" || !line.lit) return;
        const inner = chain[index + 1] ? meetingPoint(line, chain[index + 1]) : nearestEnd(line, hubRect(drawing, node.hub));
        const outer = index ? meetingPoint(chain[index - 1], line) : ends(line).find((end) => end !== inner);
        const inward = along(line.way, inner) > along(line.way, outer);
        if (inward !== sends) fail(`its dashes run ${inward ? "to the hub" : "from the hub"}, against the audio of ${node.id}`, line);
      });
    }
    for (const { line, a, b, up, down } of joinsOf(drawing, expected)) {
      wanted.set(line, up || down ? "talker" : "quiet");
      if (!line.lit || up === down) continue;
      const [from, to] = down ? [a, b] : [b, a];
      if (along(line.way, nearestEnd(line, hubRect(drawing, to))) < along(line.way, nearestEnd(line, hubRect(drawing, from)))) fail(`its dashes run from ${to} to ${from}, against the audio`, line);
    }
    for (const [line, carries] of wanted) {
      if (line.lit !== (carries !== "quiet")) fail(line.lit ? "is lit, and carries no audio" : "isn't lit, and carries audio", line);
      else if (line.color !== colors[carries]) fail(`is ${line.color}, not the ${carries === "quiet" ? "quiet lines'" : `${carries}s'`} ${colors[carries]}`, line);
      else if (line.lit && line.under !== colors.under[carries]) fail(`is ${line.under || "nothing"} under its dashes, not the ${carries}s' ${colors.under[carries]}`, line);
    }
    for (const line of drawing.lines.filter(({ role }) => role === "branch")) {
      if (line.lit) fail("is lit, and is a branch's", line);
      else if (line.color !== colors.branch) fail(`is ${line.color}, not the branches' ${colors.branch}`, line);
    }
  },

  // A listener's line has an arrowhead into the card or pill, a talker's one on its way to the hub, a join one each way the audio
  // goes, each in its line's color. A quiet line has none, but on the way to the end that only listens; and that one's not in a box,
  // where the pill has a mark of its own.
  arrowhead(drawing, expected, fail) {
    const { colors } = drawing;
    const none = (line, why) => fail(`has ${line.heads.length || "no"} arrowhead${line.heads.length === 1 ? "" : "s"}, ${why}`, line);
    for (const { node, own, sends, hears, link } of waysToHub(drawing, expected)) {
      if (!own) continue;
      const { heads } = own;
      if (sends) {
        if (heads.length !== 1) none(own, `not one on ${node.id}'s way to the hub`);
        else if (heads[0].color !== colors.talker) fail(`has an arrowhead in ${heads[0].color}, not the talkers' ${colors.talker}`, own);
        else if (!pointsAlong(heads[0], own.way.length ? own.way : own.points)) fail("has an arrowhead against the audio, or off the line", own);
        continue;
      }
      const wanted = hears || (link.listener && !node.box) ? 1 : 0;
      const into = hears || link.listener === node.id;
      if (heads.length !== wanted) none(own, wanted ? `not one ${into ? `at ${node.id}` : "on its way to the hub"}` : `not none at ${node.id}`);
      for (const head of heads) {
        const color = hears ? "listener" : "quiet";
        if (head.color !== colors[color]) fail(`has an arrowhead in ${head.color}, not ${colors[color]}`, own);
        if (into && !pointsAt(head, node.reach)) fail(`has an arrowhead that doesn't point at ${node.id}`, own);
        if (!into && !pointsAlong(head, startingAt(own, node.reach))) fail(`has an arrowhead that doesn't point from ${node.id} to the hub, or is off the line`, own);
      }
    }
    for (const { node, own, view } of waysToHub(drawing, expected)) {
      if (!own || view) continue;
      const [least, most] = LEAST.end;
      const tips = own.heads.filter((head) => pointsAt(head, node.reach)).map(({ tip }) => tip);
      const distance = Math.min(...[...ends(own), ...tips].map((point) => distanceTo(point, node.reach)));
      if (distance < least - NEAR.slack || distance > most + NEAR.slack) fail(`ends ${round(distance)} px from ${node.id}, not ${least} to ${most}`, own);
    }
    for (const { line, a, b, listener, up, down } of joinsOf(drawing, expected)) {
      const into = [a, b].filter((hub) => (listener ? hub === listener : hub === a ? up : down));
      if (line.heads.length !== into.length) none(line, `not ${into.length}`);
      else {
        for (const hub of into) {
          const way = startingAt(line, hubRect(drawing, hub === a ? b : a));
          if (!line.heads.some((head) => pointsAlong(head, way))) fail(`has no arrowhead on its way to ${hub}`, line);
        }
      }
      for (const head of line.heads) if (head.color !== colors[up || down ? "talker" : "quiet"]) fail(`has an arrowhead in ${head.color}`, line);
    }
  },

  // Where a line meets a hub's box it has a round joint, on the line's end: straight on from it, and no further than the gap
  // there or its arrowhead. A join has one at each hub, but none at the one that only listens. No joint shows anywhere else, as
  // where a talker's line ends on another's.
  joint(drawing, expected, fail) {
    const met = [
      ...waysToHub(drawing, expected).filter(({ chain }) => chain).map(({ node, chain }) => [chain.at(-1), node.hub]),
      ...joinsOf(drawing, expected).flatMap(({ line, a, b, listener }) => [a, b].filter((hub) => hub !== listener).map((hub) => [line, hub])),
    ];
    const missing = new Set(); // everyone in a box has the same line to the hub
    for (const [line, hub] of met) {
      if (missing.has(line) || line.joints.some((joint) => distanceTo(joint, hubRect(drawing, hub)) <= NEAR.hub)) continue;
      missing.add(line);
      fail(`has no joint at ${hub}`, line);
    }
    for (const line of drawing.lines) {
      for (const joint of line.joints) {
        if (!drawing.hubs.some(({ rect }) => distanceTo(joint, rect) <= NEAR.hub)) {
          fail("has a joint away from any hub", line);
          continue;
        }
        const { ahead, aside } = pastEnd(joint, line);
        const most = line.heads.some(({ tip }) => Math.hypot(tip[0] - joint[0], tip[1] - joint[1]) <= NEAR.joint) ? NEAR.tip : NEAR.joint;
        if (aside > NEAR.aside) fail(`has its joint ${round(aside)} px beside its end`, line);
        else if (ahead < -NEAR.aside || ahead > most) fail(`has its joint ${round(Math.abs(ahead))} px ${ahead < 0 ? "before" : "past"} its end`, line);
      }
    }
  },

  // With reduced motion nothing runs along a line, and without it a lit line's dashes do.
  motion({ lines }, { reduced, joins, audio }, fail) {
    const both = joins.filter(({ a, b }) => audio.includes(`${a}>${b}`) && audio.includes(`${b}>${a}`)).map(({ a, b }) => `join ${a}-${b}`);
    for (const line of lines) {
      if (!line.lit || both.includes(line.name)) continue; // both ways at once, so it is solid
      if (line.moving === reduced) fail(line.moving ? "moves, with reduced motion" : "stands still", line);
    }
  },
};

// ---- Who has which line ----

// For each card and pill with a link to its hub: the lines at it, and the way from it along the drawn lines to the hub's box.
//   lines:    those that should be its own: a listener's all, a talker's in the talkers' color only
//   touching: every line at it; own: the first of its way; chain: the whole way, or null where it doesn't get there
//   spare:    it may have no line, as a scrolling box doesn't show all of its row; view: it is in a box that scrolls
function waysToHub(drawing, expected) {
  if (!foundWays.has(drawing)) foundWays.set(drawing, findWays(drawing, expected));
  return foundWays.get(drawing);
}

const foundWays = new WeakMap(); // several rules ask, and it is most of the work

function findWays({ nodes, lines, boxes, hubs, phone }, expected) {
  const links = lines.filter(({ role }) => role === "node" || role === "listeners");
  const taken = new Set();
  return expected.links.flatMap((link) => {
    const node = nodes.find((item) => item.id === link.id && item.hub === link.hub);
    if (!node) return [];
    const { rect, reach, view } = node;
    const sends = expected.audio.includes(`${link.id}>${link.hub}`);
    const hears = expected.audio.includes(`${link.hub}>${link.id}`);
    const talks = expected.talk.includes(link.id);
    const isAt = (line) => {
      const reaches = view && line.role === "node" ? NEAR.node / 2 : NEAR.node; // one that starts at a scrolling box's edge is 10 px from its pills
      const points = [...ends(line), ...line.heads.filter((head) => pointsAt(head, reach)).map(({ tip }) => tip)];
      return points.some((point) => distanceTo(point, reach) <= reaches && (!view || (point[1] > view.t && point[1] < view.b)));
    };
    let touching = links.filter(isAt);
    const box = boxes.find(({ name }) => name === node.box)?.rect;
    // In a box that scrolls a talker's line starts at the box's edge once its place is out of view: that is level with its
    // pill, or over the row for one with others before it.
    const first = !nodes.some((other) => other.box === node.box && Math.abs(other.rect.t - rect.t) < 1 && other.rect.l < rect.l);
    if (sends && view && (node.shows !== "whole" || !first) && !touching.some(({ role }) => role === "node")) {
      const edge = links.find((line) => line.role === "node" && !taken.has(line) && ends(line).some(([x, y]) => Math.abs(x - box.l) < 1.5 && y > box.t && y < box.b));
      if (edge) touching = [...touching, edge];
    }
    const mine = talks ? touching.filter(({ role }) => role === "node") : touching;
    const own = sends || !talks ? mine[0] : undefined;
    if (own?.role === "node") taken.add(own);
    const foot = phone ? 0 : ROW_FOOT;
    const spare = !sends && Boolean(view) && (node.shows !== "whole" || rect.b + foot > view.b);
    return [{ node, link, lines: mine, touching, own, chain: own && chainToHub(own, links, hubRect({ hubs }, link.hub)), talks, sends, hears: hears && !talks, spare, view }];
  });
}

// The lines from `own` to the hub, each meeting the next; null where there is no such way.
function chainToHub(own, lines, hub) {
  const ways = [[own]];
  const seen = new Set([own]);
  for (const way of ways) {
    const last = way.at(-1);
    if (hub && !last.merges && [...ends(last), ...last.heads.map(({ tip }) => tip)].some((point) => distanceTo(point, hub) <= NEAR.hub)) return way;
    for (const line of lines) {
      if (seen.has(line) || !mayMeet(last, line) || !meetingPoint(last, line)) continue;
      seen.add(line);
      ways.push([...way, line]);
    }
  }
  return null;
}

// Each join as { line, a, b, listener, up, down }: its line, and whether the audio goes `up` it, from b to a, and `down` it.
function joinsOf({ lines }, { joins, audio }) {
  return joins.flatMap((join) => {
    const { a, b } = join;
    return joinLines(lines, a, b).slice(0, 1).map((line) => ({ ...join, line, down: audio.includes(`${a}>${b}`), up: audio.includes(`${b}>${a}`) }));
  });
}

function joinLines(lines, a, b) {
  return lines.filter(({ role, name }) => role === "join" && name.includes(a) && name.includes(b));
}

function hubRect({ hubs }, id) {
  return hubs.find(({ name }) => name === id)?.rect;
}

// Whether two lines may touch: two pieces of one listeners' line, or a talker's that ends on a nearer talker's.
function mayMeet(one, other) {
  if (one.role === "listeners" && other.role === "listeners") return one.tree === other.tree;
  return one.role === "node" && other.role === "node" && one.hub === other.hub && (one.merges || other.merges);
}

// ---- Measuring ----

function round(value) {
  return Math.round(value * 10) / 10;
}

function ends({ points }) {
  return [points[0], points.at(-1)];
}

function isFlat([a, b]) {
  return Math.abs(a[1] - b[1]) < Math.abs(a[0] - b[0]);
}

function rectAround([[x1, y1], [x2, y2]]) {
  return { l: Math.min(x1, x2), r: Math.max(x1, x2), t: Math.min(y1, y2), b: Math.max(y1, y2) };
}

function distanceTo([x, y], { l, r, t, b }) {
  return Math.hypot(Math.max(l - x, 0, x - r), Math.max(t - y, 0, y - b));
}

// How much two pieces, or a piece and a rect's side, are alongside each other.
function overlap(a1, a2, b1, b2) {
  return Math.min(Math.max(a1, a2), Math.max(b1, b2)) - Math.max(Math.min(a1, a2), Math.min(b1, b2));
}

// From a piece to a rect it runs along, -1 where it runs through it, and null where it doesn't pass it.
function distanceBeside(piece, { l, r, t, b }) {
  const [[x1, y1], [x2, y2]] = piece;
  const [at, low, high, beside] = isFlat(piece) ? [y1, t, b, overlap(x1, x2, l, r)] : [x1, l, r, overlap(y1, y2, t, b)];
  if (beside <= 0.6) return null;
  return at < low ? low - at : at > high ? at - high : -1;
}

function distanceInside(piece, { l, r, t, b }) {
  const [[x, y]] = piece;
  return isFlat(piece) ? Math.min(y - t, b - y) : Math.min(x - l, r - x);
}

function distanceApart(a, b) {
  if (isFlat(a) !== isFlat(b)) return null;
  const [along, across] = isFlat(a) ? [0, 1] : [1, 0];
  return overlap(a[0][along], a[1][along], b[0][along], b[1][along]) > 0.6 ? Math.abs(a[0][across] - b[0][across]) : null;
}

// How two pieces, of the lines `one` and `other`, meet: "cross", "share a stretch", "touch" (at an end of either line), or "".
function piecesMeet(a, b, one, other) {
  if (isFlat(a) === isFlat(b)) return distanceApart(a, b) !== null && distanceApart(a, b) < 1.5 ? "share a stretch" : "";
  const [flat, up] = isFlat(a) ? [a, b] : [b, a];
  const point = [up[0][0], flat[0][1]];
  const on = (from, to, at) => at >= Math.min(from, to) - 0.6 && at <= Math.max(from, to) + 0.6;
  if (!on(flat[0][0], flat[1][0], point[0]) || !on(up[0][1], up[1][1], point[1])) return "";
  return [...ends(one), ...ends(other)].some(([x, y]) => Math.hypot(x - point[0], y - point[1]) <= NEAR.meet) ? "touch" : "cross";
}

// Where an end of one of two lines is on the other, or null.
function meetingPoint(one, other) {
  const on = (point, { pieces }) => pieces.some((piece) => distanceTo(point, rectAround(piece)) <= NEAR.meet);
  return ends(one).find((point) => on(point, other)) || ends(other).find((point) => on(point, one)) || null;
}

function nearestEnd(line, rect) {
  return ends(line).sort((a, b) => distanceTo(a, rect) - distanceTo(b, rect))[0];
}

// Where a point is from the end of a line nearest to it: how far `ahead` of it, the way the line runs there, and `aside`.
function pastEnd([x, y], { points }) {
  const [end, before] = [points.slice(0, 2), points.slice(-2).reverse()]
    .sort(([a], [b]) => Math.hypot(a[0] - x, a[1] - y) - Math.hypot(b[0] - x, b[1] - y))[0];
  const length = Math.hypot(end[0] - before[0], end[1] - before[1]) || 1;
  const [ux, uy] = [(end[0] - before[0]) / length, (end[1] - before[1]) / length];
  return { ahead: (x - end[0]) * ux + (y - end[1]) * uy, aside: Math.abs((x - end[0]) * uy - (y - end[1]) * ux) };
}

// A line's corners from its end at `rect` on.
function startingAt(line, rect) {
  return nearestEnd(line, rect) === line.points[0] ? line.points : [...line.points].reverse();
}

// How far along `way` the point of it nearest to `point` is.
function along(way, [x, y]) {
  let before = 0;
  let best = { off: Infinity, at: 0 };
  way.slice(1).forEach(([bx, by], index) => {
    const [ax, ay] = way[index];
    const length = Math.hypot(bx - ax, by - ay) || 1;
    const at = Math.min(Math.max(((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / length, 0), length);
    const off = Math.hypot(ax + ((bx - ax) * at) / length - x, ay + ((by - ay) * at) / length - y);
    if (off < best.off) best = { off, at: before + at };
    before += length;
  });
  return best.at;
}

// Whether an arrowhead's tip is on `way`, a line's corners in order, or just beside it, and points the way it goes there.
function pointsAlong({ tip, dir }, way) {
  return way.slice(1).some(([bx, by], index) => {
    const [ax, ay] = way[index];
    const length = Math.hypot(bx - ax, by - ay) || 1;
    const near = distanceTo(tip, rectAround([way[index], way[index + 1]])) <= NEAR.meet + 1.5;
    return near && (dir[0] * (bx - ax) + dir[1] * (by - ay)) / length > 0.9;
  });
}

// Whether an arrowhead is just outside a card or pill and points into it.
function pointsAt({ tip, dir }, rect) {
  if (distanceTo(tip, rect) > NEAR.node) return false;
  return distanceTo([tip[0] + dir[0] * NEAR.node, tip[1] + dir[1] * NEAR.node], rect) === 0;
}
