// Fork feature (Last heard filter, arakasi1/sm-elite#267): on a site with node roles, a dropdown and a button in Last
// heard's heading narrow it alone, to one of our hubs or to some repeaters and bridges; the map, the stats and Settings →
// Nodes are unchanged. Its choices are nodes on the page (state.selected), so it never widens what the page follows.
// Partner hubs aren't offered, nor outside nodes; a partner's repeaters are.
//
// A hub lists everything heard through it: history asks /api/heard for it, which lists every transmission it heard, its
// repeaters' RF included (ADR 0001), and socket rows are kept when it is in their heard_on. Repeaters list what started
// on them, their own RF and talkers on their own links from outside: history asks with origin=yes, and socket rows are
// kept when their origin is a chosen repeater and they aren't an echo from another of our nodes. state.heardLive itself
// stays whole, since the map's timers and the alerts read it.
//
// The browser keeps the choice as node numbers. One that isn't offered now (a node gone, or left out in Settings →
// Nodes) reads as All until it is offered again. Not on the map-only page, whose Last heard doesn't show.
//
// Loaded after heard-panel.js and before app.js; uses app.js's state, networkNode, nodeLabel, loadHeard and renderHeard,
// heard-panel.js's heardRestart, network.js's networkRole, verbs.js's isPartnerHub and popups.js's popup only when called.

const HEARD_FILTER_KEY = "smelite-heard-filter"; // the chosen node numbers, comma-separated; none for All
const HEARD_FILTER_WAIT = 300; // ms a choice in the dropdown waits, so arrowing through it asks once, for the last
let heardFilterSaved = (localStorage.getItem(HEARD_FILTER_KEY) || "").split(",").filter(Boolean);
// offered and value: the options the dropdown was last built with and the value last given it ("-" for none shown), so
// a redraw for a new row leaves an open or just-moved dropdown alone. asks: filter changes so far; pending: the last
// one's rows haven't come yet. timer: a dropdown choice waiting.
const heardFilterParts = { select: null, button: null, box: null, dialog: null, offered: "", value: null, asks: 0, pending: false, timer: 0 };

function heardFilterLabel(id) {
  return nodeLabel(id) || id;
}

// What can be chosen: our hubs on the page, and the repeaters and bridges on it, in the page's order.
function heardFilterChoices() {
  if (!state.boot?.network || netmapOnly) return { hubs: [], repeaters: [] };
  return {
    hubs: state.selected.filter((id) => networkRole(id) === "hub" && !isPartnerHub(id)),
    repeaters: state.selected.filter((id) => ["repeater", "bridge"].includes(networkRole(id))),
  };
}

// The chosen nodes and whether they are a hub, or null for All: one hub, or repeaters and bridges, all offered now.
function heardFilterChosen() {
  const saved = heardFilterSaved;
  if (!saved.length) return null;
  const { hubs, repeaters } = heardFilterChoices();
  if (saved.length === 1 && hubs.includes(saved[0])) return { nodes: saved, hub: true };
  return saved.every((id) => repeaters.includes(id)) ? { nodes: saved, hub: false } : null;
}

// The nodes loadHeard asks for.
function heardNodes() {
  return heardFilterChosen()?.nodes || state.selected;
}

// What loadHeard adds to its request: repeaters are asked for by origin.
function heardFilterQuery() {
  const chosen = heardFilterChosen();
  return chosen && !chosen.hub ? "&origin=yes" : "";
}

// Whether a row is one Last heard shows under the filter.
function heardFilterMatch() {
  const chosen = heardFilterChosen();
  if (!chosen) return () => true;
  const { nodes, hub } = chosen;
  if (hub) return (entry) => (entry.heard_on || [entry.node]).some((id) => nodes.includes(String(id)));
  // Started there: its own receiver, or a link from a node that isn't one of ours (an echo is heard, not started).
  return (entry) => nodes.includes(String(entry.node)) && (entry.kind === "local" || !networkNode(entry.source));
}

// The live rows loadHeard keeps from its answer. A filtered answer has only the filter's, so the others stay as the
// socket last gave them: the map's timers and the alerts read them all.
function heardLiveKept(fresh) {
  if (!heardFilterChosen()) return fresh;
  const match = heardFilterMatch();
  return [...state.heardLive.filter((entry) => !match(entry)), ...fresh];
}

// What the filter is set to, in words: a hub's name, or the repeaters' ("Ridge Hill and 2 more").
function heardFilterName(chosen = heardFilterChosen()) {
  if (!chosen) return "";
  const names = chosen.nodes.map(heardFilterLabel);
  if (names.length <= 2) return names.join(" and ");
  return `${names[0]} and ${names.length - 1} more`;
}

// renderHeard's words for a filter that matches nothing, or null without one. Until a new choice's rows come, the old
// rows it leaves out say nothing about it.
function heardFilterEmpty() {
  if (heardFilterParts.pending) return "Loading…";
  const chosen = heardFilterChosen();
  if (!chosen) return null;
  return `${chosen.hub ? "Nothing heard on" : "Nothing from"} ${heardFilterName(chosen)} since the log started.`;
}

