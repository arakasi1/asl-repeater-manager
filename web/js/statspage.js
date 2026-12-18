// Fork feature (stats page). A Stats button in the header opens a day, week,
// month or year of the daily totals: per repeater key-ups (kerchunks stacked),
// talk time, air time and the QSOs it took part in; per hub QSOs, their lengths
// and the longest of them, key-ups (the unanswered ones too) and kerchunks, talk time, sessions by class
// and the busiest outside talkers. "Compare" sets each figure beside the same
// stretch of the period before. On for sites with node roles, or with
// [history] stats_page = yes; the button stays hidden otherwise.
//
// Everything comes from GET /api/stats, which never carries an address. Charts
// are plain HTML bars sized with element.style, so there is nothing to load.
// Loaded before app.js; uses its globals (state, $, api, nodeName, lengthLabel)
// only when called. Names start with statsPage: app.js already has paintStats
// and state.stats for the favorites activity scan.

const STATS_PAGE_PERIODS = [["day", "Day"], ["week", "Week"], ["month", "Month"], ["year", "Year"]];
const STATS_PAGE_NOUN = { day: "day", week: "week", month: "month", year: "year" };
const STATS_PAGE_CLASSES = [
  ["club", "Club"], ["partner", "Partner"], ["linked", "Linked"], ["member", "Member"], ["visitor", "Visitor"],
];
const STATS_PAGE_COMPARE = "smelite-stats-compare";

// Fork feature (link classes): only hubs and repeaters dial Linked nodes, so a site without roles shows no Linked.
function statsPageClassList() {
  return STATS_PAGE_CLASSES.filter(([key]) => key !== "linked" || state.boot?.network);
}

const statsPageView = { period: "week", day: "", data: null };

function wireStatsPage() {
  const button = $("stats-btn");
  if (!button || !state.boot?.stats_page) return;
  button.hidden = false;
  button.addEventListener("click", openStatsPage);
}

