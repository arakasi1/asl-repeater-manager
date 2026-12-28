// Fork feature (scheduled link alerts, #151): "On the air" in
// the Scheduled links dialog. It shows what a scheduled link will say before
// its start and at its end, and lets someone put their own words or a saved
// sound in its place, or turn it off. The server writes the standard messages
// (asl_rm/link_alerts.py), from what is in the form so far, and says what the
// node can play.
//
// Someone's own words start as the standard message. They can have blanks for the
// link's facts and the node's {club} and {callsign} (#201). The
// server fills them in as it plays them (asl_rm/wording.py); this shows the
// finished words first.
//
// Loaded before js/scheduled-links.js, whose form it is part of; uses its
// linksText, message-words.js's MESSAGE_SETTINGS and app.js's api and nodeLabel
// only when called.

const LINK_ALERT_PLAYS = [["standard", "Standard message"], ["text", "My own words"], ["sound", "A saved sound"], ["off", "Off"]];
// What is set, by alert, and the server's last answer for this form.
const linkAlerts = { set: {}, info: null, asked: 0, timer: 0 };

function linkAlertsField(form) {
  const field = document.createElement("fieldset");
  field.className = "links-alerts";
  field.innerHTML = `<legend>On the air</legend><p class="links-alerts-where hint"></p><div class="links-alerts-list"></div>`;
  form.querySelector(".links-error").before(field);
  for (const name of ["name", "number"]) {
    form[name].addEventListener("input", () => {
      clearTimeout(linkAlerts.timer);
      linkAlerts.timer = setTimeout(() => refreshLinkAlerts(form), 300);
    });
  }
  for (const name of ["node", "hub", "start"]) form[name].addEventListener("change", () => refreshLinkAlerts(form));
}

// Show the form's link, or the standard alerts for a new one.
function setLinkAlerts(form, link) {
  linkAlerts.set = structuredClone(link?.alerts || {});
  linkAlerts.info = null; // what was saved is compared with its own link's standard message, not the last form's
  form.querySelector(".links-alerts-list").replaceChildren();
  return refreshLinkAlerts(form);
}

async function refreshLinkAlerts(form) {
  clearTimeout(linkAlerts.timer);
  const asked = ++linkAlerts.asked;
  // A bridge has none (#320). Turned off as well as hidden, so that words left empty for another node don't stop the saving.
  const field = form.querySelector(".links-alerts");
  field.hidden = field.disabled = networkRole(form.node.value) === "bridge";
  if (field.hidden) return;
  const query = new URLSearchParams({
    name: form.name.value, node: form.node.value, target: linksTarget(form), start: form.start.value,
  });
  let info;
  try {
    info = await api(`/api/scheduled-links/alerts?${query}`);
  } catch (error) {
    if (asked === linkAlerts.asked) form.querySelector(".links-alerts-where").textContent = error.message;
    return;
  }
  if (asked !== linkAlerts.asked) return; // a later change is on its way
  // Own words that are still the standard message follow the form, also when a saved link is opened again.
  for (const { which, text } of info.alerts) {
    const set = linkAlerts.set[which];
    if (set?.text && set.text === linkAlertInfo(which)?.text) set.text = text;
  }
  linkAlerts.info = info;
  const node = nodeLabel(form.node.value) || form.node.value;
  form.querySelector(".links-alerts-where").textContent = info.why
    ? `${info.why}. Its alerts are skipped, and it is linked all the same.`
    : `${info.repeater ? `Played on ${node}'s own transmitter only.`
      : `Played on ${node}, to everything linked to it, but never when an outside node that one of your nodes dialed would hear it.`
    } Waits until nobody is talking.${info.no_speech ? ` Only saved sounds play: ${info.no_speech}.` : ""}${
      info.no_sounds ? ` Saved sounds don't play: ${info.no_sounds}.` : ""}`;
  const list = form.querySelector(".links-alerts-list");
  const shown = [...list.children].map((row) => row.dataset.which).join();
  if (shown !== info.alerts.map((alert) => alert.which).join()) list.replaceChildren(...info.alerts.map(linkAlertRow));
  for (const row of list.children) paintLinkAlert(row);
}

function linkAlertTitle(which) {
  const seconds = linkAlerts.info.lead_seconds;
  const lead = seconds < 60 ? `${seconds} seconds` : `${+(seconds / 60).toFixed(2)} minute${seconds === 60 ? "" : "s"}`;
  return {
    before: `Warning ${lead} before the start`,
    leaving: "Warning before it goes back, once the pause has come",
    after: "Confirmation that it has left",
  }[which];
}

function linkAlertRow({ which }) {
  const set = linkAlerts.set[which] ||= { play: "standard", text: "", sound: "" };
  const row = document.createElement("div");
  row.className = "links-alert";
  row.dataset.which = which;
  const play = document.createElement("select");
  play.className = "links-alert-play";
  play.append(...LINK_ALERT_PLAYS.map(([value, label]) => new Option(label, value)));
  play.value = set.play;
  const label = document.createElement("label");
  label.append(`${linkAlertTitle(which)} `, play);
  const text = Object.assign(document.createElement("textarea"), { rows: 3, value: set.text, className: "links-alert-text" });
  text.setAttribute("aria-label", `${linkAlertTitle(which)}: what it says`);
  const sound = Object.assign(document.createElement("select"), { className: "links-alert-sound" });
  sound.setAttribute("aria-label", `${linkAlertTitle(which)}: the sound`);
  play.addEventListener("change", () => {
    set.play = play.value;
    // The standard words are a start for someone's own.
    if (set.play === "text" && !set.text) set.text = linkAlertInfo(which)?.text || "";
    paintLinkAlert(row);
  });
  text.addEventListener("input", () => {
    set.text = text.value;
    previewLinkAlert(row);
  });
  sound.addEventListener("change", () => { set.sound = sound.value; });
  row.append(label, linksText("p", "links-alert-standard", ""), text, linksText("div", "message-preview small", ""), sound);
  return row;
}

function linkAlertInfo(which) {
  return linkAlerts.info?.alerts.find((alert) => alert.which === which);
}

// What ``text`` comes to, and what stops it there. The server checks it again on saving, and a gate's limit with the
// letters it spells out.
function linkAlertWords(text) {
  const { wording, repeater, max_chars: most } = linkAlerts.info;
  const { blank, values, work } = wording;
  const oneLine = (typed) => typed.replace(/[\s\p{C}]+/gu, " ").trim();
  const [missing, unknown] = [new Set(), new Set()];
  const pattern = new RegExp(blank, "gu");
  const typed = oneLine(text);
  const words = typed.replace(pattern, (written, name) => {
    const key = name.toLowerCase();
    if (Object.hasOwn(values, key) && values[key]) return values[key];
    (Object.hasOwn(values, key) ? missing : unknown).add(key);
    return written;
  });
  const unset = Object.keys(MESSAGE_SETTINGS).filter((key) => missing.has(key));
  const over = [...words].length - most;
  let problem = "";
  if (unknown.size) problem = `${[...unknown].map((key) => `{${key}}`).join(" and ")} can't be filled in: ${work}.`;
  else if (/[{}]/.test(typed.replace(pattern, ""))) problem = `{ and } are only for blanks: ${work}.`;
  else if (unset.length) {
    problem = `This ${repeater ? "repeater" : "hub"} has no ${unset.map((key) => MESSAGE_SETTINGS[key]).join(" or ")} set, `
      + `so it can't say this. An admin sets ${unset.join(" and ")} for it in nodes.ini.`;
  } else if (over > 0) problem = `This is ${over} character${over === 1 ? "" : "s"} too long.`;
  return { words, problem, names: Object.keys(values).map((key) => `{${key}}`), filled: words !== typed };
}

