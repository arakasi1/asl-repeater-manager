// Scheduled messages (#195). On a site with node roles, each saved message in
// Announce has Schedule…, a short form for when it plays and on which hub or
// repeater (#372), and Announce lists what is Coming up on its node. The server
// says where one can be scheduled, and works out every date shown by the rule it
// then plays by (asl_rm/message_schedule.py).
//
// Times are picked from 24-hour menus: a browser's own time field follows its
// language, which in the US means AM and PM.
//
// Loaded before app.js; uses its globals (api, sounds_state,
// soundsStatus, smallButton, nodeName, DAY_LABELS, ...),
// messages.js's messageText, message-words.js's wordsHere, advanced.js's announceOn and
// schedule-flags.js's scheduleSeen only when called.

const comingUp = { node: "", info: null };

// Where this person may schedule a message: each node, and the scope it plays to there, "links" or a repeater's "local".
function schedulePlaces() {
  return sounds_state.info.schedule_on || [];
}

// ---- Coming up ----

function comingUpSection() {
  let section = document.getElementById("coming-up");
  if (section) return section;
  section = messageText("section", "", "");
  section.id = "coming-up";
  section.append(messageText("h3", "", "Coming up"), messageText("div", "coming-list", ""));
  $("sound-list").closest("section").after(section);
  return section;
}

// Called whenever Announce is on another node, and after anything here has changed.
async function showComingUp(node = sounds_state.node) {
  if (!sounds_state.info?.messages) return false;
  const section = comingUpSection();
  comingUp.node = schedulePlaces().some((place) => place.node === node) ? node : "";
  section.hidden = !comingUp.node;
  if (!comingUp.node) return false;
  section.querySelector("h3").textContent = `Coming up on ${nodeName(node)}`;
  const list = section.querySelector(".coming-list");
  let info;
  try {
    info = await api(`/api/message-schedules?node=${encodeURIComponent(node)}`);
  } catch (error) {
    if (comingUp.node === node) list.replaceChildren(messageText("p", "form-error", error.message));
    return false;
  }
  if (comingUp.node !== node) return false; // another node was picked meanwhile
  comingUp.info = info;
  sounds_state.info.scheduled = info.scheduled;
  if (info.schedules.length) list.replaceChildren(...info.schedules.map(comingUpRow));
  else {
    const none = messageText("p", "muted small", "Nothing is scheduled here yet.");
    none.append(messageText("span", "coming-how", " Press Schedule… on a message."));
    list.replaceChildren(none);
  }
  scheduleSeen(info, node); // js/schedule-flags.js: the ⚠ of what is listed here goes
  return true;
}

function comingUpRow(item) {
  const row = messageText("div", "message", "");
  const about = messageText("div", "message-about", "");
  row.classList.toggle("paused", !item.enabled || item.over);
  const off = item.over ? " (done)" : item.enabled ? "" : " (paused)";
  const when = messageText("p", "", item.when + off);
  if (item.mode === "priority") when.append(" ", messageText("span", "coming-priority", "Priority"));
  about.append(messageText("strong", "message-title", item.title), when);
  if (item.next_run_label) about.append(messageText("p", "coming-next", `Next: ${item.next_run_label}`));
  if (item.text) about.append(messageText("p", "message-wording", item.text)); // as it is said on this node
  if (item.problem) about.append(messageText("p", "message-audio small", item.problem));
  const ran = item.last_run_label ? `Last: ${item.last_run_label} · ${item.last_result}` : "Not played yet";
  about.append(messageText("p", "muted small", `${ran} · added by ${item.owner}`));
  const buttons = messageText("div", "message-buttons", "");
  const button = (label, onClick) => {
    const made = smallButton(label, onClick);
    made.setAttribute("aria-label", `${label} ${item.title}, ${item.when}`);
    buttons.append(made);
  };
  if (!item.over) {
    button(item.enabled ? "Pause" : "Resume", () => changeSchedule(item, { method: "POST", body: { enabled: !item.enabled } },
      item.enabled ? "Paused" : "Resumed"));
  }
  button("Remove", () => {
    if (confirm(`Remove "${item.title}" from the schedule on ${nodeName(item.node)} (${item.when})?`)) {
      changeSchedule(item, { method: "DELETE" }, "Removed");
    }
  });
  row.append(about, buttons);
  return row;
}

