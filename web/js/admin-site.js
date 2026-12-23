// Fork feature (Admin page, arakasi1/sm-elite#299): the Site tab, what an admin sets for everyone: the default theme and
// putting every browser back on it, the site's own themes, the logo, and how Disconnect first starts. They were in the
// Theme popup and the Settings menu; Settings (js/settings.js) now holds only what changes this browser.
//
// Every change is saved as it is made, so there is nothing to load and nothing unsaved. What a page needs of these
// without this tab stays where it was: theme.js, site-themes.js, theme-reset.js and site-logo.js.
//
// Loaded after js/pages.js, whose addPageTab lists it. Uses app.js's globals (state, $, api, smallButton), those files'
// and pages.js's only when called.

const SITE_LOGO_MAX = 1024 * 1024;
const SITE_LOGO_ALLOWED = "use a PNG, JPEG or WebP image of at most 1 MB";
// The site default the list of themes was last drawn with, so another choice made there but not yet set isn't lost.
let siteDefaultDrawn = "";

addPageTab("admin", {
  id: "site",
  label: "Site",
  role: "admin",
  build(panel) {
    siteDefaultDrawn = "";
    panel.append(siteDefaultSection(), siteThemesSection(), siteLogoSection(), siteDisconnectFirstSection());
    renderSiteTab();
    renderSiteLogoTools();
  },
});

// A heading, its parts, and a line for how a change made there went.
function siteSection(name, title, ...children) {
  const said = pageEl("p", { className: "site-said hint" });
  said.setAttribute("role", "status");
  const heading = pageEl("h3", { id: `site-${name}-title`, textContent: title });
  const section = pageEl("section", { id: `site-${name}`, className: "site-section" }, heading, ...children, said);
  section.setAttribute("aria-labelledby", heading.id);
  return section;
}

function siteSay(name, message, error = false) {
  const said = $(`site-${name}`)?.querySelector(".site-said");
  if (!said) return; // the tab was left while the server was asked
  // Only the last change's line shows: a change in one section can make another's untrue, as removing the default does.
  for (const line of document.querySelectorAll(".site-said")) line.textContent = "";
  said.textContent = message;
  said.classList.toggle("form-error", error);
}

function siteButton(id, label, onClick, className = "ghost") {
  const button = pageEl("button", { type: "button", id, className, textContent: label });
  button.addEventListener("click", onClick);
  return button;
}

// A button that opens the file picker, and the input behind it. The same file can be picked again.
function siteFileButton(id, label, accept, onFile) {
  const input = pageEl("input", { type: "file", id: `${id}-file`, accept, hidden: true });
  input.addEventListener("change", () => {
    const [file] = input.files;
    input.value = "";
    if (file) onFile(file);
  });
  return [siteButton(id, label, () => input.click()), input];
}

// What the site's themes and default are now. Also for js/theme.js, when this browser's custom themes change in
// Settings' Theme tab, open over this one.
function renderSiteTab() {
  if (!$("site-default")) return;
  renderSiteDefault();
  renderSiteThemes();
}

// The default theme.

function siteDefaultSection() {
  const pick = pageEl("select", { id: "site-theme-pick" });
  pick.addEventListener("change", () => {
    siteSay("default", "");
    paintSiteDefault();
  });
  const ask = pageEl("fieldset", { id: "theme-reset-ask", className: "scope", hidden: true },
    pageEl("legend", { textContent: "Reset everyone?" }),
    pageEl("p", { id: "theme-reset-what" }),
    pageEl("div", { className: "theme-tools" },
      siteButton("theme-reset-yes", "Reset everyone", resetEveryonesTheme, "danger"),
      siteButton("theme-reset-no", "Cancel", () => {
        askThemeReset(false);
        $("theme-reset").focus();
      })));
  ask.setAttribute("aria-describedby", "theme-reset-what");
  const reset = siteButton("theme-reset", "Reset everyone to the site default", () => {
    askThemeReset($("theme-reset-ask").hidden);
    if (!$("theme-reset-ask").hidden) $("theme-reset-no").focus();
  });
  reset.setAttribute("aria-expanded", "false");
  reset.setAttribute("aria-controls", ask.id);
  return siteSection("default", "Default theme",
    pageEl("p", { className: "hint", textContent: "What everyone sees who hasn't picked a theme in Settings, logged in or not. A theme only this browser has joins the site's themes when you make it the default." }),
    pageEl("div", { className: "site-default-pick" },
      pageEl("label", {}, "Theme ", pick), pageEl("span", { id: "site-theme-look" }),
      siteButton("site-theme-set", "Make it the default", setSiteTheme, "")),
    pageEl("p", { className: "hint", textContent: "A browser where someone picked a theme keeps it when the default changes. A reset puts those back on the default too." }),
    pageEl("div", { className: "theme-tools" }, reset), ask);
}

