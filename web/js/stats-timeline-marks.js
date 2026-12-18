// Fork feature (stats redesign, arakasi1/sm-elite#235): no-reply and kerchunk marks on a hub's activity timeline
// (js/stats-timeline.js), from the reply's ``moments``. A no-reply (a key-up nobody answered) is a hollow dot, shown to
// everyone; a kerchunk is a faint tick, drawn only with the legend's "Show kerchunks" switch, which the browser
// remembers. Neither is drawn while hidden, so the pointer and the arrow keys never land on one nobody can see.
// Marks sit over the blocks and win the pointer over them (priority 2). Before ``detail_from`` nothing was kept, and
// the legend says so.
//
// Loaded after stats-timeline.js; css/stats-timeline-marks.css styles it.

const STATS_TIMELINE_KERCHUNKS = "smelite-stats-kerchunks";

STATS_TIMELINE_LAYERS.marks.push(statsTimelineMarks);
STATS_TIMELINE_LEGEND.push(statsTimelineMarksLegend);

function statsTimelineKerchunks() {
  return localStorage.getItem(STATS_TIMELINE_KERCHUNKS) === "yes";
}

function statsTimelineMarks(id, data, frame) {
  const kerchunks = statsTimelineKerchunks();
  // Within the block's height, never under 8 px across.
  const radius = Math.max(4, Math.min(5, frame.bar / 2 - 1));
  for (const moment of data.moments?.[id] || []) {
    const kerchunk = moment.kind === "kerchunk";
    if (kerchunk && !kerchunks) continue;
    const row = frame.row(moment.at.slice(0, 10));
    if (row < 0) continue;
    const at = statsTimelineSeconds(moment.at);
    const top = frame.y(row);
    const mark = kerchunk
      ? statsTimelineSvg("line", { x1: frame.x(at), x2: frame.x(at), y1: String(top + 1), y2: String(top + frame.pitch - 1),
        class: "stats-tl-kerchunk" })
      : statsTimelineSvg("circle", { cx: frame.x(at), cy: String(top + frame.pitch / 2), r: String(radius),
        class: "stats-tl-no-reply" });
    frame.layers.marks.append(mark);
    const kind = kerchunk ? "Kerchunk" : "No reply";
    const clock = statsPageClock(moment.at);
    const day = statsPageFormat(moment.at.slice(0, 10), { weekday: "short", day: "numeric", month: "short" });
    const from = `from ${nodeName(moment.node)}`;
    frame.item({
      element: mark, row, from: at, to: at, priority: 2, hit: kerchunk ? 2 : radius,
      label: `${kind}, ${clock}, ${day}, ${from}`,
      tip: [kind, `${clock}, ${day}`, from],
    });
  }
}

// The key to the dots, the kerchunks switch and, for a period reaching back before them, from when marks were kept.
function statsTimelineMarksLegend(id, data) {
  if (!data.moments) return null;
  const items = [];
  const key = statsPageEl("span", "stats-tl-key");
  key.title = "A key-up nobody answered within the quiet time";
  const dot = statsTimelineSvg("svg", { width: "12", height: "12", "aria-hidden": "true" });
  dot.append(statsTimelineSvg("circle", { cx: "6", cy: "6", r: "4", class: "stats-tl-no-reply" }));
  key.append(dot, "No reply");
  items.push(key);
  const toggle = statsPageEl("label", "check stats-tl-key");
  toggle.title = "A key-up shorter than the kerchunk time: someone checking the repeater";
  const box = Object.assign(document.createElement("input"), { type: "checkbox", checked: statsTimelineKerchunks() });
  box.dataset.hub = id;
  box.addEventListener("change", () => {
    localStorage.setItem(STATS_TIMELINE_KERCHUNKS, box.checked ? "yes" : "no");
    renderStatsPage(data);
    // The page was drawn again: back to this hub's switch.
    $("stats-body").querySelector(`.stats-tl-legend input[data-hub="${id}"]`)?.focus({ preventScroll: true });
  });
  const tick = statsTimelineSvg("svg", { width: "6", height: "12", "aria-hidden": "true" });
  tick.append(statsTimelineSvg("line", { x1: "3", x2: "3", y1: "1", y2: "11", class: "stats-tl-kerchunk" }));
  toggle.append(box, tick, "Show kerchunks");
  items.push(toggle);
  if (data.moments_cut) {
    items.push(statsPageEl("span", "stats-tl-before", "Too many marks to draw them all: the oldest are left out"));
  }
  if (data.detail_from && data.start < data.detail_from) {
    const year = data.detail_from.slice(0, 4) !== data.today.slice(0, 4) ? { year: "numeric" } : {};
    const since = statsPageFormat(data.detail_from, { day: "numeric", month: "short", ...year });
    const note = statsPageEl("span", "stats-tl-before", `No detail before ${since}`);
    note.title = "No-replies and kerchunks were not kept before then, so days before it have no marks";
    items.push(note);
  }
  return items;
}
