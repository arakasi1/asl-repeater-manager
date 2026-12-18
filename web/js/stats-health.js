// Fork feature (stats redesign, arakasi1/sm-elite#233): the Stats page's Repeater health section, folded closed, for
// looking after the system. One table: each hub's own key-ups and kerchunks (what it heard directly) and its no-replies,
// each repeater's key-ups, kerchunks, RX time, TX time, no-replies and key-ups by day, each bridge's TX time. Then
// sessions by class, one bar per hub. Compare puts statsPageChange's arrow on each figure.
//
// Loaded after statspage.js; uses its helpers (statsPageEl, statsPageGroups, statsPageChange, statsPageCount,
// statsPageBuckets, statsPageBucketLabel, statsPageClassList, statsPageFold) and app.js's globals only when called.

// The table's rows by kind, from the nodes' roles (statsPageGroups). A site without roles has only nodes, which get a
// repeater's row.
function statsHealthKinds(data) {
  const { hubs, repeaters, bridges, others } = statsPageGroups(data);
  return { hub: hubs, repeater: repeaters, bridge: bridges, node: others.filter((id) => !bridges.includes(id)) };
}

function statsPageHealth(data) {
  const { ids, hubs } = statsPageGroups(data);
  if (!ids.length) return null;
  const fold = statsPageFold("health", "Repeater health");
  // Scrolls sideways rather than widen the dialog where the columns don't fit and the phone layout hasn't begun.
  const scroll = statsPageEl("div", "stats-health-scroll");
  scroll.append(statsHealthTable(data));
  fold.append(scroll);
  if (hubs.length) fold.append(statsHealthClasses(hubs, data));
  return fold;
}

// --- the table ---------------------------------------------------------------

// [key, label, hover, kinds that have it]: a cell of any other kind stays empty.
function statsHealthColumns(data) {
  const linked = Boolean(state.boot?.network);
  const unit = data.by === "month" ? "month" : "day";
  const columns = [
    ["keyups", "Key-ups", "Key-ups on the node's own receiver, kerchunks left out. A hub's are the ones it heard "
      + "directly, outside talkers included.", ["hub", "repeater", "node"]],
    ["kerchunks", "Kerchunks", "Transmissions too short to be a key-up: someone checking the repeater is up",
      ["hub", "repeater", "node"]],
    // Fork feature (TX time and RX time): a site with node roles says it the way hams do.
    ["talk_seconds", linked ? "RX time" : "Talk time", "How long the receiver was keyed by RF", ["repeater", "node"]],
    ["tx_seconds", linked ? "TX time" : "Air time", "How long the transmitter was on, network audio and IDs included",
      ["repeater", "node", "bridge"]],
  ];
  // Only hubs and repeaters on a site with roles have no-replies.
  if (statsHealthHas(data, "unanswered")) {
    // A site with repeaters and no hubs isn't sent the quiet time.
    const quiet = data.qso_quiet_seconds ? ` (${quietSpan(data.qso_quiet_seconds)})` : "";
    columns.push(["unanswered", "No reply", `A key-up nobody answered within the quiet time${quiet}, kerchunks left `
      + "out. In a hub, the hub counts them; a repeater has its own only while in no hub.", ["hub", "repeater"]]);
  }
  if (data.period !== "day") {
    columns.push(["spark", `Key-ups by ${unit}`, `Each ${unit}'s key-ups, on the node's own scale`, ["repeater", "node"]]);
  }
  return columns;
}

// Whether any node in the reply has ``metric``: absent, not zero, where a site can't count it.
function statsHealthHas(data, metric) {
  return Object.values(data.current.total).some((totals) => metric in totals);
}

// Rows by kind, each kind under its own heading on a site with roles.
const STATS_HEALTH_GROUPS = [["hub", "Hubs"], ["repeater", "Repeaters"], ["bridge", "Bridges"], ["node", "Other nodes"]];

function statsHealthTable(data) {
  const columns = statsHealthColumns(data);
  const kinds = statsHealthKinds(data);
  const table = statsPageEl("table", "stats-health");
  const head = table.createTHead().insertRow();
  head.append(statsPageEl("th", "", "Node"));
  for (const [, label, help] of columns) head.append(Object.assign(statsPageEl("th", "", label), { title: help }));
  const linked = Boolean(state.boot?.network);
  for (const [kind, title] of STATS_HEALTH_GROUPS) {
    const members = kinds[kind];
    if (!members.length) continue;
    const body = table.createTBody();
    if (linked) {
      const heading = body.insertRow();
      heading.className = "stats-health-group";
      const cell = Object.assign(statsPageEl("th", "", title), { colSpan: columns.length + 1, scope: "rowgroup" });
      heading.append(cell);
    }
    for (const id of members) body.append(statsHealthRow(id, kind, columns, data));
  }
  return table;
}

