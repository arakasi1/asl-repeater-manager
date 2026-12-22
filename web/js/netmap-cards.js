// Fork feature (full repeater cards on the map, arakasi1/sm-elite#209): on a site with hubs and the map on, each
// repeater on a hub's map is its full card (js/repeater-card.js), an HTML element laid over the map's stage at the place
// the layout gives it, as a crowded box's scrolling pills already are (js/netmap-crowd.js). The map stays an SVG worked
// out without reading the page: the layout gets each card's size from the size functions here, which measure a hidden
// sample of it, and draws the card's line, its talker's glow and its selection ring in the SVG under it, in the
// "node <id>" item, as before. Everything else on the map is drawn as it was.
//
// This file owns the overlay: one layer per map that opts in (netmapCreate's `cards`), before the SVG, so the Tab key
// reaches a band's cards before its rail and pills. netmapPlaceOverlay places, sizes, orders and prunes what is in it,
// by key as map.items is ("node 1990"), after each draw. It is written for more than one kind: the hub box of
// arakasi1/sm-elite#211 goes in the same layer, after its band's cards (netmapOverlayEntries), measured the same way
// (netmapMeasure). A card is built once per map and painted in place, never rebuilt: what a snapshot says comes from
// renderTile (paintRepeaterCard), what the map knows (the note, the outline, the selection) from each draw here.
//
// Sizes. A card's width is the widest any of the site's repeaters needs, between NETMAP_HTML_CARD's bounds, as the SVG
// card's was; its height is a sample's at that width in that form. Only the labels, the form, the note line, the
// Unanswered figure and the words of its schedule line (js/hub-schedule.js, arakasi1/sm-elite#284) change it, never a
// key-up: those are the measure's key, and a card that gains or loses one has its map drawn again (netmapCardCheck).
// Measured sizes are kept until the fonts, the theme or Touch change.
//
// The details box (js/netmap-details.js) treats a card as the node: hover or click it, but not its buttons, menus, health
// dot or question (netmapControl). netmapKeyOf, netmapTarget, netmapFrame and netmapRing find what it and netmapReveal
// used to find in map.items.
//
// The page's columns: on these sites (body.map-main) Last heard narrows first, then goes below the maps at
// PAGE_COLUMNS_AT, before any map has to stack (css/netmap-cards.css). pageColumns() says whether it is beside them.
//
// Loaded after netmap.js and before app.js; uses its functions, network.js's, repeater-card.js's and hub-tabs.js's only
// when called.

const NETMAP_HTML_CARD = { min: 240, max: 290 }; // the cards' column, as NETMAP_CARD is the SVG card's
// Fork feature (traffic lines, arakasi1/sm-elite#290): a repeater's card narrower than this in the phone's form, as beside
// the lines of a 360 px phone (js/netmap-spine.js), hasn't room for its words, so it is `snug` (netmapCardSnug).
const NETMAP_SNUG = 272;
const NETMAP_HUB_BOX = { min: 190, max: 212 }; // the hub boxes' column, as NETMAP_RAIL is the SVG rail's (arakasi1/sm-elite#211)
// Fork feature (map while talking, arakasi1/sm-elite#257): the line between two columns, as NETMAP_WIRE is the SVG map's,
// long enough for its moving dashes to show which way the audio goes. Changing it moves PAGE_COLUMNS_AT, and the numbers
// in css/netmap-cards.css with it.
const NETMAP_HTML_WIRE = 64;
const PAGE_COLUMNS_AT = 1121 + 2 * NETMAP_HTML_WIRE; // the narrowest window with Last heard beside the maps on these sites (1249): css/netmap-cards.css
const netmapMeasured = new Map(); // the sizes measured, by what they depend on

function netmapCardsWire() {
  document.body.classList.toggle("map-main", hubTabsOn()); // js/hub-tabs.js
  if (!hubTabsOn() && !netmapOnlyCards()) return; // Fork feature (a slimmer panel): the map-only page's cards, js/netmap-only.js
  document.body.classList.add("map-cards"); // Fork feature (map while talking, arakasi1/sm-elite#255): css/netmap-talk.css
  // A font that arrives, a theme or Touch changes every card's size, and no message may come to draw them again.
  const again = () => {
    netmapMeasured.clear();
    netmapDrawAll(true);
  };
  document.fonts?.addEventListener?.("loadingdone", again);
  let seen = "";
  const look = () => {
    const now = `${document.documentElement.getAttribute("style")}|${document.documentElement.className}|${document.body.classList.contains("touch")}`;
    if (now !== seen && seen) requestAnimationFrame(again);
    seen = now;
  };
  look();
  const watch = new MutationObserver(look);
  watch.observe(document.documentElement, { attributes: true, attributeFilter: ["style", "class", "data-theme"] });
  watch.observe(document.body, { attributes: true, attributeFilter: ["class"] });
}

