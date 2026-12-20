// Fork feature (map while talking, arakasi1/sm-elite#254): who is keyed beyond the node a hub dialed out to. With
// network_map = asl the server names, on a hub's Linked link (`far_talker`), the far node AllStarLink's stats show keyed
// in the first level beyond it: the last of them to key up, its description and how many are keyed. On a map with
// cards (the same maps as js/netmap-dialed.js) that link's pill gets a second line, "via 1950 N0NET · delayed", or
// "… and 1 more · delayed" with several. The link stays the talker: the far node's flag is a minute or more old.
//
// The line takes NETMAP_VIA.height more than the pill would have: the pill alone grows (netmapPlaceDialed), and a box
// holding such a pill has every row that much taller (netmapPlaceVia), as a box's rows are all one height. The pill's
// words go up to make room, its timer stays where it was, and only the callsign is ever cut.
//
// Loaded after netmap-dialed.js and before netmap.js; uses their functions only when called. The layout half changes
// neither the page nor netmapState, and reads only what netmap-layout.js's does.

const NETMAP_VIA = { height: 14, base: 6 }; // the room the line takes, and its baseline above the pill's bottom

// ---- Layout ----

// Whether a station's pill gets the line: on a map with cards (`size.railBounds`), where its link names a far talker.
function netmapViaOn({ link }, size) {
  return Boolean(size.railBounds && link.far_talker);
}

// A box placed as netmapPlaceBox places it, with each row taller where a pill in it gets the line.
function netmapPlaceVia(out, spec, size) {
  const shape = spec.shape || NETMAP_PILL;
  if (!spec.list.some((station) => netmapViaOn(station, size))) return netmapPlaceBox(out, spec, size);
  const box = netmapPlaceBox(out, { ...spec, shape: { ...shape, height: shape.height + NETMAP_VIA.height } }, size);
  for (const key of box.pills) {
    const pill = out.pills.get(key);
    pill.via = Boolean(pill.link.far_talker);
  }
  return box;
}

// ---- Drawing ----

// " and 2 more" after the name, for the others keyed beyond it; "" when it is the only one.
function netmapViaMore(talker) {
  return talker.count > 1 ? ` and ${talker.count - 1} more` : "";
}

// The line's words as [number, callsign, after], or null for a link that names no far talker.
function netmapViaParts(link) {
  const talker = link?.far_talker;
  if (!talker) return null;
  return [talker.id, outsideName(talker.id, talker.desc || "")[1] || "", `${netmapViaMore(talker)} · delayed`];
}

// The line's text with the number, the callsign or both.
function netmapViaText([number, call, after]) {
  return `via ${[number, call].filter(Boolean).join(" ")}${after}`;
}

// The width the line needs, on the maps that draw it: 0 elsewhere.
function netmapViaWidth(link) {
  const parts = netmapCardsPage() ? netmapViaParts(link) : null;
  return parts ? netmapWidth("via", netmapViaText(parts)) : 0;
}

// The line in a pill `width` wide with `room` kept at its right end (a "+N"). Where it doesn't fit, the number goes
// first, as in a talker's pill (js/netmap-timer.js), then the callsign is cut: "· delayed" always shows.
function netmapViaLine(link, width, height, room) {
  const [number, call, after] = netmapViaParts(link);
  const free = width - 2 * NETMAP_FACE.pill - room;
  let text = netmapViaText([number, call, after]);
  if (call && netmapWidth("via", text) > free) {
    const shown = netmapFit("via", call, Math.max(free - netmapWidth("via", netmapViaText(["", "", after])), 0));
    text = netmapViaText(["", shown, after]);
  }
  return netmapText("via", text, NETMAP_FACE.pill, height - NETMAP_VIA.base);
}

// What a screen reader hears of it, among the pill's facts.
function netmapViaSaid(link) {
  const talker = link.far_talker;
  const name = [talker.id, outsideName(talker.id, talker.desc || "")[1]].filter(Boolean).join(" ");
  return `keyed beyond it: ${name}${netmapViaMore(talker)}, by AllStarLink's stats, delayed`;
}
