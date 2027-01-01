// Fork feature (readable log rows, #308): what an Action log entry did, in words with node names, and
// its detail with the commands taken out. The server's stored entries stay as they are; this is only how the page says
// them. js/history-rows.js draws the rows.
//
//   actionPhrase(row)   the phrase, as text and one element per node, to spread into append().
//   actionDetail(row)   { said, short, commands }: the detail without what was sent to Asterisk, the same shorter still
//                       for the row, and what was sent.
//   nameNodes(table)    asks who the nodes that aren't ours are, and puts their callsigns in as they come.
//
// Loaded in any order: uses js/pages.js's pageEl and app.js's globals (api, nodeLabel, networkNode) only when called.

// By the name the server stores. {node} and {to} (the target) are named; {target} is as stored. What is between [ and ]
// goes when what it holds is empty: a refused entry often has less in it than one that was done. A kind that isn't here
// shows its stored name, node and target, and one "scheduled ..." without its own is said as the action it runs.
const ACTION_PHRASES = {
  // Links and node commands
  "connect": "Connect[ {node}][ → {to}]",
  "monitor": "Monitor[ {to}][ from {node}]",
  "local monitor": "Local monitor[ {to}][ from {node}]",
  "disconnect": "Disconnect[ {to}][ from {node}]",
  "disconnect all": "Disconnect all[ from {node}]",
  "dtmf": "Send DTMF[ {digits}][ on {node}]",
  "command": "Run a command[ on {node}][ for {to}]",
  "link to": "Link[ {node}][ → {to}]",
  "move": "Link[ {node}][ → {to}]", // what Link to was called at first
  "add to hub": "Add[ {member}][ to {hub}]",
  "remove from hub": "Remove[ {member}][ from {hub}]",
  "disconnect repeater": "Disconnect[ {node}]",
  "undo": "Undo the last change[: {node}][ and {to}]",
  "bridge leave": "Take[ {node}][ out of {to}]",
  "bridge return": "Put[ {node}][ back in {to}]",
  "bridge move finish": "Finish the move[ of {node}][ out of {to}]",
  "open hub drop": "Drop[ {to}][ from {node}]",
  "allow list add": "Allow[ {to}][ on {node}]",
  "allow list change": "Change the allow list entry[ {to}][ on {node}]",
  "allow list remove": "Take[ {to}] off the allow list[ on {node}]",
  "deny list add": "Deny[ {to}][ on {node}]",
  "deny list change": "Change the deny list entry[ {to}][ on {node}]",
  "deny list remove": "Take[ {to}] off the deny list[ on {node}]",
  "dvswitch mode": "Set the DVSwitch mode[ to {target}][ on {node}]",
  "dvswitch tune": "Tune DVSwitch[ to {target}][ on {node}]",
  "dvswitch restart": "Restart DVSwitch[ on {node}]",
  // Sounds and messages
  "speak": "Speak[ on {node}][ ({target})]",
  "play sound": "Play a sound[ on {node}][ ({target})]",
  "scheduled play sound": "Play[ {target}][ on {node}], as scheduled",
  "sound not played": "Couldn't play[ {target}][ on {node}]",
  "save sound": "Save sound[ {target}]",
  "edit sound": "Edit sound[ {target}]",
  "upload sound": "Upload sound[ {target}]",
  "delete sound": "Delete sound[ {target}]",
  // Schedules
  "schedule message": "Schedule message[ {target}][ on {node}]",
  "add schedule": "Schedule an action[ on {node}][: {to}]",
  "edit schedule": "Edit scheduled action[ {target}][ on {node}]",
  "pause schedule": "Pause scheduled action[ {target}][ on {node}]",
  "resume schedule": "Resume scheduled action[ {target}][ on {node}]",
  "remove schedule": "Remove scheduled action[ {target}][ on {node}]",
  "run schedule": "Run scheduled action[ {target}][ on {node}]",
  "scheduled command": "Run a command[ on {node}], as scheduled",
  "add scheduled link": "Add scheduled link[ {node}][ → {to}]",
  "edit scheduled link": "Edit scheduled link[ {node}][ → {to}]",
  "pause scheduled link": "Pause scheduled link[ {node}][ → {to}]",
  "resume scheduled link": "Resume scheduled link[ {node}][ → {to}]",
  "remove scheduled link": "Remove scheduled link[ {node}][ → {to}]",
  "end scheduled link": "End scheduled link early[ {node}][ → {to}]",
  "change scheduled link end": "Change when scheduled link ends[ {node}][ → {to}]",
  "scheduled link start": "Start scheduled link[ {node}][ → {to}]",
  "scheduled link start wait": "Wait to start scheduled link[ {node}][ → {to}]",
  "scheduled link wait": "Wait to end scheduled link[ {node}][ → {to}]",
  "scheduled link end": "End scheduled link[ {node}][ → {to}]",
  "scheduled link restore": "Put back[ {node}][ → {to}] after a scheduled link",
  "scheduled link alert": "Scheduled link alert[: {node}][ → {to}]",
  // Favorites
  "add favorite": "Add favorite[ {favorite}]",
  "edit favorite": "Rename favorite[ {favorite}]",
  "move favorite": "Move favorite[ {favorite}]",
  "remove favorite": "Remove favorite[ {favorite}]",
  "add heading": "Add favorites heading[ {target}]",
  // Accounts
  "log in": "Log in",
  "login failed": "Log in",
  "login locked out": "Log in, while locked out",
  "log out": "Log out",
  "create admin account": "Create the first admin account",
  "add user": "Add user[ {target}]",
  "edit user": "Edit user[ {target}]",
  "remove user": "Remove user[ {target}]",
  "change password": "Change password",
  // The site and its server
  "set site theme": "Set the default theme",
  "reset everyone's theme": "Reset everyone's theme",
  "add site theme": "Add a site theme",
  "rename site theme": "Rename a site theme",
  "remove site theme": "Remove a site theme",
  "upload site logo": "Upload the site logo",
  "replace site logo": "Replace the site logo",
  "remove site logo": "Remove the site logo",
  "set disconnect first default": "Set how Disconnect first starts",
  "add Web SDR bookmark": "Add the Web SDR bookmark[ {target}]",
  "edit Web SDR bookmark": "Edit the Web SDR bookmark[ {target}]",
  "delete Web SDR bookmark": "Delete the Web SDR bookmark[ {target}]",
  "copy Web SDR bookmarks": "Copy the Web SDR's own bookmarks[ from {target}]",
  "save file": "Save config file[ {target}]",
  "restore file": "Restore config file[ {target}]",
  "download settings backup": "Download a settings backup",
  "restore settings backup": "Restore a settings backup",
  "admin action": "Run an unknown admin action",
  "reload Asterisk": "Reload Asterisk[ on {node}]",
  "restart app_rpt": "Restart app_rpt[ on {node}]",
  "restart Asterisk": "Restart Asterisk[ on {node}]",
  "reboot server": "Reboot the server",
  "shut down server": "Shut down the server",
};
const ACTION_UNKNOWN = "{action}[ · {node}][ · {to}]";
const SCHEDULED = "scheduled ";