// Whether Last heard has a column of its own beside the maps (or the node cards), rather than below them.
function pageColumns() {
  const wide = document.body.classList.contains("map-main") ? PAGE_COLUMNS_AT : 981;
  return matchMedia(`(min-width: ${wide}px)`).matches;
}

// ---- The overlay ----

function netmapOverlay(map) {
  if (!map.overlay) {
    const layer = netmapEl("div", "netmap-cards");
    layer.setAttribute("role", "group");
    layer.setAttribute("aria-label", "Repeaters");
    const samples = netmapEl("div", "netmap-samples");
    samples.setAttribute("aria-hidden", "true");
    samples.inert = true;
    layer.append(samples);
    map.stage.prepend(layer);
    map.stage.classList.add("has-cards");
    map.stage.addEventListener("keydown", (event) => netmapTabStep(map, event));
    map.overlay = { layer, samples, items: new Map(), soon: 0 };
  }
  return map.overlay;
}

// What the overlay holds after a draw, in the order Tab reaches it: each band's cards, top to bottom, then its hub's box
// (js/hub-box.js, arakasi1/sm-elite#211). An entry: its key, its place `at`, the key of its sample (netmapMeasure), and how
// to make and to paint its element.
function netmapOverlayEntries(map, layout, live) {
  const entries = [];
  for (const band of layout.bands) {
    for (const [id, at] of layout.cards) {
      if (at.band !== band.id) continue;
      const kind = netmapCardKind(id); // Fork feature (bridges, arakasi1/sm-elite#223): js/bridge-card.js
      entries.push({
        key: `node ${id}`, at, sample: netmapSampleKey(kind, id, statsForm(map, id, at), map.controls), // js/stats-fold.js (arakasi1/sm-elite#215)
        make: () => netmapCardMake(map, id),
        paint: (element) => (kind === "bridge" ? netmapBridgePaint : netmapCardPaint)(element, live.nodes.get(id), at, live),
      });
    }
    const rail = layout.rails.get(band.id);
    if (rail && netmapBoxed(band.id)) {
      entries.push({
        key: `node ${band.id}`, at: rail, sample: netmapSampleKey("rail", band.id, hubBoxForm(map, band.id, rail), map.controls), // js/hub-box.js
        make: () => netmapHubBoxMake(map, band.id), paint: (element) => netmapHubBoxPaint(element, live.nodes.get(band.id), rail, live),
      });
    }
  }
  return entries;
}

// Whether a node on a map with an overlay is an HTML element there: a repeater's card, or a hub's box. A node with no
// role keeps its SVG rail. Fork feature (bridges, arakasi1/sm-elite#223): a bridge's card too.
function netmapBoxed(id) {
  return ["repeater", "hub", "bridge"].includes(networkRole(id));
}

// The sample kind of a node the layout places as a card: a bridge's own (js/bridge-card.js), or a repeater's.
function netmapCardKind(id) {
  return networkRole(id) === "bridge" ? "bridge" : "card";
}

