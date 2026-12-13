// Fork feature (Find & favorites drawer). On a site with node roles, Last heard
// gets the right column to itself: Find a node and Favorites move into a drawer,
// a <dialog> sliding in from the right, opened from the header's "Find &
// favorites" button. popups.js closes it (✕, Escape, a click outside) and sends
// focus back to the button. The panels are moved, not rebuilt, so app.js keeps
// filling them by id. While the drawer is shut the server doesn't ask about
// favorites at all (js/favorites-shown.js), so the button carries no activity.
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

// Called whenever Favorites or their activity change.
function paintDrawer() {
  if (!drawerLayout()) return;
  // Find a node and Favorites are for users who can control a node (applyDisplay).
  $("drawer-btn").hidden = !operator();
}
