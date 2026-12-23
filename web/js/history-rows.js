// Fork feature (History page, arakasi1/sm-elite#302): how the History page's two tables look, apart from what their tabs
// load (js/sessions.js, js/history-actions.js) and filter by (js/history.js). Each takes rows as the server sent them
// and returns a table. Where css/history.css stacks the rows and hides the head, data-label names a cell, data-none marks
// one with nothing to say, and data-more one that a phone shows once its row is open.
//
// Fork feature (readable log rows, arakasi1/sm-elite#308): an Action log row says what was done in words
// (js/history-phrases.js) and opens for the rest. On a phone a Connections row opens too, for what doesn't fit its three
// lines. A click anywhere on a row opens it; the keyboard has the button at its start.
//
// Loaded in any order: uses js/pages.js's pageEl, js/history-phrases.js and app.js's globals (nodeName, whenLabel,
// lengthLabel) only when called, and js/sessions.js's SESSION_CLASS_LABEL.

// toggled(line, open) is what a table does besides, when one of its rows opens or closes.
function historyTable(name, labels, toggled = () => {}) {
  const table = pageEl("table", { className: name });
  table.createTHead().insertRow().append(...labels.map((label) => pageEl("th", { textContent: label })));
  table.createTBody().addEventListener("click", (event) => {
    const line = event.target.closest("tr");
    const button = line.querySelector(".row-open");
    // Not on what an open row shows, nor at the end of selecting some of a row's text.
    if (!button || (!event.target.closest(".row-open") && String(getSelection()))) return;
    toggled(line, setRowOpen(line, !line.classList.contains("open")));
  });
  return table;
}

function setRowOpen(line, open) {
  line.classList.toggle("open", open);
  line.querySelector(".row-open").setAttribute("aria-expanded", String(open));
  return open;
}

// Puts the button in the row's first cell. `about` is the cell that says what the row is, for a screen reader.
let rowsMade = 0;
function addRowOpener(line, about) {
  rowsMade += 1;
  about.id = `history-about-${rowsMade}`;
  const button = pageEl("button", { id: `history-open-${rowsMade}`, type: "button", className: "row-open" });
  button.setAttribute("aria-label", "Details");
  button.setAttribute("aria-labelledby", `${button.id} ${about.id}`);
  button.setAttribute("aria-expanded", "false");
  line.cells[0].prepend(button);
}

const ACTION_RESULT = { done: "Done", refused: "Refused", failed: "Failed" };
// The open rows, by the entry's id: Load older and Refresh draw the table again.
const actionsOpen = new Set();

function actionRows(rows) {
  if (!document.querySelector("#history-table .actions")) actionsOpen.clear(); // the tab was just opened
  const entries = new Map();
  const toggled = (line, open) => {
    const row = entries.get(line);
    if (open) line.after(actionMore(row));
    else line.nextSibling.remove();
    actionsOpen[open ? "add" : "delete"](row.id);
  };
  const table = historyTable("actions", ["When", "Who", "What", "Result", "Detail"], toggled);
  for (const row of rows) {
    const line = table.tBodies[0].insertRow();
    entries.set(line, row);
    const what = pageEl("td", {}, ...actionPhrase(row));
    line.append(
      pageEl("td", {}, whenLabel(row.at)),
      pageEl("td", { textContent: row.user || "—" }),
      what,
      pageEl("td", {}, pageEl("span", { className: `result result-${row.result}`, textContent: ACTION_RESULT[row.result] ?? row.result })),
      pageEl("td", {}, pageEl("span", { className: "log-detail", textContent: actionDetail(row).short })),
    );
    addRowOpener(line, what);
    if (actionsOpen.has(row.id)) toggled(line, setRowOpen(line, true));
  }
  nameNodes(table);
  return table;
}

// What an open row shows under it. Only what there is: someone the server sends no address gets no line for one.
function actionMore(row) {
  const { said, commands } = actionDetail(row);
  const list = pageEl("dl");
  const add = (label, text, className = "") => {
    if (text) list.append(pageEl("dt", { textContent: label }), pageEl("dd", { textContent: text, className }));
  };
  add(commands.length > 1 ? "Commands" : "Command", commands.join("\n"), "log-command");
  add("Detail", said);
  add("From", row.peer);
  // As the filters, the search and the CSV know it, numbers and all.
  add("Logged as", [row.action, row.node, row.target].filter(Boolean).join(" · "));
  const cell = pageEl("td", { colSpan: 5 }, list);
  return pageEl("tr", { className: "log-more" }, cell);
}

// Whether a Connections answer has ISPs to show, and so owes DB-IP its credit.
function sessionsHaveIsp(data) {
  return Boolean(data.private && (data.isp || data.items.some((row) => row.isp)));
}

// `data` is the whole answer, since it says whether there are addresses and ISPs to show.
function sessionRows(data) {
  const labels = ["Connected", "Disconnected", "Length", "On", "Who", "Class", "Key-ups", "Talk"];
  if (data.private) labels.push("IP");
  const isp = sessionsHaveIsp(data);
  if (isp) labels.push("ISP");
  const table = historyTable("sessions", labels);
  for (const row of data.items) {
    const cells = [
      whenLabel(row.connected),
      "",
      lengthLabel(row.seconds),
      nodeName(row.node),
      "",
      SESSION_CLASS_LABEL[row.class] || row.class,
      row.keyups,
      row.talk_seconds ? lengthLabel(row.talk_seconds) : "—",
    ];
    if (data.private) cells.push(row.ip || "—");
    // Fork feature (ISP short names): the short name, with the full one on hover; the CSV keeps the full name.
    if (isp) cells.push(row.isp_short || row.isp || "—");
    const line = table.tBodies[0].insertRow();
    line.append(...cells.map((textContent, index) => {
      const cell = pageEl("td", { textContent });
      cell.dataset.label = labels[index];
      if (textContent === "—") cell.dataset.none = "";
      return cell;
    }));
    line.cells[1].append(pageEl("span", { textContent: row.active ? "Active" : whenLabel(row.disconnected) }));
    // Fork feature (open hubs, #251): why the open hub watch dropped it, for logged-in users only.
    if (row.drop_reason) line.cells[1].append(` (dropped: ${row.drop_reason})`);
    line.cells[4].append(pageEl("strong", { textContent: row.remote }), row.desc ? ` ${row.desc}` : "");
    // Fork feature (readable log rows): what a phone leaves for the open row.
    for (const cell of [row.active ? null : line.cells[1], line.cells[8], line.cells[9]]) if (cell) cell.dataset.more = "";
    addRowOpener(line, line.cells[4]);
    if (isp && row.isp && line.cells[9].textContent !== row.isp) line.cells[9].title = row.isp;
  }
  return table;
}
