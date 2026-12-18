// Fork feature (stats redesign, arakasi1/sm-elite#237): a year on the Stats page. Each hub card shows when its QSOs
// happen, a heatmap of QSO minutes with the weekdays down and the site clock's hours across, and beside it its QSOs
// and its talk time by month, two charts since the two are on different scales. The server works out the minutes
// (smelite/stats_activity.py), splitting a QSO across the hours and midnights it runs over. Also the summary line's
// busiest time ("busiest Tuesday evening"), for every period.
//
// The heatmap is one hue, the accent, from faint to full; an hour with no QSO is an empty outline, so "none" never
// reads as "a little". Each hub's is on its own scale (statsHeatmapTop), since it shows when that hub talks; the monthly
// bars share one scale across the hubs, as the old columns did. Hover, a tap or the keyboard (one Tab stop per chart,
// then the arrows) gives the figure in the timeline's shared tip, wired as the timeline is (statsTimelineWire).
//
// Loaded after stats-timeline.js and before app.js; uses statsPage* and statsTimeline* helpers, lengthLabel and $ only
// when called. css/stats-heatmap.css styles it.

const STATS_HEATMAP_PARTS = {
  // [with a weekday, for a single day]
  night: ["early %s", "after midnight"],
  morning: ["%s morning", "in the morning"],
  afternoon: ["%s afternoon", "in the afternoon"],
  evening: ["%s evening", "in the evening"],
};
// A nonzero hour is never fainter than this, in percent of the accent, so a minute still shows.
const STATS_HEATMAP_FLOOR = 15;
// With at least this many hours that had QSOs, the shading is full from the busiest twentieth of them up, so a weekly
// net's one hour doesn't leave the rest all the same faint shade; the tip has every hour's own minutes.
const STATS_HEATMAP_SPREAD = 20;

STATS_PAGE_SUMMARY.push(statsPageSummaryBusiest);

// "Monday" for 0 (Python's weekday(), Monday first). 1 January 2024 was a Monday.
function statsHeatmapWeekday(weekday, style = "long") {
  return statsPageFormat(`2024-01-0${weekday + 1}`, { weekday: style });
}

// "busiest Tuesday evening": the weekday and part of the day with the most QSO minutes over the hubs.
function statsPageSummaryBusiest(data) {
  const busiest = data.summary?.busiest;
  if (!busiest) return null;
  const [withDay, alone] = STATS_HEATMAP_PARTS[busiest.part] || [];
  if (!withDay) return null;
  const words = data.period === "day" ? alone : withDay.replace("%s", statsHeatmapWeekday(busiest.weekday));
  const item = statsPageEl("span", "stats-summary-item stats-summary-busiest");
  item.title = "The weekday and part of the day with the most minutes of QSOs, over all the hubs, on the site's clock: "
    + "night is midnight to 6 AM, morning 6 AM to noon, afternoon noon to 6 PM, evening 6 PM to midnight";
  item.append("busiest ", statsPageEl("strong", "", words));
  return item;
}

// A hub card's activity for a year: its heatmap, and its QSOs and talk time by month.
function statsHeatmapYear(id, data) {
  statsTimelineHide(); // its thing is about to go
  const hubs = statsPageGroups(data).hubs;
  const wrap = statsPageEl("div", "stats-year");
  const months = statsPageEl("div", "stats-year-months");
  months.append(
    statsHeatmapMonths("QSOs by month", id, data, "qsos", statsPageTop(hubs, data, "qsos"),
      (value) => `${statsPageCount(value)} ${Number(value) === 1 ? "QSO" : "QSOs"}`),
    statsHeatmapMonths("Talk time by month", id, data, "transmission_seconds",
      statsPageTop(hubs, data, "transmission_seconds"), (value) => lengthLabel(value)),
  );
  wrap.append(statsHeatmapGrid(id, data), months);
  return wrap;
}

// Weekdays down, hours across, each hour shaded by its QSO minutes.
function statsHeatmapGrid(id, data) {
  const minutes = data.heatmap?.[id] || [];
  const top = statsHeatmapTop(minutes);
  const figure = statsPageEl("figure", "stats-chart stats-heatmap");
  const caption = "QSO minutes by weekday and hour";
  figure.append(statsPageEl("figcaption", "", caption));
  const grid = statsPageEl("div", "stats-hm");
  grid.setAttribute("role", "group");
  grid.setAttribute("aria-label", `${caption}. Arrow keys go from one hour to the next`);
  grid.append(statsPageEl("span", "stats-hm-corner"));
  for (let hour = 0; hour < 24; hour += 1) {
    // Every 6 hours always; every 3 where there is room (stats-heatmap.css).
    const text = hour % 3 ? "" : hour === 12 ? "Noon" : statsTimelineHour(hour);
    const label = statsPageEl("span", hour % 6 ? "stats-hm-hour stats-hm-minor" : "stats-hm-hour", text);
    label.setAttribute("aria-hidden", "true");
    grid.append(label);
  }
  const running = data.current.to < data.end ? " so far" : "";
  const items = [];
  for (let weekday = 0; weekday < 7; weekday += 1) {
    const day = statsPageEl("span", "stats-hm-day", statsHeatmapWeekday(weekday, "short"));
    day.setAttribute("aria-hidden", "true");
    grid.append(day);
    for (let hour = 0; hour < 24; hour += 1) {
      const value = Number(minutes[weekday]?.[hour]) || 0;
      const cell = statsPageEl("span", "stats-hm-cell");
      if (value && top.value) {
        const share = Math.min(1, value / top.value);
        cell.style.setProperty("--stats-hm", `${STATS_HEATMAP_FLOOR + (100 - STATS_HEATMAP_FLOOR) * share}%`);
      } else {
        cell.classList.add("stats-hm-none");
      }
      const when = `${statsHeatmapWeekday(weekday)}s, ${statsTimelineHour(hour)} to ${statsTimelineHour(hour + 1)}`;
      const figureText = value ? lengthLabel(value * 60) : "No QSOs";
      items.push({ element: cell, label: `${when}: ${figureText}`, tip: [figureText, when, `Over the year${running}`] });
      grid.append(cell);
    }
  }
  figure.append(grid, statsHeatmapKey(top));
  statsHeatmapWire(grid, items, 24);
  return figure;
}