function statsHealthRow(id, kind, columns, data) {
  const row = document.createElement("tr");
  row.append(Object.assign(statsPageEl("th", "", nodeName(id)), { scope: "row" }));
  const now = data.current.total[id] || {};
  const before = data.previous.total[id] || {};
  for (const [key, label, , kinds] of columns) {
    const cell = row.insertCell();
    cell.dataset.label = label; // shown on a phone (stats-health.css)
    if (!kinds.includes(kind)) {
      cell.classList.add("stats-health-none");
      continue;
    }
    if (key === "spark") {
      const spark = statsHealthSpark(id, data);
      if (spark) cell.append(spark);
      continue;
    }
    if (key === "unanswered" && (now.unanswered === null || now.unanswered === undefined)) {
      // Fork feature (unanswered key-ups): every day with key-ups is from before they were counted.
      cell.append("—");
      cell.title = "Not counted: these days are from before no-replies were counted";
      continue;
    }
    const time = key.endsWith("_seconds");
    cell.append(statsPageEl("span", "stats-health-value", time ? lengthLabel(now[key]) : statsPageCount(now[key])));
    const change = statsPageChange(now[key], before[key]);
    if (change) cell.append(" ", change);
    const left = Number(data.current.unanswered_uncounted_days) || 0;
    if (key === "unanswered" && left) cell.title = `Leaves out ${plural(left, "day")} from before no-replies were counted`;
  }
  return row;
}

// --- key-ups by day ------------------------------------------------------------

const STATS_HEALTH_SVG = "http://www.w3.org/2000/svg";

function statsHealthSvg(tag, attrs = {}) {
  const node = document.createElementNS(STATS_HEALTH_SVG, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  return node;
}

// One small column per day (per month for a year) across the whole period, so a week ends in the same place every
// time; days still to come get nothing. On the node's own scale: it shows a drop-off, the table gives the numbers.
function statsHealthSpark(id, data) {
  const buckets = statsPageBuckets(data);
  if (buckets.length < 2) return null;
  const counted = new Map(data.current.periods.map((period) => [period.start, Number(period.nodes[id]?.keyups) || 0]));
  const top = Math.max(1, ...counted.values());
  const step = 6;
  const height = 20;
  const width = buckets.length * step - 2;
  const svg = statsHealthSvg("svg", {
    class: "stats-spark", viewBox: `0 0 ${width} ${height}`, preserveAspectRatio: "none", role: "img",
  });
  const filled = buckets.filter((day) => counted.has(day));
  // The baseline runs as far as the period has been counted, so a day with none reads as none, not as not yet.
  if (filled.length) {
    svg.append(statsHealthSvg("line", {
      class: "stats-spark-base", x1: 0, x2: filled.length * step - 2, y1: height - 0.5, y2: height - 0.5,
    }));
  }
  let busiest = null;
  buckets.forEach((day, index) => {
    if (!counted.has(day)) return;
    const value = counted.get(day);
    if (!busiest || value > busiest[1]) busiest = [day, value];
    if (!value) return;
    const tall = Math.max(1, (value / top) * (height - 1));
    const bar = statsHealthSvg("rect", { x: index * step, y: height - tall, width: step - 2, height: tall, rx: 1 });
    bar.append(statsHealthSvg("title"));
    bar.firstChild.textContent = `${statsPageBucketLabel(day, data)}: ${plural(value, "key-up")}`;
    svg.append(bar);
  });
  const unit = data.by === "month" ? "month" : "day";
  const most = busiest?.[1] ? `, the most ${plural(busiest[1], "key-up")} on ${statsPageBucketLabel(busiest[0], data)}`
    : ", none yet";
  svg.setAttribute("aria-label", `${nodeName(id)}: key-ups by ${unit}${most}`);
  return svg;
}

// --- sessions by class -----------------------------------------------------------

// One bar per hub, split by class in a fixed order, with each class's count named under it: the bar shows the split,
// the words carry it, so no class is told apart by its color alone.
function statsHealthClasses(hubs, data) {
  const wrap = statsPageEl("div", "stats-classes");
  const heading = statsPageEl("h4", "", "Sessions by class");
  heading.title = "Sessions on each hub, counted on the day each connected";
  wrap.append(heading);
  if (!data.talkers?.enabled) {
    wrap.append(statsPageEl("p", "hint", "Connection history is off on this dashboard, so there are no sessions to show."));
    return wrap;
  }
  const classes = statsPageClassList();
  let shown = 0;
  for (const id of hubs) {
    const now = data.current.total[id] || {};
    const counts = classes.map(([key]) => Number(now[`sessions_${key}`]) || 0);
    const total = counts.reduce((sum, count) => sum + count, 0);
    if (!total) continue;
    shown += 1;
    const item = statsPageEl("div", "stats-class-row");
    item.append(statsPageEl("span", "stats-class-name", nodeName(id)));
    const bar = statsPageEl("span", "stats-class-bar");
    bar.setAttribute("role", "img");
    const words = [];
    const keys = statsPageEl("span", "stats-class-keys");
    classes.forEach(([key, label], index) => {
      if (!counts[index]) return;
      const part = statsPageEl("span", `stats-class-part class-${key}`);
      part.style.flexGrow = String(counts[index]);
      part.title = `${label}: ${plural(counts[index], "session")}`;
      bar.append(part);
      const name = statsPageEl("span", "stats-key");
      name.append(statsPageEl("span", `stats-swatch class-${key}`), `${label} ${statsPageCount(counts[index])}`);
      keys.append(name);
      words.push(`${label} ${counts[index]}`);
    });
    bar.setAttribute("aria-label", `${nodeName(id)}: ${words.join(", ")}`);
    item.append(bar, statsPageEl("span", "stats-row-value", plural(total, "session")), keys);
    wrap.append(item);
  }
  if (!shown) wrap.append(statsPageEl("p", "hint", "No sessions connected to a hub in this period."));
  return wrap;
}
