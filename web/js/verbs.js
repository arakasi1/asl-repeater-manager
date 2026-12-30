// The manager verbs. With node roles configured, people who may
// control a node get Link to…, Disconnect and Announce in a menu on each repeater tile (Scheduled links… joins them),
// Add (our repeaters and other hubs) and Link to… (an outside node or another hub)
// on each hub card (with the map on, in the hub's box, Link to… in its ⋯, which also
// brings in our nodes there in place of Add: js/hub-link-ours.js), Unlink from …
// in its ⋯ or More for each link the hub can end (#359), and a ✕ on each hub connection.
// The server plans every verb, asks a question back for Link to, Add, Remove and
// Disconnect, and for an Undo that would leave a repeater in no hub (answered
// inline, here), and keeps the Undo. A Link to's question has a box when that link
// would take a bridge out of its hub: ticked, the bridge is kept in (#317). Where Remove or Disconnect would drop the link
// of a running scheduled link, it can be answered by ending that one instead (#362).
// A repeater's Link to is the server's ``move``, a hub's its ``link``. A bridge's card has Link to… and Disconnect
// too (js/bridge-card.js): its Link to is ``add`` on the hub picked.
//
// Loaded after network.js and before app.js; uses their globals (state, $,
// api, canCommand, networkNode, nodeLabel, labeled, nodeName, ...) only when
// called. network.js calls fillTileVerbs, fillHubVerbs and fillRowVerbs once,
// as it builds a tile, a hub card or a row.

const VERB_UNDO_MS = 10000;
const NODE_NUMBER = /^\d+$/;

function verbButton(label, title, onClick) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "ghost tiny verb";
  button.textContent = label;
  button.title = title;
  button.addEventListener("click", (event) => {
    event.stopPropagation();
    onClick(button);
  });
  return button;
}

// A tile's verbs sit in a small menu in its header (#68); their questions still show
// on the tile, in .tile-actions, since the menu closes as a verb starts.
function fillTileVerbs(tile, id) {
  if (!canCommand(id)) return;
  const name = nodeLabel(id) || id;
  const slot = tile.querySelector(".tile-actions");
  const menu = document.createElement("details");
  menu.className = "menu tile-menu";
  const summary = document.createElement("summary");
  summary.textContent = "⋯";
  summary.title = `Link, disconnect, announce on or schedule ${name}`;
  summary.setAttribute("aria-label", `Actions for ${name}`);
  const panel = document.createElement("div");
  panel.className = "menu-panel";
  panel.setAttribute("role", "menu");
  panel.append(
    menuItem("Link to…", `Link ${name} to a hub${networkNode(id)?.control === "hub" ? "" : " or an outside node"}, replacing every link it dialed`, menu,
      () => openPicker({ kind: "move", node: id, title: `Link ${nodeName(id)} to…`, host: slot })),
    menuItem("Disconnect", `Take ${name} off every link`, menu,
      (item) => runVerb("disconnect", { node: id }, slot, item)),
    menuItem("Announce", `Say something on ${name}'s own radio only`, menu, () => announceOn(id)), // js/advanced.js
  );
  menu.append(summary, panel);
  // Like every menu, a click outside closes it (wireMenus), and so does Escape, back to its button (popups.js).
  menu.addEventListener("toggle", () => {
    if (!menu.open) return;
    // The panel hangs left from the button; near the left edge (a phone's first column) slide it back on screen.
    panel.style.right = "";
    const left = panel.getBoundingClientRect().left;
    if (left < 8) panel.style.right = `${left - 8}px`;
  });
  tile.querySelector("header").append(menu);
}

// An item in a menu built here or in advanced.js (the hub card's More): it closes its menu, then acts.
function menuItem(label, title, menu, onClick) {
  const item = document.createElement("button");
  item.type = "button";
  item.className = "menu-item";
  item.setAttribute("role", "menuitem");
  item.textContent = label;
  if (title) item.title = title;
  item.addEventListener("click", () => {
    menu.open = false;
    onClick(item);
  });
  return item;
}

