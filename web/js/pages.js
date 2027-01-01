// Fork feature (Admin and History pages, #298): the frame of the full pages at /?view=<view>&tab=<tab>.
// They are views of the one page, as the map-only page is (js/netmap-only.js): the same HTML and startup data, with the
// live view hidden (css/pages.css) and no live connection, so nobody on one counts as watching nodes. A view's tabs are
// listed down the left in groups, or in a dropdown on a phone, and each has an address of its own.
//
// Each tab registers itself from its own script, with addPageTab(view, tab):
//   id         its name in the address. PAGE_VIEWS below gives its group and its place.
//   label      its name in the list.
//   role       the least role it is for: "viewer", "operator" or "admin". Without one it is for everyone.
//   available  () => whether this site has it at all, from the startup data. Without it, always.
//   params     the names of what else it keeps in the address, such as a filter.
//   build      (panel) => fills the empty panel. Runs each time the tab is opened, so nothing in it outlives the tab.
//   load       async (stale) => gets the data and draws it. Runs after build, on Refresh and after a filter changes.
//              It reads its filters from the address (pageParam). When stale() is true after a wait, a later load has
//              taken over, and this one must draw nothing. What it throws is shown above the panel. Without load there
//              is no Refresh.
//   leave      () => ends what the tab has going. Runs before its panel goes, also when the same tab is built again.
//   unsaved    () => the question to ask before unsaved edits are dropped, or "" when there are none.
// The page only hides what the server refuses, so every route a tab uses checks the role itself.
//
// Loaded in the head, before the body is drawn, so the page is marked before anything shows. Uses app.js's globals
// (state, $, BASE, loggedIn, loginRequired) and js/expiry.js's only when called.

// A view's groups and tabs, in the order they are listed, whichever script loads first. A tab nothing registered, or
// that this site doesn't have, is left out, and so is a group with none left.
const PAGE_VIEWS = {
  admin: {
    title: "Admin",
    refused: "Admins only.",
    groups: [
      ["People and site", ["users", "schedule", "site", "web-sdr"]],
      ["Server", ["status", "database"]],
      ["Maintenance", ["restart", "files", "log", "backup"]],
    ],
  },
  history: { title: "History", refused: "Nothing here for your account.", groups: [["", ["connections", "actions"]]] }, // #302
};
const PAGE_ROLES = ["", "viewer", "operator", "admin"];
const PAGE_DISCARD = "Discard your unsaved changes?"; // for a tab's `unsaved` with no better words of its own

const pageAsked = new URLSearchParams(location.search).get("view");
// The view this page is, or "" for the dashboard and the map-only page.
const pageView = Object.hasOwn(PAGE_VIEWS, pageAsked ?? "") ? pageAsked : "";
if (pageView) document.documentElement.classList.add("page-view");

// tab: the one open. turn: which load is the latest. entry: this address's place in the browser's history, counted from
// the first one here. updated: the line that says when what shows was loaded. returning: a Back that was refused is being
// undone. leaving: the reload is wanted, so the browser needn't ask.
const pageState = { tabs: new Map(), tab: null, turn: 0, entry: 0, updated: "", returning: false, leaving: false };

function addPageTab(view, tab) {
  if (!PAGE_VIEWS[view]?.groups.some(([, ids]) => ids.includes(tab.id))) throw new Error(`no place for the tab ${view}/${tab.id}`);
  pageState.tabs.set(`${view}/${tab.id}`, tab);
}

// The address of a view's tab, for a real link: <a href>. On the page itself such a link opens without a reload.
function pageHref(view, tab = "", params = {}) {
  const query = new URLSearchParams({ view });
  if (tab) query.set("tab", tab);
  for (const [name, value] of Object.entries(params)) {
    if (value) query.set(name, value);
  }
  return `?${query}`;
}

// The way back to the dashboard keeps the nodes chosen there, for this visit in this browser tab. The dashboard says what
// its address has for them ("#1993", or "" for all) as it opens and on each change.
const DASHBOARD_KEY = "asl-rm-dashboard-nodes";

