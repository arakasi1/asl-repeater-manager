// Fork feature (scheduled verbs, #147): Link to and Remove from hub in Admin's Schedule tab, on sites
// with node roles. The server says which nodes each is for and refuses what the buttons would (asl_rm/schedule_verbs.py);
// this file only fits the form to the node and action picked.
//
// Loaded before app.js, which calls these from its Schedule form; uses its globals (schedule_state, state,
// networkNode, nodeLabel) and message-schedule.js's PLAY_MODES only when called. With no roles the server offers
// neither action and no item has ``nodes``, so the form is as it always was.

// The actions offered for the node picked; the one already picked stays when it still applies.
function fillScheduleKinds(form) {
  const kept = form.kind.value;
  const offered = schedule_state.info.actions.filter((item) => !item.nodes || item.nodes.includes(form.node.value));
  form.kind.replaceChildren(...offered.map((item) => new Option(item.label, item.id)));
  if (offered.some((item) => item.id === kept)) form.kind.value = kept;
}

// What an action on the list does: "Link to Event 1", "Remove Canyon Point from hub"; "" for any other action.
function scheduledVerb(job) {
  const target = nodeLabel(job.target) || job.target;
  if (job.action === "move") return `Link to ${target}`;
  if (job.action !== "remove") return "";
  return networkNode(job.node)?.role === "hub" ? `Remove ${target} from hub` : `Remove from hub ${target}`;
}

// Polite or Priority for a Play sound (#371), made the first time it is asked for; null on a site with no roles, where a
// sound plays at once.
function scheduleModeField(form) {
  if (!state.boot?.network) return null;
  let field = form.querySelector("[data-when=mode]");
  if (!field) {
    field = Object.assign(document.createElement("fieldset"), { className: "scope", innerHTML: PLAY_MODES });
    field.dataset.when = "mode";
    form.querySelector("fieldset[data-when=scope]").after(field);
  }
  return field;
}

// The target field's name and suggestions, and a line on what the action does when it runs.
function fitScheduleVerb(form) {
  if (!state.boot?.network) return;
  const action = form.kind.value;
  const node = form.node.value;
  const onHub = networkNode(node)?.role === "hub";
  // By role, not by the links there are: the tab has no live view, and what is linked now needn't be when it runs.
  const others = state.boot.nodes.filter((item) => item.role && item.id !== node).map((item) => item.id);
  const hubs = others.filter((id) => networkNode(id).role === "hub");
  // Why the node can't play a scheduled sound (#369). Said rather than left out, so that Edit still opens one set before.
  const refused = schedule_state.info.actions.find((item) => item.id === action)?.refused?.[node];
  const [label, offered, about] = {
    move: ["Link to", hubs, "Replaces every link the node dialed out, like Link to… on its card or tile. "
      + "Nobody is asked when it runs, even if it leaves the node in no hub."],
    remove: [onHub ? "Node to remove" : "Hub to leave", onHub ? others : hubs,
      "Drops the link between the two, like ✕ on the hub's card. Nobody is asked when it runs."],
    play: ["", [], refused ? `${refused}.` : ""], // js/message-schedule.js's PLAY_MODES say how it waits
  }[action] || ["Target node", [], ""];
  let list = form.querySelector("#schedule-targets");
  if (!list) {
    list = Object.assign(document.createElement("datalist"), { id: "schedule-targets" });
    const line = Object.assign(document.createElement("p"), { id: "schedule-about", className: "hint" });
    form.querySelector(".schedule-fields").after(list, line);
    form.target.setAttribute("list", list.id);
  }
  form.target.closest("label").firstChild.data = `${label} `;
  list.replaceChildren(...offered.map((id) => new Option(nodeLabel(id) || id, id)));
  const line = form.querySelector("#schedule-about");
  line.textContent = about;
  line.hidden = !about;
  if (refused) for (const part of form.querySelectorAll("[data-when=sound], [data-when=scope], [data-when=mode]")) part.hidden = true;
  form.querySelector("#schedule-submit").disabled = Boolean(refused);
}
