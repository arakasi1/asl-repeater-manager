// Fork feature (network map, #188): a node's details, beside it on the map. Hovering a node with a
// mouse, or reaching it with the Tab key, shows what its row in the hub card's list shows. A click, a tap or Enter
// keeps them open and adds the stats and map links, a far branch's buttons and the row's ✕. A click or tap anywhere
// else, the ✕ in the corner or Escape closes them, and they close by themselves when the node leaves the map.
//
// They are about one link: a station on two hubs has a pill on each, and the details of each are that link's. What
// they say is made by the row's own code (js/network.js's hubRowWho and hubRowTimes) from the same snapshot, so they
// say nothing the list doesn't. The times run as the list's do, with each snapshot of the hub. A link the page has no
// snapshot of (its hub is left out of the nodes this page follows) is told by the map's message, which has no times. The
// ✕ is the row's own (js/verbs.js's fillRowVerbs), with its check of who may use it; only its question is asked here.
//
// There is one box for every map on the page, at the end of the body, so that nothing cuts it off; netmapDetailsPlace
// keeps it beside its node and inside the window. Its parts are replaced one by one as they change, never all at once:
// a link in it keeps the focus, and an open question stays.
//
// Loaded after the netmap files and before app.js, and uses their functions, network.js's, verbs.js's and app.js's
// state only when called. netmap.js calls netmapDetailsWatch for each map, netmapDetailsKeep for a click on a node and
// netmapDetailsDrawn after each draw; app.js calls netmapDetailsSoon for each snapshot. css/netmap-details.css styles it.

const NETMAP_DETAILS = { wait: 120, gap: 8, edge: 8, tall: 80 }; // wait: ms over a node first; gap: from it; edge: from the window's; tall: a node this high has them beside it
// box and parts: the element and what's in it, made the first time. map, key and element: the node they are for, its key
// in map.items, null while closed. over: the node under the mouse. quiet: while the page itself moves the focus.
// inside: whether the pointer went down in them or on their node.
const netmapDetails = {
  box: null, parts: null, map: null, key: "", element: null, kept: false, over: null, timer: 0, frame: 0, quiet: false, inside: false,
};

// ---- Opening and closing ----

// Called once for each map.
function netmapDetailsWatch(map) {
  const { stage } = map;
  const details = netmapDetails;
  // Fork feature (full repeater cards on the map): a card's own controls aren't the node (js/netmap-cards.js).
  const nodeAt = (event) => (netmapControl(event.target) ? null : event.target.closest?.(".netmap-node") || null);
  stage.addEventListener("pointerover", (event) => {
    if (event.pointerType !== "touch") netmapDetailsHover(map, nodeAt(event));
  });
  stage.addEventListener("pointerleave", () => netmapDetailsHover(map, null));
  stage.addEventListener("focusin", (event) => {
    const element = nodeAt(event);
    // Only the keyboard's focus: a click has its own way in.
    if (element && element !== details.element && !details.quiet && element.matches(":focus-visible")) netmapDetailsShow(map, element);
  });
  stage.addEventListener("focusout", () => {
    // A draw that puts the node elsewhere takes its focus and gives it back: look again after it.
    requestAnimationFrame(() => {
      const { element, kept } = details;
      if (element && !kept && element !== document.activeElement && element !== details.over) netmapDetailsClose();
    });
  });
  stage.addEventListener("transitionend", netmapDetailsPlace); // the node slid to a new place
}

function netmapDetailsHover(map, element) {
  const details = netmapDetails;
  if (element === details.over) return;
  details.over = element;
  clearTimeout(details.timer);
  if (details.kept || (element && element === details.element)) return;
  if (details.element && !details.element.matches(":focus-visible")) netmapDetailsClose();
  if (!element) return;
  details.timer = setTimeout(() => {
    if (!details.kept && element.isConnected) netmapDetailsShow(map, element);
  }, NETMAP_DETAILS.wait);
}

function netmapDetailsShow(map, element, kept = false) {
  const details = netmapDetails;
  const key = netmapKeyOf(map, element); // js/netmap-cards.js: a card's or an item's
  if (!key || !netmapDetailsLink(map, key)) return;
  clearTimeout(details.timer);
  if (details.element !== element) netmapDetailsClose();
  Object.assign(details, { map, key, element, kept });
  const box = netmapDetailsBox();
  box.hidden = false;
  box.classList.toggle("kept", kept);
  box.setAttribute("role", kept ? "dialog" : "tooltip");
  element.setAttribute("aria-describedby", box.id);
  if (kept) element.setAttribute("aria-expanded", "true");
  netmapDetailsPaint();
}