// After each draw of a map with cards: every element in its place and at its size, in order, and those gone removed.
// New ones are placed before they are on the page, so they don't slide in from its corner.
function netmapPlaceOverlay(map, layout, live) {
  const overlay = map.overlay;
  if (!overlay) return;
  const entries = netmapOverlayEntries(map, layout, live);
  const keep = new Set(entries.map(({ key }) => key));
  for (const [key, element] of overlay.items) {
    if (keep.has(key)) continue;
    netmapOverlayDrop(element);
    overlay.items.delete(key);
  }
  const fresh = entries.filter(({ key, make }) => !overlay.items.has(key) && overlay.items.set(key, make()));
  const place = ({ key, at }) => {
    const element = overlay.items.get(key);
    element.dataset.band = at.band;
    netmapMove(element, at);
    Object.assign(element.style, { width: `${at.width}px`, height: `${at.height}px` });
  };
  fresh.forEach(place);
  netmapOrder(overlay.layer, netmapOverlayHeads(map, layout).flatMap(([band, head]) => [
    head, ...entries.filter(({ at }) => at.band === band).map(({ key }) => overlay.items.get(key)),
  ]));
  entries.filter((entry) => !fresh.includes(entry)).forEach(place);
  for (const { key, sample: measured, paint } of entries) {
    const element = overlay.items.get(key);
    // The shape the layout measured: the sample's, as its last measure left it.
    const sample = overlay.samples.querySelector(`:scope > [data-sample="${CSS.escape(measured)}"]`);
    if (sample) element.dataset.shape = NETMAP_SAMPLES[measured.split("|")[0]].shape(sample);
    paint(element);
  }
  statsFoldDrawn(map, layout); // Fork feature (stats fold on phones, arakasi1/sm-elite#215): js/stats-fold.js
}

// Fork feature (one Network map, arakasi1/sm-elite#271): before each band's cards and box, a heading out of sight that
// names its hub, so a screen reader can go through the map hub by hub, as it went card by card. Kept by band, never in
// the Tab order (it has no data-band). Returns each band's id and heading, in the layout's order.
function netmapOverlayHeads(map, layout) {
  const heads = map.overlay.heads || (map.overlay.heads = new Map());
  const out = layout.bands.map(({ id }) => {
    let head = heads.get(id);
    if (!head) {
      head = netmapEl("h3", "visually-hidden netmap-band-head");
      heads.set(id, head);
    }
    const name = id ? nodeName(id) : netmapLooseName(map); // js/netmap.js
    if (head.textContent !== name) head.textContent = name;
    return [id, head];
  });
  netmapPrune(heads, new Set(layout.bands.map(({ id }) => id))); // js/netmap.js
  return out;
}

// An element leaving the map: a question still open in it is answered Cancel, so its verb doesn't wait for ever.
function netmapOverlayDrop(element) {
  element.querySelector(".verb-ask")?.dispatchEvent(new Event("cancel"));
  element.remove();
}

// Draw a map again on the next frame, once however often it is asked.
function netmapDrawSoon(map) {
  if (!map?.overlay || map.overlay.soon) return;
  map.overlay.soon = requestAnimationFrame(() => {
    map.overlay.soon = 0;
    netmapDraw(map);
  });
}

// The Tab key goes band by band, as the page reads: a band's cards with their controls, its rail, its boxes' pills, then
// the next band. The layer is before the whole SVG, so by itself it would go through every band's cards first. Where the
// details box is kept open on a node, its own Tab (js/netmap-details.js) goes first.
function netmapTabStep(map, event) {
  if (event.key !== "Tab" || event.altKey || event.ctrlKey || event.metaKey || event.defaultPrevented) return;
  const active = document.activeElement;
  if (netmapDetails.kept && netmapDetails.element === active) return;
  const order = netmapTabOrder(map);
  const at = order.indexOf(active);
  if (at < 0) return;
  const next = order[at + (event.shiftKey ? -1 : 1)];
  if (next) {
    event.preventDefault();
    next.focus();
  } else if (!event.shiftKey) {
    // Past the end the browser goes on from the stage's last stop, out of the map, and not into a crowded box of an
    // earlier band, which comes after the SVG on the page. Backwards, the first card is the stage's first stop already.
    netmapTabbable(map.stage).at(-1)?.focus({ preventScroll: true });
  }
}

// What the Tab key stops at in an element, in the page's order. What a closed menu holds isn't drawn, but can still have
// a box; the measuring samples are inert.
function netmapTabbable(element) {
  const shown = (item) => item.getClientRects().length > 0 && !item.closest("details:not([open]) > :not(summary), [inert]");
  return [...element.querySelectorAll('a[href], button:not(:disabled), summary, input, select, [tabindex="0"]')].filter(shown);
}

function netmapTabOrder(map) {
  const layout = map.drawn?.layout;
  if (!layout) return [];
  const within = netmapTabbable;
  const order = [];
  for (const { id } of layout.bands) {
    for (const element of map.overlay.layer.children) {
      if (element.dataset.band === id) order.push(element, ...within(element));
    }
    const group = map.bands.get(id);
    if (group) order.push(...within(group));
    for (const [key, crowd] of map.crowds) if (layout.boxes.get(key)?.band === id) order.push(...within(crowd));
  }
  return order;
}

