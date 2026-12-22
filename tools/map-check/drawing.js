// What the network map has drawn, for rules.js. readDrawing runs in the page, so it can use nothing from outside itself.
//
// It goes by what is on the page: the elements that show, their paths, colors and places, in the window's pixels. The
// page's own layout isn't asked, since a fault can be between that and the drawing; only the names of the lines are its.
//
//   lines: { name, role, hub, tree, merges, points, pieces, lit, color, under, moving, way, heads, joints }
//     role:   "node" (a card's or pill's own line), "listeners" (a piece of the listeners' line), "join" or "branch"
//     hub:    the hub whose band it is in
//     tree:   for a piece of a listeners' line, which one: only pieces of one tree may meet
//     merges: a talker's line that ends on a nearer talker's
//     points: its corners; pieces: its straight pieces, [from, to], less what a scrolling box cuts off
//     lit:    it carries audio; `color` is the dashes' then, `under` that of the solid line below them ("" for none), and `way`
//             their corners in the order they run
//     heads:  its arrowheads, { tip, dir, color }, `dir` the unit vector it points along
//     joints: the middles of its round joints that show
//   nodes: { id, hub, box, talking, edge, rect, reach, shows, view }, the repeaters' and bridges' cards and the pills; hub is
//   "" for a card not on a hub.
//     reach: where its lines end, which is past a pill's +N; edge: the color of its frame
//     shows: how much of it shows, "whole", "part" or "none", in the `view` of a box that scrolls
//   hubs, boxes, chips, branches: { name, rect }, a hub with the `words` on its box, the others with the `edge` of their frame
//   stage: the map's rect; phone: it is in its phone form; colors: what the theme makes of each kind of line

