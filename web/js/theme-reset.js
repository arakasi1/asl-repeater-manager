// Fork feature (theme reset, arakasi1/sm-elite#170): an admin puts every browser back on the site default once. The
// server sends when the last reset was; each browser drops its theme pick when that is newer than the last reset it
// applied. Custom themes and the site's themes stay. Uses $, api and state from app.js and the pick from theme.js.

const THEME_RESET_KEY = "smelite-theme-reset";

// Drops this browser's pick for a reset it hasn't applied yet. The caller paints the page. An older reset than the
// last one applied comes from a restored settings backup, and does nothing.
function applyThemeReset(at) {
  if (!at || at <= (Number(localStorage.getItem(THEME_RESET_KEY)) || 0)) return;
  localStorage.removeItem(THEME_KEY);
  localStorage.setItem(THEME_RESET_KEY, String(at));
}

// The question names the site default, which can change while it is open.
function renderThemeReset() {
  const label = siteTheme(state.boot.site_theme || null).label;
  $("theme-reset-what").textContent = `The site default is ${label}. Each browser drops the theme picked in it and shows ${label} the next time it loads the page. Yours changes right away. After that, anyone can pick a theme again. Custom themes people made are kept.`;
}

function askThemeReset(open) {
  $("theme-reset-ask").hidden = !open;
  $("theme-reset").setAttribute("aria-expanded", String(open));
}

async function resetEveryonesTheme() {
  $("theme-reset-yes").disabled = true;
  try {
    const result = await api("/api/site/theme/reset", { method: "POST" });
    // Another admin may have changed the site default since this page loaded.
    state.boot.site_theme = result.site_theme;
    state.boot.site_themes = result.site_themes;
    state.boot.theme_reset = result.theme_reset;
    applyThemeReset(result.theme_reset);
    rememberSiteThemes(result.site_themes);
    rememberSiteTheme(result.site_theme);
    // With no pick left, rememberSiteTheme painted the site default over a theme being edited: show the draft again.
    if (theme_state.draft) applyTheme({ colors: theme_state.draft, font: theme_state.font });
    renderThemes();
    themeStatus(`Reset everyone to the site default, ${siteTheme(result.site_theme).label}. Other browsers change on their next page load.`);
  } catch (error) {
    themeStatus(error.message, true);
  }
  $("theme-reset-yes").disabled = false;
  askThemeReset(false);
  $("theme-reset").focus();
}

function wireThemeReset() {
  applyThemeReset(state.boot?.theme_reset);
  $("theme-reset").addEventListener("click", () => {
    askThemeReset($("theme-reset-ask").hidden);
    if (!$("theme-reset-ask").hidden) $("theme-reset-no").focus();
  });
  $("theme-reset-yes").addEventListener("click", resetEveryonesTheme);
  $("theme-reset-no").addEventListener("click", () => {
    askThemeReset(false);
    $("theme-reset").focus();
  });
  $("theme-dialog").addEventListener("close", () => askThemeReset(false));
}
