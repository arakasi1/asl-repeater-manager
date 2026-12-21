// Fork feature (hub schedule, arakasi1/sm-elite#268): on a site with node roles and the map on, each hub box (on its map,
// and on List) has a schedule line under its name, in place of the hub card's "Next:" line:
// "● On now · Sunday Net · until 21:00" while a scheduled link involving the hub is under way, else "Up next · Sun
// 19:45 · Sunday Net · in 4 h", and none while nothing starts within the week. It comes from the socket's hub_schedule
// message, {hub: {now, upcoming}}, with the dashboard's clock beside it as `now`, which "in 4 h" counts by; the times
// are in words on the dashboard's clock. On now is the runs', so a run that waits for a pause before it ends says so.
//
// The line is a button that opens the hub's agenda (arakasi1/sm-elite#269): what is on now, then every start in the next
// 7 days (the message's `upcoming`), under a heading for each day ("Today", "Tomorrow", "Wed Dec 23", the server's words,
// so they turn with the dashboard's day), each with its start, end and name, and one-time ones marked. A popover under
// the line, and a sheet from the bottom on a phone: one <dialog>, adopted by js/popups.js, so ✕, Escape and a click
// outside close it and the focus goes back to the line. It is patched as each message comes, so it stays right while open.
//
//   hubScheduleOn()           whether this page has the line: the map is the main view (hubTabsOn), never the map-only page.
//   hubScheduleSlot(box)      add the line to a box as hubBox builds it, hidden until there is something to say.
//   paintHubSchedule(box)     the line as the last message has it; patched only where its words change.
//   hubScheduleShape(box)     what of the line changes a box's height (whether it shows, and its name), for its map's redraw signature.
//   openHubAgenda(id, line)   open the hub's agenda, under its line.
//
// The line is three rows, the same in either state: "Up next · in 4 h" or "● On now", the name, then the start ("Sun
// 19:45") or "until 21:00". Fork fix (schedule name wraps, arakasi1/sm-elite#283): the name wraps, up to three lines,
// and is cut short only past them; the other rows are one line each, so only the name changes the box's height. The
// sample (NETMAP_SAMPLES.rail) shows it while the hub has one, with the hub's name, which is in the box's shape. Loaded after hub-box.js and before app.js, which hands it
// each hub_schedule message; uses hub-box.js's, hub-tabs.js's and the netmap files' functions only when called.
// css/hub-schedule.css styles it.

let hubSchedule = {};
let hubScheduleSkew = 0; // the dashboard's clock less this browser's, in seconds
let hubScheduleTimer = 0;

function hubScheduleOn() {
  return hubTabsOn(); // js/hub-tabs.js
}

function onHubSchedule(message) {
  hubSchedule = message.data || {};
  if (typeof message.now === "number") hubScheduleSkew = message.now - Date.now() / 1000;
  hubSchedulePaintAll();
  // "in 4 h" counts down between messages, which come only when something changes.
  if (!hubScheduleTimer) hubScheduleTimer = setInterval(hubSchedulePaintAll, 30000);
}

function hubSchedulePaintAll() {
  for (const box of document.querySelectorAll(".hub-box[data-hub-box]")) {
    paintHubSchedule(box);
    netmapHubBoxCheck(box); // js/hub-box.js: a line that came or went changes the box's height on its map
  }
  paintHubAgenda(); // the open agenda too, "ending now" included
}

function hubScheduleSlot(box) {
  if (!hubScheduleOn()) return;
  // A button for everyone, visitors included: the agenda only tells (arakasi1/sm-elite#269).
  const line = netmapEl("button", "hub-schedule");
  line.type = "button";
  line.hidden = true;
  line.setAttribute("aria-haspopup", "dialog");
  line.addEventListener("click", () => openHubAgenda(box.dataset.hubBox, line));
  // Read out as one sentence. Shown in three rows: what it is (with how soon), the name, then the time.
  const shown = ["label", "soon", "name", "time"].map((part) => netmapEl("span", `hub-schedule-${part}`));
  const rows = [shown.slice(0, 2), shown.slice(2, 3), shown.slice(3)].map((parts) => {
    const row = netmapEl("span", "hub-schedule-row");
    row.setAttribute("aria-hidden", "true");
    row.append(...parts);
    return row;
  });
  line.append(netmapEl("span", "visually-hidden"), ...rows);
  box.querySelector("header").after(line);
}

