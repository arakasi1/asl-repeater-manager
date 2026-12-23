// Fork feature (connection history). With [sessions] enabled, the History page's Connections tab lists every link's
// session: who, on which node, when it connected and dropped, key-ups and talk time, and its class (Club, Partner,
// Linked with node roles, Member, Visitor). The server leaves IP addresses out for anyone below operator, so the table
// has an IP column only when the response carries it. It was a popup of its own until #302.
// Fork feature (ISP lookup): operators also get an ISP column, with DB-IP's
// credit under the table, when the site has the ISP database (or rows saved
// while it had one).
//
// Loaded after js/history.js, whose addHistoryTab lists it. Uses app.js's globals (state, $, api, nodeName) and
// js/history-rows.js's sessionRows and sessionsHaveIsp only when called.

const SESSION_CLASSES = [
  ["club", "Club"], ["partner", "Partner"], ["linked", "Linked"], ["member", "Member"], ["visitor", "Visitor"],
];
const SESSION_CLASS_LABEL = Object.fromEntries(SESSION_CLASSES);

addHistoryTab({
  id: "connections",
  label: "Connections",
  available: () => Boolean(state.boot.sessions),
  what: "What links did: who was connected to which node, when and for how long.",
  search: () => "node, callsign or description",
  longest: ["2160", "Past 90 days"],
  filters: {
    node: {
      label: "Node", any: "On any node",
      options: () => (state.boot.nodes || []).map((node) => [node.id, `On ${nodeName(node.id)}`]),
    },
    class: {
      label: "Class", any: "Any class",
      // Fork feature (link classes): only hubs and repeaters dial Linked nodes, so a site without roles is offered no Linked.
      options: () => SESSION_CLASSES.filter(([key]) => key !== "linked" || state.boot.network),
    },
    state: { label: "Active or ended", any: "Active and ended", options: () => [["active", "Active"], ["ended", "Ended"]] },
  },
  csv: ["/api/sessions.csv", "sm-elite-connections.csv"],
  foot: () => {
    // DB-IP's license (CC BY 4.0) asks for a link back wherever its data is shown.
    const dbip = pageEl("a", {
      href: "https://db-ip.com", target: "_blank", rel: "noopener noreferrer", textContent: "IP to ASN data by DB-IP",
    });
    return pageEl("p", { id: "sessions-credit", className: "hint", hidden: true }, "ISP: ", dbip, " (CC BY 4.0).");
  },
  load: loadSessions,
});

async function loadSessions(stale) {
  const data = await api(`/api/sessions?${historyQuery()}`);
  if (stale()) return;
  if (!data.enabled) throw new Error("Connection history is off on this dashboard.");
  const shown = data.items.length < data.total ? ` Showing the newest ${data.items.length}; the CSV has them all.` : "";
  $("history-count").textContent =
    `${data.total} ${data.total === 1 ? "session" : "sessions"}.${shown} Sessions are kept for ${data.keep_days} days.`;
  $("history-table").replaceChildren(sessionRows(data));
  $("sessions-credit").hidden = !sessionsHaveIsp(data);
}
