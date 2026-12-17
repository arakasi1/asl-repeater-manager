// Fork feature (Who can connect on several hubs, arakasi1/sm-elite#155): on a site with roles, the dialog of one hub
// adds, changes or removes an entry on any of the hubs the account may control, and shows which of them have it. With
// one such hub, on a repeater's lists, or with no roles, accessHubs() is empty and app.js's dialog is as it was.
//
// Loaded before app.js; uses app.js globals (state, $, api, admin, canCommand, smallButton, renderAccess, nodeName, ...)
// and advanced.js's mayRemoveAccess only when called. The server (smelite/access_hubs_api.py) decides what is allowed
// on each hub, and answers with an outcome per hub.

const access_hubs = {
  opened: 0, // counts openings, so an answer for an earlier one is dropped
  lists: null, // each hub's lists by number, from /api/access/hubs; null until they are read
  loading: null, // the read under way
  picks: null, // the add form's hubs
  ask: null, // the open question's hubs, which follow the lists when they arrive
  busy: false, // a change is under way, or the lists it needs are: the dialog's buttons wait
};

// The words of each change: "Adding 2000 to the allow list…", then "Add 2000 to the allow list:" over the outcomes.
const ACCESS_WORDS = {
  add: { doing: "Adding", done: "Add", where: "to" },
  change: { doing: "Changing the comment of", done: "Change the comment of", where: "on" },
  remove: { doing: "Removing", done: "Remove", where: "from" },
};

// A reset form has its first ticks back, which All hubs follows.
document.getElementById("access-form").addEventListener("reset", () => queueMicrotask(() => access_hubs.picks?.sync()));

// The hubs the open dialog offers, in the page's order; none when it is today's dialog.
function accessHubs() {
  if (!state.boot?.network || !state.access) return [];
  const hubs = (state.boot.nodes || []).filter((node) => node.role === "hub" && canCommand(node.id)).map((node) => node.id);
  return hubs.length > 1 && hubs.includes(state.access.node) ? hubs : [];
}

// What a hub has on ``which`` list ("allow" or "deny"), or null when that isn't known. The open hub's are in the dialog.
function accessRowsOn(hub, which) {
  return access_hubs.lists?.get(hub)?.[which] || (hub === state.access.node ? state.access[which] : null);
}

function accessHas(hub, which, entry) {
  const rows = accessRowsOn(hub, which);
  return rows ? rows.some((row) => row.node === entry) : null;
}