function readDrawing() {
  const map = [...netmapState.maps].find((item) => item.shown());
  const { stage } = map;
  const rectOf = (element) => {
    const { left: l, right: r, top: t, bottom: b } = element.getBoundingClientRect();
    return { l, r, t, b };
  };
  // The least that counts as seen: how opaque, a line's width and an arrowhead's sides in pixels. The page's own are all over it.
  const SEEN = { opacity: 0.3, width: 0.75, side: 4 };
  // How opaque an element is with all it is in, 0 where one of them isn't displayed. Not checkVisibility(), which calls a
  // hidden SVG element visible.
  const opacities = new Map();
  const opacityOf = (element) => {
    if (element === stage) return 1;
    if (!opacities.has(element)) {
      const { display, opacity } = getComputedStyle(element);
      opacities.set(element, display === "none" ? 0 : opacity * opacityOf(element.parentElement));
    }
    return opacities.get(element);
  };
  const shows = (element) => opacityOf(element) >= SEEN.opacity && getComputedStyle(element).visibility === "visible";
  const all = (selector, host = stage) => [...host.querySelectorAll(selector)].filter(shows);
  const alphaOf = (color) => (color === "none" ? 0 : Number(color.match(/(?:\/|,[^,]+,[^,]+,)\s*([\d.e-]+)\)$/)?.[1] ?? 1));
  // Whether the "stroke" or "fill" of a shape shows. `around`: how opaque what it is in is.
  const isPainted = (shape, part, around = opacityOf(shape)) => {
    const style = getComputedStyle(shape);
    return style.visibility === "visible" && around * style[`${part}Opacity`] * alphaOf(style[part]) >= SEEN.opacity
      && (part === "fill" || parseFloat(style.strokeWidth) >= SEEN.width);
  };

  const probe = document.createElement("i");
  stage.append(probe);
  const colorOf = (value) => {
    probe.style.color = value;
    return getComputedStyle(probe).color;
  };
  const colors = {
    talker: colorOf("var(--talk-edge, var(--keyed))"), listener: colorOf("var(--hear-edge, var(--network))"), quiet: colorOf("var(--muted)"),
    // As css/netmap.css and css/netmap-lines.css mix them.
    branch: colorOf("color-mix(in srgb, var(--muted) 75%, var(--bg))"),
    under: {
      talker: colorOf("color-mix(in srgb, var(--talk-fill, var(--keyed)) 40%, var(--bg))"),
      listener: colorOf("color-mix(in srgb, var(--hear-edge, var(--network)) 35%, var(--bg))"),
    },
  };
  probe.remove();

  // A path's corners, in its own coordinates and in the window's pixels: they are all straight.
  const ownCorners = (path) => {
    const numbers = (path.getAttribute("d").match(/-?\d+(?:\.\d+)?(?:e-?\d+)?/g) || []).map(Number);
    return Array.from({ length: numbers.length / 2 }, (_, index) => numbers.slice(2 * index, 2 * index + 2));
  };
  const corners = (path) => {
    const matrix = path.getScreenCTM();
    return ownCorners(path).map((point) => {
      const { x, y } = new DOMPoint(...point).matrixTransform(matrix);
      return [x, y];
    });
  };
  const clip = ([a, b], view) => {
    if (!view) return [a, b];
    const inside = ([x, y]) => [Math.min(Math.max(x, view.l), view.r), Math.min(Math.max(y, view.t), view.b)];
    const [from, to] = [inside(a), inside(b)];
    const flat = Math.abs(a[1] - b[1]) < Math.abs(a[0] - b[0]);
    const off = flat ? from[1] !== a[1] : from[0] !== a[0];
    return off || (from[0] === to[0] && from[1] === to[1]) ? null : [from, to];
  };
  const crowdOf = (element) => element.closest(".netmap-crowd");
  const unit = ([ax, ay], [bx, by]) => {
    const length = Math.hypot(bx - ax, by - ay) || 1;
    return [(bx - ax) / length, (by - ay) / length];
  };

  // A triangle as an arrowhead, by its shape alone: its tip is where its two sides of one length meet.
  const headOf = (triangle, color) => {
    const side = ([ax, ay], [bx, by]) => Math.hypot(bx - ax, by - ay);
    const [{ tip, a, b }] = triangle.map((point, index) => ({ tip: point, a: triangle[(index + 1) % 3], b: triangle[(index + 2) % 3] }))
      .sort((one, other) => Math.abs(side(one.tip, one.a) - side(one.tip, one.b)) - Math.abs(side(other.tip, other.a) - side(other.tip, other.b)));
    return { tip, dir: unit([(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], tip), color, side: Math.min(side(tip, a), side(tip, b), side(a, b)) };
  };
  // Where a marker's triangle is at the end of `path`.
  const markerOn = (path, marker, shape) => {
    const [from, end] = corners(path).slice(-2);
    const turned = marker.orientType.baseVal === SVGMarkerElement.SVG_MARKER_ORIENT_ANGLE ? (marker.orientAngle.baseVal.value * Math.PI) / 180 : null;
    const [cos, sin] = turned === null ? unit(from, end) : [Math.cos(turned), Math.sin(turned)];
    const scale = marker.markerWidth.baseVal.value / marker.viewBox.baseVal.width;
    return ownCorners(shape).map(([x, y]) => {
      const [along, aside] = [(x - marker.refX.baseVal.value) * scale, (y - marker.refY.baseVal.value) * scale];
      return [end[0] + cos * along - sin * aside, end[1] + sin * along + cos * aside];
    });
  };
  // A line's arrowheads: a triangle of its own (two of them on a join with a talker on each side), or the marker at the end
  // of its path.
  const headsOf = (wire, paths) => {
    const triangles = all(":scope > :is(.line-in, .spine-arrow, .join-way)", wire).filter((path) => isPainted(path, "fill")).flatMap((path) => {
      const points = corners(path);
      return Array.from({ length: points.length / 3 }, (_, index) => headOf(points.slice(3 * index, 3 * index + 3), getComputedStyle(path).fill));
    });
    const markers = paths.flatMap((path) => {
      const marker = document.getElementById(getComputedStyle(path).markerEnd.match(/#([^)"]+)/)?.[1]);
      const shape = marker?.firstElementChild;
      if (!shape || !isPainted(shape, "fill", getComputedStyle(marker).opacity * getComputedStyle(shape).opacity)) return [];
      return [headOf(markerOn(path, marker, shape), getComputedStyle(shape).fill)];
    });
    return [...triangles, ...markers].filter(({ side }) => side >= SEEN.side);
  };

  const jointsOf = (wire) => all(":scope > .joint", wire).filter((joint) => isPainted(joint, "fill") || isPainted(joint, "stroke")).map((joint) => {
    const { l, r, t, b } = rectOf(joint);
    return [(l + r) / 2, (t + b) / 2];
  });

  const names = new Map([...map.items].map(([key, element]) => [element, key]));
  const nameOf = (element) => {
    let at = element;
    while (at && !names.has(at)) at = at.parentElement;
    return at ? names.get(at) : "?";
  };
  const lines = all(".netmap-svg .wire").flatMap((wire) => {
    const key = nameOf(wire);
    const join = wire.classList.contains("netmap-join");
    const role = join ? "join" : wire.closest(".group-line") ? "listeners" : wire.closest(".netmap-branch") ? "branch" : "node";
    const name = join ? `join ${wire.dataset.join}-${key.replace("node ", "")}` : key.startsWith("line ") || role === "branch" ? key : `line of ${key.replace(/^box /, "")}`;
    const crowd = crowdOf(wire);
    const view = crowd && rectOf(crowd);
    const [link, flow] = [".link", ".flow"].map((part) => all(`:scope > ${part}[d]`, wire).find((path) => isPainted(path, "stroke")));
    const drawn = [link, flow].filter(Boolean);
    const heads = headsOf(wire, drawn);
    const joints = jointsOf(wire);
    // The dashes lie on their line. Where they don't, that is a second line, and is reported as one.
    const apart = link && flow && link.getAttribute("d") !== flow.getAttribute("d");
    return (apart ? [[link], [flow]] : [drawn]).filter((paths) => paths.length).map((paths, index) => {
      const top = paths.at(-1);
      const lit = top === flow;
      const style = getComputedStyle(top);
      const points = corners(top);
      return {
        name: index ? `${name} (its dashes)` : name, role, tree: role === "listeners" ? key.split(" ").slice(0, 3).join(" ") : "",
        merges: wire.classList.contains("merges"), hub: wire.closest(".netmap-band").dataset.band || "", points, lit, color: style.stroke,
        under: lit && paths[0] !== flow ? getComputedStyle(paths[0]).stroke : "",
        moving: style.animationName !== "none", way: lit ? points : [],
        heads: index || !apart ? heads : [], joints: index || !apart ? joints : [],
        pieces: points.slice(1).map((point, at) => clip([points[at], point], view)).filter(Boolean),
      };
    });
  }).filter(({ pieces }) => pieces.length);

  const plates = (selector, name) => all(selector).map((element) => {
    const plate = element.querySelector(":scope > .plate");
    return { name: name(element), rect: rectOf(plate), edge: getComputedStyle(plate).stroke };
  });
  const boxes = plates(".netmap-box:not(.alone)", (element) => element.dataset.box);
  const cards = all(".netmap-cards > :is(.rcard, .bcard, .hub-box):not([data-sample])");
  const hubs = cards.filter((card) => card.matches(".hub-box")).map((card) => ({ name: card.dataset.id, rect: rectOf(card), words: card.textContent }));
  const pills = all(".netmap-pill").map((pill) => {
    const plate = pill.querySelector(":scope > .plate");
    const rect = rectOf(plate);
    const crowd = crowdOf(pill);
    const view = crowd && rectOf(crowd);
    // Which box it is in, by where it is; the scrolling part of one is within its frame.
    const { l, t } = view || rect;
    const box = boxes.find((item) => l >= item.rect.l && l <= item.rect.r && t >= item.rect.t && t <= item.rect.b)?.name || "";
    const whole = !view || (rect.t >= view.t - 0.5 && rect.b <= view.b + 0.5);
    return {
      id: pill.dataset.id, hub: box.split(":")[0] || pill.closest(".netmap-band").dataset.band || "", box,
      talking: pill.classList.contains("talker"), edge: getComputedStyle(plate).stroke, rect,
      shows: whole ? "whole" : rect.b <= view.t + 0.5 || rect.t >= view.b - 0.5 ? "none" : "part",
      view,
    };
  });
  const chips = plates(".netmap-more", (element) => element.dataset.of);
  for (const pill of pills) {
    const beside = chips.filter(({ name, rect }) => name === pill.id && rect.t < pill.rect.b && rect.b > pill.rect.t && rect.r > pill.rect.l && rect.l < pill.rect.r + 9);
    pill.reach = { ...pill.rect, r: Math.max(pill.rect.r, ...beside.map(({ rect }) => rect.r)) };
  }
  const nodes = cards.filter((card) => !card.matches(".hub-box")).map((card) => ({
    id: card.dataset.id, hub: card.dataset.band || "", box: "", talking: card.classList.contains("talker"),
    edge: getComputedStyle(card).borderTopColor, rect: rectOf(card), reach: rectOf(card), shows: "whole", view: null,
  }));
  return {
    lines, boxes, hubs, chips, branches: plates(".netmap-branch", (element) => element.dataset.of), nodes: [...nodes, ...pills],
    stage: rectOf(stage), colors, phone: map.phone,
  };
}
