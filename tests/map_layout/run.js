// What test_map_layout.py runs. Reads, and writes, as JSON:
//   { maps: [{ name, cards, nodes, stages }], branches: { name: [nodes, cards, stages] }, orders: { name: [nodes, cards, hub] }, shortened: [[points, by], ...] }
//   { maps: { name: checkLayouts's answer, with placesOf's as `places` }, branches: { name: checkLayouts's for `branches-three` }, orders: { name: bandOrder's }, shortened: [netmapShort's] }

const { openScripts } = require("./page.js");

const { maps, branches, orders, shortened } = JSON.parse(require("fs").readFileSync(0, "utf8"));
const scripts = openScripts();
process.stdout.write(JSON.stringify({
  maps: Object.fromEntries(maps.map(({ name, cards, nodes, stages }) => [name, { ...scripts.checkLayouts(nodes, cards, stages), places: scripts.placesOf(nodes, cards, stages) }])),
  branches: Object.fromEntries(Object.entries(branches).map(([name, asked]) => [name, scripts.checkLayouts(...asked, ["branches-three"])])),
  orders: Object.fromEntries(Object.entries(orders).map(([name, asked]) => [name, scripts.bandOrder("four-hubs", ...asked)])),
  shortened: shortened.map(([points, by]) => scripts.netmapShort(points, by)),
}));
