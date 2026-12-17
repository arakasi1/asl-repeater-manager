// Fork feature (messages with blanks, arakasi1/sm-elite#197). Saved and typed
// messages can have blanks such as {event}. Playing or scheduling one asks for
// each, once, and shows the finished words first. The server fills them in
// again and takes none left empty (smelite/wording.py).
//
// Loaded before app.js; uses popups.js's popup, messages.js's messageText and
// message-words.js's wordsHere only when called, on sites whose server sends
// messages.

const BLANKS_HINT = "For a part that changes each time, write a blank such as {event} or {time}. Playing or scheduling the message asks for it. "
  + "{club} and {callsign} are filled in by themselves, for a message that plays on hubs of different clubs.";

// One field per blank in ``box``, named after it.
function blankFields(box, names) {
  box.replaceChildren(...names.map((name) => {
    const label = messageText("label", "", `${name[0].toUpperCase()}${name.slice(1)} `);
    const input = Object.assign(document.createElement("input"), { type: "text", autocomplete: "off", maxLength: sounds_state.info.max_chars });
    input.dataset.blank = name;
    label.append(input);
    return label;
  }));
}

function filledBlanks(box) {
  return Object.fromEntries([...box.querySelectorAll("input[data-blank]")].map((input) => [input.dataset.blank, input.value]));
}

// What is still to be filled in, as a sentence; "" when nothing is.
function blanksLeft(names) {
  return names.length ? `Fill in ${names.join(" and ")}.` : "";
}

// For a schedule's line: " (event: Club meeting, time: 19:00)".
function filledNote(words) {
  return words ? ` (${Object.entries(words).map((pair) => pair.join(": ")).join(", ")})` : "";
}

function blanksDialog() {
  let dialog = document.getElementById("message-blanks-dialog");
  if (dialog) return dialog;
  dialog = document.createElement("dialog");
  dialog.id = "message-blanks-dialog";
  dialog.innerHTML = `
    <h2></h2>
    <form>
      <div class="blank-fields"></div>
      <div class="message-preview small" aria-live="polite"></div>
      <p class="form-error" role="alert"></p>
      <div class="dialog-actions"><button type="submit">Play</button></div>
    </form>`;
  document.body.append(dialog);
  popup(dialog); // js/popups.js
  return dialog;
}

// Before ``text`` plays on Announce's node: what its blanks are filled in with, null when the dialog is closed instead.
// Without blanks there is nothing to ask.
function askForBlanks(title, text) {
  const { asks } = wordsHere(text);
  if (!asks.length) return Promise.resolve({});
  const dialog = blanksDialog();
  const form = dialog.querySelector("form");
  const box = form.querySelector(".blank-fields");
  const failed = form.querySelector(".form-error");
  const now = () => wordsHere(text, sounds_state.node, filledBlanks(box));
  const show = () => {
    const { words, problem } = now();
    const said = messageText("p", "message-said", "");
    said.append(messageText("span", "muted", `On ${nodeName(sounds_state.node)} it says: `), words);
    form.querySelector(".message-preview").replaceChildren(said, ...(problem ? [messageText("p", "message-audio", problem)] : []));
    failed.textContent = "";
  };
  dialog.querySelector("h2").textContent = title;
  blankFields(box, asks);
  show();
  return new Promise((resolve) => {
    let answer = null;
    form.oninput = show;
    form.onsubmit = (event) => {
      event.preventDefault();
      const { unfilled, problem } = now();
      failed.textContent = blanksLeft(unfilled) || problem;
      if (failed.textContent) {
        [...box.querySelectorAll("input")].find((input) => unfilled.includes(input.dataset.blank))?.focus();
        return;
      }
      answer = filledBlanks(box);
      dialog.close();
    };
    dialog.addEventListener("close", () => resolve(answer), { once: true });
    dialog.showModal();
  });
}

async function playMessage(item) {
  const words = await askForBlanks(`Play "${item.title}"`, item.text);
  if (words) playSound(item.name, item.title, words);
}
