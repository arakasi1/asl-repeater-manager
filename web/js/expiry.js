// Fork fix (login expiry, #107). A login lasts a fixed time,
// and the page only learns who is logged in from the startup data, so an open
// tab used to keep showing the user's name and controls after the server had
// let the login go. Three things now notice: a request refused with 401 while
// the page thinks someone is logged in, the login's end time (login_expires in
// the startup data), and the live connection closing, which the server does
// when its login ends (#323). Each one asks the startup data;
// only an answer with nobody logged in counts, since a logged-in viewer is
// refused operator actions with 401 too, and the page's clock may be off.
// The page then reloads, which is the logged-out view (the login screen with
// public = none), and opens the login dialog with a note. Logging in reloads
// again; nothing is sent again by itself.
//
// Fork fix (unsaved work, #125): a reload skips the prompts a
// dialog shows before discarding typed work, so while an open dialog holds
// unsaved work (popupUnsaved), the page says so in that dialog and reloads
// only once it closes. A refused action meanwhile fails with the expired note.
//
// Loaded before app.js, and uses its globals (state, api, $, loggedIn, loginRequired),
// js/netmap-only.js's netmapOnly and js/pages.js's pageHoldsLogin only when called.

const LOGIN_EXPIRED_KEY = "asl-rm-login-expired";
const LOGIN_EXPIRED_TEXT = "Your login has expired. Log in again.";
// After the end time has passed, how often to ask again while the server still says logged in.
const LOGIN_RECHECK_MS = 60000;

let loginCheck = null;
let loginRecheckAt = 0;
// The dialog, or page, whose unsaved work holds off the reload, once the login is gone.
let loginHeldBy = null;

// Called with a refused request's status. Resolves when the page should carry
// on as before. Once the login is gone it never resolves while the page
// reloads, since the caller's error would only flash up first; while unsaved
// work holds off the reload, it throws the expired note for the caller to show.
async function checkLogin(status) {
  if (status !== 401 || !loggedIn()) return;
  if (await askLoginStillValid()) return;
  if (loginHeldBy) throw new Error(LOGIN_EXPIRED_TEXT);
  await new Promise(() => {});
}

// A refused download, read with fetch rather than api(): checks the login as api() does, then throws the server's error.
async function throwRefused(response) {
  await checkLogin(response.status);
  const data = await response.json().catch(() => ({}));
  throw new Error(data.error || `request failed (${response.status})`);
}

// One question to the server at a time, however many refusals and ticks ask.
function askLoginStillValid() {
  loginCheck ||= loginStillValid().finally(() => { loginCheck = null; });
  return loginCheck;
}

// The live connection closed. Bound so a hung startup request cannot block connecting again; a late answer still counts.
function loginStandsAfterClose() {
  return Promise.race([askLoginStillValid(), new Promise((resolve) => setTimeout(resolve, 5000, true))]);
}

async function loginStillValid() {
  let boot;
  try {
    boot = await api("/api/bootstrap");
  } catch {
    return true; // the server can't be asked; the next refusal or tick asks again
  }
  if (boot.user) {
    state.boot.login_expires = boot.login_expires; // another tab may have logged in again
    return true;
  }
  if (!boot.web_sdr) webSdrEnd(); // js/web-sdr-dock.js: whoever isn't logged in may not have it
  loginExpired();
  return false;
}

// Every refusal and tick that finds the login gone comes here; only the first one acts.
function loginExpired() {
  if (loginHeldBy) return;
  holdOffOrReload();
}

function holdOffOrReload() {
  const dialog = [...document.querySelectorAll("dialog[open]")].find(popupUnsaved);
  // Fork feature (Admin page, #298): unsaved edits in a page's tab hold it off too (js/pages.js).
  loginHeldBy = dialog || (pageHoldsLogin() ? $("page") : null);
  if (loginHeldBy && !dialog) return;
  if (!dialog) {
    sessionStorage.setItem(LOGIN_EXPIRED_KEY, "1");
    location.reload();
    return;
  }
  if (!dialog.querySelector(".login-expired-note")) {
    const note = document.createElement("p");
    note.className = "login-expired-note";
    note.setAttribute("role", "alert");
    note.textContent = "Your login has expired. Copy anything here you want to keep before closing; the page then reloads so you can log in again.";
    const x = dialog.querySelector(":scope > .popup-x");
    if (x) x.after(note);
    else dialog.prepend(note);
  }
  // Its own buttons still ask before discarding; whichever way it closes, look again.
  dialog.addEventListener("close", holdOffOrReload, { once: true });
}

// Watches the login's end time, and after a reload shows the note when the login ran out.
function wireLoginExpiry() {
  if (sessionStorage.getItem(LOGIN_EXPIRED_KEY)) {
    sessionStorage.removeItem(LOGIN_EXPIRED_KEY);
    // Fork feature (map-only page): the map goes on without a login there, and nobody may be there to close the dialog.
    if (!loggedIn() && !(netmapOnly && !loginRequired())) {
      $("login-error").textContent = LOGIN_EXPIRED_TEXT;
      $("login-dialog").showModal();
    }
  }
  // Ticks rather than one long timer, which a sleeping laptop would hold back.
  setInterval(() => {
    const ends = state.boot?.login_expires;
    if (!loggedIn() || loginHeldBy || !ends || Date.now() < ends * 1000 || Date.now() < loginRecheckAt) return;
    loginRecheckAt = Date.now() + LOGIN_RECHECK_MS;
    askLoginStillValid();
  }, 5000);
}
