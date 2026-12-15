// Fork feature (Find & favorites drawer). On a site with node roles, Last heard
// gets the right column to itself: Find a node and Favorites move into a drawer,
// a <dialog> sliding in from the right, opened from the header's "Find &
// favorites" button. popups.js closes it (✕, Escape, a click outside) and sends
// focus back to the button. The panels are moved, not rebuilt, so app.js keeps
// filling them by id. While the drawer is shut the server doesn't ask about
// favorites at all (js/favorites-shown.js), unless a Link to or Move picker is
// open, so the button carries no activity.
//
// Loaded before app.js, and uses its globals (state, $, operator) only when called.

// The one switch for which sites get the drawer: today, only sites with node roles.
function drawerLayout() {
  return Boolean(state.boot?.network);
}

function wireDrawer() {
  if (!drawerLayout()) return;
  const drawer = $("drawer");
  drawer.append($("finder"), $("favorites"));
  document.body.classList.add("drawer-layout");
  // Closing the drawer loses nothing: its fields keep what was typed until it opens again.
  popup(drawer, { unsaved: () => false });
  // Escape in a search with text clears it, as it does outside the drawer; the next one closes.
  drawer.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && event.target.id === "finder-q" && event.target.value) event.preventDefault();
  }, true);
  $("drawer-btn").addEventListener("click", () => drawer.showModal());
  paintDrawer();
}

// Fork feature (favorites on sites with roles, arakasi1/sm-elite#132). The drawer is for watching:
// linking happens on the hub cards and repeater tiles, where it's plain which node does it. A
// connect from here would go from the folded control bar's local node, which operators never
// chose and can't see. So nothing in the drawer connects, and only an admin's click fills
// Advanced controls' Target. Without the drawer (no roles), click, double-click and Connect stay.
function drawerConnects() {
  return !drawerLayout();
}

function drawerTargets() {
  return !drawerLayout() || admin();
}

// Which of our nodes a favorite is linked to, by label: "in Event 2" for a hub, "on Mesa Peak"
// for anything else, in nodes.ini order, from the same snapshots as the linked colour.
function linkedWhere(id) {
  if (!drawerLayout()) return "";
  const places = [];
  for (const node of state.boot.nodes || []) {
    if (!state.selected.includes(node.id)) continue;
    const conns = state.nodes.get(node.id)?.conns || [];
    if (!conns.some((conn) => String(conn.node) === String(id))) continue;
    places.push(`${node.role === "hub" ? "in" : "on"} ${node.label || node.id}`);
  }
  return places.join(", ");
}

// Marks a Favorites node cell linked or not, and on a site with roles says where, above any "… only" line.
function markFavoriteLinked(cell, id, linked) {
  cell.classList.toggle("linked", linked);
  cell.querySelector(".linked-where")?.remove();
  const where = linked ? linkedWhere(id) : "";
  if (!where) return;
  const note = document.createElement("span");
  note.className = "linked-where";
  note.textContent = where;
  const only = cell.querySelector(".only-where");
  if (only) only.before(note);
  else cell.append(note);
}

// Fork feature (per-node favorites, arakasi1/sm-elite#136). On a site with roles, an entry in one node's section
// says so on a muted line under its number, "Event 2 only", by the node's label (its number when the page has no
// label for it). Without roles, the Name cell's "· 1995 only" stays as it was (app.js).
function favoriteOnlyLine(item) {
  if (!drawerLayout() || !item.only) return [];
  const line = document.createElement("span");
  line.className = "only-where";
  line.textContent = `${nodeLabel(item.only) || item.only} only`;
  line.title = `Offered only in ${nodeName(item.only)}'s Link to or Move picker`;
  return [line];
}

// Called whenever Favorites or their activity change.
function paintDrawer() {
  if (!drawerLayout()) return;
  // Find a node and Favorites are for users who can control a node (applyDisplay).
  $("drawer-btn").hidden = !operator();
}

// Fork feature (per-node favorites, arakasi1/sm-elite#134). On a site with node roles, Add and Add
// heading can show an entry on one of our nodes only (its [<node>] section), so a per-hub list doesn't
// clutter the other cards' pickers. One "Show on" choice in the Favorites header serves both. It lists
// only the nodes this account may control, and the server checks the same. The choice holds across
// reloads of the list until an Add or Add heading succeeds, then goes back to every node.
let favoritesShowOnChoice = "";

function favoritesShowOnNodes() {
  if (!state.boot?.network || !operator()) return [];
  return (state.boot.nodes || []).filter((node) => canCommand(node.id));
}

// The header's "Show on" control, or nothing on a site without roles.
function favoritesShowOn() {
  const nodes = favoritesShowOnNodes();
  if (!nodes.length) return [];
  const select = document.createElement("select");
  select.id = "fav-show-on";
  select.title = "Show the entry you add on every node, or in one node's Link to or Move picker only";
  select.append(new Option("All", ""));
  for (const node of nodes) select.append(new Option(nodeName(node.id), node.id));
  select.value = favoritesShowOnChoice;
  favoritesShowOnChoice = select.value; // "" when the chosen node is no longer listed
  select.addEventListener("change", () => { favoritesShowOnChoice = select.value; });
  const label = document.createElement("label");
  label.className = "fav-show-on";
  label.append("Show on ", select);
  return [label];
}

// What an Add or Add heading sends: a section only when one node is chosen.
function favoritesShowOnBody() {
  return favoritesShowOnChoice ? { section: favoritesShowOnChoice } : {};
}

function favoritesShowOnDone() {
  favoritesShowOnChoice = "";
  const select = $("fav-show-on");
  if (select) select.value = "";
}

// Edit list's Show on (arakasi1/sm-elite#136), on a site with roles only: where the entry belongs, All or one node by
// its label, as a menu of All and the nodes this account may control, the same list as the header's. An entry in a
// section the menu doesn't offer (a menu = no node, one this account can't control, or one that isn't ours) shows it
// too, so the menu reads right. Choosing another moves the entry to the end of that section; the server checks the
// old and the new node.
function favoritesShowOnColumn() {
  return drawerLayout() && operator();
}

function favoritesShowOnMenu(item, section, locked, onChange) {
  const select = document.createElement("select");
  select.dataset.edit = "show-on";
  select.setAttribute("aria-label", `Show ${item.node || `the heading ${item.label}`} on`);
  select.append(new Option("All", "general"));
  for (const node of favoritesShowOnNodes()) select.append(new Option(nodeLabel(node.id) || node.id, node.id));
  if (![...select.options].some((option) => option.value === section)) {
    select.append(new Option(nodeLabel(section) || section, section));
  }
  select.value = section;
  select.disabled = Boolean(locked);
  select.title = locked || "Show this entry on every node, or in one node's Link to or Move picker only";
  select.addEventListener("change", () => onChange(select.value).then((done) => { if (!done) select.value = section; }));
  return select;
}

// Why Edit list can't change an entry, or "" when it can. The server's rule: on a site with roles, an entry in one of
// our nodes' sections is changed only by someone who may control that node, while [general] and a section for a node
// that isn't ours stay open to every operator. The server marks such entries `locked` (arakasi1/sm-elite#135), since
// the startup data leaves out `menu = no` nodes.
function favoritesEntryLocked(item) {
  if (!item.locked) return "";
  return `Shown on ${nodeName(item.only)} only, and only someone who may control that node can change it`;
}
