// Fork feature (theme reset, arakasi1/sm-elite#170): an admin puts every browser back on the site default once. The
// server sends when the last reset was; each browser drops its theme pick when that is newer than the last reset it
// applied. Custom themes and the site's themes stay. Admins do it in admin-site.js. Uses the pick from theme.js.

const THEME_RESET_KEY = "smelite-theme-reset";

// Drops this browser's pick for a reset it hasn't applied yet. The caller paints the page. An older reset than the
// last one applied comes from a restored settings backup, and does nothing.
function applyThemeReset(at) {
  if (!at || at <= (Number(localStorage.getItem(THEME_RESET_KEY)) || 0)) return;
  localStorage.removeItem(THEME_KEY);
  localStorage.setItem(THEME_RESET_KEY, String(at));
}
