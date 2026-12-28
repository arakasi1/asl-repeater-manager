// What test_map_layout.py runs. Reads { maps: [{ name, cards, nodes, stages }], shortened: [[points, by], ...] } and writes
// { maps: { name: checkLayouts's answer }, shortened: [netmapShort's answers] }, both as JSON.

const { openPage } = require("./page.js");

const { maps, shortened } = JSON.parse(require("fs").readFileSync(0, "utf8"));
const pages = maps.map((map) => ({ ...map, page: openPage(map.nodes, map.cards) }));
process.stdout.write(JSON.stringify({
  maps: Object.fromEntries(pages.map(({ name, cards, nodes, stages, page }) => [name, page.checkLayouts(nodes, cards, stages)])),
  shortened: shortened.map(([points, by]) => pages[0].page.netmapShort(points, by)),
}));
