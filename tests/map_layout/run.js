// What test_map_layout.py runs. Reads { maps: [{ name, cards, nodes, stages }], shortened: [[points, by], ...] } and writes
// { maps: { name: checkLayouts's answer, with placesOf's as `places` }, shortened: [netmapShort's answers] }, both as JSON.

const { openScripts } = require("./page.js");

const { maps, shortened } = JSON.parse(require("fs").readFileSync(0, "utf8"));
const scripts = openScripts();
process.stdout.write(JSON.stringify({
  maps: Object.fromEntries(maps.map(({ name, cards, nodes, stages }) => [name, { ...scripts.checkLayouts(nodes, cards, stages), places: scripts.placesOf(nodes, cards, stages) }])),
  shortened: shortened.map(([points, by]) => scripts.netmapShort(points, by)),
}));
