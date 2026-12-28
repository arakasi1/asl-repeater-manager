// A layout as tools/map-check/rules.js takes a drawing, so the map check's rules hold for it too. It has no colors,
// arrowheads or joints, which only the page draws, and lines go all the way to what they are for.
//
// Besides what tools/map-check/drawing.js lists: a line of role "box" is that of a whole box, as on the section map, and
// `far` has the nodes in open branches, { name, of, rect }.

function layoutDrawing(layout, data, talk) {
  const talks = new Set(talk);
  const lines = [];
  const nodes = [];
  const boxes = [];
  const chips = [];
  const branches = [];
  const far = [];
  const addLine = (role, name, hub, points, more = {}) => {
    if (!points) return;
    const pieces = points.slice(1).map((point, index) => [points[index], point]).filter(([a, b]) => a[0] !== b[0] || a[1] !== b[1]);
    lines.push({ role, name, hub, tree: "", merges: false, points, pieces, heads: [], joints: [], ...more });
  };
  const addNode = (id, hub, box, at, plate, view) => {
    const rect = layoutRect(plate);
    const whole = !view || (rect.t >= view.t && rect.b <= view.b);
    const none = view && (rect.b <= view.t || rect.t >= view.b);
    nodes.push({ id, hub, box, talking: talks.has(id), rect, reach: layoutRect(at), shows: whole ? "whole" : none ? "none" : "part", view });
  };

  for (const [id, at] of layout.cards) {
    addNode(id, at.band, "", at, at, null);
    addLine("node", `line of ${id}`, at.band, at.line, { merges: Boolean(at.merges) });
  }
  for (const [id, at] of layout.rails) {
    addGroupLines(addLine, at, 0);
    for (const join of at.joins) addLine("join", `join ${join.to}-${id}`, id, join.line);
  }
  for (const [key, box] of layout.boxes) {
    const by = box.scroll?.by || 0;
    const view = box.scroll ? layoutRect(netmapCrowdView(box)) : null;
    if (!box.alone) boxes.push({ name: key, rect: layoutRect(box) });
    addLine(box.alone ? "node" : "box", `line of ${key}`, box.owner, box.line);
    addGroupLines(addLine, box, by);
    for (const name of box.pills) {
      const pill = layout.pills.get(name);
      const at = { ...pill, y: pill.y - by };
      const node = data.known.get(pill.id);
      addNode(pill.id, box.owner, box.alone ? "" : key, at, netmapMorePlate(node, at, data.branches), view);
      addLine("node", `line of ${name}`, box.owner, pill.line, { merges: Boolean(pill.merges) });
      if (data.branches.has(pill.id) || node.more) {
        const { x, width } = netmapMoreSpot(at);
        chips.push({ name: pill.id, rect: layoutRect({ x: at.x + x, y: at.y, width, height: netmapChipRow(at) }) });
      }
    }
  }
  for (const [key, at] of layout.branches) {
    // On a phone with cards it is among the pills of its box, and scrolls with them.
    const box = layout.boxes.get(layout.pills.get(key)?.box);
    const by = (box?.sided && box.scroll?.by) || 0;
    const up = (item) => layoutRect({ ...item, y: item.y - by });
    branches.push({ name: key.split("|").at(-1), key, rect: up(at) });
    addLine("branch", `branch ${key}`, at.band, at.line?.map(([x, y]) => [x, y - by]));
    for (const name of at.nodes) far.push({ name: name.split("|").at(-1), of: key, rect: up(layout.far.get(name)) });
  }
  const hubs = [...layout.rails].map(([name, at]) => ({ name, rect: layoutRect(at), words: at.hidden.map(({ kind, ids }) => `${ids.length} ${kind}`).join(", ") }));
  return { lines, nodes, boxes, hubs, chips, branches, far, stage: layoutRect({ x: 0, y: 0, ...layout }), phone: Boolean(layout.phone), colors: {} };
}

// The pieces of the listeners' line that show, of a hub's or of a box's scrolled `by`.
function addGroupLines(addLine, at, by) {
  for (const { key, hub, line, cut, inside, down = 0 } of at.lines || []) {
    if (!cut) addLine("listeners", key, hub, line.map(([x, y]) => [x, y + down - (inside ? by : 0)]), { tree: key.split(" ").slice(0, 3).join(" ") });
  }
}

function layoutRect({ x, y, width, height }) {
  return { l: x, r: x + width, t: y, b: y + height };
}