// The dropdown (All and the hubs) and Choose repeaters…, for heard-panel.js's heading: built once, filled by
// heardFilterPaint.
function heardFilterControl() {
  const select = document.createElement("select");
  select.className = "heard-filter";
  select.setAttribute("aria-label", "Show in Last heard");
  select.addEventListener("change", () => {
    clearTimeout(heardFilterParts.timer);
    const id = select.value;
    heardFilterParts.timer = setTimeout(() => heardFilterSet(id ? [id] : []), HEARD_FILTER_WAIT);
  });
  const button = document.createElement("button");
  button.type = "button";
  button.className = "ghost heard-repeaters";
  button.setAttribute("aria-haspopup", "dialog");
  button.addEventListener("click", heardFilterAsk);
  const box = document.createElement("div");
  box.className = "heard-filters";
  box.hidden = true;
  box.append(select, button);
  Object.assign(heardFilterParts, { select, button, box });
  return box;
}

// The heading and the controls as the filter now stands. Called by heard-panel.js's heardShow on each draw.
function heardFilterPaint(title) {
  const { select, button, box } = heardFilterParts;
  if (!select) return;
  const { hubs, repeaters } = heardFilterChoices();
  const chosen = heardFilterChosen();
  const name = heardFilterName(chosen);
  const words = name ? `Last heard · ${name}` : "Last heard";
  if (title.textContent !== words) title.textContent = words;
  box.hidden = !hubs.length && !repeaters.length;
  const options = [["", "All"], ...hubs.map((id) => [id, heardFilterLabel(id)])];
  const offered = JSON.stringify(options);
  if (offered !== heardFilterParts.offered) {
    heardFilterParts.offered = offered;
    heardFilterParts.value = null;
    select.replaceChildren(...options.map(([value, text]) => new Option(text, value)));
  }
  // With repeaters chosen the dropdown shows none of its choices, so All is a change there.
  const wanted = !chosen ? "" : chosen.hub ? chosen.nodes[0] : "-";
  if (wanted !== heardFilterParts.value) {
    heardFilterParts.value = wanted;
    if (wanted === "-") select.selectedIndex = -1;
    else select.value = wanted;
  }
  button.hidden = !repeaters.length;
  const picked = chosen && !chosen.hub;
  const text = picked ? `${name}…` : "Choose repeaters…";
  if (button.textContent !== text) button.textContent = text;
  button.classList.toggle("on", Boolean(picked));
  if (picked) button.setAttribute("aria-label", `Choose repeaters, showing ${name}`);
  else button.removeAttribute("aria-label");
}

// Keep a new choice, and start Last heard again from its first rows at the top.
function heardFilterSet(ids) {
  clearTimeout(heardFilterParts.timer);
  heardFilterSaved = ids;
  if (ids.length) localStorage.setItem(HEARD_FILTER_KEY, ids.join(","));
  else localStorage.removeItem(HEARD_FILTER_KEY);
  heardRestart(); // js/heard-panel.js
  state.heard = state.heard.filter(heardFilterMatch()); // until the new rows come
  const ask = ++heardFilterParts.asks;
  heardFilterParts.pending = true;
  renderHeard();
  loadHeard().finally(() => {
    if (ask !== heardFilterParts.asks) return;
    heardFilterParts.pending = false;
    renderHeard();
  });
}

// Choose repeaters…: a checklist of the repeaters and bridges on the page. Closing it ✕, Escape or a click outside
// (js/popups.js) keeps what is checked; with nothing checked the filter stays as it was.
function heardFilterAsk() {
  const { repeaters } = heardFilterChoices();
  const chosen = heardFilterChosen();
  const now = chosen && !chosen.hub ? chosen.nodes : [];
  const dialog = heardFilterParts.dialog || heardFilterDialog();
  const field = dialog.querySelector("fieldset");
  const bridges = repeaters.some((id) => networkRole(id) === "bridge");
  const legend = document.createElement("legend");
  legend.textContent = bridges ? "Repeaters and bridges" : "Repeaters";
  const boxes = repeaters.map((id) => {
    const label = document.createElement("label");
    label.className = "check";
    const box = Object.assign(document.createElement("input"), { type: "checkbox", value: id, checked: now.includes(id) });
    label.append(box, ` ${heardFilterLabel(id)}`);
    return label;
  });
  field.replaceChildren(legend, ...boxes);
  dialog.showModal();
  (field.querySelector("input:checked") || field.querySelector("input"))?.focus();
}

function heardFilterDialog() {
  const dialog = document.createElement("dialog");
  dialog.className = "heard-filter-dialog";
  dialog.setAttribute("aria-labelledby", "heard-filter-title");
  const title = Object.assign(document.createElement("h2"), { id: "heard-filter-title", textContent: "Choose repeaters" });
  const hint = Object.assign(document.createElement("p"), {
    className: "hint",
    textContent: "Once you close this, Last heard lists what started on the ones you check: their own RF, and talkers on their own links. The map and the rest of the page are unchanged.",
  });
  const field = Object.assign(document.createElement("fieldset"), { className: "scope" });
  dialog.append(title, hint, field);
  document.body.append(dialog);
  popup(dialog); // js/popups.js: ✕, Escape and a click outside close it, and focus goes back to the button
  dialog.addEventListener("close", () => {
    const checked = [...field.querySelectorAll("input:checked")].map((box) => box.value);
    const chosen = heardFilterChosen();
    const now = chosen && !chosen.hub ? chosen.nodes : [];
    const same = checked.length === now.length && checked.every((id) => now.includes(id));
    if (checked.length && !same) heardFilterSet(checked);
  });
  heardFilterParts.dialog = dialog;
  return dialog;
}
