// Fork feature (saved messages, #192). On a site with node
// roles, Announce lists saved messages by title, with their wording and
// length, and operators write, upload, edit and delete them. The server keeps
// the wording and renders the audio (asl_rm/messages.py); Play uses that audio,
// but on a repeater behind a gate, which speaks the wording (js/repeater-announce.js).
//
// Loaded before app.js, whose saveSound, uploadSound and renderSoundList come
// here when the server sends messages; uses its api, sounds_state,
// soundsStatus, ... only when called.

// Announce's fields, worded for messages. The stock page keeps index.html's.
function fitMessages() {
  for (const field of [$("tts-name"), $("sound-upload").elements.name]) {
    field.maxLength = 60;
    field.placeholder = "Title, for example Club meeting";
    field.setAttribute("aria-label", "Title");
    field.removeAttribute("pattern");
  }
  $("tts-save-btn").textContent = "Save as message";
  $("sound-list").previousElementSibling.textContent = "Saved messages";
  $("sound-upload-hint").textContent = `MP3 or WAV, up to ${sounds_state.info.max_upload_mb} MB and 10 minutes.`;
}

function messageText(tag, className, text) {
  return Object.assign(document.createElement(tag), { className, textContent: text });
}

function renderMessages(list) {
  fitMessages();
  const { shown, left } = playableHere(sounds_state.info.messages); // js/repeater-announce.js
  const note = left ? [messageText("p", "muted small", leftOutNote(left))] : [];
  if (shown.length || left) list.replaceChildren(...shown.map(messageRow), ...note);
  else list.replaceChildren(messageText("p", "muted small", "Nothing is saved yet."));
}

// Why a message doesn't play from its file, and what happens instead: one with wording can be spoken from it.
function messageAudio(item) {
  const { tts, can_save: saves } = sounds_state.info;
  const gone = item.audio === "missing" ? "Its audio is missing" : "Its audio isn't the one made from this wording";
  if (!item.text) return `${gone}, so it can't be played. Upload it again with the same title.`;
  if (!tts) return `${gone}, and text-to-speech isn't available to speak it.`;
  return `${gone}, so it is spoken from this wording when it plays.${saves ? " Press Edit, then Save, to make it again." : ""}`;
}

// A voice that was removed: what already has audio keeps it, and the rest is spoken in the first installed voice.
function messageVoice(item) {
  const { tts, voices } = sounds_state.info;
  if (!tts || !item.voice || voices.includes(item.voice)) return "";
  return `Its voice, ${voiceLabel(item.voice)}, isn't installed. New speech for it uses ${voiceLabel(voices[0])}.`;
}

function messageRow(item) {
  const row = messageText("div", "message", "");
  const gate = gateSpeaks(); // it speaks the wording itself, so the audio here doesn't matter: js/repeater-announce.js
  const changes = !sounds_state.repeater;
  const { words, blanks, asks, problem, stranger } = wordsHere(item.text); // as Announce's node says it: js/message-words.js
  const about = messageText("div", "message-about", "");
  about.append(messageText("strong", "message-title", item.title), " ",
    messageText("span", "muted small", gate || item.seconds == null ? "" : `${item.seconds}s`));
  if (item.text) about.append(messageText("p", "message-wording", words));
  else if (item.saved) about.append(messageText("p", "muted small", "No wording: a recording, or saved before wording was kept."));
  if (asks.length) about.append(messageText("p", "message-asks small", `Blanks to fill in: ${asks.join(", ")}`));
  const fresh = gate || blanks || item.audio !== "ok"; // new speech is made of it as it plays
  if (!gate && item.audio !== "ok") about.append(messageText("p", "message-audio small", messageAudio(item)));
  const silent = item.audio === "missing" && !item.text;
  // Wording with no blanks in it plays from its own file, however long, while that is there.
  const stopped = fresh && problem;
  if (stopped || stranger) about.append(messageText("p", "message-audio small", stopped || stranger));
  // One that plays from its own file needs no new speech.
  if (!gate && fresh && messageVoice(item)) about.append(messageText("p", "message-audio small", messageVoice(item)));
  const buttons = messageText("div", "message-buttons", "");
  const button = (label, onClick, disabled) => {
    const made = smallButton(label, onClick, disabled);
    made.setAttribute("aria-label", `${label} ${item.title}`);
    made.dataset.does = `${label} ${item.name}`;
    buttons.append(made);
  };
  if (!sounds_state.repeater?.why) button(asks.length ? "Play…" : "Play", () => playMessage(item), silent || Boolean(stopped));
  if (item.saved && schedulePlaces().length) button("Schedule…", () => scheduleMessage(item), silent); // js/message-schedule.js
  if (changes && item.saved && sounds_state.info.can_save) {
    button("Edit", () => editMessage(item));
    button("Delete", () => deleteMessage(item));
  }
  row.append(about, buttons);
  return row;
}