// The line's parts, or null for none: what it is, how soon it starts, the name (cut short where it doesn't fit), and its
// start, or how long it is on. The sentence is in the spec's order.
function hubScheduleParts(id) {
  const line = hubSchedule[id];
  if (line?.now) {
    const until = hubScheduleUntil(line.now);
    return { on: true, label: "On now", soon: "", name: line.now.name, time: until, said: ["On now", line.now.name, until] };
  }
  const next = line?.upcoming?.[0];
  if (!next) return null;
  const soon = hubScheduleIn(next.start);
  return { on: false, label: "Up next", soon, name: next.name, time: next.start_label, said: ["Up next", next.start_label, next.name, soon] };
}

// How long it is on: past its end time it waits for a pause, or the end is going ahead.
function hubScheduleUntil(now) {
  return now.waiting ? "until a pause" : hubScheduleClock() >= now.ends ? "ending now" : `until ${now.ends_label}`;
}

// The dashboard's time now, in seconds.
function hubScheduleClock() {
  return Date.now() / 1000 + hubScheduleSkew;
}

// "in 4 h", "in 25 min", "in 3 d", on the dashboard's clock.
function hubScheduleIn(start) {
  const seconds = start - hubScheduleClock();
  if (seconds <= 0) return "starting";
  if (seconds < 3600) return `in ${Math.ceil(seconds / 60)} min`;
  if (seconds < 23.5 * 3600) return `in ${Math.round(seconds / 3600)} h`;
  return `in ${Math.round(seconds / 86400)} d`;
}

function paintHubSchedule(box) {
  const line = box.querySelector(":scope > .hub-schedule");
  if (!line) return;
  const parts = hubScheduleParts(box.dataset.hubBox || box.dataset.sampleOf);
  line.hidden = !parts;
  if (!parts) return;
  line.classList.toggle("on", parts.on);
  const said = parts.said.join(" · ");
  for (const [part, text] of [["visually-hidden", said], ...["label", "soon", "name", "time"].map((key) => [`hub-schedule-${key}`, parts[key]])]) {
    const element = line.querySelector(`.${part}`);
    if (element.textContent !== text) element.textContent = text;
  }
  if (line.title !== said) line.title = said; // the whole of a name that is cut short
  if (hubAgendaHub !== null) hubAgendaPlaceSoon(); // the box may have moved as it was painted
}

function hubScheduleShape(box) {
  const line = box.querySelector(":scope > .hub-schedule");
  // #283: with its name, which takes one to three lines.
  return line && !line.hidden ? `|schedule|${line.querySelector(".hub-schedule-name").textContent}` : "";
}

// ---- The agenda (arakasi1/sm-elite#269) ----

let hubAgendaHub = null; // the hub whose agenda is open
let hubAgendaLine = null; // and the line it hangs from

function hubAgenda() {
  let dialog = document.getElementById("hub-agenda");
  if (dialog) return dialog;
  dialog = document.createElement("dialog");
  dialog.id = "hub-agenda";
  dialog.className = "hub-agenda";
  dialog.setAttribute("aria-labelledby", "hub-agenda-title");
  dialog.innerHTML = `
    <h2 id="hub-agenda-title"><span class="hub-agenda-hub"></span> <span class="hub-agenda-span">· next 7 days</span></h2>
    <div class="hub-agenda-body"></div>`;
  document.body.append(dialog);
  popup(dialog); // js/popups.js: ✕, Escape, a click outside, and the focus back to the line
  dialog.addEventListener("close", () => {
    const id = hubAgendaHub;
    hubAgendaHub = null;
    hubAgendaLine = null;
    // The box it was opened from may have gone (an idle hub's, once the hub has a link): its line in the box there now.
    if (document.activeElement === document.body || !document.activeElement) hubScheduleLineOf(id)?.focus();
  });
  return dialog;
}

// The hub's line on the screen now: the box it was opened from may have gone, as an idle hub's does once it has a link.
function hubScheduleLineOf(id) {
  return hubBoxes(id).map((box) => box.querySelector(":scope > .hub-schedule")).find((line) => line && popupShown(line)) || null;
}

function openHubAgenda(id, line) {
  const dialog = hubAgenda();
  hubAgendaHub = id;
  hubAgendaLine = line;
  paintHubAgenda();
  if (dialog.open) return;
  dialog.showModal();
  hubAgendaPlace(); // its words were painted before it was open
}

