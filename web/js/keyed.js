// Fork feature (Keyed column, arakasi1/sm-elite#128). How long ago a
// favorite's own receiver last keyed, from the `last_keyed` the server works
// out from the node's AllStarLink stats post (null when app_rpt's startup
// value is all the stats have: a node with no radio, or one nobody has keyed
// since its last restart). The Favorites table shows it, and the Link to and
// Move pickers can use the same helpers.
//
// Loaded before app.js; uses its globals (state, whenLabel) only when called.

const KEYED_HINT = "How long ago the node's own receiver last keyed, from its AllStarLink stats";
const KEYED_NONE = "No key-up on its own receiver since app_rpt started (a hub with no radio never has one)";

// Seconds since the last key, -1 while keyed now, null when there is nothing to show. "Now" is the
// receiver's own flag (`rx_keyed`), never `keyed`, which link audio raising the transmit percent also sets.
function keyedAge(stat) {
  if (!stat || stat.error || stat.last_keyed === null || stat.last_keyed === undefined) return null;
  if (stat.rx_keyed) return -1;
  return Math.max(0, Math.floor(Date.now() / 1000 - stat.last_keyed));
}

function keyedLabel(stat) {
  if (!stat || stat.error) return "";
  const age = keyedAge(stat);
  if (age === null) return "—";
  if (age < 0) return "now";
  if (age < 60) return `${age}s`;
  if (age < 3600) return `${Math.floor(age / 60)}m`;
  if (age < 86400) return `${Math.floor(age / 3600)}h`;
  return `${Math.floor(age / 86400)}d`;
}

function keyedExact(seconds) {
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  if (days) return `${days} d ${hours} h`;
  if (hours) return `${hours} h ${minutes} min`;
  if (minutes) return `${minutes} min ${seconds % 60} s`;
  return `${seconds} s`;
}

function keyedTitle(stat) {
  if (!stat || stat.error) return "";
  const age = keyedAge(stat);
  if (age === null) return KEYED_NONE;
  if (age < 0) return `Keyed now, as of ${whenLabel(stat.updated)}`;
  return `Last keyed ${keyedExact(age)} ago, at ${whenLabel(stat.last_keyed)}`;
}

function paintKeyed(cell, stat) {
  if (!cell) return;
  cell.textContent = keyedLabel(stat);
  cell.title = keyedTitle(stat);
}

// Most recent first when `direction` is 1 (the first click), oldest first when -1; "—" last either way.
function compareKeyed(statA, statB, direction) {
  const left = keyedAge(statA);
  const right = keyedAge(statB);
  if (left === null || right === null) return (left === null) - (right === null);
  return (left - right) * direction;
}

// Ages count on between stats checks, which reach each favorite only every few seconds to minutes.
function paintKeyedAges() {
  for (const row of document.querySelectorAll("#favorites tr[data-node], #verb-picker .pick-favorites button[data-node]")) {
    paintKeyed(row.querySelector(".fav-keyed"), state.stats.get(row.dataset.node));
  }
}
