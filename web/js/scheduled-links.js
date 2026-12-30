// Scheduled links (#148). On a site with node
// roles, each hub card and repeater tile a person may control has Scheduled
// links… in its menu: a named window during which the node is linked somewhere
// and then put back. The dialog lists them and adds, edits, pauses and removes
// them. The server checks every one, works out the next run and carries it out.
// On a site with a bridge, a hub's has a box to keep the bridge in (#319).
// A bridge has scheduled links of its own (#320): it goes into our hubs only and has no
// alerts, and one whose start waits for an outside link to end says so here. Its box (#321) has it join on time
// all the same, and stay for the whole window.
// A running one has End now (#360): the server asks, and ends it as its end time would. Beside it, Change end… (#366) moves
// its end for that window only. Saving another end time for one that is running asks whether that one ends then too (#368).
//
// While one is linked, people who are logged in see its name: in place of
// Linked on the hub's row for an outside node, on the line below a row between
// two of our own nodes (#178), and on the tile of a repeater
// that is out on it or that it put into a hub.
//
// Each hub card says what is next on it ("Next: Sunday Net, Sun Jan 17, 19:45
// MST"), to everyone who may watch the network, people who aren't logged in too
// (#150). The dialog lists links with the same name and times
// as one group.
//
// Loaded before app.js; uses app.js globals (state, api, canCommand, nodeLabel,
// nodeName, networkNode, smallButton, whenLabel, ...), verbs.js's actionsMenu,
// menuItem and askInline, schedule-flags.js's scheduleSeen and link-alerts.js
// only when called.

const linksDialog = { info: null, editing: null, node: "" };

function scheduledLinksMenu(host, id, kind) {
  if (!canCommand(id)) return;
  const name = nodeLabel(id) || id;
  const menu = actionsMenu(host, id, kind, `Scheduled links of ${name}`);
  menu.querySelector(".menu-panel").append(
    menuItem("Scheduled links…", `Link ${name} somewhere at set times, and put it back after`, menu, () => openScheduledLinks(id)));
}

// ---- The names of the links they made ----

// {node that was linked: {far end: name}}, from the websocket's link_names message.
let linkNames = {};

function onLinkNames(names) {
  linkNames = names;
  redrawNetwork();
}

function scheduledLinkName(node, far) {
  return linkNames[String(node)]?.[String(far)] || "";
}

// The name as a tag where the class tag Linked would be, or null for a link no scheduled link made.
function scheduledLinkTag(node, far) {
  const name = scheduledLinkName(node, far);
  if (!name) return null;
  const badge = tag(name, "class-tag class-linked scheduled-link-tag");
  badge.title = `Linked by the scheduled link "${name}"`;
  return badge;
}

// Fork feature (scheduled links between our own nodes, #178): what a scheduled link made between two
// nodes as {node, far, name}, node being the one that was linked, which either of them may be. Null for any other link.
function scheduledLinkBetween(one, other) {
  for (const [node, far] of [[one, other], [other, one]]) {
    const name = scheduledLinkName(node, far);
    if (name) return { node, far, name };
  }
  return null;
}

// A hub's row for one of our own nodes keeps its tag, so the name goes on the line below it, in front of the end.
// A scheduled link whose node was moved by hand is kept until its end time. If one the other way round starts in that
// time there are two, and the hub that dialed is the one that was linked, on both hubs' cards.
function scheduledLinkLine(hub, conn) {
  const id = String(conn.node);
  const made = conn.direction === "OUT" ? scheduledLinkBetween(hub, id) : scheduledLinkBetween(id, hub);
  if (!made) return null;
  const line = tag("", "scheduled-link-line");
  const name = tag(made.name, "scheduled-link-name");
  name.title = `Linked by the scheduled link "${made.name}"`;
  const end = scheduledLinkEnd(made.node, made.far); // js/link-ends.js
  line.append(name, ...(end ? [" · ", end] : []));
  return line;
}

