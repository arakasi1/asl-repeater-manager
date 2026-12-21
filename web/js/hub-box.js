// Fork feature (stats and buttons in the hub box, arakasi1/sm-elite#211): on a site with hubs and the map on, a hub's
// box holds its name, tag and number, a ⋯ menu (Link to…, Announce, Who can connect, Scheduled links, Schedule) and
// the day's stats: QSOs, Longest, Typical, Unanswered, Key-ups, Kerchunks, Talk. It stands for the hub on its map, over the
// rail (js/netmap-cards.js lays it out and measures it), and above its table on the Network card's List
// (arakasi1/sm-elite#271). A verb's question shows in the box of the hub it is about. Fork feature (idle hubs on the one
// map, arakasi1/sm-elite#272): on a map, a hub with nothing linked has a slim box, its form "idle": no stats, and ⋯
// beside its name (hubBoxForm). It is the same box as before, so a menu or question open in it stays as the hub's last
// link drops or its first comes.
//
//   hubBox(id, { where, controls })   build a box. where: "map" (over a rail) or "list" (on the hub card). controls: false
//                                     leaves out ⋯ and the question slot.
//   hubBoxes(id)                      every live box of a hub (never a measuring sample).
//   paintHubBox(box)                  the day's stats, from networkLive.today; onToday calls it for every box.
//   hubAskSlot(id)                    the question slot of the hub's box on the screen, or null.
//   hubPickSlot(job)                  where a picker's Add or Link to asks: the box it came from, or null.
//
// A box is built once and patched in place, never rebuilt, so an open menu or question survives; it can be moved, since
// every verb in it captured its hub when it was built. Its size never depends on the figures: all seven rows are always
// there, a dash where there is no figure. The role checks are the verbs' own (fillHubVerbs, fillHubMenu,
// scheduledLinksMenu), so a box offers what the hub card's buttons and More did, to the same people. A visitor who
// isn't logged in gets the name, tag, number and stats, with no buttons.
//
// Loaded after netmap-cards.js and before app.js; uses network.js's, verbs.js's, advanced.js's, scheduled-links.js's and
// the netmap files' functions only when called. css/hub-box.css styles it.

const HUB_BOX_STATS = [
  ["qsos", "QSOs"], ["longest", "Longest"], ["typical", "Typical"], ["unanswered", "Unanswered"],
  ["keyups", "Key-ups"], ["kerchunks", "Kerchunks"], ["talk", "Talk"],
];
const HUB_BOX_NONE = "–";
// Fork feature (map while talking, arakasi1/sm-elite#257): a hub is where everything meets, so its box has a hub's glyph,
// spokes round a middle, and corners rounder than a card's. HUB_BOX_ROUND is css/hub-box.css's radius, which the SVG ring
// and glow under a map's box follow (netmapDrawRail).
const HUB_BOX_GLYPH = `<svg class="hub-box-glyph" viewBox="0 0 20 20" aria-hidden="true"><path d="M10 2.5V17.5M3.5 6.25L16.5 13.75M3.5 13.75L16.5 6.25"/>${
  [[10, 2.5], [16.5, 6.25], [16.5, 13.75], [10, 17.5], [3.5, 13.75], [3.5, 6.25]].map(([x, y]) => `<circle cx="${x}" cy="${y}" r="2.2"/>`).join("")
}<circle cx="10" cy="10" r="2.9"/></svg>`;
const HUB_BOX_ROUND = 14;

