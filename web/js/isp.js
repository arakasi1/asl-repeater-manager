// Fork feature (link ISPs, arakasi1/sm-elite#89): the connection-history session's ISP after a hub row's tags,
// beside a repeater tile's "On <node>" line, and on Last heard's app users (callsigns, not node numbers), for the
// people who see ISPs on the Connections page. The live socket goes to everyone, so the ISPs never ride on it:
// this file asks /api/isps again whenever the page's links or app rows change, and the server decides for each
// session who gets its ISP. Nothing is asked without connection history or an operator or admin login.
//
// Loaded after network.js and before app.js; uses their globals (state, api, operator, redrawNetwork,
// renderHeard) only when called.

const linkIsps = { links: {}, heard: {}, asked: null, timer: null, busy: false };
// Longer names are cut, with the full name in the tooltip.
const ISP_SHORT = 24;
// The server looks up at most this many Last heard rows per call (link_isp.MAX_HEARD).
const ISP_HEARD_MAX = 100;

function ispsWanted() {
  return Boolean(state.boot?.sessions) && operator();
}

function ispAppRow(entry) {
  return entry.kind !== "local" && !/^\d+$/.test(String(entry.source));
}

function ispHeardKey(entry) {
  return `${entry.node}:${entry.source}:${entry.started}`;
}

// What the page would ask about: its links (only to see when they change) and its app users' rows, newest first.
// A link's state is part of it: a session, and so its ISP, starts only once a connecting link is established.
function ispQuestion() {
  const links = [];
  for (const snap of state.nodes.values()) {
    for (const conn of snap.conns || []) links.push(`${snap.node}>${conn.node}>${conn.state || ""}`);
  }
  const heard = [...(state.heardLive || []), ...(state.heard || [])]
    .filter(ispAppRow)
    .slice(0, ISP_HEARD_MAX)
    .map(ispHeardKey);
  return { key: `${links.sort().join(",")}|${heard.join(",")}`, heard };
}

// Called after each snapshot and Last heard change; asks again, after a short pause, only when the question changed.
// A pause already running isn't restarted: repeaters' snapshots come faster than it, and would put it off for good.
function refreshIsps() {
  if (linkIsps.timer || !ispsWanted() || ispQuestion().key === linkIsps.asked) return;
  linkIsps.timer = setTimeout(fetchIsps, 500);
}

async function fetchIsps() {
  linkIsps.timer = null;
  if (linkIsps.busy) {
    linkIsps.timer = setTimeout(fetchIsps, 500);
    return;
  }
  const { key, heard } = ispQuestion();
  // A failed answer isn't asked again until the question changes, so a refusal can't turn into a loop.
  linkIsps.asked = key;
  linkIsps.busy = true;
  let reply;
  try {
    reply = await api(`/api/isps?heard=${encodeURIComponent(heard.join(","))}`);
  } catch {
    return;
  } finally {
    linkIsps.busy = false;
  }
  const links = reply.links || {};
  const found = reply.heard || {};
  if (JSON.stringify([links, found]) === JSON.stringify([linkIsps.links, linkIsps.heard])) return;
  linkIsps.links = links;
  linkIsps.heard = found;
  redrawNetwork();
  renderHeard();
}

// [" ", tag] for an ISP, or nothing, so callers can spread it into append().
function ispParts(name) {
  if (!name) return [];
  const span = document.createElement("span");
  span.className = "isp-tag";
  span.textContent = name.length > ISP_SHORT ? `${name.slice(0, ISP_SHORT - 1).trimEnd()}…` : name;
  span.title = `ISP: ${name}`;
  return [" ", span];
}

// A hub row: the ISP of the session for this link on this hub.
function linkIspParts(node, remote) {
  return ispParts(linkIsps.links[String(node)]?.[String(remote)]);
}

// A repeater tile in no hub: the ISPs of the outside nodes it dialed, the ones its "On <node>" line names.
function tileIspParts(snap) {
  const entry = state.network?.repeaters?.[String(snap.node)];
  if (!entry?.hubs || entry.hubs.length) return [];
  const names = new Set((snap.conns || [])
    .filter((conn) => conn.class === "linked")
    .map((conn) => linkIsps.links[String(snap.node)]?.[String(conn.node)])
    .filter(Boolean));
  return [...names].flatMap(ispParts);
}

// A Last heard row: only an app user's, from the session it was in when it talked.
function heardIspParts(entry) {
  return ispAppRow(entry) ? ispParts(linkIsps.heard[ispHeardKey(entry)]) : [];
}