function rememberDashboard(hash) {
  sessionStorage.setItem(DASHBOARD_KEY, hash);
}

function dashboardHref() {
  return `./${sessionStorage.getItem(DASHBOARD_KEY) ?? ""}`;
}

// What the address says for one of the open tab's params, or "".
function pageParam(name) {
  return new URLSearchParams(location.search).get(name) ?? "";
}

// Puts filters in the address, in place of what it said: { node: "1993" }, or "" to take one out. Loads the tab again,
// unless the filter works on what is already here ({ load: false }).
function setPageParams(changes, { load = true } = {}) {
  const { id, params = [] } = pageState.tab;
  const kept = Object.fromEntries(params.map((name) => [name, changes[name] ?? pageParam(name)]));
  history.replaceState({ page: pageState.entry }, "", pageHref(pageView, id, kept));
  if (load) pageLoad();
}

// The browser tab's name: the site's, after the page's own.
function pageTitle(site) {
  if (!pageView) return site;
  return [pageState.tab?.label, PAGE_VIEWS[pageView].title, site].filter(Boolean).join(" · ");
}

// A view's groups, each with the tabs this site has: this page's, or another's for a link to it.
function pageGroups(view = pageView) {
  return PAGE_VIEWS[view].groups.map(([label, ids]) => [label, ids
    .map((id) => pageState.tabs.get(`${view}/${id}`))
    .filter((tab) => tab && (tab.available?.() ?? true))]);
}

function pageMaySee(tab) {
  return PAGE_ROLES.indexOf(tab.role ?? "") <= PAGE_ROLES.indexOf(state.boot.user?.role ?? "");
}

// What the address opens: a tab, or "login" or "refused" in its place. A tab that isn't there opens the first one the
// person may see.
function pageChoice(id = pageParam("tab")) {
  const tabs = pageGroups().flatMap(([, members]) => members);
  const mine = tabs.filter(pageMaySee);
  const asked = tabs.find((tab) => tab.id === id);
  if (!loggedIn() && (loginRequired() || !mine.length || (asked && !mine.includes(asked)))) return "login";
  if (!mine.length) return "refused";
  return mine.includes(asked) ? asked : mine[0];
}

function pageEl(tag, props = {}, ...children) {
  const element = Object.assign(document.createElement(tag), props);
  element.append(...children);
  return element;
}

// A table with its head, whose labels are text or elements.
function pageTable(...labels) {
  const table = pageEl("table");
  table.createTHead().insertRow().append(...labels.map((label) => pageEl("th", {}, label)));
  return table;
}

// Called by boot once the rest is wired.
function openPage() {
  const { title } = PAGE_VIEWS[pageView];
  const refresh = pageEl("button", { type: "button", className: "ghost", id: "page-refresh", textContent: "Refresh" });
  refresh.addEventListener("click", () => {
    if (!pageMayLeave()) return;
    // Edits that were given up go with the panel they are in.
    if (pageUnsaved()) pageShow();
    else pageLoad();
  });
  const pick = pageEl("select", { id: "page-pick" });
  pick.setAttribute("aria-label", `${title} section`);
  pick.addEventListener("change", () => {
    if (!pageGo(pageHref(pageView, pick.value))) pick.value = pageState.tab?.id ?? "";
  });
  const nav = pageEl("nav", { id: "page-tabs" });
  nav.setAttribute("aria-label", `${title} sections`);
  const updated = pageEl("p", { id: "page-updated", className: "muted" });
  updated.setAttribute("role", "status");
  const failed = pageEl("p", { id: "page-error", className: "form-error", hidden: true });
  failed.setAttribute("role", "alert");
  const said = pageEl("p", { id: "page-said", className: "visually-hidden" });
  said.setAttribute("role", "status");
  const main = pageEl("main", { id: "page" },
    pageEl("div", { className: "page-head" },
      pageEl("a", { className: "page-back", href: dashboardHref(), textContent: "← Dashboard" }),
      pageEl("h2", { textContent: title })),
    nav, pick,
    pageEl("section", { className: "page-body panel" },
      pageEl("div", { className: "page-tab-head" },
        pageEl("h2", { id: "page-tab-title" }), pageEl("div", { className: "page-refresh" }, updated, refresh)),
      failed, pageEl("div", { id: "page-panel" })),
    said);
  main.querySelector(".page-body").setAttribute("aria-labelledby", "page-tab-title");
  document.querySelector("main.layout").before(main);

  document.addEventListener("click", pageFollow);
  window.addEventListener("popstate", pageBack);
  window.addEventListener("beforeunload", (event) => {
    if (pageState.leaving || !pageUnsaved()) return;
    event.preventDefault();
    event.returnValue = "unsaved"; // for browsers that don't go by preventDefault
  });
  pageState.entry = history.state?.page ?? 0; // a reload keeps the place
  pageShow();
  document.documentElement.classList.add("page-ready");
  // The first-run setup has its own dialog, and there is nobody to log in as yet.
  if (pageChoice() === "login" && !state.boot.needs_setup) pageAskLogin();
}

