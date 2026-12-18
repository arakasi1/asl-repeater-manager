// Fork feature (stats redesign, arakasi1/sm-elite#239): the scheduled links' runs as pale bands on a hub's timeline
// (js/stats-timeline.js), from when the link came up to when it was dropped, so a reader sees whether a net filled
// its window. Only logged-in users are sent the runs, so nobody else gets a band.
//
// A run is on the timeline of each of its two nodes that has one: the hub that linked out, the hub a repeater or a
// partner hub was linked into, or both hubs when it joined two of them (docs/scheduled-links.md). A repeater's run to
// an outside node is on no hub's timeline. A run is drawn on every day it covers, past midnight included.
//
// A net made of several links (the same name, at the same time) is one band. The bands sit behind the QSO blocks, so
// a QSO or mark in a band also names it in its tip: the pointer finds those first. The names are in a layer of their
// own above everything, placed where they cover nothing.
//
// Loaded after stats-timeline.js, whose layers it adds to.

STATS_TIMELINE_LAYERS.bands.push(statsBands);
STATS_TIMELINE_LAYERS.names.push(statsBandNames, statsBandTips);

// The runs on hub ``id``, with the runs of one name that overlap joined into one: {name, linked, dropped}.
function statsBandRuns(id, data) {
  const runs = (data.runs || []).filter((run) => run.node === id || run.target === id)
    .map((run) => ({ name: run.name, linked: run.linked, dropped: run.dropped }))
    .sort((a, b) => Date.parse(a.linked) - Date.parse(b.linked));
  const found = [];
  const last = new Map();
  for (const run of runs) {
    const before = last.get(run.name);
    if (before && Date.parse(run.linked) <= Date.parse(before.dropped)) {
      if (Date.parse(run.dropped) > Date.parse(before.dropped)) before.dropped = run.dropped;
      continue;
    }
    found.push(run);
    last.set(run.name, run);
  }
  return found;
}

// The parts of the runs on hub ``id``'s rows: {run, row, from, to, first}, from and to in seconds after the row's
// midnight. ``first`` is the earliest part of its run on this timeline.
function statsBandParts(id, data, frame) {
  const parts = [];
  for (const run of statsBandRuns(id, data)) {
    const [begin, end] = [run.linked.slice(0, 10), run.dropped.slice(0, 10)];
    let first = true;
    frame.days.forEach((day, row) => {
      if (day < begin || day > end) return;
      const from = day === begin ? statsTimelineSeconds(run.linked) : 0;
      // On to the end, also into the hours past midnight a row may reach.
      const days = (statsPageDate(end) - statsPageDate(day)) / 86400000;
      const to = Math.min(days * 86400 + statsTimelineSeconds(run.dropped), frame.hours * 3600);
      if (to <= from) return;
      parts.push({ run, row, from, to, first });
      first = false;
    });
  }
  return parts;
}

// "7:00 PM to 8:05 PM", or "Sun 11:00 PM to Mon 1:05 AM".
function statsBandSpan(run) {
  const day = (stamp) => statsPageFormat(stamp.slice(0, 10), { weekday: "short" });
  const [from, to] = [run.linked, run.dropped];
  if (from.slice(0, 10) === to.slice(0, 10)) return `${statsPageClock(from)} to ${statsPageClock(to)}`;
  return `${day(from)} ${statsPageClock(from)} to ${day(to)} ${statsPageClock(to)}`;
}

function statsBands(id, data, frame) {
  for (const { run, row, from, to } of statsBandParts(id, data, frame)) {
    const band = statsTimelineSvg("rect", {
      x: frame.x(from), width: frame.x(to - from), y: String(frame.y(row)), height: String(frame.pitch),
      class: "stats-tl-band",
    });
    frame.layers.bands.append(band);
    const day = statsPageFormat(frame.days[row], { weekday: "short", day: "numeric", month: "short" });
    const span = `Linked ${statsBandSpan(run)}`;
    frame.item({
      element: band, row, from, to, priority: 0,
      label: `Scheduled link ${run.name}, ${span}, ${day}`,
      tip: [run.name, span, day],
    });
  }
}

// "During Tuesday Net, linked 6:58 PM to 8:06 PM" in the tip of each QSO or mark in a band, which the pointer finds
// before the band. Runs after the blocks and marks are drawn.
function statsBandTips(id, data, frame) {
  for (const { run, row, from, to } of statsBandParts(id, data, frame)) {
    const line = `During ${run.name}, linked ${statsBandSpan(run)}`;
    for (const item of frame.items) {
      if (item.row !== row || !item.priority || item.to < from || item.from > to || item.tip.includes(line)) continue;
      item.tip.push(line);
      item.label = `${item.label}, ${line}`;
      item.element.setAttribute("aria-label", item.label);
    }
  }
}

// Each run's name, once, on the row where it starts on this timeline: in front of the band, inside it or after it,
// the first of those with room that covers no QSO or mark. With none, only the tips have it. That depends on the
// width in pixels, so it is placed once the timeline is on the page, and again as that changes.
function statsBandNames(id, data, frame) {
  const names = [];
  for (const { run, row, from, to, first } of statsBandParts(id, data, frame)) {
    if (!first) continue;
    const text = statsTimelineSvg("text", { y: String(frame.y(row) + frame.pitch / 2), "dominant-baseline": "central",
      class: "stats-tl-name", "aria-hidden": "true" });
    text.textContent = run.name;
    frame.layers.names.append(text);
    names.push({ text, row, from, to });
  }
  if (!names.length) return;
  const watch = new ResizeObserver(([entry]) => {
    if (!frame.svg.isConnected) {
      watch.disconnect(); // the page was drawn again
      return;
    }
    const width = entry.contentRect.width;
    if (!width) return; // the dialog is closed
    const perSecond = width / (frame.hours * 3600);
    for (const { text, row, from, to } of names) {
      const room = text.getComputedTextLength() + 6;
      const [start, end] = [from * perSecond, to * perSecond];
      // The left edges with room for the name; the first that is clear of the QSOs and marks on its row.
      const left = [[start >= room, start - room], [end - start >= room, start], [width - end >= room, end]]
        .filter(([fits]) => fits).map(([, edge]) => edge)
        .find((edge) => frame.items.every((item) => item.row !== row || !item.priority
          || item.to * perSecond < edge + 1 || item.from * perSecond > edge + room - 1));
      if (left === undefined) {
        text.setAttribute("visibility", "hidden");
        continue;
      }
      text.removeAttribute("visibility");
      text.setAttribute("x", String(left + 3));
    }
  });
  watch.observe(frame.svg);
}