// ---- A repeater's card on the map ----

// The SVG item of a repeater with a card over it: its line, glow and selection ring only, kept from screen readers and
// the Tab key, which have the card.
function netmapUnderCard(map, key, element) {
  element.setAttribute("aria-hidden", "true");
  map.items.set(key, element);
  return element;
}

function netmapCardMake(map, id) {
  // Fork feature (bridges, arakasi1/sm-elite#223): a bridge's own card.
  const card = (netmapCardKind(id) === "bridge" ? bridgeCard : repeaterCard)(id, { where: "map", controls: map.controls });
  card.classList.add("netmap-node");
  card.dataset.id = id;
  card.tabIndex = 0;
  card.setAttribute("role", "group");
  card.netmapMap = map;
  // A click or Enter on the card keeps its details open; one on a control in it is the control's.
  card.addEventListener("click", (event) => {
    if (!netmapControl(event.target)) netmapDetailsKeep(map, card); // js/netmap-details.js
  });
  card.addEventListener("keydown", (event) => {
    if (event.target !== card || (event.key !== "Enter" && event.key !== " ")) return;
    event.preventDefault();
    netmapDetailsKeep(map, card);
  });
  return card;
}

// Fork feature (traffic lines, arakasi1/sm-elite#290): a card of this `width` in the phone's form, or with 0 in any other:
// a snug one has its number at the start of the meter's row, where a number of any length fits beside the lamps' longest
// words, and a tighter top with its tag always whole (css/netmap-cards.css). Its height and buttons stay as they were.
function netmapCardSnug(card, width) {
  const snug = width > 0 && width < NETMAP_SNUG;
  if (card.hasAttribute("data-snug") === snug) return;
  card.toggleAttribute("data-snug", snug);
  const number = card.querySelector(".tile-number");
  if (snug) card.querySelector(".rcard-meter").prepend(number);
  else card.querySelector(".lamps > .lamp-tx").after(number);
}

// What a draw says about a card: the snapshot's, or the map's for one this page doesn't follow, then what only the map
// knows. "Talking" is its own receiver keyed, from the same place as its lamps.
function netmapCardPaint(card, node, at, live) {
  const id = node.id;
  card.netmapAt = at;
  card.netmapLive = live;
  const watched = repeaterWatched(id);
  if (watched) paintRepeaterCard(card, state.nodes.get(id));
  else paintRepeaterUnwatched(card, node);
  statsFoldMark(card, statsForm(live.map, id, at)); // js/stats-fold.js (arakasi1/sm-elite#215)
  netmapCardSnug(card, at.phone ? at.width : 0);
  const keyed = watched ? card.querySelector(".lamp-rx").classList.contains("on") : live.talkers.get(id) === "rf";
  paintRepeaterTalking(card, keyed, node.tx || null);
  const talking = live.talkers.has(id);
  card.classList.toggle("talker", talking);
  card.classList.toggle("own-rf", live.talkers.get(id) === "rf"); // the tower's arcs pulse, as on the SVG card
  card.classList.toggle("hears", !talking && live.hearing.has(id));
  card.classList.toggle("selected", id === live.map.selected);
  card.classList.toggle("connecting", at.link?.mode === "connecting");
  const under = live.map.items.get(`node ${id}`);
  const label = under?.getAttribute("aria-label");
  if (label) card.setAttribute("aria-label", label);
}

// The note line: links the map has no line for, the counts of the boxes the chips hide (a talker's callsign in its own
// color), offline with its error, and an outside link's ISP. Its parts, or none.
function netmapCardNoteParts(id, at, live) {
  const parts = [];
  let warn = false;
  if (at?.also?.length) {
    const links = at.also.map((other) => netmapAlso(at.band, other)); // js/netmap.js
    warn = links.some((item) => item.warn);
    parts.push(`${warn ? "⚠ " : ""}${links.map((item) => item.said).join(", ")}`);
  }
  if (at?.hidden?.length) {
    for (const count of live ? netmapCounts(at.hidden, live) : at.hidden) {
      parts.push(count.keyed ? Object.assign(document.createElement("span"), { className: "keyed", textContent: count.text }) : count.text || "");
    }
  }
  const snap = repeaterWatched(id) ? state.nodes.get(String(id)) : null;
  const online = snap ? snap.online : live?.nodes.get(id)?.online ?? netmapState.data?.nodes?.find((node) => node.id === id)?.online ?? true;
  if (!online) parts.push(snap?.error || "offline");
  const isp = snap ? tileIspParts(snap).filter((part) => typeof part !== "string") : []; // js/isp.js
  return { parts, isp, warn };
}

