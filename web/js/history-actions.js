// Fork feature (History page, arakasi1/sm-elite#302): the Action log tab, who changed what and when. It was a tab of the
// System popup, then of the Admin page (#298). The server decides who may read it, and gives operators only the actions they
// may see, with no address (#303); `role` only hides what it refuses.
//
// Loaded after js/history.js, whose addHistoryTab lists it. Uses app.js's globals ($, api, admin) and js/history-rows.js's
// actionRows only when called.

const ACTIONS_PAGE = 200;
const actionsShown = { items: [], more: false };

addHistoryTab({
  id: "actions",
  label: "Action log",
  role: "operator",
  what: "What people and the dashboard did or tried to do, and how it went.",
  // By number: the server searches what is stored, not the names and phrases that the rows show (#308).
  search: () => `user, action, node number, ${admin() ? "detail, or address" : "or detail"}`,
  longest: [HISTORY_EVERYTHING, "Everything kept"],
  filters: {
    user: { label: "User", any: "Any user" },
    action: { label: "Action", any: "Any action" },
    node: { label: "Node", any: "Any node" },
    result: { label: "Result", any: "Any result", options: () => [["done", "Done"], ["refused", "Refused"], ["failed", "Failed"]] },
  },
  csv: ["/api/actions.csv", "sm-elite-action-log.csv"],
  foot: () => {
    const older = pageEl("button", { id: "history-older", type: "button", className: "ghost", textContent: "Load older", hidden: true });
    older.addEventListener("click", () => pageLoad((stale) => loadActions(stale, true)));
    return pageEl("div", { className: "file-bar" }, older);
  },
  load: (stale) => loadActions(stale),
});

async function loadActions(stale, older = false) {
  const last = older ? actionsShown.items.at(-1) : null;
  const query = historyQuery();
  query.set("limit", ACTIONS_PAGE);
  // The exact time and id of the last row, so rows at the same moment are neither repeated nor skipped.
  if (last) {
    query.set("before", last.at);
    query.set("before_id", last.id);
  }
  const data = await api(`/api/actions?${query}`);
  if (stale()) return;
  actionsShown.items = older ? actionsShown.items.concat(data.items) : data.items;
  actionsShown.more = data.items.length === ACTIONS_PAGE;
  setHistoryKept(data.keep_days);
  if (!older) {
    // The users, actions and nodes seen in the range.
    setHistoryChoices("user", data.choices.users);
    setHistoryChoices("action", data.choices.actions);
    setHistoryChoices("node", data.choices.nodes);
  }
  const rows = actionsShown.items;
  const more = actionsShown.more ? " Load older for more." : "";
  $("history-count").textContent = `${rows.length} ${rows.length === 1 ? "entry" : "entries"}.${more} Entries are kept for ${data.keep_days} days.`;
  $("history-table").replaceChildren(actionRows(rows));
  $("history-older").hidden = !actionsShown.more;
}
