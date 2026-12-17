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
    menuItem("Who can connect…", "", menu, () => accessOn(id)),
    ...(admin() ? [menuItem("Schedule (advanced)…", "", menu, () => scheduleOn(id))] : []), // operators have Scheduled links…, and Schedule… in Announce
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

// Who can connect for this hub. Operators add and remove nodes on its allow list; the rest is for admins, which
// the server decides (access_post in smelite/server.py).
async function accessOn(hub) {
  if (setLocalNode(hub)) await openAccess();
}

// Whether this user may take ``target`` off ``which`` list ("allow" or "deny") of the open Who can connect. An operator
// may on a hub's allow list, but not one of the site's own nodes, nor the last entry, which turns the list off.
function mayRemoveAccess(which, target, entries) {
  return admin() || (networkNode(state.access.node)?.role === "hub" && which === "allow" && entries > 1 && !networkNode(target));
}

// The dialog on a site with roles: the node by name, and for an operator a form that only adds to the allow list.
function fitAccess(node, allow) {
  if (!state.boot?.network) return;
  $("access-title").textContent = `Who can connect to ${nodeName(node)}`;
  const form = $("access-form");
  const adds = admin() || allow.length > 0;
  form.hidden = !adds;
  for (const field of [form.list, form.disconnect]) field.closest("label").hidden = !admin();
  $("access-readonly").hidden = admin();
  $("access-readonly").textContent = adds
    ? "You can add and remove nodes and callsigns on the allow list. Only admins can remove the site's own nodes, change the deny list or turn the allow list off."
    : "The allow list is off while it is empty. Only admins can turn it on or change the deny list.";
}

// Where a sound plays, for the radio buttons ``name`` in ``root``: a hub has no radio worth playing to alone, so it
// offers only its links. Leaving a hub goes back to the node's own radio; otherwise the choice is left as it is.
function fitPlayScope(root, name, node) {
  const only = networkNode(node)?.role === "hub";
  const local = root.querySelector(`input[name=${name}][value=local]`);
  const label = local.closest("label");
  if (only) root.querySelector(`input[name=${name}][value=links]`).checked = true;
  else if (label.hidden) local.checked = true;
  label.hidden = only;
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

// Play or Speak. When an outside node would hear it, the server asks first; a yes goes back with the nodes it named,
// so a link that came up meanwhile is asked about again. Returns null when the answer is no.
async function askToPlay(path, body) {
  try {
    return await api(path, { method: "POST", body });
  } catch (error) {
    if (!error.data?.confirm) throw error;
    if (!confirm(error.data.confirm)) {
      soundsStatus("Not played.");
      return null;
    }
    return askToPlay(path, { ...body, confirmed: error.data.nodes });
  }
}

// Shown when the root helper can't save files on this server, in place of
// the Save, Edit, Delete and Upload controls the server has turned off.
function helperNote(show) {
  let note = $("sounds-helper-note");
  if (!note) {
    note = document.createElement("p");
    note.id = "sounds-helper-note";
    note.className = "hint";
    note.textContent = "Saving, editing and uploading messages need the dashboard's root helper, which is off on this server "
      + "([admin] enabled and [sounds] uploads are both no, or its sudoers rule is missing). Typed speech and the messages listed here still play.";
    $("sound-upload").before(note);
  }
  note.hidden = !show;
}

// Opens the schedule with this node picked: from a hub card's More, a repeater tile's ⋯ (js/verbs.js) or a ⚠.
async function scheduleOn(id) {
  if (!setLocalNode(id)) return;
  $("schedule-dialog").querySelector("h2").textContent = "Schedule (advanced)"; // as its menu item, on a site with roles
  await openSchedule();
}
