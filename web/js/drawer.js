// Fork feature (Find & favorites drawer). On a site with node roles, Last heard
// gets the right column to itself: Find a node and Favorites move into a drawer,
// a <dialog> sliding in from the right, opened from the header's "Find &
// favorites" button. popups.js closes it (✕, Escape, a click outside) and sends
// focus back to the button. The panels are moved, not rebuilt, so app.js keeps
// filling them by id. While the drawer is shut the server doesn't ask about
// favorites at all (js/favorites-shown.js), unless an Add or Move picker is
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

// Marks a Favorites node cell linked or not, and on a site with roles says where.
function markFavoriteLinked(cell, id, linked) {
  cell.classList.toggle("linked", linked);
  cell.querySelector(".linked-where")?.remove();
  const where = linked ? linkedWhere(id) : "";
  if (!where) return;
  const note = document.createElement("span");
  note.className = "linked-where";
  note.textContent = where;
  cell.append(note);
}

// Called whenever Favorites or their activity change.
function paintDrawer() {
  if (!drawerLayout()) return;
  // Find a node and Favorites are for users who can control a node (applyDisplay).
  $("drawer-btn").hidden = !operator();
}
