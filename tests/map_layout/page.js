// The network map's scripts in plain node, for test_map_layout.py, with the map check's states and rules and check.js. What
// the layout and the sizes read of the rest of the page is stubbed in `stubs`, and nowhere else: with all of it passed in as
// arguments (#328) that function goes.

const fs = require("fs");
const path = require("path");
const vm = require("vm");

const REPO = path.join(__dirname, "..", "..");

// The map's scripts in the page's order. Loading these only defines functions and constants; the three left out also look
// at the address or listen to the page, and the layout has nothing from them.
const INDEX = fs.readFileSync(path.join(REPO, "web", "index.html"), "utf8");
const SCRIPTS = [
  ...INDEX.match(/js\/netmap[\w-]*\.js/g).filter((name) => !/-(only|watch|details)\.js$/.test(name)).map((name) => `web/${name}`),
  "tools/map-check/states.js", "tools/map-check/message.js", "tools/map-check/rules.js",
  "tests/map_layout/drawing.js", "tests/map_layout/check.js",
];

// How wide a character is in each of the map's fonts: about its average in the default theme.
const CHARACTER = {
  name: 7, number: 6.9, note: 5.3, tag: 6.9, call: 8, app: 6, title: 6.4, count: 6.6, "tx-text": 6.2,
  "far-number": 6.3, "far-call": 6.7, "far-title": 6.1, via: 4.9,
};

// The page as the layout sees it: a site with these `nodes`, whose maps have `cards` or not.
function stubs(nodes, cards) {
  const find = (id) => nodes.find((node) => node.id === String(id));
  const boot = {};
  const context = { measureText(text) { return { width: CHARACTER[this.font.trim()] * text.length }; } };
  return {
    // js/app.js's and js/network.js's
    state: { boot },
    networkNode: find,
    networkRole: (id) => find(id)?.role || "",
    nodeLabel: (id) => find(id)?.label || "",
    nodeTag: (id) => find(id)?.operator || "",
    endsInNumber: () => false,
    outsideName: (id, desc) => (/^\d+$/.test(id) ? [id, desc.split(" ")[0]] : [id, "app"]),
    // js/hub-tabs.js's, js/netmap-only.js's and js/bridge-card.js's
    hubTabsOn: () => cards,
    netmapOnlyCards: () => false,
    bridgeOutOf: () => "",
    // For check.js: whether the site asks AllStarLink, which decides if pills keep room for a +N.
    asksAllStarLink: (on) => { boot.network_map = on ? "asl" : "local"; },
    // What netmapSizes measures text with. An element of its probe is only the name of its font here, and `probed` for
    // check.js the map that has it.
    probed: (fonts) => ({ stage: { querySelector: () => ({ children: fonts }) } }),
    getComputedStyle: (font) => ({ fontStyle: "", fontWeight: "", fontSize: font, fontFamily: "" }),
    document: { createElement: () => ({ getContext: () => context }) },
  };
}

// The global scope of all of it.
function openPage(nodes, cards) {
  const page = vm.createContext(stubs(nodes, cards));
  for (const name of SCRIPTS) vm.runInContext(fs.readFileSync(path.join(REPO, name), "utf8"), page, { filename: name });
  return page;
}

module.exports = { openPage };