function actionPhrase(row) {
  const values = actionValues(row);
  const words = [];
  for (const [, optional, always] of actionTemplate(row.action).matchAll(/\[([^\]]*)\]|([^[]+)/g)) {
    const parts = (optional ?? always).split(/\{(\w+)\}/); // every second one is a value's name
    if (optional !== undefined && parts.some((part, index) => index % 2 && !values[part])) continue;
    words.push(...parts.map((part, index) => (index % 2 ? actionWord(part, values[part]) : part)));
  }
  return words;
}

function actionTemplate(action) {
  if (Object.hasOwn(ACTION_PHRASES, action)) return ACTION_PHRASES[action];
  const runs = action.startsWith(SCHEDULED) ? action.slice(SCHEDULED.length) : "";
  return Object.hasOwn(ACTION_PHRASES, runs) ? `${ACTION_PHRASES[runs]}, as scheduled` : ACTION_UNKNOWN;
}

function actionValues(row) {
  const [member, hub] = memberFirst(row) ? [row.node, row.target] : [row.target, row.node];
  return {
    action: row.action,
    node: row.node,
    to: row.target,
    target: row.target,
    member,
    hub,
    // A refused change to the favorites was logged with the favorite as its node before #303.
    favorite: row.target || row.node,
    digits: /^rpt fun \d+ (\S+)/.exec(row.detail)?.[1],
  };
}

// An Add is stored from the side of the node that dials, but a refused one from the hub it was asked on, and a scheduled
// Remove from either: so which of the two is in the other goes by what they are.
function memberFirst(row) {
  const [node, target] = [networkNode(row.node), networkNode(row.target)];
  if (node?.role && node.role !== "hub") return true;
  return Boolean(node?.operator) && target?.role === "hub";
}

function actionWord(name, value) {
  if (["action", "digits", "target"].includes(name) || !/^\d+$/.test(value)) return value;
  const node = pageEl("strong", { textContent: nodeInWords(value) });
  node.dataset.node = value;
  return node;
}

// Our nodes go by their labels, others by number and callsign.
const nodeCalls = new Map();

function nodeInWords(id) {
  return nodeLabel(id) || [id, nodeCalls.get(id)].filter(Boolean).join(" ");
}

// One at a time, since the server reads through its whole directory for each. Without an answer the numbers stay.
async function nameNodes(table) {
  const marks = [...table.querySelectorAll("[data-node]")];
  const asked = new Set(marks.map((mark) => mark.dataset.node).filter((id) => !nodeLabel(id) && !nodeCalls.has(id)));
  for (const id of asked) {
    let found;
    try {
      found = await api(`/api/directory?q=${id}&limit=1`);
    } catch {
      return;
    }
    nodeCalls.set(id, found.items.find((item) => item.node === id)?.call ?? "");
    if (!table.isConnected) return; // a later load has drawn another
    for (const mark of marks) if (mark.dataset.node === id) mark.textContent = nodeInWords(id);
  }
}

// What the dashboard sends for links and DTMF, and what commands.ini can hold (commands.py, ALLOWED_PREFIXES).
const SENT = /^rpt (cmd|fun) \d+ /;
const SENT_ANY = /^(rpt|voter|database|iax2|core show|susb|radio) /;

function actionDetail(row) {
  const sent = row.action === "command" ? SENT_ANY : SENT;
  const [said, short, commands] = [[], [], []];
  for (const part of row.detail ? row.detail.split(" · ") : []) {
    // A scheduled action's: "ran rpt cmd 1993 ilink 3 1950 (OK)", with Asterisk's answer.
    const ran = row.action.startsWith(SCHEDULED) ? /^ran ([^(]+) \((.*)$/.exec(part) : null;
    if (ran) {
      commands.push(ran[1]);
      said.push(part);
      if (ran[2] !== "OK)") short.push(ran[2].replace(/\)(?=$|, but )/, ""));
    } else if (sent.test(part)) {
      commands.push(part);
    } else {
      said.push(part);
      short.push(part);
    }
  }
  // Nothing else says which command it was.
  if (/(^|\s)command$/.test(row.action)) short.unshift(...commands);
  return { said: said.join(" · "), short: short.join(" · "), commands };
}
