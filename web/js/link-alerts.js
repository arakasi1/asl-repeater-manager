// Fork feature (scheduled link alerts, arakasi1/sm-elite#151): "On the air" in
// the Scheduled links dialog. It shows what a scheduled link will say before
// its start and at its end, and lets someone put their own words or a saved
// sound in its place, or turn it off. The server writes the standard messages
// (smelite/link_alerts.py), from what is in the form so far, and says what the
// node can play.
//
// Loaded before js/scheduled-links.js, whose form it is part of; uses its
// linksText and app.js's api and nodeLabel only when called.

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
  form.querySelector(".links-alerts-list").replaceChildren();
  return refreshLinkAlerts(form);
}

async function refreshLinkAlerts(form) {
  clearTimeout(linkAlerts.timer);
  const asked = ++linkAlerts.asked;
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
    if (set.play === "text" && !set.text) set.text = text.value = standardLinkAlert(which);
    paintLinkAlert(row);
  });
  text.addEventListener("input", () => { set.text = text.value; });
  sound.addEventListener("change", () => { set.sound = sound.value; });
  row.append(label, linksText("p", "links-alert-standard", ""), text, sound);
  return row;
}

function standardLinkAlert(which) {
  return linkAlerts.info.alerts.find((alert) => alert.which === which)?.text || "";
}

function paintLinkAlert(row) {
  const which = row.dataset.which;
  const set = linkAlerts.set[which];
  const standard = row.querySelector(".links-alert-standard");
  const text = row.querySelector(".links-alert-text");
  const sound = row.querySelector(".links-alert-sound");
  standard.textContent = `“${standardLinkAlert(which)}”`;
  standard.hidden = set.play !== "standard";
  text.hidden = text.disabled = set.play !== "text";
  text.required = !text.disabled;
  text.maxLength = linkAlerts.info.max_chars;
  sound.hidden = sound.disabled = set.play !== "sound";
  const sounds = linkAlerts.info.sounds;
  // One that is gone stays listed, so that nobody saves another one without seeing it.
  const gone = set.sound && !sounds.includes(set.sound) ? [new Option(`${set.sound} (can't be played here)`, set.sound)] : [];
  sound.replaceChildren(...gone, ...sounds.map((name) => new Option(name, name)));
  if (!sounds.length && !gone.length) sound.append(new Option("No saved sounds to play here", ""));
  if (set.sound) sound.value = set.sound;
  else if (set.play === "sound") set.sound = sound.value;
}

// What the form sends: all that is set, whatever the server last answered. It leaves out those the node doesn't have.
function linkAlertsBody() {
  return linkAlerts.set;
}
