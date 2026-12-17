// Themes: a set of colors written into the page's CSS variables.
// Loaded in <head> so the saved theme is on before the page paints; the dialog is wired by app.js.

const THEME_COLORS = [
  { key: "bg", label: "Page background", group: "page" },
  { key: "bg-raise", label: "Panels and dialogs", group: "page" },
  { key: "line", label: "Borders", group: "page" },
  { key: "text", label: "Text", group: "page" },
  { key: "muted", label: "Secondary text", group: "page" },
  { key: "accent", label: "Buttons and links", group: "page" },
  { key: "accent-ink", label: "Button text", group: "page" },
  { key: "local", label: "Local", group: "status" },
  { key: "network", label: "Network", group: "status" },
  { key: "telemetry", label: "Telemetry", group: "status" },
  { key: "playback", label: "Playback", group: "status" },
  { key: "linked", label: "Connected", group: "status" },
  { key: "keyed", label: "Transmitting", group: "status" },
  { key: "heat", label: "Favorite activity", group: "status" },
  { key: "idle", label: "Idle", group: "status" },
  { key: "danger", label: "Errors", group: "status" },
  // Fork feature (graphite palette): warnings had a fixed yellow in app.css that no theme could change.
  { key: "warn", label: "Warnings", group: "status" },
  // Fork feature (link class colors): a link's class tag (Club, Member, Partner, Linked, Visitor) is tinted with its
  // color, on sites with node roles; the Theme editor shows them only there.
  { key: "class-club", label: "Club", group: "links" },
  { key: "class-member", label: "Member", group: "links" },
  { key: "class-partner", label: "Partner", group: "links" },
  { key: "class-linked", label: "Linked", group: "links" },
  { key: "class-visitor", label: "Visitor", group: "links" },
];

// Fork feature (graphite palette): the stock status colors, which also fill keys older custom themes lack
// (smelite/themes.py DEFAULT_COLORS has the same values). One loud color, amber, means on the air; the rest are
// calmer, telemetry and playback share one, and favorite activity is magenta so it isn't read as an error.
const STOCK_STATUS = {
  local: "#f9b13e", network: "#6dbbe8", telemetry: "#cfb8f5", playback: "#cfb8f5", linked: "#74c692",
  keyed: "#f9b13e", heat: "#e488be", idle: "#747b83", danger: "#f26a64", warn: "#f1e45e",
  // Fork feature (link class colors): low-chroma teal, indigo, copper, olive and stone, quieter than the status colors.
  "class-club": "#5faaaa", "class-member": "#929dcf", "class-partner": "#c79376", "class-linked": "#9ba36c", "class-visitor": "#a89c92",
};
// A light custom theme saved before warnings had a color gets a dark one, as app.css gave light pages.
const LIGHT_WARN = "#7a5600";
// Fork feature (link class colors): a light custom theme without class colors gets dark ones too (Primer's display
// scales, step 8), as the stock ones are for dark pages.
const LIGHT_STATUS = {
  warn: LIGHT_WARN, "class-club": "#0a4852", "class-member": "#2d2db4", "class-partner": "#5d3937", "class-linked": "#3b4927", "class-visitor": "#51412f",
};

