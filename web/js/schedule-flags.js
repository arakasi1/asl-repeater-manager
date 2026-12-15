// Fork feature (failure flags, arakasi1/sm-elite#143). A hub card, repeater tile
// or node card shows a ⚠ when something scheduled on its node failed or was
// skipped. The server sends flags only to people who may control the node, and
// keeps who has seen them, so the ⚠ stays across reloads until this user opens
// the schedule. Clicking the ⚠ opens it with that node picked.
//
// Loaded before app.js; uses app.js globals (api, nodeLabel, whenLabel)
// and advanced.js's scheduleOn only when called.

// Each flagged node's {at, reason}: the newest failure this user hasn't seen.
let scheduleFlags = {};

// The websocket's schedule_flags message: every flag this user has now, on connecting and on each change.
function onScheduleFlags(flags) {
  scheduleFlags = flags;
  for (const button of document.querySelectorAll(".schedule-flag")) paintScheduleFlag(button);
}

function scheduleFlag(id) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "schedule-flag";
  button.dataset.node = id;
  button.textContent = "⚠";
  button.addEventListener("click", (event) => {
    event.stopPropagation();
    // The ⚠ goes once the schedule is open, so focus comes back to the card's own menu when it closes.
    button.closest("article")?.querySelector(".hub-menu > summary, .tile-menu > summary")?.focus();
    // A scheduled link's failure names it, and is listed in its own dialog (js/scheduled-links.js).
    if (scheduleFlags[id]?.reason.startsWith("Scheduled link ")) openScheduledLinks(id);
    else scheduleOn(id);
  });
  paintScheduleFlag(button);
  return button;
}

function paintScheduleFlag(button) {
  const id = button.dataset.node;
  const flag = scheduleFlags[id];
  button.hidden = !flag;
  if (!flag) return;
  const text = `A scheduled change on ${nodeLabel(id) || id} didn't run as planned, ${whenLabel(flag.at)}: ${flag.reason}`;
  button.title = `${text}\nOpen the schedule to clear this.`;
  button.setAttribute("aria-label", `${text}. Open the schedule`);
}

// The schedule list is on screen: the server drops the flags on every failure it shows. Sites with no roles have none.
async function scheduleSeen(info) {
  if (info.flags_upto === undefined) return;
  try {
    await api("/api/schedule/seen", { method: "POST", body: { upto: info.flags_upto } });
  } catch {
    // The ⚠ stays, and opening the schedule again retries.
  }
}