// What follows a hub on the tile of a repeater that a scheduled link put into it.
function scheduledIntoHub(id, hub) {
  const made = scheduledLinkBetween(id, hub);
  return made ? ` · ${made.name}` : "";
}

// ---- What is next on each hub ----

// {hub: {name, start}}, from the websocket's next_links message. The start is in words, on the dashboard's clock.
let nextLinks = {};

function onNextLinks(links) {
  nextLinks = links;
  for (const card of $("hub-cards").querySelectorAll(":scope > .hub-card")) paintNextLink(card);
}

function paintNextLink(card) {
  const hub = card.dataset.hub;
  const next = nextLinks[hub];
  const line = hub && hubParts(card).next; // js/hub-panels.js
  if (!line) return;
  line.hidden = !next || hubScheduleOn(); // Fork feature (hub schedule, #268): the box's line says it there
  line.textContent = next ? `Next: ${next.name}, ${next.start}` : "";
}

// ---- The dialog ----

function scheduledLinksDialog() {
  let dialog = document.getElementById("links-dialog");
  if (dialog) return dialog;
  dialog = document.createElement("dialog");
  dialog.id = "links-dialog";
  dialog.className = "wide";
  dialog.innerHTML = `
    <h2>Scheduled links</h2>
    <p class="links-clock hint"></p>
    <ul class="links-running" aria-label="Running now"></ul>
    <p class="links-ended hint" role="status" tabindex="-1"></p>
    <ul class="links-list"></ul>
    <form class="links-form">
      <h3 class="links-form-title"></h3>
      <label>Name <input name="name" maxlength="40" required autocomplete="off" placeholder="for example Sunday Evening Net" aria-describedby="links-public"></label>
      <p class="hint" id="links-public"></p>
      <div class="links-fields">
        <label>Node <select name="node"></select></label>
        <label>Link it to <select name="hub"></select></label>
        <label class="links-number">Node number <input name="number" inputmode="numeric" pattern="[0-9]{1,8}" maxlength="8" autocomplete="off"></label>
      </div>
      <label class="check links-keep" hidden><input type="checkbox" name="keep"> <span></span></label>
      <p class="links-bridge hint" hidden>Not ticked, the bridge is never in the hub while that is linked to an outside node: it stays where it is
        until that link ends, if that is before the end time. Nothing is said on the air.</p>
      <div class="links-fields">
        <label>Start <input name="start" type="time" required></label>
        <label>End <input name="end" type="time" required></label>
      </div>
      <p class="links-overnight hint" hidden>It ends the next day.</p>
      <fieldset class="scope">
        <legend>When</legend>
        <label class="check"><input type="radio" name="repeat" value="weekly" checked> Every week on</label>
        <div class="links-days schedule-days"></div>
        <label class="check"><input type="radio" name="repeat" value="once"> Once on <input name="date" type="date" aria-label="Date"></label>
      </fieldset>
      <p class="links-error form-error" role="alert"></p>
      <div class="verb-slot"></div>
      <div class="dialog-actions">
        <button type="button" class="links-cancel ghost" hidden>Cancel edit</button>
        <button type="submit" class="links-submit">Add</button>
      </div>
      <p class="links-status hint" role="status"></p>
    </form>
    <p class="hint">At the start the node is linked to its target, and every link it had dialed is dropped. At the end it goes back to those links.
      If it is already on the target at the start, nothing is sent. If someone has moved it by hand before the end, it stays where they put it.</p>
    <p class="hint">It runs with the permissions of the person who added or last edited it.</p>`;
  dialog.querySelector(".links-days").replaceChildren(...DAY_LABELS.map((label, index) => {
    const wrap = document.createElement("label");
    wrap.className = "check";
    wrap.append(Object.assign(document.createElement("input"), { type: "checkbox", name: "day", value: String(index) }), label);
    return wrap;
  }));
  // With public = none only people who log in see any of the page.
  // Fork feature (hub schedule, #268): the box's line also has the end, and whether it is on now.
  const seen = hubScheduleOn() ? "the name, times and whether it is on now in the hub's box" : "the name and start time on the hub's card";
  dialog.querySelector("#links-public").textContent = state.boot.public === "none"
    ? `Everyone who logs in sees ${seen}.`
    : `Visitors see ${seen} without logging in.`;
  const form = dialog.querySelector(".links-form");
  form.addEventListener("change", updateLinksForm);
  linkAlertsField(form); // js/link-alerts.js
  form.addEventListener("submit", saveScheduledLink);
  form.addEventListener("input", dropRunningQuestion); // it is about what was typed before
  dialog.querySelector(".links-cancel").addEventListener("click", () => editScheduledLink(null));
  document.body.append(dialog);
  popup(dialog); // js/popups.js
  return dialog;
}

