// The Admin page's Web SDR tab (#394): the address in use and what was wrong with the setup when the dashboard started.
// It is there whenever asl-rm.ini has anything for the address, right or wrong, so a mistake shows here too. Nothing is
// set here: the address opens the page's security policy, so it stays in the file (ADR 0012).
//
// Check (#403) tries the address from this browser, as a viewer's would: the dashboard's server never connects to it. It
// runs only when pressed. js/web-sdr-check.js decides what it found.
//
// Bookmarks (#402) are the frequencies the dock names besides the site's repeaters. They are kept by the server, which checks
// them, and each change saves at once. The list works with a bad address too. js/admin-web-sdr-copy.js is the checklist to copy
// the Web SDR's own from.
//
// Loaded after js/pages.js, whose addPageTab lists it. Uses app.js's globals (state, $, api, smallButton), js/popups.js,
// js/admin-status.js's sysRows and the js/web-sdr-*.js scripts only when called.

// checks: every check this page makes (webSdrChecks), kept while the tab is closed, since they have to be some time apart.
// stop: ends the one that runs. bookmarks: the server's last answer. editing: the one in the form, or null for a new one.
// dirty: the form was changed since it opened.
const webSdrAdmin = { checks: null, stop: null, bookmarks: [], editing: null, dirty: false };

addPageTab("admin", {
  id: "web-sdr",
  label: "Web SDR",
  role: "admin",
  available: () => Boolean(state.boot.web_sdr_setup), // the server sends it to admins only
  build(panel) {
    const { url } = state.boot.web_sdr_setup;
    Object.assign(webSdrAdmin, { bookmarks: [], editing: null, dirty: false });
    webSdrCopying.ticks = null;
    panel.append(webSdrSetupSection(state.boot.web_sdr_setup));
    if (url) { // without one there is nothing to check, and the problems say why
      webSdrAdmin.checks ??= webSdrChecks(url, location.href, webSdrAnswers);
      panel.append(webSdrCheckSection(url));
    }
    panel.append(webSdrBookmarksSection(), webSdrBookmarkDialog(), webSdrCopyDialog());
  },
  async load(stale) {
    const { bookmarks } = await api("/api/bookmarks");
    if (!stale()) webSdrListBookmarks(bookmarks);
  },
  unsaved: () => (webSdrAdmin.dirty || webSdrCopyTicked() ? PAGE_DISCARD : ""), // the form goes with the tab
  leave() {
    webSdrAdmin.stop?.();
    webSdrAdmin.stop = null;
  },
});

function webSdrSetupSection({ url, problems }) {
  const heading = pageEl("h3", { id: "web-sdr-setup-title", textContent: "Setup" });
  // The demo's made-up one is on the dashboard itself, so its address comes without the dashboard's.
  const section = pageEl("section", { id: "web-sdr-setup", className: "site-section" }, heading,
    pageEl("p", {}, "Address: ", url ? pageEl("code", { textContent: new URL(url, location.href).href }) : "none in use, so the Web SDR is off"));
  section.setAttribute("aria-labelledby", heading.id);
  if (problems.length) {
    section.append(pageEl("h4", { textContent: "Problems" }),
      pageEl("ul", { className: "web-sdr-problems" }, ...problems.map((text) => pageEl("li", { textContent: text }))));
  } else {
    section.append(pageEl("p", { textContent: "No problems found." }));
  }
  section.append(pageEl("p", { className: "hint", textContent: "Set in asl-rm.ini, under [web_sdr], and checked as the dashboard starts. Restart the dashboard after a change." }));
  return section;
}

function webSdrCheckSection(url) {
  const { checks } = webSdrAdmin;
  const heading = pageEl("h3", { id: "web-sdr-check-title", textContent: "Check" });
  const found = pageEl("div", { className: "web-sdr-found" });
  found.setAttribute("role", "status");
  const section = pageEl("section", { id: "web-sdr-check", className: "site-section" }, heading);
  section.setAttribute("aria-labelledby", heading.id);
  if (checks.mixed) { // known already, and a check would find nothing else
    found.append(webSdrFindsLine("mixed"));
    section.append(found);
    return section;
  }
  const button = pageEl("button", { type: "button", textContent: "Check" });
  button.addEventListener("click", () => {
    if (webSdrAdmin.stop) return;
    button.setAttribute("aria-disabled", "true"); // not disabled, which would take the keyboard off it
    found.replaceChildren(pageEl("p", { textContent: "Checking…" }));
    const stop = checks.run(({ outcome, link, band }) => {
      webSdrAdmin.stop = null;
      button.removeAttribute("aria-disabled");
      found.replaceChildren(webSdrFindsLine(outcome, link));
      if (outcome !== "works") return;
      found.append(sysRows(webSdrFacts(link, band)));
      if (webSdrPrivate(url, location.href)) found.append(pageEl("p", { textContent: "This is a private address: only people on that network can reach it." }));
    });
    webSdrAdmin.stop = () => { // a copy takes its place
      stop();
      button.removeAttribute("aria-disabled");
      found.replaceChildren();
    };
  });
  section.append(pageEl("p", { className: "hint", textContent: "Connects to the Web SDR from this browser, as a viewer's does, and disconnects as soon as it knows how that went. It can take up to half a minute." }),
    button, found);
  return section;
}

