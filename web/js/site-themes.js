// Fork feature (site themes, arakasi1/sm-elite#108): the site's own custom themes, kept on the server beside the
// site default, so every browser lists them after the built-in ones, in Settings under Theme. theme.js lists and picks
// them, this file keeps the browser's copy, and admin-site.js has the admins' tools.

function rememberSiteThemes(list) {
  if (Array.isArray(list) && list.length) localStorage.setItem(SITE_THEMES_KEY, JSON.stringify(list));
  else localStorage.removeItem(SITE_THEMES_KEY);
  // A site theme this browser picked may have been renamed or removed on the server since the page painted.
  const pick = localStorage.getItem(THEME_KEY) || "";
  if (!pick.startsWith("site:")) return;
  if (!siteThemes().some((theme) => theme.id === pick)) localStorage.removeItem(THEME_KEY);
  if (!theme_state.draft) applyTheme(chosenTheme());
}

// A theme file's name, colors and font, or null when it isn't a theme. For importTheme (theme.js) and importSiteTheme
// (admin-site.js).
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
