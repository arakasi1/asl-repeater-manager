// The hub schedule (#268): on a site with node roles and the map on, each hub box (on its map,
// and on List) has a schedule line under its name, in place of the hub card's "Next:" line:
// "● On now · Sunday Net · until 21:00" while a scheduled link involving the hub is under way, else "Up next · Sun
// 19:45 · Sunday Net · in 4 h", and none while nothing starts within the week. It comes from the socket's hub_schedule
// message, {hub: {now, upcoming}}, with the dashboard's clock beside it as `now`, which "in 4 h" counts by; the times
// are in words on the dashboard's clock. On now is the runs', so a run that waits for a pause before it ends says so.
//
// The line is a button that opens the hub's agenda (#269): what is on now, then every start in the next
// 7 days (the message's `upcoming`), under a heading for each day ("Today", "Tomorrow", "Wed Dec 23", the server's words,
// so they turn with the dashboard's day), each with its start, end and name, and one-time ones marked. A popover under
// the line, and a sheet from the bottom on a phone: one <dialog>, adopted by js/popups.js, so ✕, Escape and a click
// outside close it and the focus goes back to the line. It is patched as each message comes, so it stays right while open.
//
// Its On now row has End now (#361) for whoever may end every scheduled link of that name on the hub: one question, then
// each ends as from Scheduled links… (js/scheduled-links.js). Beside it, Change end… (#367) moves them all to one new end,
// with the form of that dialog. The message goes to visitors too, so whether to offer them is asked apart, as the agenda
// opens and as what is on changes. The row and the place of the question and the form stay in the page as the rest is built
// again, so that none loses the focus.
//
//   hubScheduleOn()           whether this page has the line: the map is the main view (hubTabsOn), never the map-only page.
//   hubScheduleSlot(box)      add the line to a box as hubBox builds it, hidden until there is something to say.
//   paintHubSchedule(box)     the line as the last message has it; patched only where its words change.
//   hubScheduleShape(box)     what of the line changes a box's height (whether it shows, and its name), for its map's redraw signature.
//   openHubAgenda(id, line)   open the hub's agenda, under its line.
//   askHubAgendaEnd()         ask the server again whether the open agenda has End now and Change end….
//
// The line is three rows, the same in either state: "Up next · in 4 h" or "● On now", the name, then the start ("Sun
// 19:45") or "until 21:00". The name wraps (#283), up to three lines,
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
  nodeSchedule = message.nodes || {}; // each repeater's own line (#284)
  if (typeof message.now === "number") hubScheduleSkew = message.now - Date.now() / 1000;
  hubSchedulePaintAll();
  askHubAgendaEnd();
  // "in 4 h" counts down between messages, which come only when something changes.
  if (!hubScheduleTimer) hubScheduleTimer = setInterval(hubSchedulePaintAll, 30000);
}

function hubSchedulePaintAll() {
  for (const box of document.querySelectorAll(".hub-box[data-hub-box]")) {
    paintHubSchedule(box);
    netmapHubBoxCheck(box); // js/hub-box.js: a line that came or went changes the box's height on its map
  }
  for (const card of document.querySelectorAll(".rcard[data-card]")) { // #284
    paintCardSchedule(card);
    netmapCardCheck(card); // js/netmap-cards.js: its words change the card's height on its map
  }
  paintHubAgenda(); // the open agenda too, "ending now" included
}