// An outcome in words, red where the setup is what has to change.
function webSdrFindsLine(outcome, link) {
  return pageEl("p", { className: WEB_SDR_RIGHT.has(outcome) ? "" : "form-error", textContent: webSdrFinds(outcome, link) });
}

// Whether a plain web request to the address gets an answer, for webSdrChecks. The answer is another site's, which the page
// may not read, but that there is one is all it takes. Nothing of this site goes along.
//
// An answer that leads on to another address fails, since the page's policy opens for this one only. But then the browser
// reports the policy, which it doesn't where nothing answered. Some report it just after the request has failed.
function webSdrAnswers(address, said) {
  const over = new AbortController();
  const { signal } = over;
  const { origin } = new URL(address);
  document.addEventListener("securitypolicyviolation", ({ blockedURI }) => blockedURI.startsWith(origin) && said(true), { signal });
  fetch(address, { mode: "no-cors", credentials: "omit", referrerPolicy: "no-referrer", cache: "no-store", signal })
    .then(() => said(true), () => setTimeout(said, 300, false));
  return () => over.abort();
}

// ---- Bookmarks ----

function webSdrBookmarksSection() {
  const heading = pageEl("h3", { id: "web-sdr-bookmarks-title", textContent: "Bookmarks" });
  const add = pageEl("button", { type: "button", id: "web-sdr-bookmark-add", textContent: "Add bookmark", disabled: true }); // until the list is there
  add.addEventListener("click", () => webSdrEditBookmark(null));
  const section = pageEl("section", { id: "web-sdr-bookmarks", className: "site-section" }, heading,
    pageEl("p", { className: "hint", textContent: "Other frequencies to name in the dock, below your repeaters. Each change saves at once, and dashboards that are open get it when they next load." }),
    pageEl("div", { className: "web-sdr-bookmark-ways" }, add, ...webSdrCopyButton()), pageEl("div", { id: "web-sdr-bookmarks-table", className: "page-table" }));
  section.setAttribute("aria-labelledby", heading.id);
  return section;
}

function webSdrListBookmarks(bookmarks) {
  webSdrAdmin.bookmarks = bookmarks;
  $("web-sdr-bookmark-add").disabled = false;
  $("web-sdr-copy").disabled = Boolean($("web-sdr-copy").dataset.off);
  const repeaters = webSdrRepeaters();
  const table = pageTable("Name", "Frequency", "Mode", pageEl("span", { className: "visually-hidden", textContent: "Edit or delete" }));
  const body = table.createTBody();
  for (const bookmark of bookmarks) {
    const { name, frequency, mode } = bookmark;
    const on = webSdrOnRepeater(frequency, repeaters)?.names;
    const why = on ? [pageEl("span", { className: "web-sdr-unshown", textContent: `Not shown: ${on.join(" and ")} ${on.length > 1 ? "are" : "is"} on this frequency` })] : [];
    const buttons = [["Edit", () => webSdrEditBookmark(bookmark)], ["Delete", () => webSdrDeleteBookmark(bookmark)]].map(([label, act]) => {
      const button = smallButton(label, act);
      button.setAttribute("aria-label", `${label} ${name}, ${webSdrChannel(frequency)}`); // two can have one name
      return button;
    });
    body.insertRow().append(
      pageEl("td", { className: "web-sdr-bookmark-name" }, name, ...why),
      pageEl("td", { className: "web-sdr-bookmark-channel", textContent: webSdrChannel(frequency) }),
      pageEl("td", { className: "web-sdr-bookmark-mode", textContent: webSdrModeOf(null, mode).name }),
      pageEl("td", { className: "row-actions" }, ...buttons),
    );
  }
  // The buttons are new ones: the keyboard stays on the one it was on, or goes to Add when its bookmark is gone.
  const place = $("web-sdr-bookmarks-table");
  const focused = place.contains(document.activeElement) && document.activeElement.getAttribute("aria-label");
  place.replaceChildren(bookmarks.length ? table : pageEl("p", { className: "muted", textContent: "No bookmarks yet." }));
  if (focused) ([...place.querySelectorAll("button")].find((button) => button.getAttribute("aria-label") === focused) ?? $("web-sdr-bookmark-add")).focus();
}

