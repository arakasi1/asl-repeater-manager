// Fork feature (callsign names, arakasi1/sm-elite#97): names from callook.info, with [database] callsign_lookup on.
// The server sends {key: {name, place}} as "names" messages, the key an app user's callsign or a node number, and
// only to pages that may see them (never to someone not logged in with public = limited). App users get their name
// and place on a second line. A node's owner shows on hover, and where ownerShown says so the name is a second line
// too (arakasi1/sm-elite#199). With the setting off no message comes, and nothing here changes the page.
//
// Loaded after network.js and before app.js; uses their globals (state, renderSnapshot, renderHeard) and
// netmapDetailsSoon (js/netmap-details.js) only when called.

const callsignNames = new Map();

function onNames(names) {
  for (const [key, value] of Object.entries(names || {})) callsignNames.set(String(key), value);
  for (const snap of state.nodes.values()) renderSnapshot(snap);
  renderHeard();
  netmapDetailsSoon(); // open details on the map can be of a link that no snapshot here has
}

function callsignName(id, node) {
  const text = String(id);
  if (/^\d+$/.test(text) !== node) return null;
  const known = callsignNames.get(text);
  return known?.name ? known : null;
}

// Whether a node's owner shows as text, not only on hover: the one rule for every place that lists links. `linkClass`
// is the link's class, if it has one. Outside nodes only, and of those Members, Visitors and links with no class (a site
// with no roles has none): a Linked node can carry many stations, so its owner's name would read as whoever is talking.
function ownerShown(id, linkClass) {
  if ((state.boot?.nodes || []).some((node) => node.id === String(id))) return false;
  return !linkClass || linkClass === "member" || linkClass === "visitor";
}

// The name as a line of its own under the callsign, or nothing, to spread into append(): an app user's with the place,
// a node owner's without it, since that is the license's mailing address and not where the node is.
function nameLine(id, linkClass) {
  const app = callsignName(id, false);
  const owner = ownerShown(id, linkClass) ? callsignName(id, true) : null;
  if (!app && !owner) return [];
  const line = document.createElement("span");
  line.className = "call-name";
  line.textContent = app ? [app.name, app.place].filter(Boolean).join(", ") : owner.name;
  return [line];
}

// A node's owner as the element's tooltip. An unknown owner leaves the tooltip of the row underneath.
function ownerTitle(element, id) {
  const known = callsignName(id, true);
  if (known) element.title = `Owner: ${known.name}`;
  else element.removeAttribute("title");
}
