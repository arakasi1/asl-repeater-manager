// Fork feature (map while talking, arakasi1/sm-elite#260): on a phone, who is talking, in a banner pinned to the top of
// the map while they talk: "1985 N0VLT · 0:12 · via Valley Hub → Hub". Only on a map with cards (body.map-main, and the
// map-only page of a site with hubs) in its phone form: there the talker is often scrolled off, and on the desktop the
// whole map is in view.
//
// The way in is the server's (`path` on a talker, smelite/netmap.py): the nodes of ours its audio crosses, in steps, sent
// only where there are two or more. A link that names someone keyed beyond it (`far_talker`, js/netmap-via.js) adds its
// pill's own second line, "via 1950 N0NET · delayed". The time is the pill's timer (talkMark), so it counts, warns near a
// time-out and says "timed out?" with it.
//
// The map keeps an empty strip at its top for it (NETMAP_BANNER.strip, which js/netmap-spine.js leaves above the first
// card), so the banner covers no card there, and a key-up moves nothing; scrolled, it lies over the map. Fork fix (banner
// room, arakasi1/sm-elite#282): where a link can name who is keyed beyond it (network_map = asl) the strip has room for
// that second line too, so it never covers the first card and coming or going moves nothing. It goes when
// nobody talks, and the strip stays. Fork fix (one Network map, arakasi1/sm-elite#271): it shows one talker, the first,
// on one line, ending in how many others talk ("+2"), since one map now has the talkers of hubs that aren't joined, and
// a second row would cover the first card; all of them are read out. Its rows are made again only when who talks, or
// their way in, changes; the seconds are talkTick's. Who keys up is already read out (hub-tabs.js's sayHubAir, and the
// map-only page's hidden On the air line), so the banner reads out only where the audio comes in from, once per change.
//
// Loaded after netmap-timer.js and before netmap.js; uses their functions, netmap-via.js's and app.js's only when called.

// strip: the room above the first card, one line of banner and a gap; far: the second line's (#282).
const NETMAP_BANNER = { strip: 40, far: 18 };

// The room js/netmap-spine.js keeps above the first card: with the second line where the site crawls AllStarLink, the
// only place a link's `far_talker` comes from (smelite/netmap_far.py).
function netmapBannerStrip() {
  return NETMAP_BANNER.strip + (state.boot?.network_map === "asl" ? NETMAP_BANNER.far : 0);
}

// After each draw of a map: its banner, made empty at the first draw of the phone's form, so its live region is on the
// page before anything is read out of it (one made and filled at once is often not read).
function netmapBanner(map, data, talkers) {
  const on = Boolean(map.overlay && map.phone);
  if (!map.banner && !on) return;
  const fresh = !map.banner;
  const banner = map.banner || netmapBannerMake(map);
  const rows = on ? [...talkers.keys()].map((id) => netmapBannerRow(data, id)) : [];
  banner.hidden = !on;
  banner.box.hidden = !rows.length;
  const sign = JSON.stringify(rows.map(({ tx, ...row }) => ({ ...row, tx: tx && [tx.since, tx.limit] })));
  if (banner.dataset.sign === sign) return;
  banner.dataset.sign = sign;
  banner.box.replaceChildren(...rows.slice(0, 1).map((row) => netmapBannerLine(row, rows.length - 1)));
  // Only what wasn't said at the last change: a second talker keying up doesn't have the first read out again.
  const lines = rows.filter((row) => row.path || row.far).map(netmapBannerSaid);
  const said = lines.filter((line) => !banner.heard.has(line)).join(" ");
  banner.heard = new Set(lines);
  // Someone already talking at that first draw is read out a moment after the region is there; a change before then
  // joins those words, never overwritten by them.
  const text = [banner.wait ? banner.waiting : "", said].filter(Boolean).join(" ");
  const wait = Boolean((fresh || banner.wait) && text);
  clearTimeout(banner.wait);
  banner.wait = wait ? setTimeout(() => { banner.wait = null; banner.said.textContent = text; }, 250) : null;
  banner.waiting = text;
  if (!wait && banner.said.textContent !== text) banner.said.textContent = text;
}

function netmapBannerMake(map) {
  const banner = netmapEl("div", "netmap-banner");
  banner.box = netmapEl("div", "netmap-banner-box");
  banner.said = netmapEl("p", "visually-hidden");
  banner.said.setAttribute("aria-live", "polite");
  banner.heard = new Set();
  banner.append(banner.box, banner.said);
  map.stage.prepend(banner); // in the stage, so it sticks only while the map itself is on the screen
  map.banner = banner;
  return banner;
}

// What a talker's row says: its name, its timer, the way its audio comes in, and who is keyed beyond its link: only
// where the talker is the node a hub dialed out to (the link's far end), never a hub that talks over its own Linked link.
function netmapBannerRow(data, id) {
  const node = data.nodes.find((item) => item.id === id) || { id };
  const name = node.ours ? nodeLabel(id) || id : node.app ? id : outsideName(id, node.desc).join(" ");
  const talker = (data.talkers || []).find((item) => item.node === id);
  const digital = digitalTalker(talker?.digital); // Fork feature (digital talkers, arakasi1/sm-elite#227): js/bridge-card.js
  const path = talker?.path?.map((step) => step.map((hop) => nodeLabel(hop) || hop));
  const link = data.links.find((item) => item.b === id && item.far_talker);
  const far = link ? { far: netmapViaText(netmapViaParts(link)), beyond: netmapViaSaid(link) } : {};
  return { id, name: digital ? `${name} · ${digital}` : name, tx: node.tx || null, path: path || null, ...far };
}

// `more`: how many others talk, said as one "+N" at the line's end, which a long way in never pushes out of sight.
function netmapBannerLine({ name, tx, path, far }, more = 0) {
  const line = netmapEl("p", "netmap-banner-row");
  const text = netmapEl("span", "netmap-banner-text");
  text.append(netmapEl("strong", "netmap-banner-name", name));
  if (tx) text.append(" · ", netmapTxLine(tx));
  if (path) {
    const way = netmapEl("span", "netmap-banner-path", "via ");
    path.forEach((step, index) => step.forEach((hop, at) => {
      way.append(index && !at ? " → " : at ? ", " : "", netmapEl("span", "netmap-banner-hop", hop));
    }));
    text.append(" · ", way);
  }
  line.append(text);
  if (more) line.append(netmapEl("span", "netmap-banner-more", `+${more}`));
  if (far) line.append(netmapEl("span", "netmap-banner-far", far));
  return line;
}

function netmapBannerSaid({ name, path, beyond }) {
  const way = path ? `, via ${path.map((step) => step.join(" and ")).join(", then ")}` : "";
  return `${name}${way}${beyond ? `, ${beyond}` : ""}.`;
}
