// The network map's scripts in plain node, for test_map_layout.py, with the map check's states and rules and check.js. There
// is no page here and nothing in its place: whatever the layout or its sizes read of one, instead of an argument, is an error.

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

// What the maps on a page share is in one of these scripts, so it is there to be read here too.
const LOCK = `for (const key of Object.keys(netmapState)) {
  Object.defineProperty(netmapState, key, { get() { throw new Error(\`the layout reads netmapState.\${key}\`); } });
}`;

// The global scope of all of it.
function openScripts() {
  const scope = vm.createContext({});
  for (const name of SCRIPTS) vm.runInContext(fs.readFileSync(path.join(REPO, name), "utf8"), scope, { filename: name });
  vm.runInContext(LOCK, scope);
  return scope;
}

module.exports = { openScripts };