function linksStatus(text, isError = false) {
  const line = scheduledLinksDialog().querySelector(".links-status");
  line.textContent = text;
  line.classList.toggle("form-error", isError);
}

async function openScheduledLinks(node) {
  linksDialog.node = String(node);
  const dialog = scheduledLinksDialog();
  for (const ask of dialog.querySelectorAll(".verb-ask")) ask.dispatchEvent(new Event("cancel")); // left open the last time
  if (!(await loadScheduledLinks())) return;
  editScheduledLink(null);
  linksStatus("");
  linksEnded("");
  if (!dialog.open) dialog.showModal();
}

async function loadScheduledLinks(options) {
  let info;
  try {
    info = await api("/api/scheduled-links");
  } catch (error) {
    if (scheduledLinksDialog().open) linksStatus(error.message, true);
    else showResult("Scheduled links", error.message);
    return false;
  }
  showScheduledLinks(info, options);
  return true;
}

// `ofRun`: for what came of a run, which is no reason to take away a question that is open in the list of links. That list is
// then drawn once it closes.
function showScheduledLinks(info, { ofRun = false } = {}) {
  const dialog = scheduledLinksDialog();
  linksDialog.info = info;
  const zone = info.timezone ? ` (${info.timezone})` : "";
  dialog.querySelector(".links-clock").textContent =
    `Times are on the dashboard's clock${zone}. It is ${DAY_LABELS[info.weekday]} ${info.now} there now.`;
  showRunning();
  if (!ofRun || !dialog.querySelector(".links-list .verb-ask")) showLinks();
}

function showLinks() {
  const { links } = linksDialog.info;
  const list = scheduledLinksDialog().querySelector(".links-list");
  // The node the dialog was opened for first, then the rest in the server's order.
  const about = (link) => (link.node === linksDialog.node || link.target === linksDialog.node ? 0 : 1);
  const first = (group) => Math.min(...group.map(about));
  list.replaceChildren(...linkGroups(links).sort((a, b) => first(a) - first(b)).map(groupItem));
  if (!links.length) list.append(linksText("li", "muted small", "Nothing is scheduled yet."));
  scheduleSeen(linksDialog.info); // js/schedule-flags.js: the ⚠ of what is listed here goes
}

function linksText(element, className, text) {
  return Object.assign(document.createElement(element), { className, textContent: text });
}

function linksPath(item) {
  return `${nodeLabel(item.node) || item.node} → ${nodeLabel(item.target) || item.target}`;
}

// An entry with an open form or question stays as and where it is, since what was typed and the focus would go. It is drawn
// again once that closes.
function showRunning() {
  const list = scheduledLinksDialog().querySelector(".links-running");
  // A button that has the focus keeps it as it is drawn again. Its label names the entry too.
  const label = document.activeElement?.closest(".links-running button") && document.activeElement.getAttribute("aria-label");
  const open = new Map([...list.children].filter((item) => item.querySelector(".verb-ask")).map((item) => [item.dataset.run, item]));
  for (const item of [...list.children]) if (!open.has(item.dataset.run)) item.remove();
  let next = list.firstElementChild;
  for (const run of linksDialog.info.running) {
    const kept = open.get(String(run.id));
    if (kept) next = kept.nextElementSibling;
    else list.insertBefore(runningItem(run), next);
  }
  if (label) [...list.querySelectorAll("button")].find((button) => button.getAttribute("aria-label") === label)?.focus();
}