function hubBox(id, { where = "list", controls = true } = {}) {
  const box = document.createElement("section");
  box.className = "hub-box";
  box.dataset.hubBox = id;
  box.dataset.where = where;
  box.innerHTML = `
    <header><h3 class="hub-box-name">${HUB_BOX_GLYPH}<span class="hub-box-label"></span></h3><p class="hub-box-id"></p></header>
    <p class="hub-box-note" hidden></p>
    ${controls ? '<div class="hub-actions"></div>' : ""}
    <dl class="hub-box-stats">
      ${HUB_BOX_STATS.map(([figure, label]) => `<div><dt>${label}</dt><dd data-figure="${figure}">${HUB_BOX_NONE}</dd></div>`).join("")}
    </dl>
    ${controls ? '<div class="verb-slot"></div>' : ""}`;
  const label = nodeLabel(id);
  box.querySelector(".hub-box-label").textContent = label || id;
  const badge = siteTag(id); // js/network.js
  const number = !label || endsInNumber(label, id) ? "" : id;
  box.querySelector(".hub-box-id").replaceChildren(...(badge ? [badge, " "] : []), netmapEl("span", "hub-box-number", number));
  // Fork feature (one Network map, arakasi1/sm-elite#271): the hub's ⚠, which its card's title had, after its number.
  if (controls) box.querySelector(".hub-box-id").append(scheduleFlag(id)); // js/schedule-flags.js
  box.setAttribute("aria-label", nodeName(id));
  hubScheduleSlot(box); // js/hub-schedule.js (arakasi1/sm-elite#268): On now / Up next, under the name
  if (controls) {
    fillHubVerbs(box, id); // js/verbs.js: Link to… in ⋯, which brings in our nodes too (arakasi1/sm-elite#270)
    fillHubMenu(box, id); // js/advanced.js: Announce, Who can connect, Schedule
    scheduledLinksMenu(box, id, "hub"); // js/scheduled-links.js
    statsFoldAdd(box, id, box.querySelector("header")); // js/stats-fold.js (arakasi1/sm-elite#215): the arrow on a phone
  }
  paintHubBox(box);
  paintHubSchedule(box);
  return box;
}

function hubBoxes(id) {
  return [...document.querySelectorAll(`.hub-box[data-hub-box="${nodeAttr(id)}"]`)];
}

// The question slot of the hub's box that is on the screen (the List tab's, or the map's), for a verb asked from
// somewhere else (a List row's ✕, Undo): on its own card before a copy on another hub's map. Null on a site without
// boxes, and where none shows.
function hubAskSlot(id) {
  const home = hubCard(id); // js/network.js
  const boxes = hubBoxes(id).sort((a, b) => Number(!home?.contains(a)) - Number(!home?.contains(b)));
  const box = boxes.find((item) => item.getClientRects().length && !item.closest("[inert]"));
  return box?.querySelector(".verb-slot") || null;
}

// Where a picker's Add or Link to asks (js/verbs.js's pick): the box it was opened from while that is on the screen (a
// joined hub's box on another hub's map included), or the hub's box that is. Null where there is no box: the picker
// asks itself, as before.
function hubPickSlot(job) {
  if (job.kind !== "add" && job.kind !== "link") return null;
  const own = job.host?.closest?.(".hub-box");
  if (own?.dataset.hubBox && own.getClientRects().length) return job.host;
  return hubAskSlot(job.node);
}

// The day's figures, as the hub card's line had them, each on a row of its own with a dash where there is none.
function paintHubBox(box) {
  const counts = todayFor(box.dataset.hubBox); // js/network.js
  const has = counts && counts.transmission_seconds !== undefined; // only hubs have it
  const longest = has ? Number(counts.qso_longest_seconds) || 0 : 0;
  const count = (value) => (Number(value) || 0).toLocaleString();
  const figures = !has ? {} : {
    qsos: count(counts.qsos),
    longest: longest ? talkClock(longest) : "",
    typical: !longest ? "" : talkClock(Number(counts.qsos) === 1 ? longest : counts.qso_typical_seconds),
    unanswered: typeof counts.unanswered === "number" ? count(counts.unanswered) : "",
    keyups: count(counts.keyups),
    kerchunks: count(counts.kerchunks),
    talk: talkClock(counts.transmission_seconds),
  };
  for (const [figure] of HUB_BOX_STATS) {
    const value = box.querySelector(`[data-figure="${figure}"]`);
    const text = figures[figure] || HUB_BOX_NONE;
    if (value.textContent !== text) value.textContent = text;
  }
  const stats = box.querySelector(".hub-box-stats");
  if (!has) {
    stats.title = "Today, since midnight";
    return;
  }
  const quiet = networkLive.today.qso_quiet_seconds;
  stats.title = `Since midnight: QSOs, unanswered key-ups, the key-ups and kerchunks this hub heard directly, outside talkers included, and how long they lasted. ${qsoNote(quiet)}. ${TYPICAL_QSO}. An unanswered key-up has ${unansweredNote(quiet)}.`;
}

