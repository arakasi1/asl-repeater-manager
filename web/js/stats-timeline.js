// Fork feature (stats redesign, arakasi1/sm-elite#234): a hub's activity timeline on the Stats page, for a day, a
// week or a month. One row per day from midnight to midnight on the site's clock, each QSO a block where it started
// and as long as it ran. A QSO that runs past midnight stays on the row of the day it started: every hub's rows then
// reach a little past midnight (at most STATS_TIMELINE.spill hours), and a longer one is cut there, its tip saying
// when it ended. Days still to come are hatched.
//
// One SVG per hub, drawn in layers, back to front: bands, blocks, marks, names. Each layer is a list of builders
// (STATS_TIMELINE_LAYERS); a builder draws into frame.layers[name] and hands each thing it drew to frame.item, which
// gives it the shared tip and a place in the keyboard order. The blocks are this file's; no-reply and kerchunk marks
// (#235) and scheduled-link bands and their names (#239) are pushed in by their own tickets.
//
// x is in percent of the SVG's width, so the 24 hours always fit, on a phone too, and nothing needs measuring before
// the card is on the page. A thin month row can't give each short QSO a target of its own, so the pointer picks the
// nearest thing in its row, and a tap does the same. The keyboard has one Tab stop per timeline; the arrows go from
// one thing to the next (left and right in time, up and down a day).
//
// Loaded after statspage.js and before app.js; uses statsPage* helpers, lengthLabel and $ only when called.
// css/stats-timeline.css styles it.

const STATS_TIMELINE = {
  // Row pitch and block height in px, by period: a day is one tall row, a month about 30 thin ones.
  rows: { day: [40, 24], week: [24, 16], month: [15, 10] },
  axis: 20, // px above the rows for the hour labels
  spill: 3, // hours past midnight a row may reach for a QSO that ran on
  reach: 12, // px from the pointer that still finds a thing in its row
};

const STATS_TIMELINE_SVG = "http://www.w3.org/2000/svg";

// The layers back to front, each a list of builders (id, data, frame) that draw into frame.layers[name].
const STATS_TIMELINE_LAYERS = { bands: [], blocks: [statsTimelineBlocks], marks: [], names: [] };
// Fork feature (stats redesign, arakasi1/sm-elite#235): the legend under the caption, from builders (id, data, frame)
// that each give an element, a list of them, or null; run after the layers are drawn.
const STATS_TIMELINE_LEGEND = [];