function webSdrDeleteBookmark({ name, frequency, mode }) {
  if (!confirm(`Delete the bookmark ${name}, ${webSdrChannel(frequency)}?`)) return;
  pageLoad(async (stale) => {
    let gone;
    try {
      gone = await api(`/api/bookmarks/${frequency}`, { method: "DELETE", body: { was: { name, mode } } });
    } catch (error) {
      if (error.data?.bookmarks && !stale()) webSdrListBookmarks(error.data.bookmarks); // another admin changed it: what it is now
      if (error.status !== 404) throw error;
      gone = await api("/api/bookmarks"); // another admin was first
    }
    if (!stale()) webSdrListBookmarks(gone.bookmarks);
  });
}

function webSdrBookmarkDialog() {
  const dialog = pageEl("dialog", { id: "web-sdr-bookmark-dialog" });
  dialog.setAttribute("aria-labelledby", "web-sdr-bookmark-title");
  dialog.innerHTML = `
    <form id="web-sdr-bookmark-form">
      <h2 id="web-sdr-bookmark-title"></h2>
      <label>Name <input name="name" autocomplete="off" required></label>
      <label>Frequency in MHz <input name="frequency" autocomplete="off" inputmode="decimal" placeholder="146.520" required></label>
      <label>Mode <select name="mode"></select></label>
      <p id="web-sdr-bookmark-error" class="form-error" role="alert"></p>
      <div class="dialog-actions"><button type="submit"></button></div>
    </form>`;
  const form = dialog.querySelector("form");
  form.addEventListener("input", () => {
    webSdrAdmin.dirty = true;
    $("web-sdr-bookmark-error").textContent = "";
  });
  form.addEventListener("submit", webSdrSaveBookmark);
  popup(dialog, { unsaved: () => webSdrAdmin.dirty });
  dialog.addEventListener("close", () => { webSdrAdmin.dirty = false; });
  return dialog;
}

function webSdrEditBookmark(bookmark) {
  const form = $("web-sdr-bookmark-form");
  webSdrAdmin.editing = bookmark;
  form.reset();
  $("web-sdr-bookmark-title").textContent = bookmark ? "Edit bookmark" : "Add bookmark";
  const mode = bookmark?.mode ?? WEB_SDR_FM.key;
  // One of the Web SDR's own that isn't offered stays what it is, unless another is picked.
  const offered = WEB_SDR_MODES.some(({ key }) => key === mode) ? WEB_SDR_MODES : [...WEB_SDR_MODES, webSdrModeOf(null, mode)];
  form.mode.replaceChildren(...offered.map(({ key, name }) => new Option(name, key)));
  form.mode.value = mode;
  form.elements.name.value = bookmark?.name ?? ""; // form.name is the form's own
  form.frequency.value = bookmark ? webSdrChannel(bookmark.frequency) : "";
  $("web-sdr-bookmark-error").textContent = "";
  form.querySelector("[type=submit]").textContent = bookmark ? "Save changes" : "Add bookmark";
  $("web-sdr-bookmark-dialog").showModal();
}

// What the server says is wrong, where more follows.
function webSdrSentence(text) {
  return `${text[0].toUpperCase()}${text.slice(1)}.`;
}

// What is wrong with it is the server's to say: a frequency that isn't one goes to it as null.
async function webSdrSaveBookmark(event) {
  event.preventDefault();
  const form = event.target;
  const dialog = form.closest("dialog");
  const { editing } = webSdrAdmin;
  const body = { name: form.elements.name.value, frequency: webSdrHertz(form.frequency.value), mode: form.mode.value };
  const submit = form.querySelector("[type=submit]");
  submit.disabled = true;
  let saved;
  try {
    saved = editing ? await api(`/api/bookmarks/${editing.frequency}`, { method: "PUT", body: { ...body, was: { name: editing.name, mode: editing.mode } } })
      : await api("/api/bookmarks", { method: "POST", body });
  } catch (error) {
    const now = error.data?.bookmarks;
    let more = "";
    if (now && dialog.isConnected) { // another admin changed it: what was typed stays, and can take the place of what it is now
      webSdrListBookmarks(now);
      const there = now.find(({ frequency }) => frequency === editing.frequency);
      webSdrAdmin.editing = there;
      more = ` It is ${there.name}, ${webSdrModeOf(null, there.mode).name} now. Save again to change that.`;
    }
    form.querySelector("#web-sdr-bookmark-error").textContent = more ? webSdrSentence(error.message) + more : error.message;
    if (error.status === 404 && dialog.isConnected) pageLoad(); // another admin deleted or moved it: the list is old
    return;
  } finally {
    submit.disabled = false;
  }
  if (!dialog.isConnected) return; // another tab was opened meanwhile
  dialog.close();
  webSdrListBookmarks(saved.bookmarks);
}
