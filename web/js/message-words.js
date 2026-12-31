// Fork feature (message wording, #194). A message can name the
// club and callsign of the node it plays on, as {club} and {callsign}. The
// server fills them in (asl_rm/wording.py); this shows the finished words first,
// for the node picked in Announce, and puts the node's template in the box of a
// new message, with that node's own names already in it as plain text. Other blanks are filled in by whoever plays or schedules it:
// js/message-blanks.js.
//
// Loaded before app.js; uses messageText, nodeName, sounds_state
// and updateTtsCount only when called, on sites whose server sends messages.

const MESSAGE_SETTINGS = { club: "club name", callsign: "callsign" };
// The template as it was put in the box: text that is still this hasn't been touched.
let message_start = "";
let message_spot = false;

// What ``text`` comes to on Announce's node, or another one, with ``filled`` in its blanks:
// - words, and their length, where a blank still empty counts as one character and a repeater's gate counts callsigns spelled out; most: how long they may be
// - blanks: whether it has any, the node's own included; asks: those someone fills in; unfilled: those still empty
// - problem: what else stops it there; long: whether that is only its length; stray: whether it has a brace that is no part of a blank, so it can't be saved
// - callsign: whether there is one in it
// - stranger: a warning when it has another node's callsign and not its own, as a message written for another hub has
function wordsHere(text, node = sounds_state.node, filled = {}) {
  const { wording } = sounds_state.info;
  const gate = gateSpeaks(node); // js/repeater-announce.js
  // One that doesn't answer has a limit nobody knows.
  const most = !gate ? sounds_state.info.max_chars : sounds_state.repeater.silent ? Infinity : sounds_state.repeater.max_chars;
  const own = wording.nodes[node] || {};
  const oneLine = (typed) => typed.replace(/\s+/g, " ").trim();
  const given = new Map(Object.entries(filled).map(([name, value]) => [name, oneLine(value)]));
  const [missing, asks, unfilled] = [new Set(), new Set(), new Set()];
  let blanks = false;
  let spare = 0;
  const blank = new RegExp(wording.blank, "gu");
  const typed = oneLine(text);
  const words = oneLine(typed.replace(blank, (written, name) => {
    const key = name.toLowerCase();
    blanks = true;
    if (MESSAGE_SETTINGS[key]) {
      if (!own[key]) missing.add(key);
      return own[key] || written;
    }
    asks.add(key);
    if (given.get(key)) return given.get(key);
    unfilled.add(key);
    spare += [...written].length - 1;
    return written;
  }));
  const length = (gate ? spelledLength(words) : [...words].length) - spare;
  const unset = Object.keys(MESSAGE_SETTINGS).filter((key) => missing.has(key));
  const braced = [...asks].filter((key) => /[{}]/.test(given.get(key) || ""));
  let problem = "";
  let long = false;
  if (unset.length) {
    problem = `${nodeName(node)} has no ${unset.map((key) => MESSAGE_SETTINGS[key]).join(" or ")} set, so it can't say this. `
      + `An admin sets ${unset.join(" and ")} for ${node} in nodes.ini.`;
  } else if (braced.length) {
    problem = `What you fill in for ${braced.join(" and ")} can't have { or } in it.`;
  } else if (length > most) {
    long = true;
    problem = `This is ${unfilled.size ? "at least " : ""}${length - most} characters too long.`;
  }
  const known = Object.values(wording.nodes).map((node) => node.callsign).filter(Boolean);
  const callsign = new RegExp(wording.callsign).test(words) || known.some((call) => words.toUpperCase().includes(call));
  const stray = /[{}]/.test(typed.replace(blank, ""));
  const says = (call) => words.toUpperCase().includes(call);
  const other = own.callsign && !says(own.callsign)
    ? Object.keys(wording.nodes).find((id) => wording.nodes[id].callsign && says(wording.nodes[id].callsign)) : "";
  const stranger = other ? `It says ${wording.nodes[other].callsign}, but ${nodeName(node)}'s callsign is ${own.callsign}.` : "";
  return { words, length, most, blanks, asks: [...asks], unfilled: [...unfilled], problem, long, stray, callsign, stranger };
}

// Under a text box: the exact words when a blank makes them other than the box's, then what stops them or a reminder. ``count`` is the box's character count.
function previewWords(text, preview, count) {
  const { words, length, most, blanks, asks, problem, stray, callsign, stranger } = wordsHere(text);
  count.textContent = `${length} / ${most} characters${gateSpeaks() ? " with callsigns spelled out" : ""}${asks.length ? ", and what is filled in" : ""}`;
  const said = messageText("p", "message-said", "");
  said.append(messageText("span", "muted", `On ${nodeName(sounds_state.node)} it says: `), words);
  const notes = [];
  if (asks.length) notes.push(messageText("p", "muted", `It asks for ${asks.join(" and ")} each time it is played or scheduled.`));
  const braces = stray && sounds_state.info.wording.braces;
  if (braces) notes.push(messageText("p", "message-audio", `${braces[0].toUpperCase()}${braces.slice(1)}.`));
  else if (problem) notes.push(messageText("p", "message-audio", problem));
  else if (stranger) notes.push(messageText("p", "message-audio", stranger));
  else if (!callsign) notes.push(messageText("p", "muted", "There is no callsign in it. You can still play or save it."));
  preview.replaceChildren(...(blanks ? [said] : []), ...notes);
  preview.hidden = !words || !preview.children.length;
}

function wordsPreview() {
  return messageText("div", "message-preview small", "");
}

// ---- Announce's own box ----

// In place of app.js's updateTtsCount.
function showTypedWords() {
  const box = $("tts-text");
  let preview = $("tts-preview");
  if (!preview) {
    preview = Object.assign(wordsPreview(), { id: "tts-preview" });
    $("tts-count").after(preview, messageText("p", "hint", BLANKS_HINT)); // js/message-blanks.js
    box.addEventListener("focus", pickMessageSpot);
  }
  box.removeAttribute("maxlength"); // the limit is on the finished words
  previewWords(box.value, preview, $("tts-count"));
}

function startMessage() {
  const box = $("tts-text");
  // A blank this node has no setting for stays, and the preview names the setting.
  message_start = wordsHere(sounds_state.info.wording.nodes[sounds_state.node]?.template || "").words;
  message_spot = message_start.includes("…");
  box.value = message_start;
}

// Announce is on another node, or is being opened. Text someone typed stays.
function fitMessageNode() {
  if (!sounds_state.info?.messages) return;
  const box = $("tts-text");
  const opened = $("sounds-dialog").open;
  if (box.value === message_start || (!opened && !box.value.trim())) startMessage();
  if (!opened) return; // openSounds draws the rest
  updateTtsCount();
  renderSoundList();
}

// The … in a template is where the message goes, so the first visit to the box selects it.
function pickMessageSpot() {
  const box = $("tts-text");
  if (!message_spot || box.value !== message_start) return;
  message_spot = false;
  const at = box.value.indexOf("…");
  setTimeout(() => box.setSelectionRange(at, at + 1)); // after the click has placed the cursor
}