// Fork feature (network map, ISP in parentheses: #117, #113): a tile's ⋯ or a hub card's More for
// items everyone gets (js/netmap.js's Network map, js/network.js's AllStarLink pages): the menu the verbs built, or a new one,
// titled ``title``, when they built none.
function actionsMenu(host, id, kind, title) {
  let menu = host.querySelector(kind === "tile" ? ".tile-menu" : ".hub-menu");
  if (menu) return menu;
  const name = nodeLabel(id) || id;
  menu = document.createElement("details");
  menu.className = `menu ${kind === "tile" ? "tile-menu" : "hub-menu"}`;
  const summary = document.createElement("summary");
  const dots = kind === "tile" || host.matches(".hub-box"); // Fork feature (hub box): ⋯ there too
  summary.textContent = dots ? "⋯" : "More";
  summary.title = title;
  if (dots) summary.setAttribute("aria-label", `Actions for ${name}`);
  const panel = document.createElement("div");
  panel.className = "menu-panel";
  panel.setAttribute("role", "menu");
  menu.append(summary, panel);
  menu.addEventListener("click", (event) => event.stopPropagation());
  menu.addEventListener("toggle", () => {
    if (!menu.open) return;
    for (const other of document.querySelectorAll("details.menu[open]")) {
      if (other !== menu) other.open = false;
    }
    // The panel hangs left from its button; near the left edge (a phone's first column) slide it back on screen.
    panel.style.right = "";
    const left = panel.getBoundingClientRect().left;
    if (left < 8) panel.style.right = `${left - 8}px`;
  });
  (kind === "tile" ? host.querySelector("header") : host.querySelector(".hub-actions")).append(menu);
  return menu;
}

// Fork feature (stats and buttons in the hub box, #211): a hub box (js/hub-box.js) has its own question
// slot, and Link to… in its ⋯ menu (and no Add, #270).
function fillHubVerbs(card, id) {
  const box = card.matches(".hub-box");
  const ask = verbSlot(box && card.querySelector(".verb-slot"), (slot) => card.querySelector(".on-air").before(slot));
  if (!canCommand(id)) return;
  const name = nodeLabel(id) || id;
  // Fork feature (Link to replaces Add, #270): with the map on, Link to… brings in our nodes too
  // (js/hub-link-ours.js), and there is no Add.
  const ours = hubLinkTakesOurs();
  const linkTitle = ours ? `Bring one of our repeaters, bridges or hubs into ${name}, or link it to an outside node`
    : `Link ${name} to an outside node or another hub, replacing every link it dialed`;
  const link = () => openPicker({ kind: "link", node: id, title: `Link ${nodeName(id)} to…`, host: ask, ours });
  card.querySelector(".hub-actions").append(
    ...(ours ? [] : [verbButton("Add", `Bring a repeater or another hub into ${name}`,
      () => openPicker({ kind: "add", node: id, title: `Add to ${nodeName(id)}…`, host: ask }))]),
    ...(box ? [] : [verbButton("Link to…", linkTitle, link)]),
  );
  if (box) {
    const menu = actionsMenu(card, id, "hub", `Link ${name}, announce, and more`);
    menu.querySelector(".menu-panel").append(menuItem("Link to…", linkTitle, menu, link));
  }
}

// Unlink from … in a hub's ⋯ or More (#359), before the item `next`: the ✕'s Remove, for each link unlinkable() finds as
// the menu opens. `ask` is where its question shows.
function unlinkItems(menu, id, ask, next) {
  const name = nodeLabel(id) || id;
  let items = [];
  // On the click that opens it (Enter and Space make one too): its toggle event comes a moment later, when someone may
  // have seen the old items or tabbed past them.
  menu.querySelector("summary").addEventListener("click", () => {
    if (menu.open) return;
    for (const item of items) item.remove();
    items = unlinkable(id).map(({ far, called }) => menuItem(`Unlink from ${called}`, `Drop the link between ${name} and ${called}`, menu,
      (item) => runVerb("remove", { node: id, target: far }, ask, item)));
    next.before(...items);
  });
}