// Fork feature (theme rework): every built-in theme meets WCAG AA where app.css uses its colors (tests/test_themes.py),
// and each commits to one look. Dark is near-neutral graphite with a pale steel accent. Upstream's ids are kept so a
// browser's saved pick still works, but their colors are new.
// Fork feature (status colors apart, arakasi1/sm-elite#157): in each theme the seven status colors (local, network,
// telemetry, linked, heat, danger, warn) are at least 12 apart from one another in OKLab x 100, which the tests check.
const BUILT_IN_THEMES = [
  {
    id: "dark", label: "Dark",
    colors: {
      bg: "#0d1013", "bg-raise": "#161a1e", line: "#31363b", text: "#e8ebef", muted: "#a2aab3", accent: "#b4c8de", "accent-ink": "#101418", ...STOCK_STATUS,
    },
  },
  // GitHub Primer's light theme as published (@primer/primitives 11): its canvas, border, text and accent colors,
  // success, danger and disabled gray; the other status colors are Primer scale steps dark enough for tinted banners.
  {
    id: "light", label: "Light",
    colors: {
      bg: "#f6f8fa", "bg-raise": "#ffffff", line: "#d1d9e0", text: "#1f2328", muted: "#59636e", accent: "#0969da", "accent-ink": "#ffffff",
      local: "#7e2011", network: "#00596b", telemetry: "#6223d7", playback: "#6223d7", linked: "#1a7f37", keyed: "#7e2011", heat: "#b12f79", idle: "#818b98", danger: "#d1242f", warn: "#805900",
      "class-club": "#0d5b63", "class-member": "#393cd5", "class-partner": "#744744", "class-linked": "#495a2b", "class-visitor": "#64513a",
    },
  },
  // Night console: deep navy, ice-blue buttons, the stock status hues lifted for the blue ground.
  {
    id: "blue", label: "Blue",
    colors: {
      bg: "#0a1424", "bg-raise": "#101e34", line: "#243a5c", text: "#e7eefa", muted: "#9fb3d1", accent: "#c6d9f5", "accent-ink": "#07111f",
      local: "#ffb54a", network: "#5cc9f5", telemetry: "#ada7ff", playback: "#ada7ff", linked: "#6fd49c", keyed: "#ffb54a", heat: "#f293d2", idle: "#6b7f9e", danger: "#ff7b73", warn: "#e5e771",
      "class-club": "#64afae", "class-member": "#95a0d2", "class-partner": "#cc977a", "class-linked": "#a0a771", "class-visitor": "#ada097",
    },
  },
  // Phosphor terminal: green-black glass, pale phosphor text, amber for on the air as on an amber screen.
  {
    id: "green", label: "Green",
    colors: {
      bg: "#060b08", "bg-raise": "#0b140e", line: "#24452f", text: "#c9f2d3", muted: "#83ad8f", accent: "#b7f0c6", "accent-ink": "#04110a",
      local: "#ffb52e", network: "#67d4ea", telemetry: "#b2a6e8", playback: "#b2a6e8", linked: "#45d97a", keyed: "#ffb52e", heat: "#f98dcd", idle: "#587a62", danger: "#ff6f62", warn: "#e6e869",
      "class-club": "#59a4a3", "class-member": "#8c97c9", "class-partner": "#c08d70", "class-linked": "#959d66", "class-visitor": "#a2968c",
    },
  },
  // Coastal light: sea-glass mist and white panels, deep sea-green buttons, ink-dark status colors.
  {
    id: "seafoam", label: "Seafoam",
    colors: {
      bg: "#eaf3ef", "bg-raise": "#fafdfb", line: "#bfd8ce", text: "#12302a", muted: "#456a60", accent: "#0f6b5c", "accent-ink": "#ffffff",
      local: "#832b05", network: "#08507a", telemetry: "#5e3c99", playback: "#5e3c99", linked: "#157614", keyed: "#832b05", heat: "#a3306f", idle: "#7a958c", danger: "#bd2218", warn: "#6f5a00",
      "class-club": "#006363", "class-member": "#4b548b", "class-partner": "#814927", "class-linked": "#555c18", "class-visitor": "#61564d",
    },
  },
  // Synthwave: violet-black, cyan buttons, sunset orange on the air, hot pink for favorites.
  {
    id: "neon-purple", label: "Neon purple",
    colors: {
      bg: "#0c0614", "bg-raise": "#150c22", line: "#4d2c7a", text: "#f2e8ff", muted: "#bba6d8", accent: "#5ef0ff", "accent-ink": "#06121a",
      local: "#ffa04a", network: "#86a8ff", telemetry: "#dda1fe", playback: "#dda1fe", linked: "#5cf2aa", keyed: "#ffa04a", heat: "#ff6ad5", idle: "#6e5a8e", danger: "#ff6b82", warn: "#ffe45e",
      "class-club": "#55a1a0", "class-member": "#8792c4", "class-partner": "#bd896d", "class-linked": "#929a63", "class-visitor": "#9f9389",
    },
  },
  // Fork feature (light theme): for a phone in direct sun. Black on white, firm borders, secondary text and every
  // status color at 7:1 or better: dark amber-brown on the air (local, keyed), cobalt for network.
  {
    id: "daylight", label: "Daylight",
    colors: {
      bg: "#e9e9e6", "bg-raise": "#ffffff", line: "#8a8a85", text: "#000000", muted: "#383b3f", accent: "#000000", "accent-ink": "#ffffff",
      local: "#6f4200", network: "#0036a3", telemetry: "#562486", playback: "#562486", linked: "#0b5527", keyed: "#6f4200", heat: "#86125e", idle: "#6b6e72", danger: "#9b0008", warn: "#3c2f00",
      "class-club": "#003d40", "class-member": "#282d74", "class-partner": "#651c00", "class-linked": "#343900", "class-visitor": "#3f342c",
    },
  },
];

