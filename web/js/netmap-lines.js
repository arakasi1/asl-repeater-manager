// Fork feature (traffic lines, arakasi1/sm-elite#286): on a map with cards (body.map-main, and the map-only page of a site
// with hubs) every node has a line of its own to its hub, and no line ever carries audio both ways. A talker's line runs
// from whoever is talking to the hub that hears them, in the talking colors; a listeners' line runs from the hub out to
// who gets its audio, in the listeners' color, --hear-edge, which falls back to the theme's Network color (GLOSSARY.md).
// Color, width and arrowheads are css/netmap-lines.css's. The arrowheads say the way with reduced motion too.
//
// Fork feature (traffic lines, arakasi1/sm-elite#287): a hub's repeater and bridge cards, on its left, each have one
// straight line to it, halfway down the card: the card's `line` in js/netmap-layout.js, drawn in the card's own item, so
// it slides with it. It is one item in one place, whose state gives its color and direction: thin and gray at rest, the
// listeners' line while the card gets the hub's audio, the talker's while the card sends its own. A bridge kept out of the
// hub has no line. The hub's boxes and the phone's form still draw a bus (js/netmap-bus.js), which uses the shared parts
// here.
//
// Loaded after netmap-bus.js and before netmap.js; uses netmap.js's and netmap-spine.js's functions only when called.

const NETMAP_LINE = {
  clear: 4, // from the end of a line, or its arrowhead's tip, to the card it points at
  head: { long: 8, wide: 10 }, // the arrowhead into a card
};

// Which ways the audio goes along a line: `inward`, one of those beyond it sends to the hub; `outward`, one of those it
// carries the hub's audio out to (`hearing`, where that isn't `beyond`) gets it.
function netmapLineSides({ hub, beyond, hearing = beyond }, { audio }) {
  return { inward: beyond.some((id) => audio.has(`${id}>${hub}`)), outward: hearing.some((id) => audio.has(`${hub}>${id}`)) };
}

// An arrowhead's shape, pointing at the start of the straight piece [[ax, ay], [bx, by]], its tip `clear` short of it.
function netmapLineHead([[ax, ay], [bx, by]], { clear, long, wide }) {
  const length = Math.hypot(bx - ax, by - ay);
  const [ux, uy] = [(bx - ax) / length, (by - ay) / length];
  const point = (along, aside) => `${ax + ux * along - uy * aside} ${ay + uy * along + ux * aside}`;
  return `M${point(clear + long, wide / 2)}L${point(clear, 0)}L${point(clear + long, -wide / 2)}z`;
}

// A card's line to its hub, in the card's item. A listen-only link has an arrowhead at the end that listens, at rest too:
// at the card's end it is the one the listeners' line has there, so a line never has two.
function netmapDrawCardTraffic(element, id, at, live) {
  const wire = element.querySelector(":scope > .wire");
  const { inward, outward } = netmapLineSides({ hub: at.band, beyond: [id] }, live);
  const flow = inward ? "in" : outward ? "out" : "";
  const listener = at.link?.mode === "monitor" ? at.link.listener || "" : "";
  const pointed = flow === "out" || (listener === id && !flow);
  const { clear, head } = NETMAP_LINE;
  const [[x, y], hub] = at.line;
  // Under an arrowhead the line stops inside its base, or it would show round the tip.
  const line = [[x + clear + (pointed ? head.long - 1 : 0), y], hub];
  netmapWire(live.map, element, at, line, { link: listener === id ? null : at.link, flow });
  wire.classList.add("card-line");
  wire.classList.toggle("hear", flow === "out");
  wire.classList.toggle("pointed", pointed);
  let tip = wire.querySelector(":scope > .line-in");
  if (!tip) {
    tip = netmapSvg("path", { class: "line-in" });
    wire.append(tip);
  }
  tip.setAttribute("d", netmapLineHead([[x - at.x, y - at.y], [hub[0] - at.x, y - at.y]], { clear, ...head }));
  // A talker's line has its arrowhead halfway, over its dashes, where a listen-only link's at the hub doesn't say the way. A
  // listeners' line has the one into the card.
  const way = line.map(([px, py]) => [px - at.x, py - at.y]);
  netmapSpineArrow(wire, way, flow === "in" && !listener ? "in" : "", NETMAP_SPINE.arrow);
}