// The links a hub's menu offers to end: to our other hubs, whichever end dialed, for whoever may control both, and those the
// hub dialed to outside nodes. Repeaters and bridges have Disconnect, and for whoever dialed in there is the ✕. None for a hub
// this page isn't following, whose links here would be old ones.
function unlinkable(id) {
  const connsOf = (hub) => {
    const snap = state.selected.includes(hub) ? state.nodes.get(hub) : null;
    return snap?.online ? snap.conns || [] : null;
  };
  const own = connsOf(id);
  if (!own) return [];
  // A link that is still connecting, or being redialed, shows only at the hub that dials it.
  const dialing = state.boot.nodes.filter(({ id: hub }) => networkRole(hub) === "hub" && !own.some((conn) => String(conn.node) === hub)
    && connsOf(hub)?.some((conn) => String(conn.node) === id && conn.direction === "OUT")).map((node) => ({ node: node.id }));
  return [...own, ...dialing].map((conn) => ({ conn, far: String(conn.node), role: networkRole(conn.node) }))
    .filter(({ conn, far, role }) => (role === "hub" || (!role && NODE_NUMBER.test(far) && conn.direction === "OUT"))
      && (!networkNode(far) || canCommand(far)))
    .sort((a, b) => compareNodes(a.far, b.far))
    .map(({ conn, far }) => ({ far, called: nodeLabel(far) || outsideName(far, conn.desc).join(" ") }));
}

// A question slot: `slot` where there is one, else a new one that `place` puts on the page. A hub's box has its own.
function verbSlot(slot, place) {
  if (slot) return slot;
  const made = document.createElement("div");
  made.className = "verb-slot";
  place(made);
  return made;
}

function isPartnerHub(id) {
  return networkNode(id)?.role === "hub" && Boolean(networkNode(id)?.operator);
}

function fillRowVerbs(card, row, hub, id) {
  // App clients have no node number to drop by; ✕ is for links.
  if (!NODE_NUMBER.test(id) || !canCommand(hub)) return;
  const name = nodeLabel(id) || id;
  row.querySelector(".row-actions").append(
    verbButton("✕", `Remove ${name} from ${nodeLabel(hub) || hub}`,
      // Fork feature (joined hubs share one map, #213): a hub card's row asks in that hub's box (js/hub-box.js),
      // since the card may hold another hub's; the details box asks in itself.
      (button) => runVerb("remove", { node: hub, target: id }, (card.matches(".hub-card") && hubAskSlot(hub)) || card.querySelector(".verb-slot"), button)),
  );
}

// ---- Running a verb ----

async function runVerb(verb, body, askHost, button = null) {
  if (button) button.disabled = true;
  let working = verbToast("Working…", { lasting: true });
  try {
    let data = await api(`/api/network/${verb}`, { method: "POST", body });
    // The Yes goes back with the question it answers, with what its box said, and with which of the two it was where the
    // question offers to end a scheduled link. When the links changed meanwhile, the server asks another one.
    while (data.confirm) {
      working.remove();
      const { confirm: question, keep: tick = "", end = "" } = data;
      // While the server answered, the
      // slot may have left the screen with its box (the hub linked, its panel changed): the question shows in the hub's
      // box that is on it, or with nowhere to show it is answered Cancel.
      const host = verbAskHost(askHost, body.node);
      if (!host) {
        verbToast(`Not done: there was nowhere to ask “${question}”`, { failed: true });
        return null;
      }
      const answer = await askInline(host, question, tick, end);
      if (!answer) return null;
      working = verbToast("Working…", { lasting: true });
      data = await api(`/api/network/${verb}`, { method: "POST", body: { ...body, confirm: question, keep: answer.keep, keep_asked: tick, end: answer.end } });
    }
    // Whatever happened, the server's Undo now belongs to this change, or is gone.
    for (const old of document.querySelectorAll(".verb-toast.undoable")) old.remove();
    // Fork feature (hub box): Undo's question shows in the box of the hub the change was on, where there is one.
    const hub = networkRole(body.node) === "hub" ? body.node : "";
    if (data.ok) verbToast(data.message, { undo: data.undo, hub });
    // A change done in part can be undone too.
    else verbToast(data.error || "That did not work.", { failed: true, undo: data.undo, hub });
    return data;
  } catch (error) {
    verbToast(error.message, { failed: true });
    return null;
  } finally {
    for (const item of document.querySelectorAll(".verb-toast.working")) item.remove();
    if (button) button.disabled = false;
  }
}

// Where a verb's question shows: its slot while that is on the screen, else the box on it of the hub it is about
// (js/hub-box.js), else nowhere (null). A slot with nothing in it isn't drawn, so its box or card is what counts.
function verbAskHost(slot, node) {
  const owner = slot?.parentElement;
  if (owner?.isConnected && owner.getClientRects().length && !owner.closest("[inert]")) return slot;
  return networkRole(node) === "hub" ? hubAskSlot(node) : null;
}

