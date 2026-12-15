// Fork feature (Advanced controls). With node roles configured, managers act
// through the verbs (js/verbs.js) and never see the old control bar. Admins
// open it from Settings ▾ → Advanced controls…, a popup holding the bar
// (Connect, Monitor, Local monitor, Disconnect, Disconnect all, DTMF, More
// commands, Who can connect), so it takes no row on the page. Announce and
// Schedule move to a menu on each hub card, with that hub as the node, and
// Schedule also to each repeater tile's menu (js/verbs.js). The
// server refuses Disconnect all and DTMF to non-admins.
//
// Loaded after verbs.js and before app.js; uses app.js globals (state, $, api,
// canCommand, setLocalNode, openSounds, openSchedule, ...) and verbs.js's
// menuItem only when called.
// renderControl calls clearAdvanced and foldAdvanced; network.js calls fillHubMenu once per hub card.

// Closing loses nothing: the target and the checkboxes live in state, and the bar is rebuilt from it.
popup(document.getElementById("advanced-dialog"), { unsaved: () => false });
document.getElementById("advanced-btn").addEventListener("click", () => $("advanced-dialog").showModal());

// renderControl's first step on a site with roles. Only foldAdvanced offers the popup
// again, so a non-admin, or an admin with no node here to control, gets no menu item.
function clearAdvanced() {
  $("advanced-btn").hidden = true;
  $("advanced-controls").replaceChildren();
}

// Moves the control bar renderControl just built into the popup. The fields
// keep their ids, so Find a node and Favorites still fill them.
function foldAdvanced(bar) {
  $("advanced-controls").replaceChildren(...bar.children);
  bar.hidden = true;
  $("advanced-btn").hidden = false;
}

// ---- The hub card menu: Announce and Schedule on this hub ----

function fillHubMenu(card, id) {
  if (!canCommand(id)) return;
  const menu = document.createElement("details");
  menu.className = "menu hub-menu";
  const summary = document.createElement("summary");
  summary.textContent = "More";
  summary.title = `Announce and scheduled changes on ${nodeLabel(id) || id}`;
  const panel = document.createElement("div");
  panel.className = "menu-panel";
  panel.setAttribute("role", "menu");
  panel.append(
    menuItem("Announce", "", menu, () => announceOn(id)),
    ...(admin() ? [menuItem("Schedule", "", menu, () => scheduleOn(id))] : []), // operators have Scheduled links… only
  );
  menu.append(summary, panel);
  menu.addEventListener("click", (event) => event.stopPropagation());
  menu.addEventListener("toggle", () => {
    if (!menu.open) return;
    for (const other of document.querySelectorAll("details.menu[open]")) {
      if (other !== menu) other.open = false;
    }
  });
  card.querySelector(".hub-actions").append(menu);
}

async function announceOn(hub) {
  if (!setLocalNode(hub)) return;
  sounds_state.node = hub;
  await openSounds();
  if (!$("sounds-dialog").open) return;
  // This hub is the node; the dialog's node picker would only invite a slip.
  $("sounds-node-wrap").hidden = true;
  helperNote(sounds_state.info?.helper === false);
}

// Shown to admins when the root helper can't save files on this server, in
// place of the Save and Upload controls the server has turned off.
function helperNote(show) {
  let note = $("sounds-helper-note");
  if (!note) {
    note = document.createElement("p");
    note.id = "sounds-helper-note";
    note.className = "hint";
    note.textContent = "Saving and uploading announcements need SM-Elite's root helper, which is off on this server "
      + "([admin] enabled = no, or its sudoers rule is missing). Typed speech and the sounds listed here still play.";
    $("sound-upload").before(note);
  }
  note.hidden = !show;
}

// Opens the schedule with this node picked: from a hub card's More, a repeater tile's ⋯ (js/verbs.js) or a ⚠.
async function scheduleOn(id) {
  if (!setLocalNode(id)) return;
  await openSchedule();
}
