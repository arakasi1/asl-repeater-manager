// Fork feature (Settings as one popup, arakasi1/sm-elite#304): Settings holds what changes only this browser, in one popup
// with a tab each for Display, Theme, Alerts and Nodes. It opens on the tab last used in this visit, on the Admin and
// History pages too. The page stays in view beside it, or above it on a phone, since a theme shows there as it is tried
// (css/settings.css). What a tab does and stores is its owner's: app.js (Display, Alerts), theme.js, node-choice.js.
//
// Loaded before app.js, whose boot calls wireSettings; uses the owners' functions only when called.

// This visit: kept through a reload (a login is one) and gone with the browser tab.
const SETTINGS_TAB_KEY = "smelite-settings-tab";
// available: whether this page has the tab; without it, always. show: it opens, or comes back into view. leave: another
// tab takes its place, with the popup still open.
const SETTINGS_TABS = {
  display: { show: () => fillDisplay() },
  theme: { show: () => showThemes(), leave: () => leaveThemes() },
  alerts: { show: () => fillAlerts() },
  nodes: { available: () => nodeChoice.wired && !pageView }, // a full page follows no nodes
};

function settingsTabs() {
  return [...$("settings-tabs").children].filter((button) => !button.hidden);
}

function settingsTab() {
  return $("settings-tabs").querySelector('[aria-selected="true"]')?.dataset.tab;
}

function showSettingsTab(id) {
  const before = settingsTab();
  if (before && before !== id) SETTINGS_TABS[before].leave?.();
  for (const button of $("settings-tabs").children) {
    const on = button.dataset.tab === id;
    button.setAttribute("aria-selected", String(on));
    button.tabIndex = on ? 0 : -1; // Tab goes on into the panel; the arrow keys go through the tabs
    $(`settings-${button.dataset.tab}`).hidden = !on;
  }
  SETTINGS_TABS[id].show?.();
  $("settings-dialog").scrollTop = 0;
}

function openSettings() {
  for (const button of $("settings-tabs").children) button.hidden = !(SETTINGS_TABS[button.dataset.tab].available?.() ?? true);
  const tabs = settingsTabs();
  const last = sessionStorage.getItem(SETTINGS_TAB_KEY);
  const tab = tabs.find((button) => button.dataset.tab === last) ?? tabs[0];
  showSettingsTab(tab.dataset.tab);
  $("settings-dialog").showModal();
  tab.focus();
}

function wireSettings() {
  const list = $("settings-tabs");
  const dialog = $("settings-dialog");
  const choose = (button) => {
    sessionStorage.setItem(SETTINGS_TAB_KEY, button.dataset.tab);
    showSettingsTab(button.dataset.tab);
  };
  $("settings-btn").addEventListener("click", openSettings);
  list.addEventListener("click", (event) => {
    const button = event.target.closest('[role="tab"]');
    if (button) choose(button);
  });
  list.addEventListener("keydown", (event) => {
    const tabs = settingsTabs();
    const at = tabs.indexOf(event.target);
    const to = { ArrowLeft: at - 1, ArrowRight: at + 1, Home: 0, End: -1 }[event.key];
    if (at < 0 || to === undefined || event.ctrlKey || event.altKey || event.metaKey) return;
    event.preventDefault();
    const button = tabs.at(to % tabs.length);
    choose(button);
    button.focus();
  });
  // Every other choice is saved as it is made. A theme being edited is asked about whichever tab is open, since its fields
  // are out of view on the others.
  popup(dialog, { unsaved: themeUnsaved });
  dialog.addEventListener("close", closeThemes);
}
