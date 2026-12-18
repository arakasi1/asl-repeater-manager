// Fork feature (stats page). A Stats button in the header opens a day, week,
// month or year of the daily totals. From the top (spec arakasi1/sm-elite#231):
// a summary line for the whole system, a card per hub that had something in the
// period (QSOs, talk time, longest QSO, its activity and outside talkers), one
// line naming the nodes that had nothing, then Repeater health (js/stats-health.js)
// and the scheduled links' runs, each folded closed. "Compare" puts an
// arrow and a percentage against the same stretch of the period before on the
// headline numbers and the health table. On for sites with node roles, or with
// [history] stats_page = yes; the button stays hidden otherwise.
//
// Everything comes from GET /api/stats, which never carries an address. Charts
// are drawn by the page itself, as HTML bars and SVG, so there is nothing to load.
// Loaded before app.js; uses its globals (state, $, api, nodeName, lengthLabel)
// only when called. Names start with statsPage: app.js already has paintStats
// and state.stats for the favorites activity scan.

const STATS_PAGE_PERIODS = [["day", "Day"], ["week", "Week"], ["month", "Month"], ["year", "Year"]];
const STATS_PAGE_NOUN = { day: "day", week: "week", month: "month", year: "year" };
const STATS_PAGE_CLASSES = [
  ["club", "Club"], ["partner", "Partner"], ["linked", "Linked"], ["member", "Member"], ["visitor", "Visitor"],
];
const STATS_PAGE_COMPARE = "smelite-stats-compare";
const STATS_PAGE_NO_HISTORY = "Connection history is off on this dashboard, so there are no talkers to show.";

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
  // Fork feature (stats redesign, arakasi1/sm-elite#232): one builder per section, top to bottom; each gives null
  // when it has nothing to show.
  const parts = [
    statsPageSummary(data),
    statsPageHubs(data),
    statsPageQuiet(data),
    statsPageHealth(data), // Fork feature (stats redesign, arakasi1/sm-elite#233): js/stats-health.js
    statsPageTalkerSection(data),
    statsPageRuns(data),
  ];
  $("stats-body").replaceChildren(...parts.filter(Boolean));
}

// The nodes the reply has figures for, in nodes.ini's order, by role.
function statsPageGroups(data) {
  const ids = (state.boot.nodes || []).map((node) => node.id).filter((id) => id in data.current.total);
  const roleOf = (id) => (state.boot.network ? networkNode(id)?.role || "" : "");
  return {
    ids,
    hubs: ids.filter((id) => roleOf(id) === "hub"),
    repeaters: ids.filter((id) => roleOf(id) === "repeater"),
    bridges: ids.filter((id) => roleOf(id) === "bridge"), // Fork feature (stats redesign, arakasi1/sm-elite#233)
    others: ids.filter((id) => !roleOf(id) || roleOf(id) === "bridge"), // Fork feature (bridges, arakasi1/sm-elite#223)
  };
}

// --- figures and comparisons -------------------------------------------------

function statsPageCount(value) {
  return Math.round(Number(value) || 0).toLocaleString();
}

// Fork feature (stats redesign, arakasi1/sm-elite#232): "▲ 17%" against the previous period, with Compare on. Null where
// either side is zero, since "new" or "−100%" says nothing, and without Compare.
function statsPageChange(now, before) {
  now = Number(now) || 0;
  before = Number(before) || 0;
  if (!statsPageCompare() || !now || !before) return null;
  // Down by all of it would read as zero, which only a side with nothing is.
  const change = Math.max(-99, Math.round(((now - before) / before) * 100));
  const text = change > 0 ? `▲ ${change}%` : change < 0 ? `▼ ${-change}%` : "0%";
  const mark = statsPageEl("span", "stats-change", text);
  mark.title = change ? `${change > 0 ? "Up" : "Down"} ${Math.abs(change)}% on the previous period` : "The same as the previous period";
  mark.setAttribute("aria-label", mark.title);
  return mark;
}

// A figure added up over ``ids`` in the period shown and the one before.
function statsPageSum(ids, data, metric) {
  const add = (range) => ids.reduce((sum, id) => sum + (Number(range.total[id]?.[metric]) || 0), 0);
  return [add(data.current), add(data.previous)];
}

