// What Admin's Schedule form has more of on sites with node roles: Link to and Remove from hub (#147), Polite or Priority
// for a Play sound (#371), and what can play on a repeater behind a gate (#374). The server says which nodes each is for and
// refuses what can't be (asl_rm/schedule_verbs.py); this file only fits the form to the node and action picked.
//
// Loaded before app.js, which calls these from its Schedule form; uses its globals (schedule_state, state,
// networkNode, nodeLabel, updateScheduleForm) and message-schedule.js's PLAY_MODES only when called. With no roles the
// server offers neither action and no item has ``nodes``, so the form is as it always was.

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

// A Play sound on a node whose sounds the server has ``refused``, with why: a repeater behind a gate, which speaks a message
// with wording itself, on its own radio, and plays nothing else. Only that is offered then, but an action that is there
// already opens in Edit as it is. Returns the line that says so, and whether what is picked can't play.
function fitSpokenPlay(form, refused) {
  const { sounds, speakable, jobs } = schedule_state.info;
  const node = form.node.value;
  const old = jobs.find((job) => job.id === schedule_state.editing && job.node === node && job.action === "play");
  const [local, links] = ["local", "links"].map((value) => form.querySelector(`input[name=scope][value=${value}]`));
  links.closest("label").hidden = Boolean(refused) && old?.scope !== "links";
  if (links.closest("label").hidden) local.checked = true;
  // A sound that isn't offered here is picked again on a node that has it.
  const picked = form.sound.value || form.sound.querySelector("[data-picked]")?.dataset.picked || "";
  const offered = !refused ? sounds : sounds.filter((name) => speakable.includes(name) || name === old?.sound);
  form.sound.replaceChildren(...offered.map((name) => new Option(refused && !speakable.includes(name) ? `${name} (can't play here)` : name, name)));
  form.sound.required = Boolean(refused);
  if (refused && !offered.includes(picked)) {
    const none = new Option(speakable.length ? "Pick a message" : "No message has wording yet", "");
    none.dataset.picked = picked;
    form.sound.prepend(none);
    form.sound.value = "";
  } else form.sound.value = picked;
  if (!refused) return { about: "", stopped: false };
  const mend = [form.sound.value && !speakable.includes(form.sound.value) ? "a message with wording" : "",
    links.checked ? "this node's radio only" : ""].filter(Boolean);
  return {
    about: mend.length ? `${refused}. Pick ${mend.join(" and ")}, or another node.`
      : `${nodeLabel(node) || node} isn't on the dashboard's own Asterisk, so it can't play recordings, or anything to its links. `
        + "It speaks messages with wording itself, on its own radio.",
    stopped: mend.length > 0,
  };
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
  const refused = schedule_state.info.actions.find((item) => item.id === action)?.refused?.[node];
  form.sound.required = false; // while it is hidden nobody could be asked for it
  const spoken = action === "play" ? fitSpokenPlay(form, refused) : { about: "", stopped: false };
  const [label, offered, about] = {
    move: ["Link to", hubs, "Replaces every link the node dialed out, like Link to… on its card or tile. "
      + "Nobody is asked when it runs, even if it leaves the node in no hub."],
    remove: [onHub ? "Node to remove" : "Hub to leave", onHub ? others : hubs,
      "Drops the link between the two, like ✕ on the hub's card. Nobody is asked when it runs."],
    play: ["", [], spoken.about], // js/message-schedule.js's PLAY_MODES say how it waits
  }[action] || ["Target node", [], ""];
  let list = form.querySelector("#schedule-targets");
  if (!list) {
    list = Object.assign(document.createElement("datalist"), { id: "schedule-targets" });
    const line = Object.assign(document.createElement("p"), { id: "schedule-about", className: "hint" });
    form.querySelector(".schedule-fields").after(list, line);
    form.target.setAttribute("list", list.id);
    for (const field of [form.sound, ...form.querySelectorAll("input[name=scope]")]) field.addEventListener("change", updateScheduleForm);
  }
  form.target.closest("label").firstChild.data = `${label} `;
  list.replaceChildren(...offered.map((id) => new Option(nodeLabel(id) || id, id)));
  const line = form.querySelector("#schedule-about");
  line.textContent = about;
  line.hidden = !about;
  form.querySelector("#schedule-submit").disabled = spoken.stopped;
}