function accessNames(hubs) {
  const names = hubs.map(nodeName);
  return names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}` : names.join("");
}

// ---- Opening, and reading every hub ----

// app.js's openAccess, before it draws the lists. They show at once; the other hubs' are read after.
function openAccessHubs() {
  access_hubs.opened += 1;
  access_hubs.lists = access_hubs.loading = access_hubs.picks = null;
  setAccessBusy(false);
  closeAccessAsk();
  $("access-results").replaceChildren();
  const hubs = accessHubs();
  $("access-hubs").hidden = !hubs.length;
  if (!hubs.length) return;
  access_hubs.picks = hubPicks($("access-hubs"), hubs, () => ({}));
  loadAccessHubs().then((current) => {
    if (!current) return;
    fillAccessWhere();
    access_hubs.ask?.update();
  });
}

// While a change is under way, the buttons that would start another one, or ask about one, are grayed; the question that
// led to it has closed. The focus of a grayed button goes to the line that says what is going on.
function setAccessBusy(busy) {
  access_hubs.busy = busy;
  for (const button of document.querySelectorAll("#access-form button[type=submit], #access-dialog .access-line-buttons button")) {
    button.disabled = busy;
  }
  if (busy) $("access-results").focus();
}

// Whether the focus is where setAccessBusy left it, so it may be moved on: someone typing in a field keeps it.
function accessFocusWaits() {
  return [$("access-results"), $("access-dialog"), document.body].includes(document.activeElement);
}

// Reads the lists of every hub; false when the dialog was opened anew meanwhile. One that failed is unknown.
function loadAccessHubs() {
  const opened = access_hubs.opened;
  const read = api("/api/access/hubs").then((reply) => reply.hubs, () => []).then((hubs) => {
    if (opened !== access_hubs.opened) return false;
    access_hubs.lists = new Map(hubs.filter((hub) => !hub.error).map((hub) => [hub.node, hub]));
    return true;
  });
  access_hubs.loading = read;
  return read;
}

// ---- Picking hubs ----

// Fills a fieldset with All hubs and a checkbox per hub. The open one starts ticked, and a form's reset returns to that.
// ``about(hub)`` gives { off, note }: a hub it makes no sense on is grayed, and a note says what is known.
function hubPicks(host, hubs, about, changed = () => {}) {
  const check = (text) => {
    const label = document.createElement("label");
    label.className = "check";
    const box = Object.assign(document.createElement("input"), { type: "checkbox" });
    const note = Object.assign(document.createElement("span"), { className: "muted" });
    label.append(box, ` ${text}`, note);
    return { label, box, note };
  };
  const all = check("All hubs");
  const rows = hubs.map((hub) => {
    const row = { hub, ...check(nodeName(hub)) };
    row.box.value = hub;
    row.box.defaultChecked = hub === state.access.node;
    return row;
  });
  const sync = () => {
    const open = rows.filter((row) => !row.box.disabled);
    const ticked = open.filter((row) => row.box.checked).length;
    all.box.checked = ticked > 0 && ticked === open.length;
    all.box.indeterminate = ticked > 0 && ticked < open.length;
    changed();
  };
  const update = () => {
    for (const row of rows) {
      const { off = false, note = "" } = about(row.hub);
      row.box.disabled = off;
      if (off) row.box.checked = false;
      row.note.textContent = note && ` (${note})`;
    }
    sync();
  };
  all.box.addEventListener("change", () => {
    for (const row of rows) row.box.checked = all.box.checked && !row.box.disabled;
    sync();
  });
  for (const row of rows) row.box.addEventListener("change", sync);
  const list = document.createElement("div");
  list.className = "access-picks";
  list.append(all.label, ...rows.map((row) => row.label));
  host.replaceChildren(Object.assign(document.createElement("legend"), { textContent: "Hubs" }), list);
  const picks = { update, sync, picked: () => rows.filter((row) => row.box.checked).map((row) => row.hub) };
  update();
  return picks;
}

// ---- An entry's line ----

// Which other hubs have an entry. A hub is never on its own list, so it isn't counted as missing there; with no other
// hub left to compare there is nothing to say.
function accessWhere(which, entry) {
  const hubs = accessHubs();
  const others = hubs.filter((hub) => hub !== state.access.node && hub !== entry);
  if (!others.length) return "";
  if (!access_hubs.lists) return "Other hubs: checking…";
  const by = (value) => others.filter((hub) => accessHas(hub, which, entry) === value).map((hub) => nodeLabel(hub) || hub);
  const [has, unknown] = [by(true), by(null)];
  const also = has.length === hubs.length - 1 ? "On every hub" : has.length ? `Also on ${has.join(", ")}` : unknown.length ? "" : "Only on this hub";
  return [also, unknown.length && `Unknown: ${unknown.join(", ")}`].filter(Boolean).join(" · ");
}

// Filled in place when the hubs have answered, so the line someone is about to press stays where it is.
function fillAccessWhere() {
  for (const where of document.querySelectorAll("#access-dialog .access-where")) {
    where.textContent = accessWhere(where.dataset.list, where.dataset.entry);
  }
}

function accessHubsLine(line, which, row, entries) {
  const where = Object.assign(document.createElement("span"), { className: "muted small access-where", textContent: accessWhere(which, row.node) });
  Object.assign(where.dataset, { list: which, entry: row.node });
  const text = document.createElement("div");
  text.append(...line.childNodes, where);
  const buttons = document.createElement("span");
  buttons.className = "access-line-buttons";
  // One in lower case, put there by hand, can only be removed: a change saves it as AllStarLink has it, in capitals.
  if ((admin() || which === "allow") && row.node === row.node.toUpperCase()) {
    buttons.append(accessLineButton("Change", row, (button) => askAccessChange(which, row, button)));
  }
  if (mayRemoveAccess(which, row.node, entries)) {
    buttons.append(accessLineButton("Remove", row, (button) => askAccessRemove(which, row, button)));
  }
  line.append(text, buttons);
  return line;
}

function accessLineButton(label, row, press) {
  const button = smallButton(label, () => press(button), access_hubs.busy);
  button.setAttribute("aria-label", `${label} ${row.node}`);
  return button;
}

// ---- Questions, in the dialog in place of the add form ----

// ``parts`` go between the title and the buttons. ``act`` runs on the yes button, after the question has closed.
function openAccessAsk({ title, parts, yes, opener, act }) {
  const heading = Object.assign(document.createElement("h3"), { textContent: title });
  const actions = document.createElement("div");
  actions.className = "dialog-actions";
  const cancel = Object.assign(document.createElement("button"), { type: "button", className: "ghost", textContent: "Cancel" });
  cancel.addEventListener("click", () => {
    closeAccessAsk();
    renderAccess(); // the form again, for whoever may add
    if (opener.isConnected) opener.focus();
    else (accessButton(opener.getAttribute("aria-label")) || $("access-form").target).focus();
  });
  const go = Object.assign(document.createElement("button"), { type: "submit", textContent: yes });
  actions.append(cancel, go);
  const form = $("access-ask");
  form.replaceChildren(heading, ...parts, actions);
  form.onsubmit = (event) => {
    event.preventDefault();
    if (!go.disabled) act();
  };
  $("access-results").replaceChildren();
  $("access-form").hidden = true;
  form.hidden = false;
  form.scrollIntoView({ block: "nearest" });
  return go;
}

// An entry's button by what it is called ("Remove 2000"), for when its line was drawn again.
function accessButton(name) {
  return [...document.querySelectorAll("#access-dialog .access-line-buttons button")].find((button) => button.getAttribute("aria-label") === name);
}

function closeAccessAsk() {
  access_hubs.ask = null;
  $("access-ask").hidden = true;
  $("access-ask").replaceChildren();
}

// Where an entry can be changed or removed: not on a hub known to lack it.
function accessPresence(which, entry) {
  return (hub) => {
    const has = accessHas(hub, which, entry);
    if (has) return {};
    if (has === false) return { off: true, note: "not on its list" };
    return { note: access_hubs.lists ? "unknown: it didn't answer" : "checking…" };
  };
}

function paragraph(className) {
  return Object.assign(document.createElement("p"), { className });
}

function askAccessRemove(which, row, opener) {
  const field = Object.assign(document.createElement("fieldset"), { className: "scope" });
  const question = paragraph("");
  const warning = paragraph("access-warning");
  question.setAttribute("role", "status");
  let picks = null;
  const go = openAccessAsk({
    title: `Remove ${row.node} from the ${which} list`,
    parts: [field, question, warning],
    yes: "Remove",
    opener,
    act: () => runAccess({ list: which, action: "remove", target: row.node }, picks.picked(), accessReopened(which, picks.picked())),
  });
  const changed = () => {
    if (!picks) return;
    const hubs = picks.picked();
    const last = accessReopened(which, hubs);
    go.disabled = !hubs.length;
    question.textContent = hubs.length ? `Remove ${row.node} from the ${which} list of ${accessNames(hubs)}?` : "Pick at least one hub.";
    warning.hidden = !last.length;
    warning.textContent = `This is the last allow list entry on ${accessNames(last)}. Without it any node can connect there again, except the ones on the deny list.`;
  };
  picks = access_hubs.ask = hubPicks(field, accessHubs(), accessPresence(which, row.node), changed);
  changed();
  go.focus();
}

// The hubs whose allow list a removal would empty, which opens them to every node.
function accessReopened(which, hubs) {
  return which === "allow" ? hubs.filter((hub) => accessRowsOn(hub, "allow")?.length === 1) : [];
}

function askAccessChange(which, row, opener) {
  const field = Object.assign(document.createElement("fieldset"), { className: "scope" });
  const label = document.createElement("label");
  const comment = Object.assign(document.createElement("input"), { name: "comment", maxLength: 50, value: row.comment });
  label.append("Comment ", comment);
  let picks = null;
  const go = openAccessAsk({
    title: `Change the comment of ${row.node} on the ${which} list`,
    parts: [label, field],
    yes: "Save",
    opener,
    act: () => runAccess({ list: which, action: "change", target: row.node, comment: comment.value.trim() }, picks.picked()),
  });
  const changed = () => {
    if (picks) go.disabled = !picks.picked().length;
  };
  picks = access_hubs.ask = hubPicks(field, accessHubs(), accessPresence(which, row.node), changed);
  comment.focus();
}

// The add form on a site with several hubs. A first entry on an allow list shuts out everyone else on that hub, so the
// question names each hub it would do that on, and offers to allow what is linked to each one now.
async function submitAccessHubs(form) {
  if (access_hubs.busy) return;
  const hubs = access_hubs.picks.picked();
  if (!hubs.length) {
    sayAccess("", [{ text: "Pick at least one hub.", failed: true }]);
    return;
  }
  const target = form.target.value.trim().toUpperCase();
  const body = {
    list: admin() ? form.list.value : "allow", action: "add", target,
    comment: form.comment.value.trim(), disconnect: form.disconnect.checked,
  };
  if (!access_hubs.lists) {
    sayAccess("Checking the hubs' lists…", []);
    setAccessBusy(true);
    const current = await access_hubs.loading;
    if (!current) return; // opened anew, which cleared busy
    setAccessBusy(false);
  }
  const empty = body.list === "allow" && admin() ? hubs.filter((hub) => hub !== target && accessRowsOn(hub, "allow")?.length === 0) : [];
  if (!empty.length) {
    await runAccess(body, hubs);
    return;
  }
  const warning = paragraph("access-warning");
  warning.textContent = `The allow list is empty on ${accessNames(empty)}. This turns on allow-list mode there: every node and app user not on the allow list will be refused when they try to connect in.`;
  const offers = empty.map((hub) => ({ hub, links: accessLinks(hub, target) })).filter((offer) => offer.links.length).map((offer) => {
    const label = document.createElement("label");
    label.className = "check";
    const box = Object.assign(document.createElement("input"), { type: "checkbox", checked: true });
    label.append(box, ` Also allow the current links of ${nodeName(offer.hub)} (${offer.links.join(", ")}) so they can reconnect later`);
    return { ...offer, label, box };
  });
  const go = openAccessAsk({
    title: `Add ${target} to the allow list of ${accessNames(hubs)}`,
    parts: [warning, ...offers.map((offer) => offer.label)],
    yes: "Add",
    opener: form.querySelector("button[type=submit]"),
    act: () => runAccess(body, hubs, empty, offers.filter((offer) => offer.box.checked)),
  });
  go.focus();
}

// The nodes linked to a hub now, as app.js's offer has them: no app users, and no EchoLink (3 and six digits).
function accessLinks(hub, target) {
  const live = state.nodes.get(hub)?.conns?.map((conn) => String(conn.node));
  const links = live || access_hubs.lists?.get(hub)?.links || [];
  return links.filter((id) => id !== target && /^[0-9]+$/.test(id) && !/^3[0-9]{6}$/.test(id));
}

// ---- Doing it, and saying how it went ----

const ACCESS_FAILED = { skipped: "skipped", refused: "refused", failed: "failed", unanswered: "didn't answer" };

async function runAccess(body, hubs, agreed = [], offers = []) {
  if (access_hubs.busy) return;
  const opened = access_hubs.opened;
  const words = ACCESS_WORDS[body.action];
  const onList = `${body.target} ${words.where} the ${body.list} list`;
  const send = (more) => api("/api/access/hubs", { method: "POST", body: { node: state.access.node, agreed, ...body, ...more } });
  closeAccessAsk();
  fitAccessForm();
  sayAccess(`${words.doing} ${onList}…`, []);
  setAccessBusy(true);
  const lines = [];
  let clean = false;
  try {
    const { results } = await send({ nodes: hubs });
    lines.push(...results.map((result) => accessOutcome(body, result)));
    clean = results.every((result) => ["done", "already", "skipped"].includes(result.state));
    const added = new Set(results.filter((result) => result.state === "done").map((result) => result.node));
    // Each current link on the hubs it is linked to, once those have their list on.
    const links = offers.filter((offer) => added.has(offer.hub));
    const allowed = new Map(links.map((offer) => [offer.hub, 0]));
    for (const id of new Set(links.flatMap((offer) => offer.links))) {
      const on = links.filter((offer) => offer.links.includes(id)).map((offer) => offer.hub);
      const extra = { ...body, target: id, comment: "current link" };
      const reply = await send({ ...extra, nodes: on, disconnect: false });
      for (const result of reply.results) {
        if (["done", "already"].includes(result.state)) allowed.set(result.node, allowed.get(result.node) + 1);
        else {
          lines.push(accessOutcome(extra, result, `current link ${id} on `));
          clean = false;
        }
      }
    }
    for (const { hub, links: ids } of links) lines.push({ text: `${nodeName(hub)}: ${allowed.get(hub)} of ${ids.length} current links allowed too` });
  } catch (error) {
    lines.push({ text: error.message, failed: true });
    clean = false;
  }
  if (opened !== access_hubs.opened) return;
  const title = `${words.done} ${onList}:`;
  sayAccess(title, lines);
  if (clean && body.action === "add") $("access-form").reset();
  const current = await loadAccessHubs();
  if (!current) return;
  const waits = accessFocusWaits();
  setAccessBusy(false);
  const lists = access_hubs.lists.get(state.access.node);
  if (lists) state.access = { node: state.access.node, allow: lists.allow, deny: lists.deny };
  else sayAccess(title, [...lines, { text: `${nodeName(state.access.node)}'s lists could not be read again, so the ones shown may be old.`, failed: true }]);
  if (access_hubs.ask) { // should a question be open: its hubs follow the new lists, and keep their ticks where those still apply
    fillAccessWhere();
    access_hubs.ask.update();
    return;
  }
  renderAccess();
  // On to the next entry, or back to the line. A removed one's is gone, so the focus stays on the outcome.
  if (waits) (body.action === "add" ? $("access-form").target : accessButton(`${body.action === "change" ? "Change" : "Remove"} ${body.target}`))?.focus();
}

