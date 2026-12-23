// Fork feature (Admin page, arakasi1/sm-elite#298): the AllStar database tab, a node's Asterisk database, read-only. It
// was a tab of the System popup. The node is in the address, so a reload or a bookmark keeps it.
//
// Loaded after js/pages.js, whose addPageTab lists it. Uses app.js's globals (state, $, api, nodeName) only when called.

const DATABASE_SHOWN = 1000; // rows drawn: a big node's database holds many more
let databaseRows = [];

addPageTab("admin", {
  id: "database",
  label: "AllStar database",
  role: "admin",
  params: ["node"],
  build(panel) {
    databaseRows = [];
    const node = pageEl("select", { id: "db-node" }, ...databaseNodes(state.boot.nodes.map((item) => item.id)));
    node.addEventListener("change", () => setPageParams({ node: node.value }));
    const words = pageEl("input", { id: "db-filter", type: "search", placeholder: "Filter keys and values" });
    words.setAttribute("aria-label", "Filter database");
    words.addEventListener("input", renderDatabase);
    panel.append(
      pageEl("div", { className: "file-bar" }, pageEl("label", { className: "page-inline" }, "Node ", node), words),
      pageEl("p", { id: "db-count", className: "hint" }),
      pageEl("div", { id: "db-table", className: "page-table" }),
    );
  },
  async load(stale) {
    const asked = pageParam("node") || state.local;
    const data = await api(`/api/system/database?node=${encodeURIComponent(asked)}`);
    if (stale()) return;
    // The server's list also has the nodes that are kept out of the menus.
    $("db-node").replaceChildren(...databaseNodes(data.nodes));
    $("db-node").value = data.node;
    databaseRows = data.rows;
    renderDatabase();
  },
});

function databaseNodes(ids) {
  return ids.map((id) => new Option(nodeName(id), id));
}

function renderDatabase() {
  const words = $("db-filter").value.toLowerCase().split(/\s+/).filter(Boolean);
  const rows = databaseRows.filter((row) => {
    const hay = `${row.key} ${row.value}`.toLowerCase();
    return words.every((word) => hay.includes(word));
  });
  $("db-count").textContent = `${rows.length} of ${databaseRows.length} entries. Read-only.`;
  const table = document.createElement("table");
  const head = table.createTHead().insertRow();
  for (const label of ["Key", "Value"]) head.append(pageEl("th", { textContent: label }));
  const body = table.createTBody();
  for (const row of rows.slice(0, DATABASE_SHOWN)) {
    const line = body.insertRow();
    line.insertCell().textContent = row.key;
    line.insertCell().textContent = row.value;
  }
  $("db-table").replaceChildren(table);
}