// An inline question with Yes / Cancel, in place of the slot's content until answered: false for Cancel, { keep, end } for
// Yes. `tick` is the text of a tick box below the question, never ticked at first, and keep whether it is. `end` is the name
// of a scheduled link to end instead (#362): there is a button for that, for which end is true, and Yes is "Only unlink".
function askInline(host, question, tick = "", end = "") {
  return new Promise((resolve) => {
    host.querySelector(".verb-ask")?.dispatchEvent(new Event("cancel"));
    const box = document.createElement("div");
    box.className = "verb-ask";
    box.setAttribute("role", "alertdialog");
    const text = document.createElement("span");
    text.textContent = question;
    const done = (answer) => {
      box.remove();
      resolve(answer);
    };
    const yes = document.createElement("button");
    yes.type = "button";
    yes.className = "danger tiny";
    yes.textContent = end ? "Only unlink" : "Yes";
    yes.addEventListener("click", () => done({ keep: Boolean(box.querySelector("input")?.checked), end: false }));
    const no = document.createElement("button");
    no.type = "button";
    no.className = "ghost tiny";
    no.textContent = "Cancel";
    no.addEventListener("click", () => done(false));
    box.addEventListener("cancel", () => done(false));
    box.append(text);
    if (tick) {
      const label = document.createElement("label");
      label.className = "verb-keep";
      const input = document.createElement("input");
      input.type = "checkbox";
      label.append(input, tick);
      box.append(label);
      // The focus starts on Yes, past the box, so a screen reader is told of it as the question opens.
      box.setAttribute("aria-label", `${question} ${tick}`);
    }
    box.append(yes, no);
    if (end) {
      box.classList.add("verb-ends");
      const ends = document.createElement("button");
      ends.type = "button";
      ends.className = "tiny";
      ends.textContent = `End ${end}`;
      ends.addEventListener("click", () => done({ keep: false, end: true }));
      yes.before(ends);
    }
    host.append(box);
    box.querySelector("button").focus();
  });
}

function verbToast(text, { undo = 0, failed = false, lasting = false, hub = "" } = {}) {
  // The server keeps one Undo per user, for the latest change only.
  if (undo) for (const old of document.querySelectorAll(".verb-toast.undoable")) old.remove();
  const box = document.createElement("div");
  box.className = "toast verb-toast";
  box.classList.toggle("failed", failed);
  box.classList.toggle("working", lasting);
  box.setAttribute("role", failed ? "alert" : "status");
  const words = document.createElement("span");
  words.textContent = text;
  box.append(words);
  if (undo) {
    box.classList.add("undoable");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "ghost tiny";
    button.textContent = "Undo";
    button.addEventListener("click", async () => {
      box.remove();
      // Undo asks too when it would leave a repeater in no hub; the question shows in the hub's box (js/hub-box.js), or
      // else in the toast strip.
      const slot = hub ? hubAskSlot(hub) : null;
      const ask = verbSlot(slot, (made) => $("toasts").append(made));
      try {
        await runVerb("undo", {}, ask);
      } finally {
        if (!slot) ask.remove();
      }
    });
    box.append(" ", button);
  }
  $("toasts").append(box);
  if (!lasting) setTimeout(() => box.remove(), undo ? undo * 1000 || VERB_UNDO_MS : 6000);
  return box;
}

// ---- The picker: our hubs (or, for Add, our repeaters and hubs), favorites, then the node directory. A bridge's has our hubs alone.
// A hub's Link to… has our hubs last, behind a button ----

function verbPicker() {
  let dialog = $("verb-picker");
  if (dialog) return dialog;
  dialog = document.createElement("dialog");
  dialog.id = "verb-picker";
  dialog.className = "wide verb-picker";
  dialog.innerHTML = `
    <h2 class="pick-title"></h2>
    <p class="pick-note hint" hidden></p>
    <div class="pick-ours"></div>
    <div class="pick-more">
      <div class="pick-favorites"></div>
      <label>Find a node <input class="pick-q" type="search" autocomplete="off" spellcheck="false"
        placeholder="Callsign, city, hub name, or node number"></label>
      <div class="pick-results"></div>
    </div>
    <div class="pick-ask"></div>`;
  let timer = null;
  dialog.querySelector(".pick-q").addEventListener("input", (event) => {
    clearTimeout(timer);
    timer = setTimeout(() => searchPicker(dialog, event.target.value.trim()), 250);
  });
  document.body.append(dialog);
  popup(dialog); // Fork feature (popup close)
  // However it closes (a pick, ✕, Escape, a click outside), the page may stop showing favorites.
  dialog.addEventListener("close", () => sendFavoritesShown()); // js/favorites-shown.js
  return dialog;
}

