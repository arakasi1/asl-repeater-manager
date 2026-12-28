// The Admin page's Schedule tab (#300): every scheduled action on the nodes the account may control, with a
// filter by node in the address. On a site with node roles it took the place of Schedule (advanced)… in each node's menu.
//
// The list and the form are the ones of the Schedule dialog (app.js), which the control bar of a site with no roles still
// opens, for operators too. The tab takes them out of the dialog; a page with the tab has no control bar to open it from.
//
// Loaded after js/pages.js, whose addPageTab lists it, and before app.js. Uses app.js's globals (state, api, nodeName,
// canCommand, schedule_state, schedulePart, showSchedule, editJob, scheduleStatus) only when called.

// opened: the tab has loaded since it was opened. typed: the form holds something not saved.
const scheduleTab = { opened: false, typed: false };

const scheduleTabForm = document.getElementById("schedule-form");
scheduleTabForm.addEventListener("input", () => { scheduleTab.typed = true; });
scheduleTabForm.addEventListener("reset", () => { scheduleTab.typed = false; }); // before each edit, and after each save

addPageTab("admin", {
  id: "schedule",
  label: "Schedule",
  role: "admin",
  params: ["node"],
  build(panel) {
    Object.assign(scheduleTab, { opened: false, typed: false });
    schedule_state.editing = null;
    const { parts } = schedule_state;
    parts.hidden = true; // until its lists are filled
    scheduleStatus("");
    schedulePart("schedule-status").setAttribute("role", "status");
    const node = pageEl("select", { id: "schedule-node" });
    node.addEventListener("change", () => setPageParams({ node: node.value }));
    if (state.boot.network) {
      panel.append(pageEl("p", { className: "hint" }, "Scheduled links, such as a weekly net, aren't listed here. They are under ",
        pageEl("strong", { textContent: "Scheduled links…" }), " in each node's menu on the dashboard."));
    }
    panel.append(
      pageEl("div", { className: "file-bar" }, pageEl("label", { className: "page-inline" }, "Node ", node),
        pageEl("span", { id: "schedule-count", className: "hint" })),
      parts,
    );
    fillScheduleNodes();
  },
  async load(stale) {
    const info = await api("/api/schedule");
    if (stale()) return;
    schedule_state.info = info;
    schedule_state.node = pageParam("node");
    fillScheduleNodes();
    countSchedule();
    showSchedule();
    // A form in use is left alone; otherwise it starts on the node picked.
    if (!scheduleTab.opened || (!scheduleTab.typed && !schedule_state.editing)) editJob(null);
    scheduleTab.opened = true;
    schedule_state.parts.hidden = false;
  },
  unsaved: () => (scheduleTab.typed ? "Discard the scheduled action you haven't saved?" : ""),
});

// The site's nodes that the account may control, any other that has an action, such as one since taken off the site, and
// the one asked for.
function fillScheduleNodes() {
  const asked = pageParam("node");
  const ids = new Set([...state.boot.nodes.map((item) => item.id).filter(canCommand), ...(schedule_state.info?.jobs || []).map((job) => job.node), asked]);
  ids.delete("");
  const select = document.getElementById("schedule-node");
  select.replaceChildren(new Option("All nodes", ""), ...[...ids].map((id) => new Option(nodeName(id), id)));
  select.value = asked;
}

function countSchedule() {
  const { jobs } = schedule_state.info;
  const shown = jobs.filter((job) => !schedule_state.node || job.node === schedule_state.node).length;
  const all = `${jobs.length} scheduled action${jobs.length === 1 ? "" : "s"}.`;
  document.getElementById("schedule-count").textContent = !jobs.length ? "" : schedule_state.node ? `${shown} of ${all}` : all;
}

// After a change to an action: the page's own load, with its errors and its time. Not when the tab was left meanwhile.
async function reloadScheduleTab() {
  if (pageState.tab?.id === "schedule") await pageLoad();
}