// What is added to an answer when the gate that would speak a message didn't say whether it can (#373).
function uncheckedNote(answer) {
  return answer.unchecked ? ` ${answer.unchecked}.` : "";
}

async function changeSchedule(item, options, done) {
  try {
    const answer = await api(`/api/message-schedules/${item.id}`, options);
    soundsStatus(`${done}: ${item.title}, ${item.when}.${uncheckedNote(answer)}`);
  } catch (error) {
    soundsStatus(error.message, true);
  }
  await showComingUp();
}

// From a ⚠ (js/schedule-flags.js).
async function openComingUp(id) {
  await announceOn(id);
  if (sounds_state.node !== id) return; // a repeater was asked what it can play, and Announce was opened elsewhere meanwhile
  document.getElementById("coming-up")?.scrollIntoView({ block: "center" });
}

// One of a message's schedules, in a line.
function scheduledLine(item) {
  return `${item.where}: ${item.when}${item.enabled ? "" : " (paused)"}`;
}

// What is added to the question before a message is replaced: "" when it isn't scheduled.
function scheduledNote(name) {
  const items = sounds_state.info.scheduled?.[name] || [];
  return items.length ? `\n\nIt is scheduled, and plays the new one from then on:\n${items.map((item) => `- ${scheduledLine(item)}`).join("\n")}` : "";
}

// Where a message is scheduled, and what each schedule says, or why it can't, with ``text`` as its wording, for its editor: null when it isn't.
function scheduledWhere(name, text) {
  const items = sounds_state.info.scheduled?.[name];
  if (!items) return null;
  const about = messageText("div", "message-scheduled", "");
  const list = messageText("ul", "", "");
  list.append(...items.map((item) => {
    const line = messageText("li", "", scheduledLine(item));
    const { words, asks, unfilled, problem, long } = wordsHere(text, item.node, item.words);
    const blanks = unfilled.map((blank) => `{${blank}}`).join(" and ");
    // Only for the nodes this person may control does the page know the club name and callsign. How much a repeater's gate
    // takes is for the server to say, once it is saved (savedNote).
    const known = sounds_state.info.wording.nodes[item.node] && !(long && networkNode(item.node)?.role === "repeater");
    const stopped = blanks ? `Nothing is filled in there for ${blanks}. Remove it from the schedule first, or leave ${blanks} out.`
      : known ? problem : "";
    if (!stopped && !asks.length && !Object.keys(item.words).length) return line; // the preview above is enough
    line.append(messageText("div", stopped ? "message-audio" : "", stopped || `It will say: ${words}`));
    return line;
  }));
  about.append("It is scheduled, and plays what you save here from then on:", list);
  return about;
}

// What is added once a message was saved with other wording: which repeaters it is scheduled on can't say that, or didn't
// tell. "" when it can be said on all this person may control.
function savedNote({ unsayable = [], ...answer }) {
  return (unsayable.length ? ` But it can't play everywhere it is scheduled: ${unsayable.join(". ")}.` : "") + uncheckedNote(answer);
}

// ---- The form ----

// What a play does at its time when people talk; the Admin form has the same two (js/schedule-verbs.js).
const PLAY_MODES = `<legend>If someone is talking</legend>
        <label class="check"><input type="radio" name="mode" value="polite" checked> Polite: wait until nobody is (up to 5 minutes)</label>
        <label class="check"><input type="radio" name="mode" value="priority"> Priority: play at the set time all the same</label>`;

// What a monthly repeat is picked from; asl_rm/monthly.py holds the rule and its limits.
const MONTH_WEEKS = [["1", "1st"], ["2", "2nd"], ["3", "3rd"], ["4", "4th"], ["last", "Last"]];
const MONTH_WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const MONTH_DAYS = 31;
const MAX_DAYS_BEFORE = 28;
const TIME_PART = { hour: ["Hour", 24], minute: ["Minute", 60] };