// Whether two themes have the same name, colors and font.
function sameSiteTheme(a, b) {
  return a.label === b.label && a.font === b.font && JSON.stringify(a.colors) === JSON.stringify(b.colors);
}

// The site default, as the one of the site's themes it is, or a built-in one. A default written on the server beside a
// full list is neither, and is "site".
function siteDefaultTheme() {
  const theme = siteTheme(state.boot.site_theme || null);
  if (theme.id !== "site") return theme;
  // One from before the list, or written on the server, has no key: the server matches it by its colors.
  return siteThemes().find((item) => (theme.key ? item.key === theme.key : sameSiteTheme(item, theme))) || theme;
}

// This browser's custom themes that the site doesn't have.
function siteThemesMine() {
  return customThemes().filter((theme) => !siteThemes().some((item) => sameSiteTheme(item, theme)));
}

function siteThemeGroups() {
  const now = siteDefaultTheme();
  return [
    ["Built-in", BUILT_IN_THEMES],
    ["The site's themes", now.id === "site" ? [now, ...siteThemes()] : siteThemes()],
    ["This browser's own", siteThemesMine()],
  ].filter(([, themes]) => themes.length);
}

function siteThemePicked() {
  return siteThemeGroups().flatMap(([, themes]) => themes).find((theme) => theme.id === $("site-theme-pick").value);
}

function renderSiteDefault() {
  const pick = $("site-theme-pick");
  const chosen = pick.value;
  const now = siteDefaultTheme();
  pick.replaceChildren(...siteThemeGroups().map(([label, themes]) => pageEl("optgroup", { label },
    ...themes.map((theme) => new Option(theme.id === "dark" ? "Dark (the stock theme)" : theme.label, theme.id)))));
  if (chosen && chosen !== siteDefaultDrawn) pick.value = chosen;
  if (!pick.value || chosen === siteDefaultDrawn) pick.value = now.id;
  siteDefaultDrawn = now.id;
  // The question names the site default, which can change while it is open.
  $("theme-reset-what").textContent = `The site default is ${now.label}. Each browser drops the theme picked in it and shows ${now.label} the next time it loads the page. Yours changes right away. After that, anyone can pick a theme again. Custom themes people made are kept.`;
  paintSiteDefault();
}

function paintSiteDefault() {
  $("site-theme-look").replaceChildren(themePreview(siteThemePicked().colors));
  $("site-theme-set").disabled = $("site-theme-pick").value === siteDefaultDrawn;
}

// Takes what the server says the site's themes are after a change, and paints this browser by it.
function takeSiteThemes(result) {
  state.boot.site_theme = result.site_theme;
  state.boot.site_themes = result.site_themes;
  if (result.theme_reset) {
    state.boot.theme_reset = result.theme_reset;
    applyThemeReset(result.theme_reset);
  }
  rememberSiteThemes(result.site_themes);
  rememberSiteTheme(result.site_theme);
  // Settings' Theme tab may have been opened since, with a theme being edited on show.
  applyTheme(theme_state.draft ? { colors: theme_state.draft, font: theme_state.font } : chosenTheme());
  renderSiteTab();
}

// A theme that isn't built in, as the server takes it. Only one that is the site's already has a key.
function siteThemeBody({ label, colors, font, key }) {
  return { id: "custom", label, colors, ...(font ? { font } : {}), ...(key ? { key } : {}) };
}

async function setSiteTheme() {
  const theme = siteThemePicked();
  let body = theme.id === "dark" ? null : { id: theme.id }; // the stock look is no default at all
  if (theme.custom || theme.site || theme.id === "site") body = siteThemeBody(theme);
  try {
    const result = await api("/api/site/theme", { method: "POST", body: { theme: body } });
    if ($("site-theme-pick")) $("site-theme-pick").value = siteDefaultDrawn; // the choice is made: show the default again
    takeSiteThemes(result);
    siteSay("default", result.site_theme ? `${siteDefaultTheme().label} is now the site default.` : "The site default is the stock dark theme again.");
    $("site-theme-pick")?.focus(); // the button has nothing to set now
  } catch (error) {
    siteSay("default", error.message, true);
  }
}