// The minutes that get the full color: the busiest hour's, or with enough hours to go on, the least of the busiest
// twentieth (``capped`` then).
function statsHeatmapTop(minutes) {
  const found = minutes.flat().map(Number).filter((value) => value > 0).sort((a, b) => a - b);
  if (!found.length) return { value: 0, capped: false };
  const value = found.length < STATS_HEATMAP_SPREAD ? found[found.length - 1] : found[Math.floor(found.length * 0.95)];
  return { value, capped: value < found[found.length - 1] };
}

// The scale: an empty hour, then faint to full, up to the minutes that get the full color.
function statsHeatmapKey(top) {
  const key = statsPageEl("div", "stats-hm-key");
  key.setAttribute("aria-hidden", "true");
  key.append(statsPageEl("span", "stats-hm-cell stats-hm-none"), statsPageEl("span", "", "None"));
  if (top.value) {
    key.append(statsPageEl("span", "", "· Less"));
    for (let step = 0; step < 5; step += 1) {
      const swatch = statsPageEl("span", "stats-hm-cell");
      swatch.style.setProperty("--stats-hm", `${STATS_HEATMAP_FLOOR + ((100 - STATS_HEATMAP_FLOOR) * step) / 4}%`);
      key.append(swatch);
    }
    key.append(statsPageEl("span", "", `${lengthLabel(top.value * 60)}${top.capped ? " or more" : ""} in an hour`));
  }
  return key;
}

// One hub's ``metric`` by month on the scale ``top`` (shared by the hubs), months still to come hatched.
function statsHeatmapMonths(title, id, data, metric, top, format) {
  const now = new Map(data.current.periods.map((period) => [period.start, period.nodes[id] || {}]));
  const buckets = statsPageBuckets(data);
  const figure = statsPageEl("figure", "stats-chart stats-time");
  figure.append(statsPageEl("figcaption", "", title));
  const plot = statsPageEl("div", "stats-cols");
  plot.setAttribute("role", "group");
  plot.setAttribute("aria-label", `${title}. Arrow keys go from one month to the next`);
  const items = [];
  for (const month of buckets) {
    const values = now.get(month);
    const column = statsPageEl("div", "stats-col");
    const label = statsPageBucketLabel(month, data);
    let text = "Not yet";
    if (values) {
      const value = Number(values[metric]) || 0;
      text = format(value);
      if (value) {
        const bar = statsPageEl("span", "stats-bar stats-main");
        bar.style.height = `${(value / top) * 100}%`;
        column.append(bar);
      }
    } else {
      column.classList.add("stats-future");
    }
    items.push({ element: column, label: `${label}: ${text}`, tip: [text, label] });
    plot.append(column);
  }
  const axis = statsPageEl("div", "stats-axis");
  axis.setAttribute("aria-hidden", "true");
  for (const month of buckets) axis.append(statsPageEl("span", "", statsPageFormat(month, { month: "narrow" })));
  figure.append(statsPageEl("span", "stats-scale", format(top)), plot, axis);
  statsHeatmapWire(plot, items, items.length);
  return figure;
}

// Hover, tap and keyboard for a chart's cells or columns (``items``, in reading order, ``across`` to a row), wired as
// the timeline is (statsTimelineWire). Each is its own target; between them, on the chart itself, the tip stays.
function statsHeatmapWire(host, items, across) {
  for (const item of items) statsTimelineItem(item, "stats-hm-item");
  const at = (event) => items.find((item) => item.element === event.target.closest?.(".stats-hm-item"))
    ?? (event.target === host ? undefined : null);
  statsTimelineWire(host, items, at, (list, index, key) => statsHeatmapNext(list, index, key, across));
}

// Where an arrow key goes from items[index] in rows of ``across``: left and right stay in the row, up and down keep
// the column, Home and End go to the row's ends; null for any other key, or past an edge.
function statsHeatmapNext(items, index, key, across) {
  const steps = { ArrowRight: 1, ArrowLeft: -1, ArrowDown: across, ArrowUp: -across };
  let next = index + (steps[key] || 0);
  if (key === "Home") next = index - (index % across);
  if (key === "End") next = Math.min(index - (index % across) + across, items.length) - 1;
  const sameRow = Math.floor(next / across) === Math.floor(index / across);
  if (next === index || next < 0 || next >= items.length || ((key === "ArrowRight" || key === "ArrowLeft") && !sameRow)) {
    return null;
  }
  return next;
}