// Under someone's own words: the words as they are heard, where they aren't just those in the box, then what stops them.
function previewLinkAlert(row) {
  const preview = row.querySelector(".message-preview");
  const set = linkAlerts.set[row.dataset.which];
  preview.hidden = set.play !== "text";
  if (preview.hidden) return;
  const { words, problem, names, filled } = linkAlertWords(set.text);
  const said = linksText("p", "message-said", "");
  said.append(linksText("span", "muted", "It says: "), words);
  preview.replaceChildren(...(filled ? [said] : []), problem ? linksText("p", "message-audio", problem)
    : linksText("p", "muted", `Change it as you like. To have something filled in as it plays, write ${names.slice(0, -1).join(", ")} or ${names.at(-1)}.`));
}

function paintLinkAlert(row) {
  const which = row.dataset.which;
  const set = linkAlerts.set[which];
  const standard = row.querySelector(".links-alert-standard");
  const text = row.querySelector(".links-alert-text");
  const sound = row.querySelector(".links-alert-sound");
  standard.textContent = `“${linkAlertInfo(which)?.text || ""}”`;
  standard.hidden = set.play !== "standard";
  text.hidden = text.disabled = set.play !== "text";
  text.required = !text.disabled;
  if (text.value !== set.text) text.value = set.text;
  previewLinkAlert(row);
  sound.hidden = sound.disabled = set.play !== "sound";
  const sounds = linkAlerts.info.sounds;
  // One that is gone stays listed, so that nobody saves another one without seeing it.
  const gone = set.sound && !sounds.includes(set.sound) ? [new Option(`${set.sound} (can't be played here)`, set.sound)] : [];
  sound.replaceChildren(...gone, ...sounds.map((name) => new Option(name, name)));
  if (!sounds.length && !gone.length) sound.append(new Option("No saved sounds to play here", ""));
  if (set.sound) sound.value = set.sound;
  else if (set.play === "sound") set.sound = sound.value;
}

// What the form sends: all that is set, whatever the server last answered. It leaves out those the node doesn't have,
// but refuses any for a bridge.
function linkAlertsBody(form) {
  return form.querySelector(".links-alerts").hidden ? {} : linkAlerts.set;
}