function askThemeReset(open) {
  $("theme-reset-ask").hidden = !open;
  $("theme-reset").setAttribute("aria-expanded", String(open));
}

async function resetEveryonesTheme() {
  $("theme-reset-yes").disabled = true;
  try {
    // Another admin may have changed the site default since this page loaded: the answer has it.
    takeSiteThemes(await api("/api/site/theme/reset", { method: "POST" }));
    siteSay("default", `Reset everyone to the site default, ${siteDefaultTheme().label}. Other browsers change on their next page load.`);
  } catch (error) {
    siteSay("default", error.message, true);
  }
  if (!$("theme-reset")) return;
  $("theme-reset-yes").disabled = false;
  askThemeReset(false);
  $("theme-reset").focus();
}

// The site's own themes.

function siteThemesSection() {
  return siteSection("themes", "Site themes",
    pageEl("p", { className: "hint", textContent: "Everyone finds these in Settings, under Theme, after the built-in ones. Making another theme the default keeps them." }),
    pageEl("ul", { id: "site-themes-list", className: "site-themes" }),
    pageEl("div", { id: "site-themes-mine" },
      pageEl("h4", { textContent: "In this browser only" }), pageEl("ul", { className: "site-themes" })),
    pageEl("div", { className: "theme-tools" },
      ...siteFileButton("site-theme-import", "Import a theme file to the site", ".json,application/json", importSiteTheme)));
}

function siteThemeRow(theme, isDefault, ...tools) {
  const name = pageEl("span", { className: "site-theme-name", textContent: theme.label });
  const about = pageEl("span", { className: "site-theme-about" }, name);
  if (isDefault) about.append(pageEl("span", { className: "site-theme-default", textContent: "Default" }));
  return pageEl("li", {}, themePreview(theme.colors), about, pageEl("span", { className: "site-theme-tools" }, ...tools));
}

function siteThemeButton(label, theme, onClick) {
  const button = smallButton(label, onClick);
  button.setAttribute("aria-label", `${label}: ${theme.label}`);
  button.dataset.does = `${label} ${theme.id}`;
  return button;
}

function renderSiteThemes() {
  const now = siteDefaultTheme();
  const does = document.activeElement?.dataset.does; // the keyboard's place, which a redraw would lose
  const themes = siteThemes();
  $("site-themes-list").replaceChildren(...(themes.length ? themes.map((theme) => siteThemeRow(theme, theme.id === now.id,
    siteThemeButton("Rename", theme, () => renameSiteTheme(theme)),
    siteThemeButton("Remove", theme, () => removeSiteTheme(theme)))) : [pageEl("li", { className: "muted", textContent: "None yet." })]));
  const mine = siteThemesMine();
  $("site-themes-mine").hidden = !mine.length;
  $("site-themes-mine").querySelector("ul").replaceChildren(...mine.map((theme) => siteThemeRow(theme, false,
    siteThemeButton("Add to site", theme, () => addSiteTheme(theme)))));
  if (does) ([...$("site-themes").querySelectorAll("[data-does]")].find((button) => button.dataset.does === does) || $("site-theme-import")).focus();
}

async function changeSiteThemes(path, options, done) {
  try {
    takeSiteThemes(await api(path, options));
    siteSay("themes", done);
  } catch (error) {
    siteSay("themes", error.message, true);
  }
}

function addSiteTheme(theme) {
  return changeSiteThemes("/api/site/themes", { method: "POST", body: { theme: siteThemeBody(theme) } }, `Added ${theme.label} to the site's themes. Everyone can pick it now.`);
}

function renameSiteTheme(theme) {
  const label = prompt(`New name for ${theme.label}:`, theme.label);
  if (label === null || !label.trim() || label.trim() === theme.label) return;
  changeSiteThemes(`/api/site/themes/${encodeURIComponent(theme.key)}`, { method: "POST", body: { label } }, `Renamed ${theme.label}.`);
}

function removeSiteTheme(theme) {
  const isDefault = siteDefaultTheme().id === theme.id;
  const question = isDefault
    ? `${theme.label} is the site default. Remove it from the site's themes and go back to the stock dark theme as the site default?`
    : `Remove ${theme.label} from the site's themes? Browsers that picked it go back to the site default.`;
  if (!confirm(question)) return;
  const done = isDefault ? `Removed ${theme.label}. The site default is the stock dark theme again.` : `Removed ${theme.label} from the site's themes.`;
  changeSiteThemes(`/api/site/themes/${encodeURIComponent(theme.key)}`, { method: "DELETE" }, done);
}

