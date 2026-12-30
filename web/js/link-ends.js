// Fork feature (scheduled link countdown, #172): on the line below a hub card's row that a scheduled
// link made, when it ends: "until 21:05 MST", "ends in 4:32" for the last 15 minutes, then what it still waits for and
// "ending now". On a row between two of our own nodes the name is in front of it (#178). Only people
// who are logged in get the websocket's link_ends message.
//
// The times are in words already, on the dashboard's clock. The page counts down by itself, and a second passing
// changes one text: nothing is drawn again. With nothing to count no timer runs.
//
// Loaded before app.js; uses network.js's redrawNetwork and tag only when called.

const LINK_COUNTDOWN = 15 * 60; // seconds
// {node that was linked: {far end: {phase, ends, ends_label, latest_label, rule}}}, how far this browser's clock is
// ahead of the dashboard's, and the timer with the moment it is set for.
const linkEnds = { runs: {}, skew: 0, timer: 0, due: Infinity };

document.addEventListener("visibilitychange", countLinkEnds);

function onLinkEnds(message) {
  linkEnds.runs = message.data;
  linkEnds.skew = Date.now() / 1000 - message.now;
  redrawNetwork();
  linksRunsChanged(); // js/scheduled-links.js
  askHubAgendaEnd(); // js/hub-schedule.js
}

// The line for the link a scheduled link made from node to far, or null.
function scheduledLinkEnd(node, far) {
  const run = linkEnds.runs[String(node)]?.[String(far)];
  if (!run) return null;
  const line = tag("", "scheduled-link-end");
  line.title = run.rule;
  Object.assign(line.dataset, { node, far });
  showLinkEnd(line, run);
  return line;
}

function linkEndText(run, left) {
  if (run.phase === "leaving") return "ending now";
  if (run.phase !== "linked") {
    return `waiting for a ${run.phase === "waiting locally" ? "local " : ""}pause · by ${run.latest_label} at the latest`;
  }
  if (left > LINK_COUNTDOWN) return `until ${run.ends_label}`;
  // At 0:00 it stays until the dashboard, which looks every 10 seconds, says what comes next.
  const seconds = Math.max(0, Math.ceil(left));
  return `ends in ${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

function showLinkEnd(line, run) {
  const left = run.ends - (Date.now() / 1000 - linkEnds.skew);
  const text = linkEndText(run, left);
  if (line.textContent !== text) line.textContent = text;
  if (run.phase !== "linked" || left <= 0) return;
  // The countdown's start, or the next whole second of it.
  lookAgainIn(left > LINK_COUNTDOWN ? left - LINK_COUNTDOWN : left - Math.ceil(left) + 1);
}

// One timer for every line, set for whichever changes first.
function lookAgainIn(seconds) {
  const due = Date.now() + seconds * 1000 + 10;
  if (document.hidden || due >= linkEnds.due) return;
  clearTimeout(linkEnds.timer);
  linkEnds.due = due;
  linkEnds.timer = setTimeout(countLinkEnds, due - Date.now());
}

// Bring every line on the page up to date; those that still change set the timer again.
function countLinkEnds() {
  clearTimeout(linkEnds.timer);
  linkEnds.due = Infinity;
  if (document.hidden) return;
  for (const line of document.querySelectorAll(".scheduled-link-end")) {
    const run = linkEnds.runs[line.dataset.node]?.[line.dataset.far];
    if (run) showLinkEnd(line, run);
  }
}
