// Fork feature (callsign names, arakasi1/sm-elite#97): names from callook.info, with [database] callsign_lookup on.
// The server sends {key: {name, place}} as "names" messages, the key an app user's callsign or a node number, and
// only to pages that may see them (never to someone not logged in with public = limited). App users get their name
// and place on a second line; a node's owner shows on hover. With the setting off no message comes, and nothing
// here changes the page.
//
// Loaded after network.js and before app.js; uses their globals (state, renderSnapshot, renderHeard) only when called.

const callsignNames = new Map();

function onNames(names) {
  for (const [key, value] of Object.entries(names || {})) callsignNames.set(String(key), value);
  for (const snap of state.nodes.values()) renderSnapshot(snap);
  renderHeard();
}

function callsignName(id, node) {
  const text = String(id);
  if (/^\d+$/.test(text) !== node) return null;
  const known = callsignNames.get(text);
  return known?.name ? known : null;
}

// An app user's name and place as a line of its own under the callsign, or nothing, to spread into append().
function nameLine(id) {
  const known = callsignName(id, false);
  if (!known) return [];
  const line = document.createElement("span");
  line.className = "call-name";
  line.textContent = [known.name, known.place].filter(Boolean).join(", ");
  return [line];
}

// A node's owner as the element's tooltip. An unknown owner leaves the tooltip of the row underneath.
function ownerTitle(element, id) {
  const known = callsignName(id, true);
  if (known) element.title = `Owner: ${known.name}`;
  else element.removeAttribute("title");
}