function statsPageEl(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function statsPageDialog() {
  let dialog = $("stats-dialog");
  if (dialog) return dialog;
  dialog = statsPageEl("dialog", "wider stats-page");
  dialog.id = "stats-dialog";
  dialog.setAttribute("aria-labelledby", "stats-title");
  const title = statsPageEl("h2", "", "Stats");
  title.id = "stats-title";
  const tabs = statsPageEl("div", "tabs stats-periods");
  tabs.setAttribute("role", "group");
  tabs.setAttribute("aria-label", "Period");
  for (const [value, label] of STATS_PAGE_PERIODS) {
    const button = statsPageEl("button", "", label);
    button.type = "button";
    button.dataset.period = value;
    button.addEventListener("click", () => {
      statsPageView.period = value;
      loadStatsPage();
    });
    tabs.append(button);
  }
  const nav = statsPageEl("div", "stats-nav");
  const back = statsPageEl("button", "ghost", "‹");
  back.type = "button";
  back.id = "stats-back";
  const ahead = statsPageEl("button", "ghost", "›");
  ahead.type = "button";
  ahead.id = "stats-ahead";
  back.addEventListener("click", () => statsPageStep(-1));
  ahead.addEventListener("click", () => statsPageStep(1));
  const heading = statsPageEl("h3", "stats-heading");
  heading.id = "stats-heading";
  heading.setAttribute("aria-live", "polite");
  nav.append(back, heading, ahead);
  const compare = statsPageEl("label", "check stats-compare");
  const box = Object.assign(document.createElement("input"), { type: "checkbox", id: "stats-compare" });
  box.checked = localStorage.getItem(STATS_PAGE_COMPARE) !== "no";
  box.addEventListener("change", () => {
    localStorage.setItem(STATS_PAGE_COMPARE, box.checked ? "yes" : "no");
    if (statsPageView.data) renderStatsPage(statsPageView.data);
  });
  compare.append(box, " Compare with the previous period");
  const note = statsPageEl("p", "hint");
  note.id = "stats-note";
  const body = statsPageEl("div", "stats-body");
  body.id = "stats-body";
  dialog.append(title, tabs, nav, compare, note, body);
  document.body.append(dialog);
  popup(dialog); // Fork feature (popup close)
  return dialog;
}

function openStatsPage() {
  statsPageDialog().showModal();
  loadStatsPage();
}

// ISO days are calendar days in the site's zone; read and write them as UTC dates so the browser's zone can't shift them.
function statsPageDate(day) {
  return new Date(`${day}T00:00:00Z`);
}

function statsPageIso(date) {
  return date.toISOString().slice(0, 10);
}

function statsPageFormat(day, options) {
  return statsPageDate(day).toLocaleDateString([], { timeZone: "UTC", ...options });
}

// A day in the period before or after the one shown.
function statsPageStep(direction) {
  const data = statsPageView.data;
  if (!data?.enabled) return;
  const date = statsPageDate(direction < 0 ? data.start : data.end);
  date.setUTCDate(date.getUTCDate() + direction);
  statsPageView.day = statsPageIso(date) > data.today ? "" : statsPageIso(date);
  loadStatsPage();
}

async function loadStatsPage() {
  for (const button of document.querySelectorAll("#stats-dialog .stats-periods button")) {
    button.classList.toggle("on", button.dataset.period === statsPageView.period);
    button.setAttribute("aria-pressed", String(button.dataset.period === statsPageView.period));
  }
  $("stats-note").textContent = "Loading…";
  const params = new URLSearchParams({ period: statsPageView.period });
  if (statsPageView.day) params.set("day", statsPageView.day);
  try {
    const data = await api(`/api/stats?${params}`);
    statsPageView.data = data;
    statsPageDerive(data);
    if (!data.enabled) {
      $("stats-heading").textContent = "";
      $("stats-note").textContent = "Stats are off on this dashboard: they need Last heard.";
      $("stats-body").replaceChildren();
      return;
    }
    renderStatsPage(data);
  } catch (error) {
    $("stats-note").textContent = error.message;
  }
}

function statsPageTitle(data) {
  const { period, start, end } = data;
  if (period === "day") return statsPageFormat(start, { weekday: "long", day: "numeric", month: "long", year: "numeric" });
  if (period === "week") {
    const from = statsPageFormat(start, { day: "numeric", month: "short" });
    return `Week of ${from} – ${statsPageFormat(end, { day: "numeric", month: "short", year: "numeric" })}`;
  }
  if (period === "month") return statsPageFormat(start, { month: "long", year: "numeric" });
  return start.slice(0, 4);
}

function statsPageSpan(range) {
  const from = statsPageFormat(range.from, { day: "numeric", month: "short" });
  if (range.from === range.to) return statsPageFormat(range.from, { day: "numeric", month: "short", year: "numeric" });
  return `${from} – ${statsPageFormat(range.to, { day: "numeric", month: "short", year: "numeric" })}`;
}

function statsPageCompare() {
  return $("stats-compare")?.checked;
}

function renderStatsPage(data) {
  $("stats-heading").textContent = statsPageTitle(data);
  $("stats-back").title = `Previous ${STATS_PAGE_NOUN[data.period]}`;
  $("stats-back").setAttribute("aria-label", `Previous ${STATS_PAGE_NOUN[data.period]}`);
  $("stats-ahead").title = `Next ${STATS_PAGE_NOUN[data.period]}`;
  $("stats-ahead").setAttribute("aria-label", `Next ${STATS_PAGE_NOUN[data.period]}`);
  $("stats-ahead").disabled = data.end >= data.today;
  const running = data.current.to < data.end ? ` So far: ${statsPageSpan(data.current)}.` : "";
  const versus = statsPageCompare() ? ` Compared with ${statsPageSpan(data.previous)}.` : "";
  $("stats-note").textContent = `Days run midnight to midnight, ${data.timezone || "server time"}.${running}${versus}`;
  const ids = (state.boot.nodes || []).map((node) => node.id).filter((id) => id in data.current.total);
  const roleOf = (id) => (state.boot.network ? networkNode(id)?.role || "" : "");
  const hubs = ids.filter((id) => roleOf(id) === "hub");
  const repeaters = ids.filter((id) => roleOf(id) === "repeater");
  const others = ids.filter((id) => !roleOf(id) || roleOf(id) === "bridge"); // Fork feature (bridges, arakasi1/sm-elite#223)
  const parts = [];
  if (repeaters.length) parts.push(statsPageNodes("Repeaters", repeaters, data));
  if (hubs.length) parts.push(statsPageHubs(hubs, data));
  if (data.runs) parts.push(statsPageRuns(data)); // Fork feature (run summaries): only logged-in users are sent them
  if (others.length) parts.push(statsPageNodes(state.boot.network ? "Other nodes" : "Nodes", others, data));
  if (!state.boot.network) parts.push(statsPageTalkerSection(others, data));
  $("stats-body").replaceChildren(...parts);
}

// --- figures and comparisons -------------------------------------------------

// The figure the page works out from the totals: a hub's average QSO.
function statsPageDerive(data) {
  for (const range of [data.current, data.previous]) {
    for (const nodes of [range?.total, ...(range?.periods || []).map((period) => period.nodes)]) {
      for (const totals of Object.values(nodes || {})) {
        if (totals.qso_seconds === undefined) continue; // only hubs have it
        totals.qso_average_seconds = totals.qsos ? (Number(totals.qso_seconds) || 0) / totals.qsos : 0;
      }
    }
  }
}

function statsPageCount(value) {
  return Math.round(Number(value) || 0).toLocaleString();
}

function statsPageValue(metric, value) {
  // No QSOs, or only ones counted before their lengths were kept.
  if (metric === "qso_typical_seconds" && !value) return "—";
  if (metric === "unanswered") return statsPageUnanswered(value);
  return /seconds$/.test(metric) ? lengthLabel(value) : statsPageCount(value);
}

// Fork feature (unanswered key-ups): null where every day with key-ups is from before they were counted.
function statsPageUnanswered(value) {
  return value === null || value === undefined ? "not counted" : statsPageCount(value);
}

// "3 days not counted" where a period's unanswered key-ups leave some of its days out; "" where they hold all.
function statsPageUncounted(range) {
  const days = Number(range.unanswered_uncounted_days) || 0;
  return days ? `${plural(days, "day")} not counted` : "";
}

function statsPageDelta(now, before) {
  now = Number(now) || 0;
  before = Number(before) || 0;
  if (!before) return now ? "new" : "no change";
  const change = Math.round(((now - before) / before) * 100);
  return change === 0 ? "no change" : `${change > 0 ? "+" : "−"}${Math.abs(change)}%`;
}

// A row of headline figures for one node: each value, and with Compare, the period before and the change.
function statsPageFigures(id, metrics, data) {
  const list = statsPageEl("dl", "stats-figures");
  const now = data.current.total[id] || {};
  const before = data.previous.total[id] || {};
  for (const [metric, label, help] of metrics) {
    const item = statsPageEl("div", "stats-figure");
    if (help) item.title = help;
    item.append(statsPageEl("dt", "", label), statsPageEl("dd", "", statsPageValue(metric, now[metric])));
    if (statsPageCompare()) {
      // Days left out of either period make a change in unanswered key-ups mean nothing.
      const partly = metric === "unanswered" && (statsPageUncounted(data.current) || statsPageUncounted(data.previous));
      const delta = partly ? "" : ` · ${statsPageDelta(now[metric], before[metric])}`;
      const line = statsPageEl("dd", "stats-was", `was ${statsPageValue(metric, before[metric])}${delta}`);
      list.dataset.compare = "yes";
      item.append(line);
    }
    list.append(item);
  }
  return list;
}

// --- bars across nodes -------------------------------------------------------

// One horizontal bar per node, on one scale. ``parts`` gives [value, className] segments; with Compare a
// tick marks the previous period's total. ``text``, when given, words a node's totals for the value column, and
// with true those of the previous period, more briefly.
function statsPageRows(title, ids, data, value, parts, format, text = null) {
  const figure = statsPageEl("figure", "stats-chart");
  figure.append(statsPageEl("figcaption", "", title));
  const now = ids.map((id) => value(data.current.total[id] || {}));
  const before = ids.map((id) => value(data.previous.total[id] || {}));
  const compare = statsPageCompare();
  const top = Math.max(1, ...now, ...(compare ? before : []));
  ids.forEach((id, index) => {
    const row = statsPageEl("div", "stats-row");
    const name = statsPageEl("span", "stats-row-name", nodeName(id));
    const track = statsPageEl("span", "stats-track");
    for (const [amount, className] of parts(data.current.total[id] || {})) {
      if (!amount) continue;
      const bar = statsPageEl("span", `stats-bar ${className}`);
      bar.style.width = `${(amount / top) * 100}%`;
      track.append(bar);
    }
    // A tick on the baseline would only be noise.
    if (compare && before[index]) {
      const tick = statsPageEl("span", "stats-tick");
      tick.style.left = `${(before[index] / top) * 100}%`;
      tick.title = `Previous period: ${format(before[index])}`;
      track.prepend(tick);
    }
    const shown = text ? text(data.current.total[id] || {}) : format(now[index]);
    const was = text ? text(data.previous.total[id] || {}, true) : format(before[index]);
    row.append(name, track, statsPageEl("span", "stats-row-value", compare ? `${shown} (was ${was})` : shown));
    figure.append(row);
  });
  return figure;
}

function statsPageLegend(items) {
  const legend = statsPageEl("p", "stats-legend");
  for (const [label, className] of items) {
    const key = statsPageEl("span", "stats-key");
    key.append(statsPageEl("span", `stats-swatch ${className}`), label);
    legend.append(key);
  }
  return legend;
}

// --- bars over time ----------------------------------------------------------

// Every bar of the whole period (days, or months for a year), so the axis doesn't shift as the period fills.
function statsPageBuckets(data) {
  const found = [];
  const cursor = statsPageDate(data.start);
  while (statsPageIso(cursor) <= data.end) {
    found.push(statsPageIso(cursor));
    if (data.by === "month") cursor.setUTCMonth(cursor.getUTCMonth() + 1);
    else cursor.setUTCDate(cursor.getUTCDate() + 1);
  }
  return found;
}

function statsPageTickLabel(day, data, index, count) {
  if (data.by === "month") return statsPageFormat(day, { month: "narrow" });
  if (data.period === "week") return statsPageFormat(day, { weekday: "short" });
  const number = Number(day.slice(8));
  // The 1st, every 5th and the last day; a 5th too close to the last would run into it.
  const fifth = number % 5 === 0 && count - number >= 3;
  return number === 1 || fifth || index === count - 1 ? String(number) : "";
}

function statsPageBucketLabel(day, data) {
  if (data.by === "month") return statsPageFormat(day, { month: "long", year: "numeric" });
  return statsPageFormat(day, { weekday: "short", day: "numeric", month: "short" });
}

// Columns of one node's ``metric`` through the period; ``stacked`` ([metric, noun]) is counted apart from it and
// drawn under it, so a column is as tall as the two together.
// ``top`` is shared by the charts beside it so they read on one scale.
function statsPageColumns(title, id, data, metric, stacked, noun, top) {
  const buckets = statsPageBuckets(data);
  const now = new Map(data.current.periods.map((period) => [period.start, period.nodes[id] || {}]));
  const before = data.previous.periods.map((period) => period.nodes[id] || {});
  const compare = statsPageCompare();
  const figure = statsPageEl("figure", "stats-chart stats-time");
  figure.append(statsPageEl("figcaption", "", title));
  const plot = statsPageEl("div", "stats-cols");
  plot.setAttribute("role", "img");
  let totalUpper = 0;
  let totalLower = 0;
  buckets.forEach((day, index) => {
    const values = now.get(day);
    const column = statsPageEl("div", "stats-col");
    const label = statsPageBucketLabel(day, data);
    if (values) {
      const upper = Number(values[metric]) || 0;
      const lower = stacked ? Number(values[stacked[0]]) || 0 : 0;
      totalUpper += upper;
      totalLower += lower;
      // The column runs bottom up (column-reverse): the stacked part first, at the foot.
      if (lower) {
        const bar = statsPageEl("span", "stats-bar stats-part");
        bar.style.height = `${(lower / top) * 100}%`;
        column.append(bar);
      }
      if (upper) {
        const bar = statsPageEl("span", "stats-bar stats-main");
        bar.style.height = `${(upper / top) * 100}%`;
        column.append(bar);
      }
      column.title = `${label}: ${upper} ${noun}${stacked ? `, ${lower} ${stacked[1]}` : ""}`;
    } else {
      column.classList.add("stats-future");
      column.title = `${label}: not yet`;
    }
    if (compare && before[index]) {
      const wasUpper = Number(before[index][metric]) || 0;
      const wasLower = stacked ? Number(before[index][stacked[0]]) || 0 : 0;
      const was = wasUpper + wasLower;
      if (was) {
        const tick = statsPageEl("span", "stats-tick");
        tick.style.bottom = `${(was / top) * 100}%`;
        column.prepend(tick);
      }
      column.title += ` (previous period: ${wasUpper}${stacked ? ` ${noun}, ${wasLower} ${stacked[1]}` : ""})`;
    }
    plot.append(column);
  });
  plot.setAttribute("aria-label", `${title}: ${totalUpper} ${noun}${stacked ? `, ${totalLower} ${stacked[1]}` : ""} in all`);
  const axis = statsPageEl("div", "stats-axis");
  buckets.forEach((day, index) => axis.append(statsPageEl("span", "", statsPageTickLabel(day, data, index, buckets.length))));
  const scale = statsPageEl("span", "stats-scale", statsPageCount(top));
  figure.append(scale, plot, axis);
  return figure;
}

// The tallest column of ``metrics`` added up across ``ids`` (and the previous period's with Compare), shared by
// their charts.
function statsPageTop(ids, data, ...metrics) {
  const values = [];
  for (const range of statsPageCompare() ? [data.current, data.previous] : [data.current]) {
    for (const period of range.periods) for (const id of ids) {
      values.push(metrics.reduce((sum, metric) => sum + (Number(period.nodes[id]?.[metric]) || 0), 0));
    }
  }
  return Math.max(1, ...values);
}

// --- sections ----------------------------------------------------------------

function statsPageSection(title) {
  const section = statsPageEl("section", "stats-section");
  section.append(statsPageEl("h3", "", title));
  return section;
}

// Every keying of a node's own receiver: how long its bar is.
function statsPageKeyings(totals) {
  return (Number(totals.keyups) || 0) + (Number(totals.kerchunks) || 0);
}

// "37 key-ups · 10 kerchunks (was 29 · 8)".
function statsPageKeyingsText(totals, brief = false) {
  return brief ? `${statsPageCount(totals.keyups)} · ${statsPageCount(totals.kerchunks)}` : keyupsLabel(totals);
}

function statsPageNodes(title, ids, data) {
  const section = statsPageSection(title);
  const kerchunk = [["Key-ups", "stats-main"], ["Kerchunks", "stats-part"]];
  // QSOs need hubs: only repeaters on a site with roles have them.
  const inQsos = ids.filter((id) => data.current.total[id]?.qsos !== undefined);
  section.append(
    statsPageLegend(kerchunk),
    statsPageRows("Key-ups · kerchunks (receiver keyed by RF)", ids, data, statsPageKeyings,
      (totals) => [[totals.kerchunks || 0, "stats-part"], [totals.keyups || 0, "stats-main"]],
      statsPageCount, statsPageKeyingsText),
    // Fork feature (TX time and RX time): a site with node roles says it the way hams do.
    statsPageRows(state.boot?.network ? "RX time (receiver keyed by RF)" : "Talk time (receiver keyed by RF)", ids, data, (totals) => totals.talk_seconds || 0,
      (totals) => [[totals.talk_seconds || 0, "stats-main"]], lengthLabel),
    statsPageRows(state.boot?.network ? "TX time (transmitter on, network audio and IDs included)" : "Air time (transmitter on, network audio and IDs included)", ids, data, (totals) => totals.tx_seconds || 0,
      (totals) => [[totals.tx_seconds || 0, "stats-main"]], lengthLabel),
  );
  if (inQsos.length) {
    section.append(statsPageRows("QSOs taken part in (a key-up on its receiver)", inQsos, data, (totals) => totals.qsos || 0,
      (totals) => [[totals.qsos || 0, "stats-main"]], statsPageCount));
  }
  // Fork feature (unanswered key-ups): only repeaters that were in no hub have any of their own.
  const alone = ids.filter((id) => data.current.total[id]?.unanswered || (statsPageCompare() && data.previous.total[id]?.unanswered));
  if (alone.length) {
    const chart = statsPageRows("Unanswered key-ups while in no hub (in a hub, the hub counts them)", alone, data,
      (totals) => totals.unanswered || 0, (totals) => [[totals.unanswered || 0, "stats-main"]], statsPageCount,
      (totals) => statsPageUnanswered(totals.unanswered));
    chart.title = `An unanswered key-up has ${unansweredNote(data.qso_quiet_seconds)}`;
    const note = statsPageUncounted(data.current);
    if (note) chart.append(statsPageEl("p", "hint", `Unanswered key-ups: ${note}.`));
    section.append(chart);
  }
  if (data.period === "day") return section;
  const top = statsPageTop(ids, data, "keyups", "kerchunks");
  const unit = data.by === "month" ? "month" : "day";
  const grid = statsPageEl("div", "stats-grid");
  for (const id of ids) {
    grid.append(statsPageColumns(`${nodeName(id)}: key-ups by ${unit}`, id, data, "keyups", ["kerchunks", "kerchunks"], "key-ups", top));
  }
  section.append(grid);
  return section;
}

function statsPageHubs(hubs, data) {
  const section = statsPageSection("Hubs");
  const sessionsOn = Boolean(data.talkers?.enabled);
  const top = statsPageTop(hubs, data, "qsos");
  for (const id of hubs) {
    const card = statsPageEl("article", "stats-hub");
    card.append(statsPageEl("h4", "", nodeName(id)));
    const metrics = [
      ["qsos", "QSOs", qsoNote(data.qso_quiet_seconds)],
      ["qso_longest_seconds", "Longest QSO", "From the start of its first key-up to the end of its last"],
      ["qso_typical_seconds", "Typical QSO", TYPICAL_QSO],
      ["qso_average_seconds", "Average QSO", "The QSOs' total length over their number, so one long QSO raises it"],
      ["unanswered", "Unanswered", `An unanswered key-up has ${unansweredNote(data.qso_quiet_seconds)}`],
      ["keyups", "Key-ups", "What this hub heard directly, outside talkers included and kerchunks counted apart"],
      ["kerchunks", "Kerchunks", "Very short key-ups on a repeater's receiver that this hub heard directly"],
      ["transmission_seconds", "Talk time", "How long those key-ups and kerchunks lasted"],
      ["outside_talkers_peak", data.period === "day" ? "Outside talkers" : "Outside talkers, busiest day",
        "Distinct outside nodes heard in a day; over several days, the busiest day's count"],
    ];
    card.append(statsPageFigures(id, metrics, data));
    // Fork feature (unanswered key-ups): beside a figure for only some of the days, how many it leaves out.
    const uncounted = data.current.total[id]?.unanswered === null ? "" : statsPageUncounted(data.current);
    if (uncounted) card.append(statsPageEl("p", "hint", `Unanswered key-ups: ${uncounted}.`));
    if (data.period !== "day") {
      const unit = data.by === "month" ? "month" : "day";
      card.append(statsPageColumns(`QSOs by ${unit}`, id, data, "qsos", null, "QSOs", top));
    }
    card.append(statsPageQsoLengths(id, data));
    if (sessionsOn) {
      card.append(statsPageClasses(id, data), statsPageTalkers(id, data));
    } else {
      card.append(statsPageEl("p", "hint", "Connection history is off on this dashboard, so there are no sessions or talkers to show."));
    }
    section.append(card);
  }
  return section;
}

// Fork feature (QSO lengths): the hub's longest QSOs, longest first: when each started, a bar and its length.
function statsPageQsoLengths(id, data) {
  const items = data.longest_qsos?.[id] || [];
  const qsos = Number(data.current.total[id]?.qsos) || 0;
  const figure = statsPageEl("figure", "stats-chart stats-qsos");
  figure.append(statsPageEl("figcaption", "",
    items.length && items.length < qsos ? `Longest QSOs (${items.length} of ${statsPageCount(qsos)})` : "QSOs, longest first"));
  if (!items.length) {
    figure.append(statsPageEl("p", "hint", qsos ? "These QSOs were counted before their lengths were kept." : "No QSOs in this period."));
  }
  for (const item of items) {
    const row = statsPageEl("div", "stats-row stats-short");
    const track = statsPageEl("span", "stats-track");
    const bar = statsPageEl("span", "stats-bar stats-main");
    bar.style.width = `${(item.seconds / items[0].seconds) * 100}%`;
    track.append(bar);
    row.append(statsPageEl("span", "stats-row-name", statsPageStarted(item.started, data)), track,
      statsPageEl("span", "stats-row-value", lengthLabel(item.seconds)));
    figure.append(row);
  }
  return figure;
}

// "7:45 PM" from "2026-12-07T19:45:00-07:00": the site's clock as written, whatever the browser's zone.
function statsPageClock(stamp) {
  return new Date(`${stamp.slice(0, 19)}Z`).toLocaleTimeString([], { timeZone: "UTC", hour: "numeric", minute: "2-digit" });
}

// "Mon, Dec 7, 7:45 PM", or just the time where the page shows one day.
function statsPageStarted(started, data) {
  if (data.period === "day") return statsPageClock(started);
  return `${statsPageFormat(started.slice(0, 10), { weekday: "short", day: "numeric", month: "short" })}, ${statsPageClock(started)}`;
}

// Fork feature (run summaries, arakasi1/sm-elite#152): what was heard during each run of the scheduled links that ran in
// this period or the one before, newest first, so one week's run reads beside the last one's.
function statsPageRuns(data) {
  const section = statsPageSection("Scheduled links");
  if (!data.runs.length) {
    section.append(statsPageEl("p", "hint", "No scheduled link ran in this period or the one before it."));
    return section;
  }
  section.append(statsPageEl("p", "hint", "What was heard while each was linked. Key-ups are counted on each repeater's own "
    + "receiver, which can't tell who is talking, so they don't say how many people took part. Outside talkers are the "
    + "different outside nodes heard: everyone who talks through the same node counts as one."));
  const routes = new Map();
  for (const run of data.runs) {
    const key = JSON.stringify([run.name, run.node, run.target]);
    if (!routes.has(key)) routes.set(key, []);
    routes.get(key).push(run);
  }
  for (const runs of routes.values()) {
    const card = statsPageEl("article", "stats-hub stats-runs");
    card.append(statsPageEl("h4", "", `${runs[0].name}: ${nodeName(runs[0].node)} → ${nodeName(runs[0].target)}`));
    const table = statsPageEl("table", "heard");
    const head = table.createTHead().insertRow();
    const columns = [
      ["Linked", "From the scheduled link being up to it being dropped"],
      ["First to last key-up", "From the start of the first key-up to the end of the last, kerchunks left out"],
      ["On each repeater", "Key-ups, kerchunks and RX time of the repeater's own receiver"],
      ["Outside talkers", "Different outside nodes heard, never who they were"],
      ["Unanswered", `An unanswered key-up has ${unansweredNote(data.qso_quiet_seconds)}`],
    ];
    for (const [label, help] of columns) {
      head.append(Object.assign(statsPageEl("th", "", label), { title: help }));
    }
    const body = table.createTBody();
    for (const run of runs) {
      const line = statsPageRun(run);
      columns.forEach(([label], index) => { line.cells[index].dataset.label = label; }); // shown on a phone (stats.css)
      body.append(line);
    }
    const scroll = statsPageEl("div", "db-table");
    scroll.append(table);
    card.append(scroll);
    section.append(card);
  }
  return section;
}

function statsPageRun(run) {
  const line = document.createElement("tr");
  const cell = (...lines) => {
    const found = line.insertCell();
    for (const [text, className] of lines) found.append(statsPageEl("div", className || "", text));
  };
  const day = statsPageFormat(run.linked.slice(0, 10), { weekday: "short", day: "numeric", month: "short", year: "numeric" });
  const span = (from, to) => `${statsPageClock(from)} to ${statsPageClock(to)}`;
  const linked = span(run.linked, run.dropped);
  const planned = span(run.planned_start, run.planned_end);
  cell([day], [linked], ...(planned === linked ? [] : [[`planned ${planned}`, "stats-aside"]]),
    ...(run.settled ? [] : [["still being counted", "stats-aside"]]));
  cell([run.first_keyup ? span(run.first_keyup, run.last_keyup) : "No key-ups"]);
  cell(...(run.repeaters.length
    ? run.repeaters.map((item) => [`${nodeName(item.node)}: ${keyupsLabel(item)} · RX ${lengthLabel(item.talk_seconds)}`])
    : [["No local key-ups"]]));
  cell([statsPageCount(run.outside_talkers)]);
  cell([statsPageCount(run.unanswered)]);
  return line;
}

function statsPageClasses(id, data) {
  const now = data.current.total[id] || {};
  const before = data.previous.total[id] || {};
  const compare = statsPageCompare();
  const figure = statsPageEl("figure", "stats-chart");
  figure.append(statsPageEl("figcaption", "", "Sessions by class (counted on the day they connected)"));
  const classes = statsPageClassList();
  const counts = classes.map(([key]) => Number(now[`sessions_${key}`]) || 0);
  const was = classes.map(([key]) => Number(before[`sessions_${key}`]) || 0);
  const top = Math.max(1, ...counts, ...(compare ? was : []));
  classes.forEach(([, label], index) => {
    const row = statsPageEl("div", "stats-row stats-short");
    const track = statsPageEl("span", "stats-track");
    if (counts[index]) {
      const bar = statsPageEl("span", "stats-bar stats-main");
      bar.style.width = `${(counts[index] / top) * 100}%`;
      track.append(bar);
    }
    if (compare && was[index]) {
      const tick = statsPageEl("span", "stats-tick");
      tick.style.left = `${(was[index] / top) * 100}%`;
      track.prepend(tick);
    }
    const text = compare ? `${statsPageCount(counts[index])} (was ${statsPageCount(was[index])})` : statsPageCount(counts[index]);
    row.append(statsPageEl("span", "stats-row-name", label), track, statsPageEl("span", "stats-row-value", text));
    figure.append(row);
  });
  return figure;
}

// Busiest outside talkers on one node: who, class, sessions, key-ups, talk. The API sends no addresses.
function statsPageTalkers(id, data) {
  const wrap = statsPageEl("div", "stats-talkers");
  wrap.append(statsPageEl("h5", "", "Busiest outside talkers"));
  const items = data.talkers.nodes?.[id] || [];
  const oldest = new Date(Date.now() - data.talkers.keep_days * 86400000).toISOString().slice(0, 10);
  const partial = data.current.from < oldest ? ` Connection history keeps ${data.talkers.keep_days} days, so older sessions are gone.` : "";
  const linked = Boolean(state.boot?.network);
  if (!items.length) {
    wrap.append(statsPageEl("p", "hint", `No ${linked ? "visitor, member or linked node" : "visitor or member"} talked in this period.${partial}`));
    return wrap;
  }
  const table = statsPageEl("table", "heard");
  const head = table.createTHead().insertRow();
  for (const label of ["Who", "Class", "Sessions", "Key-ups", "Talk"]) head.append(statsPageEl("th", "", label));
  // Sessions is the first to go on a phone (stats.css).
  head.cells[2].className = "stats-optional";
  const body = table.createTBody();
  const classes = Object.fromEntries(STATS_PAGE_CLASSES);
  for (const item of items) {
    const line = body.insertRow();
    const who = line.insertCell();
    who.append(statsPageEl("strong", "", item.remote), item.desc ? ` ${item.desc}` : "");
    line.insertCell().textContent = classes[item.class] || item.class;
    Object.assign(line.insertCell(), { textContent: item.sessions, className: "stats-optional" });
    // They come over a link, and only RF can kerchunk, so no kerchunk is among them.
    line.insertCell().textContent = item.keyups;
    line.insertCell().textContent = lengthLabel(item.talk_seconds);
  }
  const scroll = statsPageEl("div", "db-table");
  scroll.append(table);
  const who = linked ? "Visitors, members and linked nodes" : "Visitors and members";
  wrap.append(scroll, statsPageEl("p", "hint", `${who}, by talk time in sessions that connected in this period.${partial}`));
  return wrap;
}

// Without roles there are no hubs; with connection history on, each node gets its talkers.
function statsPageTalkerSection(ids, data) {
  const section = statsPageSection("Busiest outside talkers");
  if (!data.talkers?.enabled) {
    section.append(statsPageEl("p", "hint", "Connection history is off on this dashboard, so there are no talkers to show."));
    return section;
  }
  for (const id of ids) {
    const block = statsPageTalkers(id, data);
    block.querySelector("h5").textContent = nodeName(id);
    section.append(block);
  }
  return section;
}