function linkedTo(id) {
  return new Set((state.nodes.get(String(id))?.conns || []).map((conn) => String(conn.node)));
}

// Add takes only our own nodes, listed above the field, so whatever is typed there leads to Link to….
function pointToLink(dialog, query) {
  const host = dialog.querySelector(".pick-results");
  host.replaceChildren();
  if (!query) return;
  const hub = dialog.job.node;
  const words = document.createElement("p");
  words.className = "hint";
  words.textContent = "Add brings in only our repeaters and hubs. To link this hub to any other node, use Link to…";
  const button = document.createElement("button");
  button.type = "button";
  button.className = "ghost pick";
  button.textContent = `Link ${nodeLabel(hub) || hub} to “${query}”…`;
  button.addEventListener("click", () => {
    openPicker({ kind: "link", node: hub, title: `Link ${nodeName(hub)} to…`, host: dialog.job.host });
    const field = dialog.querySelector(".pick-q");
    field.value = query;
    field.focus();
    searchPicker(dialog, query);
  });
  host.append(words, button);
}

function openPicker(job) {
  const dialog = verbPicker();
  dialog.job = job;
  dialog.querySelector(".pick-title").textContent = job.title;
  dialog.querySelector(".pick-ask").replaceChildren();
  dialog.querySelector(".pick-q").value = "";
  dialog.querySelector(".pick-results").replaceChildren();
  const linked = linkedTo(job.node);
  const fromHubs = job.kind === "move" && networkNode(job.node)?.control === "hub";
  const hubs = (state.network?.hubs || []).filter((hub) => hub !== job.node);
  // Between two club hubs the one picked dials this one, so it's offered only to those who may use its own Link to….
  const joinable = (hub) => isPartnerHub(hub) || isPartnerHub(job.node) || canCommand(hub);
  const ours = job.kind === "bridge" ? bridgePicks(job.node) // js/bridge-card.js
    : job.ours ? ourPicks(job.node, linked) // js/hub-link-ours.js: with the map on, Link to… brings in our nodes too
    : job.kind !== "add"
    ? hubs.filter((hub) => !linked.has(hub))
    : [...Object.keys(state.network?.repeaters || {}), ...hubs.filter(joinable)].filter((id) => !linked.has(id));
  listOurs(dialog, job, job.ours ? ours : ours.map((id) => ({ id, parts: labeled(id, `${id} · ${ourDesc(id)}`) })));
  pickGroups(dialog, Boolean(job.ours));
  const note = dialog.querySelector(".pick-note");
  note.textContent = fromHubs ? "Its links are made from the hubs, so it can only be linked to a hub."
    : job.kind === "bridge" && !ours.length ? "There is no other hub you may link it to."
    : job.kind === "add" && !ours.length ? "Every repeater and hub you may add is already linked here."
    : job.ours && !ours.length ? OURS_NONE : ""; // Fork feature (Link to replaces Add): js/hub-link-ours.js
  note.hidden = !note.textContent;
  dialog.querySelector(".pick-more").hidden = fromHubs || job.kind === "bridge";
  // Fork feature (per-node favorites, #134): [general] entries, plus this node's own section only.
  const offered = (item) => !item.only || String(item.only) === String(job.node);
  const favorites = ["add", "bridge"].includes(job.kind) ? [] : state.favorites
    .filter((item) => item.node && NODE_NUMBER.test(item.node) && !linked.has(item.node) && !networkNode(item.node))
    .filter(offered)
    .map((item) => ({ id: item.node, parts: pickActivity(pickLine(item.node, item.call, item.detail || item.label)) }));
  pickList(dialog.querySelector(".pick-favorites"), favorites, "Favorites");
  for (const button of dialog.querySelectorAll(".pick-favorites button[data-node]")) {
    applyStat(button, state.stats.get(button.dataset.node));
  }
  if (!dialog.open) dialog.showModal();
  sendFavoritesShown(); // js/favorites-shown.js: favorites are checked while the picker shows them
}