function runningUntil(run) {
  if (run.ending) return "ending now";
  return run.waiting ? `waiting for a pause since ${run.ends_label}` : `until ${run.ends_label}`;
}

function runningItem(run) {
  const item = document.createElement("li");
  item.dataset.run = run.id;
  const moved = `. ${nodeLabel(run.node) || run.node} was moved by hand and isn't on ${nodeLabel(run.target) || run.target} now.`;
  item.dataset.node = run.node;
  const what = document.createElement("div");
  what.className = "links-what";
  what.append(linksText("strong", "", run.name), ` is running: ${linksPath(run)}, ${runningUntil(run)}${run.moved ? moved : ""}`);
  item.append(what);
  if (run.may_end) {
    const actions = document.createElement("div");
    actions.className = "links-actions";
    const ask = document.createElement("div");
    ask.className = "verb-slot";
    const button = smallButton("End now", () => endRunNow(run, ask, button));
    button.setAttribute("aria-label", `End now: ${run.name}, ${linksPath(run)}`);
    const change = smallButton("Change end…", () => changeRunEnd(run, ask, change));
    change.classList.add("links-change-end");
    change.setAttribute("aria-label", `Change end: ${run.name}, ${linksPath(run)}`);
    actions.append(button, change);
    item.append(actions, ask);
  }
  return item;
}

// What came of End now or Change end, right below the entries: the dialog's other status line is at the end of its form.
function linksEnded(text, isError = false) {
  const line = scheduledLinksDialog().querySelector(".links-ended");
  line.textContent = text;
  line.classList.toggle("form-error", isError);
  if (text && !linksAnswering()) line.focus(); // the button is gone
}

// Whether someone is at an open form or question by now, which the focus isn't taken from.
function linksAnswering() {
  return Boolean(document.activeElement?.closest("#links-dialog .verb-ask"));
}

// End now (#360), here and in a hub's agenda (js/hub-schedule.js): what the server says of it, or "" when the person says
// no. `ask(question)` is true for Yes. That goes back with the question it answers, and the server asks again when it no
// longer fits, as for the verbs.
async function askToEnd(path, ask) {
  let data = await api(path, { method: "POST", body: {} });
  while (data.confirm) {
    const { confirm: question } = data;
    if (!await ask(question)) return "";
    data = await api(path, { method: "POST", body: { confirm: question } });
  }
  return `${data.message}.`;
}

async function endRunNow(run, ask, button) {
  button.disabled = true;
  linksEnded("");
  try {
    const said = await askToEnd(`/api/scheduled-links/running/${run.id}/end`, (question) => askInline(ask, question));
    if (!said) {
      button.disabled = false;
      if (!ask.hasChildNodes()) button.focus(); // unless Change end took the question's place
      showRunning(); // what waited for the question
      return;
    }
    await loadScheduledLinks({ ofRun: true });
    linksEnded(said);
  } catch (error) {
    await loadScheduledLinks({ ofRun: true });
    linksEnded(error.message, true);
  }
}

