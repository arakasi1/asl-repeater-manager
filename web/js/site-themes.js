// Fork feature (site themes, arakasi1/sm-elite#108): the site's own custom themes, kept on the server beside the
// site default, so every browser's Theme menu lists them after the built-in ones. theme.js lists and picks them;
// this file keeps the browser's copy and gives admins their tools. Uses $, api, smallButton and state from app.js.

function rememberSiteThemes(list) {
  if (Array.isArray(list) && list.length) localStorage.setItem(SITE_THEMES_KEY, JSON.stringify(list));
  else localStorage.removeItem(SITE_THEMES_KEY);
  // A site theme this browser picked may have been renamed or removed on the server since the page painted.
  const pick = localStorage.getItem(THEME_KEY) || "";
  if (!pick.startsWith("site:")) return;
  if (!siteThemes().some((theme) => theme.id === pick)) localStorage.removeItem(THEME_KEY);
  if (!theme_state.draft) applyTheme(chosenTheme());
}

// Whether two themes have the same name, colors and font.
function sameSiteTheme(a, b) {
  return a.label === b.label && a.font === b.font && JSON.stringify(a.colors) === JSON.stringify(b.colors);
}

function siteThemesAdmin() {
  return state.boot?.user?.role === "admin";
}

// Rename and Remove on a site theme's card.
function siteThemeTools(theme) {
  if (!siteThemesAdmin()) return [];
  const tools = document.createElement("span");
  tools.className = "row-actions";
  tools.append(smallButton("Rename", () => renameSiteTheme(theme)), smallButton("Remove", () => removeSiteTheme(theme)));
  return [tools];
}

// Add to site on one of this browser's own custom themes, until the site has the same theme.
function siteThemeAddButton(theme) {
  if (!siteThemesAdmin() || siteThemes().some((item) => sameSiteTheme(item, theme))) return [];
  return [smallButton("Add to site", () => addSiteTheme(theme))];
}

async function changeSiteThemes(path, options, done) {
  try {
    const result = await api(path, options);
    state.boot.site_theme = result.site_theme;
    state.boot.site_themes = result.site_themes;
    rememberSiteThemes(result.site_themes);
    rememberSiteTheme(result.site_theme);
    if (!theme_state.draft) applyTheme(chosenTheme());
    renderThemes();
    themeStatus(done);
  } catch (error) {
    themeStatus(error.message, true);
  }
}

function addSiteTheme(theme) {
  const body = { id: "custom", label: theme.label, colors: theme.colors, ...(theme.font ? { font: theme.font } : {}) };
  return changeSiteThemes("/api/site/themes", { method: "POST", body: { theme: body } }, `Added ${theme.label} to the site's themes. Everyone can pick it now.`);
}

function renameSiteTheme(theme) {
  const label = prompt(`New name for ${theme.label}:`, theme.label);
  if (label === null || !label.trim() || label.trim() === theme.label) return;
  changeSiteThemes(`/api/site/themes/${encodeURIComponent(theme.key)}`, { method: "POST", body: { label } }, `Renamed ${theme.label}.`);
}

function removeSiteTheme(theme) {
  // A default from before the list, or written on the server, has no key: the server matches it by its colors.
  const current = state.boot?.site_theme;
  const isDefault = current?.id === "custom" && (current.key ? current.key === theme.key : sameSiteTheme(siteTheme(current), theme));
  const question = isDefault
    ? `${theme.label} is the site default. Remove it from the site's themes and go back to the stock dark theme as the site default?`
    : `Remove ${theme.label} from the site's themes? Browsers that picked it go back to the site default.`;
  if (!confirm(question)) return;
  const done = isDefault ? `Removed ${theme.label}. The site default is the stock dark theme again.` : `Removed ${theme.label} from the site's themes.`;
  changeSiteThemes(`/api/site/themes/${encodeURIComponent(theme.key)}`, { method: "DELETE" }, done);
}

// A theme file's name, colors and font, or null when it isn't a theme. importTheme (theme.js) reads files with it too.
async function readThemeFile(file) {
  let data;
  try {
    data = JSON.parse(await file.text());
  } catch {
    return null;
  }
  const colors = validColors(data?.colors);
  return colors ? { label: String(data.label || file.name.replace(/\..*$/, "")), colors, font: data.font } : null;
}

async function importSiteTheme(file) {
  const data = await readThemeFile(file);
  if (!data) {
    themeStatus("That file is not an SM-Elite theme.", true);
    return;
  }
  addSiteTheme({ label: data.label.trim().slice(0, 40) || "Custom", colors: data.colors, font: validFont(data.font) });
}

function wireSiteThemes() {
  rememberSiteThemes(state.boot?.site_themes || []);
  $("site-theme-import").addEventListener("click", () => $("site-theme-import-file").click());
  $("site-theme-import-file").addEventListener("change", (event) => {
    const [file] = event.target.files;
    event.target.value = "";
    if (file) importSiteTheme(file);
  });
}
