// Fork feature (hub schedule, arakasi1/sm-elite#268): on a site with node roles and the map on, each hub box (on its map,
// on List and in the Nothing linked row) has a schedule line under its name, in place of the hub card's "Next:" line:
// "● On now · Sunday Net · until 21:00" while a scheduled link involving the hub is under way, else "Up next · Sun
// 19:45 · Sunday Net · in 4 h", and none while nothing starts within the week. It comes from the socket's hub_schedule
// message, {hub: {now, upcoming}}, with the dashboard's clock beside it as `now`, which "in 4 h" counts by; the times
// are in words on the dashboard's clock. On now is the runs', so a run that waits for a pause before it ends says so.
//
//   hubScheduleOn()           whether this page has the line: the map is the main view (hubTabsOn), never the map-only page.
//   hubScheduleSlot(box)      add the line to a box as hubBox builds it, hidden until there is something to say.
//   paintHubSchedule(box)     the line as the last message has it; patched only where its words change.
//   hubScheduleShape(box)     what of the line changes a box's height (whether it shows), for its map's redraw signature.
//
// The line is three rows of one line each, the same in either state, so its words never change the box's size: "Up next ·
// in 4 h" or "● On now", the name, cut short where it doesn't fit, then the start ("Sun 19:45") or "until 21:00". The
// sample (NETMAP_SAMPLES.rail) shows it while the hub has one. Loaded after hub-box.js and before app.js, which hands it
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
}

function hubScheduleSlot(box) {
  if (!hubScheduleOn()) return;
  const line = netmapEl("p", "hub-schedule");
  line.hidden = true;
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
    // Past its end time it waits for a pause, or the end is going ahead.
    const over = hubScheduleClock() >= line.now.ends;
    const until = line.now.waiting ? "until a pause" : over ? "ending now" : `until ${line.now.ends_label}`;
    return { on: true, label: "On now", soon: "", name: line.now.name, time: until, said: ["On now", line.now.name, until] };
  }
  const next = line?.upcoming?.[0];
  if (!next) return null;
  const soon = hubScheduleIn(next.start);
  return { on: false, label: "Up next", soon, name: next.name, time: next.start_label, said: ["Up next", next.start_label, next.name, soon] };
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
}

function hubScheduleShape(box) {
  const line = box.querySelector(":scope > .hub-schedule");
  return line && !line.hidden ? "|schedule" : "";
}
