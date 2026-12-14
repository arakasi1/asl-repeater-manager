// Fork feature (favorites Edit list, arakasi1/sm-elite#131). Operators and
// admins turn on Edit list in the Favorites header to arrange the list itself:
// the table shows it in file order without the activity columns, and each entry
// (favorite or Heading) gets ▲ / ▼, Rename and Remove, plus an Add heading
// button. Every change saves straight away through changeFavorites, so it
// carries the version check. An entry is named by its section and its place in
// it; ▲ / ▼ stay inside the section, and on a site with node roles a Show on
// menu (js/drawer.js) moves an entry to another. Commands are never changed or
// run here.
//
// Loaded before app.js; uses its globals (state, $, operator, changeFavorites,
// renderFavorites, showResult) only when called.

let favoritesEditing = false;
// The control to focus once the list reloads after a change, so the keyboard keeps its place.
let favoritesEditFocus = null;

function favoritesEditOn() {
  return favoritesEditing && operator();
}

// The header's Edit list toggle and, while it's on, Add heading. Operators and admins only.
function favoritesEditTools() {
  if (!operator()) return [];
  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = favoritesEditOn() ? "ghost on" : "ghost";
  toggle.dataset.edit = "toggle";
  toggle.textContent = "Edit list";
  toggle.setAttribute("aria-pressed", String(favoritesEditOn()));
  toggle.addEventListener("click", () => {
    favoritesEditing = !favoritesEditing;
    renderFavorites();
    $("favorites").querySelector('button[data-edit="toggle"]')?.focus(); // rebuilt either way
  });
  if (!favoritesEditOn()) return [toggle];
  const heading = document.createElement("button");
  heading.type = "button";
  heading.className = "ghost";
  heading.dataset.edit = "heading";
  heading.textContent = "Add heading";
  heading.addEventListener("click", () => {
    const label = prompt("Heading (a group title, such as Nets):", "");
    if (label === null || !label.trim()) return;
    // js/drawer.js: on a site with roles, "Show on" may put the Heading in one node's section.
    favoritesEditChange("POST", { heading: label.trim(), ...favoritesShowOnBody() }, { control: "heading" })
      .then((done) => done && favoritesShowOnDone());
  });
  return [toggle, heading];
}

// Section and place of each entry, as the server names them: [general] is "general", a node section its number.
function favoritesPlaces(items) {
  const sizes = new Map();
  const places = items.map((item) => {
    const section = item.only || "general";
    const at = sizes.get(section) || 0;
    sizes.set(section, at + 1);
    return { section, at };
  });
  return places.map((place) => ({ ...place, last: place.at === sizes.get(place.section) - 1 }));
}