// Headline figures for one node: [metric, label, hover, format] each, with its change on the period before.
function statsPageFigures(id, metrics, data) {
  const list = statsPageEl("dl", "stats-figures");
  const now = data.current.total[id] || {};
  const before = data.previous.total[id] || {};
  for (const [metric, label, help, format] of metrics) {
    const item = statsPageEl("div", "stats-figure");
    if (help) item.title = help;
    item.append(statsPageEl("dt", "", label), statsPageEl("dd", "", format(now[metric])));
    const change = statsPageChange(now[metric], before[metric]);
    if (change) {
      const line = statsPageEl("dd", "stats-figure-change");
      line.append(change);
      item.append(line);
    }
    list.append(item);
  }
  return list;
}

// --- summary line --------------------------------------------------------------

// Fork feature (stats redesign, arakasi1/sm-elite#232): the whole system in one line. Each item builder gives an
// element, or null where it has nothing to say on this site.
const STATS_PAGE_SUMMARY = [statsPageSummaryQsos, statsPageSummaryKeyups, statsPageSummaryTalk, statsPageSummaryCallers];

function statsPageSummary(data) {
  const items = STATS_PAGE_SUMMARY.map((build) => build(data)).filter(Boolean);
  if (!items.length) return null;
  const line = statsPageEl("p", "stats-summary");
  // The "·" between them is the next item's (stats.css), so a line never ends in one.
  items.forEach((item, index) => line.append(...(index ? [" "] : []), item));
  return line;
}

// "42 QSOs ▲ 12%": a summed figure, its words, and the change on the period before.
function statsPageSummaryItem([now, before], value, words, help) {
  const item = statsPageEl("span", "stats-summary-item");
  item.title = help;
  item.append(statsPageEl("strong", "", value), ` ${words}`);
  const change = statsPageChange(now, before);
  if (change) item.append(" ", change);
  return item;
}

function statsPageSummaryQsos(data) {
  const { hubs } = statsPageGroups(data);
  if (!hubs.length) return null;
  const sum = statsPageSum(hubs, data, "qsos");
  return statsPageSummaryItem(sum, statsPageCount(sum[0]), sum[0] === 1 ? "QSO" : "QSOs",
    `${qsoNote(data.qso_quiet_seconds)}. Added up over the hubs, so a QSO on two linked hubs counts on each.`);
}

// Without hubs there are no QSOs: the nodes' own key-ups say how busy it was.
function statsPageSummaryKeyups(data) {
  const { ids, hubs } = statsPageGroups(data);
  if (hubs.length || !ids.length) return null;
  const sum = statsPageSum(ids, data, "keyups");
  return statsPageSummaryItem(sum, statsPageCount(sum[0]), sum[0] === 1 ? "key-up" : "key-ups",
    "Key-ups on the nodes' own receivers, added up, kerchunks left out");
}

function statsPageSummaryTalk(data) {
  const { ids, hubs } = statsPageGroups(data);
  if (!ids.length) return null;
  const sum = hubs.length ? statsPageSum(hubs, data, "transmission_seconds") : statsPageSum(ids, data, "talk_seconds");
  const help = hubs.length
    ? "How long the key-ups the hubs heard directly lasted, kerchunks included, added up over the hubs"
    : "How long the nodes' own receivers were keyed, added up";
  return statsPageSummaryItem(sum, lengthLabel(sum[0]), "talk time", help);
}

// Fork feature (stats redesign, arakasi1/sm-elite#238): "14 outside callers since Sep 19", from connection history.
// Left out with it off, and for a period that ended before it starts. No comparison unless it holds both periods.
function statsPageSummaryCallers(data) {
  const callers = data.summary?.callers;
  if (!callers || (callers.since && callers.since > data.current.to)) return null;
  const since = callers.since ? ` since ${statsPageFormat(callers.since, { day: "numeric", month: "short" })}` : "";
  const where = statsPageGroups(data).hubs.length ? "any hub" : "any node";
  let help = `Different visitors, members and Linked nodes that connected to ${where}, whether they talked or not, `
    + "from connection history. Club and partner nodes aren't counted.";
  if (since) help += " Connection history holds nothing older.";
  return statsPageSummaryItem([callers.count, callers.previous], statsPageCount(callers.count),
    `${callers.count === 1 ? "outside caller" : "outside callers"}${since}`, help);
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
  const figure = statsPageEl("figure", "stats-chart stats-time");
  figure.append(statsPageEl("figcaption", "", title));
  const plot = statsPageEl("div", "stats-cols");
  plot.setAttribute("role", "img");
  let totalUpper = 0;
  let totalLower = 0;
  buckets.forEach((day) => {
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
    plot.append(column);
  });
  plot.setAttribute("aria-label", `${title}: ${totalUpper} ${noun}${stacked ? `, ${totalLower} ${stacked[1]}` : ""} in all`);
  const axis = statsPageEl("div", "stats-axis");
  buckets.forEach((day, index) => axis.append(statsPageEl("span", "", statsPageTickLabel(day, data, index, buckets.length))));
  const scale = statsPageEl("span", "stats-scale", statsPageCount(top));
  figure.append(scale, plot, axis);
  return figure;
}