function scheduleMessageDialog() {
  let dialog = document.getElementById("message-schedule-dialog");
  if (dialog) return dialog;
  dialog = document.createElement("dialog");
  dialog.id = "message-schedule-dialog";
  dialog.innerHTML = `
    <h2></h2>
    <p class="plan-clock hint"></p>
    <form>
      <label>Play on <select name="node"></select></label>
      <p class="plan-reach hint"></p>
      <fieldset class="scope plan-blanks">
        <legend>Fill in</legend>
        <div></div>
      </fieldset>
      <fieldset class="scope">
        <legend>Days</legend>
        <label class="check"><input type="radio" name="repeat" value="once" checked> Once on <input name="date" type="date" aria-label="Date"></label>
        <label class="check"><input type="radio" name="repeat" value="weekly"> Every week</label>
        <div class="schedule-days" data-repeat="weekly"></div>
        <label class="check"><input type="radio" name="repeat" value="weekday"> Every month, by weekday</label>
        <div class="schedule-days plan-weeks" data-repeat="weekday" role="group" aria-label="Weekday of the month"><select name="weekday" aria-label="Weekday"></select></div>
        <label class="check"><input type="radio" name="repeat" value="monthday"> Every month, by date</label>
        <div class="schedule-days" data-repeat="monthday"><select name="monthday" aria-label="Day of the month"></select></div>
        <p class="plan-short hint"></p>
        <label class="plan-before" data-repeat="weekday monthday">Play it <select name="before"></select></label>
        <label class="plan-until" data-repeat="weekly weekday monthday">Last date, if it should end. It still plays that day. <input name="until" type="date"></label>
      </fieldset>
      <fieldset class="scope">
        <legend>Times, 24-hour</legend>
        <div class="plan-times"></div>
        <button type="button" class="plan-add ghost">Add a time</button>
      </fieldset>
      <fieldset class="scope">${PLAY_MODES}</fieldset>
      <p class="plan-words small"></p>
      <section class="plan-runs" aria-live="polite">
        <h3>It will play</h3>
        <p class="plan-when"></p>
        <ul></ul>
        <p class="plan-unchecked message-audio small"></p>
      </section>
      <p class="form-error" role="alert"></p>
      <div class="dialog-actions"><button type="submit">Schedule</button></div>
    </form>`;
  const boxes = (name, choices) => choices.map(([value, label]) => {
    const wrap = messageText("label", "check", "");
    wrap.append(Object.assign(document.createElement("input"), { type: "checkbox", name, value }), label);
    return wrap;
  });
  dialog.querySelector(".schedule-days").replaceChildren(...boxes("day", DAY_LABELS.map((label, index) => [String(index), label])));
  dialog.querySelector(".plan-weeks").prepend(...boxes("week", MONTH_WEEKS));
  const form = dialog.querySelector("form");
  form.elements.weekday.append(new Option("Weekday", ""), ...MONTH_WEEKDAYS.map((label, index) => new Option(label, String(index))));
  form.elements.monthday.append(new Option("Day", ""), ...Array.from({ length: MONTH_DAYS }, (_, index) => new Option(String(index + 1))));
  form.elements.before.append(new Option("on that day", "0"), ...Array.from({ length: MAX_DAYS_BEFORE },
    (_, index) => new Option(`${index + 1} day${index ? "s" : ""} before`, String(index + 1))));
  form.addEventListener("input", () => fitScheduleMessage(form));
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    storeMessageSchedule(dialog, form);
  });
  dialog.querySelector(".plan-add").addEventListener("click", () => {
    addPlanTime(form).querySelector("select").focus();
    fitScheduleMessage(form);
  });
  document.body.append(dialog);
  popup(dialog); // js/popups.js
  return dialog;
}