// The line moves as the page scrolls and the window changes, and as the hub boxes are painted again (a map drawn again
// for a link that comes or goes, a box sliding to its new place), so the popover is placed again then, once a frame at
// most. Each of these returns at once while it is closed.
let hubAgendaFrame = 0;

function hubAgendaPlaceSoon() {
  if (hubAgendaFrame || !document.getElementById("hub-agenda")?.open) return;
  hubAgendaFrame = requestAnimationFrame(() => {
    hubAgendaFrame = 0;
    hubAgendaPlace();
  });
}

addEventListener("scroll", hubAgendaPlace, { capture: true, passive: true });
addEventListener("resize", hubAgendaPlace);
addEventListener("transitionend", (event) => {
  if (hubAgendaLine && event.target.contains?.(hubAgendaLine)) hubAgendaPlaceSoon(); // its box slid to a new place
}, { capture: true, passive: true });

// Under the line, or over it where there is no room below; always within the window. A phone's sheet
// (css/hub-schedule.css) places itself.
function hubAgendaPlace() {
  const dialog = document.getElementById("hub-agenda");
  if (!dialog?.open) return;
  if (matchMedia("(max-width: 640px)").matches) { // the sheet: nothing to place
    dialog.style.removeProperty("top");
    dialog.style.removeProperty("left");
    return;
  }
  if (!hubAgendaLine?.isConnected) hubAgendaLine = hubScheduleLineOf(hubAgendaHub);
  const line = hubAgendaLine;
  const size = dialog.getBoundingClientRect();
  // With no line on the screen (a tab that hides it), in the middle.
  const at = line?.getBoundingClientRect() || { top: innerHeight / 2, bottom: innerHeight / 2 - size.height / 2 - 6,
    left: (innerWidth - size.width) / 2 };
  const gap = 6;
  const below = at.bottom + gap + size.height <= innerHeight - 8 || at.top - gap - size.height < 8;
  const top = below ? Math.min(at.bottom + gap, innerHeight - 8 - size.height) : at.top - gap - size.height;
  const place = { top: `${Math.max(8, Math.min(top, innerHeight - 8 - size.height))}px`,
    left: `${Math.max(8, Math.min(at.left, innerWidth - 8 - size.width))}px` };
  for (const [side, value] of Object.entries(place)) if (dialog.style[side] !== value) dialog.style[side] = value;
}

function paintHubAgenda() {
  const dialog = document.getElementById("hub-agenda");
  if (!dialog || hubAgendaHub === null) return;
  const id = hubAgendaHub;
  const hub = dialog.querySelector(".hub-agenda-hub");
  const name = nodeLabel(id) || id;
  if (hub.textContent !== name) hub.textContent = name;
  const line = hubSchedule[id] || {};
  const groups = [];
  if (line.now) groups.push(["On now", [hubAgendaEntry(hubScheduleUntil(line.now), line.now.name, false, true)]]);
  for (const entry of line.upcoming || []) {
    const time = hubAgendaSpan(entry.start_clock, entry.ends_label);
    const item = hubAgendaEntry(time, entry.name, entry.once, false);
    const last = groups[groups.length - 1];
    if (last && last[0] === entry.day) last[1].push(item);
    else groups.push([entry.day, [item]]);
  }
  const parts = groups.map(([day, items]) => {
    const section = netmapEl("section", "hub-agenda-day");
    const list = netmapEl("ul");
    list.append(...items);
    section.append(netmapEl("h3", "", day), list);
    return section;
  });
  if (!line.upcoming?.length) {
    parts.push(netmapEl("p", "hub-agenda-none", line.now ? "Nothing else scheduled this week" : "Nothing scheduled this week"));
  }
  // Built again only when its words change, so a screen reader isn't told the same again every message.
  const body = dialog.querySelector(".hub-agenda-body");
  const said = parts.map((part) => part.textContent).join("|");
  if (body.dataset.said === said) return;
  body.dataset.said = said;
  body.replaceChildren(...parts);
  hubAgendaPlace();
}

// "19:45 – 21:00".
function hubAgendaSpan(start, ends) {
  return `${start} – ${ends}`;
}

function hubAgendaEntry(time, name, once, on) {
  const item = netmapEl("li", on ? "on" : "");
  item.append(netmapEl("span", "hub-agenda-time", time), netmapEl("span", "hub-agenda-name", name));
  if (once) item.append(netmapEl("span", "hub-agenda-once", "One time"));
  return item;
}
