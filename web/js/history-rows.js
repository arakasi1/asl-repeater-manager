// Fork feature (History page, arakasi1/sm-elite#302): how the History page's two tables look, apart from what their tabs
// load (js/sessions.js, js/history-actions.js) and filter by (js/history.js). Each takes rows as the server sent them
// and returns a table. Where css/history.css stacks the rows and hides the head, data-label names a cell and data-none marks
// one with nothing to say.
//
// Loaded in any order: uses js/pages.js's pageEl and app.js's globals (nodeName, whenLabel, lengthLabel) only when
// called, and js/sessions.js's SESSION_CLASS_LABEL.

function historyTable(name, labels) {
  const table = pageEl("table", { className: name });
  table.createTHead().insertRow().append(...labels.map((label) => pageEl("th", { textContent: label })));
  table.createTBody();
  return table;
}

function actionRows(rows) {
  const table = historyTable("actions", ["When", "User", "Action", "Result", "Node", "Target", "Detail", "From"]);
  for (const row of rows) {
    const cells = [whenLabel(row.at), row.user || "—", row.action, row.result, row.node, row.target, row.detail, row.peer];
    const line = table.tBodies[0].insertRow();
    line.append(...cells.map((textContent) => pageEl("td", { textContent })));
    line.cells[3].className = `result-${row.result}`;
  }
  return table;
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
    if (isp && row.isp && line.cells[9].textContent !== row.isp) line.cells[9].title = row.isp;
  }
  return table;
}