function statsTimelineSvg(tag, attrs = {}) {
  const node = document.createElementNS(STATS_TIMELINE_SVG, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  return node;
}

// Seconds after the site's midnight, from a stamp like "2026-12-07T19:45:00-07:00": its own clock, never the browser's.
function statsTimelineSeconds(stamp) {
  const [hours, minutes, seconds] = stamp.slice(11, 19).split(":").map(Number);
  return hours * 3600 + minutes * 60 + seconds;
}

// "6 AM" or "06", as the browser writes an hour.
function statsTimelineHour(hour) {
  return new Date(Date.UTC(2000, 0, 1, hour % 24)).toLocaleTimeString([], { timeZone: "UTC", hour: "numeric" });
}

function statsTimelineDayLabel(day, period) {
  if (period === "month") return String(Number(day.slice(8)));
  // "Mon 7", whichever way round the browser would put them.
  return `${statsPageFormat(day, { weekday: "short" })} ${Number(day.slice(8))}`;
}

// The hub card's timeline: its figure, or null for a year.
function statsTimeline(id, data) {
  if (!STATS_TIMELINE.rows[data.period]) return null;
  statsTimelineHide(); // its thing is about to go
  const qsos = data.qso_list?.[id] || [];
  const days = statsPageBuckets(data);
  // How far past midnight the latest QSO of any day on any hub ran, in whole hours, up to the spill: every hub's
  // timeline on one axis, so their hours line up.
  const every = Object.values(data.qso_list || {}).flat();
  // A reduce, not a spread: a month can hold tens of thousands of QSOs.
  const over = every.reduce((most, qso) => Math.max(most, statsTimelineEnd(qso, data.timezone).to - 86400), 0);
  const spill = Math.min(STATS_TIMELINE.spill, Math.ceil(over / 3600));
  const [pitch, bar] = STATS_TIMELINE.rows[data.period];
  const frame = {
    id, days, pitch, bar, spill,
    hours: 24 + spill,
    top: STATS_TIMELINE.axis,
    layers: {},
    items: [],
    row: (day) => days.indexOf(day),
    y: (row) => STATS_TIMELINE.axis + row * pitch,
    // Seconds after a row's midnight as a percentage of the width.
    x: (seconds) => `${(Math.max(0, Math.min(seconds, (24 + spill) * 3600)) / ((24 + spill) * 36)).toFixed(3)}%`,
    item: (thing) => statsTimelineAdd(frame, thing),
  };
  const height = frame.y(days.length);
  const svg = statsTimelineSvg("svg", { class: "stats-tl-plot", width: "100%", height: String(height) });
  svg.setAttribute("role", "group");
  frame.svg = svg;
  statsTimelineGrid(frame, data, svg);
  for (const [name, builders] of Object.entries(STATS_TIMELINE_LAYERS)) {
    const layer = statsTimelineSvg("g", { class: `stats-tl-${name}` });
    frame.layers[name] = layer;
    svg.append(layer);
    for (const build of builders) build(id, data, frame);
  }
  const plot = statsPageEl("div", "stats-tl");
  frame.items.sort((a, b) => a.row - b.row || a.from - b.from);
  statsTimelineWire(plot, frame.items, (event) => statsTimelineAt(frame, event), statsTimelineNext);
  const figure = statsPageEl("figure", "stats-chart stats-timeline");
  const caption = data.period === "day" ? "QSOs through the day" : "QSOs by time of day";
  figure.append(statsPageEl("figcaption", "", caption));
  const legend = STATS_TIMELINE_LEGEND.flatMap((build) => build(id, data, frame) || []);
  if (legend.length) {
    const line = statsPageEl("div", "stats-tl-legend");
    line.append(...legend);
    figure.append(line);
  }
  svg.setAttribute("aria-label", `${caption}: ${qsos.length === 1 ? "1 QSO" : `${statsPageCount(qsos.length)} QSOs`}`
    + `${frame.items.length ? ". Arrow keys go from one to the next" : ""}`);
  const labels = statsPageEl("div", "stats-tl-days");
  labels.setAttribute("aria-hidden", "true");
  labels.style.paddingTop = `${frame.top}px`;
  for (const day of days) {
    const label = statsPageEl("span", day > data.today ? "stats-tl-later" : "", statsTimelineDayLabel(day, data.period));
    label.style.height = `${pitch}px`;
    labels.append(label);
  }
  plot.append(labels, svg);
  figure.append(plot);
  // Without it, the oldest days the cap left out would read as days nobody talked.
  if (data.qso_list_cut) {
    figure.append(statsPageEl("p", "hint", "This period had too many QSOs to draw them all: the oldest are left out."));
  }
  return figure;
}

// The rows, hour lines and labels; a day still to come is hatched, and the hours past midnight are shaded.
function statsTimelineGrid(frame, data, svg) {
  const { id, days, pitch, spill } = frame;
  const hatch = `stats-tl-hatch-${id}`;
  const defs = statsTimelineSvg("defs");
  const pattern = statsTimelineSvg("pattern", { id: hatch, width: "6", height: "6", patternUnits: "userSpaceOnUse",
    patternTransform: "rotate(45)" });
  pattern.append(statsTimelineSvg("line", { x1: "0", y1: "0", x2: "0", y2: "6", class: "stats-tl-hatch" }));
  defs.append(pattern);
  const grid = statsTimelineSvg("g", { class: "stats-tl-grid", "aria-hidden": "true" });
  days.forEach((day, row) => {
    const y = frame.y(row) + (pitch - frame.bar) / 2 - 1;
    const track = statsTimelineSvg("rect", { x: "0", y: String(y), width: frame.x(86400), height: String(frame.bar + 2),
      class: "stats-tl-row" });
    if (day > data.today) track.style.fill = `url(#${hatch})`; // over the class's track
    grid.append(track);
    // A month's weeks start on Mondays: a line above each reads them apart.
    if (data.period === "month" && row && statsPageDate(day).getUTCDay() === 1) {
      grid.append(statsTimelineSvg("line", { x1: "0", x2: "100%", y1: String(frame.y(row)), y2: String(frame.y(row)),
        class: "stats-tl-week" }));
    }
  });
  if (spill) {
    grid.append(statsTimelineSvg("rect", { x: frame.x(86400), y: String(frame.top), width: frame.x(spill * 3600),
      height: String(frame.y(days.length) - frame.top), class: "stats-tl-spill" }));
  }
  for (let hour = 0; hour <= 24 + spill; hour += 3) {
    const x = frame.x(hour * 3600);
    grid.append(statsTimelineSvg("line", { x1: x, x2: x, y1: String(frame.top - 4), y2: String(frame.y(days.length)),
      class: hour % 24 ? "stats-tl-hour" : "stats-tl-midnight" }));
    // Every 6 hours always; the hours between them where there is room (stats-timeline.css).
    if (hour > 24) continue;
    const text = statsTimelineSvg("text", { x, y: String(frame.top - 7),
      class: hour % 6 ? "stats-tl-label stats-tl-minor" : "stats-tl-label" });
    text.setAttribute("text-anchor", hour === 0 ? "start" : hour === 24 && !spill ? "end" : "middle");
    text.textContent = hour === 12 ? "Noon" : statsTimelineHour(hour);
    grid.append(text);
  }
  svg.append(defs, grid);
}

// Each QSO, a block on the row of the day it started, out to its end.
function statsTimelineBlocks(id, data, frame) {
  for (const qso of data.qso_list?.[id] || []) {
    const row = frame.row(qso.started.slice(0, 10));
    if (row < 0) continue;
    const from = statsTimelineSeconds(qso.started);
    const end = statsTimelineEnd(qso, data.timezone);
    // When the clocks go back, one can end at a time the clock showed before it started.
    const to = Math.max(from, end.to);
    // Cut where the row ends; the tip has the whole of it. One with no width on the clock (that, or under a second)
    // is drawn up to a minute long, since a rect of no width isn't drawn at all.
    const drawn = to > from ? Math.min(to, frame.hours * 3600) : from + Math.min(Number(qso.seconds) || 1, 60);
    const block = statsTimelineSvg("rect", {
      x: frame.x(from), width: frame.x(drawn - from),
      y: String(frame.y(row) + (frame.pitch - frame.bar) / 2), height: String(frame.bar), rx: "2",
      class: "stats-tl-block",
    });
    frame.layers.blocks.append(block);
    const day = statsPageFormat(qso.started.slice(0, 10), { weekday: "short", day: "numeric", month: "short" });
    const span = statsTimelineSpan(qso.started, end.wall, qso.seconds);
    frame.item({
      element: block, row, from, to,
      label: `QSO, ${span}, ${day}, ${lengthLabel(qso.seconds)}`,
      tip: [lengthLabel(qso.seconds), span, day],
    });
  }
}

// "7:45 PM to 8:26 PM", "11:30 PM to 12:40 AM the next day", or "10:04 AM" for one inside a minute; ``ended`` is
// the site's clock without an offset (statsTimelineEnd). An hour's QSO the night the clocks go back ends at the clock
// time it started: its ``seconds`` tell it from a short one.
function statsTimelineSpan(started, ended, seconds) {
  const [begin, end] = [statsPageClock(started), statsPageClock(ended)];
  const later = ended.slice(0, 10) !== started.slice(0, 10) ? " the next day" : "";
  return begin === end && !later && Number(seconds) < 60 ? begin : `${begin} to ${end}${later}`;
}

// When a QSO ended on the site's clock, like "2026-11-01T01:10:00", and where that is on its row: ``to``, seconds
// after the midnight of the day it started. Worked out from the instant it started plus its length, in the site's
// zone, so one across a change of the clocks ends where the clock then stood, not an hour off. Kept per QSO, since
// the spill past midnight and the block both need it.
const statsTimelineEnds = new WeakMap();

function statsTimelineEnd(qso, zone) {
  let end = statsTimelineEnds.get(qso);
  if (!end) {
    const wall = statsTimelineWall(Date.parse(qso.started) + Number(qso.seconds) * 1000, qso.started, zone);
    const days = (statsPageDate(wall.slice(0, 10)) - statsPageDate(qso.started.slice(0, 10))) / 86400000;
    end = { wall, to: days * 86400 + statsTimelineSeconds(wall) };
    statsTimelineEnds.set(qso, end);
  }
  return end;
}

// The site's clock at ``instant`` (ms), as "YYYY-MM-DDTHH:MM:SS". The reply's ``timezone`` is a zone name like
// America/Denver; without one (a server-time abbreviation such as "MST" names no zone's rules), it goes by the
// offset of ``stamp``, a stamp from the same day.
function statsTimelineWall(instant, stamp, zone) {
  const format = statsTimelineFormat(zone);
  if (format) {
    const part = Object.fromEntries(format.formatToParts(instant).map(({ type, value }) => [type, value]));
    return `${part.year}-${part.month}-${part.day}T${part.hour}:${part.minute}:${part.second}`;
  }
  const offset = Date.parse(`${stamp.slice(0, 19)}Z`) - Date.parse(stamp);
  return new Date(instant + offset).toISOString().slice(0, 19);
}

const statsTimelineFormats = new Map();

function statsTimelineFormat(zone) {
  if (!statsTimelineFormats.has(zone)) {
    let format = null;
    if (zone && (zone.includes("/") || zone === "UTC")) {
      try {
        format = new Intl.DateTimeFormat("en-US", { timeZone: zone, hourCycle: "h23", year: "numeric",
          month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" });
      } catch {
        format = null; // a zone this browser doesn't know
      }
    }
    statsTimelineFormats.set(zone, format);
  }
  return statsTimelineFormats.get(zone);
}

// --- the shared tip and keyboard order ---------------------------------------------------------------------------

// A thing drawn on the timeline: ``element`` (an SVG element), ``row``, ``from`` and ``to`` (seconds after that row's
// midnight; the same for a mark), ``label`` (what a screen reader says), ``tip`` (lines, the first one strong) and
// ``priority`` (higher wins over a lower one the pointer is as near to: a mark over a block over a band), and for a
// mark, ``hit``: how many px from its time the pointer is on it (#235).
function statsTimelineAdd(frame, thing) {
  const item = { priority: 1, ...thing };
  statsTimelineItem(item, "stats-tl-item");
  frame.items.push(item);
  return item;
}

// Makes ``item.element`` a thing the tip and the keyboard reach, styled by ``className`` when it is on; the heatmap's
// cells and months too (js/stats-heatmap.js).
function statsTimelineItem(item, className) {
  item.element.classList.add(className);
  item.element.setAttribute("role", "img");
  item.element.setAttribute("aria-label", item.label);
  item.element.setAttribute("tabindex", "-1");
  return item;
}

// One tip for the whole page, inside the dialog: the dialog sits above everything else, a tip outside it would be under.
const statsTimelineTip = { box: null, item: null, kept: false };

function statsTimelineTipBox() {
  if (statsTimelineTip.box?.isConnected) return statsTimelineTip.box;
  const box = statsPageEl("div", "stats-tip");
  box.id = "stats-tip";
  box.setAttribute("role", "tooltip");
  box.hidden = true;
  $("stats-dialog").append(box);
  // A scroll (the keyboard's focus brings a day into view) moves its thing.
  $("stats-dialog").addEventListener("scroll", () => statsTimelinePlace(), { passive: true });
  statsTimelineTip.box = box;
  return box;
}

function statsTimelineShow(item, kept = false) {
  const tip = statsTimelineTip;
  const box = statsTimelineTipBox();
  if (tip.item && tip.item !== item) statsTimelineHide();
  Object.assign(tip, { item, kept });
  const [first, ...rest] = item.tip;
  box.replaceChildren(statsPageEl("strong", "", first), ...rest.map((line) => statsPageEl("div", "", line)));
  box.hidden = false;
  item.element.classList.add("on");
  item.element.setAttribute("aria-describedby", box.id);
  statsTimelinePlace();
}

function statsTimelinePlace() {
  const { box, item } = statsTimelineTip;
  if (!item) return;
  // Above the thing, or below it at the top of the window; inside the window across.
  const mark = item.element.getBoundingClientRect();
  const { width, height } = box.getBoundingClientRect();
  const left = Math.min(Math.max(8, mark.left + mark.width / 2 - width / 2), window.innerWidth - width - 8);
  const top = mark.top - height - 8 >= 8 ? mark.top - height - 8 : mark.bottom + 8;
  box.style.left = `${left}px`;
  box.style.top = `${top}px`;
}

function statsTimelineHide() {
  const tip = statsTimelineTip;
  if (!tip.item) return;
  tip.item.element.classList.remove("on");
  tip.item.element.removeAttribute("aria-describedby");
  Object.assign(tip, { item: null, kept: false });
  tip.box.hidden = true;
}

// The thing nearest the pointer in its row, within reach, or null.
function statsTimelineAt(frame, event) {
  const box = frame.svg.getBoundingClientRect();
  const row = Math.floor((event.clientY - box.top - frame.top) / frame.pitch);
  if (row < 0 || row >= frame.days.length || !box.width) return null;
  const perPixel = (frame.hours * 3600) / box.width;
  const at = (event.clientX - box.left) * perPixel;
  let best = null;
  let bestAway = 0;
  let bestOn = false;
  for (const item of frame.items) {
    if (item.row !== row) continue;
    const away = (at < item.from ? item.from - at : at > item.to ? at - item.to : 0) / perPixel;
    if (away > STATS_TIMELINE.reach) continue;
    // #235: what the pointer is on (within its ``hit``, for a mark) beats a mark only near it, so a block among
    // kerchunk ticks can still be pointed at. Never a band: the pointer is nearly always on one.
    const on = item.priority > 0 && away <= (item.hit || 0);
    if (!best || on > bestOn || (on === bestOn && (item.priority > best.priority
        || (item.priority === best.priority && away < bestAway)))) {
      best = item;
      bestAway = away;
      bestOn = on;
    }
  }
  return best;
}

// Hover, tap and keyboard for a chart's ``items`` (statsTimelineItem, in keyboard order), through the shared tip: the
// timeline's and the heatmap's (js/stats-heatmap.js). ``at(event)`` is the item a pointer event finds, null for none,
// or undefined to leave the tip as it is; ``next(items, index, key)`` is where a key goes from items[index], or null.
// The listeners go on ``host``, around the chart: Chrome gives an SVG with focus listeners a Tab stop of its own.
function statsTimelineWire(host, items, at, next) {
  if (!items.length) return;
  items[0].element.setAttribute("tabindex", "0");
  const tip = statsTimelineTip;
  host.addEventListener("pointermove", (event) => {
    if (event.pointerType === "touch" || tip.kept) return;
    const item = at(event);
    if (item) statsTimelineShow(item);
    else if (item === null && tip.item && items.includes(tip.item)) statsTimelineHide();
  });
  host.addEventListener("pointerleave", () => {
    if (!tip.kept && items.includes(tip.item)) statsTimelineHide();
  });
  // A click or a tap keeps the tip open until the next one, here or anywhere else.
  host.addEventListener("click", (event) => {
    const item = at(event);
    if (!item || (tip.kept && tip.item === item)) {
      statsTimelineHide();
      return;
    }
    event.stopPropagation();
    statsTimelineShow(item, true);
  });
  host.addEventListener("focusin", (event) => {
    const item = items.find((found) => found.element === event.target);
    if (item && event.target.matches(":focus-visible")) statsTimelineShow(item);
  });
  host.addEventListener("focusout", () => {
    if (!tip.kept && items.includes(tip.item)) statsTimelineHide();
  });
  host.addEventListener("keydown", (event) => {
    const index = items.findIndex((item) => item.element === event.target);
    if (index < 0) return;
    if (event.key === "Escape" && tip.item) {
      // The tip, not the dialog.
      event.preventDefault();
      statsTimelineHide();
      return;
    }
    const to = next(items, index, event.key);
    if (to === null) return;
    event.preventDefault();
    items[index].element.setAttribute("tabindex", "-1");
    items[to].element.setAttribute("tabindex", "0");
    items[to].element.focus();
    statsTimelineShow(items[to]);
  });
}

// Where an arrow key goes from items[index]: along the time for left and right, to the nearest thing in the day above or
// below for up and down; null for any other key, or past either end.
function statsTimelineNext(items, index, key) {
  const here = items[index];
  if (key === "ArrowRight") return index + 1 < items.length ? index + 1 : null;
  if (key === "ArrowLeft") return index > 0 ? index - 1 : null;
  if (key === "Home") return 0;
  if (key === "End") return items.length - 1;
  if (key !== "ArrowUp" && key !== "ArrowDown") return null;
  const step = key === "ArrowDown" ? 1 : -1;
  const rows = items.map((item) => item.row).filter((row) => (row - here.row) * step > 0);
  if (!rows.length) return null;
  const row = step > 0 ? Math.min(...rows) : Math.max(...rows);
  let best = null;
  items.forEach((item, found) => {
    if (item.row !== row) return;
    if (best === null || Math.abs(item.from - here.from) < Math.abs(items[best].from - here.from)) best = found;
  });
  return best;
}

// A click or tap anywhere outside a timeline closes a kept tip.
document.addEventListener("click", (event) => {
  if (statsTimelineTip.kept && !event.target.closest?.(".stats-tip")) statsTimelineHide();
});