// The tallest column of ``metrics`` added up across ``ids``, shared by their charts.
function statsPageTop(ids, data, ...metrics) {
  const values = [];
  for (const period of data.current.periods) for (const id of ids) {
    values.push(metrics.reduce((sum, metric) => sum + (Number(period.nodes[id]?.[metric]) || 0), 0));
  }
  return Math.max(1, ...values);
}

// --- sections ----------------------------------------------------------------

function statsPageSection(title) {
  const section = statsPageEl("section", "stats-section");
  section.append(statsPageEl("h3", "", title));
  return section;
}

// Fork feature (stats redesign, arakasi1/sm-elite#233): the folds the reader opened, kept while the page is open:
// the page is rebuilt on every period step and Compare switch, and a fold that snapped shut each time would lose the
// reader's place. Closed on each new visit.
const statsPageFolds = {};

// A section behind its heading, closed until the reader opens it. ``key`` names it in statsPageFolds.
function statsPageFold(key, title) {
  const fold = statsPageEl("details", "stats-section-fold");
  fold.open = Boolean(statsPageFolds[key]);
  fold.addEventListener("toggle", () => { statsPageFolds[key] = fold.open; });
  const summary = statsPageEl("summary");
  summary.append(statsPageEl("h3", "", title));
  fold.append(summary);
  return fold;
}

// Fork feature (stats redesign, arakasi1/sm-elite#232): a node had something in the period with a key-up, a QSO or
// its transmitter on; any other is named in the quiet line, and a hub gets a card only with something.
function statsPageActive(totals) {
  return Boolean(Number(totals?.keyups) || Number(totals?.qsos) || Number(totals?.tx_seconds));
}

// A card per hub that had something in the period: three tiles, its activity, its outside talkers.
function statsPageHubs(data) {
  const hubs = statsPageGroups(data).hubs.filter((id) => statsPageActive(data.current.total[id]));
  if (!hubs.length) return null;
  const section = statsPageSection("Hubs");
  for (const id of hubs) {
    const card = statsPageEl("article", "stats-hub");
    card.append(statsPageEl("h4", "", nodeName(id)));
    const metrics = [
      ["qsos", "QSOs", qsoNote(data.qso_quiet_seconds), statsPageCount],
      ["transmission_seconds", "Talk time", "How long the key-ups this hub heard directly lasted, outside talkers and kerchunks included",
        lengthLabel],
      // No QSOs, or only ones counted before their lengths were kept.
      ["qso_longest_seconds", "Longest QSO", "From the start of its first key-up to the end of its last",
        (seconds) => (Number(seconds) ? lengthLabel(seconds) : "—")],
    ];
    card.append(statsPageFigures(id, metrics, data));
    const activity = statsPageActivity(id, data);
    if (activity) card.append(activity);
    if (data.talkers?.enabled) {
      card.append(statsPageTalkers(id, data));
    } else {
      card.append(statsPageEl("p", "hint", STATS_PAGE_NO_HISTORY));
    }
    section.append(card);
  }
  return section;
}

// One hub's activity through the period: its timeline for a day, week or month (js/stats-timeline.js, #234); for a
// year, for now, QSOs by month on the scale of every hub's.
function statsPageActivity(id, data) {
  if (data.period !== "year") return statsTimeline(id, data);
  const top = statsPageTop(statsPageGroups(data).hubs, data, "qsos");
  return statsPageColumns(`QSOs by ${data.by === "month" ? "month" : "day"}`, id, data, "qsos", null, "QSOs", top);
}

// Fork feature (stats redesign, arakasi1/sm-elite#232): "Quiet this week: Event 2, DMR Bridge": every node with
// nothing in the period, in one line.
function statsPageQuiet(data) {
  const quiet = statsPageGroups(data).ids.filter((id) => !statsPageActive(data.current.total[id]));
  if (!quiet.length) return null;
  const noun = STATS_PAGE_NOUN[data.period];
  const running = data.start <= data.today && data.today <= data.end;
  const when = running ? (data.period === "day" ? "today" : `this ${noun}`) : `all ${noun}`;
  const line = statsPageEl("p", "stats-quiet");
  line.title = "No key-ups, no QSOs and no time on the air in this period";
  line.append(statsPageEl("strong", "", `Quiet ${when}:`), ` ${quiet.map((id) => nodeName(id)).join(", ")}`);
  return line;
}