function hubScheduleSlot(box) {
  if (!hubScheduleOn()) return;
  // A button for everyone, visitors included (#269): the agenda has End now and Change end… only for who may use them.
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

// ---- The agenda (#269) ----

let hubAgendaHub = null; // the hub whose agenda is open
let hubAgendaLine = null; // and the line it hangs from
let hubAgendaNow = null; // its On now row, { section, actions, button, change }, kept while nothing is on
// What the server said of the buttons there: the name on now, whether this person may end it, and the names that are ending.
const HUB_AGENDA_NO_END = { name: "", may_end: false, ending: [] };
let hubAgendaEnd = HUB_AGENDA_NO_END;
let hubAgendaEndTurn = 0; // the last time that was asked
let hubAgendaEnded = ""; // the name that this person just ended, while the agenda says so

function hubAgenda() {
  let dialog = document.getElementById("hub-agenda");
  if (dialog) return dialog;
  dialog = document.createElement("dialog");
  dialog.id = "hub-agenda";
  dialog.className = "hub-agenda";
  dialog.setAttribute("aria-labelledby", "hub-agenda-title");
  dialog.innerHTML = `
    <h2 id="hub-agenda-title"><span class="hub-agenda-hub"></span> <span class="hub-agenda-span">· next 7 days</span></h2>
    <div class="hub-agenda-body">
      <section class="hub-agenda-day"><h3>On now</h3><ul><li class="on"><span class="hub-agenda-time"></span>
        <span class="hub-agenda-name"></span></li></ul></section>
      <div class="verb-slot"></div>
      <p class="hub-agenda-said" role="status"></p>
      <div class="hub-agenda-week"></div>
    </div>`;
  hubAgendaNow = { section: dialog.querySelector("section"), actions: netmapEl("div", "hub-agenda-actions"),
    button: smallButton("End now", endHubAgenda), change: smallButton("Change end…", changeHubAgendaEnd) };
  hubAgendaNow.actions.append(hubAgendaNow.button, hubAgendaNow.change);
  hubAgendaNow.section.querySelector("li").append(hubAgendaNow.actions);
  document.body.append(dialog);
  popup(dialog); // js/popups.js: ✕, Escape, a click outside, and the focus back to the line
  dialog.addEventListener("close", () => {
    const id = hubAgendaHub;
    hubAgendaHub = null;
    hubAgendaLine = null;
    dialog.querySelector(".verb-ask")?.dispatchEvent(new Event("cancel")); // a question goes with it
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
  hubAgendaEnd = HUB_AGENDA_NO_END;
  hubAgendaSay("");
  dialog.querySelector(".hub-agenda-said").removeAttribute("tabindex");
  paintHubAgenda();
  askHubAgendaEnd();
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
  paintHubAgendaNow(dialog, line.now);
  const groups = [];
  for (const entry of line.upcoming || []) {
    const time = hubAgendaSpan(entry.start_clock, entry.ends_label);
    const item = hubAgendaEntry(time, entry.name, entry.once);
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
  const week = dialog.querySelector(".hub-agenda-week");
  const said = parts.map((part) => part.textContent).join("|");
  if (week.dataset.said !== said) {
    week.dataset.said = said;
    week.replaceChildren(...parts);
  }
  hubAgendaPlace();
}

// The On now row, in the page only while something is on.
function paintHubAgendaNow(dialog, now) {
  const { section, actions, button, change } = hubAgendaNow;
  const hadFocus = actions.contains(document.activeElement);
  if (now) {
    const until = hubScheduleUntil(now);
    for (const [part, text] of [["time", until], ["name", now.name]]) {
      const element = section.querySelector(`.hub-agenda-${part}`);
      if (element.textContent !== text) element.textContent = text;
    }
    actions.hidden = !hubAgendaEnd.may_end || hubAgendaEnd.name !== now.name || until === "ending now";
    button.setAttribute("aria-label", `End now: ${now.name}`);
    change.setAttribute("aria-label", `Change end: ${now.name}`);
    if (!section.isConnected) dialog.querySelector(".hub-agenda-body").prepend(section);
  } else {
    actions.hidden = true;
    section.remove();
  }
  if (hadFocus && actions.hidden) dialog.querySelector(".popup-x").focus();
}

// ---- End now (#361) and Change end… (#367) in the agenda ----

async function askHubAgendaEnd() {
  const id = hubAgendaHub;
  if (id === null) return;
  const turn = ++hubAgendaEndTurn;
  const answer = hubSchedule[id]?.now && canCommand(id) ? await api(`/api/scheduled-links/on-now/${id}`).catch(() => null) : null;
  if (turn !== hubAgendaEndTurn || hubAgendaHub !== id) return; // asked again since, or closed
  hubAgendaEnd = answer || HUB_AGENDA_NO_END;
  if (hubAgendaEnded && !hubAgendaEnd.ending.includes(hubAgendaEnded)) hubAgendaSay(""); // it is over
  paintHubAgenda();
}

// What came of End now or Change end…, below the row.
function hubAgendaSay(text, isError = false) {
  const line = hubAgenda().querySelector(".hub-agenda-said");
  hubAgendaEnded = "";
  line.textContent = text;
  line.classList.toggle("form-error", isError);
  if (!text) return;
  line.tabIndex = -1; // only now, or the agenda would open with the focus here
  line.focus(); // the button is gone
}

// The focus on this button of the row again, unless a question or a form took the place of the one it opened.
function hubAgendaFocus(button) {
  if (hubAgenda().querySelector(".verb-slot").hasChildNodes()) return;
  (hubAgendaNow.actions.hidden || !button.isConnected ? hubAgenda().querySelector(".popup-x") : button).focus();
}

async function endHubAgenda() {
  const { button } = hubAgendaNow;
  const id = hubAgendaHub;
  const { name } = hubAgendaEnd;
  const ask = (question) => {
    if (hubAgendaHub !== id) return false; // closed while the server answered
    const answer = askInline(hubAgenda().querySelector(".verb-slot"), question); // js/verbs.js
    hubAgendaPlace();
    return answer;
  };
  let said = "";
  let failed = false;
  button.disabled = true;
  hubAgendaSay("");
  try {
    said = await askToEnd(`/api/scheduled-links/on-now/${id}/end`, ask);
  } catch (error) {
    said = error.message;
    failed = true;
  }
  button.disabled = false;
  if (hubAgendaHub !== id) {
    if (said) verbToast(said, { failed });
    return;
  }
  if (said) {
    hubAgendaSay(said, failed);
    if (!failed) hubAgendaEnded = name;
  } else {
    hubAgendaFocus(button);
  }
  hubAgendaPlace();
  await askHubAgendaEnd();
}

// The server says what the form has to name, and what it said goes back with what the person picks. When that is no longer
// so, it changes nothing and says what is so now, and the form comes up again with that.
async function changeHubAgendaEnd() {
  const { change } = hubAgendaNow;
  const id = hubAgendaHub;
  const slot = hubAgenda().querySelector(".verb-slot");
  const post = (body) => api(`/api/scheduled-links/on-now/${id}/change-end`, { method: "POST", body });
  const changed = "What is on now changed while you were choosing, so nothing was changed. Pick again.";
  let form = null;
  const pick = async (body) => {
    let answer;
    try {
      answer = await post(body);
    } catch (error) {
      const info = await api(`/api/scheduled-links/on-now/${id}`).catch(() => null);
      if (form.isConnected && (!info || info.may_end)) {
        hubAgendaPlaceSoon(); // the form says why, below its buttons
        throw error;
      }
      answer = { error: error.message }; // it is over or ending by now, so no other time would do
    }
    // Closed meanwhile, or a question took its place: nobody waits for the answer there.
    if (!form.isConnected) verbToast(answer.now ? changed : answer.error || `${answer.message}.`, { failed: !answer.message });
    return answer;
  };
  change.disabled = true;
  hubAgendaSay("");
  let answer = await post({}).catch((error) => ({ error: error.message }));
  change.disabled = false;
  while (answer.now && hubAgendaHub === id) {
    const { shown, ...now } = answer.now;
    const picked = askForEnd(slot, now.name, runningUntil(now), (body) => pick({ ...body, shown })); // js/scheduled-links.js
    if (form) slot.querySelector(".form-error").textContent = changed;
    form = slot.querySelector(".end-form");
    hubAgendaPlace();
    answer = await picked;
  }
  if (hubAgendaHub !== id) return;
  if (answer.error) {
    hubAgendaSay(answer.error, true);
  } else {
    if (answer.message) hubAgendaSay(`${answer.message}.`);
    hubAgendaFocus(change);
  }
  hubAgendaPlace();
  await askHubAgendaEnd();
}

// "19:45 – 21:00".
function hubAgendaSpan(start, ends) {
  return `${start} – ${ends}`;
}

function hubAgendaEntry(time, name, once) {
  const item = netmapEl("li");
  item.append(netmapEl("span", "hub-agenda-time", time), netmapEl("span", "hub-agenda-name", name));
  if (once) item.append(netmapEl("span", "hub-agenda-once", "One time"));
  return item;
}

// ---- A repeater's own line (#284) ----
//
// A repeater's card (on the map, on List and in its own section) has a line of its own under its name for the scheduled
// link that moves it: "Up next · into Hub · Sun 19:45", or "● On now · in Hub · until 21:15" while its run is on, from
// the message's `nodes`. It names the hub of ours it goes into, which opens that hub's agenda as the hub's own line does;
// for an outside node, which the message never names, it says the link's name instead, with no agenda to open. Its
// words wrap rather than being cut short, so they change the card's height: they are in the card's redraw signature
// (netmapCardShape) and painted on its sample too. It has no "in 4 h", which would change it every half minute.
//
//   cardScheduleSlot(card)    add the line to a card as repeaterCard builds it (js/repeater-card.js), hidden until it has one.
//   paintCardSchedule(card)   the line as the last message has it; patched only where its words change.
//   cardScheduleShape(card)   its words, for the card's redraw signature.

let nodeSchedule = {};

function cardScheduleSlot(card) {
  if (!hubScheduleOn()) return;
  const line = netmapEl("p", "rcard-schedule");
  line.hidden = true;
  card.querySelector(":scope > header").after(line);
}

// The line's parts, or null for none: what it is, where it goes, when, and the whole sentence.
function cardScheduleParts(id) {
  const line = nodeSchedule[id];
  const entry = line?.now || line?.next;
  if (!entry) return null;
  const hub = entry.into ? nodeLabel(entry.into) || entry.into : "";
  const where = hub ? `${line.now ? "in" : "into"} ${hub}` : entry.name;
  const time = line.now ? hubScheduleUntil(line.now) : entry.start_label;
  const label = line.now ? "On now" : "Up next";
  return { on: Boolean(line.now), label, where, time, into: entry.into, said: [label, entry.name, ...(hub ? [where] : []), time].join(" · ") };
}

function paintCardSchedule(card) {
  const line = card.querySelector(":scope > .rcard-schedule");
  if (!line) return;
  const parts = cardScheduleParts(repeaterCardId(card)); // js/repeater-card.js
  line.hidden = !parts;
  if (!parts) return;
  line.classList.toggle("on", parts.on);
  // A button where there is a hub's agenda to open, else words.
  const kind = parts.into ? "button" : "span";
  let words = line.firstElementChild;
  if (words?.localName !== kind) {
    words = netmapEl(kind, "rcard-schedule-words");
    if (kind === "button") {
      words.type = "button";
      words.setAttribute("aria-haspopup", "dialog");
      words.addEventListener("click", () => openHubAgenda(words.dataset.into, words));
    }
    line.replaceChildren(words);
  }
  if (parts.into) words.dataset.into = parts.into;
  const shown = `${parts.label}|${parts.where}|${parts.time}`;
  if (words.dataset.shown !== shown) {
    words.dataset.shown = shown;
    words.replaceChildren(netmapEl("span", "rcard-schedule-label", parts.label), " · ", parts.where, " · ",
      netmapEl("span", "rcard-schedule-time", parts.time));
  }
  if (words.title !== parts.said) words.title = parts.said; // the link's name, which the line leaves out
  if (hubAgendaHub !== null) hubAgendaPlaceSoon(); // the card may have moved as it was painted
}

function cardScheduleShape(card) {
  const line = card.querySelector(":scope > .rcard-schedule");
  return line && !line.hidden ? `|${line.textContent}` : "";
}
