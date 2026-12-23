// Fork feature (Admin page, arakasi1/sm-elite#298): the Action log tab, who changed what and when. It was a tab of the
// System popup, and stays here until the History page takes it. The range, filters, search and CSV are worked out on the
// server.
//
// Loaded after js/pages.js, whose addPageTab lists it. Uses app.js's globals ($, api, BASE, whenLabel) and js/expiry.js's
// throwRefused only when called.

const ACTIONS_PAGE = 200;
const ACTIONS_RANGES = [
  ["1", "Past hour"], ["3", "Past 3 hours"], ["12", "Past 12 hours"], ["24", "Past 24 hours"],
  ["48", "Past 48 hours"], ["168", "Past 7 days"], ["", "Everything kept"],
];
const ACTIONS_FILTERS = {
  user: ["User", [["", "Any user"]]],
  action: ["Action", [["", "Any action"]]],
  node: ["Node", [["", "Any node"]]],
  result: ["Result", [["", "Any result"], ["done", "Done"], ["refused", "Refused"], ["failed", "Failed"]]],
};
const actionsShown = { items: [], more: false, keepDays: 0 };

addPageTab("admin", {
  id: "actions",
  label: "Action log",
  role: "admin",
  build: buildActions,
  load: (stale) => loadActions(stale),
});

function buildActions(panel) {
  const select = (id, label, options) => {
    const list = pageEl("select", { id }, ...options.map(([value, text]) => new Option(text, value)));
    list.setAttribute("aria-label", label);
    list.addEventListener("change", () => pageLoad());
    return list;
  };
  const range = select("actions-range", "Time range", ACTIONS_RANGES);
  range.value = "24";
  const filters = Object.entries(ACTIONS_FILTERS).map(([key, [label, options]]) => select(`actions-${key}`, label, options));
  const search = pageEl("input", { id: "actions-filter", type: "search", placeholder: "Search user, action, node, detail, or address" });
  search.setAttribute("aria-label", "Search the action log");
  let typing = null;
  search.addEventListener("input", () => {
    clearTimeout(typing);
    typing = setTimeout(() => { if (search.isConnected) pageLoad(); }, 300);
  });
  const csv = pageEl("button", { type: "button", className: "ghost", textContent: "Download CSV" });
  csv.addEventListener("click", downloadActions);
  const older = pageEl("button", { id: "actions-older", type: "button", className: "ghost", textContent: "Load older", hidden: true });
  older.addEventListener("click", () => pageLoad((stale) => loadActions(stale, true)));
  panel.append(
    pageEl("div", { className: "file-bar actions-bar" }, range, ...filters),
    pageEl("div", { className: "file-bar" }, search, csv),
    pageEl("p", { id: "actions-count", className: "hint" }),
    pageEl("div", { id: "actions-table", className: "page-table" }),
    pageEl("div", { className: "file-bar" }, older),
  );
}

// The range, dropdowns and search as a query string, shared by the table and the CSV download.
function actionsQuery() {
  const params = new URLSearchParams();
  if ($("actions-range").value) params.set("hours", $("actions-range").value);
  for (const key of Object.keys(ACTIONS_FILTERS)) {
    if ($(`actions-${key}`).value) params.set(key, $(`actions-${key}`).value);
  }
  const words = $("actions-filter").value.trim();
  if (words) params.set("q", words);
  return params;
}

async function loadActions(stale, older = false) {
  const last = older ? actionsShown.items.at(-1) : null;
  const params = actionsQuery();
  params.set("limit", ACTIONS_PAGE);
  // The exact time and id of the last row, so rows at the same moment are neither repeated nor skipped.
  if (last) {
    params.set("before", last.at);
    params.set("before_id", last.id);
  }
  const data = await api(`/api/actions?${params}`);
  if (stale()) return;
  actionsShown.items = older ? actionsShown.items.concat(data.items) : data.items;
  actionsShown.more = data.items.length === ACTIONS_PAGE;
  actionsShown.keepDays = data.keep_days;
  // The range's longest choice, and the filter lists for this range.
  $("actions-range").querySelector('option[value=""]').textContent = `Past ${data.keep_days} days`;
  if (!older) fillActionChoices(data.choices);
  renderActions();
}

// The users, actions and nodes seen in the range.
function fillActionChoices(choices) {
  const lists = { user: choices.users, action: choices.actions, node: choices.nodes };
  for (const [key, values] of Object.entries(lists)) {
    const select = $(`actions-${key}`);
    const current = select.value;
    // Keep the chosen value listed even when the range no longer has it.
    const names = current && !values.includes(current) ? [current, ...values] : values;
    select.replaceChildren(select.options[0], ...names.map((name) => new Option(name, name)));
    select.value = current;
  }
}

function renderActions() {
  const rows = actionsShown.items;
  const more = actionsShown.more ? " Load older for more." : "";
  $("actions-count").textContent = `${rows.length} ${rows.length === 1 ? "entry" : "entries"}.${more} Entries are kept for ${actionsShown.keepDays} days.`;
  $("actions-older").hidden = !actionsShown.more;
  const table = document.createElement("table");
  const head = table.createTHead().insertRow();
  for (const label of ["When", "User", "Action", "Result", "Node", "Target", "Detail", "From"]) head.append(pageEl("th", { textContent: label }));
  const body = table.createTBody();
  for (const row of rows) {
    const line = body.insertRow();
    line.insertCell().textContent = whenLabel(row.at);
    line.insertCell().textContent = row.user || "—";
    line.insertCell().textContent = row.action;
    const result = line.insertCell();
    result.textContent = row.result;
    result.className = `result-${row.result}`;
    for (const key of ["node", "target", "detail", "peer"]) line.insertCell().textContent = row[key];
  }
  $("actions-table").replaceChildren(table);
}

async function downloadActions() {
  try {
    const response = await fetch(`${BASE}/api/actions.csv?${actionsQuery()}`, { credentials: "same-origin" });
    if (!response.ok) await throwRefused(response); // Fork fix (login expiry): js/expiry.js
    const match = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") || "");
    const link = document.createElement("a");
    link.href = URL.createObjectURL(await response.blob());
    link.download = match ? match[1] : "sm-elite-action-log.csv";
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 10000);
  } catch (error) {
    $("actions-count").textContent = error.message;
  }
}