// "7:45 PM" from "2026-12-07T19:45:00-07:00": the site's clock as written, whatever the browser's zone.
function statsPageClock(stamp) {
  return new Date(`${stamp.slice(0, 19)}Z`).toLocaleTimeString([], { timeZone: "UTC", hour: "numeric", minute: "2-digit" });
}

// Fork feature (run summaries, arakasi1/sm-elite#152): what was heard during each run of the scheduled links that ran in
// this period or the one before, newest first, so one week's run reads beside the last one's.
function statsPageRuns(data) {
  if (!data.runs) return null; // Fork feature (run summaries): only logged-in users are sent them
  const section = statsPageFold("runs", "Scheduled links"); // Fork feature (stats redesign, arakasi1/sm-elite#233)
  if (!data.runs.length) {
    section.append(statsPageEl("p", "hint", "No scheduled link ran in this period or the one before it."));
    return section;
  }
  // How each figure is counted is in its column's hover (stats redesign, arakasi1/sm-elite#233).
  section.querySelector("summary").title = "What was heard while each scheduled link was up";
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
      ["On each repeater", "Key-ups, kerchunks and RX time of the repeater's own receiver, which can't tell who is "
        + "talking, so key-ups don't say how many people took part"],
      ["Outside talkers", "Different outside nodes heard, never who they were: everyone who talks through the same node "
        + "counts as one"],
      ["No reply", `A key-up nobody answered within the quiet time: ${unansweredNote(data.qso_quiet_seconds)}`],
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

// Fork feature (stats redesign, arakasi1/sm-elite#232): the outside talkers on one node, by talk time: who, where
// from and a bar of their talk. The API sends no addresses.
function statsPageTalkers(id, data) {
  const wrap = statsPageEl("div", "stats-talkers");
  const linked = Boolean(state.boot?.network);
  const heading = statsPageEl("h5", "", "Outside talkers");
  heading.title = `${linked ? "Visitors, members and linked nodes" : "Visitors and members"} that talked, by talk time, `
    + "from the sessions that connected in this period";
  wrap.append(heading);
  const items = data.talkers.nodes?.[id] || [];
  const oldest = new Date(Date.now() - data.talkers.keep_days * 86400000).toISOString().slice(0, 10);
  const partial = data.current.from < oldest ? ` Connection history keeps ${data.talkers.keep_days} days, so older sessions are gone.` : "";
  if (!items.length) {
    wrap.append(statsPageEl("p", "hint", `No ${linked ? "visitor, member or linked node" : "visitor or member"} talked in this period.${partial}`));
    return wrap;
  }
  const list = statsPageEl("ol", "stats-talker-list");
  const top = Math.max(1, ...items.map((item) => Number(item.talk_seconds) || 0));
  for (const item of items) {
    const row = statsPageEl("li", "stats-talker");
    const who = statsPageEl("span", "stats-talker-who");
    who.append(statsPageEl("strong", "", item.remote));
    // An app user is a callsign, not a node number (outsideName in network.js): its description only says so.
    if (!/^\d+$/.test(item.remote)) who.append(" ", tag("app", "app-tag"));
    else if (item.desc) who.append(" ", statsPageEl("span", "stats-talker-desc", item.desc));
    const track = statsPageEl("span", "stats-track");
    const bar = statsPageEl("span", "stats-bar stats-main");
    bar.style.width = `${((Number(item.talk_seconds) || 0) / top) * 100}%`;
    track.append(bar);
    row.append(who, track, statsPageEl("span", "stats-row-value", lengthLabel(item.talk_seconds)));
    list.append(row);
  }
  wrap.append(list);
  if (partial) wrap.append(statsPageEl("p", "hint", partial.trim()));
  return wrap;
}

// Without roles there are no hubs; with connection history on, each node gets its talkers.
function statsPageTalkerSection(data) {
  if (state.boot.network) return null;
  const section = statsPageSection("Outside talkers");
  if (!data.talkers?.enabled) {
    section.append(statsPageEl("p", "hint", STATS_PAGE_NO_HISTORY));
    return section;
  }
  for (const id of statsPageGroups(data).others) {
    const block = statsPageTalkers(id, data);
    block.querySelector("h5").textContent = nodeName(id);
    section.append(block);
  }
  return section;
}