function renderFavoritesEdit(host) {
  const table = document.createElement("table");
  table.className = "fav-edit";
  const head = document.createElement("tr");
  // js/drawer.js: on a site with roles, a Show on column says where each entry belongs and changes it.
  const showOn = favoritesShowOnColumn();
  for (const title of showOn ? ["Node", "Name", "Show on", ""] : ["Node", "Name", ""]) {
    const cell = document.createElement("th");
    cell.textContent = title;
    head.append(cell);
  }
  const thead = document.createElement("thead");
  thead.append(head);
  const body = document.createElement("tbody");
  const places = favoritesPlaces(state.favorites);
  state.favorites.forEach((item, index) => {
    const place = places[index];
    const entry = { section: place.section, at: place.at };
    // No data-node and no td.node: the live table's activity and linked painters must not find these rows.
    const row = document.createElement("tr");
    row.dataset.section = place.section;
    row.dataset.at = String(place.at);
    const node = document.createElement("td");
    node.textContent = item.node || "";
    const name = document.createElement("td");
    if (item.header) {
      const strong = document.createElement("strong");
      strong.textContent = item.label;
      name.append(strong);
    } else {
      name.textContent = item.label || item.detail || "";
    }
    if (item.only && !showOn) {
      const only = document.createElement("span");
      only.className = "muted small";
      only.textContent = ` · ${item.only} only`;
      only.title = `Listed for local node ${item.only} only`;
      name.append(only);
    }
    const what = item.node || `the heading ${item.label}`;
    // js/drawer.js: on a site with roles, another node's own entries are greyed out, with the reason on hover.
    const locked = favoritesEntryLocked(item);
    const cell = document.createElement("td");
    const actions = document.createElement("div");
    actions.className = "fav-edit-actions";
    if (locked) actions.title = locked; // some browsers show no hover on a disabled button
    cell.append(actions);
    actions.append(
      favoritesEditButton("▲", "up", `Move ${what} up`, place.at === 0, () =>
        favoritesEditChange("PATCH", { ...entry, move: "up" }, { section: place.section, at: place.at - 1, control: "up" }), locked),
      favoritesEditButton("▼", "down", `Move ${what} down`, place.last, () =>
        favoritesEditChange("PATCH", { ...entry, move: "down" }, { section: place.section, at: place.at + 1, control: "down" }), locked),
      favoritesEditButton("Rename", "rename", `Rename ${what}`, false, () => {
        const label = prompt(`New name for ${item.label || item.node}:`, item.label);
        if (label === null || !label.trim() || label.trim() === item.label) return;
        favoritesEditChange("PATCH", { ...entry, label: label.trim() }, { ...entry, control: "rename" });
      }, locked),
      favoritesEditButton("Remove", "remove", `Remove ${what}`, false, () => {
        const question = item.node ? `Remove ${item.node} from favorites?` : `Remove the heading "${item.label}"?`;
        if (!confirm(question)) return;
        favoritesEditChange("DELETE", entry, { ...entry, control: "remove" });
      }, locked),
    );
    row.append(node, name);
    if (showOn) {
      const where = document.createElement("td");
      const to = (section) => favoritesEditChange("PATCH", { ...entry, to: section },
        { section, at: places.filter((other) => other.section === section).length, control: "show-on" });
      where.append(favoritesShowOnMenu(item, place.section, locked, to));
      row.append(where);
    }
    row.append(cell);
    body.append(row);
  });
  table.append(thead, body);
  host.append(table);
  favoritesEditRefocus();
}

// `locked`, when set, is why the entry can't be changed here (js/drawer.js): the button is greyed out and says so.
function favoritesEditButton(text, control, label, disabled, onClick, locked = "") {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "ghost";
  button.dataset.edit = control;
  button.textContent = text;
  button.disabled = disabled || Boolean(locked);
  if (text !== label) button.setAttribute("aria-label", label);
  button.title = locked || label;
  button.addEventListener("click", onClick);
  return button;
}

// True when the change was saved.
async function favoritesEditChange(method, body, focus) {
  favoritesEditFocus = focus;
  try {
    // False when someone else changed the file first: the list has reloaded with a message.
    if (await changeFavorites(method, body)) return true;
    favoritesEditFocus = null;
  } catch (error) {
    favoritesEditFocus = null;
    showResult("Favorites", error.message);
  }
  return false;
}

// Puts focus back on the control just used, now on the entry's new place. At a section's end (▲ at the top) or after
// Remove, the nearest control on that entry, the entry now in its place, or the one before it, takes it.
function favoritesEditRefocus() {
  const focus = favoritesEditFocus;
  favoritesEditFocus = null;
  if (!focus) return;
  const host = $("favorites");
  if (!focus.section) {
    host.querySelector(`button[data-edit="${focus.control}"]`)?.focus();
    return;
  }
  const row = (at) => host.querySelector(`tr[data-section="${CSS.escape(focus.section)}"][data-at="${at}"]`);
  const target = row(focus.at) || row(focus.at - 1);
  if (!target) {
    host.querySelector('button[data-edit="toggle"]')?.focus();
    return;
  }
  const button = target.querySelector(`[data-edit="${focus.control}"]:not(:disabled)`)
    || target.querySelector("button:not(:disabled)");
  button?.focus();
}