const THEME_KEY = "smelite-theme";
const CUSTOM_THEMES_KEY = "smelite-custom-themes";
const SITE_THEME_KEY = "smelite-site-theme";
// Fork feature (site themes): the site's own custom themes, kept here so a pick of one is on before the page paints.
const SITE_THEMES_KEY = "smelite-site-themes";
const HEX_COLOR = /^#[0-9a-f]{6}$/;
// Fork feature (theme fonts): a custom theme may name a font family (smelite/themes.py FONT has the same pattern).
const THEME_FONT = /^[A-Za-z0-9][A-Za-z0-9 _-]{0,59}$/;
// Fork feature (graphite palette): the platform's own UI face first; app.css's --sans has the same list.
const STOCK_SANS = 'system-ui, -apple-system, "Segoe UI", Roboto, "Noto Sans", "Liberation Sans", sans-serif';

function validFont(font) {
  const name = String(font || "").split(/\s+/).filter(Boolean).join(" ");
  return THEME_FONT.test(name) ? name : "";
}

function validColors(colors) {
  if (!colors || typeof colors !== "object") return null;
  const clean = {};
  for (const { key } of THEME_COLORS) {
    let value = String(colors[key] || "").toLowerCase();
    // Older custom themes may lack keys added later; fill from the stock status colors.
    if (!HEX_COLOR.test(value) && STOCK_STATUS[key]) {
      value = (luminance(clean.bg) > 0.4 && LIGHT_STATUS[key]) || STOCK_STATUS[key]; // Fork feature (link class colors)
    }
    if (!HEX_COLOR.test(value)) return null;
    clean[key] = value;
  }
  return clean;
}

function readJson(key, fallback) {
  try {
    return JSON.parse(localStorage.getItem(key)) ?? fallback;
  } catch {
    return fallback;
  }
}

function customThemes() {
  const list = readJson(CUSTOM_THEMES_KEY, []);
  if (!Array.isArray(list)) return [];
  return list
    .map((item) => ({ id: String(item?.id || ""), label: String(item?.label || "Custom"), colors: validColors(item?.colors), font: validFont(item?.font), custom: true })) // font: Fork feature (theme fonts)
    .filter((item) => item.id && item.colors);
}

function saveCustomThemes(list) {
  localStorage.setItem(CUSTOM_THEMES_KEY, JSON.stringify(list.map(({ id, label, colors, font }) => ({ id, label, colors, ...(font ? { font } : {}) })))); // font: Fork feature (theme fonts)
}

// Fork feature (site themes): picked as "site:<key>", so a rename on the server keeps the pick.
function siteThemes() {
  const list = readJson(SITE_THEMES_KEY, []);
  if (!Array.isArray(list)) return [];
  return list
    .map((item) => ({ id: `site:${item?.key || ""}`, key: String(item?.key || ""), label: String(item?.label || "Custom"), colors: validColors(item?.colors), font: validFont(item?.font), site: true }))
    .filter((item) => item.key && item.colors);
}

function siteTheme(site = readJson(SITE_THEME_KEY, null)) {
  if (site?.id === "custom") {
    const colors = validColors(site.colors);
    if (colors) return { id: "site", key: site.key || "", label: site.label || "Custom", colors, font: validFont(site.font) }; // font: Fork feature (theme fonts); key: (site themes)
  }
  return BUILT_IN_THEMES.find((theme) => theme.id === site?.id) || BUILT_IN_THEMES[0];
}

function themeById(id) {
  if (!id) return siteTheme();
  return BUILT_IN_THEMES.find((theme) => theme.id === id) || siteThemes().find((theme) => theme.id === id) || customThemes().find((theme) => theme.id === id) || null; // siteThemes: Fork feature (site themes)
}

function chosenTheme() {
  return themeById(localStorage.getItem(THEME_KEY) || "") || siteTheme();
}