// ---- On a hub card ----

// The card's box, while the card is the hub's on a site where the boxes are: at the top of its part of the Network card's
// List while something is linked (js/hub-tabs.js), else after the card's header and "Next:" line, where it is out of sight
// with its card, which never shows there (placeHubBox).
function hubCardBox(card, id) {
  const box = hubBox(id, { where: "list" });
  card.querySelector(".hub-next").after(box);
  return box;
}

// Where the card's box goes as its tabs come and go. Moved, never rebuilt.
function placeHubBox(tabs) {
  // Fork feature (one Network map, arakasi1/sm-elite#271): its List part may be in the Network card.
  const box = tabs.panels.list.querySelector(":scope > .hub-box") || tabs.card.querySelector(":scope > .hub-box");
  if (!box) return;
  if (tabs.linked && box.parentElement !== tabs.panels.list) tabs.panels.list.prepend(box); // then the cards' row, then the table
  else if (!tabs.linked && box.parentElement !== tabs.card) hubParts(tabs.card).next.after(box); // js/hub-panels.js
}

// ---- On a map (js/netmap-cards.js) ----

function netmapHubBoxMake(map, id) {
  const box = hubBox(id, { where: "map", controls: map.controls });
  box.classList.add("netmap-node");
  box.dataset.id = id;
  box.tabIndex = 0;
  box.setAttribute("role", "group");
  box.netmapMap = map;
  // A click or Enter on the box keeps its details open; one on a control in it is the control's.
  box.addEventListener("click", (event) => {
    if (!netmapControl(event.target)) netmapDetailsKeep(map, box); // js/netmap-details.js
  });
  box.addEventListener("keydown", (event) => {
    if (event.target !== box || (event.key !== "Enter" && event.key !== " ")) return;
    event.preventDefault();
    netmapDetailsKeep(map, box);
  });
  return box;
}

// What a draw says about a box: the stats, and what the rail under it said in words (the counts of hidden boxes, a join
// that isn't a plain one, offline), on lines of its own.
function netmapHubBoxPaint(box, node, at, live) {
  const id = node.id;
  paintHubBox(box);
  const lines = netmapHubBoxLines(node, at, live);
  const note = box.querySelector(".hub-box-note");
  note.replaceChildren(...lines.map((parts) => {
    const line = netmapEl("span", "hub-box-line");
    line.append(...parts);
    line.title = line.textContent;
    return line;
  }));
  note.hidden = !lines.length;
  box.dataset.lines = lines.length;
  paintHubSchedule(box); // js/hub-schedule.js (arakasi1/sm-elite#268)
  const form = hubBoxForm(live.map, id, at);
  box.dataset.form = form === "idle" ? form : at.phone ? "phone" : "wide";
  hubBoxFold(box, form);
  box.classList.toggle("offline", !node.online);
  box.classList.toggle("talker", live.talkers.has(id));
  box.classList.toggle("hears", !live.talkers.has(id) && live.hearing.has(id));
  box.classList.toggle("selected", id === live.map.selected);
  const label = live.map.items.get(`node ${id}`)?.getAttribute("aria-label");
  if (label) box.setAttribute("aria-label", label);
  netmapHubBoxCheck(box);
}