// A click on a node, or Enter with the focus on it: keep its details open and mark it.
function netmapDetailsKeep(map, element) {
  netmapDetailsShow(map, element, true);
  if (netmapDetails.element !== element) return;
  if (document.activeElement !== element) netmapDetailsFocus(element);
  netmapDetailsMark(map, element.dataset.id);
}

function netmapDetailsClose() {
  const details = netmapDetails;
  const { box, parts, map, element, kept } = details;
  clearTimeout(details.timer);
  if (!element) return;
  Object.assign(details, { map: null, key: "", element: null, kept: false });
  const held = box.contains(document.activeElement);
  // A ✕ that still waits for the server may get another question back, which then shows with the toasts, as Undo's do.
  const waiting = !netmapDetailsCancel() && parts.remove.querySelector("button:disabled");
  if (waiting) $("toasts").append(parts.ask);
  for (const part of [parts.who, parts.end, parts.place, parts.times, parts.facts, parts.links, parts.branch, parts.remove]) part.replaceChildren();
  delete parts.remove.dataset.hub;
  box.hidden = true;
  element.removeAttribute("aria-describedby");
  element.removeAttribute("aria-expanded");
  if (held && element.isConnected) netmapDetailsFocus(element);
  if (kept && map.selected === element.dataset.id) netmapDetailsMark(map, "");
}

// The ring on a map's picked node, without a new draw: netmap.js draws it too, by map.selected.
function netmapDetailsMark(map, id) {
  map.selected = id;
  for (const node of map.stage.querySelectorAll(".netmap-node")) node.classList.toggle("selected", node.dataset.id === id);
}

// Put the focus somewhere without that opening anything.
function netmapDetailsFocus(element) {
  netmapDetails.quiet = true;
  element.focus({ preventScroll: true });
  netmapDetails.quiet = false;
}

// Answer an open question with Cancel; whether there was one.
function netmapDetailsCancel() {
  const question = netmapDetails.parts.ask.querySelector(".verb-ask");
  question?.dispatchEvent(new Event("cancel"));
  return Boolean(question);
}

// After each draw of a map, or when it no longer shows.
function netmapDetailsDrawn(map) {
  const { map: mine, key, element } = netmapDetails;
  if (mine !== map) return;
  if (map.shown() && netmapTarget(map, key) === element && netmapDetailsLink(map, key)) netmapDetailsPaint();
  else netmapDetailsClose();
}

// A snapshot came: the times in open details are old. Once a frame, however many come together.
function netmapDetailsSoon() {
  const details = netmapDetails;
  if (!details.element || details.frame) return;
  details.frame = requestAnimationFrame(() => {
    details.frame = 0;
    if (details.element) netmapDetailsDrawn(details.map);
  });
}

// ---- The box ----

function netmapDetailsBox() {
  const details = netmapDetails;
  if (!details.box) {
    const box = netmapEl("div", "netmap-details");
    box.id = "netmap-details";
    const close = netmapEl("button", "netmap-details-x", "✕");
    close.type = "button";
    close.title = "Close (Esc)";
    close.setAttribute("aria-label", "Close");
    close.addEventListener("click", netmapDetailsClose);
    const parts = {
      who: netmapEl("div", "netmap-details-who"), end: netmapEl("div"), place: netmapEl("div", "muted"), times: netmapEl("dl"),
      facts: netmapEl("div", "muted"), links: netmapEl("div", "netmap-details-links muted"), branch: netmapEl("div", "netmap-details-actions"),
      remove: netmapEl("div", "row-actions"), ask: netmapEl("div", "verb-slot"), // these two as in a hub's row and card, for fillRowVerbs
    };
    box.append(...Object.values(parts), close); // the corner's ✕ is last for the Tab key
    document.body.append(box);
    // A question that opens or closes in it changes its size with no draw or snapshot.
    new ResizeObserver(() => netmapDetailsPlace()).observe(box);
    Object.assign(details, { box, parts });
  }
  // Back from the toasts, where a question can have been left.
  if (!details.box.contains(details.parts.ask)) {
    netmapDetailsCancel();
    details.parts.remove.after(details.parts.ask);
  }
  return details.box;
}