// The server's answer to every change carries the lists, and what is scheduled.
function takeMessages(result) {
  sounds_state.info.library = result.library;
  sounds_state.info.messages = result.messages;
  sounds_state.info.scheduled = result.scheduled;
  renderSoundList();
  showComingUp(); // js/message-schedule.js
}

// The status line is below the list, so it is brought into view when there is something to do about it.
function showSaved(text, result) {
  const note = savedNote(result); // js/message-schedule.js
  soundsStatus(text + note, Boolean(result.unsayable));
  if (note) $("sounds-status").scrollIntoView({ block: "center" });
}

// The saved message a title already stands for: "" for none, null when it is to be left alone.
function messageToReplace(title) {
  const same = title.toLowerCase();
  const found = sounds_state.info.messages.find((item) => item.saved && item.title.toLowerCase() === same);
  if (!found) return "";
  return confirm(`Replace the message "${found.title}"?${scheduledNote(found.name)}`) ? found.name : null;
}

async function saveMessage() {
  const title = $("tts-name").value.trim();
  const text = $("tts-text").value.trim();
  if (!title || !text) {
    soundsStatus("Type the text and a title first.", true);
    return;
  }
  const name = messageToReplace(title);
  if (name === null) return;
  soundsStatus("Saving…");
  $("tts-save-btn").disabled = true;
  try {
    const result = await api("/api/sounds/save", { method: "POST", body: { name, title, text, voice: $("tts-voice").value, speed: $("tts-speed").value, node: sounds_state.node } });
    takeMessages(result);
    startMessage();
    updateTtsCount();
    $("tts-name").value = "";
    showSaved(`Saved ${result.saved.title}. It can be played from the list.`, result);
  } catch (error) {
    soundsStatus(error.message, true);
  } finally {
    $("tts-save-btn").disabled = false;
  }
}

async function uploadMessage(form) {
  const file = form.elements.file.files[0];
  const title = form.elements.name.value.trim();
  if (!file || !title) return;
  const max = sounds_state.info.max_upload_mb;
  if (file.size > max * 1024 * 1024) {
    soundsStatus(`That file is over ${max} MB.`, true);
    return;
  }
  const name = messageToReplace(title);
  if (name === null) return;
  const data = new FormData();
  data.append("name", name.replace("announcements/", ""));
  data.append("title", title);
  data.append("file", file);
  const button = form.querySelector("button[type=submit]");
  button.disabled = true;
  soundsStatus(`Uploading and converting ${file.name}…`);
  try {
    const result = await api("/api/sounds/upload", { method: "POST", body: data });
    takeMessages(result);
    form.reset();
    showSaved(`Saved ${result.saved.title} (${result.saved.seconds}s). It can be played from the list.`, result);
  } catch (error) {
    soundsStatus(error.message, true);
  } finally {
    button.disabled = false;
  }
}

// The server words the question, as only it knows what is scheduled by now, and the yes goes back with the schedules it named.
async function deleteMessage(item, confirmed = null) {
  try {
    takeMessages(await api("/api/sounds/delete", { method: "POST", body: { name: item.name, ...(confirmed ? { confirmed } : { ask: true }) } }));
    soundsStatus(confirmed?.length ? `Deleted ${item.title} and its schedules.` : `Deleted ${item.title}.`);
  } catch (error) {
    if (error.data?.schedules) {
      if (confirm(error.data.confirm)) await deleteMessage(item, error.data.schedules);
      return;
    }
    soundsStatus(error.message, true);
  }
}