// What became of it on one hub, in words.
function accessOutcome(body, { node, state: outcome, why, disconnect, disconnect_why: reason }, about = "") {
  const failed = ["refused", "failed", "unanswered"].includes(outcome) || disconnect === "failed";
  const said = {
    done: "done",
    already: why || (body.action === "change" ? "it already has this comment" : "already there"),
  }[outcome] || [ACCESS_FAILED[outcome], why].filter(Boolean).join(": ");
  const dropped = disconnect && (disconnect === "done" ? "disconnected it" : `could not disconnect it: ${reason}`);
  return { text: `${about}${nodeName(node)}: ${[said, dropped].filter(Boolean).join("; ")}`, failed };
}

function sayAccess(title, lines) {
  const list = document.createElement("ul");
  list.append(...lines.map(({ text, failed }) => Object.assign(document.createElement("li"), { textContent: text, className: failed ? "form-error" : "" })));
  $("access-results").replaceChildren(...[title && Object.assign(document.createElement("p"), { textContent: title }), lines.length && list].filter(Boolean));
  $("access-results").scrollIntoView({ block: "nearest" });
}

// Shows the add form again as fitAccess (advanced.js) would, without drawing the lists.
function fitAccessForm() {
  fitAccess(state.access.node, state.access.allow);
}

// ---- One node, on every site ----

// Fork fix (a deny's disconnect, arakasi1/sm-elite#179): what is left to say after a change on one node, whose lists
// show the rest: how the disconnect went, and that the lists could not be read again when the reply has none.
function tellAccess({ action, list, target }, node, { allow, detail, lists_why: unread, disconnect, disconnect_why: why }) {
  const failed = disconnect === "failed" && `${why}\n\n${target} is on the deny list, but may still be linked to ${node}.`;
  if (allow) {
    if (failed) showResult(`Could not disconnect ${target}`, failed);
    else if (detail) showResult("Disconnected", detail);
    return;
  }
  const saved = `${target} was ${action === "remove" ? "removed from" : "added to"} the ${list} list, but the lists could not be read again, so the ones shown are from before that: ${unread}`;
  const dropped = failed ? `Could not disconnect it: ${failed}` : detail && `Disconnected: ${detail}`;
  showResult("The change was saved", [saved, dropped].filter(Boolean).join("\n\n"));
}
