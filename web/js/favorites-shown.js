// Fork fix (favorites on demand, arakasi1/sm-elite#118). The server asks
// AllStarLink about favorites only while some page shows them, so this page
// tells it over the live connection (action "favorites") whenever that
// changes, and again on each new connection, which starts out not counted. A
// page shows favorites while its tab is visible and the Favorites panel is on
// screen: in the open Find & favorites drawer on a site with node roles, in the
// side panel of an operator's page on a site without them. Display can hide
// the panel. Someone who isn't an operator has no panel, so their page never
// reports showing it.
//
// Loaded after js/shown-report.js, which sends the reports and asks again when
// the tab's visibility changes, and before app.js; uses its globals ($,
// operator) and drawer.js's drawerLayout only when called.

function favoritesShown() {
  if (!operator()) return false;
  if (document.body.classList.contains("hide-favorites")) return false;
  return drawerLayout() ? $("drawer").open : true;
}

// Send whether the page shows favorites, when it changed. ``fresh`` after a new connection, which the server
// starts as not showing.
const sendFavoritesShown = shownReport("favorites", "showing", favoritesShown);

// After wireDrawer, so the button's click has opened the drawer before this asks.
function wireFavoritesShown() {
  if (!drawerLayout()) return;
  $("drawer-btn").addEventListener("click", () => sendFavoritesShown());
  $("drawer").addEventListener("close", () => sendFavoritesShown());
}
