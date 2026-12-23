// Fork feature (failure flags, arakasi1/sm-elite#143). A hub card, repeater tile
// or node card shows a ⚠ when something scheduled on its node failed or was
// skipped. The server sends flags only to people who may control the node, and
// keeps who has seen them, so the ⚠ stays across reloads until this user opens
// the schedule. Clicking the ⚠ opens it at that node, in Admin (js/admin-schedule.js).
//
// Fork feature (bridges, arakasi1/sm-elite#230): a hub whose bridge should be
// back but isn't gets one too (kind "bridge", naming the bridge). That one is
// no scheduled change: the server sends it while the bridge is out, and it goes
// once the bridge is back, not when the schedule is opened. Clicking it opens
// the bridge's DVSwitch panel, where the user may.
//
// Fork feature (open hubs, arakasi1/sm-elite#249): an open hub gets one (kind
// "open hub") while a node it drops keeps coming back, naming the node. It hides
// no other flag: one that comes with another is in that flag's ``also``, and its
// text is added to the title. The server sends it until the node has stayed away
// 10 minutes. Clicking it opens Who can connect, where the node can be denied.
// So does a node of ours linked to the hub that hasn't answered for a minute
// (cause "unread"), naming it: the watch drops nobody there until it answers.
// A node the hub never drops that makes a loop gives it one too (cause
// "loop", arakasi1/sm-elite#250), sent until the loop is gone.
//
// Loaded before app.js; uses app.js globals (api, nodeLabel, whenLabel)
// and pages.js's pageHref only when called.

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
    if (scheduleFlags[id]?.kind === "open hub") return void accessOn(id); // Fork feature (open hubs, #249): js/advanced.js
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
    else location.assign(pageHref("admin", "schedule", { node: id }));
  });
  paintScheduleFlag(button);
  return button;
}

function paintScheduleFlag(button) {
  const id = button.dataset.node;
  const flag = scheduleFlags[id];
  button.hidden = !flag;
  if (!flag) return;
  // Fork feature (open hubs, arakasi1/sm-elite#249): an open hub's ⚠s that came with this one.
  const also = (flag.also || []).map(openHubFlagText);
  const more = also.map(([text, until]) => `\n\n${[text, until].filter(Boolean).join("\n")}`).join("");
  const moreLabel = also.map(([text]) => ` ${text}`).join("");
  if (flag.kind === "open hub") {
    const [text, until] = openHubFlagText(flag);
    button.title = `${[text, until, "Click to open Who can connect."].filter(Boolean).join("\n")}${more}`;
    button.setAttribute("aria-label", `${text}${moreLabel} Open Who can connect`);
    return;
  }
  if (flag.kind === "bridge") { // Fork feature (bridges, arakasi1/sm-elite#230)
    const text = `${flag.reason}. Since ${whenLabel(flag.at)}.`;
    button.title = `${text}\nThis goes once the bridge is back.${more}`;
    button.setAttribute("aria-label", `${text}${moreLabel}`);
    return;
  }
  const text = `A scheduled change on ${nodeLabel(id) || id} didn't run as planned, ${whenLabel(flag.at)}: ${flag.reason}`;
  const place = flag.kind === "message" ? "Announce" : "the schedule";
  button.title = `${text}\nOpen ${place} to clear this.${more}`;
  button.setAttribute("aria-label", `${text}.${moreLabel} Open ${place}`);
}

// Fork feature (open hubs, arakasi1/sm-elite#249): what an open hub's ⚠ says, and when it goes.
function openHubFlagText(flag) {
  if (flag.cause === "unread") {
    const who = nodeLabel(flag.node) || flag.node;
    return [`${flag.reason}. Since ${whenLabel(flag.at)}.`, `The open hub watch is paused until ${who} answers: nobody is dropped meanwhile.`];
  }
  const until = flag.cause === "redial" ? "This goes once it has stayed away 10 minutes."
    : flag.cause === "loop" ? "This goes once the loop is gone." : ""; // Fork feature (open hubs, #250)
  return [`${flag.reason}. Since ${whenLabel(flag.at)}.`, until];
}

// The schedule list is on screen: the server drops the flags on every failure it shows. Sites with no roles have none.
// Coming up in Announce names the one node it shows, and so does Admin's Schedule tab when it is filtered by one, where
// `actions` says that the node's other actions are listed too, not only its messages.
async function scheduleSeen(info, node, actions) {
  if (info.flags_upto === undefined) return;
  try {
    await api("/api/schedule/seen", { method: "POST", body: { upto: info.flags_upto, node, actions } });
  } catch {
    // The ⚠ stays, and opening the schedule again retries.
  }
}