// Change end (#366), for the dialog and a hub's agenda (js/hub-schedule.js): a form in `host`, in place of a question there.
// It names what is running and its present end, `until` ("until 21:00 MST"). What the person picks goes to `send` as
// { minutes } to add or the { time } to end at ("21:30"), which is on the dashboard's clock, whatever zone this browser is in.
// What `send` returns closes the form and is returned here. What it throws is said in the form, which stays open for another
// time. "" for Cancel.
function askForEnd(host, name, until, send) {
  return new Promise((resolve) => {
    host.querySelector(".verb-ask")?.dispatchEvent(new Event("cancel"));
    const form = document.createElement("form");
    form.className = "verb-ask end-form";
    form.noValidate = true;
    form.setAttribute("aria-label", `Change end of ${name}`);
    form.innerHTML = `
      <p class="end-form-what"><strong></strong> <span></span></p>
      <div class="end-form-more"></div>
      <div class="end-form-time"><label>or at <input name="time" type="time"></label><button type="submit" class="ghost tiny">Set</button></div>
      <p class="form-error" role="alert"></p>`;
    form.querySelector("strong").textContent = `Change end of ${name}`;
    form.querySelector("span").textContent = `Now ${until}`;
    const done = (answer) => {
      form.remove();
      resolve(answer);
    };
    const pick = async (body, button) => {
      const said = form.querySelector(".form-error");
      said.textContent = "";
      for (const item of form.elements) item.disabled = true;
      try {
        done(await send(body));
      } catch (error) {
        for (const item of form.elements) item.disabled = false;
        said.textContent = error.message;
        if (form.contains(document.activeElement) || document.activeElement === document.body) button.focus();
      }
    };
    for (const minutes of [15, 30, 60]) {
      const button = smallButton(`+${minutes} min`, () => pick({ minutes }, button));
      form.querySelector(".end-form-more").append(button);
    }
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      if (form.time.value) pick({ time: form.time.value }, form.time);
      else form.time.focus();
    });
    form.addEventListener("cancel", () => done(""));
    const cancel = smallButton("Cancel", () => done(""));
    cancel.classList.add("end-form-cancel");
    form.querySelector(".end-form-time").append(cancel);
    host.append(form);
    form.querySelector("button").focus();
  });
}

async function changeRunEnd(run, ask, button) {
  linksEnded("");
  const said = await askForEnd(ask, run.name, runningUntil(run), async (body) => {
    try {
      const { message } = await api(`/api/scheduled-links/running/${run.id}/change-end`, { method: "POST", body });
      return { text: `${message}.` };
    } catch (error) {
      const info = await api("/api/scheduled-links").catch(() => null);
      if (!info || info.running.some((item) => item.id === run.id && item.may_end)) throw error;
      return { text: error.message, isError: true }; // it is over or ending by now, so no other time would do
    }
  });
  if (!said) {
    if (!ask.hasChildNodes()) button.focus(); // unless End now's question took the form's place
    showRunning(); // what waited for the form
    linksRunsChanged();
    return;
  }
  await loadScheduledLinks({ ofRun: true });
  linksEnded(said.text, said.isError);
  if (!linksAnswering()) scheduledLinksDialog().querySelector(`.links-running li[data-run="${run.id}"] .links-change-end`)?.focus();
}

// Whether someone changed when this one ends since the list was drawn (link-ends.js has what is so now).
function runEndChanged(run) {
  const now = linkEnds.runs[run.node]?.[run.target];
  return Boolean(now) && now.ends !== run.ends;
}

// When the runs change on the server (link-ends.js) while the list has one that is ending, or whose end was changed, show
// what came of it. Not under someone's hands: with a question open, also one that was opened as the list was fetched, it waits
// for the next change, and with the focus in the list that stays.
async function linksRunsChanged() {
  const dialog = document.getElementById("links-dialog");
  const ending = linksDialog.info?.running.some((run) => run.ending);
  const asking = () => dialog.querySelector(".verb-ask");
  if (!dialog?.open || !(ending || linksDialog.info.running.some(runEndChanged)) || asking()) return;
  const info = await api("/api/scheduled-links").catch(() => null);
  if (!info || asking()) return;
  if (dialog.querySelector(".links-list :focus")) {
    linksDialog.info.running = info.running;
    showRunning();
  } else {
    showScheduledLinks(info);
  }
  if (ending && !linksDialog.info.running.some((run) => run.ending)) dialog.querySelector(".links-ended").textContent = "";
}

// Links with the same name and times, as lists of one or more: a net made of several reads as one group.
function linkGroups(links) {
  const groups = new Map();
  for (const link of links) {
    const key = JSON.stringify([link.name, link.when]);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(link);
  }
  return [...groups.values()];
}

// The site's bridges by name, which a hub's link can keep in; "" on a site with none.
function linksBridges() {
  return (linksDialog.info.bridges || []).map((id) => nodeLabel(id) || id).join(" and ");
}