function pageAskLogin() {
  // js/expiry.js may have opened it already, with its note.
  if (!$("login-dialog").open) $("login-btn").click();
}

// A click on a link to this view opens it here, without a reload. A click that asks for a new tab or window is the
// browser's own.
function pageFollow(event) {
  const link = event.target.closest?.("a[href]");
  if (!link || event.defaultPrevented || event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  const url = new URL(link.href);
  if (link.target || url.origin !== location.origin || url.pathname !== location.pathname || url.searchParams.get("view") !== pageView) return;
  event.preventDefault();
  pageGo(url.search);
}

function pageUnsaved() {
  return pageState.tab?.unsaved?.() || "";
}

function pageMayLeave() {
  const question = pageUnsaved();
  return !question || confirm(question);
}

// Opens an address of this view, and says whether it did.
function pageGo(address) {
  if (!pageMayLeave()) return false;
  // Another tab is a new place to come Back from; the same one, with other filters or none, isn't.
  if (pageChoice(new URLSearchParams(address).get("tab") ?? "") !== pageState.tab) {
    pageState.entry += 1;
    history.pushState({ page: pageState.entry }, "", address);
  } else {
    history.replaceState({ page: pageState.entry }, "", address);
  }
  pageShow();
  return true;
}

// Back and Forward. The browser has moved already, so a refusal goes the same way back.
function pageBack(event) {
  if (pageState.returning) {
    pageState.returning = false;
    return;
  }
  const entry = event.state?.page ?? 0;
  if (!pageMayLeave()) {
    pageState.returning = entry !== pageState.entry;
    if (pageState.returning) history.go(pageState.entry - entry);
    return;
  }
  pageState.entry = entry;
  pageShow();
}

// Opens what the address says.
function pageShow() {
  if (loginHeldBy) { // js/expiry.js: the login is gone and the edits that held off the reload are dropped
    pageLogInAgain();
    return;
  }
  const choice = pageChoice();
  const tab = typeof choice === "string" ? null : choice;
  const before = pageState.tab;
  before?.leave?.();
  pageState.tab = tab;
  pageState.turn += 1; // whatever is loading is for a panel that goes
  if (tab) {
    // The address says what is open: an unknown tab, or a filter that isn't this one's, goes.
    const kept = Object.fromEntries((tab.params ?? []).map((name) => [name, pageParam(name)]));
    history.replaceState({ page: pageState.entry }, "", pageHref(pageView, tab.id, kept));
  }
  document.title = pageTitle(state.boot.title || "ASL Repeater Manager");
  pagePaintTabs();
  const panel = $("page-panel");
  panel.replaceChildren();
  $("page-updated").textContent = pageState.updated = "";
  $("page-error").hidden = true;
  $("page-refresh").hidden = !tab?.load;
  $("page-tab-title").textContent = tab?.label ?? { login: "Log in", refused: PAGE_VIEWS[pageView].refused }[choice];
  if (choice === "login") {
    const button = pageEl("button", { type: "button", textContent: "Log in" });
    button.addEventListener("click", pageAskLogin);
    panel.append(pageEl("p", { className: "hint", textContent: "Log in to see this page." }), button);
  } else if (choice === "refused") {
    panel.append(pageEl("p", { className: "hint", textContent: "Your account can't open this page." }),
      pageEl("a", { className: "page-back", href: dashboardHref(), textContent: "Go to the dashboard" }));
  } else {
    if (before && before !== tab) $("page-said").textContent = `${tab.label} opened`;
    tab.build(panel);
    if (tab.load) pageLoad();
  }
}

// The list and the dropdown. Drawn once: a redraw would take the keyboard off the link it is on.
function pagePaintTabs() {
  const [nav, pick] = [$("page-tabs"), $("page-pick")];
  if (!nav.childElementCount) {
    for (const [index, [label, members]] of (loginRequired() ? [] : pageGroups()).entries()) {
      const mine = members.filter(pageMaySee);
      if (!mine.length) continue;
      const list = pageEl("ul", {}, ...mine.map((tab) => {
        const link = pageEl("a", { href: pageHref(pageView, tab.id), textContent: tab.label });
        link.dataset.tab = tab.id;
        return pageEl("li", {}, link);
      }));
      const options = mine.map((tab) => new Option(tab.label, tab.id));
      if (label) {
        const heading = pageEl("p", { id: `page-group-${index}`, textContent: label });
        list.setAttribute("aria-labelledby", heading.id);
        nav.append(heading);
        pick.append(pageEl("optgroup", { label }, ...options));
      } else {
        pick.append(...options);
      }
      nav.append(list);
    }
  }
  nav.hidden = pick.hidden = !nav.childElementCount;
  for (const link of nav.querySelectorAll("a")) {
    if (link.dataset.tab === pageState.tab?.id) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  pick.value = pageState.tab?.id ?? "";
}

// Loads the open tab: on opening it, on Refresh and after a filter changed. Nothing refreshes by itself. `work` is
// another wait of the tab's own, such as older rows: it goes the same way but doesn't count as an update.
async function pageLoad(work) {
  const { tab } = pageState;
  const turn = pageState.turn += 1;
  const stale = () => turn !== pageState.turn;
  const [updated, failed, panel] = [$("page-updated"), $("page-error"), $("page-panel")];
  updated.textContent = "Loading…";
  failed.hidden = true;
  panel.setAttribute("aria-busy", "true");
  try {
    await (work ?? tab.load)(stale);
    if (stale()) return;
    if (!work) pageState.updated = `Updated ${new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}`;
  } catch (error) {
    if (stale()) return;
    failed.textContent = error.message;
    failed.hidden = false;
  }
  updated.textContent = pageState.updated; // after a failure, when what still shows is from
  panel.setAttribute("aria-busy", "false");
}

// Has the browser save a file from the server, by the server's name for it, or `name` for want of one. Returns the name.
async function pageDownload(path, name, options = {}) {
  const response = await fetch(BASE + path, { credentials: "same-origin", ...options });
  if (!response.ok) await throwRefused(response); // js/expiry.js
  const saved = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") || "")?.[1] || name;
  const link = pageEl("a", { href: URL.createObjectURL(await response.blob()), download: saved });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 10000);
  return saved;
}

// For js/expiry.js: the login is gone. Unsaved edits hold off its reload, and the page says so; without any, false.
function pageHoldsLogin() {
  if (!pageView || !pageUnsaved()) return false;
  const button = pageEl("button", { type: "button", className: "ghost", textContent: "Log in again" });
  button.addEventListener("click", pageLogInAgain);
  const note = pageEl("p", { className: "login-expired-note page-expired" },
    "Your login has expired. Copy anything here you want to keep, then log in again. ", button);
  note.setAttribute("role", "alert");
  $("page").querySelector(".page-body").prepend(note);
  return true;
}

function pageLogInAgain() {
  pageState.leaving = true;
  sessionStorage.setItem(LOGIN_EXPIRED_KEY, "1");
  location.reload();
}