// The note's lines, each a list of parts. The layout makes room for as many as there are (netmapHubBoxCount).
function netmapHubBoxLines(node, at, live) {
  const lines = [];
  // Fork feature (idle hubs on the one map, arakasi1/sm-elite#272): why, where its snapshot says, as the Nothing linked
  // row did.
  if (!node.online) lines.push([state.nodes.get(node.id)?.error || "offline"]);
  if (at.idle) lines.push(["No links"]);
  if (at.phone) {
    for (const join of at.joins.filter((item) => netmapMode(item.link, node.id))) lines.push([`↳ ${netmapJoinSaid(node.id, join)}`]);
  }
  // A hidden box's count. Someone in it who talks has a box of their own beside this one (arakasi1/sm-elite#212), so the
  // line stays as it is and the box keeps its size.
  for (const shut of at.hidden || []) lines.push([`${netmapPlural(shut.ids.length, shut.kind === "apps" ? "app" : "node")} hidden`]);
  lines.push(...openHubUnplacedLines(node.id)); // arakasi1/sm-elite#248: js/open-hub-marks.js
  return lines;
}

// How many note lines a box placed at `at` has: what its height is measured with, before it is drawn.
function netmapHubBoxCount(node, at) {
  const joins = !at.phone ? 0 : at.marked ?? (at.joins || []).filter((item) => netmapMode(item.link, node.id)).length;
  return (node.online ? 0 : 1) + (at.idle ? 1 : 0) + joins + (at.hidden?.length || 0) + openHubUnplacedLines(node.id).length;
}

// A box whose number of note lines changed since its map was laid out: draw that map again, once for each change.
function netmapHubBoxCheck(box) {
  if (!box.netmapMap || box.dataset.shape === undefined) return;
  const shape = hubBoxShape(box);
  if (shape === box.dataset.shape || shape === box.dataset.asked) return;
  box.dataset.asked = shape;
  netmapDrawSoon(box.netmapMap);
}

// What of a box can change its height: its note lines, whether its schedule line shows (arakasi1/sm-elite#268), and
// whether it is slim (arakasi1/sm-elite#272). The redraw signature of a box on a map, and its sample's.
function hubBoxShape(box) {
  return `${Number(box.dataset.lines) || 0}${hubScheduleShape(box)}${box.dataset.form === "idle" ? "i" : ""}`;
}

// Fork feature (idle hubs on the one map, arakasi1/sm-elite#272): the form of a box placed at `at` on a map, which its
// sample is measured in: "idle" for a hub with nothing linked and no card in its band (at.slim, js/netmap-layout.js's
// netmapSlim), slim at any width, else its stats' (js/stats-fold.js).
function hubBoxForm(map, id, at) {
  return at.slim ? "idle" : statsForm(map, id, at);
}

// Show a box in its form's fold (js/stats-fold.js, arakasi1/sm-elite#215). An idle box has no stats to fold, so it is a
// wide one there.
function hubBoxFold(box, form) {
  statsFoldMark(box, form === "idle" ? "wide" : form);
}

// rail: the hub box, measured as netmap-cards.js measures a card. Its width is what its name and its widest row need; its
// height, at the rail's width in that form, with its note lines.
NETMAP_SAMPLES.rail = {
  build: (id, { controls }) => {
    const box = hubBox(id, { where: "map", controls });
    delete box.dataset.hubBox; // not a live box (hubBoxes)
    box.dataset.sampleOf = id;
    return box;
  },
  prepare: (sample, id, { form, noted }) => {
    sample.dataset.form = form === "folded" ? "phone" : form; // folded: js/stats-fold.js (arakasi1/sm-elite#215)
    hubBoxFold(sample, form);
    for (const value of sample.querySelectorAll(".hub-box-stats dd")) value.textContent = "0:00:00"; // the widest a figure gets today
    const note = sample.querySelector(".hub-box-note");
    note.replaceChildren(...Array.from({ length: Number(noted) || 0 }, () => Object.assign(document.createElement("span"), { className: "hub-box-line", textContent: "offline" })));
    note.hidden = !noted;
    sample.dataset.lines = Number(noted) || 0;
    paintHubSchedule(sample); // js/hub-schedule.js: its rows are one line each, so its words never change the height
    return hubBoxShape(sample);
  },
  shape: hubBoxShape,
};
