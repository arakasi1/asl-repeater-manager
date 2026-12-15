// Fork feature (scheduled links, arakasi1/sm-elite#148). On a site with node
// roles, each hub card and repeater tile a person may control has Scheduled
// links… in its menu: a named window during which the node is linked somewhere
// and then put back. The dialog lists them and adds, edits, pauses and removes
// them. The server checks every one, works out the next run and carries it out.
//
// While one is linked, people who are logged in see its name in place of
// Linked on the hub's row, and on the tile of a repeater that is out on it.
//
// Loaded before app.js; uses app.js globals (state, api, canCommand, nodeLabel,
// nodeName, networkNode, smallButton, whenLabel, ...), verbs.js's actionsMenu,
// menuItem and askInline, and schedule-flags.js's scheduleSeen only when called.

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
    <ul class="links-list"></ul>
    <form>
      <h3 class="links-form-title"></h3>
      <label>Name <input name="name" maxlength="40" required autocomplete="off" placeholder="for example Sunday Evening Net"></label>
      <div class="links-fields">
        <label>Node <select name="node"></select></label>
        <label>Link it to <select name="hub"></select></label>
        <label class="links-number">Node number <input name="number" inputmode="numeric" pattern="[0-9]{1,8}" maxlength="8" autocomplete="off"></label>
      </div>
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
      <div class="dialog-actions">
        <button type="button" class="links-cancel ghost" hidden>Cancel edit</button>
        <button type="submit" class="links-submit">Add</button>
      </div>
      <p class="links-status hint" role="status"></p>
    </form>
    <p class="hint">At the start the node moves to its target, and every link it dialed is dropped. At the end it goes back to those links.
      If it is already on the target at the start, nothing is sent. If someone has moved it by hand before the end, it stays where they put it.</p>
    <p class="hint">It runs with the permissions of the person who added or last edited it.</p>`;
  dialog.querySelector(".links-days").replaceChildren(...DAY_LABELS.map((label, index) => {
    const wrap = document.createElement("label");
    wrap.className = "check";
    wrap.append(Object.assign(document.createElement("input"), { type: "checkbox", name: "day", value: String(index) }), label);
    return wrap;
  }));
  const form = dialog.querySelector("form");
  form.addEventListener("change", updateLinksForm);
  form.addEventListener("submit", saveScheduledLink);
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
  if (!(await loadScheduledLinks())) return;
  editScheduledLink(null);
  linksStatus("");
  if (!dialog.open) dialog.showModal();
}

async function loadScheduledLinks() {
  const dialog = scheduledLinksDialog();
  try {
    linksDialog.info = await api("/api/scheduled-links");
  } catch (error) {
    if (dialog.open) linksStatus(error.message, true);
    else showResult("Scheduled links", error.message);
    return false;
  }
  const info = linksDialog.info;
  const zone = info.timezone ? ` (${info.timezone})` : "";
  dialog.querySelector(".links-clock").textContent =
    `Times are on the dashboard's clock${zone}. It is ${DAY_LABELS[info.weekday]} ${info.now} there now.`;
  dialog.querySelector(".links-running").replaceChildren(...info.running.map(runningItem));
  const list = dialog.querySelector(".links-list");
  // The node the dialog was opened for first, then the rest in the server's order.
  const about = (link) => (link.node === linksDialog.node || link.target === linksDialog.node ? 0 : 1);
  list.replaceChildren(...[...info.links].sort((a, b) => about(a) - about(b)).map(scheduledLinkItem));
  if (!info.links.length) list.append(linksText("li", "muted small", "Nothing is scheduled yet."));
  scheduleSeen(info); // js/schedule-flags.js: the ⚠ of what is listed here goes
  return true;
}

function linksText(element, className, text) {
  return Object.assign(document.createElement(element), { className, textContent: text });
}

function linksPath(item) {
  return `${nodeLabel(item.node) || item.node} → ${nodeLabel(item.target) || item.target}`;
}

function runningItem(run) {
  const item = document.createElement("li");
  item.append(linksText("strong", "", run.name), ` is running: ${linksPath(run)}, until ${run.ends_label}`);
  return item;
}

function scheduledLinkItem(link) {
  const item = document.createElement("li");
  item.className = "links-item";
  item.classList.toggle("paused", !link.enabled);
  const what = document.createElement("div");
  what.className = "links-what";
  const ran = link.last_run ? `Last: ${whenLabel(link.last_run)} · ${link.last_result}` : "Not run yet";
  what.append(
    linksText("strong", "", link.name),
    linksText("div", "", linksPath(link)),
    linksText("div", "", `${link.when}${link.enabled ? "" : link.date && link.last_run ? " (done)" : " (paused)"}`),
    ...(link.next_run_label ? [linksText("div", "muted small", `Next: ${link.next_run_label}`)] : []),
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
  return run ? ` The run in progress still ends ${run.ends_label}.` : "";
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
  if (!await askInline(ask, `Remove ${link.name}?${stillRunning(link)}`)) return;
  await changeScheduledLink(link, { method: "DELETE" }, "Removed");
}

// ---- The form ----

const OTHER_NODE = "other";

function updateLinksForm() {
  const form = scheduledLinksDialog().querySelector("form");
  const node = form.node.value;
  const before = form.hub.value;
  const hubs = (state.network?.hubs || []).filter((hub) => hub !== node);
  // With control = hub a repeater's links are made from the hubs, so it can only go into one.
  const hubsOnly = networkNode(node)?.role === "repeater" && networkNode(node)?.control === "hub";
  form.hub.replaceChildren(...hubs.map((hub) => new Option(nodeName(hub), hub)),
    ...(hubsOnly ? [] : [new Option("Another node…", OTHER_NODE)]));
  if ([...form.hub.options].some((option) => option.value === before)) form.hub.value = before;
  const other = form.hub.value === OTHER_NODE;
  form.querySelector(".links-number").hidden = !other;
  form.number.disabled = !other;
  form.number.required = other;
  const once = form.repeat.value === "once";
  for (const box of form.querySelectorAll("input[name=day]")) box.disabled = once;
  form.date.disabled = !once;
  form.querySelector(".links-overnight").hidden = !(form.start.value && form.end.value && form.end.value < form.start.value);
}

function editScheduledLink(link) {
  const dialog = scheduledLinksDialog();
  const form = dialog.querySelector("form");
  const info = linksDialog.info;
  linksDialog.editing = link ? link.id : null;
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
  if (link) form.scrollIntoView({ block: "nearest" });
}

async function saveScheduledLink(event) {
  event.preventDefault();
  const form = event.target;
  const once = form.repeat.value === "once";
  const editing = linksDialog.editing;
  const error = form.querySelector(".links-error");
  error.textContent = "";
  linksStatus("");
  try {
    const { link } = await api(editing ? `/api/scheduled-links/${editing}` : "/api/scheduled-links", {
      method: editing ? "PUT" : "POST",
      body: {
        name: form.name.value,
        node: form.node.value,
        target: form.hub.value === OTHER_NODE ? form.number.value.trim() : form.hub.value,
        start: form.start.value,
        end: form.end.value,
        days: once ? [] : [...form.querySelectorAll("input[name=day]:checked")].map((box) => Number(box.value)),
        date: once ? form.date.value : "",
      },
    });
    const running = editing ? stillRunning(link) : "";
    await loadScheduledLinks();
    editScheduledLink(null);
    linksStatus(`${editing ? "Saved" : "Added"} ${link.name}: ${linksPath(link)}, ${link.when}.${running}`);
  } catch (failure) {
    error.textContent = failure.message;
  }
}
