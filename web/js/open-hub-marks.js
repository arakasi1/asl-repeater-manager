// Fork feature (open hubs, arakasi1/sm-elite#248). On an open hub (max_behind in nodes.ini), what the server's watch
// makes of who brings what, for operators and admins who may control the hub (the open_hub_marks message, which
// carries only their hubs; viewers and people who aren't logged in are sent none):
//
// - A visitor or member that stays with nodes behind it has the count on its row ("2 behind"): in the hub's List, on
//   the map-off hub card and in the map's details of the link, all through hubRowWho (js/network.js). One that makes a
//   loop says "loop" while the loop lasts.
// - A hub with nodes behind its visitors that can't be pinned on any of them says so on one line: under its List, and
//   on its box on the map (js/hub-box.js), in two lines there. "visitors and links" when a net the hub dialed or a
//   partner's link could have brought them too. Nobody is dropped for those.
//
// A hub without max_behind, and a site with no roles, are never sent the message, so nothing here shows.
//
// Loaded before app.js; uses network.js's tag, hubParts (js/hub-panels.js) and the map's redraws only when called.
// css/open-hub-marks.css styles it.

// {hub: {behind: {far end: count or "loop"}, unplaced: count, unplaced_links: true}}, hubs with neither left out.
let openHubMarks = {};

function onOpenHubMarks(marks) {
  openHubMarks = marks || {};
  redrawNetwork(); // the rows and the List's line
  netmapDrawAll(); // the boxes' lines, which the layout makes room for
  netmapDetailsSoon(); // open details of a link
}

// What follows a link's notes on its row, or nothing.
function openHubMark(hub, id) {
  const mark = openHubMarks[String(hub)]?.behind?.[String(id)];
  if (mark === undefined) return [];
  if (mark === "loop") {
    const loop = tag("loop", "open-hub-mark loop");
    loop.title = "Linked to another of our nodes too, or brings one with it: audio goes round twice";
    return [" ", loop];
  }
  const badge = tag(`${mark} behind`, "open-hub-mark");
  badge.title = `Brings ${mark} ${mark === 1 ? "node" : "nodes"} with it (private nodes and its owner's own left out)`;
  return [" ", badge];
}

function openHubUnplacedText(hub) {
  return openHubUnplacedLines(hub).map(([part]) => part).join(" ");
}

// The same as a box's note lines, which never wrap: in two, so "can't tell whose" isn't cut off in a narrow box.
function openHubUnplacedLines(hub) {
  const marks = openHubMarks[String(hub)];
  const count = marks?.unplaced;
  if (!count) return [];
  const nodes = `${count} ${count === 1 ? "node" : "nodes"} behind its visitors`;
  return marks.unplaced_links ? [[nodes], ["and links, can't tell whose"]] : [[`${nodes},`], ["can't tell whose"]];
}

// The line under a hub's table, which travels with it into a joined hub's panel. Gone when there is nothing to say.
function paintOpenHubUnplaced(card) {
  const table = hubParts(card).conns;
  const next = table.nextElementSibling;
  let line = next?.classList.contains("open-hub-unplaced") ? next : null;
  const text = openHubUnplacedText(card.dataset.hub);
  if (!text) {
    line?.remove();
    return;
  }
  if (!line) {
    line = document.createElement("p");
    line.className = "open-hub-unplaced";
    line.title = "Which link brought them can't be told, so nobody is dropped for them. The map link beside each node shows what is behind it.";
    table.after(line);
  }
  if (line.textContent !== text) line.textContent = text;
}
