// Fork feature (History page, arakasi1/sm-elite#302): what the History page's two tabs share: the line that says what a
// tab records, its search, filters and CSV, and the header's History link. The page's frame is js/pages.js's. The tabs
// are js/sessions.js (Connections) and js/history-actions.js (Action log), which say what they filter by and load it;
// js/history-rows.js draws their rows.
//
// The address holds the filters, so a filtered tab can be bookmarked and shared: the controls are set from it, and every
// request is made from it. The filtering itself is the server's.
//
// Loaded after js/pages.js and before the tabs. Uses app.js's globals ($, state, loginRequired, nodeName) only when called.

const HISTORY_RANGES = [
  ["1", "Past hour"], ["3", "Past 3 hours"], ["12", "Past 12 hours"], ["24", "Past 24 hours"],
  ["48", "Past 48 hours"], ["168", "Past 7 days"],
];
const HISTORY_USUAL_RANGE = "24"; // left out of the address
const HISTORY_EVERYTHING = "all"; // a range without an end: "hours" isn't asked for

// Adds a tab. Besides what js/pages.js takes (id, label, role, available, load):
//   what      the line that says what it records.
//   search    () => what its search looks in.
//   longest   the last choice of the time range, [hours or HISTORY_EVERYTHING, label].
//   filters   { name: { label, any, options } }, by name in the address and for the server. any is the choice that leaves
//             it out. options () => [[value, label], ...]; without it, they come with each answer (setHistoryChoices).
//   csv       [route, file name for want of the server's].
//   foot      () => what goes under the table.
function addHistoryTab({ what, search, longest, filters, csv, foot, ...tab }) {
  addPageTab("history", {
    ...tab,
    params: ["hours", ...Object.keys(filters), "q"],
    build: (panel) => buildHistory(panel, { what, search, longest, filters, csv, foot }),
  });
}

// The header's link: only for someone who has a tab there.
function wireHistory() {
  const link = $("history-link");
  link.hidden = loginRequired() || !pageGroups("history").some(([, tabs]) => tabs.some(pageMaySee));
  if (pageView === "history") link.setAttribute("aria-current", "page");
}

function buildHistory(panel, { what, search, longest, filters, csv, foot }) {
  const { tab } = pageState;
  const range = { label: "Time range", any: "", options: () => [...HISTORY_RANGES, longest] };
  const selects = Object.entries({ hours: range, ...filters }).map(([name, filter]) => historySelect(name, filter));

  const words = pageEl("input", { id: "history-q", type: "search", placeholder: `Search ${search()}`, value: pageParam("q") });
  words.setAttribute("aria-label", `Search ${tab.label}`);
  let typing = 0;
  const searched = () => {
    clearTimeout(typing);
    const typed = words.value.trim();
    // A search still waiting when another tab opens isn't that tab's.
    if (pageState.tab === tab && words.isConnected && typed !== pageParam("q")) setPageParams({ q: typed });
  };
  words.addEventListener("input", () => {
    clearTimeout(typing);
    typing = setTimeout(searched, 300);
  });
  words.addEventListener("change", searched); // Enter, or on to another control such as the CSV: no need to wait

  // On a phone only: css/history.css folds the filters away behind it.
  const fold = pageEl("button", { id: "history-fold", type: "button", className: "ghost" });
  fold.setAttribute("aria-controls", "history-filters");
  fold.setAttribute("aria-expanded", "false");
  fold.addEventListener("click", () => {
    fold.setAttribute("aria-expanded", String(fold.getAttribute("aria-expanded") !== "true"));
  });
  const download = pageEl("button", { type: "button", className: "ghost" },
    pageEl("span", { textContent: "Download " }), "CSV"); // a phone shows only CSV: css/history.css
  download.addEventListener("click", () => downloadHistory(...csv));

  panel.append(
    pageEl("p", { className: "hint", textContent: what }),
    pageEl("div", { className: "file-bar history-bar" }, words, fold, download),
    pageEl("div", { id: "history-filters", className: "file-bar" }, ...selects),
    pageEl("p", { id: "history-count", className: "hint" }),
    pageEl("div", { id: "history-table", className: "page-table" }),
    foot(),
  );
  // What the address asked for and this site doesn't have, such as a removed node, isn't filtered by: it goes.
  setPageParams(Object.fromEntries(selects.map((select) => [select.name, historyChosen(select)])), { load: false });
  sayHistoryFilters();
}

function historySelect(name, { label, any, options }) {
  const choices = options?.() ?? [];
  const select = pageEl("select", { id: `history-${name}`, name });
  if (any) select.append(new Option(any, ""));
  select.append(...choices.map(([value, text]) => new Option(text, value)));
  select.setAttribute("aria-label", label);
  const asked = pageParam(name) || (name === "hours" ? HISTORY_USUAL_RANGE : "");
  // Its choices come with the answer, which waits on this one.
  if (asked && !options) select.append(historyOption(name, asked));
  select.value = asked;
  if (select.selectedIndex < 0) select.value = name === "hours" ? HISTORY_USUAL_RANGE : "";
  select.addEventListener("change", () => {
    setPageParams({ [name]: historyChosen(select) });
    sayHistoryFilters();
  });
  return select;
}

// A choice that came with an answer: a node goes by its name, as in Connections' list.
function historyOption(name, value) {
  return new Option(name === "node" ? nodeName(value) : value, value);
}

// What a dropdown puts in the address: nothing for the usual choice.
function historyChosen(select) {
  return select.name === "hours" && select.value === HISTORY_USUAL_RANGE ? "" : select.value;
}

// The fold says what is folded away: the time range, and how many other filters are on.
function sayHistoryFilters() {
  const [range, ...others] = $("history-filters").querySelectorAll("select");
  const on = others.filter((select) => select.value).length;
  $("history-fold").textContent = `Filters: ${range.selectedOptions[0].textContent}${on ? ` +${on}` : ""}`;
}

// The values a filter without options of its own can take, from the answer.
function setHistoryChoices(name, values) {
  const select = $(`history-${name}`);
  const current = select.value;
  // Keep the chosen value listed even when the range no longer has it.
  const names = current && !values.includes(current) ? [current, ...values] : values;
  select.replaceChildren(select.options[0], ...names.map((value) => historyOption(name, value)));
  select.value = current;
}

// How far back everything kept goes, once the answer says so.
function setHistoryKept(days) {
  $("history-hours").querySelector(`option[value="${HISTORY_EVERYTHING}"]`).textContent = `Past ${days} days`;
  sayHistoryFilters();
}

// The address's filters as the server takes them, for the table and the CSV.
function historyQuery() {
  const query = new URLSearchParams();
  for (const name of pageState.tab.params) {
    const value = pageParam(name) || (name === "hours" ? HISTORY_USUAL_RANGE : "");
    if (value && !(name === "hours" && value === HISTORY_EVERYTHING)) query.set(name, value);
  }
  return query;
}

async function downloadHistory(route, name) {
  try {
    await pageDownload(`${route}?${historyQuery()}`, name);
  } catch (error) {
    $("history-count").textContent = error.message;
  }
}
