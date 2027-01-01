// The Admin page's checklist of the Web SDR's own bookmarks (#404), opened from the Web SDR tab's list. It reads them from this
// browser, as Check does, and hangs up before it shows them. Nothing starts ticked, and nothing changes that wasn't ticked: the
// server takes the whole copy or none of it. js/web-sdr-copy.js reads, sorts and keeps the ticks; this draws them.
//
// Loaded after js/popups.js. Uses js/admin-web-sdr.js, js/pages.js and the js/web-sdr-*.js scripts only when called.

// ticks: webSdrCopyTicks, while there is a checklist. band: of what band it is, in words. saving: a copy is on its way.
const webSdrCopying = { ticks: null, band: "", saving: false };

// The button that opens it and what came of the last copy. Where there is nothing to connect to, it says why it is off.
function webSdrCopyButton() {
  const { checks } = webSdrAdmin;
  const off = !checks ? "Copying from the Web SDR is off until its address is right: see Setup above." : checks.mixed ? webSdrFinds("mixed") : "";
  const button = pageEl("button", { type: "button", className: "ghost", id: "web-sdr-copy", textContent: "Copy from the Web SDR…", disabled: true }); // until the list is there
  button.dataset.off = off ? "yes" : "";
  button.addEventListener("click", webSdrCopyOpen);
  const said = pageEl("p", { id: "web-sdr-copied", className: off ? "hint" : "", textContent: off });
  said.setAttribute("role", "status");
  return [button, said];
}

function webSdrCopyDialog() {
  const dialog = pageEl("dialog", { id: "web-sdr-copy-dialog" });
  dialog.setAttribute("aria-labelledby", "web-sdr-copy-title");
  dialog.innerHTML = `
    <h2 id="web-sdr-copy-title">Copy from the Web SDR</h2>
    <div class="web-sdr-copy-body">
      <p id="web-sdr-copy-said" role="status" tabindex="-1"></p>
      <div id="web-sdr-copy-stage"></div>
    </div>
    <div class="web-sdr-copy-foot" hidden>
      <p id="web-sdr-copy-error" class="form-error" role="alert"></p>
      <p id="web-sdr-copy-room" role="status"></p>
      <button type="button" id="web-sdr-copy-go"></button>
    </div>`;
  dialog.querySelector("#web-sdr-copy-go").addEventListener("click", webSdrCopySend);
  popup(dialog, { unsaved: webSdrCopyTicked });
  dialog.addEventListener("close", () => {
    webSdrAdmin.stop?.();
    webSdrAdmin.stop = webSdrCopying.ticks = null;
    $("web-sdr-copy-stage").replaceChildren(); // it can be very long
  });
  return dialog;
}

// Whether closing it would lose something.
function webSdrCopyTicked() {
  return Boolean(webSdrCopying.ticks?.ticked.length);
}

function webSdrCopyOpen() {
  $("web-sdr-copied").textContent = "";
  $("web-sdr-copy-dialog").showModal();
  webSdrCopyFrom("");
}

// What the dialog says, and what is below it. Whatever had the keyboard can be gone, and then it goes to the words.
function webSdrCopyStage(said, ...below) {
  const error = pageEl("span", { className: "form-error", textContent: said.wrong ?? "" });
  $("web-sdr-copy-said").replaceChildren(...(said.wrong ? [error, " "] : []), said.text ?? "");
  $("web-sdr-copy-stage").replaceChildren(...below);
  document.querySelector(".web-sdr-copy-foot").hidden = !webSdrCopying.ticks || !below.length;
  if (!$("web-sdr-copy-dialog").contains(document.activeElement)) $("web-sdr-copy-said").focus();
}

// Reads a radio's, or asks which where there are several and none was picked.
function webSdrCopyFrom(radio) {
  webSdrAdmin.stop?.(); // a check that runs: there is one connection at a time
  webSdrCopying.ticks = null;
  webSdrCopyStage({ text: "Reading the Web SDR's bookmarks…" });
  webSdrAdmin.stop = webSdrCopyRead(webSdrAdmin.checks, radio, ({ words, outcome, radios, band, link }) => {
    webSdrAdmin.stop = null;
    if (radios) {
      const buttons = radios.map(({ id, name }) => {
        const button = pageEl("button", { type: "button", className: "ghost", textContent: name });
        button.addEventListener("click", () => webSdrCopyFrom(id));
        return button;
      });
      webSdrCopyStage(words ? { wrong: words } : { text: `The Web SDR has ${radios.length} radios. Whose bookmarks do you want to see?` },
        pageEl("div", { className: "web-sdr-copy-radios" }, ...buttons));
    } else if (words) {
      const again = pageEl("button", { type: "button", className: "ghost", textContent: "Try again" });
      again.addEventListener("click", () => webSdrCopyFrom(radio));
      webSdrCopyStage(WEB_SDR_RIGHT.has(outcome) ? { text: words } : { wrong: words }, again);
    } else {
      webSdrCopying.band = [band.name, webSdrRange(band)].filter(Boolean).join(", ");
      webSdrCopying.ticks = webSdrCopyTicks(link, band, webSdrAdmin.bookmarks, webSdrRepeaters());
      webSdrCopyList(link);
    }
  });
}

