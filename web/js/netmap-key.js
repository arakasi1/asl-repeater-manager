// Fork feature (map while talking, arakasi1/sm-elite#261): on a map with cards (body.map-main, and the map-only page of a
// site with hubs) the key under the map lists only what that map draws right now: no "Keyed, delayed" without a keyed far
// node, no "Connecting" without one. A "Key" button before it shows every entry, the newer marks and the branch chip
// included, until it is pressed again; nothing is kept, so each page starts with the short key. It is not the page
// footer's Key (js/key.js), which explains the colors.
//
// What is drawn is read from the map's own elements after each draw (netmapAround), the classes the drawing gave them,
// so the key can't disagree with the map. As entries come and go the key keeps the tallest it has been at that width, with
// room for a key-up's entries from the start, so a key-up doesn't move what is under it, the next hub card's map
// included. The section map (no cards) keeps its key.
//
// Loaded after netmap-chips.js and before hub-tabs.js; uses netmap.js's and netmap-far.js's functions only when called.

// Each entry's state, and what on a map shows it. Samples of the cards, only measured, are never in it.
const NETMAP_KEY_SHOWS = {
  talker: ".talker",
  path: ".netmap-svg .wire.live:not(.none)",
  hears: ".hears",
  bus: ".netmap-svg .netmap-bus", // Fork feature (bus lines, arakasi1/sm-elite#274), and the next two
  send: ".netmap-svg .netmap-bus .wire.live:not(.hear)",
  hear: ".netmap-svg .wire.live.hear:not(.none)",
  listens: ".netmap-svg .listens",
  leads: ".netmap-svg .leads",
  connecting: ".connecting",
  node: ".netmap-svg .netmap-pill:not(.kind-app)",
  app: ".netmap-svg .netmap-pill.kind-app",
  chip: ".netmap-svg .netmap-more.chip",
  far: ".netmap-svg .netmap-far",
  "far-keyed": ".netmap-svg .netmap-far.delayed-keyed",
  "far-talker": ".netmap-svg .netmap-far.far-talker",
};

// The key of a map with cards: netmapKey's entries, with the branch chip's and the named far talker's among AllStarLink's
// under network_map = asl, behind the "Key" button. `item` is netmapKey's, which adds an entry. The button's name is the
// map's, apart from the page footer's Key.
function netmapKeyFits(key, item) {
  if (state.boot?.network_map === "asl") {
    const plate = (className, rx) => netmapSvg("rect", { x: 3, y: 1, width: 22, height: 12, rx, class: className });
    const chip = netmapSvg("g", { class: "key-chip" });
    chip.append(plate("plate", 6), netmapSvg("path", { class: "chip-arrow", d: "M10 4l3 3l-3 3" }));
    key.querySelector(".netmap-key-far")?.before(item("More beyond it: opens its branch", "chip", chip)); // first of AllStarLink's
    item("Keyed last, named on its link", "far-talker", plate("key-far-talker", 3));
  }
  key.querySelector('[data-shows="hears"]').after(...netmapBusKey(item)); // Fork feature (bus lines): js/netmap-bus.js
  netmapKeyFits.made = (netmapKeyFits.made || 0) + 1;
  key.id = `netmap-key-${netmapKeyFits.made}`;
  key.classList.add("fits");
  const box = netmapEl("div", "netmap-key-box");
  const all = netmapEl("button", "ghost netmap-key-all", "Key");
  all.type = "button";
  all.title = "Every entry of the map's key, or only what the map shows now";
  all.setAttribute("aria-label", "Map key");
  all.setAttribute("aria-expanded", "false");
  all.setAttribute("aria-controls", key.id);
  all.addEventListener("click", () => {
    all.setAttribute("aria-expanded", String(all.getAttribute("aria-expanded") !== "true"));
    netmapKeyPaint(box);
  });
  box.on = new Set();
  box.append(all, key);
  return box;
}

// After each draw of a map with cards: its key's entries for what it draws now.
function netmapKeyShown(map) {
  const box = map.panel.querySelector(".netmap-key-box");
  if (!box) return;
  const root = map.stage;
  const drawn = (selector) => [...root.querySelectorAll(selector)].some((element) => !element.closest("[data-sample], [data-sample-of]"));
  box.on = new Set(Object.keys(NETMAP_KEY_SHOWS).filter((shows) => drawn(NETMAP_KEY_SHOWS[shows])));
  if (box.width !== map.width || box.phone !== map.phone) { // a new width wraps it anew
    box.width = map.width;
    box.phone = map.phone;
    box.style.minHeight = "";
  }
  netmapKeyPaint(box);
}

// The entries that come and go with every key-up: the key keeps room for them from the start.
const NETMAP_KEY_TALK = ["talker", "path", "hears", "send", "hear"]; // send, hear: Fork feature (bus lines, #274)

// Every entry while the button is pressed, else what the map shows. Short, it keeps the tallest it has been, and room
// for a key-up's entries, measured with them in before they are taken out again (nothing is painted in between).
function netmapKeyPaint(box) {
  const all = box.querySelector(".netmap-key-all").getAttribute("aria-expanded") === "true";
  const entries = [...box.querySelectorAll(".netmap-key-item")];
  const show = (on) => entries.forEach((entry) => { entry.hidden = !all && !on.has(entry.dataset.shows); });
  if (!all && box.isConnected) {
    show(new Set([...box.on, ...NETMAP_KEY_TALK]));
    const height = box.getBoundingClientRect().height;
    if (height > (parseFloat(box.style.minHeight) || 0)) box.style.minHeight = `${height}px`;
  }
  show(box.on);
}