function netmapCardNoted(id, at) {
  const { parts, isp } = netmapCardNoteParts(id, at, null);
  return parts.length + isp.length > 0;
}

function netmapCardNote(card) {
  const note = card.querySelector(".rcard-note");
  if (!note) return;
  const id = repeaterCardId(card);
  const { parts, isp, warn } = netmapCardNoteParts(id, card.netmapAt, card.netmapLive);
  if (card.dataset.where === "alone") parts.unshift(...[standaloneNote(id)].filter(Boolean)); // js/repeater-sections.js
  note.replaceChildren(...parts.flatMap((part, index) => (index ? [" · ", part] : [part])), ...isp.flatMap((part) => [" ", part]));
  note.hidden = !note.childNodes.length;
  note.classList.toggle("warn", warn);
  note.title = note.textContent;
  netmapCardCheck(card);
}

// A card whose note line or Unanswered figure came or went, or whose schedule line's words changed, since its map was
// laid out: draw that map again.
function netmapCardCheck(card) {
  if (!card.netmapMap || card.dataset.shape === undefined) return;
  const shape = netmapCardShape(card);
  // Once for each change: a sample that can't agree with its card mustn't draw the map every frame.
  if (shape === card.dataset.shape || shape === card.dataset.asked) return;
  card.dataset.asked = shape;
  netmapDrawSoon(card.netmapMap);
}

function netmapCardShape(card) {
  const note = card.querySelector(".rcard-note");
  const unanswered = card.querySelector('[data-figure="unanswered"]');
  return `${note.hidden ? 0 : 1}${unanswered.hidden ? 0 : 1}${cardScheduleShape(card)}`; // js/hub-schedule.js (arakasi1/sm-elite#284)
}

// Whether an event's target is one of a card's own controls, which never open the details. One that its own click took
// off the page (an inline question's Yes or Cancel) was one too, though it no longer has a card around it to tell
// (Fork fix, arakasi1/sm-elite#241).
function netmapControl(target) {
  if (target?.nodeType === Node.ELEMENT_NODE && !target.isConnected) return true;
  return Boolean(target?.closest?.(":is(.rcard, .bcard, .hub-box) :is(button, summary, details, a, input, select, .tile-actions, .verb-slot, .menu-panel)"));
}

// ---- For the details box and netmapReveal ----

// The key of an element on the map: an item's or an overlay element's.
function netmapKeyOf(map, element) {
  for (const store of [map.overlay?.items, map.items]) {
    const found = store && [...store].find(([, item]) => item === element);
    if (found) return found[0];
  }
  return undefined;
}

// The element that stands for a key: the card over an item, where it has one.
function netmapTarget(map, key) {
  return map.overlay?.items.get(key) || map.items.get(key);
}

// What to measure an element's place by: a card or a hub box itself, or an SVG item's plate.
function netmapFrame(element) {
  return element.matches(".rcard, .bcard, .hub-box") ? element : element.querySelector(":scope > .plate");
}

// The selection ring of an element: a card's or a hub box's is in the SVG item under it.
function netmapRing(map, element) {
  const item = element.matches(".rcard, .bcard, .hub-box") ? map.items.get(netmapKeyOf(map, element)) : element;
  return item?.querySelector(":scope > .ring") || null;
}

// ---- Measuring ----