// Which link an item on the map stands for: its node, the node of ours at the other end ("" for none), the map's link
// and the words for where it is. Null when the last draw hadn't got it.
function netmapDetailsLink(map, key) {
  const { layout } = map.drawn || {};
  const [kind, name] = key.split(/ (.*)/s);
  const pill = layout?.pills.get(name);
  if (kind === "pill") return pill ? { id: pill.id, hub: pill.owner, link: pill.link, place: `On ${nodeName(pill.owner)}` } : null;
  const far = layout?.far.get(name);
  if (kind === "far") return far ? { id: far.id, hub: "", link: far.link, place: "Beyond our links" } : null;
  const card = layout?.cards.get(name);
  // Fork feature (bridges, #230): a bridge the dashboard keeps out is drawn in its hub's band.
  if (card) return { id: name, hub: card.band, link: card.link, place: card.band ? `${card.out ? "Out of" : "In"} ${nodeName(card.band)}` : "Not in a hub" };
  const rail = layout?.rails.get(name);
  if (!rail) return null;
  const said = rail.joins.map((join) => netmapJoinSaid(name, join)).join(", ");
  // In a ring a hub is joined to two others: on a hub's own map its link is the one to that hub.
  const join = rail.joins.find(({ to }) => to === map.hub) || rail.joins[0];
  return { id: name, hub: join?.to || "", link: join?.link || null, place: said && said[0].toUpperCase() + said.slice(1) };
}

// The link as the hub's own row has it, or null: that of a node this page isn't following would have stopped times.
function netmapDetailsConn(hub, id) {
  const snap = state.selected.includes(hub) ? state.nodes.get(hub) : null;
  return (snap?.online && snap.conns?.find((conn) => String(conn.node) === id)) || null;
}

function netmapDetailsPaint() {
  const { box, parts, map, key, element } = netmapDetails;
  const { id, hub, link, place } = netmapDetailsLink(map, key);
  const { data } = map.drawn;
  const node = data.known.get(id);
  const conn = netmapDetailsConn(hub, id);
  const { columns, end } = hubRowWho(hub, conn || {
    node: id, desc: node.desc, tone: node.tone, class: link?.far ? "far" : link?.class, // far: nobody knows its class
    state: link?.mode === "connecting" ? "CONNECTING" : "", mode: link?.mode === "monitor" ? "Monitor" : "",
  }, (...content) => content);
  // Our own repeaters' rows have no links to AllStarLink, which their tiles' menus have: here there's no tile beside them,
  // and a visitor who isn't logged in has no menu on a card for them (#216).
  if (!columns.querySelector(".stats-links")) columns.append(...statsLinks(id));
  netmapDetailsFill(parts.who, columns);
  ownerTitle(parts.who, id);
  netmapDetailsFill(parts.end, ...(end ? [end] : []));
  netmapDetailsFill(parts.place, place);
  netmapDetailsFill(parts.times, ...(conn ? netmapDetailsTimes(hubRowTimes(hub, conn)) : []));
  const talking = (data.talkers || []).find((talker) => talker.node === id);
  netmapDetailsFill(parts.facts, [
    talking?.digital ? `${digitalTalker(talking.digital)} is talking` // Fork feature (digital talkers): js/bridge-card.js
      : talking?.kind === "rf" ? "Talking on its own receiver" : talking && !conn ? "Talking" : "",
    node.ours && !node.online ? "Offline" : "",
    ...netmapFarFacts(node),
  ].filter(Boolean).join(" · "));
  netmapDetailsFill(parts.links, netmapDetailsLinks(node, hub));
  netmapDetailsFill(parts.branch, ...netmapFarActions(map, node, data));
  netmapDetailsRemove(conn && networkRole(hub) === "hub" ? hub : "", id);
  box.setAttribute("aria-label", `Details of ${element.dataset.id}${nodeLabel(id) ? `, ${nodeLabel(id)}` : ""}`);
  netmapDetailsPlace();
}

// Headed as the list's columns are.
function netmapDetailsTimes({ connected, talked, note }) {
  const last = netmapEl("dd", talked === "Talking" ? "talking" : "", talked);
  if (note) last.title = note;
  return [netmapEl("dt", "", "Connected"), netmapEl("dd", "", connected), netmapEl("dt", "", "Last talked"), last];
}

// What a node of ours, or a far one, is linked to, but for `hub`, which is named already. A station's own link is the one
// these details are of; what AllStarLink's stats add to a live node is said apart from its live links.
function netmapDetailsLinks(node, hub) {
  const links = netmapState.data.links.filter(({ a, b }) => (a === node.id && b !== hub) || (b === node.id && a !== hub));
  const ends = (list) => list.map((link) => (link.a === node.id ? link.b : link.a)).map((id) => nodeLabel(id) || id).join(", ");
  const live = ends(links.filter((link) => node.far || !link.far));
  const listed = node.far ? "" : ends(links.filter((link) => link.far));
  const linked = node.ours || node.far ? (live ? `Linked to ${live}` : hub ? "" : "No links") : "";
  return [linked, listed && `AllStarLink's stats add ${listed}`].filter(Boolean).join(". ");
}

