// Fork feature (node choice in Settings, arakasi1/sm-elite#216): on a site with hubs and the map on, the maps are the
// page, so the row of node buttons above them moves into Settings → Nodes, a dialog. The buttons are app.js's own
// (#node-nav, moved, not rebuilt), so menu groups, the labeled buttons, the first click showing only that node and a
// #1993 address all work as before. While some nodes are left out, a notice where the row was says so, with a button
// that shows them all again. Sites with the map off or without roles keep the row and get no notice.
//
// Loaded before app.js; uses its globals ($, state, allNodeIds, sameNodes, selectNodes) and hub-tabs.js's hubTabsOn only
// when called. app.js's renderNav calls paintNodeChoice after each draw of the buttons. css/node-choice.css styles it.

// pressed: the index of the button a click just went to, whose focus renderNav's rebuild takes away.
const nodeChoice = { wired: false, pressed: -1 };

function paintNodeChoice() {
  if (!hubTabsOn()) return; // js/hub-tabs.js: hubs and the map on, and not the map-only page
  const nav = $("node-nav");
  if (!nodeChoice.wired) wireNodeChoice(nav);
  const all = allNodeIds();
  const every = sameNodes(state.selected, all);
  const notice = $("nodes-notice");
  notice.hidden = every;
  notice.querySelector(".nodes-count").textContent = `Showing ${state.selected.length} of ${all.length} nodes, chosen in Settings → Nodes.`;
  $("nodes-all").hidden = every;
  // The keyboard stays on the button it pressed, in the dialog, rather than falling out to the page.
  if (nodeChoice.pressed >= 0) nav.children[nodeChoice.pressed]?.focus();
  nodeChoice.pressed = -1;
}

function wireNodeChoice(nav) {
  nodeChoice.wired = true;
  const dialog = $("nodes-dialog");
  dialog.querySelector(".hint").after(nav);
  nav.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    nodeChoice.pressed = button ? [...nav.children].indexOf(button) : -1;
  }, true);
  const showAll = () => selectNodes(allNodeIds());
  $("nodes-all").addEventListener("click", () => {
    nodeChoice.pressed = 0; // the button hides as it works: the keyboard goes to the first node button
    showAll();
  });
  // The notice goes as it works: the keyboard goes to Settings, where the choice is made.
  $("nodes-notice").querySelector("button").addEventListener("click", () => {
    showAll();
    $("settings-menu").querySelector("summary").focus();
  });
  const item = $("nodes-btn");
  item.hidden = false;
  item.addEventListener("click", () => dialog.showModal());
}