// The size functions for netmapLayout on a map with cards (netmapSize adds them).
function netmapCardSizes(map, base) {
  const { samples, layer } = netmapOverlay(map);
  const look = `${getComputedStyle(layer).font}|${document.body.classList.contains("touch")}`;
  const { controls } = map; // Fork feature (a slimmer panel, arakasi1/sm-elite#212): the map-only page's have none
  return {
    cardBounds: NETMAP_HTML_CARD,
    wire: NETMAP_HTML_WIRE, // Fork feature (map while talking, arakasi1/sm-elite#257)
    // Fork feature (bridges, arakasi1/sm-elite#223): a bridge's card is measured from a sample of its own.
    card: (node) => netmapMeasure(samples, look, netmapCardKind(node.id), node.id, { form: "wide", controls }).width,
    // Fork feature (stats fold on phones, arakasi1/sm-elite#215): a folded card or box is a form of its own (js/stats-fold.js).
    cardHeight: (node, at) => netmapMeasure(samples, look, netmapCardKind(node.id), node.id, { form: statsForm(map, node.id, at), width: at.width, noted: netmapCardNoted(node.id, at), controls }).height,
    // Fork feature (stats and buttons in the hub box, arakasi1/sm-elite#211): a hub's rail is its box (js/hub-box.js).
    // A node with no role keeps the SVG rail's sizes (railHeight 0).
    railBounds: NETMAP_HUB_BOX,
    rail: (node) => (networkRole(node.id) === "hub" ? netmapMeasure(samples, look, "rail", node.id, { form: "wide", controls }).width : base.rail(node)),
    railHeight: (node, at) => (networkRole(node.id) !== "hub" ? 0
      : netmapMeasure(samples, look, "rail", node.id, { form: hubBoxForm(map, node.id, at), width: at.width, noted: netmapHubBoxCount(node, at), controls }).height),
  };
}

// One kind's size, from a hidden sample of it: built by the same function as the real one, so it can't differ. With no
// width, the width its words need on one line; with one, its height at that width. A kind other than "card" (#211's
// hub box) adds its own to NETMAP_SAMPLES: build(id, { controls }), prepare(sample, id, options), which sets the sample
// up as the real one will be and returns its shape, and shape(element), what of it can change its size. controls: whether
// the real one has its buttons, as on every map but the map-only page's.
function netmapMeasure(host, look, kind, id, { form, width = 0, noted = false, controls = true }) {
  const { build, prepare } = NETMAP_SAMPLES[kind];
  const key = netmapSampleKey(kind, id, form, controls);
  let sample = host.querySelector(`:scope > [data-sample="${CSS.escape(key)}"]`);
  if (!sample) {
    sample = build(id, { controls });
    sample.dataset.sample = key;
    host.append(sample);
  }
  const shape = prepare(sample, id, { form, width, noted });
  const cached = `${key}|${width}|${shape}|${look}`;
  if (!netmapMeasured.has(cached)) {
    sample.style.width = width ? `${width}px` : "max-content";
    const box = sample.getBoundingClientRect();
    netmapMeasured.set(cached, { width: Math.ceil(box.width), height: Math.ceil(box.height) });
  }
  return netmapMeasured.get(cached);
}

// The key of a sample, and of what is measured from it: a real element finds its sample by it.
function netmapSampleKey(kind, id, form, controls) {
  return `${kind}|${id}|${form}${controls ? "" : "|bare"}`;
}

// card: a repeater's. For its width the longest TX reason, the ⚠ and the health dot show, so neither moves anything
// when it comes; for its height, the note line, the Unanswered figure and the schedule line as the real card will have them.
const NETMAP_SAMPLES = {
  card: {
    build: (id, { controls }) => {
      const card = repeaterCard(id, { where: "map", controls });
      delete card.dataset.card; // no snapshot, meter or count is for it (repeaterCards)
      card.dataset.sampleOf = id;
      return card;
    },
    prepare: (sample, id, { form, width, noted }) => {
      sample.dataset.form = form;
      statsFoldMark(sample, form); // js/stats-fold.js (arakasi1/sm-elite#215)
      netmapCardSnug(sample, form === "wide" ? 0 : width);
      for (const part of sample.querySelectorAll(".schedule-flag, .health-dot-menu")) part.hidden = false;
      const longest = Object.values(TX_REASON).reduce((a, b) => (b.length > a.length ? b : a));
      sample.querySelector(".lamp-tx .reason").textContent = width ? "" : longest;
      const note = sample.querySelector(".rcard-note");
      note.textContent = noted ? "offline" : "";
      note.hidden = !noted || !width;
      paintTileCounts(sample);
      // Unanswered makes a card taller, not wider: the column keeps its width when it comes.
      if (!width) for (const part of sample.querySelectorAll('[data-label="unanswered"], [data-figure="unanswered"]')) part.hidden = true;
      paintCardSchedule(sample); // js/hub-schedule.js (arakasi1/sm-elite#284): its words wrap, so they are measured as the card's are
      return netmapCardShape(sample);
    },
    shape: netmapCardShape,
  },
};