// ---- The editor ----

function messageDialog() {
  let dialog = document.getElementById("message-dialog");
  if (dialog) return dialog;
  dialog = document.createElement("dialog");
  dialog.id = "message-dialog";
  dialog.innerHTML = `
    <h2>Edit message</h2>
    <form>
      <label>Title <input name="title" maxlength="60" required></label>
      <label>Wording <textarea name="text" rows="5"></textarea></label>
      <p class="message-count hint"></p>
      <p class="message-blanks hint"></p>
      <div class="message-preview small"></div>
      <label>Voice <select name="voice"></select></label>
      <label>Speed <select name="speed"></select></label>
      <p class="message-note hint"></p>
      <div class="message-where"></div>
      <p class="form-error" role="alert"></p>
      <div class="dialog-actions"><button type="submit">Save</button></div>
    </form>`;
  const form = dialog.querySelector("form");
  form.querySelector(".message-blanks").textContent = BLANKS_HINT; // js/message-blanks.js
  form.elements.speed.append(...[...$("tts-speed").options].map((option) => new Option(option.text, option.value))); // Announce's own
  form.elements.text.addEventListener("input", () => countMessage(form));
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    storeMessage(dialog, form);
  });
  document.body.append(dialog);
  popup(dialog); // js/popups.js
  return dialog;
}

// As Announce's own menu names it: "en_US-amy-low" is "amy low".
function voiceLabel(name) {
  return name.replace(/^[a-z]{2}_[A-Z]{2}-/, "").replace(/-/g, " ");
}

function countMessage(form) {
  previewWords(form.elements.text.value, form.querySelector(".message-preview"), form.querySelector(".message-count"));
  const where = scheduledWhere(form.dataset.name, form.elements.text.value); // js/message-schedule.js
  form.querySelector(".message-where").replaceChildren(...[where].filter(Boolean));
}

function editMessage(item) {
  const dialog = messageDialog();
  const form = dialog.querySelector("form");
  const { tts, voices } = sounds_state.info;
  form.dataset.name = item.name;
  form.elements.title.value = item.title;
  form.elements.text.value = item.text;
  form.elements.text.required = Boolean(item.text);
  // A voice that was removed stays picked, so a new title alone changes nothing else.
  const gone = item.voice && !voices.includes(item.voice) ? [item.voice] : [];
  form.elements.voice.replaceChildren(...voices.map((name) => new Option(voiceLabel(name), name)),
    ...gone.map((name) => new Option(`${voiceLabel(name)} (not installed)`, name)));
  form.elements.voice.value = item.voice || $("tts-voice").value || voices[0] || "";
  form.elements.speed.value = item.speed || "";
  form.elements.text.readOnly = !tts;
  form.elements.voice.disabled = form.elements.speed.disabled = !tts;
  form.querySelector(".message-note").textContent = !tts
    ? "Only the title can be changed while text-to-speech isn't available."
    : item.text
      ? "New wording, a new voice or a new speed makes the audio again. Whatever is set to play this message plays the new one."
      : "This one has no wording. Type some to replace its audio with speech, or leave it empty to keep the audio.";
  form.querySelector(".form-error").textContent = "";
  countMessage(form);
  dialog.showModal();
}

async function storeMessage(dialog, form) {
  const failed = form.querySelector(".form-error");
  const button = form.querySelector("button[type=submit]");
  failed.textContent = "";
  button.disabled = true;
  button.textContent = "Saving…";
  try {
    const result = await api("/api/sounds/edit", {
      method: "POST",
      body: { name: form.dataset.name, title: form.elements.title.value, text: form.elements.text.value, voice: form.elements.voice.value, speed: form.elements.speed.value, node: sounds_state.node },
    });
    takeMessages(result);
    dialog.close();
    // The list was drawn again, so the button that opened this is gone; its like takes the focus.
    document.querySelector(`[data-does="Edit ${form.dataset.name}"]`)?.focus();
    showSaved(`Saved ${form.elements.title.value.trim()}.`, result);
  } catch (error) {
    failed.textContent = error.message;
  } finally {
    button.disabled = false;
    button.textContent = "Save";
  }
}