// The ✕ of the row that this link has in a hub's list, for whoever has it there. Made once: a click on it may be waiting
// for its answer.
function netmapDetailsRemove(hub, id) {
  const { box, parts: { remove } } = netmapDetails;
  if ((remove.dataset.hub || "") === hub) return;
  netmapDetailsCancel();
  remove.replaceChildren();
  remove.dataset.hub = hub;
  if (!hub) return;
  fillRowVerbs(box, box, hub, id); // js/verbs.js
  for (const button of remove.children) button.append(" Remove"); // beside the ✕ that only closes the details
}

// Put this in a part if it differs from what is there, so nothing is replaced under a pointer or the focus for no reason.
function netmapDetailsFill(part, ...content) {
  const fresh = part.cloneNode(false);
  fresh.append(...content.filter(Boolean));
  if (part.isEqualNode(fresh)) return;
  const held = part.contains(document.activeElement);
  part.replaceChildren(...fresh.childNodes);
  if (held) netmapDetailsFocus(part.querySelector("a, button") || netmapDetails.element);
}

// ---- Where it goes ----

// Under the node, or above it, or beside it, wherever the whole box fits in the window; a tall hub has it beside it
// first. Out of sight while the node is scrolled out of sight, in its box too, unless the keyboard is in it.
function netmapDetailsPlace() {
  const { box, map, element } = netmapDetails;
  if (!element) return;
  const { gap, edge, tall } = NETMAP_DETAILS;
  const at = netmapFrame(element).getBoundingClientRect(); // js/netmap-cards.js
  const stage = map.stage.getBoundingClientRect();
  const { clientWidth: across, clientHeight: down } = document.documentElement;
  const crowd = element.closest(".netmap-crowd")?.getBoundingClientRect(); // js/netmap-crowd.js
  const away = at.bottom < 0 || at.top > down || at.right < stage.left || at.left > stage.right
    || Boolean(crowd && (at.bottom <= crowd.top || at.top >= crowd.bottom));
  box.classList.toggle("away", away && !box.contains(document.activeElement));
  const { offsetWidth: width, offsetHeight: height } = box;
  const most = { x: Math.max(edge, across - width - edge), y: Math.max(edge, down - height - edge) };
  const x = Math.min(Math.max(at.left, edge), most.x);
  const y = Math.min(Math.max(at.top, edge), most.y);
  const under = [[x, at.bottom + gap], [x, at.top - gap - height]];
  const beside = [[at.right + gap, y], [at.left - gap - width, y]];
  const places = at.height > tall ? [...beside, ...under] : [...under, ...beside];
  const [left, top] = places.find((place) => place[0] >= edge && place[0] <= most.x && place[1] >= edge && place[1] <= most.y) || [x, y];
  box.style.left = `${Math.round(left)}px`;
  box.style.top = `${Math.round(top)}px`;
}

addEventListener("scroll", netmapDetailsPlace, { capture: true, passive: true });
addEventListener("resize", netmapDetailsPlace);

// ---- Closing from outside, and the keyboard ----

// A tap or click elsewhere closes them, and a finger that scrolls doesn't: that has no pointerup. A press that starts
// inside and ends outside (selecting its text) is none either. In the capture phase, as some clicks don't bubble.
document.addEventListener("pointerdown", ({ target }) => {
  const { box, element } = netmapDetails;
  netmapDetails.inside = Boolean(element) && (box.contains(target) || element.contains(target));
}, true);
document.addEventListener("pointerup", () => {
  if (netmapDetails.kept && !netmapDetails.inside) netmapDetailsClose();
}, true);

document.addEventListener("keydown", (event) => {
  const { box, element, kept } = netmapDetails;
  if (!element || event.defaultPrevented || document.querySelector("dialog:modal")) return;
  if (event.key === "Escape") netmapDetailsClose();
  if (event.key !== "Tab" || !kept) return;
  // The box is at the page's end, but Tab goes from the node into it and on from there to what follows the node. While it
  // is out of sight with its node (netmapDetailsPlace) nothing in it takes the focus, and Tab goes straight on.
  const inside = [...box.querySelectorAll("a[href], button:not(:disabled)")].filter((item) => item.getClientRects().length);
  const at = inside.indexOf(document.activeElement);
  if (document.activeElement === element && !event.shiftKey && !box.classList.contains("away")) {
    event.preventDefault();
    inside[0].focus();
  } else if (at === 0 && event.shiftKey) {
    event.preventDefault();
    netmapDetailsFocus(element);
  } else if (at >= 0 && at === inside.length - 1 && !event.shiftKey) {
    netmapDetailsFocus(element); // and the browser's own step goes on from it
  }
});
