// Announce on one repeater (#154), from its ⋯ (js/verbs.js). It plays on that repeater's own radio only, and has Speak,
// Play, Schedule… and Coming up (#372, js/message-schedule.js) but no saving, editing or uploading: those stay in a hub's
// Announce. Coming up shows also on one that can't speak, so that what is there can be removed. While its gate doesn't
// answer nothing can be played, but a message can be scheduled (#373).
//
// A repeater that isn't on the dashboard's own Asterisk speaks through its gate, in its own voice, so Voice and Speed are
// left out there, and so are saved sounds without wording. Its limit is on the words as the voice gets them, with
// callsigns spelled out. What it can do is asked as the dialog opens (asl_rm/repeater_announce_api.py), and one that
// can't speak says why.
//
// sounds_state.repeater holds that: null on any other node, else {asking, gate, max_chars, why, silent}.
//
// Loaded before app.js; uses its globals (api, $, sounds_state, updateTtsCount, renderSoundList), nodeLabel, networkNode and
// messages.js's messageText only when called. advanced.js's announceOn calls it; the stock page never does.

async function fitRepeater(node) {
  const repeater = networkNode(node)?.role === "repeater" ? { asking: true, gate: false, max_chars: 0, why: "" } : null;
  sounds_state.repeater = repeater;
  drawRepeater(node);
  if (!repeater) return;
  let offer;
  try {
    offer = await api(`/api/sounds/repeater?node=${encodeURIComponent(node)}`);
  } catch (error) {
    offer = { why: error.message };
  }
  if (sounds_state.repeater !== repeater) return; // opened again meanwhile
  Object.assign(repeater, offer, { asking: false });
  drawRepeater(node);
}

function drawRepeater(node) {
  const { repeater, info } = sounds_state;
  const [scope, when] = ["sound-scope", "sound-mode"].map((name) => $("sounds-dialog").querySelector(`input[name=${name}]`).closest("fieldset"));
  const mute = Boolean(repeater && (repeater.asking || repeater.why));
  scope.hidden = Boolean(repeater);
  when.hidden = mute;
  $("sound-list").closest("section").hidden = mute && !repeater.silent;
  for (const id of ["tts-voice", "tts-speed"]) $(id).closest("label").hidden = Boolean(repeater?.gate);
  repeaterNote(scope, repeaterWords(node));
  if (!repeater) return; // openSounds drew the rest
  scope.querySelector("input[value=local]").checked = true;
  $("tts").hidden = mute || !(repeater.gate || info.tts);
  $("tts-off").hidden = mute || repeater.gate || info.tts;
  $("tts-save").hidden = $("sound-upload").hidden = true;
  updateTtsCount();
  renderSoundList();
}

function repeaterWords(node) {
  const { repeater } = sounds_state;
  if (!repeater) return [];
  const name = nodeLabel(node) || node;
  if (repeater.asking) return [`Asking what ${name} can play…`];
  const hub = "To reach every linked repeater, announce on the hub.";
  if (repeater.why) {
    const now = repeater.silent ? "now. A message can still be scheduled." : "alone.";
    return [`${repeater.why.replace(/\.$/, "")}. So nothing can be announced on it ${now}`, hub];
  }
  return [`Plays on ${name}'s own radio only. ${hub} Messages are saved, edited and uploaded there too.`,
    ...(repeater.gate ? ["Spoken in the repeater's own voice, which takes a few seconds to get ready."] : [])];
}

function repeaterNote(scope, lines) {
  let note = $("sounds-repeater");
  if (!note) {
    note = messageText("div", "hint", "");
    note.id = "sounds-repeater";
    note.setAttribute("role", "status");
    scope.before(note);
  }
  note.replaceChildren(...lines.map((line) => messageText("p", "", line)));
  note.hidden = !lines.length;
}

// Whether ``node`` is the one Announce is on, and its gate does the speaking.
function gateSpeaks(node = sounds_state.node) {
  return Boolean(sounds_state.repeater?.gate) && node === sounds_state.node;
}

// The saved messages Announce's node can play, and how many it can't.
function playableHere(items) {
  const shown = gateSpeaks() ? items.filter((item) => item.text) : items;
  return { shown, left: items.length - shown.length };
}

function leftOutNote(left) {
  const [are, them] = left === 1 ? ["1 saved sound has", "it isn't"] : [`${left} saved sounds have`, "they aren't"];
  return `${are} no wording, so ${them} listed: ${nodeLabel(sounds_state.node) || sounds_state.node} speaks words, but can't play the dashboard's recordings.`;
}

const SPELLED = { "Ø": "0", "/": "slash", "-": "dash" };

// How long ``words`` are as the gate gets them: QST and callsigns letter by letter, as NodeWords.said in asl_rm/wording.py
// has them. The server counts again before it plays.
function spelledLength(words) {
  const { wording } = sounds_state.info;
  const set = Object.values(wording.nodes).map((node) => node.callsign).filter(Boolean).sort((a, b) => b.length - a.length);
  const anyCase = ["QST", ...set].map((call) => [...call].map((ch) => (/[A-ZØ]/.test(ch) ? `[${ch}${ch.toLowerCase()}]` : ch)).join(""));
  const pattern = new RegExp(`${wording.callsign}|\\b(?:${anyCase.join("|")})\\b`, "g");
  const spoken = words.normalize("NFC");
  return [...spoken.replace(pattern, (call, at) => {
    const parts = [...call.toUpperCase()].map((ch) => SPELLED[ch] || ch);
    return parts.join(", ") + (parts.at(-1) === "A" && /^\s+[^\s.,;:!?…]/.test(spoken.slice(at + call.length)) ? "," : "");
  })].length;
}
