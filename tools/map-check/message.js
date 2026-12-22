// What the server would send the page for a state of states.js, and what the map should then show.

// `page` is what the page got from the demo itself: its own `nodes` as the map's message has them, and their `snapshots`
// by id. Nothing else of the demo's, whose links and talkers follow a script, gets into a state.
function mapMessage(state, page, token) {
  const ours = new Set(page.nodes.map(({ id }) => id));
  const links = mapLinks(state);
  const talk = state.talk || [];
  const audio = mapAudio(ours, links, talk);
  // No time-out, so a slow machine never turns a talker's time into "timed out?".
  const nodes = page.nodes.map(({ id, desc }) => ({ id, desc, ours: true, online: true }));
  for (const { b } of links) {
    if (ours.has(b) || nodes.some(({ id }) => id === b)) continue;
    nodes.push(b.startsWith("N0") ? { id: b, desc: "Direct client", app: true } : { id: b, desc: `N0X${b.slice(-2).replace(/\d/g, (digit) => "ABCDEFGHIJ"[digit])} Made up` });
  }
  const asof = Math.floor(Date.now() / 1000);
  const far = [];
  for (const [via, ids] of Object.entries(state.open || {})) {
    for (const id of ids) {
      nodes.push({ id, desc: "N0XFR Far station", far: true, via, asof });
      far.push({ a: via, b: id, mode: "transceive", far: true });
    }
  }
  const talkers = talk.map((node) => ({ node, kind: ours.has(node) ? "rf" : "link", since: asof - 3 }));
  const snapshots = page.snapshots.map((snapshot) => mapSnapshot(snapshot, links, talk, audio));
  return {
    messages: [
      ...snapshots.map((data) => ({ type: "snapshot", data })),
      { type: "netmap", data: { nodes, links: [...links, ...far], talkers, audio, token } }, // token: how the page's draw of it is known
    ],
    expected: {
      talk, audio: audio.map((ends) => ends.join(">")), hide: state.hide || [], scroll: state.scroll || "", wraps: state.wraps || "",
      open: Object.keys(state.open || {}),
      links: links.filter(({ join }) => !join).map(({ a, b, mode, listener = "", kind }) => ({ hub: a, id: b, mode, listener, kind })),
      joins: links.filter(({ join }) => join).map(({ a, b, listener = "" }) => ({ a, b, listener })),
    },
  };
}

function mapLinks(state) {
  const links = [];
  const add = (a, b, how, more) => links.push({
    a, b, mode: how === "connecting" ? how : how ? "monitor" : "transceive", ...(how === "listens" ? { listener: b } : how === "heard" ? { listener: a } : {}), ...more,
  });
  for (const [a, b, how = ""] of state.joins || []) add(a, b, how, { class: "partner", dialer: b, join: true });
  const classes = { cards: "club", nodes: "visitor", apps: "visitor", dialed: "linked" };
  for (const [hub, group] of Object.entries(state.hubs)) {
    for (const [kind, ids] of Object.entries(group)) {
      for (const id of ids) add(hub, id, state.links?.[`${hub} ${id}`] ?? state.links?.[id] ?? "", { class: classes[kind], kind });
    }
  }
  return links;
}

// Each way the audio goes over a link, [from, to], as smelite/netmap.py's _audio has it: from node to node of ours, and
// from each of those out to every station that listens there and isn't one it hears.
function mapAudio(ours, links, talk) {
  const ways = links.filter(({ mode }) => mode !== "connecting").flatMap(({ a, b, listener }) => [[a, b], [b, a]].filter(([, to]) => !listener || listener === to));
  const flows = new Map();
  const carrying = new Set();
  for (const talker of talk) {
    const reached = [talker];
    for (const from of reached) {
      if (ours.has(from)) carrying.add(from);
      for (const [start, to] of ways) {
        if (start !== from || !ours.has(to) || reached.includes(to)) continue;
        reached.push(to);
        flows.set(`${from}>${to}`, [from, to]);
      }
    }
  }
  for (const [from, to] of ways) {
    if (carrying.has(from) && !ours.has(to) && !flows.has(`${to}>${from}`)) flows.set(`${from}>${to}`, [from, to]);
  }
  return [...flows.values()];
}

// A node of ours as its own poll would have it: the page goes by these for which hubs are joined and for a card's lamps.
function mapSnapshot(snapshot, links, talk, audio) {
  const { node } = snapshot;
  const conns = links.filter(({ a, b }) => a === node || b === node).map(({ a, b, mode, class: linkClass }) => {
    const other = a === node ? b : a;
    return {
      node: other, desc: "", direction: "IN", elapsed: "00:10:00", reconnects: 0, state: mode === "connecting" ? "CONNECTING" : "ESTABLISHED",
      mode: mode === "monitor" ? "Monitor" : "Transceive", ptt: audio.some(([from, to]) => from === other && to === node), since_key: -1, since_unkey: -1, class: linkClass,
    };
  });
  const keyed = talk.includes(node);
  const network = audio.some(([, to]) => to === node);
  return { ...snapshot, online: true, error: null, rx_keyed: keyed, tx_keyed: keyed || network, tx: keyed ? "local" : network ? "network" : "idle", conns, direct: conns.length, linked: conns.length };
}