function webSdrCopyList(link) {
  const { ticks, band } = webSdrCopying;
  const { sorted } = ticks;
  const { fresh, differ } = sorted;
  const counts = webSdrCopyCounts(sorted);
  const boxes = new Map(); // by entry
  const paint = () => {
    const ticked = new Set(ticks.ticked);
    for (const [entry, box] of boxes) box.checked = ticked.has(entry);
    webSdrCopyPaint();
  };
  const row = (entry) => {
    const { name, frequency, mode, text, cut, was, rivals } = entry;
    const box = pageEl("input", { type: "checkbox" });
    boxes.set(entry, box);
    box.addEventListener("change", () => {
      ticks.turn(entry);
      paint();
    });
    const notes = [
      was && `In the list as ${was.name}, ${webSdrModeOf(link, was.mode).name}`,
      text && `${text} on the Web SDR`,
      cut && `Its name is cut to ${WEB_SDR_NAME} characters`,
      rivals > 1 && `One of ${rivals} on this frequency: only one can be ticked`,
    ].filter(Boolean);
    return pageEl("li", {}, pageEl("label", { className: "web-sdr-own" }, box,
      pageEl("span", { className: "web-sdr-own-name", textContent: name }),
      pageEl("span", { className: "web-sdr-own-channel", textContent: webSdrChannel(frequency) }),
      pageEl("span", { className: "web-sdr-own-mode", textContent: webSdrModeOf(link, mode).name }),
      ...(notes.length ? [pageEl("span", { className: "web-sdr-own-notes" }, ...notes.map((note) => pageEl("span", { textContent: note })))] : [])));
  };
  const group = (title, entries, ...above) => (entries.length
    ? [pageEl("fieldset", { className: "web-sdr-copy-group" }, pageEl("legend", { textContent: `${title} (${entries.length})` }), ...above, pageEl("ul", {}, ...entries.map(row)))] : []);
  const all = smallButton("Select all new", () => {
    ticks.all();
    paint();
  });
  const any = fresh.length + differ.length > 0;
  const said = any ? `From ${band}.` : counts.length ? `There is nothing to copy from ${band}.` : `The Web SDR has no bookmarks of its own on ${band}.`;
  webSdrCopyStage({ text: said },
    ...(counts.length ? [pageEl("ul", { className: "web-sdr-copy-counts" }, ...counts.map((text) => pageEl("li", { textContent: text })))] : []),
    ...group("New", fresh, all),
    ...group("Different in the list", differ, pageEl("p", { className: "hint", textContent: "A tick takes the Web SDR's name and mode in place of what is in the list." })));
  document.querySelector(".web-sdr-copy-foot").hidden = !any;
  $("web-sdr-copy-error").textContent = "";
  paint();
}

// How much room there is, and whether what is ticked can be copied.
function webSdrCopyPaint() {
  const { ticks } = webSdrCopying;
  const count = ticks.ticked.length;
  $("web-sdr-copy-room").textContent = ticks.words;
  const go = $("web-sdr-copy-go");
  go.textContent = count ? `Copy ${count} bookmark${count === 1 ? "" : "s"}` : "Copy";
  go.disabled = !ticks.right;
}

async function webSdrCopySend() {
  const { ticks, band, saving } = webSdrCopying;
  if (saving || !ticks?.right) return;
  const count = ticks.ticked.length;
  webSdrCopying.saving = true;
  $("web-sdr-copy-error").textContent = "";
  let saved = null;
  let failed = null;
  try {
    saved = await api("/api/bookmarks/copy", { method: "POST", body: { bookmarks: ticks.sent, band } });
  } catch (error) {
    failed = error;
  } finally {
    webSdrCopying.saving = false;
  }
  if (!$("web-sdr-copy-dialog")) return; // another tab was opened meanwhile
  const now = saved?.bookmarks ?? failed.data?.bookmarks;
  if (now) webSdrListBookmarks(now);
  const open = webSdrCopying.ticks === ticks; // it can have been closed, and opened again
  if (saved) {
    $("web-sdr-copied").textContent = `Copied ${count} bookmark${count === 1 ? "" : "s"}.`;
    if (open) $("web-sdr-copy-dialog").close();
  } else if (open) {
    if (now) { // the list isn't what was ticked from: the same checklist against the one there is
      ticks.changed(now);
      webSdrCopyList(ticks.link);
    }
    $("web-sdr-copy-error").textContent = `${failed.message[0].toUpperCase()}${failed.message.slice(1)}.${now ? " Look again at what is ticked." : ""}`;
  }
}