// What the list says of a link that keeps bridges in: a hub's keeps the site's, a bridge's own itself.
function linksKeepText(link) {
  if (!link.keep_in || !linksBridges()) return "";
  return networkRole(link.node) === "bridge" ? `Keeps ${nodeLabel(link.node) || link.node} in for the whole window` : `Keeps ${linksBridges()} in`;
}

function nextRunLine(link) {
  return link?.next_run_label ? [linksText("div", "muted small", `Next: ${link.next_run_label}`)] : [];
}

function groupItem(links) {
  if (links.length === 1) return scheduledLinkItem(links[0]);
  const item = document.createElement("li");
  item.className = "links-group";
  const members = document.createElement("ul");
  members.append(...links.map((link) => scheduledLinkItem(link, true)));
  item.append(
    linksText("strong", "", links[0].name),
    linksText("div", "", links[0].when),
    ...nextRunLine(links.find((link) => link.next_run_label)),
    members,
  );
  return item;
}

// One link, on its own or under its group's name and times.
function scheduledLinkItem(link, inGroup = false) {
  const item = document.createElement("li");
  item.className = "links-item";
  item.classList.toggle("paused", !link.enabled);
  const what = document.createElement("div");
  what.className = "links-what";
  const ran = link.last_run ? `Last: ${whenLabel(link.last_run)} · ${link.last_result}` : "Not run yet";
  const off = link.enabled ? "" : link.date && link.last_run ? " (done)" : " (paused)";
  what.append(
    ...(inGroup ? [linksText("div", "", `${linksPath(link)}${off}`)] : [
      linksText("strong", "", link.name),
      linksText("div", "", linksPath(link)),
      linksText("div", "", `${link.when}${off}`),
      ...nextRunLine(link),
    ]),
    ...(linksKeepText(link) ? [linksText("div", "small", linksKeepText(link))] : []),
    ...(link.waiting ? [linksText("div", "links-waiting small", link.waiting)] : []),
    linksText("div", "muted small", `${ran} · added by ${link.owner}`),
  );
  const actions = document.createElement("div");
  actions.className = "links-actions";
  const ask = document.createElement("div");
  ask.className = "verb-slot";
  if (link.editable) {
    actions.append(
      smallButton("Edit", () => editScheduledLink(link)),
      smallButton(link.enabled ? "Pause" : "Resume", () => toggleScheduledLink(link)),
      smallButton("Remove", () => removeScheduledLink(link, ask)),
    );
  }
  item.append(what, actions, ask);
  return item;
}

// Pausing, editing and removing leave a run in progress alone, so say when it ends.
function stillRunning(link) {
  const run = linksDialog.info.running.find((item) => item.link === link.id);
  if (!run) return "";
  if (run.ending) return " The run in progress is ending now.";
  return ` The run in progress still ends ${run.waiting ? "at the next pause" : run.ends_label}.`;
}

async function changeScheduledLink(link, options, done) {
  const running = stillRunning(link);
  try {
    await api(`/api/scheduled-links/${link.id}`, options);
    if (linksDialog.editing === link.id) editScheduledLink(null);
    await loadScheduledLinks();
    linksStatus(`${done} ${link.name}.${running}`);
  } catch (error) {
    linksStatus(error.message, true);
  }
}

function toggleScheduledLink(link) {
  return changeScheduledLink(link, { method: "POST", body: { enabled: !link.enabled } }, link.enabled ? "Paused" : "Resumed");
}

async function removeScheduledLink(link, ask) {
  if (!await askInline(ask, `Remove ${link.name}?${stillRunning(link)}`)) {
    if (!scheduledLinksDialog().querySelector(".links-list .verb-ask")) showLinks(); // what waited for the question
    return;
  }
  await changeScheduledLink(link, { method: "DELETE" }, "Removed");
}

// ---- The form ----

const OTHER_NODE = "other";

function linksTarget(form) {
  return form.hub.value === OTHER_NODE ? form.number.value.trim() : form.hub.value;
}

