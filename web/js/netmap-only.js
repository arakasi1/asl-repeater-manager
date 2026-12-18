// Fork feature (network map, arakasi1/sm-elite#165): the map-only page and Pop out. /?view=map is the same page,
// the same HTML and the same startup data, that shows only the site's name (and logo) and the network map, open, on
// its own socket, for a second screen or a wall display. `hide=apps`, `hide=nodes` or `hide=apps,nodes` sets the
// filters for that page alone: unknown values are ignored, and with no `hide=` at all the browser's stored choice
// applies. `hub=<node>` (arakasi1/sm-elite#185) draws that hub's map alone, as its card does: that hub first, then any
// joined to it. Anything but one of the site's hubs is ignored, and every hub shows, as with no `hub=`. No box on it
// scrolls (js/netmap-crowd.js). Nothing on
// that page writes the stored choices (the open or closed section, the filters). The map still
// counts as a viewer only while it is on the screen and its tab is visible (js/netmap-watch.js); the page's own login
// handling is untouched, so under public = none a visitor who isn't logged in gets the login and, once logged in,
// this page again with its query kept. Two dialogs that would cover the map stay closed, since a wall display has nobody
// to close them: the first-run setup (js/app.js), and the login after one ran out where the map shows without it
// (js/expiry.js). css/netmap-only.css hides the rest of the page.
//
// Fork feature (a slimmer panel, arakasi1/sm-elite#212): on a site with hubs the page's map has the full repeater cards
// and hub boxes of the hub cards' maps (js/netmap-cards.js), without their buttons; only the details box's ✕ Remove acts.
// Its "On the air" line is read out to screen readers but not shown, and has no timers (js/netmap.js's netmapHead).
//
// Loaded in the head, before the body is drawn, so the page is marked before anything shows. Uses app.js's globals
// (state, $, BASE, loginRequired), js/network.js's networkRole, js/netmap.js's netmapHidden and js/netmap-layout.js's
// NETMAP_KINDS and netmapKindsIn only when called.

const netmapOnly = new URLSearchParams(location.search).get("view") === "map";
if (netmapOnly) document.documentElement.classList.add("netmap-only");

// The page's filters from `hide=`, or null when the page isn't map-only or states none (then the stored choice applies).
function netmapOnlyHidden() {
  const asked = netmapOnly ? new URLSearchParams(location.search).get("hide") : null;
  return asked === null ? null : netmapKindsIn(asked);
}

// The hub the page is for, from `hub=`, or "" for every hub. The site's nodes have to be known.
function netmapOnlyHub() {
  const asked = netmapOnly ? new URLSearchParams(location.search).get("hub") : "";
  return networkRole(asked) === "hub" ? asked : "";
}

// Whether the page's map is drawn with the cards and hub boxes: the map-only page of a site with hubs.
function netmapOnlyCards() {
  return netmapOnly && netmapAfterHubs(); // js/netmap.js
}

// Pop out, under a hub card's map (that `hub`'s map) or in the section's heading (the whole map): the map alone in a
// window of its own, with the filters as they are now. They are always stated, an empty `hide=` when nothing is hidden,
// so the new window doesn't fall back to a stored choice that may differ from what this page shows. Not on the map-only
// page itself.
function netmapPopOutButton(hub = "") {
  if (netmapOnly) return null;
  const button = document.createElement("button");
  button.type = "button";
  button.className = "ghost netmap-popout";
  button.textContent = "Pop out";
  button.title = `Open ${hub ? "this hub's" : "the"} map alone in its own window`;
  button.addEventListener("click", (event) => {
    // In the section the button sits in the heading, which opens and closes it.
    event.preventDefault();
    event.stopPropagation();
    const hide = NETMAP_KINDS.filter((kind) => netmapHidden().has(kind)).join(",");
    // Nothing in the new window needs this one, so it gets no handle to it.
    const only = hub ? `&hub=${encodeURIComponent(hub)}` : "";
    window.open(`${BASE}/?view=map${only}&hide=${hide}`, "_blank", "popup,noopener,width=1100,height=760");
  });
  return button;
}

// Called by boot after the page's chrome is drawn: what the page says when there is no map to show, then the reveal.
function wireNetmapOnly() {
  if (!netmapOnly) return;
  $("welcome").textContent = ""; // the site's welcome line is another section
  const note = document.createElement("p");
  note.className = "netmap-only-note muted";
  if (loginRequired()) {
    note.textContent = "Log in to see the network map.";
    document.documentElement.classList.add("netmap-login"); // keeps only the Log in button of the header
  } else if (!state.boot.network_map) {
    note.textContent = "The network map is turned off on this site.";
  }
  if (note.textContent) $("nodes").prepend(note);
  document.documentElement.classList.add("netmap-ready");
}