function addPlanTime(form) {
  const row = messageText("div", "plan-time", "");
  const [hour, minute] = Object.entries(TIME_PART).map(([part, [label, count]]) => {
    const select = document.createElement("select");
    select.className = part;
    select.setAttribute("aria-label", label);
    const two = (number) => String(number).padStart(2, "0");
    select.append(new Option("--", ""), ...Array.from({ length: count }, (_, number) => new Option(two(number), two(number))));
    return select;
  });
  hour.addEventListener("change", () => { if (hour.value && !minute.value) minute.value = "00"; });
  const remove = smallButton("Remove", () => {
    const next = row.previousElementSibling || row.nextElementSibling;
    row.remove();
    next?.querySelector("select").focus();
    fitScheduleMessage(form);
  });
  remove.setAttribute("aria-label", "Remove this time");
  row.append(hour, ":", minute, remove);
  form.querySelector(".plan-times").append(row);
  return row;
}

function planTimes(form) {
  return [...form.querySelectorAll(".plan-time")].map((row) => [row.querySelector(".hour").value, row.querySelector(".minute").value]);
}

// The monthly rule picked, or null when it isn't monthly. What is still to be picked is left out of it.
function planMonthly(form) {
  const repeat = form.elements.repeat.value;
  const number = (name) => (form.elements[name].value ? Number(form.elements[name].value) : undefined);
  const before = number("before");
  if (repeat === "monthday") return { day: number("monthday"), before };
  if (repeat !== "weekday") return null;
  return { weeks: [...form.querySelectorAll("input[name=week]:checked")].map((box) => box.value), weekday: number("weekday"), before };
}

function messageScheduleBody(form) {
  const once = form.elements.repeat.value === "once";
  const weekly = form.elements.repeat.value === "weekly";
  return {
    name: form.dataset.name,
    words: filledBlanks(form), // js/message-blanks.js
    node: form.elements.node.value,
    times: planTimes(form).filter((parts) => parts.every(Boolean)).map((parts) => parts.join(":")),
    days: weekly ? [...form.querySelectorAll("input[name=day]:checked")].map((box) => Number(box.value)) : [],
    monthly: planMonthly(form),
    date: once ? form.elements.date.value : "",
    until: once ? "" : form.elements.until.value,
    mode: form.elements.mode.value,
  };
}

const PLAN_REACH = {
  links: "It plays on the hub and every connected link. It is skipped while an outside node that one of your nodes dialed would hear it.",
  local: "It plays on this repeater's own radio only, also while the repeater is linked. To reach every linked repeater, pick the hub.",
};

function planPlace(form) {
  return schedulePlaces().find((item) => item.node === form.elements.node.value);
}

// What its message says on the node picked: js/message-words.js.
function planWords(form) {
  return wordsHere(form.dataset.text, form.elements.node.value, filledBlanks(form));
}

// What stops it from playing there, or is still to be picked before there is anything to show or save; "" when nothing is.
function planMissing(form, body) {
  const { blanks, unfilled, problem, long } = planWords(form);
  // How much a repeater's gate takes is for the server to say.
  if (blanks && problem && !(long && planPlace(form).scope === "local")) return problem;
  if (unfilled.length) return blanksLeft(unfilled);
  if (form.elements.repeat.value === "once" && !body.date) return "Pick a date.";
  if (form.elements.repeat.value === "weekly" && !body.days.length) return "Pick at least one day.";
  if (body.monthly?.weeks && !body.monthly.weeks.length) return "Pick 1st, 2nd, 3rd, 4th or last.";
  if (body.monthly?.weeks && body.monthly.weekday === undefined) return "Pick a weekday.";
  if (form.elements.repeat.value === "monthday" && !body.monthly.day) return "Pick a day of the month.";
  if (!body.times.length || planTimes(form).some((parts) => parts.some(Boolean) && !parts.every(Boolean))) return "Pick a time.";
  return "";
}