function updateLinksForm() {
  const form = scheduledLinksDialog().querySelector(".links-form");
  const node = form.node.value;
  const before = form.hub.value;
  const hubs = (state.network?.hubs || []).filter((hub) => hub !== node);
  // With control = hub a repeater's links are made from the hubs, so it can only go into one. A bridge only ever does.
  const bridge = networkRole(node) === "bridge";
  const hubsOnly = bridge || (networkNode(node)?.role === "repeater" && networkNode(node)?.control === "hub");
  form.querySelector(".links-bridge").hidden = !bridge;
  form.hub.replaceChildren(...hubs.map((hub) => new Option(nodeName(hub), hub)),
    ...(hubsOnly ? [] : [new Option("Another node…", OTHER_NODE)]));
  if ([...form.hub.options].some((option) => option.value === before)) form.hub.value = before;
  const other = form.hub.value === OTHER_NODE;
  form.querySelector(".links-number").hidden = !other;
  form.number.disabled = !other;
  form.number.required = other;
  updateLinksKeep(form);
  const once = form.repeat.value === "once";
  for (const box of form.querySelectorAll("input[name=day]")) box.disabled = once;
  form.date.disabled = !once;
  form.querySelector(".links-overnight").hidden = !(form.start.value && form.end.value && form.end.value < form.start.value);
}

// The box to keep the bridge in. On a hub's link, who may not control every bridge gets it only on one that has it, to
// turn it off. A bridge's own link has another one, so a tick made for the one isn't taken for the other.
function updateLinksKeep(form) {
  const { bridges = [], links } = linksDialog.info;
  const had = links.some((link) => link.id === linksDialog.editing && link.keep_in);
  const box = form.querySelector(".links-keep");
  const own = networkRole(form.node.value) === "bridge";
  box.hidden = !bridges.length || !(own || (state.network?.hubs?.includes(form.node.value) && (had || bridges.every(canCommand))));
  if (box.hidden) return;
  if (box.dataset.kind !== (own ? "bridge" : "hub")) form.keep.checked = false;
  box.dataset.kind = own ? "bridge" : "hub";
  if (own) {
    const hub = nodeLabel(form.hub.value) || form.hub.value;
    box.querySelector("span").textContent = `Join ${hub} even if it is linked to an outside node, and stay until the end. `
      + `${nodeLabel(form.node.value) || form.node.value} will be heard there.`;
    return;
  }
  const where = form.hub.value === OTHER_NODE ? linksTarget(form) || "the outside node"
    : `any outside node that ${nodeLabel(form.hub.value) || form.hub.value} is linked to`;
  box.querySelector("span").textContent = `Keep ${linksBridges()} in. ${bridges.length > 1 ? "They" : "It"} will be heard on ${where}.`;
}

function editScheduledLink(link) {
  const dialog = scheduledLinksDialog();
  const form = dialog.querySelector(".links-form"); // not Change end's
  const info = linksDialog.info;
  linksDialog.editing = link ? link.id : null;
  dropRunningQuestion();
  form.reset();
  form.node.replaceChildren(...info.nodes.map((id) => new Option(nodeName(id), id)));
  const node = link ? link.node : linksDialog.node;
  if (info.nodes.includes(node)) form.node.value = node;
  else if (link) form.node.append(new Option(nodeName(node), node, true, true));
  updateLinksForm();
  if (link) {
    form.name.value = link.name;
    const ours = [...form.hub.options].some((option) => option.value === link.target);
    form.hub.value = ours ? link.target : OTHER_NODE;
    if (!ours) form.number.value = link.target;
    form.start.value = link.start;
    form.end.value = link.end;
    form.repeat.value = link.date ? "once" : "weekly";
    form.keep.checked = link.keep_in;
  }
  for (const box of form.querySelectorAll("input[name=day]")) {
    box.checked = link ? link.days.includes(Number(box.value)) : Number(box.value) === info.weekday;
  }
  form.date.min = info.today;
  form.date.value = link?.date || info.today;
  dialog.querySelector(".links-form-title").textContent = link ? `Edit ${link.name}` : "Add a scheduled link";
  dialog.querySelector(".links-submit").textContent = link ? "Save changes" : "Add";
  dialog.querySelector(".links-cancel").hidden = !link;
  dialog.querySelector(".links-error").textContent = "";
  updateLinksForm();
  setLinkAlerts(form, link);
  if (link) form.scrollIntoView({ block: "nearest" });
}

