// Fork feature (failure flags, arakasi1/sm-elite#143). A hub card, repeater tile
// or node card shows a ⚠ when something scheduled on its node failed or was
// skipped. The server sends flags only to people who may control the node, and
// keeps who has seen them, so the ⚠ stays across reloads until this user opens
// the schedule. Clicking the ⚠ opens it with that node picked.
//
// Fork feature (bridges, arakasi1/sm-elite#230): a hub whose bridge should be
// back but isn't gets one too (kind "bridge", naming the bridge). That one is
// no scheduled change: the server sends it while the bridge is out, and it goes
// once the bridge is back, not when the schedule is opened. Clicking it opens
// the bridge's DVSwitch panel, where the user may.
//
// Loaded before app.js; uses app.js globals (api, nodeLabel, whenLabel)
// and advanced.js's scheduleOn only when called.

// Each flagged node's {at, reason, kind}: the newest failure this user hasn't seen.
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
    // Fork feature (hub box, arakasi1/sm-elite#211): a hub's menu is in its box on the screen (js/hub-box.js).
    const home = hubAskSlot(id)?.closest(".hub-box") || button.closest("article");
    home?.querySelector(".hub-menu > summary, .tile-menu > summary")?.focus();
    // Fork feature (bridges, arakasi1/sm-elite#230): a bridge's opens its DVSwitch panel (js/bridge-card.js, app.js).
    const bridge = scheduleFlags[id]?.kind === "bridge" ? scheduleFlags[id].bridge : null;
    if (bridge) {
      if (bridgeDvswitch(bridge) && canCommand(bridge)) openDvswitchOn(bridge);
      return;
    }
    // Scheduled links have a dialog of their own (js/scheduled-links.js).
    if (scheduleFlags[id]?.kind === "link") openScheduledLinks(id);
    // Scheduled messages are in Announce (js/message-schedule.js).
    else if (scheduleFlags[id]?.kind === "message") openComingUp(id);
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
  if (flag.kind === "bridge") { // Fork feature (bridges, arakasi1/sm-elite#230)
    const text = `${flag.reason}. Since ${whenLabel(flag.at)}.`;
    button.title = `${text}\nThis goes once the bridge is back.`;
    button.setAttribute("aria-label", text);
    return;
  }
  const text = `A scheduled change on ${nodeLabel(id) || id} didn't run as planned, ${whenLabel(flag.at)}: ${flag.reason}`;
  const place = flag.kind === "message" ? "Announce" : "the schedule";
  button.title = `${text}\nOpen ${place} to clear this.`;
  button.setAttribute("aria-label", `${text}. Open ${place}`);
}

// The schedule list is on screen: the server drops the flags on every failure it shows. Sites with no roles have none.
// Coming up in Announce names the one node it shows.
async function scheduleSeen(info, node) {
  if (info.flags_upto === undefined) return;
  try {
    await api("/api/schedule/seen", { method: "POST", body: { upto: info.flags_upto, node } });
  } catch {
    // The ⚠ stays, and opening the schedule again retries.
  }
}