function fitScheduleMessage(form) {
  const repeat = form.elements.repeat.value;
  form.elements.date.disabled = repeat !== "once";
  for (const part of form.querySelectorAll("[data-repeat]")) part.hidden = !part.dataset.repeat.split(" ").includes(repeat);
  const day = Number(form.elements.monthday.value);
  form.querySelector(".plan-short").textContent = repeat === "monthday" && day > 28
    ? `A month without a ${day}${day === 31 ? "st" : "th"} is skipped.` : "";
  const rows = form.querySelectorAll(".plan-time");
  for (const row of rows) row.querySelector("button").hidden = rows.length < 2;
  form.querySelector(".plan-reach").textContent = PLAN_REACH[planPlace(form).scope];
  const { words, stranger } = planWords(form);
  form.querySelector(".plan-words").replaceChildren(...(words
    ? [messageText("span", "muted", `On ${nodeName(form.elements.node.value)} it says: `), words,
      ...(stranger ? [messageText("div", "message-audio", stranger)] : [])] : []));
  form.querySelector(".form-error").textContent = "";
  clearTimeout(fitScheduleMessage.timer);
  fitScheduleMessage.timer = setTimeout(() => previewSchedule(form), 200);
}

let planAsked = 0;

async function previewSchedule(form) {
  const asked = ++planAsked;
  const body = messageScheduleBody(form);
  const show = (text, runs = [], isError = false, unchecked = "") => {
    if (asked !== planAsked) return; // something was picked since
    const when = form.querySelector(".plan-when");
    when.textContent = text;
    when.classList.toggle("form-error", isError);
    form.querySelector(".plan-runs ul").replaceChildren(...runs.map((run) => messageText("li", "", run)));
    form.querySelector(".plan-unchecked").textContent = unchecked;
  };
  const missing = planMissing(form, body);
  if (missing) {
    show(missing);
    return;
  }
  try {
    const answer = await api("/api/message-schedules/preview", { method: "POST", body });
    show(`${answer.when}.`, answer.more ? [...answer.runs, "and so on"] : answer.runs, false, uncheckedNote(answer).trim());
  } catch (error) {
    show(`${error.message[0].toUpperCase()}${error.message.slice(1)}.`, [], true);
  }
}

async function scheduleMessage(item) {
  const nodes = schedulePlaces().map((place) => place.node);
  const node = nodes.includes(sounds_state.node) ? sounds_state.node : nodes[0];
  let info;
  try {
    info = await api(`/api/message-schedules?node=${encodeURIComponent(node)}`); // for today's date and the clock there now
  } catch (error) {
    soundsStatus(error.message, true);
    return;
  }
  const dialog = scheduleMessageDialog();
  const form = dialog.querySelector("form");
  form.reset();
  form.dataset.name = item.name;
  form.dataset.text = item.text;
  const { asks } = wordsHere(item.text);
  blankFields(form.querySelector(".plan-blanks div"), asks);
  form.querySelector(".plan-blanks").hidden = !asks.length;
  dialog.querySelector("h2").textContent = `Schedule "${item.title}"`;
  dialog.querySelector(".plan-clock").textContent = `Times are on the dashboard's clock${info.timezone ? ` (${info.timezone})` : ""}. `
    + `It is ${DAY_LABELS[info.weekday]} ${info.now} there now.`;
  form.elements.node.replaceChildren(...nodes.map((id) => new Option(nodeName(id), id, id === node, id === node)));
  form.elements.date.min = form.elements.date.value = form.elements.until.min = info.today;
  form.querySelector(".plan-times").replaceChildren();
  addPlanTime(form);
  fitScheduleMessage(form);
  dialog.showModal();
}

async function storeMessageSchedule(dialog, form) {
  const failed = form.querySelector(".form-error");
  const button = form.querySelector("button[type=submit]");
  const body = messageScheduleBody(form);
  failed.textContent = planMissing(form, body);
  if (failed.textContent) return;
  button.disabled = true;
  try {
    const answer = await api("/api/message-schedules", { method: "POST", body });
    const { schedule } = answer;
    dialog.close();
    await showComingUp();
    soundsStatus(`Scheduled ${schedule.title} on ${nodeName(schedule.node)}: ${schedule.when}. Next: ${schedule.next_run_label}.${uncheckedNote(answer)}`);
  } catch (error) {
    failed.textContent = error.message;
  } finally {
    button.disabled = false;
  }
}