function dropRunningQuestion() {
  scheduledLinksDialog().querySelector(".links-form > .verb-slot > .verb-ask")?.dispatchEvent(new Event("cancel"));
}

// The server's question whether the one that is running ends at the new time too (#368), in place of the form's buttons.
// `send(too)` saves for either answer, and what it returns is returned here. What it throws is said in the question, which
// stays open for another answer. null for Cancel, and when the form was changed or left meanwhile.
function askAboutRunning(form, question, send) {
  return new Promise((resolve) => {
    dropRunningQuestion();
    const box = document.createElement("div");
    box.className = "verb-ask end-form";
    box.setAttribute("role", "alertdialog");
    box.setAttribute("aria-label", question);
    box.innerHTML = `
      <p class="end-form-what"><strong></strong></p>
      <p class="form-error" role="alert"></p>
      <div></div>`;
    box.querySelector("strong").textContent = question;
    const done = (saved) => {
      box.remove();
      resolve(saved);
    };
    const working = (on) => {
      form.inert = on; // what is typed meanwhile would be lost once this is saved
      for (const button of box.querySelectorAll("button")) button.disabled = on;
    };
    const answer = async (too, button) => {
      const said = box.querySelector(".form-error");
      said.textContent = "";
      working(true);
      try {
        const saved = await send(too);
        working(false);
        done(saved);
        form.querySelector(".links-submit").focus();
      } catch (error) {
        working(false);
        said.textContent = error.message;
        button.focus();
      }
    };
    const too = smallButton("This one too", () => answer(true, too));
    too.classList.remove("ghost");
    const future = smallButton("Only future ones", () => answer(false, future));
    const cancel = smallButton("Cancel", () => {
      done(null);
      form.querySelector(".links-submit").focus();
    });
    cancel.classList.add("end-form-cancel");
    box.querySelector("div").append(too, future, cancel);
    box.addEventListener("cancel", () => done(null));
    form.querySelector(":scope > .verb-slot").append(box);
    too.focus();
  });
}

async function saveScheduledLink(event) {
  event.preventDefault();
  const form = event.target;
  const once = form.repeat.value === "once";
  const editing = linksDialog.editing;
  const error = form.querySelector(".links-error");
  error.textContent = "";
  linksStatus("");
  dropRunningQuestion();
  const body = {
    name: form.name.value,
    node: form.node.value,
    target: linksTarget(form),
    start: form.start.value,
    end: form.end.value,
    days: once ? [] : [...form.querySelectorAll("input[name=day]:checked")].map((box) => Number(box.value)),
    date: once ? form.date.value : "",
    alerts: linkAlertsBody(form),
    ...(form.querySelector(".links-keep").hidden ? {} : { keep_in: form.keep.checked }),
  };
  // What to do with the one that is running: "ask" first, then its id to end it at the new time too, or nothing.
  const send = (running) => api(editing ? `/api/scheduled-links/${editing}` : "/api/scheduled-links",
    { method: editing ? "PUT" : "POST", body: running ? { ...body, running } : body });
  try {
    let saved = await send(editing ? "ask" : "");
    if (saved.confirm) {
      const { confirm: question, run } = saved;
      saved = await askAboutRunning(form, question, (too) => send(too ? run : ""));
      if (!saved) {
        linksRunsChanged(); // what waited for the question
        return;
      }
    }
    const { link, ends_label: ends } = saved;
    const running = ends ? ` The run in progress now ends ${ends}.` : editing ? stillRunning(link) : "";
    await loadScheduledLinks();
    editScheduledLink(null);
    linksStatus(`${editing ? "Saved" : "Added"} ${link.name}: ${linksPath(link)}, ${link.when}.${running}`);
  } catch (failure) {
    error.textContent = failure.message;
  }
}