function luminance(hex) {
  const [r, g, b] = [1, 3, 5].map((at) => {
    const channel = parseInt(hex.slice(at, at + 2), 16) / 255;
    return channel <= 0.03928 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a, b) {
  const [light, dark] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (light + 0.05) / (dark + 0.05);
}

function applyTheme(theme) {
  const root = document.documentElement;
  for (const { key } of THEME_COLORS) root.style.setProperty(`--${key}`, theme.colors[key]);
  const scheme = luminance(theme.colors.bg) > 0.4 ? "light" : "dark";
  root.dataset.theme = scheme;
  root.style.setProperty("color-scheme", scheme);
  // Fork feature (theme label hook): the theme's name as a slug, so a site stylesheet can dress one theme
  // (docs/themes.md). A draft in the editor has no name, so the page drops the site's extra styling while editing.
  const slug = String(theme.label || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
  if (slug) root.dataset.themeLabel = slug;
  else delete root.dataset.themeLabel;
  // Fork feature (graphite palette): only floating things (menus, toasts) cast a shadow.
  root.style.setProperty("--shadow", scheme === "light" ? "0 6px 16px rgba(28, 42, 51, 0.12)" : "0 6px 18px rgba(0, 0, 0, 0.4)");
  // Fork feature (theme fonts): the theme's font leads the stock list; app.css's own --sans is used without one.
  const font = validFont(theme.font);
  if (font) root.style.setProperty("--sans", `"${font}", ${STOCK_SANS}`);
  else root.style.removeProperty("--sans");
  // Fork feature (graphite palette): ink for text on --danger, whichever of near-black and white reads better on it,
  // in every theme (white on the stock red was 3.5:1).
  root.style.setProperty("--danger-ink", contrast("#111111", theme.colors.danger) >= contrast("#ffffff", theme.colors.danger) ? "#111111" : "#ffffff");
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", theme.colors.bg);
}

applyTheme(chosenTheme());

// The Theme dialog. Uses $, api, and state from app.js.

const theme_state = { editing: null, draft: null, font: "" }; // font: Fork feature (theme fonts)

function rememberSiteTheme(site) {
  if (site) localStorage.setItem(SITE_THEME_KEY, JSON.stringify(site));
  else localStorage.removeItem(SITE_THEME_KEY);
  if (!localStorage.getItem(THEME_KEY)) applyTheme(siteTheme(site));
}

function themeStatus(message, error = false) {
  const line = $("theme-status");
  line.textContent = message;
  line.classList.toggle("form-error", error);
}

function themePreview(colors) {
  const preview = document.createElement("span");
  preview.className = "theme-preview";
  preview.setAttribute("aria-hidden", "true");
  preview.style.background = colors.bg;
  preview.style.borderColor = colors.line;
  const panel = document.createElement("span");
  panel.className = "theme-preview-panel";
  panel.style.background = colors["bg-raise"];
  panel.style.color = colors.text;
  panel.textContent = "Aa";
  const dots = document.createElement("span");
  dots.className = "theme-preview-dots";
  for (const key of ["accent", "local", "network", "keyed"]) {
    const dot = document.createElement("i");
    dot.style.background = colors[key];
    dots.append(dot);
  }
  preview.append(panel, dots);
  return preview;
}

function themeCard(theme, choice, label) {
  const card = document.createElement("div");
  card.className = "theme-card";
  card.classList.toggle("on", (localStorage.getItem(THEME_KEY) || "") === choice);
  const pick = document.createElement("button");
  pick.type = "button";
  pick.className = "theme-pick";
  const name = document.createElement("span");
  name.className = "theme-name";
  name.textContent = label;
  pick.append(themePreview(theme.colors), name);
  pick.addEventListener("click", () => {
    if (choice) localStorage.setItem(THEME_KEY, choice);
    else localStorage.removeItem(THEME_KEY);
    applyTheme(theme);
    renderThemes();
    themeStatus(choice ? `Using ${label} in this browser.` : "This browser follows the site default.");
  });
  card.append(pick);
  if (theme.custom) {
    const tools = document.createElement("span");
    tools.className = "row-actions";
    tools.append(
      smallButton("Edit", () => editTheme(theme)),
      smallButton("Export", () => exportTheme(theme)),
      smallButton("Delete", () => deleteTheme(theme)),
      ...siteThemeAddButton(theme), // Fork feature (site themes): admins only
    );
    card.append(tools);
  }
  if (theme.site) card.append(...siteThemeTools(theme)); // Fork feature (site themes): admins only
  return card;
}

function renderThemes() {
  const site = siteTheme();
  const list = $("theme-list");
  list.replaceChildren(
    themeCard(site, "", `Site default (${site.label})`),
    ...BUILT_IN_THEMES.map((theme) => themeCard(theme, theme.id, theme.label)),
    ...siteThemes().map((theme) => themeCard(theme, theme.id, theme.label)), // Fork feature (site themes)
    ...customThemes().map((theme) => themeCard(theme, theme.id, theme.label)),
  );
  const admin = state.boot?.user?.role === "admin";
  $("theme-site").hidden = !admin;
  if (admin) {
    const current = state.boot.site_theme;
    $("theme-site-now").textContent = `Everyone who has not picked a theme sees ${current ? siteTheme(current).label : "Dark (the stock theme)"}.`;
    $("theme-site-clear").disabled = !current;
    renderThemeReset(); // Fork feature (theme reset): js/theme-reset.js
  }
}

function themeInputs(group) {
  return THEME_COLORS.filter((item) => item.group === group).map((item) => {
    const label = document.createElement("label");
    label.className = "theme-color";
    const input = document.createElement("input");
    input.type = "color";
    input.name = item.key;
    input.addEventListener("input", () => {
      theme_state.draft[item.key] = input.value;
      applyTheme({ colors: theme_state.draft, font: theme_state.font }); // font: Fork feature (theme fonts)
      checkContrast();
    });
    label.append(input, ` ${item.label}`);
    return label;
  });
}

function checkContrast() {
  const colors = theme_state.draft;
  const pairs = [
    ["text", "bg", 4.5, "Text on the page background"],
    ["text", "bg-raise", 4.5, "Text on panels"],
    ["muted", "bg-raise", 3, "Secondary text on panels"],
    ["accent-ink", "accent", 4.5, "Button text on buttons"],
    ["accent", "bg-raise", 3, "Buttons and links on panels"],
  ];
  const weak = pairs.filter(([a, b, need]) => contrast(colors[a], colors[b]) < need).map(([, , , label]) => label);
  $("theme-contrast").textContent = weak.length ? `Hard to read: ${weak.join(", ").toLowerCase()}.` : "";
}

function editTheme(theme) {
  const form = $("theme-editor");
  theme_state.editing = theme?.custom ? theme.id : null;
  theme_state.draft = { ...(theme || chosenTheme()).colors };
  theme_state.font = validFont((theme || chosenTheme()).font); // Fork feature (theme fonts)
  form.label.value = theme?.custom ? theme.label : `${(theme || chosenTheme()).label} copy`;
  form.font.value = theme_state.font;
  for (const { key } of THEME_COLORS) form.elements[key].value = theme_state.draft[key];
  $("theme-editor-title").textContent = theme?.custom ? `Edit ${theme.label}` : "New custom theme";
  form.hidden = false;
  applyTheme({ colors: theme_state.draft, font: theme_state.font });
  checkContrast();
  themeStatus("");
  form.scrollIntoView({ block: "nearest" });
}

function closeEditor() {
  $("theme-editor").hidden = true;
  theme_state.editing = null;
  theme_state.draft = null;
  theme_state.font = ""; // Fork feature (theme fonts)
  applyTheme(chosenTheme());
}

function addCustomTheme(label, colors, id = null, font = "") { // font: Fork feature (theme fonts)
  const list = customThemes();
  const theme = { id: id || `custom-${Date.now().toString(36)}`, label: label.trim().slice(0, 40) || "Custom", colors, font: validFont(font), custom: true };
  const at = list.findIndex((item) => item.id === theme.id);
  if (at >= 0) list[at] = theme;
  else list.push(theme);
  saveCustomThemes(list);
  localStorage.setItem(THEME_KEY, theme.id);
  return theme;
}

function saveTheme(event) {
  event.preventDefault();
  const theme = addCustomTheme(event.target.label.value, { ...theme_state.draft }, theme_state.editing, theme_state.font); // font: Fork feature (theme fonts)
  closeEditor();
  renderThemes();
  themeStatus(`Saved ${theme.label} and switched to it.`);
}

function deleteTheme(theme) {
  if (!confirm(`Delete the theme ${theme.label}?`)) return;
  saveCustomThemes(customThemes().filter((item) => item.id !== theme.id));
  if (localStorage.getItem(THEME_KEY) === theme.id) localStorage.removeItem(THEME_KEY);
  if (theme_state.editing === theme.id) closeEditor();
  applyTheme(chosenTheme());
  renderThemes();
  themeStatus(`Deleted ${theme.label}.`);
}

function exportTheme(theme) {
  const blob = new Blob([JSON.stringify({ format: "sm-elite-theme", version: 1, label: theme.label, colors: theme.colors, ...(theme.font ? { font: theme.font } : {}) }, null, 2)], { type: "application/json" }); // font: Fork feature (theme fonts)
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = `${theme.label.replace(/[^A-Za-z0-9_-]+/g, "-").toLowerCase() || "theme"}.sm-elite-theme.json`;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 10000);
}

async function importTheme(file) {
  try {
    const data = await readThemeFile(file); // Fork feature (site themes): js/site-themes.js, shared with importSiteTheme
    if (!data) throw new Error("bad colors");
    const theme = addCustomTheme(data.label, data.colors, null, data.font); // Fork feature (theme fonts)
    applyTheme(theme);
    renderThemes();
    themeStatus(`Imported ${theme.label} and switched to it.`);
  } catch {
    themeStatus("That file is not an SM-Elite theme.", true);
  }
}

async function setSiteTheme(theme) {
  let body = null;
  if (theme) {
    body = theme.custom || theme.site || theme.id === "site" ? { id: "custom", label: theme.label, colors: theme.colors } : { id: theme.id }; // site: Fork feature (site themes)
    if (body.id === "custom" && theme.font) body.font = theme.font; // Fork feature (theme fonts)
    if (body.id === "custom" && theme.key) body.key = theme.key; // Fork feature (site themes): which of the site's themes
  }
  try {
    const result = await api("/api/site/theme", { method: "POST", body: { theme: body } });
    state.boot.site_theme = result.site_theme;
    rememberSiteTheme(result.site_theme);
    rememberSiteThemes(result.site_themes); // Fork feature (site themes): a custom default joins the site's themes
    renderThemes();
    themeStatus(result.site_theme ? `${siteTheme(result.site_theme).label} is now the site default.` : "The site default is the stock dark theme again.");
  } catch (error) {
    themeStatus(error.message, true);
  }
}

function openThemes() {
  closeEditor();
  renderThemes();
  themeStatus("");
  $("theme-dialog").showModal();
}

function wireThemes() {
  wireThemeReset(); // Fork feature (theme reset): first, so a pick it drops isn't painted again below
  rememberSiteTheme(state.boot?.site_theme || null);
  wireSiteThemes(); // Fork feature (site themes)
  $("theme-colors-page").replaceChildren(...themeInputs("page"));
  $("theme-colors-status").replaceChildren(...themeInputs("status"));
  // Fork feature (link class colors): every theme has them, but only a site with node roles shows class tags.
  $("theme-colors-links").replaceChildren(...themeInputs("links"));
  $("theme-links").hidden = !state.boot?.network;
  $("theme-btn").addEventListener("click", openThemes);
  // Fork feature (popup close): no Done button; js/popups.js closes the dialog.
  $("theme-dialog").addEventListener("close", () => {
    if (theme_state.draft) closeEditor();
  });
  $("theme-new").addEventListener("click", () => editTheme(null));
  $("theme-editor").addEventListener("submit", saveTheme);
  // Fork feature (theme fonts)
  $("theme-editor").font.addEventListener("input", (event) => {
    theme_state.font = validFont(event.target.value);
    applyTheme({ colors: theme_state.draft, font: theme_state.font });
  });
  $("theme-editor-cancel").addEventListener("click", closeEditor);
  $("theme-import").addEventListener("click", () => $("theme-import-file").click());
  $("theme-import-file").addEventListener("change", (event) => {
    const [file] = event.target.files;
    event.target.value = "";
    if (file) importTheme(file);
  });
  $("theme-site-set").addEventListener("click", () => setSiteTheme(chosenTheme()));
  $("theme-site-clear").addEventListener("click", () => {
    if (confirm("Go back to the stock dark theme as the site default?")) setSiteTheme(null);
  });
}