async function importSiteTheme(file) {
  const data = await readThemeFile(file);
  if (!data) {
    siteSay("themes", "That file is not an SM-Elite theme.", true);
    return;
  }
  addSiteTheme({ label: data.label.trim().slice(0, 40) || "Custom", colors: data.colors, font: validFont(data.font) });
}

// The logo.

function siteLogoSection() {
  return siteSection("logo", "Site logo",
    pageEl("p", { className: "hint", textContent: "Shown beside the site's name on every theme, to everyone. A PNG, JPEG or WebP image of at most 1 MB; one with a clear background and colors that read on both light and dark suits every theme." }),
    pageEl("div", { id: "site-logo-now" }),
    pageEl("div", { className: "theme-tools" },
      ...siteFileButton("site-logo-upload", "Upload a logo", "image/png,image/jpeg,image/webp", uploadSiteLogo),
      siteButton("site-logo-remove", "Remove the logo", removeSiteLogo)));
}

function renderSiteLogoTools() {
  if (!$("site-logo")) return;
  const version = state.boot.site_logo;
  $("site-logo-now").replaceChildren(...(version ? [siteLogoImage(version, "site-logo-preview", "The site logo")] : []));
  $("site-logo-upload").textContent = version ? "Replace the logo" : "Upload a logo";
  $("site-logo-remove").hidden = !version;
}

async function changeSiteLogo(options, done) {
  try {
    state.boot.site_logo = (await api("/api/site/logo", options)).site_logo;
    renderSiteLogo();
    renderSiteLogoTools();
    siteSay("logo", done);
  } catch (error) {
    siteSay("logo", error.message, true);
  }
}

async function uploadSiteLogo(file) {
  // The server checks again. Asked here first, since a browser still sending a large file may show a refusal as a
  // lost connection, and only a browser can tell that a damaged image won't show.
  if (file.size > SITE_LOGO_MAX) {
    siteSay("logo", `That file is too large: ${SITE_LOGO_ALLOWED}.`, true);
    return;
  }
  try {
    (await createImageBitmap(file)).close();
  } catch {
    siteSay("logo", `That file can't be the site logo: ${SITE_LOGO_ALLOWED}.`, true);
    return;
  }
  const body = new FormData();
  body.append("file", file);
  await changeSiteLogo({ method: "POST", body }, state.boot.site_logo ? "Replaced the site logo." : "Uploaded the site logo. Everyone sees it on their next page load.");
}

async function removeSiteLogo() {
  if (!confirm("Remove the site logo? The header goes back to the site name alone, for everyone.")) return;
  await changeSiteLogo({ method: "DELETE" }, "Removed the site logo.");
  if ($("site-logo-remove")?.hidden) $("site-logo-upload").focus();
}

// Disconnect first.

function siteDisconnectFirstSection() {
  const input = pageEl("input", { type: "checkbox", id: "site-disconnect-first-on", checked: Boolean(state.boot.disconnect_first_default) });
  input.setAttribute("role", "switch");
  input.setAttribute("aria-describedby", "site-disconnect-first-what");
  let saving = false;
  input.addEventListener("click", (event) => { if (saving) event.preventDefault(); });
  input.addEventListener("change", async () => {
    saving = true;
    try {
      const data = await api("/api/site/disconnect-first", { method: "POST", body: { enabled: input.checked } });
      state.boot.disconnect_first_default = Boolean(data.disconnect_first_default);
      siteSay("disconnect-first", `Disconnect first now starts ${state.boot.disconnect_first_default ? "on" : "off"}.`);
    } catch (error) {
      siteSay("disconnect-first", error.message, true);
    }
    // The tab may have been left and opened again since, with a switch of its own.
    const shown = $("site-disconnect-first-on");
    if (shown) shown.checked = Boolean(state.boot.disconnect_first_default);
    saving = false;
  });
  // With node roles, only admins have that box (renderControl in app.js).
  const what = state.boot.network
    ? "This is how the Disconnect first box in Advanced controls starts each time an admin loads the dashboard."
    : "This is how the Disconnect first box in the control bar starts each time an operator or admin loads the dashboard.";
  return siteSection("disconnect-first", "Disconnect first",
    pageEl("label", { className: "site-switch" }, input, " Start with Disconnect first on"),
    pageEl("p", { id: "site-disconnect-first-what", className: "hint", textContent: `${what} With the box on, linking a node drops the local node's other links first. Changing it there lasts until the page is loaded again.` }));
}