// A node should call into a hub rather than be dialed from it, so a hub's Link to… keeps our hubs out of the way,
// after the favorites and the search (#207).
function listOurs(dialog, job, items) {
  const host = dialog.querySelector(".pick-ours");
  const more = dialog.querySelector(".pick-more");
  if (job.kind !== "link" || job.ours || !items.length) {
    more.before(host);
    pickList(host, items, job.ours ? "Our nodes" : ""); // Fork feature (Link to replaces Add): first, and named
    return;
  }
  more.after(host);
  const show = document.createElement("button");
  show.type = "button";
  show.className = "ghost show-hubs";
  show.textContent = "Show our hubs";
  show.addEventListener("click", () => {
    pickList(host, items, "Our hubs");
    host.querySelector("button").focus();
  });
  host.replaceChildren(show);
}

// Fork feature (favorites on sites with roles, #133). Each favorite in the picker carries
// its activity, as in the Favorites table: the transmitting dot, Rx% and Keyed, painted by app.js's
// applyStat as the server's stats arrive. The server checks favorites only while some page shows them,
// so an open picker that lists favorites counts as showing them (js/favorites-shown.js).
function pickActivity(text) {
  const mark = document.createElement("span");
  mark.className = "swatch";
  const line = document.createElement("span");
  line.className = "pick-line";
  line.textContent = text;
  const busy = document.createElement("span");
  busy.className = "fav-busy";
  const keyed = document.createElement("span");
  keyed.className = "fav-keyed";
  const activity = document.createElement("span");
  activity.className = "pick-activity";
  activity.append(busy, keyed);
  return [mark, line, activity];
}

function pickerShowsFavorites() {
  const dialog = $("verb-picker");
  return Boolean(dialog?.open && !dialog.querySelector(".pick-more").hidden
    && dialog.querySelector(".pick-favorites button[data-node]"));
}

function paintPickerStat(stat) {
  const dialog = $("verb-picker");
  if (!dialog?.open) return;
  applyStat(dialog.querySelector(`.pick-favorites button[data-node="${nodeAttr(stat.node)}"]`), stat);
}

function ourDesc(id) {
  return state.nodes.get(String(id))?.desc || "";
}

function pickLine(node, call, desc) {
  return [node, call, desc].filter(Boolean).join(" · ");
}

function pickList(host, items, heading = "") {
  host.replaceChildren();
  if (!items.length) return;
  if (heading) {
    const title = document.createElement("h3");
    title.textContent = heading;
    host.append(title);
  }
  const list = document.createElement("ul");
  list.className = "pick-list";
  for (const item of items) {
    const entry = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "ghost pick";
    button.dataset.node = item.id;
    button.replaceChildren(...item.parts);
    button.addEventListener("click", () => pick(item.id, button));
    entry.append(button);
    list.append(entry);
  }
  host.append(list);
}

async function searchPicker(dialog, query) {
  const host = dialog.querySelector(".pick-results");
  if (dialog.job.kind === "add") {
    pointToLink(dialog, query);
    return;
  }
  if (query.length < 2) {
    host.replaceChildren();
    return;
  }
  try {
    const data = await api(`/api/directory?q=${encodeURIComponent(query)}&limit=15`);
    const linked = linkedTo(dialog.job.node);
    const found = (data.items || []).filter((item) => !linked.has(item.node) && item.node !== dialog.job.node)
      .map((item) => ({ id: item.node, parts: [pickLine(item.node, item.call, item.desc)] }));
    // Fork feature (Link to replaces Add): our nodes that match first, for Add (js/hub-link-ours.js).
    const items = dialog.job.ours ? ourFound(dialog.job, query, found) : found;
    pickList(host, items);
    if (!items.length) host.textContent = `No nodes match "${query}".`;
  } catch (error) {
    host.textContent = error.message;
  }
}

async function pick(target, button) {
  const dialog = verbPicker();
  const job = dialog.job;
  const { verb, body } = pickRequest(job, target); // js/hub-link-ours.js: Add for one of ours, and for a bridge
  // It asks on the card it came from, so the picker closes as soon as a node is picked: the toast that says why it was
  // refused would be hidden behind an open one.
  const slot = hubPickSlot(job); // js/hub-box.js
  if (slot) {
    dialog.close();
    await runVerb(verb, body, slot);
    return;
  }
  // The card has left the screen since: the picker asks, then closes whatever came of it, for the same reason.
  await runVerb(verb, body, dialog.querySelector(".pick-ask"), button);
  dialog.close();
}
